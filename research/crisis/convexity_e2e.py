"""Does the crisis state order the tail or the centre — and does the shape matter?

    uv run python research/crisis/convexity_e2e.py

The previous 逃顶 campaign's sharpest post-mortem finding was not that a signal
failed but that a *real* signal was expressed wrongly. Its issuance state moved
the 5th percentile of forward 126-day returns from -2.9% to -34.9% while leaving
the median unchanged. Scaling exposure linearly against something like that means
paying a premium every active day for insurance that only pays in the tail; by
Sharpe it is a structural loss no matter how right the signal is. The stated
lesson was that such effects belong in a convex expression, not a haircut.

``METHODOLOGY.md`` declared that test up front. This script runs it, in three parts:

1. **Which moment does the state order?** Forward-return median vs 5th percentile
   on state-on versus state-off days, pooled across every market. If only the
   tail moves, linear de-risking is the wrong instrument.
2. **Does bending the mapping help?** The same latched state through cash
   mappings of increasing convexity, scored on CVaR and per-event drawdown.
3. **What would the tail actually be worth?** The gap between conditional tails
   translated into the break-even cost of buying protection instead of selling
   exposure — the number that says whether a put overlay is even worth pricing.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from axes import lake_root, warm_start
from crisis_e2e import load_markets, price_axes

from quant.alpha.crisis import latched_state
from quant.alpha.crisis.composite import cash_ratio
from quant.alpha.crisis.exposure import apply_exposure, ma200_exposure, metrics
from quant.alpha.crisis.forensics import find_events

OUT_DIR = Path(__file__).resolve().parent
HORIZONS = (21, 63, 126)
#: Pre-declared, not searched: linear, mildly convex, strongly convex, and a
#: concave control so the comparison has a losing direction as well as a winning one.
CURVATURES = (0.5, 1.0, 2.0, 3.0)


def tail_vs_centre(state: pd.Series, returns: pd.Series) -> list[dict[str, object]]:
    """Forward-return median and 5th percentile, conditional on the state."""
    on = state.reindex(returns.index).fillna(0.0) > 0
    rows = []
    for horizon in HORIZONS:
        forward = returns.fillna(0.0).rolling(horizon).sum().shift(-horizon)
        for label, mask in (("on", on), ("off", ~on)):
            sample = forward[mask].dropna()
            if sample.empty:
                continue
            rows.append(
                {
                    "horizon": horizon,
                    "state": label,
                    "n": len(sample),
                    "median": float(sample.median()),
                    "mean": float(sample.mean()),
                    "p05": float(sample.quantile(0.05)),
                    "p01": float(sample.quantile(0.01)),
                }
            )
    return rows


def main() -> None:
    root = lake_root()
    markets = load_markets(root / "indices")

    tail_rows, curve_rows, event_rows = [], [], []
    for name, close in sorted(markets.items()):
        components = price_axes(close)
        start = warm_start(components, close.index)
        scored = close.loc[start:]
        if len(scored) < 1000:
            continue
        returns = scored.pct_change(fill_method=None)
        latched = latched_state(components, scored.index)
        # Graded latch, rescaled so that a reading at the entry threshold maps to 0
        # and a maximal one to 1. Without the rescale, curvature would be confounded
        # with overall de-risking level: raw top scores sit around 0.3-0.6, so any
        # k>1 would simply cut exposure less and "convex wins" would mean "do less".
        graded_raw = latched_state(components, scored.index, graded=True)
        graded = ((graded_raw - 0.30) / (1.0 - 0.30)).clip(0.0, 1.0).where(graded_raw > 0, 0.0)
        events = find_events(scored, name, min_depth=0.20)

        for row in tail_vs_centre(latched, returns):
            tail_rows.append({"market": name} | row)

        base = ma200_exposure(scored)
        for curvature in CURVATURES:
            exposure = base * (1.0 - cash_ratio(graded, cap=0.6, curvature=curvature))
            net = apply_exposure(returns, exposure, cost_bps=5.0)
            stats = metrics(net)
            curve_rows.append(
                {
                    "market": name,
                    "curvature": curvature,
                    "sharpe": stats["sharpe"],
                    "cagr": stats["cagr"],
                    "cvar05": stats["cvar05"],
                    "max_dd": stats["max_dd"],
                    "avg_exposure": float(exposure.reindex(returns.index).ffill().mean()),
                }
            )
            for event in events:
                leg = net.loc[event.peak : event.trough]
                equity = (1.0 + leg.fillna(0.0)).cumprod()
                event_rows.append(
                    {
                        "market": name,
                        "curvature": curvature,
                        "peak": str(event.peak.date()),
                        "drawdown": float((equity / equity.cummax() - 1.0).min()),
                    }
                )

    tails = pd.DataFrame(tail_rows)
    curves = pd.DataFrame(curve_rows)
    per_event = pd.DataFrame(event_rows)

    print("=== 1. which moment does the state order? (pooled over markets) ===")
    pooled = tails.groupby(["horizon", "state"])[["median", "mean", "p05", "p01"]].mean()
    print(pooled.to_string(float_format=lambda v: f"{v:+.2%}"))

    print("\n  gap (on minus off) — if only the tail moves, linear de-risking is wrong:")
    for horizon in HORIZONS:
        try:
            on = pooled.loc[(horizon, "on")]
            off = pooled.loc[(horizon, "off")]
        except KeyError:
            continue
        print(
            f"    {horizon:>4}d   median {on['median'] - off['median']:+.2%}"
            f"   mean {on['mean'] - off['mean']:+.2%}"
            f"   p05 {on['p05'] - off['p05']:+.2%}   p01 {on['p01'] - off['p01']:+.2%}"
        )

    print("\n=== 2. does bending the cash mapping help? (ma200 x shaped latch) ===")
    summary = curves.groupby("curvature")[
        ["sharpe", "cagr", "cvar05", "max_dd", "avg_exposure"]
    ].mean()
    summary["mean_event_dd"] = per_event.groupby("curvature")["drawdown"].mean()
    print(summary.to_string(float_format=lambda v: f"{v:.4f}"))

    linear = summary.loc[1.0]
    print("\n  vs linear (curvature 1.0):")
    for curvature in CURVATURES:
        if curvature == 1.0:
            continue
        row = summary.loc[curvature]
        print(
            f"    k={curvature:<4} dSharpe {row['sharpe'] - linear['sharpe']:+.4f}"
            f"   dCVaR {row['cvar05'] - linear['cvar05']:+.4%}"
            f"   d(event DD) {row['mean_event_dd'] - linear['mean_event_dd']:+.2%}"
            f"   exposure {row['avg_exposure']:.1%}"
        )

    print("\n=== 3. break-even cost of buying protection instead of selling exposure ===")
    on63 = tails[(tails.horizon == 63) & (tails.state == "on")]
    off63 = tails[(tails.horizon == 63) & (tails.state == "off")]
    tail_gap = float(on63["p05"].mean() - off63["p05"].mean())
    median_gap = float(on63["median"].mean() - off63["median"].mean())
    on_rate = float((tails[tails.state == "on"]["n"].sum()) / max(tails["n"].sum(), 1))
    print(f"  63d forward: tail (p05) gap {tail_gap:+.2%}, median gap {median_gap:+.2%}")
    print(f"  state is on roughly {on_rate:.0%} of days")
    if tail_gap < 0:
        # A 5%-probability event worsening by |tail_gap| is worth about
        # 0.05 * |tail_gap| per active quarter in expectation.
        worth = 0.05 * abs(tail_gap)
        print(
            f"  ⇒ the extra left-tail is worth ~{worth:.2%} of notional per active quarter\n"
            f"    i.e. protection costing more than ~{worth * 4:.2%}/yr while the state is on\n"
            f"    is not worth buying. Compare against real put premia before believing it."
        )
    else:
        print("  ⇒ the state does NOT worsen the tail; a protection overlay has nothing to buy.")

    payload = {
        "curvatures": list(CURVATURES),
        "horizons": list(HORIZONS),
        "tail_vs_centre": pooled.reset_index().replace({np.nan: None}).to_dict(orient="records"),
        "curvature_summary": summary.reset_index()
        .replace({np.nan: None})
        .to_dict(orient="records"),
        "tail_gap_63d": tail_gap,
        "median_gap_63d": median_gap,
        "per_market_tail": tails.replace({np.nan: None}).to_dict(orient="records"),
    }
    out = OUT_DIR / "crisis_convexity_results.json"
    out.write_text(json.dumps(payload, indent=1, default=str))
    print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
