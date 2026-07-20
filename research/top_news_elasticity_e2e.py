"""逃顶 signal #5 — news-elasticity breadth top-state through the overlay gate (qs-tp1).

State: :func:`quant.alpha.top_states.news_elasticity_state` — the market "stops
responding to good news" as an aggregate cross-sectional elasticity collapse —
on the archived EODHD news-sentiment axis (fornax lake mirror, PIT filed dates,
2015→) against the PIT S&P 500 panel. Book: the committed 12-1 momentum
top-quartile (qs-tp0 rig).

Pre-declared GUARD (spec): single-name sentiment timing is a standing REJECT
(qs-byn); this aggregate state must beat a plain %-above-MA200 breadth baseline
through the exact same overlay net-gain gate, or it is breadth in a costume.
Coverage note: the sentiment axis starts 2015 — 2008 (and 2000) tops are out of
sample; the verdict only speaks for 2016→ and says so.

    uv run python research/top_news_elasticity_e2e.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from top_overlay_e2e import baseline_constructs, evaluate_top_state, load_close, report

from quant.alpha.top_states import news_elasticity_state
from quant.config import PROJECT_ROOT
from quant.data.raw import raw_sentiments
from quant.strategy.top_overlay import TopOverlay

SENTIMENT_ROOT = PROJECT_ROOT / "data" / "eodhd_lake"


def sentiment_panel(codes: list[str]) -> pd.DataFrame:
    cols = {}
    for code in codes:
        df = raw_sentiments(code, root=SENTIMENT_ROOT)
        if not df.empty:
            cols[code] = df.set_index("ts")["normalized"]
    return pd.DataFrame(cols).sort_index()


def breadth_state(close: pd.DataFrame, *, floor: float = 0.4) -> pd.Series:
    """GUARD baseline: share of names above their MA200 below ``floor`` -> stand down."""
    above = close.gt(close.rolling(200).mean())
    frac = above.sum(axis=1) / close.notna().sum(axis=1).clip(lower=1)
    return (frac < floor).astype(float).rename("breadth_state")


def main() -> None:
    close = load_close()
    sent = sentiment_panel(list(close.columns))
    print(
        f"panel {close.shape}; sentiment {sent.shape} "
        f"({sent.index[0].date()} -> {sent.index[-1].date()})\n"
    )
    state = news_elasticity_state(sent, close)
    hot = int((state > 0).sum())
    print(
        f"state>0 on {hot} of {len(state)} days ({hot / len(state):.0%}); max {state.max():.2f}\n"
    )
    results = evaluate_top_state(
        state,
        family="top_news_elasticity",
        close=close,
        n_trials=3,  # this run: derisk 0.5, derisk 1.0, breadth guard variant
        extra_constructs={
            "guard_breadth": TopOverlay(breadth_state(close)),
            **baseline_constructs(close),
        },
    )
    report(results)
    print(
        "\n(GUARD: derisk rows must beat guard_breadth AND base_* on the same gate; "
        "sentiment coverage starts 2015 so pre-2016 windows are the naked book.)"
    )


if __name__ == "__main__":
    main()
