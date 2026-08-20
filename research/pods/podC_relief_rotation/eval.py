"""Pod C — Relief-Gated Relative Rotation (macro/vol/credit-conditioned QQQ-DIA).

Thesis: naked relative momentum between QQQ (growth) and DIA (defensive) is crowded
and decays; the frontier is *conditioning* that rotation on a macro "relief" regime
(VIX rolling over + credit spreads narrowing + curve un-inverting → tilt growth; stress
→ tilt defensive). The whole point of this eval is the **honest gate-vs-baseline
comparison**: the gated book must beat its own ungated twin (``gate_weight=0``) net of
cost, or the conditioning is noise.

Runs the full acceptance battery and writes ``results.json``:
  * audit_bars / audit_universe receipts on QQQ & DIA
  * 5-fold purged/embargo OOS Sharpe per fold (worst fold flagged) via run_experiment
  * gated vs naked-baseline comparison (the increment)
  * 70/30 hold-out, 2x-cost rerun, parameter-stability grid (neighbours ≤30%)
  * regime decomposition (2008 GFC / COVID / 2020-21 / 2022 hike bear / 2023-25)
  * correlation of the gated book vs the baseline and vs QQQ/DIA buy-and-hold
  * honest n_trials (every gate/threshold/lookback config tried)
  * (I)+(II) self-verdict PASS/REJECT

Real data (QQQ/DIA bars via EODHD cache + committed macro store) runs on fornax:

    CN_DATASET=~/dataset/cn_stock PYTHONPATH=src \
      ~/miniconda3/envs/zc/bin/python research/pods/podC_relief_rotation/eval.py

Local end-to-end smoke on synthetic prices + synthetic macro (no network, proves the
pipeline is executable):

    uv run python research/pods/podC_relief_rotation/eval.py --synthetic
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

sys.path.insert(
    0, str(Path(__file__).resolve().parents[3])
)  # make `research.strategies` importable

from quant.backtest.engine import SignalFn
from quant.backtest.metrics import compute_metrics
from quant.backtest.regime import regime_breakdown
from quant.core.cost_model import cost_profile
from quant.core.symbols import Symbol
from quant.data.macro.ingest import macro_panel
from quant.data.macro.store import MacroStore
from quant.data.quality import audit_bars, audit_universe
from quant.experiment.harness import ExperimentResult, run_experiment
from quant.experiment.splits import purged_embargo_split
from quant.macro.indicators import (
    credit_spread_proxy,
    macro_risk_off_score,
    term_spread,
)
from research.strategies.relief_gated_rotation import ReliefGatedRotation

HERE = Path(__file__).resolve().parent
LEDGER = HERE / "ledger"  # pod-local ledger → isolated, deterministic DSR accounting
RESULTS = HERE / "results.json"

GROWTH, DEFENSIVE = "QQQ", "DIA"
START = datetime(2005, 1, 1, tzinfo=UTC)
END = datetime(2025, 12, 31, tzinfo=UTC)
MARKET = "us.stock"
COST_SCENARIO = "conservative"  # ~9.7 bps one-way — the honest strict end for a small propshop
PPY = 252
N_FOLDS = 5

# Macro series the relief gate reads (all committed in market_data/macro).
MACRO_IDS = ["UST10Y", "UST3M", "VIX", "HYG", "LQD"]

# Honest parameter search: baseline + gated grid. n_trials = size of this grid.
LOOKBACKS = (42, 63, 126)
GATE_WEIGHTS = (0.25, 0.5, 0.75)
# 1 baseline (gate off) + |lookbacks| x |gate_weights| gated configs.
N_TRIALS = 1 + len(LOOKBACKS) * len(GATE_WEIGHTS)

# Regime windows. The 5-fold OOS only covers the back half of the sample, so regime
# attribution runs on the full-sample (descriptive) curve — that is where the "defensive
# in stress" claim is actually measurable across 2008 / 2020 / 2022.
REGIMES: dict[str, tuple[str, str]] = {
    "gfc_2008": ("2007-10-01", "2009-03-31"),
    "covid_crash_2020": ("2020-02-01", "2020-04-30"),
    "recovery_2020_21": ("2020-01-01", "2021-12-31"),
    "hike_bear_2022": ("2022-01-01", "2022-12-31"),
    "post_2023_25": ("2023-01-01", "2025-12-31"),
}


# --------------------------------------------------------------------------- data


def _load_real_prices() -> pd.DataFrame:
    """QQQ & DIA daily closes via the EODHD-backed CsvBarStore cache (zero-network on fornax)."""
    from quant.data.ingest import load_bars
    from quant.data.sources.eodhd_eod_src import EODHDEODSource
    from quant.data.storage.csv_store import CsvBarStore

    store = CsvBarStore()
    src = EODHDEODSource()
    cols: dict[str, pd.Series] = {}
    for code in (GROWTH, DEFENSIVE):
        df = load_bars(
            Symbol(market="us", kind="stock", code=code), START, END, source=src, store=store
        )
        if df.empty:
            raise RuntimeError(f"no bars for {code} — run on fornax with EODHD cache")
        cols[code] = df.set_index("ts")["close"]
    return pd.DataFrame(cols).sort_index()


def _load_real_macro(index: pd.DatetimeIndex) -> tuple[pd.Series, pd.Series, pd.Series]:
    """Term spread, VIX, credit proxy from the committed macro store, aligned to ``index``."""
    m = macro_panel(MACRO_IDS, START, END, store=MacroStore()).ffill()
    m = m.reindex(m.index.union(index)).ffill().reindex(index)
    spread = term_spread(m["UST10Y"], m["UST3M"])
    credit = credit_spread_proxy(m["HYG"], m["LQD"])
    return spread, m["VIX"], credit


def _audit_frame(close: pd.DataFrame, code: str) -> pd.DataFrame:
    """Reshape a close column into the OHLCV frame audit_bars expects (ts + o/h/l/c/v)."""
    s = close[code].dropna()
    return pd.DataFrame(
        {
            "ts": s.index,
            "open": s.to_numpy(),
            "high": s.to_numpy(),
            "low": s.to_numpy(),
            "close": s.to_numpy(),
            "volume": np.ones(len(s)),
        }
    )


# ------------------------------------------------------------------- synthetic smoke


def _synthetic() -> tuple[pd.DataFrame, tuple[pd.Series, pd.Series, pd.Series]]:
    """Synthetic QQQ/DIA prices + synthetic macro state — proves the pipeline runs locally.

    Growth outperforms defensive in relief regimes and underperforms in stress, so the gate
    has something real to condition on (smoke, not evidence)."""
    idx = pd.date_range("2005-01-03", "2025-12-31", freq="B", tz="UTC")
    n = len(idx)
    rng = np.random.default_rng(7)
    # a slow risk-off wave in [0, 1] (0 = relief, 1 = stress)
    t = np.linspace(0, 12 * np.pi, n)
    risk_off = 0.5 + 0.45 * np.sin(t) + rng.normal(0, 0.05, n)
    risk_off = np.clip(risk_off, 0.0, 1.0)
    relief = 1.0 - risk_off
    # growth drifts up in relief, down in stress; defensive is steadier
    g_ret = 0.0002 + 0.0009 * (relief - 0.5) + rng.normal(0, 0.011, n)
    d_ret = 0.0003 + 0.0002 * (relief - 0.5) + rng.normal(0, 0.008, n)
    close = pd.DataFrame(
        {
            GROWTH: 100 * np.cumprod(1 + g_ret),
            DEFENSIVE: 100 * np.cumprod(1 + d_ret),
        },
        index=idx,
    )
    # synthetic macro that reproduces the same risk_off wave through the real indicator path
    vix = pd.Series(14 + 22 * risk_off + rng.normal(0, 0.5, n), index=idx)
    spread = pd.Series(
        2.0 - 2.5 * risk_off + rng.normal(0, 0.05, n), index=idx
    )  # inverts in stress
    hyg = pd.Series(80 * np.cumprod(1 - 0.0004 * (risk_off - 0.5)), index=idx)
    lqd = pd.Series(110 * np.cumprod(1 + 0.00005 * rng.normal(0, 1, n)), index=idx)
    credit = credit_spread_proxy(hyg, lqd)
    return close, (spread, vix, credit)


# ---------------------------------------------------------------- strategy → signal


def _signal_fn(strat: ReliefGatedRotation) -> SignalFn:
    def fn(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return strat.target_weights(bundle["close"])

    return fn


def _relief_score(inputs: tuple[pd.Series, pd.Series, pd.Series]) -> pd.Series:
    spread, vix, credit = inputs
    return macro_risk_off_score(spread, vix, credit)


def _make_strat(
    inputs: tuple[pd.Series, pd.Series, pd.Series],
    *,
    gate_weight: float,
    lookback: int,
) -> ReliefGatedRotation:
    score = None if gate_weight == 0.0 else _relief_score(inputs)
    return ReliefGatedRotation(
        score,
        growth_col=GROWTH,
        defensive_col=DEFENSIVE,
        lookback=lookback,
        gate_weight=gate_weight,
    )


# ------------------------------------------------------------------ eval mechanics


def _per_fold_sharpes(oos: pd.Series, index: pd.DatetimeIndex, embargo: int) -> list[float]:
    """Reconstruct the engine's fold boundaries and Sharpe the OOS slice inside each."""
    out: list[float] = []
    for _train, test in purged_embargo_split(index, n_folds=N_FOLDS, embargo=embargo):
        seg = oos.reindex(test).dropna()
        if len(seg) < 5:
            out.append(float("nan"))
            continue
        out.append(float(compute_metrics((1 + seg).cumprod(), periods_per_year=PPY).sharpe))
    return out


