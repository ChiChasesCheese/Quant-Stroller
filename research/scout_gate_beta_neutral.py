"""qs-5cu — 重审 C8/C7/C3:因果 beta 中性构建过闸(更正 qs-jms 的构建性伪判决).

qs-jms(PR #375)把三个 scout 候选全部 REJECT,但那套判决测的是**构建方式**不是信号:
``panel_signal`` 出的是等 gross 的**美元**中性多空账本,而 C7(排 -beta)/ C3(排 -vol)/
甚至 C8 的空腿系统性偏高 beta,于是整本书带着 -0.27 / -0.49 / -0.35 的实现 beta。
2010-2026 的 EW 市场是 +14.05%/yr(Sharpe 0.77),光这段做空 beta 就吃掉 -3.8 / -6.9 /
-4.9 %/yr。诊断脚本(fornax ``beta_diag.py``)用**全样本 OLS** 对冲后残差 Sharpe 翻正
(+0.52 / +0.28 / +0.37)——但那是事后、不可交易的,只能证明"原判决无效",不能证明有 alpha。

本轮做诚实的因果重测,每个候选在其 qs-jms 最优配置上:

  A1 ``mkt_overlay``  排序账本 + 用 t-1 已知的滚动 beta 估的市场腿对冲净 beta
                      (EW 市场篮子,权重 -book_beta_t x m_t;严格 <= t-1)
  A1b ``fp_bab``      仅 C7:Frazzini-Pedersen 正宗 BAB(两腿各按 1/beta 缩放),
                      构造上净 beta == 0——排序 BAB 的正确形式
  A2 ``opt_neutral``  ``FactorModel``(滚动 3y 因果重拟合) + ``optimize_portfolio(
                      factor_neutral=True, dollar_neutral=True, gross=1.0)``
  A2 ``cap_{c}``      ``factor_budget_cap`` 把 beta 暴露压进 box,c ∈ {0.0, 0.05, 0.1}
  ``plain``           原 ``panel_signal`` 账本(复现 qs-jms,做对照与 sanity check)

每个变体都报**实现 beta**(账本日收益对 EW 市场的全样本 OLS,构建本身的验收检查)+
走完整 ``run_experiment``(us.stock central 成本、purged-CV OOS、DSR)。存活者再跑
qs-jms 跳过的阶段 (d):``constrained_mean_variance`` 换手 τ 扫频 + ``factor_budget_cap``,
报 net-of-cost Sharpe。

诚实 n_trials(见 ``N_TRIALS_TOTAL``):qs-jms 整场 12 + 本轮闸门变体 19 + 本轮阶段 d
预算 15 = 46,**每个** verdict run 都按 46 计费;canonical run 还开
``use_ledger_trials=True`` 把 qs-jms 的账本历史一并吞下(更严)。
REJECT 是完全合格的结论——毛残差 Sharpe 转正但死在成本/通缩上,仍然是 REJECT。

用法(fornax,repo 为 cwd;脚本放 repo 外,不碰 fornax git 状态):
    cd ~/workspace/zc/quant && PYTHONPATH=src ~/miniconda3/envs/zc/bin/python \
        ~/workspace/zc/scout_gate/scout_gate_beta_neutral.py \
        --ledger-root ~/workspace/zc/scout_gate/ledger_qs5cu \
        --out ~/workspace/zc/scout_gate/scout_gate_qs5cu_results.json
    # 冒烟: --smoke(只建账本 + 报实现 beta/毛 Sharpe,跳过闸门与阶段 d)
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from scout_gate_stack_e2e import (
    CANDIDATES,
    HOLDING,
    MIN_ADV_USD,
    _f,
    _sharpe,
    build_data,
    zscore,
)

from quant.alpha.cross_section import _month_start
from quant.core.cost_model import cost_profile
from quant.data.liquidity import apply_liquidity_filter, liquidity_mask
from quant.data.quality import Severity
from quant.experiment.harness import run_experiment
from quant.portfolio.factor_risk import factor_budget_cap
from quant.risk.factor_model import FactorModel
from quant.risk.optimize import constrained_mean_variance, optimize_portfolio

BETA_WINDOW = 252  # trailing window for the hedge beta (matches C7's own lookback)
MODEL_WINDOW = 756  # ~3y trailing window for the causal FactorModel refits
CAPS = (0.0, 0.05, 0.1)  # factor_budget_cap budgets on the beta exposure column (z-units)
STRESS_TAUS: tuple[float | None, ...] = (0.1, 0.3, 1.0, None)
OPT_MAX_NAMES = 350  # per-date universe cap for the optimizer paths (tractability)

# qs-jms best configs (research/scout_gate_qsjms_results.json) — NOT re-swept this round.
BEST: dict[str, dict[str, Any]] = {
    "c8_52w_high": {"anchor": 126, "frac": 0.2},
    "c7_bab": {"lookback": 252, "frac": 0.1},
    "c3_lowvol": {"lookback": 126, "frac": 0.2},
}
CAP_VARIANTS = tuple(f"cap_{c}" for c in CAPS)
VARIANTS_BY_CANDIDATE: dict[str, list[str]] = {
    "c8_52w_high": ["plain", "mkt_overlay", "opt_neutral", *CAP_VARIANTS],
    "c7_bab": ["plain", "mkt_overlay", "fp_bab", "opt_neutral", *CAP_VARIANTS],
    "c3_lowvol": ["plain", "mkt_overlay", "opt_neutral", *CAP_VARIANTS],
}
N_GATE_VARIANTS = sum(len(v) for v in VARIANTS_BY_CANDIDATE.values())  # 19
N_TRIALS_PRIOR = 12  # qs-jms campaign (3 candidates x 2 params x 2 fracs)
N_STAGE_D_BUDGET = 15  # 5 stage-(d) configs x 3 candidates, charged whether or not reached
N_TRIALS_TOTAL = N_TRIALS_PRIOR + N_GATE_VARIANTS + N_STAGE_D_BUDGET  # 46


# --------------------------------------------------------------------------- risk context
class RiskContext:
    """Per-panel causal risk inputs + a rolling ``FactorModel`` cache.

    Everything here is a pure function of ``close``/``volume`` up to the panel's own last
    bar, and every quantity dated ``t`` uses data through ``t-1`` only:

    * ``expos`` — cross-sectionally z-scored style exposures (beta / vol / 12-1 momentum),
      each ``.shift(1)`` so the value on row ``t`` was knowable at the close of ``t-1``;
    * ``beta_raw`` — the un-z-scored trailing beta vs the EW market, also lagged, used to
      size the A1 hedge (a hedge ratio must be in raw beta units);
    * ``model(t)`` — a ``FactorModel`` fit on the ``MODEL_WINDOW`` returns ending at the last
      bar STRICTLY BEFORE ``t``, so the covariance used to trade date ``t`` never sees ``t``.

    One instance is built per distinct panel truncation (the harness calls the signal on the
    full panel, on a tail-truncated panel for the lookahead gate, and once per CV fold), and
    the cache is keyed by that truncation — reusing one truncation's models for another would
    hide exactly the leak the truncation gate exists to catch.
    """

    def __init__(self, close: pd.DataFrame, volume: pd.DataFrame) -> None:
        self.close = close
        self.rets = close.pct_change(fill_method=None)
        self.mkt = self.rets.mean(axis=1)  # EW market of the PIT panel (same as c7_factor)
        cov = self.rets.rolling(BETA_WINDOW, min_periods=BETA_WINDOW // 2).cov(self.mkt)
        var = self.mkt.rolling(BETA_WINDOW, min_periods=BETA_WINDOW // 2).var()
        self.beta_raw = cov.div(var.where(var > 0), axis=0).shift(1)
        vol = self.rets.rolling(63, min_periods=32).std().shift(1)
        mom = close.pct_change(231, fill_method=None).shift(22)  # 12-1 momentum, lagged
        self.expos: dict[str, pd.DataFrame] = {
            "beta": zscore(self.beta_raw),
            "vol": zscore(vol),
            "mom": zscore(mom),
        }
        mask = liquidity_mask(close, volume, min_dollar_volume=MIN_ADV_USD, window=21)
        self.close_liq = apply_liquidity_filter(close, mask)
        self._models: dict[pd.Timestamp, FactorModel | None] = {}
        self._factors: dict[tuple[str, int], pd.DataFrame] = {}

    def factor(self, candidate: str) -> pd.DataFrame:
        """The candidate's factor panel on the liquid universe, masked to traded cells."""
        spec = CANDIDATES[candidate]
        param = int(BEST[candidate][str(spec["param"])])
        key = (candidate, param)
        if key not in self._factors:
            f = spec["fn"](self.close_liq, param)
            f = f.reindex(index=self.close.index, columns=self.close.columns)
            self._factors[key] = f.where(self.close.notna())  # panel_signal's own masking
        return self._factors[key]

    def model(self, t: pd.Timestamp) -> FactorModel | None:
        """Rolling ``FactorModel`` for trade date ``t``, fit on returns strictly before ``t``."""
        if t in self._models:
            return self._models[t]
        prior = self.rets.loc[:t].iloc[:-1].tail(MODEL_WINDOW)
        out: FactorModel | None = None
        if len(prior) >= MODEL_WINDOW // 2:
            # exposure panels are passed whole (fit reindexes onto `prior`'s dates for the
            # estimation; the stored panels serve covariance()'s B on date t, already lagged)
            out = FactorModel.fit(prior, self.expos, method="ols")
        self._models[t] = out
        return out


