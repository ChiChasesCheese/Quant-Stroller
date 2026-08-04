"""Execution gate: does the crisis overlay survive a real book through the event engine?

    uv run python research/crisis/crisis_book_e2e.py

The research gate said the overlay adds value. This repo's standard is that a
result is only *confirmed* when it clears the research gate **and** an execution
one, because an overlay that looks free in a vectorised backtest can be eaten by
lot granularity, per-side fees and the fact that a real engine has to actually
trade the exposure change on real prices.

The book is deliberately dull — an equal-weighted basket of liquid US names from
the offline baseline cache, rebalanced monthly — because the point is not to
find alpha in the book. It is to hold the book fixed and measure what the
overlay costs when it is executed rather than assumed. The comparison that
matters is the *gap* between the vectorised and event-driven paths, run once
with the overlay and once without: if the overlay's gap is materially worse than
the naked book's, the research result is an artefact of frictionless arithmetic.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from axes import warm_start
from crisis_e2e import price_axes

from quant.alpha.crisis import latched_state
from quant.alpha.crisis.composite import cash_ratio
from quant.alpha.crisis.exposure import ma200_exposure, metrics
from quant.alpha.crisis.forensics import find_events
from quant.experiment.book_e2e import book_e2e_check
from quant.strategy.top_overlay import TopOverlay

OUT_DIR = Path(__file__).resolve().parent
CACHE = Path("/Users/chizhang/Code/quant/.baseline_cache/us/stock")
#: Enough names to make lot granularity bite at $0.5M, few enough to keep the
#: event engine's runtime sane. Chosen by data length, not by return.
N_SYMBOLS = 25
START = "2004-01-01"


def load_bars(limit: int = N_SYMBOLS) -> dict[str, pd.DataFrame]:
    """Longest-history symbols from the offline baseline cache, no network."""
    candidates = []
    for path in sorted(CACHE.glob("*/1d/bars.csv")):
        symbol = path.parent.parent.name
        frame = pd.read_csv(path, parse_dates=["ts"]).rename(columns={"ts": "timestamp"})
        frame = frame.set_index("timestamp").sort_index()
        frame = frame[~frame.index.duplicated(keep="last")]
        frame = frame.loc[START:]
        if len(frame) > 4000 and frame["close"].gt(0).all():
            candidates.append((len(frame), symbol, frame))
    candidates.sort(key=lambda t: (-t[0], t[1]))
    return {symbol: frame for _, symbol, frame in candidates[:limit]}


def equal_weight(close: pd.DataFrame, *, rebalance: str = "M") -> pd.DataFrame:
    """Monthly-rebalanced equal weight — a deliberately opinion-free book."""
    live = close.notna() & close.gt(0)
    weights = live.div(live.sum(axis=1).replace(0, pd.NA), axis=0).astype("float64").fillna(0.0)
    # Period conversion cannot carry a timezone, so drop it for the grouping key
    # only, and keep every comparison on the same (naive) clock — mixing the two
    # makes `isin` silently match nothing and zeroes the whole book.
    naive = close.index.tz_localize(None) if close.index.tz is not None else close.index
    first_of_period = pd.Series(naive, index=naive).groupby(naive.to_period(rebalance)).min()
    held = weights.copy()
    held.loc[~naive.isin(first_of_period.to_numpy())] = float("nan")
    return held.ffill().fillna(0.0)


def main() -> None:
    bars = load_bars()
    if len(bars) < 5:
        raise SystemExit(f"only {len(bars)} usable symbols under {CACHE}")
    close = pd.DataFrame({s: f["close"] for s, f in bars.items()}).sort_index().dropna(how="all")
    print(f"book: {len(bars)} symbols, {close.index[0].date()} → {close.index[-1].date()}")

    base_weights = equal_weight(close)
    book_price = (close.pct_change(fill_method=None).mean(axis=1).fillna(0.0) + 1.0).cumprod()

    components = price_axes(book_price)
    start = warm_start(components, book_price.index)
    latched = latched_state(components, book_price.index)
    trend = ma200_exposure(book_price)
    # The deployable rule from the research gate: trend decides in/out, the crisis
    # latch decides how much deeper to go when it is out.
    exposure = (trend * (1.0 - cash_ratio(latched, cap=0.6))).clip(0.0, 1.0)
    overlay_state = (1.0 - exposure).clip(0.0, 1.0)

    print(f"overlay warm from {start.date()}; mean exposure {exposure.loc[start:].mean():.1%}")

    # Three variants, because two would conflate the trend rule's cost with the
    # latch's. The claim under test is that the latch adds value ON TOP of the
    # trend rule, so `ma200_only` is the baseline that matters; `naked_book` is
    # there only to show what the trend rule itself costs and earns.
    trend_state = (1.0 - trend).clip(0.0, 1.0)
    variants = {
        "naked_book": base_weights,
        "ma200_only": TopOverlay(trend_state, max_derisk=1.0)(base_weights),
        "ma200_x_latched": TopOverlay(overlay_state, max_derisk=1.0)(base_weights),
    }

    results = {}
    for name, weights in variants.items():
        scoped = weights.loc[start:]
        gate = book_e2e_check(
            scoped,
            {s: f.loc[start:] for s, f in bars.items()},
            market="us.stock",
            starting_balance=500_000.0,
        )
        # CAGR alone would let this report the drawdown win and quietly omit what
        # it cost. De-risking always buys a lower drawdown with return; the only
        # honest summary shows both sides and the risk-adjusted net.
        book_ret = (
            (scoped.shift(1).fillna(0.0) * close.loc[start:].pct_change(fill_method=None))
            .sum(axis=1)
            .fillna(0.0)
        )
        stats = metrics(book_ret)
        results[name] = {
            "vector_cagr": gate.vector_cagr,
            "e2e_cagr": gate.e2e_cagr,
            "gap_bps": gate.gap_bps,
            "verdict": gate.verdict,
            "sharpe": stats["sharpe"],
            "max_dd": stats["max_dd"],
            "cvar05": stats["cvar05"],
            "ulcer": stats["ulcer"],
        }
        print(
            f"  {name:<16} vector {gate.vector_cagr:+.2%}  e2e {gate.e2e_cagr:+.2%}  "
            f"gap {gate.gap_bps:+.0f}bps  Sharpe {stats['sharpe']:.2f}  "
            f"maxDD {stats['max_dd']:.1%}  {gate.verdict}"
        )

    trend_only, overlaid = results["ma200_only"], results["ma200_x_latched"]
    extra_gap = overlaid["gap_bps"] - trend_only["gap_bps"]
    cagr_cost = overlaid["e2e_cagr"] - trend_only["e2e_cagr"]
    print(
        f"\nthe question this gate answers is the LATCH's marginal cost, so the\n"
        f"baseline is ma200_only, not the naked book:\n"
        f"  extra execution gap  {extra_gap:+.0f} bps/yr\n"
        f"  e2e CAGR delta       {cagr_cost:+.2%}  <- the price paid\n"
        f"  Sharpe delta         {overlaid['sharpe'] - trend_only['sharpe']:+.2f}\n"
        f"  maxDD delta          {overlaid['max_dd'] - trend_only['max_dd']:+.1%}  (positive = shallower)\n"
        f"  Ulcer delta          {overlaid['ulcer'] - trend_only['ulcer']:+.3f}  (negative = smoother)"
    )
    # Reconcile against the cross-market result, which measured a different thing:
    # per-event drawdown during crises, pooled over 238 events. Whole-period maxDD
    # on a single book over a single window is ONE observation, and here it is
    # 2008 — which sits right on this book's warmup boundary. Recomputing the
    # cross-market statistic on this book is the only apples-to-apples check.
    book_events = find_events(book_price.loc[start:], "us_book", min_depth=0.20)
    per_event_rows = []
    for event in book_events:
        row: dict[str, object] = {"peak": str(event.peak.date()), "depth": event.depth}
        for name, weights in variants.items():
            ret = (
                (
                    weights.loc[start:].shift(1).fillna(0.0)
                    * close.loc[start:].pct_change(fill_method=None)
                )
                .sum(axis=1)
                .fillna(0.0)
                .loc[event.peak : event.trough]
            )
            equity = (1.0 + ret).cumprod()
            row[name] = float((equity / equity.cummax() - 1.0).min())
        per_event_rows.append(row)
    per_event = pd.DataFrame(per_event_rows)
    print(f"\nper-event drawdown on this book ({len(per_event)} events — far too few to")
    print("conclude anything on its own; shown to reconcile with the 238-event study):")
    if len(per_event):
        print(per_event.to_string(index=False, float_format=lambda v: f"{v:.1%}"))
        marginal = float((per_event["ma200_x_latched"] - per_event["ma200_only"]).mean())
        print(f"  latch marginal per-event drawdown change: {marginal:+.2%}")
    else:
        marginal = float("nan")
        print("  none found")

    verdict = (
        "PASS — the latch survives execution"
        if overlaid["verdict"] == "ok" and extra_gap > -200.0
        else "FAIL — execution eats the latch"
    )
    print(f"execution gate: {verdict}")

    payload = {
        "n_symbols": len(bars),
        "window": [str(start.date()), str(close.index[-1].date())],
        "mean_exposure": float(exposure.loc[start:].mean()),
        "results": results,
        "extra_gap_bps": extra_gap,
        "cagr_cost_vs_ma200": cagr_cost,
        "per_event": per_event.to_dict(orient="records"),
        "latch_marginal_per_event": marginal,
        "verdict": verdict,
    }
    out = OUT_DIR / "crisis_book_e2e_results.json"
    out.write_text(json.dumps(payload, indent=1, default=str))
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