def _full_sample_returns(strat: ReliefGatedRotation, close: pd.DataFrame, fee: float) -> pd.Series:
    """Causal full-sample daily book returns (weights.shift(1) x asset returns - turnover x fee).

    In-sample and descriptive — used ONLY for regime attribution, never as a fitness gate."""
    w = strat.target_weights(close).shift(1).reindex(close.index).fillna(0.0)
    rets = close.pct_change(fill_method=None).reindex(columns=w.columns)
    dw = w.diff().abs().fillna(0.0)
    return (w * rets).sum(axis=1) - dw.sum(axis=1) * fee


def _manual_oos_7030(
    strat: ReliefGatedRotation, close: pd.DataFrame, fee: float
) -> dict[str, float]:
    """Single 70/30 train/test hold-out, engine-identical math on the tail 30%."""
    split = int(len(close) * 0.7)
    test_idx = close.index[split:]
    w = strat.target_weights(close).shift(1).reindex(close.index).fillna(0.0)
    rets = close.pct_change(fill_method=None).reindex(columns=w.columns)
    dw = w.diff().abs().fillna(0.0)
    port = ((w * rets).sum(axis=1) - dw.sum(axis=1) * fee).reindex(test_idx).dropna()
    m = compute_metrics((1 + port).cumprod(), periods_per_year=PPY)
    return {"sharpe": float(m.sharpe), "max_dd": float(m.max_drawdown), "n_days": len(port)}