_CTX_CACHE: dict[tuple[Any, ...], RiskContext] = {}


def risk_context(bundle: dict[str, pd.DataFrame]) -> RiskContext:
    """Memoized per-truncation :class:`RiskContext` (the harness cycles ~7 truncations/run)."""
    close = bundle["close"]
    key = (close.index[0], close.index[-1], close.shape, tuple(close.columns[:3]))
    ctx = _CTX_CACHE.get(key)
    if ctx is None:
        if len(_CTX_CACHE) >= 8:
            _CTX_CACHE.pop(next(iter(_CTX_CACHE)))
        ctx = _CTX_CACHE[key] = RiskContext(close, bundle["volume"])
    return ctx


# --------------------------------------------------------------------------- book building
def _quantile_row(score: pd.Series, frac: float) -> pd.Series:
    """``panel_signal``'s dollar-neutral quantile row: +0.5 gross top, -0.5 gross bottom."""
    k = max(1, int(len(score) * frac))
    row = pd.Series(0.0, index=score.index)
    row[score.nlargest(k).index] = 0.5 / k
    row[score.nsmallest(k).index] = -0.5 / k
    return row


def _renorm(w: pd.Series, gross: float = 1.0) -> pd.Series:
    g = float(w.abs().sum())
    return w * (gross / g) if g > 0 else w


