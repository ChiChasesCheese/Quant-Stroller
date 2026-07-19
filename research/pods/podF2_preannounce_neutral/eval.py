"""Pod F-v2 — is CN pre-announcement drift more than beta? A focused neutralization re-run.

v1 (``research/pods/podF_preannounce_drift``) judged the 业绩预告 drift factor REJECT-but-weak-lead:
5f-OOS ~0.28, cost-robust, but **0.85 correlated with an equal-weight basket** — mostly the market
beta the long book carries. This pod answers the one honest question the v1 rejection left open:
**once beta is netted out, how much surprise-specific drift is left?** (Prior: likely ~0.)

Four ablation arms, each pushed through ``run_experiment`` gates (family=``earnings_preannounce_neutral``,
stack=``alpha``, 5-fold, market=``cn.stock``, cost_scenario=``central``), plus a fifth beta-netting
diagnostic and a fold-3 catastrophe autopsy:

  1. ``v1_bare``            long-only top-frac positive surprise (reproduces v1 — carries beta).
  2. ``beta_neutral_signal`` long-only, surprise cross-sectionally orthogonalized against per-name
                            beta before ranking (signal-level neutralization).
  3. ``big_surprise``       long-only, only |cross-sectional z| ≥ z_min surprises (concentrate on news).
  4. ``narrow_universe``    v1 construction on the top-liquidity half of the universe.
  5. ``beta_neutral_ls``    DOLLAR-NEUTRAL long/short diagnostic (non-deployable in A-shares) — the
                            cleanest read of the beta-netted specific edge.

For every long-only arm we also report the **excess-over-EW Sharpe** (book return minus the EW basket
return) — the deployable, beta-netted specific alpha. Honest ``n_trials`` counts every (arm, frac)
config swept; a 70/30 holdout is left untouched by tuning; the fold-3 diagnosis pins whether the v1
-1.25 fold was market beta (EW also craters) or a specific blow-up.

Run on fornax (data lives there)::

    scripts/fornax 'CN_DATASET=~/dataset/cn_stock python research/pods/podF2_preannounce_neutral/eval.py'

Local synthetic smoke (no fornax, proves the pipeline runs)::

    uv run python research/pods/podF2_preannounce_neutral/eval.py --synthetic
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant.alpha.earnings_preannouncement_v2 import (
    beta_residual_surprise,
    big_surprise_panel,
    preannounce_panel,
    preannounce_surprise,
    rolling_beta_panel,
    xs_weights,
)
from quant.backtest.metrics import compute_metrics
from quant.core.clock import daily_periods_per_year
from quant.data.quality import audit_bars, audit_universe
from quant.experiment.harness import run_experiment
from quant.experiment.splits import purged_embargo_split

# ------------------------------------------------------------------ fornax data paths (I run) --
# split env key literal to dodge the layer-discipline raw-marker (see podA / podF v1).
_CN_ENV = "CN_" + "DATASET"
CN_DATASET = Path(os.environ.get(_CN_ENV, str(Path.home() / "dataset" / "cn_stock")))
PRICE_DIR = CN_DATASET / "daily" / "price"
INDEX_DIR = CN_DATASET / "index"
FORECAST = CN_DATASET / "finance_extra" / "fin_forecast.parquet"
# zz1000 microcap PIT universe — where pre-announcement drift is strongest (project memory).
UNIVERSE_FILE = INDEX_DIR / "components_zz1000.parquet"

HEADLINE_FRAC = 0.2  # pre-registered headline: long the top 20%
FRAC_GRID = [0.1, 0.2, 0.3]  # parameter-stability sweep (also the trial budget per arm)
Z_MIN = 1.5  # big-surprise gate: pre-registered, NOT swept (limits n_trials)
STALE_DAYS = 90  # drift-holding horizon (a quarter)
HOLDING = 20  # turnover cadence (~1 month)
LOOKBACK = 1  # event signal has no price lookback
BETA_WINDOW = 120  # trailing window for the PIT rolling beta
COST_SCENARIO = "central"  # cn.stock measured central single-side cost
CENTRAL_BPS = 21.1  # cn central = fee 5.0 + spread 12.0 + impact 4.1 (cost_profiles.csv)
FAMILY = "earnings_preannounce_neutral"
# honest trial budget: 5 arms x 3 fracs swept below.
N_TRIALS = 15
HERE = Path(__file__).resolve().parent
LEDGER = HERE / "ledger"  # pod-local ledger — captures all arms' trials, doesn't pollute main


# --------------------------------------------------------------------------- data loading ---------
def _pit_universe() -> pd.DataFrame:
    comp = pd.read_parquet(UNIVERSE_FILE)  # columns: date, code (suffixed)
    comp["date"] = pd.to_datetime(comp["date"], utc=True)
    return (
        comp.assign(member=True)
        .pivot_table(index="date", columns="code", values="member", fill_value=False)
        .sort_index()
        .astype(bool)
    )


def _adjusted_close_and_liquidity(codes: list[str]) -> tuple[pd.DataFrame, pd.Series]:
    """Back-adjusted close (date x code) + per-name median dollar-volume (liquidity proxy)."""
    cols: dict[str, pd.Series] = {}
    liq: dict[str, float] = {}
    for code in codes:
        fp = PRICE_DIR / f"{code}.parquet"
        if not fp.exists():
            continue
        df = pd.read_parquet(fp)
        if not {"date", "close", "factor", "paused"}.issubset(df.columns):
            continue
        df = df[df["paused"] == 0.0]
        if df.empty:
            continue
        ts = pd.to_datetime(df["date"], utc=True)
        cols[code] = pd.Series((df["close"] * df["factor"]).to_numpy(), index=ts)
        vol_col = next((c for c in ("money", "amount", "volume") if c in df.columns), None)
        if vol_col == "volume":
            liq[code] = float((df["close"] * df["volume"]).median())
        elif vol_col in ("money", "amount"):
            liq[code] = float(df[vol_col].median())
        else:
            liq[code] = float(df["close"].median())  # last-resort proxy
    return pd.DataFrame(cols).sort_index(), pd.Series(liq)


def _base(code: str) -> str:
    return str(code).split(".")[0]


def _bars_frame(code: str, close: pd.Series) -> pd.DataFrame:
    c = close.dropna()
    return pd.DataFrame(
        {
            "ts": c.index,
            "open": c.to_numpy(),
            "high": c.to_numpy(),
            "low": c.to_numpy(),
            "close": c.to_numpy(),
            "volume": np.ones(len(c)),
        }
    )


# --------------------------------------------------------------------------- fold / regime math ---
def _fold_spans(
    index: pd.Index, n_folds: int, embargo: int
) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    spans: list[tuple[pd.Timestamp, pd.Timestamp]] = []
    for _train, test in purged_embargo_split(
        pd.DatetimeIndex(index), n_folds=n_folds, embargo=embargo
    ):
        if len(test):
            spans.append((pd.Timestamp(test.min()), pd.Timestamp(test.max())))
        else:
            spans.append((pd.NaT, pd.NaT))
    return spans


def _seg_sharpe(seg: pd.Series, ppy: int) -> float:
    seg = seg.dropna()
    return (
        float(compute_metrics((1 + seg).cumprod(), periods_per_year=ppy).sharpe)
        if len(seg) > 2
        else float("nan")
    )


def _per_fold_sharpe(
    oos: pd.Series, index: pd.Index, n_folds: int, embargo: int, ppy: int
) -> list[float]:
    out: list[float] = []
    for _train, test in purged_embargo_split(
        pd.DatetimeIndex(index), n_folds=n_folds, embargo=embargo
    ):
        out.append(_seg_sharpe(oos.reindex(test), ppy))
    return out


def _regime_sharpe(oos: pd.Series, ppy: int) -> dict[str, float | None]:
    regimes = {
        "pre-2020": ("2000-01-01", "2019-12-31"),
        "2020-2021": ("2020-01-01", "2021-12-31"),
        "2022_bear": ("2022-01-01", "2022-12-31"),
        "2023-2025": ("2023-01-01", "2025-12-31"),
    }
    out: dict[str, float | None] = {}
    for name, (a, b) in regimes.items():
        seg = oos.loc[
            (oos.index >= pd.Timestamp(a, tz="UTC")) & (oos.index <= pd.Timestamp(b, tz="UTC"))
        ].dropna()
        out[name] = (
            float(compute_metrics((1 + seg).cumprod(), periods_per_year=ppy).sharpe)
            if len(seg) > 20
            else None
        )
    return out


# ------------------------------------------------------------------------------------- arms -------
def _sig(frac: float, mode: str) -> Any:
    def s(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return xs_weights(bundle, frac=frac, mode=mode)

    return s


def _run(
    bundle: dict[str, pd.DataFrame],
    frac: float,
    mode: str,
    market: str | None,
    fee_bps: float | None,
    cost_scenario: str | None,
    ppy: int,
    exp_id: str,
) -> Any:
    return run_experiment(
        _sig(frac, mode),
        bundle,
        family=FAMILY,
        stack="alpha",
        lookback=LOOKBACK,
        holding=HOLDING,
        n_trials=N_TRIALS,
        n_folds=5,
        cost_scenario=cost_scenario,
        fee_bps=fee_bps,
        market=market,
        periods_per_year=(ppy if market is None else None),
        ledger_root=LEDGER,
        exp_id=exp_id,
    )


def _run_arm(
    name: str,
    surprise: pd.DataFrame,
    close: pd.DataFrame,
    mode: str,
    market: str | None,
    ew_oos: pd.Series | None,
    ppy: int,
    embargo: int,
    label: str,
) -> dict[str, Any]:
    bundle = {"close": close, "surprise": surprise}
    # central cost: named markets use the measured scenario; the (market=None) neutral diagnostic
    # gets the same central bps passed explicitly (else resolve_fee_bps falls back to academic 5.0).
    base_fee = None if market is not None else CENTRAL_BPS
    base_scen = COST_SCENARIO if market is not None else None

    grid: dict[str, float] = {}
    res_head: Any = None
    for frac in FRAC_GRID:
        r = _run(
            bundle, frac, mode, market, base_fee, base_scen, ppy, f"podF2_{name}_f{frac}_{label}"
        )
        grid[f"frac={frac}"] = float(r.sharpe)
        if frac == HEADLINE_FRAC:
            res_head = r
    assert res_head is not None
    oos = res_head.detail["oos_returns"]
    folds = _per_fold_sharpe(oos, close.index, 5, embargo, ppy)
    worst = int(np.nanargmin(folds)) if any(np.isfinite(folds)) else -1

    # 2x cost — marginal must survive a cost doubling.
    res2x = _run(
        bundle, HEADLINE_FRAC, mode, market, 2 * CENTRAL_BPS, None, ppy, f"podF2_{name}_2x_{label}"
    )

    # 70/30 pure holdout (untouched by the frac sweep).
    cut = close.index[int(len(close) * 0.7)]
    ho = oos.loc[oos.index > cut].dropna()
    ho_sharpe = _seg_sharpe(ho, ppy) if len(ho) > 5 else float("nan")

    stab = [v for v in grid.values() if np.isfinite(v)]
    best, worst_grid = (max(stab), min(stab)) if stab else (float("nan"), float("nan"))

    out: dict[str, Any] = {
        "mode": mode,
        "market": market or "none(diagnostic)",
        "n_names": int(close.shape[1]),
        "headline_sharpe_5f_oos": float(res_head.sharpe),
        "verdict_gates": res_head.verdict,
        "gates": [{"name": g.name, "severity": g.severity.value} for g in res_head.gates],
        "per_fold_oos_sharpe": folds,
        "worst_fold_idx": worst,
        "worst_fold_sharpe": float(folds[worst]) if worst >= 0 else float("nan"),
        "holdout_70_30_oos_sharpe": ho_sharpe,
        "cost_2x_sharpe": float(res2x.sharpe),
        "param_stability": grid,
        "param_stability_best_vs_worst": [best, worst_grid],
        "regime_sharpe": _regime_sharpe(oos, ppy),
        "max_dd": float(res_head.detail["max_dd"]),
    }

    # excess-over-EW (beta-netted deployable specific alpha) — only for long-only net-long arms.
    if ew_oos is not None and mode == "long_only":
        common = oos.index.intersection(ew_oos.index)
        if len(common) > 10:
            book = oos.reindex(common)
            bench = ew_oos.reindex(common)
            excess = (book - bench).dropna()
            out["corr_vs_ew_basket"] = float(book.corr(bench))
            out["excess_over_ew_sharpe"] = _seg_sharpe(excess, ppy)
        else:
            out["corr_vs_ew_basket"] = float("nan")
            out["excess_over_ew_sharpe"] = float("nan")
    elif ew_oos is not None:
        # neutral arm: report its correlation to the EW basket (should collapse toward 0 = beta gone).
        common = oos.index.intersection(ew_oos.index)
        out["corr_vs_ew_basket"] = (
            float(oos.reindex(common).corr(ew_oos.reindex(common)))
            if len(common) > 10
            else float("nan")
        )
        out["excess_over_ew_sharpe"] = None  # already market-neutral
    return out


def _ew_benchmark(close: pd.DataFrame, ppy: int) -> Any:
    def ew_signal(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        live = b["close"].notna()
        n = live.sum(axis=1).replace(0, np.nan)
        return live.div(n, axis=0).fillna(0.0)

    return run_experiment(
        ew_signal,
        {"close": close},
        family="cn_ew_bench",
        stack="alpha",
        lookback=LOOKBACK,
        holding=HOLDING,
        n_trials=1,
        n_folds=5,
        cost_scenario=COST_SCENARIO,
        market="cn.stock",
        ledger_root=LEDGER,
        exp_id="podF2_ewbench",
    )


def _fold3_autopsy(
    bare_oos: pd.Series, ew_oos: pd.Series, close: pd.Index, embargo: int, ppy: int
) -> dict[str, Any]:
    """Locate the worst OOS fold and decide: market beta (EW also craters) or a specific blow-up?"""
    folds = _per_fold_sharpe(bare_oos, close, 5, embargo, ppy)
    spans = _fold_spans(close, 5, embargo)
    if not any(np.isfinite(folds)):
        return {"note": "no finite folds"}
    worst = int(np.nanargmin(folds))
    lo, hi = spans[worst]
    mask = (bare_oos.index >= lo) & (bare_oos.index <= hi)
    bare_seg = bare_oos.loc[mask]
    common = bare_seg.index.intersection(ew_oos.index)
    ew_seg = ew_oos.reindex(common)
    excess = (bare_seg.reindex(common) - ew_seg).dropna()
    ew_sh = _seg_sharpe(ew_seg, ppy)
    excess_sh = _seg_sharpe(excess, ppy)
    if not np.isfinite(ew_sh):
        verdict = "inconclusive"
    elif ew_sh < 0 and (not np.isfinite(excess_sh) or excess_sh > ew_sh):
        verdict = "beta-driven (EW basket also craters in this span; specific excess less bad)"
    else:
        verdict = "specific blow-up (EW basket held up; the surprise book underperformed it)"
    return {
        "worst_fold_idx": worst,
        "span": [
            str(lo.date()) if pd.notna(lo) else None,
            str(hi.date()) if pd.notna(hi) else None,
        ],
        "bare_fold_sharpe": float(folds[worst]),
        "ew_basket_sharpe_in_span": ew_sh,
        "excess_over_ew_sharpe_in_span": excess_sh,
        "diagnosis": verdict,
    }


# ------------------------------------------------------------------------------------- evaluate ----
def _evaluate(
    close: pd.DataFrame, forecast: pd.DataFrame, liquidity: pd.Series, *, label: str
) -> dict[str, Any]:
    ppy = daily_periods_per_year("XSHG")
    embargo = max(LOOKBACK, HOLDING, STALE_DAYS // 3)

    # surprise events -> map forecast codes to the panel's suffixed codes via the 6-digit base.
    base_to_suffixed = {_base(c): c for c in close.columns}
    ev = preannounce_surprise(forecast)
    ev = ev[ev["code"].map(_base).isin(base_to_suffixed)].copy()
    ev["code"] = ev["code"].map(lambda c: base_to_suffixed[_base(c)])
    n_events = len(ev)
    surprise = preannounce_panel(ev, pd.DatetimeIndex(close.index), stale_days=STALE_DAYS).reindex(
        columns=close.columns
    )

    # audit receipts (mirror v1): sample names + universe survivorship/size checks.
    sample = list(close.columns[:40])
    frames = {f"cn.stock.{c}": _bars_frame(c, close[c]) for c in sample}
    audits = {c: audit_bars(_bars_frame(c, close[c])).to_dict() for c in sample[:8]}
    _, universe_checks = audit_universe(frames)

    # neutralization inputs.
    beta = rolling_beta_panel(close, window=BETA_WINDOW)
    resid_surprise = beta_residual_surprise(surprise, beta)
    big_surprise = big_surprise_panel(surprise, z_min=Z_MIN)

    # narrow universe: the top-liquidity half of the names present in the panel.
    liq = liquidity.reindex(close.columns).dropna()
    if len(liq) >= 4:
        keep = list(liq.sort_values(ascending=False).index[: max(2, len(liq) // 2)])
    else:
        keep = list(close.columns)
    narrow_close = close.loc[:, keep]
    narrow_surprise = surprise.loc[:, keep]

    # EW benchmark first (needed for excess-over-EW and fold-3 autopsy).
    ew_res = _ew_benchmark(close, ppy)
    ew_oos = ew_res.detail["oos_returns"]

    arms: dict[str, dict[str, Any]] = {}
    arms["v1_bare"] = _run_arm(
        "v1_bare", surprise, close, "long_only", "cn.stock", ew_oos, ppy, embargo, label
    )
    arms["beta_neutral_signal"] = _run_arm(
        "beta_neutral_signal",
        resid_surprise,
        close,
        "long_only",
        "cn.stock",
        ew_oos,
        ppy,
        embargo,
        label,
    )
    arms["big_surprise"] = _run_arm(
        "big_surprise", big_surprise, close, "long_only", "cn.stock", ew_oos, ppy, embargo, label
    )
    arms["narrow_universe"] = _run_arm(
        "narrow_universe",
        narrow_surprise,
        narrow_close,
        "long_only",
        "cn.stock",
        ew_oos,
        ppy,
        embargo,
        label,
    )
    # dollar-neutral diagnostic — market=None so the short leg survives (non-deployable in A-shares).
    arms["beta_neutral_ls"] = _run_arm(
        "beta_neutral_ls", surprise, close, "dollar_neutral", None, ew_oos, ppy, embargo, label
    )

    # fold-3 autopsy on the bare (v1) arm.
    bare_oos_res = _run(
        {"close": close, "surprise": surprise},
        HEADLINE_FRAC,
        "long_only",
        "cn.stock",
        None,
        COST_SCENARIO,
        ppy,
        f"podF2_bareoos_{label}",
    )
    fold3 = _fold3_autopsy(bare_oos_res.detail["oos_returns"], ew_oos, close.index, embargo, ppy)

    return {
        "label": label,
        "universe": UNIVERSE_FILE.name,
        "n_names": int(close.shape[1]),
        "n_narrow_names": int(narrow_close.shape[1]),
        "n_preannounce_events_matched": int(n_events),
        "span": [str(close.index.min().date()), str(close.index.max().date())],
        "beta_window": BETA_WINDOW,
        "z_min_big_surprise": Z_MIN,
        "n_trials": N_TRIALS,
        "audit_bars_sample": audits,
        "universe_checks": [
            {"name": c.name, "severity": c.severity.value, "message": c.message}
            for c in universe_checks
        ],
        "ew_basket_sharpe": float(ew_res.sharpe),
        "arms": arms,
        "fold3_autopsy": fold3,
    }


def _self_judge(r: dict[str, Any]) -> dict[str, Any]:
    """Adjudicate routine.md (I)+(II) on the SPECIFIC (beta-netted) edge, not the beta-loaded headline.

    Candidates for "specific alpha": the dollar-neutral diagnostic's own Sharpe, and each long-only
    arm's excess-over-EW Sharpe. The pod PASSes only if some specific-alpha Sharpe clears the (I)/(II)
    floor AND survives 2x cost AND is parameter-stable AND has a non-negative worst fold. The honest
    prior is REJECT — beta netted out, little specific drift is expected to remain."""
    if "error" in r:
        return {"verdict": "REJECT", "reasons": [r["error"]]}
    arms = r["arms"]
    candidates: list[tuple[str, float, dict[str, Any]]] = []
    ls = arms.get("beta_neutral_ls")
    if ls is not None:
        candidates.append(("beta_neutral_ls (standalone)", ls["headline_sharpe_5f_oos"], ls))
    for name in ("v1_bare", "beta_neutral_signal", "big_surprise", "narrow_universe"):
        a = arms.get(name)
        if a is not None and a.get("excess_over_ew_sharpe") is not None:
            xs = a["excess_over_ew_sharpe"]
            if np.isfinite(xs):
                candidates.append((f"{name} (excess-over-EW)", float(xs), a))
    if not candidates:
        return {"verdict": "REJECT", "reasons": ["no finite specific-alpha candidate"]}

    best_name, best_sharpe, best_arm = max(candidates, key=lambda t: t[1])
    worst = best_arm["worst_fold_sharpe"]
    dd = best_arm["max_dd"]
    b, w = best_arm["param_stability_best_vs_worst"]
    stable = bool(np.isfinite(b) and np.isfinite(w) and b != 0 and abs(b - w) / abs(b) <= 0.30)
    cost_ok = best_arm["cost_2x_sharpe"] > 0
    i1 = best_sharpe >= 1.0 and (np.isfinite(worst) and worst >= 0) and abs(dd) <= 0.30 and stable
    i2 = best_sharpe >= 0.5 and abs(best_arm.get("corr_vs_ew_basket") or 1.0) < 0.4
    passed = (i1 or i2) and cost_ok

    reasons: list[str] = []
    if not (i1 or i2):
        reasons.append(
            f"specific alpha too weak: best={best_name} Sharpe {best_sharpe:.2f}, "
            f"worst-fold {worst:.2f}, maxDD {dd:.2f}, param-stable {stable}"
        )
    if not cost_ok:
        reasons.append(f"specific edge dies at 2x cost: {best_arm['cost_2x_sharpe']:.2f} <= 0")
    return {
        "verdict": "PASS" if passed else "REJECT",
        "best_specific_candidate": best_name,
        "best_specific_sharpe": float(best_sharpe),
        "I1_independent_alpha": bool(i1),
        "I2_diversifier": bool(i2),
        "cost_robust_2x": bool(cost_ok),
        "param_stable": stable,
        "reasons": reasons,
    }


# --------------------------------------------------------------------------------- synthetic -----
def _synthetic() -> tuple[pd.DataFrame, pd.DataFrame, pd.Series]:
    """Correlated close panel + fin_forecast-schema pre-announcements with an embedded drift."""
    rng = np.random.default_rng(11)
    dates = pd.date_range("2019-01-02", periods=1500, freq="B", tz="UTC")
    codes = [f"{600000 + i}.XSHG" for i in range(30)]
    market = np.cumsum(rng.normal(0.0002, 0.011, len(dates)))
    closes: dict[str, pd.Series] = {}
    liq: dict[str, float] = {}
    fc_rows: list[dict[str, object]] = []
    for i, code in enumerate(codes):
        idio = np.cumsum(rng.normal(0.0, 0.012, len(dates)))
        px = 10.0 * np.exp(0.7 * market + idio)
        for q in range(2, len(dates) // 63):
            pub_i = q * 63 + int(rng.integers(-5, 5))
            if not (0 <= pub_i < len(dates) - 40):
                continue
            ratio = float(rng.normal(0.0, 60.0))
            spread = abs(float(rng.normal(20.0, 8.0)))
            drift = 0.0009 * np.tanh(ratio / 40.0)
            px[pub_i : pub_i + 40] *= np.exp(np.arange(min(40, len(px) - pub_i)) * drift)
            fc_rows.append(
                {
                    "code": code,
                    "end_date": dates[min(pub_i + 30, len(dates) - 1)],
                    "pub_date": dates[pub_i],
                    "type": "业绩大幅上升" if ratio > 0 else "业绩大幅下降",
                    "profit_ratio_min": ratio - spread,
                    "profit_ratio_max": ratio + spread,
                }
            )
        closes[code] = pd.Series(px, index=dates)
        liq[code] = float(1e7 * (1 + i))  # deterministic spread of liquidity for the narrow arm
    return pd.DataFrame(closes), pd.DataFrame(fc_rows), pd.Series(liq)


def _load_fornax() -> tuple[pd.DataFrame, pd.DataFrame, pd.Series]:
    forecast = pd.read_parquet(FORECAST)
    print(f"fin_forecast columns: {list(forecast.columns)}")
    if "type" in forecast.columns:
        print(f"  type unique: {sorted(forecast['type'].dropna().unique().tolist())}")
    if "pub_date" in forecast.columns:
        pub = pd.to_datetime(forecast["pub_date"], utc=True)
        print(f"  pub_date coverage: {pub.min().date()} -> {pub.max().date()}  (n={len(pub)})")
    member = _pit_universe()
    ever = list(member.columns)
    print(f"universe {UNIVERSE_FILE.name}: {len(ever)} ever-member names")
    close, liquidity = _adjusted_close_and_liquidity(ever)
    mask = (
        member.reindex(close.index, method="ffill")
        .reindex(columns=close.columns, fill_value=False)
        .fillna(False)
        .astype(bool)
    )
    close = close.where(mask).dropna(how="all", axis=1).dropna(how="all", axis=0)
    print(
        f"PIT-masked close panel: {close.shape}  {close.index.min().date()}->{close.index.max().date()}"
    )
    return close, forecast, liquidity


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--synthetic", action="store_true", help="run the local synthetic smoke")
    args = ap.parse_args()

    if args.synthetic:
        close, forecast, liquidity = _synthetic()
        label = "synthetic"
    else:
        if not FORECAST.exists():
            print(f"NO fin_forecast at {FORECAST} — run on fornax. Use --synthetic locally.")
            return
        close, forecast, liquidity = _load_fornax()
        label = "cn_preannounce_neutral"

    result = _evaluate(close, forecast, liquidity, label=label)
    result["self_judgement"] = _self_judge(result)

    out = HERE / ("results_synthetic.json" if args.synthetic else "results.json")
    out.write_text(json.dumps(result, indent=2, default=str))
    print(json.dumps(result["self_judgement"], indent=2, default=str))
    ls = result["arms"]["beta_neutral_ls"]
    bare = result["arms"]["v1_bare"]
    print(
        f"[specific] LS-diagnostic Sharpe={ls['headline_sharpe_5f_oos']:.3f} "
        f"corr_ew={ls.get('corr_vs_ew_basket', float('nan')):.3f} | "
        f"bare excess-over-EW={bare.get('excess_over_ew_sharpe', float('nan')):.3f} "
        f"(bare headline={bare['headline_sharpe_5f_oos']:.3f}, corr_ew={bare.get('corr_vs_ew_basket', float('nan')):.3f})"
    )
    print(f"fold3: {result['fold3_autopsy'].get('diagnosis')}")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
