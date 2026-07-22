"""qs-jms — scout 候选过新闸门链 e2e:C8 52w-high / C7 BAB / C3 low-vol x 六件新工具.

三个 scout 候选(research/SCOUT_INBOX.md C8/C7/C3)走完整验尸链,重点是把 PR #368-#373
六件新工具在真数据上各跑一遍(REJECT 是一等交付物,不是失败):

  a) sweep(_run_grid,与 sweep_and_pbo 同引擎;私有 API,因为需要它内部的
     per-config OOS 矩阵喂给 cpcv_pbo,公有 sweep_and_pbo 不外露该矩阵)
     — 每个 run 充 n_trials = 网格大小(+family 账面历史)
  b) CSCV PBO(probability_of_backtest_overfitting)vs **cpcv_pbo**(新工具)同矩阵对照
  c) run_experiment 判决 run:best config 显式充 n_trials = 整场战役(3 候选 x 4 配置 = 12),
     且 use_ledger_trials=True 会再吞并本 family sweep 已花的行 → 有效计费 ≥16(保守方向)
  d) 构造压力(仅 gross 信号非平凡的候选):FactorModel + **constrained_mean_variance**(新)
     换手预算 τ 扫频 + **factor_budget_cap**(新)暴露压制,报 net-of-cost Sharpe
  e) 流动性现实核查:**roll_spread**(新)按 ADV 分位 vs cost_profile("us.stock") 三档

数据:ohlcv_panels("us.stock") = EODHD lake(含退市票)+ SP500 PIT 成员掩码 = 生存者无偏;
其上再叠 liquidity_mask(ADV>=5M USD, 21d, causal)限制可交易名。宇宙构成诚实声明见报告。

用法(fornax,repo 为 cwd;脚本本体放 repo 外,不碰 fornax git 状态):
    cd ~/workspace/zc/quant && PYTHONPATH=src ~/miniconda3/envs/zc/bin/python \
        ~/workspace/zc/scout_gate/scout_gate_stack_e2e.py \
        --ledger-root ~/workspace/zc/scout_gate/ledger \
        --out ~/workspace/zc/scout_gate/scout_gate_qsjms_results.json
    # 冒烟: 加 --smoke (短窗、跳过 c/d,只验数据链路)

诚实 n_trials:整场战役 = 12 config;重跑脚本会向 family 账本追加行,累计 DSR 只会更严。
先验:52w-high / BAB / low-vol 三方向 2026-07-09 PIT 复核已全 REJECT(docs/research-log.md);
本轮预期同判,目的是闸门链本身的 e2e。
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant.backtest.engine import SignalFn
from quant.core.cost_model import cost_profile
from quant.data.liquidity import apply_liquidity_filter, liquidity_mask, roll_spread
from quant.data.panel import ohlcv_panels
from quant.data.quality import Severity
from quant.experiment.harness import run_experiment
from quant.experiment.overfitting import cpcv_pbo, probability_of_backtest_overfitting
from quant.experiment.search import _run_grid
from quant.experiment.vault_gate import panel_signal
from quant.portfolio.factor_risk import factor_budget_cap
from quant.risk.factor_model import FactorModel
from quant.risk.optimize import constrained_mean_variance

US_MIN_MEMBERS = 400  # same bar as alpha2026_sweep: don't lock verdicts on a stub universe
MIN_ADV_USD = 5e6  # tradeable floor for a <$0.5M book
HOLDING = 21
VASICEK_W = 0.4  # shrink weight toward beta=1 (C7)
STRESS_TAUS = (0.1, 0.3, 1.0, None)  # one-way turnover budgets for constrained_mean_variance
BUDGET_CAP = 0.1  # factor_budget_cap per-factor |B'w| cap (z-units)


# --------------------------------------------------------------------------- factors
def zscore(panel: pd.DataFrame) -> pd.DataFrame:
    mu = panel.mean(axis=1)
    sd = panel.std(axis=1)
    return panel.sub(mu, axis=0).div(sd.where(sd > 0), axis=0)


def c8_factor(close: pd.DataFrame, anchor: int) -> pd.DataFrame:
    """George-Hwang 52w-high proximity: close / rolling_max(close, anchor)."""
    return close / close.rolling(anchor, min_periods=anchor // 2).max()


def c7_factor(close: pd.DataFrame, lookback: int) -> pd.DataFrame:
    """Simplified rank-neutral BAB: -vasicek-shrunk rolling beta vs EW universe return.

    NOTE: proper Frazzini-Pedersen BAB scales legs by 1/beta; this is the rank-neutral
    simplification (long low-beta / short high-beta at equal gross)."""
    rets = close.pct_change(fill_method=None)
    mkt = rets.mean(axis=1)
    cov = rets.rolling(lookback, min_periods=lookback // 2).cov(mkt)
    var = mkt.rolling(lookback, min_periods=lookback // 2).var()
    beta = cov.div(var.where(var > 0), axis=0)
    return -((1.0 - VASICEK_W) * beta + VASICEK_W * 1.0)


def c3_factor(close: pd.DataFrame, lookback: int) -> pd.DataFrame:
    """Low-vol cross-section (Moreira-Muir adjacent): -trailing realized vol."""
    return -close.pct_change(fill_method=None).rolling(lookback, min_periods=lookback // 2).std()


CANDIDATES: dict[str, dict[str, Any]] = {
    "c8_52w_high": {"fn": c8_factor, "param": "anchor", "values": [126, 252], "lookback": 252},
    "c7_bab": {"fn": c7_factor, "param": "lookback", "values": [126, 252], "lookback": 252},
    "c3_lowvol": {"fn": c3_factor, "param": "lookback", "values": [63, 126], "lookback": 126},
}
FRACS = [0.1, 0.2]
N_TRIALS_CAMPAIGN = sum(len(c["values"]) * len(FRACS) for c in CANDIDATES.values())  # 12


# 2010-now 面板全部 >50% 单日移动的人工分类(2026-07-20 逐名核对,px 窗口见 run.log):
# 数据 artifact -> 整名剔除(clean_panel 漏网;audit_panels 硬闸报警是对的):
#   EP/GR = 错标度垃圾段(EP 2010-12 报 $0.86-7.45,实际 $12-20;GR 报 ~$1,实际 ~$60);
#   CBE/MYL = 并购退市末日垃圾印(79.4->0.07 / 15.86->0.08);
#   NBL = 2013-05-29 未复权 2:1 拆股(106->53)+ 2020-10 并购末印;
#   DHR(2016 Fortive)/ARNC(2020 Howmet)/RRD = spinoff 台阶漏进 adjusted 面板。
EXCLUDE_ARTIFACT_NAMES = ["EP", "GR", "CBE", "MYL", "NBL", "DHR", "ARNC", "RRD"]
# 真实暴跌/收购溢价(历史事实核对过;survivorship-free 面板本来就该包含它们):
KNOWN_GENUINE_MOVES = {
    ("APA", "2020-03-09"),  # 油价崩盘日 -54%
    ("OXY", "2020-03-09"),  # 同日 -52%
    ("FRC", "2023-03-13"),  # 银行挤兑 -62%
    ("SIVB", "2023-03-09"),  # 硅谷银行 -60%
    ("PCG", "2019-01-14"),  # 破产公告 -52%
    ("GL", "2024-04-11"),  # 做空报告 -53%
    ("GMCR", "2015-12-07"),  # JAB 收购溢价 +72%
    ("MFE", "2010-08-19"),  # Intel 收购溢价 +57%
    ("THC", "2010-12-10"),  # 敌意收购要约 +55%
}


# --------------------------------------------------------------------------- data
def build_data(start: str, end: str | None) -> tuple[dict[str, pd.DataFrame], dict[str, Any]]:
    """PIT US panel + manual audit (audit=False + strict re-audit).

    ``audit_panels`` hard-FAILs the whole panel on ANY 2+ names with a >50% daily move.
    On 2010-now that mixes two very different things: genuine crashes (SIVB/FRC bank
    runs, 2020-03-09 oil crash, PCG bankruptcy...) — which a survivorship-free panel
    MUST contain — and 8 names with true adjustment artifacts (unadjusted split /
    spinoff step / terminal merger garbage prints; see EXCLUDE_ARTIFACT_NAMES).
    Handling: drop the artifact names, keep the crashes, and ABORT if any >50% move
    appears that is not in the hand-verified KNOWN_GENUINE_MOVES whitelist. The
    non-positive-print check is reproduced as-is."""
    since = datetime.fromisoformat(start).replace(tzinfo=UTC)
    until = datetime.fromisoformat(end).replace(tzinfo=UTC) if end else datetime.now(tz=UTC)
    panels = ohlcv_panels("us.stock", since, until, audit=False)
    close, volume = panels["close"], panels["volume"]
    if close.empty or close.shape[1] < US_MIN_MEMBERS:
        raise SystemExit(
            f"US panel too narrow ({close.shape}); raw lake incomplete — diagnose, don't fall back"
        )
    drop = [c for c in EXCLUDE_ARTIFACT_NAMES if c in close.columns]
    close = close.drop(columns=drop)
    volume = volume.drop(columns=drop)
    nonpos = close.le(0).any()
    if bool(nonpos.any()):
        raise SystemExit(f"close <= 0 in {list(nonpos[nonpos].index)[:10]} — bad vendor print")
    rets = close.pct_change(fill_method=None)
    big = rets.abs() > 0.5
    offenders = []
    unknown = []
    for col in close.columns[big.any()]:
        for d in rets.index[big[col]]:
            s = close[col].dropna()
            i = s.index.get_loc(d)
            entry = {
                "code": str(col),
                "date": str(d.date()),
                "ret": _f(rets.loc[d, col]),
                "px_window": [_f(x) for x in s.iloc[max(0, i - 2) : i + 3]],
            }
            offenders.append(entry)
            if (str(col), str(d.date())) not in KNOWN_GENUINE_MOVES:
                unknown.append(entry)
    if unknown:
        raise SystemExit(
            f"unverified >50% moves (not in KNOWN_GENUINE_MOVES) — classify first: {unknown}"
        )
    audit_note = {
        "excluded_artifact_names": drop,
        "phantom_offenders_kept": offenders,
        "note": (
            "manual audit: artifact names dropped; every remaining >50% move is a "
            "hand-verified genuine crash/acquisition (whitelist), else the run aborts"
        ),
    }
    mask = liquidity_mask(close, volume, min_dollar_volume=MIN_ADV_USD, window=21)
    return {
        "close": close,  # full PIT close: return computation / engine bundle
        "close_liq": apply_liquidity_filter(close, mask),  # factor/selection universe
        "volume": volume,
    }, audit_note


# --------------------------------------------------------------------------- a+b+c
def gate_candidate(
    name: str,
    spec: dict[str, Any],
    data: dict[str, pd.DataFrame],
    ledger_root: Path,
    *,
    smoke: bool,
) -> dict[str, Any]:
    bundle = {"close": data["close"]}
    close_liq = data["close_liq"]
    pkey = str(spec["param"])

    def factory(frac: float, **kw: int) -> SignalFn:
        factor = spec["fn"](close_liq, kw[pkey])
        return panel_signal(factor, frac=frac)

    grid = {pkey: list(spec["values"]), "frac": list(FRACS)}
    # _run_grid == sweep_and_pbo's engine (each run charged n_trials = grid + family history);
    # taken directly because the cpcv_pbo cross-check needs the per-config OOS matrix.
    frame, returns = _run_grid(
        factory,
        bundle,
        grid=grid,
        family=f"qsjms_{name}",
        lookback=int(spec["lookback"]),
        holding=HOLDING,
        ledger_root=ledger_root,
        market="us.stock",
    )
    matrix = pd.DataFrame(returns).dropna(how="any")
    cscv = probability_of_backtest_overfitting(matrix, n_splits=12)
    cpcv = cpcv_pbo(matrix, n_groups=6, n_test_groups=2, embargo=HOLDING)

    out: dict[str, Any] = {
        "grid": frame[[pkey, "frac", "sharpe", "verdict", "failing_gate", "plateau_ratio"]]
        .round(4)
        .to_dict(orient="records"),
        "cscv_pbo": _f(cscv["pbo"]),
        "cscv_n_splits": int(cscv.get("n_splits", 0)),
        "cpcv_pbo": _f(cpcv["pbo"]),
        "cpcv_n_splits": int(cpcv.get("n_splits", 0)),
        "cpcv_n_paths": int(cpcv.get("n_paths", 0)),
    }
    top = frame.iloc[0]
    best_params = {pkey: top[pkey], "frac": float(top["frac"])}
    out["best_params"] = {k: _f(v) for k, v in best_params.items()}
    out["best_sweep_sharpe"] = _f(top["sharpe"])

    if not smoke:
        # (c) verdict run: best config, explicitly charged the WHOLE campaign (12) — and
        # use_ledger_trials=True additionally folds in this family's sweep rows (>= 16 effective).
        result = run_experiment(
            factory(**best_params),
            bundle,
            family=f"qsjms_{name}",
            lookback=int(spec["lookback"]),
            holding=HOLDING,
            n_trials=N_TRIALS_CAMPAIGN,
            ledger_root=ledger_root,
            market="us.stock",
            exp_id=f"qsjms_{name}_verdict",
        )
        out["verdict"] = result.verdict
        out["verdict_sharpe"] = _f(result.sharpe)
        out["verdict_failing_gates"] = [g.name for g in result.gates if g.severity is Severity.FAIL]
    return out


# --------------------------------------------------------------------------- d
def build_risk_inputs(
    close: pd.DataFrame,
) -> tuple[pd.DataFrame, FactorModel, dict[str, pd.DataFrame]]:
    """Daily returns + full-sample FactorModel on 3 style exposures (beta/vol/mom).

    Exposures are cross-sectionally z-scored then shifted 1 day (known at t-1 explains
    return at t). Full-sample fit — a construction stress test, not a PIT deployment."""
    rets = close.pct_change(fill_method=None)
    mkt = rets.mean(axis=1)
    beta = (
        rets.rolling(252, min_periods=126)
        .cov(mkt)
        .div(mkt.rolling(252, min_periods=126).var().where(lambda s: s > 0), axis=0)
    )
    vol = rets.rolling(63, min_periods=32).std()
    mom = close.pct_change(231, fill_method=None).shift(21)  # 12-1 momentum
    expos = {
        "beta": zscore(beta).shift(1),
        "vol": zscore(vol).shift(1),
        "mom": zscore(mom).shift(1),
    }
    model = FactorModel.fit(rets, expos)
    return rets, model, expos


def stress_candidate(
    name: str,
    spec: dict[str, Any],
    data: dict[str, pd.DataFrame],
    *,
    best_params: dict[str, Any],
    max_names: int,
) -> dict[str, Any]:
    """(d) plain book vs turnover-QP vs QP+factor-budget-cap, net of central US costs.

    Approximations (stated): weights held flat between month-starts (no drift accounting);
    per-date universe capped at `max_names` by |alpha z| for QP tractability; risk model fit
    full-sample. Cost = one-way central bps on rebalance turnover Σ|Δw|."""
    close = data["close"]
    frac = float(best_params["frac"])
    factor = spec["fn"](data["close_liq"], int(best_params[str(spec["param"])]))
    rets, model, expos = build_risk_inputs(close)
    cost_frac = cost_profile("us.stock").one_way_bps("central") / 1e4

    idx = close.index
    assert isinstance(idx, pd.DatetimeIndex)
    month_start = ~idx.to_period("M").duplicated()
    warmup = int(spec["lookback"]) + 21
    rebal_dates = [t for t, m in zip(idx[warmup:], month_start[warmup:], strict=True) if m]

    variants = ["plain", *[f"cmv_tau_{t}" for t in STRESS_TAUS], "cmv_tau_0.3_budget"]
    prev: dict[str, pd.Series] = {v: pd.Series(dtype=float) for v in variants}
    turnover_sum = dict.fromkeys(variants, 0.0)
    n_rebal = 0
    skipped_infeasible = 0

    rows: dict[str, list[tuple[pd.Timestamp, pd.Series]]] = {v: [] for v in variants}
    for t in rebal_dates:
        s = factor.loc[t].dropna()
        if len(s) < 50:
            continue
        z = (s - s.mean()) / s.std()
        if len(z) > max_names:
            z = z.loc[z.abs().nlargest(max_names).index]
        n_rebal += 1

        # (i) plain panel_signal-style book
        k = max(1, int(len(z) * frac))
        w_plain = pd.Series(0.0, index=z.index)
        w_plain[z.nlargest(k).index] = 0.5 / k
        w_plain[z.nsmallest(k).index] = -0.5 / k
        rows["plain"].append((t, w_plain))

        # (ii) turnover-constrained mean-variance (new tool)
        for tau in STRESS_TAUS:
            v = f"cmv_tau_{tau}"
            try:
                # NOTE (qs-5qi): z is a cross-sectional z-score (O(1)) against `model`'s DAILY
                # Sigma (diag ~O(1e-4)) -> risk_aversion=1.0 is deep in the corner-solution
                # regime (constrained_mean_variance now WARNs here); the resulting
                # tight-tau ValueErrors are mostly genuine infeasibility from that scale
                # mismatch, not solver fragility (see src/quant/risk/optimize.py docstring).
                w = constrained_mean_variance(
                    z,
                    model,
                    w_prev=prev[v],
                    max_turnover=tau,
                    date=t,
                    dollar_neutral=True,
                    gross=1.0,
                    risk_aversion=1.0,
                )
            except ValueError:
                skipped_infeasible += 1
                # NOTE (qs-5qi): silently drops positions in names that left this month's
                # universe (not a liquidation) -- turnover/cost accounting doesn't see it.
                w = prev[v].reindex(z.index).fillna(0.0)
            rows[v].append((t, w))
            if tau == 0.3:
                # (iii) + factor budget cap (new tool)
                loadings = pd.DataFrame(
                    {f: expos[f].loc[t].reindex(z.index) for f in model.factor_names}
                ).fillna(0.0)
                w_cap = factor_budget_cap(w, loadings, BUDGET_CAP)
                rows["cmv_tau_0.3_budget"].append((t, w_cap))

        for v in variants:
            if rows[v] and rows[v][-1][0] == t:
                w_new = rows[v][-1][1]
                turnover_sum[v] += float(
                    (
                        w_new.reindex(w_new.index.union(prev[v].index)).fillna(0.0)
                        - prev[v].reindex(w_new.index.union(prev[v].index)).fillna(0.0)
                    )
                    .abs()
                    .sum()
                )
                prev[v] = w_new

    report: dict[str, Any] = {"n_rebalances": n_rebal, "skipped_infeasible": skipped_infeasible}
    years = max((idx[-1] - idx[0]).days / 365.25, 1e-9)
    for v in variants:
        if not rows[v]:
            continue
        w_panel = pd.DataFrame({t: w for t, w in rows[v]}).T.reindex(idx).ffill().fillna(0.0)
        gross_ret = (w_panel.shift(1) * rets.reindex(columns=w_panel.columns)).sum(axis=1)
        # per-rebalance turnover cost series
        cost = pd.Series(0.0, index=idx)
        prev_w = pd.Series(dtype=float)
        for t, w in rows[v]:
            union = w.index.union(prev_w.index)
            to = float(
                (w.reindex(union).fillna(0.0) - prev_w.reindex(union).fillna(0.0)).abs().sum()
            )
            cost.loc[t] = to * cost_frac
            prev_w = w
        net = (gross_ret - cost).loc[rows[v][0][0] :]
        gross = gross_ret.loc[rows[v][0][0] :]
        report[v] = {
            "gross_sharpe": _sharpe(gross),
            "net_sharpe": _sharpe(net),
            "ann_oneway_turnover": _f(turnover_sum[v] / years),
            "avg_gross_exposure": _f(w_panel.abs().sum(axis=1).mean()),
        }
    return report


# --------------------------------------------------------------------------- e
def liquidity_reality(data: dict[str, pd.DataFrame], *, recent_years: int = 3) -> dict[str, Any]:
    """(e) roll_spread (new tool) by ADV decile vs cost_profile('us.stock') tiers."""
    close, volume = data["close"], data["volume"]
    cutoff = close.index.max() - pd.DateOffset(years=recent_years)
    c = close.loc[close.index >= cutoff]
    v = volume.loc[volume.index >= cutoff]
    adv = (c * v).mean()
    live = adv.dropna()
    live = live[live > 0]

    rows = []
    for code in live.index:
        px = c[code].dropna()
        if len(px) < 126:
            continue
        rs = roll_spread(px, window=63)
        bps = (rs / px * 1e4).dropna()
        if bps.empty:
            continue
        pos = bps[bps > 0]
        rows.append(
            {
                "code": code,
                "adv_usd": float(live[code]),
                "mean_spread_bps": float(bps.mean()),
                "median_pos_spread_bps": float(pos.median()) if len(pos) else 0.0,
                "frac_informative": float((bps > 0).mean()),
            }
        )
    tbl = pd.DataFrame(rows)
    tbl["decile"] = pd.qcut(tbl["adv_usd"], 10, labels=False, duplicates="drop")
    by_dec = (
        tbl.groupby("decile")
        .agg(
            n=("code", "size"),
            median_adv_usd=("adv_usd", "median"),
            mean_spread_bps=("mean_spread_bps", "median"),
            median_pos_spread_bps=("median_pos_spread_bps", "median"),
            frac_informative=("frac_informative", "median"),
        )
        .round(3)
    )
    prof = cost_profile("us.stock")
    return {
        "window": f"last {recent_years}y, roll window 63d",
        "note": (
            "roll_spread estimates the FULL effective spread S (round trip); one-way cost "
            "~ S/2. Zeros = uninformative (non-negative serial cov) by Roll convention; "
            "mean includes zeros (downward-biased), median_pos conditions on informative days."
        ),
        "by_adv_decile": by_dec.reset_index().to_dict(orient="records"),
        "cost_profile_oneway_bps": {
            s: _f(prof.one_way_bps(s)) for s in ("aggressive", "central", "conservative")
        },
    }


# --------------------------------------------------------------------------- util
def _f(x: Any) -> float:
    try:
        return round(float(x), 4)
    except (TypeError, ValueError):
        return float("nan")


def _sharpe(r: pd.Series) -> float:
    r = r.dropna()
    if len(r) < 50 or r.std() == 0:
        return float("nan")
    return _f(r.mean() / r.std() * np.sqrt(252.0))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--start", default="2010-01-01")
    ap.add_argument("--end", default=None)
    ap.add_argument("--ledger-root", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--smoke", action="store_true", help="short probe: data + sweep only")
    ap.add_argument("--stress-max-names", type=int, default=350)
    ap.add_argument("--stress-min-sharpe", type=float, default=0.3)
    ap.add_argument("--only", default=None, help="comma list of candidate keys")
    args = ap.parse_args()

    np.random.seed(0)
    data, audit_note = build_data(args.start, args.end)
    close = data["close"]
    print(
        f"[audit] dropped artifact names {audit_note['excluded_artifact_names']}; "
        f"{len(audit_note['phantom_offenders_kept'])} genuine >50% moves kept (whitelisted)"
    )
    for o in audit_note["phantom_offenders_kept"]:
        print("   ", o)
    print(
        f"[data] us.stock PIT panel {close.shape[0]} d x {close.shape[1]} names "
        f"({close.index[0].date()} -> {close.index[-1].date()}); "
        f"liquidity mask ADV>={MIN_ADV_USD / 1e6:.0f}M"
    )
    tradeable = data["close_liq"].notna().sum(axis=1)
    print(
        f"[data] tradeable names/day: median {int(tradeable.median())}, last {int(tradeable.iloc[-1])}"
    )

    results: dict[str, Any] = {
        "campaign": "qsjms scout gate-stack e2e",
        "n_trials_campaign": N_TRIALS_CAMPAIGN,
        "universe": (
            "SP500 PIT members (EODHD lake incl. delisted -> survivorship-free), "
            f"liquidity_mask ADV>={MIN_ADV_USD / 1e6:.0f}M USD 21d causal"
        ),
        "span": [str(close.index[0].date()), str(close.index[-1].date())],
        "manual_audit": audit_note,
        "candidates": {},
    }
    todo = {k: v for k, v in CANDIDATES.items() if not args.only or k in args.only.split(",")}
    for name, spec in todo.items():
        print(f"\n[{name}] sweep + CSCV/CPCV + verdict ...")
        res = gate_candidate(name, spec, data, args.ledger_root, smoke=args.smoke)
        results["candidates"][name] = res
        print(
            f"[{name}] best {res['best_params']} sweep_sharpe={res['best_sweep_sharpe']} "
            f"CSCV pbo={res['cscv_pbo']} CPCV pbo={res['cpcv_pbo']} "
            f"verdict={res.get('verdict', '(smoke)')}"
        )

    if not args.smoke:
        for name, spec in todo.items():
            res = results["candidates"][name]
            best_sharpe = res["best_sweep_sharpe"]
            if not np.isfinite(best_sharpe) or best_sharpe < args.stress_min_sharpe:
                res["stress"] = f"skipped: gross/OOS signal trivial (best {best_sharpe})"
                print(f"[{name}] stress skipped (best sweep sharpe {best_sharpe})")
                continue
            print(f"[{name}] construction stress (QP tau sweep + budget cap) ...")
            res["stress"] = stress_candidate(
                name, spec, data, best_params=res["best_params"], max_names=args.stress_max_names
            )
            print(json.dumps(res["stress"], indent=2))

        print("\n[liquidity] roll_spread by ADV decile vs cost_profile ...")
        results["liquidity_reality"] = liquidity_reality(data)
        for row in results["liquidity_reality"]["by_adv_decile"]:
            print(row)
        print("tiers (one-way bps):", results["liquidity_reality"]["cost_profile_oneway_bps"])

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=2, default=str))
    print(f"\n[done] wrote {args.out}")


if __name__ == "__main__":
    main()