def build_book(bundle: dict[str, pd.DataFrame], *, candidate: str, variant: str) -> pd.DataFrame:
    """Monthly-rebalanced weight panel for one candidate x construction variant.

    Recomputed from the bundle on every call (never a precomputed panel closed over), so the
    harness's truncation gate actually exercises the construction for lookahead. Gross is
    renormalized to 1 for every variant — Sharpe is scale-invariant (returns and turnover
    costs scale together), so this only makes the variants comparable.
    """
    ctx = risk_context(bundle)
    frac = float(BEST[candidate]["frac"])
    factor = ctx.factor(candidate)
    close = ctx.close
    idx = close.index
    assert isinstance(idx, pd.DatetimeIndex)
    w = pd.DataFrame(np.nan, index=idx, columns=close.columns)
    cap = float(variant.removeprefix("cap_")) if variant.startswith("cap_") else None

    for i in np.flatnonzero(_month_start(idx)):
        t = idx[i]
        s = factor.iloc[i].dropna()
        if len(s) < 50:
            continue
        beta_t = ctx.beta_raw.loc[t].reindex(s.index)
        row = pd.Series(0.0, index=close.columns)

        if variant == "plain":
            row.loc[s.index] = _quantile_row(s, frac)

        elif variant == "mkt_overlay":
            # names with no trailing beta can't be beta-attributed -> not held
            w0 = _quantile_row(s, frac).where(beta_t.notna(), 0.0)
            book_beta = float((w0 * beta_t.fillna(0.0)).sum())
            live = close.iloc[i].dropna().index  # EW market basket, tradeable at t
            hedged = w0.reindex(close.columns).fillna(0.0)
            hedged.loc[live] -= book_beta / len(live)
            row = _renorm(hedged)

        elif variant == "fp_bab":
            # Frazzini-Pedersen: each leg scaled by 1/(its own beta) -> net beta 0 by
            # construction (long low-beta LEVERED, short high-beta DE-levered). s = -beta,
            # so nlargest(s) is the LOW-beta leg.
            s2 = s[beta_t.notna()]
            b2 = beta_t.loc[s2.index]
            k = max(1, int(len(s2) * frac))
            lo, hi = s2.nlargest(k).index, s2.nsmallest(k).index
            bl, bh = float(b2.loc[lo].mean()), float(b2.loc[hi].mean())
            if not (bl > 0.05 and bh > 0.05):  # a non-positive leg beta inverts the leg — skip
                continue
            leg = pd.Series(0.0, index=close.columns)
            leg.loc[lo] = 1.0 / bl / k
            leg.loc[hi] = -1.0 / bh / k
            row = _renorm(leg)

        elif variant == "opt_neutral" or cap is not None:
            z = (s - s.mean()) / (s.std() or 1.0)
            z = z[beta_t.notna()]
            if len(z) > OPT_MAX_NAMES:
                z = z.loc[z.abs().nlargest(OPT_MAX_NAMES).index]
            if len(z) < 50:
                continue
            if cap is not None:
                # bounded beta box on the plain book: {w : |b'w| <= cap}, b = z-scored beta.
                # ctx.expos["beta"] is zero-mean over the FULL cross-section, but this row is
                # reindexed to the <= OPT_MAX_NAMES held subset, where it is NOT — so the raw
                # projection would shift sum(w) by -lambda*sum(b) and quietly hand the book a
                # net long/short tilt (qs-pbbj). demean=True re-centers b within the held names:
                # identical cap for a dollar-neutral book, and sum(w) survives -> dollar +
                # z-beta neutral => RAW-beta neutral.
                loadings = ctx.expos["beta"].loc[t].reindex(z.index).fillna(0.0).to_frame("beta")
                capped = _renorm(
                    factor_budget_cap(_quantile_row(z, frac), loadings, cap, demean=True)
                )
                row.loc[capped.index] = capped
            else:
                model = ctx.model(t)
                if model is None:
                    continue
                names = z.index.intersection(model.specific_var.dropna().index)
                if len(names) < 50:
                    continue
                opt = optimize_portfolio(
                    z.reindex(names),
                    model,
                    date=t,
                    factor_neutral=True,
                    dollar_neutral=True,
                    gross=1.0,
                )
                row.loc[opt.index] = opt
        else:  # pragma: no cover - guarded by VARIANTS_BY_CANDIDATE
            raise ValueError(f"unknown variant {variant!r}")
        w.iloc[i] = row
    return w.ffill().fillna(0.0)