def _run(
    close: pd.DataFrame,
    inputs: tuple[pd.Series, pd.Series, pd.Series],
    *,
    gate_weight: float,
    lookback: int,
    fee_bps: float | None,
    cost_scenario: str | None,
    tag: str,
) -> tuple[ExperimentResult, list[float]]:
    strat = _make_strat(inputs, gate_weight=gate_weight, lookback=lookback)
    embargo = max(lookback, strat.holding)
    res = run_experiment(
        _signal_fn(strat),
        {"close": close},
        family="relief_gated_rotation",
        lookback=lookback,
        holding=strat.holding,
        n_trials=N_TRIALS,
        ledger_root=LEDGER,
        market=MARKET,
        cost_scenario=cost_scenario,
        fee_bps=fee_bps,
        n_folds=N_FOLDS,
        stack="overlay",  # a regime overlay on a relative-value book
        exp_id=f"podC_{tag}",
    )
    folds = _per_fold_sharpes(res.detail["oos_returns"], close.index, embargo)
    return res, folds


def _regime_table(strat: ReliefGatedRotation, close: pd.DataFrame, fee: float) -> dict[str, Any]:
    curve = _full_sample_returns(strat, close, fee)
    bd = regime_breakdown(curve, REGIMES)
    return {
        name: {
            "sharpe": _num(row["sharpe"]),
            "total_return": _num(row["total_return"]),
            "max_drawdown": _num(row["max_drawdown"]),
            "n_days": int(row["n_days"]),
        }
        for name, row in bd.iterrows()
    }


def _num(x: Any) -> float:
    v = float(x)
    return v if np.isfinite(v) else float("nan")


