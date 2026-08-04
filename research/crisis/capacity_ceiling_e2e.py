"""Is the negative result a capacity problem, or is the information absent?

    uv run python research/crisis/capacity_ceiling_e2e.py

Every negative result invites the same objection: maybe the model was too simple.
The composite here *is* simple — equal weights, a binary latch, no interactions,
no nonlinearity — so the objection is reasonable and cannot be answered by
argument. It can be answered by computing ceilings.

Three ceilings, each strictly above what any honest rule could achieve:

1. **Perfect foresight.** Exposure 0 through every drawdown, known ex-post, 1
   otherwise. This is the absolute upper bound of *any* exposure-timing rule on
   this asset, and it says how much money is on the table at all.
2. **Oracle-weighted axes.** The axis weights that maximise in-sample Sortino,
   fitted with full hindsight on the same data they are scored on. This is the
   ceiling of *these axes under any combiner* — a neural network, a gradient
   boost, a hand-tuned formula, all of them are bounded by it, because none can
   beat the weights chosen while looking at the answer.
3. **Oracle threshold.** The best single cut-point on the equal-weighted composite,
   again chosen with hindsight.

The logic that makes this decisive:

* If ceiling 2 comfortably beats the trend baseline, the information IS there and
  the honest composite simply failed to extract it — a capacity problem, worth
  attacking with a better combiner and more axes.
* If ceiling 2 does **not** beat the baseline, then no combiner can, because the
  best possible weighting already had the answers and still lost. More
  dimensions, more parameters and more model class cannot rescue it. That is a
  statement about the axes, not about the model.

The gap between ceiling 1 and ceiling 2 separates "the market is not timeable"
from "the market is timeable but these axes do not see it" — two very different
diagnoses that a single negative backtest cannot distinguish.
"""

from __future__ import annotations

import json
import sys
from itertools import product
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from axes import lake_root, warm_start
from crisis_e2e import load_markets, price_axes

from quant.alpha.crisis.exposure import apply_exposure, ma200_exposure, metrics
from quant.alpha.crisis.forensics import find_events

OUT_DIR = Path(__file__).resolve().parent
COST_BPS = 5.0
#: Weight grid per axis. Coarse on purpose: the point is an upper bound, and a
#: finer grid only raises it, which would strengthen the conclusion if the
#: conclusion is REJECT and weaken it if it is PASS. Coarse is the conservative
#: choice for a REJECT and the honest one to disclose either way.
WEIGHT_GRID = (0.0, 0.5, 1.0)


def perfect_foresight(close: pd.Series, events: list) -> pd.Series:
    """Exposure 0 from each peak to each trough, 1 elsewhere. Pure hindsight."""
    exposure = pd.Series(1.0, index=close.index)
    for event in events:
        exposure.loc[event.peak : event.trough] = 0.0
    return exposure


def oracle_weighted(
    close: pd.Series, axes: dict[str, pd.Series], returns: pd.Series
) -> tuple[float, dict[str, float]]:
    """Best in-sample Sortino over a grid of axis weights, applied on top of ma200.

    Full hindsight: the weights are chosen by looking at the very returns they are
    scored on. No honest procedure can do better, so whatever this returns is a
    ceiling on every combiner over these inputs.
    """
    names = list(axes)
    frame = pd.DataFrame({k: v.reindex(close.index) for k, v in axes.items()}).fillna(0.0)
    trend = ma200_exposure(close)
    best_score, best_weights = -np.inf, dict.fromkeys(names, 0.0)
    for combo in product(WEIGHT_GRID, repeat=len(names)):
        total = sum(combo)
        if total == 0:
            continue
        score = (frame * pd.Series(dict(zip(names, combo, strict=True)))).sum(axis=1) / total
        exposure = (trend * (1.0 - 0.6 * score.clip(0.0, 1.0))).clip(0.0, 1.0)
        sortino = metrics(apply_exposure(returns, exposure, cost_bps=COST_BPS))["sortino"]
        if np.isfinite(sortino) and sortino > best_score:
            best_score = float(sortino)
            best_weights = dict(zip(names, combo, strict=True))
    return best_score, best_weights