def signal_for(candidate: str, variant: str) -> Any:
    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return build_book(bundle, candidate=candidate, variant=variant)

    return signal


# --------------------------------------------------------------------------- diagnostics
def _beta_vs(book: pd.Series, mkt: pd.Series) -> float:
    ok = book.notna() & mkt.reindex(book.index).notna()
    if int(ok.sum()) < 100:
        return float("nan")
    return _f(np.polyfit(mkt.reindex(book.index)[ok], book[ok], 1)[0])


def book_diagnostics(w: pd.DataFrame, ctx: RiskContext) -> dict[str, Any]:
    """Realized market beta + gross/net Sharpe of the held book (full-sample descriptive).

    The realized beta is the OLS slope of the book's daily gross return on the EW market —
    the acceptance check for the CONSTRUCTION (is it actually beta-neutral?), deliberately
    computed on the full sample because it measures the book, not an edge. The Sharpes here
    are full-sample and in-sample-ish; only ``run_experiment``'s purged-CV OOS number is a
    verdict input.
    """
    held = w.shift(1)
    gross = (held * ctx.rets.reindex(columns=w.columns)).sum(axis=1)
    turn = held.diff().abs().sum(axis=1)
    net = gross - turn * (cost_profile("us.stock").one_way_bps("central") / 1e4)
    start = held.abs().sum(axis=1).gt(0).idxmax()
    gross, net, turn = gross.loc[start:], net.loc[start:], turn.loc[start:]
    years = max((gross.index[-1] - gross.index[0]).days / 365.25, 1e-9)
    return {
        "realized_beta_vs_ew_mkt": _beta_vs(gross, ctx.mkt),
        "gross_sharpe_fullsample": _sharpe(gross),
        "net_sharpe_fullsample": _sharpe(net),
        "gross_ann_return_pct": _f(gross.mean() * 252 * 100),
        "net_ann_return_pct": _f(net.mean() * 252 * 100),
        "ann_oneway_turnover": _f(turn.sum() / years),
        "avg_gross_exposure": _f(held.abs().sum(axis=1).loc[gross.index].mean()),
        "avg_net_exposure": _f(held.sum(axis=1).loc[gross.index].mean()),
    }