# ----------------------------------------------------------------------- driver


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--synthetic", action="store_true", help="run local smoke on synthetic data")
    args = ap.parse_args()

    if args.synthetic:
        close, inputs = _synthetic()
        data_mode = "synthetic"
    else:
        close = _load_real_prices()
        inputs = _load_real_macro(pd.DatetimeIndex(close.index))
        data_mode = "real"

    # ---- data audit (hard gate: FAIL → unusable)
    frames = {f"us.stock.{c}": _audit_frame(close, c) for c in (GROWTH, DEFENSIVE)}
    reports = {s: audit_bars(df, symbol=Symbol.parse(s)).to_dict() for s, df in frames.items()}
    _, universe_checks = audit_universe(frames)
    any_fail = any(r["worst"] == "fail" for r in reports.values())

    fee_base = cost_profile(MARKET).one_way_bps(COST_SCENARIO)  # bps

    # ---- parameter-stability grid (every config counted in n_trials)
    grid: dict[str, dict[str, Any]] = {}
    for lb in LOOKBACKS:
        for gw in GATE_WEIGHTS:
            res, folds = _run(
                close,
                inputs,
                gate_weight=gw,
                lookback=lb,
                fee_bps=None,
                cost_scenario=COST_SCENARIO,
                tag=f"gw{int(gw * 100)}_lb{lb}",
            )
            grid[f"gate={gw}_lb={lb}"] = {
                "sharpe": _num(res.sharpe),
                "worst_fold": _num(min(folds)) if folds else float("nan"),
                "fold_sharpes": [_num(f) for f in folds],
                "max_dd": _num(res.detail["max_dd"]),
                "verdict": res.verdict,
            }

    # pick the config with the best 5-fold OOS Sharpe (search accounted for by DSR n_trials)
    best_key = max(grid, key=lambda k: grid[k]["sharpe"])
    best_gw = float(best_key.split("_")[0].split("=")[1])
    best_lb = int(best_key.split("=")[-1])

    # ---- naked baseline (gate off) with the chosen lookback — the increment reference
    base_res, base_folds = _run(
        close,
        inputs,
        gate_weight=0.0,
        lookback=best_lb,
        fee_bps=None,
        cost_scenario=COST_SCENARIO,
        tag=f"baseline_lb{best_lb}",
    )
    gated_res, gated_folds = _run(
        close,
        inputs,
        gate_weight=best_gw,
        lookback=best_lb,
        fee_bps=None,
        cost_scenario=COST_SCENARIO,
        tag=f"gated_lb{best_lb}",
    )

    # ---- 2x cost rerun on the chosen gated config
    gated_2x, folds_2x = _run(
        close,
        inputs,
        gate_weight=best_gw,
        lookback=best_lb,
        fee_bps=2.0 * fee_base,
        cost_scenario=None,
        tag=f"gated2x_lb{best_lb}",
    )

    # ---- 70/30 hold-out (chosen gated config)
    best_strat = _make_strat(inputs, gate_weight=best_gw, lookback=best_lb)
    holdout = _manual_oos_7030(best_strat, close, fee_base / 1e4)

    # ---- regime decomposition (full-sample descriptive curve)
    regime = _regime_table(best_strat, close, fee_base / 1e4)

    # ---- correlations: gated vs baseline OOS + vs QQQ/DIA buy-and-hold
    gated_oos = gated_res.detail["oos_returns"]
    base_oos = base_res.detail["oos_returns"]
    common = gated_oos.index.intersection(base_oos.index)
    asset_rets = close.pct_change(fill_method=None).reindex(common)
    corr_frame = pd.DataFrame(
        {
            "gated": gated_oos.reindex(common),
            "baseline": base_oos.reindex(common),
            f"{GROWTH}_bh": asset_rets[GROWTH],
            f"{DEFENSIVE}_bh": asset_rets[DEFENSIVE],
        }
    )
    corr = corr_frame.corr()
    correlations = {
        "gated_vs_baseline": _num(corr.loc["gated", "baseline"]),
        f"gated_vs_{GROWTH}_bh": _num(corr.loc["gated", f"{GROWTH}_bh"]),
        f"gated_vs_{DEFENSIVE}_bh": _num(corr.loc["gated", f"{DEFENSIVE}_bh"]),
    }

    # ---- increment: gate vs baseline
    increment = {
        "gated_sharpe": _num(gated_res.sharpe),
        "baseline_sharpe": _num(base_res.sharpe),
        "delta_sharpe": _num(gated_res.sharpe - base_res.sharpe),
        "gated_worst_fold": _num(min(gated_folds)) if gated_folds else float("nan"),
        "baseline_worst_fold": _num(min(base_folds)) if base_folds else float("nan"),
        "gate_adds_value": bool(gated_res.sharpe > base_res.sharpe),
    }

    # ---- parameter stability: best vs neighbours (deviation ≤ 30% → stable)
    best_sharpe = grid[best_key]["sharpe"]
    neighbour_dev = []
    for k, v in grid.items():
        if k == best_key or not np.isfinite(v["sharpe"]) or best_sharpe == 0:
            continue
        neighbour_dev.append(abs(v["sharpe"] - best_sharpe) / abs(best_sharpe))
    max_dev = max(neighbour_dev) if neighbour_dev else float("nan")

    # ---- (I)+(II) self-verdict
    gated_worst = increment["gated_worst_fold"]
    max_dd = abs(_num(gated_res.detail["max_dd"]))
    cost_2x_sharpe = _num(gated_2x.sharpe)
    hike_sharpe = regime.get("hike_bear_2022", {}).get("sharpe", float("nan"))
    verdict, reasons = _self_verdict(
        gated_sharpe=increment["gated_sharpe"],
        gated_worst=gated_worst,
        max_dd=max_dd,
        gate_adds=increment["gate_adds_value"],
        corr_baseline=correlations["gated_vs_baseline"],
        cost_2x_sharpe=cost_2x_sharpe,
        param_stable=(np.isfinite(max_dev) and max_dev <= 0.30),
        hike_sharpe=hike_sharpe,
    )

    out: dict[str, Any] = {
        "pod": "C",
        "family": "relief_gated_rotation",
        "stack": "overlay",
        "data_mode": data_mode,
        "universe": [GROWTH, DEFENSIVE],
        "market": MARKET,
        "cost_scenario": COST_SCENARIO,
        "one_way_bps": round(fee_base, 3),
        "n_trials": N_TRIALS,
        "n_trials_note": (
            f"1 baseline (gate off) + {len(LOOKBACKS)}x{len(GATE_WEIGHTS)} gated configs "
            "(lookback x gate_weight grid); best-by-OOS selected, DSR haircut charges the search"
        ),
        "audit_bars": reports,
        "audit_universe_checks": [
            {"name": c.name, "severity": c.severity.value, "message": c.message}
            for c in universe_checks
        ],
        "data_quality_fail": any_fail,
        "chosen_config": {"gate_weight": best_gw, "lookback": best_lb},
        "gated_vs_baseline": increment,
        "fold_sharpes_gated": [_num(f) for f in gated_folds],
        "worst_fold_gated": gated_worst,
        "holdout_70_30": holdout,
        "cost_2x": {"sharpe": cost_2x_sharpe, "fold_sharpes": [_num(f) for f in folds_2x]},
        "param_stability": {
            "grid": grid,
            "best": best_key,
            "max_neighbour_deviation": _num(max_dev),
            "stable_within_30pct": bool(np.isfinite(max_dev) and max_dev <= 0.30),
        },
        "regime_breakdown": regime,
        "correlations": correlations,
        "self_verdict": {"verdict": verdict, "reasons": reasons},
    }
    RESULTS.write_text(json.dumps(out, indent=2, default=str) + "\n")
    print(json.dumps(out, indent=2, default=str))
    print(f"\n[podC] verdict={verdict}  written → {RESULTS}")