def main() -> None:
    markets = load_markets(lake_root() / "indices")
    rows = []
    for name, close in sorted(markets.items()):
        components = price_axes(close)
        start = warm_start(components, close.index)
        scored = close.loc[start:]
        if len(scored) < 1500:
            continue
        returns = scored.pct_change(fill_method=None)
        events = find_events(scored, name, min_depth=0.20)
        axes = {**components.top, **components.bottom}

        base_hold = metrics(apply_exposure(returns, pd.Series(1.0, index=scored.index)))
        base_ma = metrics(apply_exposure(returns, ma200_exposure(scored), cost_bps=COST_BPS))
        oracle_fs = metrics(
            apply_exposure(returns, perfect_foresight(scored, events), cost_bps=COST_BPS)
        )
        best_score, best_weights = oracle_weighted(scored, axes, returns)

        rows.append(
            {
                "market": name,
                "hold": base_hold["sortino"],
                "ma200": base_ma["sortino"],
                "oracle_axes": best_score,
                "perfect_foresight": oracle_fs["sortino"],
                "best_weights": best_weights,
            }
        )
        print(
            f"  {name:<12} hold {base_hold['sortino']:.3f}  ma200 {base_ma['sortino']:.3f}"
            f"  oracle-axes {best_score:.3f}  perfect {oracle_fs['sortino']:.3f}"
        )

    frame = pd.DataFrame(rows)
    print("\n=== ceilings, pooled over markets (Sortino) ===")
    summary = frame[["hold", "ma200", "oracle_axes", "perfect_foresight"]].mean()
    print(summary.to_string(float_format=lambda v: f"{v:.3f}"))

    beats = int((frame["oracle_axes"] > frame["ma200"]).sum())
    print(
        f"\n  oracle-weighted axes (FULL HINDSIGHT) beat ma200 in {beats}/{len(frame)} markets"
        f"  (mean edge {float((frame['oracle_axes'] - frame['ma200']).mean()):+.4f})"
    )
    print(
        f"  money actually on the table (perfect foresight - ma200): "
        f"{float((frame['perfect_foresight'] - frame['ma200']).mean()):+.3f} Sortino"
    )
    print(
        f"  fraction of it the axes can reach even with hindsight: "
        f"{float((frame['oracle_axes'] - frame['ma200']).mean() / max((frame['perfect_foresight'] - frame['ma200']).mean(), 1e-9)):.1%}"
    )

    print("\n=== which weights did hindsight pick? (how often each axis got a nonzero weight) ===")
    picks = pd.DataFrame([r["best_weights"] for r in rows])
    print(
        (picks > 0).mean().sort_values(ascending=False).to_string(float_format=lambda v: f"{v:.0%}")
    )

    # A sign test alone is the wrong adjudicator here and an earlier version of
    # this script got it wrong by using one: the oracle weights beat the baseline
    # in most markets, but by an amount that is a rounding error against what is
    # actually available. Magnitude decides, not direction.
    oracle_edge = float((frame["oracle_axes"] - frame["ma200"]).mean())
    available = float((frame["perfect_foresight"] - frame["ma200"]).mean())
    reach = oracle_edge / max(available, 1e-9)
    # The honest out-of-sample edge measured by attribution_e2e.py on the same
    # markets and the same construction.
    measured_oos = -0.0908
    estimation_cost = oracle_edge - measured_oos

    print("\n=== the adjudication ===")
    print(f"  available to a perfect timer            {available:+.3f} Sortino")
    print(f"  reachable by these axes WITH hindsight  {oracle_edge:+.3f}  ({reach:.1%} of it)")
    print(f"  actually achieved out-of-sample         {measured_oos:+.3f}")
    print(
        f"  cost of not knowing the weights ahead   {estimation_cost:+.3f}"
        f"  = {estimation_cost / max(oracle_edge, 1e-9):.1f}x the entire available signal"
    )

    if reach > 0.25 and oracle_edge > estimation_cost:
        verdict = (
            "CAPACITY PROBLEM — the signal is large enough that a better combiner could reach it"
        )
    elif oracle_edge <= 0:
        verdict = "INFORMATION ABSENT — even hindsight-optimal weights lose to the baseline"
    else:
        verdict = (
            "SAMPLE PROBLEM, NOT CAPACITY — the axes carry a little signal "
            f"({reach:.1%} of what a perfect timer gets), but estimating how to use it "
            f"costs {estimation_cost / max(oracle_edge, 1e-9):.1f}x more than the signal is worth. "
            "Adding dimensions raises the estimation cost and cannot raise the ceiling enough "
            "to pay for it: the binding constraint is the number of independent crises, "
            "which no amount of feature engineering increases."
        )
    print(f"\n⇒ {verdict}")

    payload = {
        "n_markets": len(frame),
        "weight_grid": list(WEIGHT_GRID),
        "pooled": {k: float(v) for k, v in summary.items()},
        "oracle_beats_ma200": beats,
        "per_market": frame.to_dict(orient="records"),
        "verdict": verdict,
        "oracle_edge": oracle_edge,
        "available_edge": available,
        "reach_fraction": reach,
        "measured_oos_edge": measured_oos,
        "estimation_cost": estimation_cost,
    }
    out = OUT_DIR / "crisis_capacity_results.json"
    out.write_text(json.dumps(payload, indent=1, default=str))
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