def _gate_summary(res: Any) -> dict[str, Any]:
    dsr = next((g for g in res.gates if g.name == "deflated_sharpe"), None)
    return {
        "verdict": res.verdict,
        "sharpe": _f(res.sharpe),
        "failing_gates": [g.name for g in res.gates if g.severity is Severity.FAIL],
        "dsr_prob": _f(dsr.detail.get("prob", float("nan"))) if dsr else float("nan"),
        "n_trials_effective": int(dsr.detail.get("n_trials", -1)) if dsr else -1,
    }


# --------------------------------------------------------------------------- stage (d)
def stage_d(
    bundle: dict[str, pd.DataFrame],
    candidate: str,
    *,
    cap: float,
    risk_aversion: float = 1.0,
    auto_scale_risk_aversion: bool = False,
) -> dict[str, Any]:
    """(d) turnover-constrained MV QP sweep, net of central US costs.

    Same causal rolling ``FactorModel`` as the gate variants; ``max_turnover`` tau sweep plus a
    ``factor_budget_cap`` overlay on the tau=0.3 book. Weights are held flat between monthly
    rebalances and costs are charged on realized turnover. Full-sample (a construction stress,
    not a verdict) — the honest OOS number for this direction is the gate run's.

    ``risk_aversion`` / ``auto_scale_risk_aversion`` (qs-6d25): the historical default
    ``risk_aversion=1.0`` against daily Σ is a corner-solution stress (2-8 names held). Pass
    ``risk_aversion≈1e4-1e5`` or ``auto_scale_risk_aversion=True`` for the scale-correct
    re-adjudication; do not cite corner-regime Sharpes as stage-(d) evidence.
    """
    ctx = risk_context(bundle)
    factor = ctx.factor(candidate)
    idx = ctx.close.index
    assert isinstance(idx, pd.DatetimeIndex)

    variants = [*[f"tau_{t}" for t in STRESS_TAUS], "tau_0.3_budget"]
    prev: dict[str, pd.Series] = {v: pd.Series(dtype=float) for v in variants}
    rows: dict[str, list[tuple[pd.Timestamp, pd.Series]]] = {v: [] for v in variants}
    n_held: dict[str, list[int]] = {v: [] for v in variants}
    failed = 0  # infeasible-or-solver-failed rebalances (fallback: hold the book)

    for i in np.flatnonzero(_month_start(idx)):
        t = idx[i]
        s = factor.iloc[i].dropna()
        if len(s) < 50:
            continue
        model = ctx.model(t)
        if model is None:
            continue
        z = (s - s.mean()) / (s.std() or 1.0)
        z = z[ctx.beta_raw.loc[t].reindex(z.index).notna()]
        if len(z) > OPT_MAX_NAMES:
            z = z.loc[z.abs().nlargest(OPT_MAX_NAMES).index]
        names = z.index.intersection(model.specific_var.dropna().index)
        if len(names) < 50:
            continue
        z = z.reindex(names)
        loadings = ctx.expos["beta"].loc[t].reindex(names).fillna(0.0).to_frame("beta")
        for tau in STRESS_TAUS:
            v = f"tau_{tau}"
            try:
                # NOTE (qs-5qi / qs-6d25): z is a cross-sectional z-score (O(1)) but `model`'s
                # Sigma is a DAILY covariance (diag ~O(1e-4)) -> at risk_aversion=1.0 this is
                # deep in the corner-solution regime. Original "Clarabel fragility" diagnosis
                # was a misdiagnosis; dominant cause is caller-side scale mismatch. Default
                # risk_aversion=1.0 remains available as an explicit corner-stress; qs-6d25
                # re-adjudication passes risk_aversion≈1e4-1e5 or auto_scale_risk_aversion.
                w = constrained_mean_variance(
                    z,
                    model,
                    w_prev=prev[v],
                    max_turnover=tau,
                    date=t,
                    dollar_neutral=True,
                    gross=1.0,
                    risk_aversion=risk_aversion,
                    auto_scale_risk_aversion=auto_scale_risk_aversion,
                )
            except Exception:  # ValueError (infeasible) OR a raw cvxpy SolverError
                # A tight tau from a stale w_prev is genuinely infeasible (see NOTE above) ->
                # "no new target this month" -> hold the book. Counted and reported: a large
                # count would make the tau sweep unreliable, so it must not be swallowed.
                failed += 1
                # NOTE (qs-5qi): reindexing prev[v] onto this month's `names` silently DROPS
                # positions in names that left the universe (survivorship-style truncation, not
                # a liquidation) -- turnover/cost accounting never sees that drop. Acceptable
                # for a construction stress but would understate turnover in a real book path.
                w = prev[v].reindex(names).fillna(0.0)
            rows[v].append((t, w))
            prev[v] = w
            n_held[v].append(int((w.abs() > 1e-8).sum()))
            if tau == 0.3:
                w_cap = factor_budget_cap(w, loadings, cap)
                rows["tau_0.3_budget"].append((t, w_cap))
                prev["tau_0.3_budget"] = w_cap
                n_held["tau_0.3_budget"].append(int((w_cap.abs() > 1e-8).sum()))

    cost_frac = cost_profile("us.stock").one_way_bps("central") / 1e4
    out: dict[str, Any] = {
        "n_rebalances": len(rows["tau_0.3"]),
        "failed_solves": failed,
        "budget_cap": cap,
        "risk_aversion": risk_aversion,
        "auto_scale_risk_aversion": auto_scale_risk_aversion,
    }
    years = max((idx[-1] - idx[0]).days / 365.25, 1e-9)
    for v in variants:
        if not rows[v]:
            continue
        panel = pd.DataFrame({t: x for t, x in rows[v]}).T.reindex(idx).ffill().fillna(0.0)
        held = panel.shift(1)
        gross = (held * ctx.rets.reindex(columns=panel.columns)).sum(axis=1)
        cost = pd.Series(0.0, index=idx)
        prev_w = pd.Series(dtype=float)
        turn_sum = 0.0
        for t, x in rows[v]:
            union = x.index.union(prev_w.index)
            to = float(
                (x.reindex(union).fillna(0.0) - prev_w.reindex(union).fillna(0.0)).abs().sum()
            )
            cost.loc[t] = to * cost_frac
            turn_sum += to
            prev_w = x
        first = rows[v][0][0]
        g = gross.loc[first:]
        held_arr = np.asarray(n_held[v], dtype=float)
        out[v] = {
            "gross_sharpe": _sharpe(g),
            "net_sharpe": _sharpe((gross - cost).loc[first:]),
            "realized_beta_vs_ew_mkt": _beta_vs(g, ctx.mkt),
            "ann_oneway_turnover": _f(turn_sum / years),
            "median_n_held": _f(float(np.median(held_arr))) if len(held_arr) else None,
            "mean_n_held": _f(float(held_arr.mean())) if len(held_arr) else None,
        }
    return out


