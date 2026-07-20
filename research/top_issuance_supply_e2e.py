"""逃顶 signal #4 — issuance/IPO-supply top-state through the overlay gate (qs-tp2).

State: :func:`quant.alpha.top_states.issuance_supply_state` on the full EDGAR
form-index archive (S-1 / S-1/A / 424B4, 1994q1→, ``scripts/issuance_archive.py``).
Book: the committed 12-1 momentum top-quartile on the PIT S&P 500 panel (qs-tp0 rig).

Pre-declared GUARD: issuance clusters *because* the market is high — so besides
the rig's naive trio (MA200 / drawdown guard / vol target) this run must beat a
"market near its 12-month high -> stand down" baseline through the exact same
overlay net-gain gate. REJECT is an acceptable, honest outcome.

    uv run python scripts/issuance_archive.py       # once, ~130 quarters
    uv run python research/top_issuance_supply_e2e.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from top_overlay_e2e import (
    _ew_index,
    baseline_constructs,
    evaluate_top_state,
    load_close,
    report,
)

from quant.alpha.top_states import issuance_supply_state
from quant.data.issuance.store import IssuanceStore
from quant.strategy.top_overlay import TopOverlay


def nearhigh_state(close: pd.DataFrame, *, window: int = 252, tol: float = 0.02) -> pd.Series:
    """GUARD baseline: equal-weight index within ``tol`` of its ``window``-day high -> 1."""
    idx = _ew_index(close)
    return (idx >= idx.rolling(window).max() * (1 - tol)).astype(float).rename("nearhigh_state")


def main() -> None:
    close = load_close()
    records = IssuanceStore().read()
    print(
        f"panel {close.shape}; filings {len(records)} "
        f"({records['filing_date'].min().date()} -> {records['filing_date'].max().date()})\n"
    )
    state = issuance_supply_state(records, close.index)
    hot = int((state > 0).sum())
    print(
        f"state>0 on {hot} of {len(state)} days ({hot / len(state):.0%}); max {state.max():.2f}\n"
    )
    results = evaluate_top_state(
        state,
        family="top_issuance_supply",
        close=close,
        n_trials=3,  # this run: derisk 0.5, derisk 1.0, nearhigh guard variant
        extra_constructs={
            "guard_nearhigh": TopOverlay(nearhigh_state(close)),
            **baseline_constructs(close),
        },
    )
    report(results)
    print(
        "\n(GUARD: the derisk rows must beat guard_nearhigh AND the base_* rows on "
        "the same gate, else the state is 'market is high' in a costume -> REJECT.)"
    )


if __name__ == "__main__":
    main()
