"""Which axes actually carry the signal — scored on Sortino, selected out-of-sample.

    uv run python research/crisis/attribution_e2e.py

This answers a different question from the rest of the campaign, and a better-posed
one. Earlier scripts asked "does the composite reduce crisis-window drawdown"; this
asks **"does an exposure overlay on one index plus cash improve risk-adjusted
return, and which axes are responsible"** — which is the question an allocator
actually has.

Three design decisions carry the result:

1. **Sortino is the primary metric, not Sharpe and not drawdown.** Sharpe punishes
   upside volatility exactly as hard as downside, which is the wrong scorer for a
   rule whose entire purpose is to cut the left tail while staying long the right
   one. Drawdown, the metric the earlier scripts led with, is the easiest of the
   three to improve — any reduction in exposure improves it — so leading with it
   flatters every overlay ever built. Both are still reported: a rule that wins on
   Sortino and loses on Sharpe suppressed upside too, and that must be visible.

2. **Contribution is leave-one-axis-out, not fitted weights.** Removing an axis and
   re-measuring says what it was worth without ever solving for a coefficient, so
   it spends no degrees of freedom on the answer.

3. **The axis *selection* is itself validated out-of-sample.** Ranking axes on all
   34 markets and then reporting the winner's performance on those same 34 markets
   is the classic selection-overfit: the ranking already saw the answer. So the
   selection is redone inside a leave-one-market-out loop — rank on 33 markets,
   apply the winning subset to the 34th, and score only that. That number is the
   honest one, and it is usually much worse than the in-sample version. Reporting
   the gap between them is the point.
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

from quant.alpha.crisis import CrisisComponents, latched_state
from quant.alpha.crisis.composite import cash_ratio
from quant.alpha.crisis.exposure import apply_exposure, ma200_exposure, metrics, vol_target_exposure

OUT_DIR = Path(__file__).resolve().parent
CASH_CAP = 0.6
COST_BPS = 5.0
PRIMARY = "sortino"


def build(close: pd.Series) -> tuple[pd.Series, CrisisComponents, pd.Timestamp]:
    components = price_axes(close)
    start = warm_start(components, close.index)
    return close.loc[start:], components, start


def overlay_exposure(
    components: CrisisComponents, dates: pd.DatetimeIndex, close: pd.Series, drop: str | None = None
) -> pd.Series:
    """Trend rule scaled by the crisis latch, optionally with one axis removed."""
    top = {k: v for k, v in components.top.items() if k != drop}
    bottom = {k: v for k, v in components.bottom.items() if k != drop}
    if len(top) + len(bottom) < 3:
        return ma200_exposure(close)
    latched = latched_state(CrisisComponents(top=top, bottom=bottom), dates)
    return (ma200_exposure(close) * (1.0 - cash_ratio(latched, cap=CASH_CAP))).clip(0.0, 1.0)


def score_market(name: str, close: pd.Series) -> dict[str, object] | None:
    scored, components, _ = build(close)
    if len(scored) < 1500:
        return None
    returns = scored.pct_change(fill_method=None)
    axes = list(components.top) + list(components.bottom)

    policies: dict[str, pd.Series] = {
        "buy_and_hold": pd.Series(1.0, index=scored.index),
        "ma200": ma200_exposure(scored),
        "vol_target": vol_target_exposure(scored),
        "full": overlay_exposure(components, scored.index, scored),
    }
    for axis in axes:
        policies[f"drop.{axis}"] = overlay_exposure(components, scored.index, scored, drop=axis)

    out: dict[str, object] = {"market": name, "n_obs": len(scored)}
    scores = {}
    for label, exposure in policies.items():
        stats = metrics(apply_exposure(returns, exposure, cost_bps=COST_BPS))
        scores[label] = stats
    out["scores"] = scores
    # contribution of an axis = how much the metric falls when it is removed
    out["contribution"] = {
        axis: {
            m: scores["full"][m] - scores[f"drop.{axis}"][m]
            for m in ("sortino", "sharpe", "max_dd", "cagr")
        }
        for axis in axes
    }
    out["axes"] = axes
    return out


def subset_exposure(
    components: CrisisComponents, dates: pd.DatetimeIndex, close: pd.Series, keep: list[str]
) -> pd.Series:
    top = {k: v for k, v in components.top.items() if k in keep}
    bottom = {k: v for k, v in components.bottom.items() if k in keep}
    if len(top) + len(bottom) < 3:
        return ma200_exposure(close)
    latched = latched_state(CrisisComponents(top=top, bottom=bottom), dates)
    return (ma200_exposure(close) * (1.0 - cash_ratio(latched, cap=CASH_CAP))).clip(0.0, 1.0)


def main() -> None:
    markets = load_markets(lake_root() / "indices")
    results = [r for r in (score_market(n, c) for n, c in sorted(markets.items())) if r]
    axes = results[0]["axes"]  # type: ignore[index]

    print(f"markets: {len(results)}   axes: {axes}\n")

    print("=== 1. does the overlay improve risk-adjusted return at all? (pooled means) ===")
    rows = []
    for label in ("buy_and_hold", "ma200", "vol_target", "full"):
        agg = {
            m: float(np.mean([r["scores"][label][m] for r in results]))  # type: ignore[index]
            for m in ("cagr", "sharpe", "sortino", "calmar", "max_dd")
        }
        rows.append({"policy": label} | agg)
    table = pd.DataFrame(rows).set_index("policy")
    print(table.to_string(float_format=lambda v: f"{v:.3f}"))

    beat = sum(
        1
        for r in results
        if r["scores"]["full"][PRIMARY] > r["scores"]["ma200"][PRIMARY]  # type: ignore[index]
    )
    print(f"\n  full overlay beats ma200 on {PRIMARY} in {beat}/{len(results)} markets")

    print("\n=== 2. leave-one-axis-out contribution (mean over markets) ===")
    contrib_rows = []
    for axis in axes:
        vals = {
            m: np.array([r["contribution"][axis][m] for r in results])  # type: ignore[index]
            for m in ("sortino", "sharpe", "max_dd", "cagr")
        }
        contrib_rows.append(
            {
                "axis": axis,
                "d_sortino": float(vals["sortino"].mean()),
                "d_sharpe": float(vals["sharpe"].mean()),
                "d_maxdd": float(vals["max_dd"].mean()),
                "d_cagr": float(vals["cagr"].mean()),
                "positive_in": int((vals["sortino"] > 0).sum()),
                "of": len(results),
            }
        )
    contrib = pd.DataFrame(contrib_rows).sort_values("d_sortino", ascending=False)
    print(contrib.to_string(index=False, float_format=lambda v: f"{v:+.4f}"))
    print("  (positive d_sortino = removing the axis HURTS, i.e. the axis earns its place)")

    print("\n=== 3. is the axis SELECTION itself out-of-sample? (leave-one-market-out) ===")
    print("  rank axes on 33 markets, apply the winning subset to the 34th, score only that.")
    loo_rows = []
    for held in results:
        others = [r for r in results if r["market"] != held["market"]]
        ranked = sorted(
            axes,
            key=lambda a: float(np.mean([r["contribution"][a]["sortino"] for r in others])),  # type: ignore[index]
            reverse=True,
        )
        keep = [
            a
            for a in ranked
            if float(np.mean([r["contribution"][a]["sortino"] for r in others])) > 0
        ]  # type: ignore[index]
        if len(keep) < 3:
            keep = ranked[:3]
        close = markets[str(held["market"])]
        scored, components, _ = build(close)
        returns = scored.pct_change(fill_method=None)
        stats = metrics(
            apply_exposure(
                returns,
                subset_exposure(components, scored.index, scored, keep),
                cost_bps=COST_BPS,
            )
        )
        loo_rows.append(
            {
                "market": held["market"],
                "n_kept": len(keep),
                "oos_sortino": stats["sortino"],
                "ma200_sortino": held["scores"]["ma200"]["sortino"],  # type: ignore[index]
                "full_sortino": held["scores"]["full"]["sortino"],  # type: ignore[index]
                "kept": ",".join(keep),
            }
        )
    loo = pd.DataFrame(loo_rows)
    loo["oos_minus_ma200"] = loo["oos_sortino"] - loo["ma200_sortino"]
    print(
        loo[
            ["market", "n_kept", "ma200_sortino", "full_sortino", "oos_sortino", "oos_minus_ma200"]
        ].to_string(index=False, float_format=lambda v: f"{v:.3f}")
    )
    wins = int((loo["oos_minus_ma200"] > 0).sum())
    print(
        f"\n  selected-out-of-sample overlay beats ma200 on {PRIMARY} in {wins}/{len(loo)} markets"
        f"  (mean {loo['oos_minus_ma200'].mean():+.4f})"
    )
    in_sample = float(
        np.mean([r["scores"]["full"][PRIMARY] - r["scores"]["ma200"][PRIMARY] for r in results])  # type: ignore[index]
    )
    print(
        f"  in-sample equivalent: {in_sample:+.4f}\n"
        f"  selection-overfit gap: {in_sample - float(loo['oos_minus_ma200'].mean()):+.4f}"
    )

    payload = {
        "n_markets": len(results),
        "axes": axes,
        "pooled": table.reset_index().to_dict(orient="records"),
        "beats_ma200_on_sortino": beat,
        "contribution": contrib.to_dict(orient="records"),
        "loo_selection": loo.replace({np.nan: None}).to_dict(orient="records"),
        "in_sample_edge": in_sample,
        "oos_edge": float(loo["oos_minus_ma200"].mean()),
    }
    out = OUT_DIR / "crisis_attribution_results.json"
    out.write_text(json.dumps(payload, indent=1, default=str))
    print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