def _self_verdict(
    *,
    gated_sharpe: float,
    gated_worst: float,
    max_dd: float,
    gate_adds: bool,
    corr_baseline: float,
    cost_2x_sharpe: float,
    param_stable: bool,
    hike_sharpe: float,
) -> tuple[str, list[str]]:
    """Apply routine.md (I)+(II). Gate value is the headline: no increment → REJECT."""
    reasons: list[str] = []
    # (I) core evidence
    core_alpha = (
        np.isfinite(gated_sharpe)
        and gated_sharpe >= 1.0
        and np.isfinite(gated_worst)
        and gated_worst >= 0.0
        and max_dd <= 0.30
        and param_stable
    )
    core_diversifier = np.isfinite(gated_sharpe) and gated_sharpe >= 0.5 and corr_baseline < 0.4
    if core_alpha:
        reasons.append("(I.1) independent alpha: gated OOS Sharpe ≥ 1.0, worst fold ≥ 0, DD ≤ 30%")
    elif core_diversifier:
        reasons.append("(I.2) diversifier: gated Sharpe ≥ 0.5 and corr < 0.4 vs baseline")
    else:
        reasons.append("(I) FAIL: neither ≥1.0-Sharpe alpha nor ≥0.5-Sharpe low-corr diversifier")

    # (II) gates
    if not gate_adds:
        reasons.append(
            "(II) FAIL: gate adds no increment over the naked baseline — conditioning is noise"
        )
    if not (np.isfinite(cost_2x_sharpe) and cost_2x_sharpe > 0):
        reasons.append("(II) FAIL: does not survive 2x cost")
    if not param_stable:
        reasons.append("(II) FAIL: parameter-unstable (neighbour deviation > 30%)")
    if np.isfinite(gated_worst) and gated_worst < 0:
        reasons.append(f"(II) FAIL: worst fold catastrophic ({gated_worst:.2f})")

    passed = (
        (core_alpha or core_diversifier)
        and gate_adds
        and np.isfinite(cost_2x_sharpe)
        and cost_2x_sharpe > 0
        and param_stable
        and not (np.isfinite(gated_worst) and gated_worst < 0)
    )
    return ("PASS" if passed else "REJECT"), reasons


if __name__ == "__main__":
    main()