# --------------------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--start", default="2010-01-01")
    ap.add_argument("--end", default=None)
    ap.add_argument("--ledger-root", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--smoke", action="store_true", help="books + realized beta only, no gates")
    ap.add_argument("--only", default=None, help="comma list of candidate keys")
    ap.add_argument(
        "--stage-d-min-sharpe",
        type=float,
        default=0.15,
        help="only run stage (d) for a candidate whose best OOS gate Sharpe clears this",
    )
    args = ap.parse_args()

    np.random.seed(0)
    data, audit_note = build_data(args.start, args.end)
    bundle = {"close": data["close"], "volume": data["volume"]}
    close = data["close"]
    print(
        f"[data] us.stock PIT panel {close.shape[0]}d x {close.shape[1]} names "
        f"({close.index[0].date()} -> {close.index[-1].date()}); "
        f"dropped artifacts {audit_note['excluded_artifact_names']}; "
        f"{len(audit_note['phantom_offenders_kept'])} whitelisted >50% moves kept",
        flush=True,
    )
    ctx = risk_context(bundle)
    mkt_sharpe = _sharpe(ctx.mkt)
    print(
        f"[data] EW market: Sharpe {mkt_sharpe}, {_f(ctx.mkt.mean() * 252 * 100)} %/yr "
        f"— the tailwind the qs-jms books were short",
        flush=True,
    )

    results: dict[str, Any] = {
        "campaign": "qs-5cu beta-neutral re-test of qs-jms C8/C7/C3",
        "corrects": "qs-jms / PR #375 (REJECT x3 were construction artifacts, not signal)",
        "n_trials": {
            "prior_campaign_qsjms": N_TRIALS_PRIOR,
            "this_round_gate_variants": N_GATE_VARIANTS,
            "this_round_stage_d_budget": N_STAGE_D_BUDGET,
            "charged_per_verdict_run": N_TRIALS_TOTAL,
            "note": (
                "every verdict run is charged the WHOLE two-round campaign; the canonical "
                "run per candidate additionally folds in the qs-jms ledger history "
                "(use_ledger_trials=True), so its effective N is strictly larger"
            ),
        },
        "universe": (
            "SP500 PIT members (EODHD lake incl. delisted -> survivorship-free), "
            f"liquidity_mask ADV>={MIN_ADV_USD / 1e6:.0f}M USD 21d causal"
        ),
        "span": [str(close.index[0].date()), str(close.index[-1].date())],
        "ew_market_sharpe": mkt_sharpe,
        "ew_market_ann_pct": _f(ctx.mkt.mean() * 252 * 100),
        "manual_audit": audit_note,
        "best_params": BEST,
        "candidates": {},
    }

    todo = [k for k in VARIANTS_BY_CANDIDATE if not args.only or k in args.only.split(",")]
    for cand in todo:
        spec = CANDIDATES[cand]
        cand_out: dict[str, Any] = {"variants": {}}
        for variant in VARIANTS_BY_CANDIDATE[cand]:
            t0 = time.time()
            entry: dict[str, Any] = {
                "construction": book_diagnostics(
                    build_book(bundle, candidate=cand, variant=variant), ctx
                )
            }
            if not args.smoke:
                entry["oos"] = _gate_summary(
                    run_experiment(
                        signal_for(cand, variant),
                        bundle,
                        family=f"qs5cu_{cand}_{variant}",
                        lookback=int(spec["lookback"]),
                        holding=HOLDING,
                        n_trials=N_TRIALS_TOTAL,
                        ledger_root=args.ledger_root,
                        market="us.stock",
                        # exact whole-campaign charge; a per-variant family would otherwise
                        # re-charge itself on every re-run (escalation, not honesty)
                        use_ledger_trials=False,
                        exp_id=f"qs5cu_{cand}_{variant}",
                    )
                )
            cand_out["variants"][variant] = entry
            d = entry["construction"]
            print(
                f"[{cand}/{variant}] beta={d['realized_beta_vs_ew_mkt']} "
                f"gross_sr={d['gross_sharpe_fullsample']} net_sr={d['net_sharpe_fullsample']} "
                f"turnover={d['ann_oneway_turnover']} | OOS {entry.get('oos', '(smoke)')} "
                f"[{time.time() - t0:.0f}s]",
                flush=True,
            )

        if args.smoke:
            results["candidates"][cand] = cand_out
            continue

        # canonical verdict in the ORIGINAL qs-jms family, so the cumulative-DSR ledger charges
        # this direction for BOTH rounds (best variant by OOS Sharpe — stated, not hidden).
        best_v = max(
            cand_out["variants"],
            key=lambda v: (
                cand_out["variants"][v]["oos"]["sharpe"]
                if np.isfinite(cand_out["variants"][v]["oos"]["sharpe"])
                else -9e9
            ),
        )
        cand_out["canonical"] = {
            "variant": best_v,
            **_gate_summary(
                run_experiment(
                    signal_for(cand, best_v),
                    bundle,
                    family=f"qsjms_{cand}",  # same direction as round 1 -> history accumulates
                    lookback=int(spec["lookback"]),
                    holding=HOLDING,
                    n_trials=N_TRIALS_TOTAL,
                    ledger_root=args.ledger_root,
                    market="us.stock",
                    use_ledger_trials=True,
                    exp_id=f"qs5cu_{cand}_canonical",
                )
            ),
        }
        print(f"[{cand}] canonical={best_v} -> {cand_out['canonical']}", flush=True)

        best_sr = cand_out["variants"][best_v]["oos"]["sharpe"]
        if best_sr >= args.stage_d_min_sharpe:
            print(f"[{cand}] stage (d) turnover sweep (best OOS {best_sr}) ...", flush=True)
            cand_out["stage_d"] = stage_d(bundle, cand, cap=CAPS[-1])
            print(f"[{cand}] stage_d={cand_out['stage_d']}", flush=True)
        else:
            cand_out["stage_d"] = (
                f"skipped: best beta-neutral OOS Sharpe {best_sr} < {args.stage_d_min_sharpe} "
                "— no non-trivial signal to stress"
            )
        results["candidates"][cand] = cand_out

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=2, default=str))
    print(f"\n[done] wrote {args.out}", flush=True)


if __name__ == "__main__":
    main()
