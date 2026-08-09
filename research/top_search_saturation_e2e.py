"""逃顶 signal #3 — search-attention saturation state: data-honesty verdict (qs-tp3).

Trends interest is *revisable and re-normalized on every pull*; the as-of store
(``TrendStore.read_as_of``) therefore only serves snapshots pulled on or before
the requested date. Today the store holds exactly ONE as-of (today's pull) — so
the PIT-clean backtest depth is **zero days** and the spec forbids grading
today's normalized series on history ("today's series on 2018 is look-ahead").

What this e2e does honestly:
1. proves the as-of round-trip on the real store (read_as_of before the first
   snapshot is empty — history cannot be silently backfilled);
2. runs the saturation state through the qs-tp0 rig **as a look-ahead-contaminated
   diagnostic only** — rows quarantined to a scratch ledger, never
   ``research/ledger``;
3. states the verdict: DATA-BLOCKED, forward-collection paper-track — run
   ``scripts/trends_archive.py`` on a schedule to accrete as-of depth.

    uv run python research/top_search_saturation_e2e.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from top_overlay_e2e import evaluate_top_state, load_close, report

from quant.config import PROJECT_ROOT
from quant.data.trends.pit import saturation_state
from quant.data.trends.store import TrendStore

SCRATCH_LEDGER = PROJECT_ROOT / "data" / "scratch_lookahead_ledger"
BASKETS = {
    "market": ["stock market", "buy stocks", "day trading", "margin trading", "short squeeze"],
    "concept": ["AI", "Nvidia", "bitcoin", "semiconductor", "data center"],
}


def main() -> None:
    store = TrendStore()
    latest = store.latest_as_of()
    keywords = [k for basket in BASKETS.values() for k in basket]
    # 1. as-of round-trip: before the first snapshot the store must read empty.
    pre = store.read_as_of(keywords, pd.Timestamp("2020-01-01", tz="UTC"))
    assert pre.empty, "as-of store served history it never snapshotted"
    if latest is None:
        # qs-hbo7: an EMPTY store is the stronger form of the same verdict, and it must read
        # as a verdict rather than an AttributeError. Neither this machine nor fornax holds a
        # single Trends snapshot, so there is not even a contaminated diagnostic to show.
        print(f"store: 0 as_of snapshots at {store.root}; PIT-clean depth: 0 days")
        print("as-of round-trip OK: read before first snapshot is empty\n")
        print(
            "VERDICT: DATA-BLOCKED (no snapshots at all) — this family has never had a "
            "gradeable observation and cannot be re-judged. Trends interest is revisable "
            "and re-normalized on every pull, so history can never be backfilled; the only "
            "route is forward collection (schedule scripts/trends_archive.py for both "
            "baskets) until as-of depth covers a full top episode. Booking any ledger row "
            "for it today would be inventing evidence."
        )
        return
    snap = store.read_as_of(keywords, latest)
    print(f"store: 1 as_of ({latest.date()}); snapshot {snap.shape}, PIT-clean depth: 0 days")
    print("as-of round-trip OK: read before first snapshot is empty\n")

    # 2. LOOK-AHEAD DIAGNOSTIC ONLY (quarantined ledger): what the overlay gate
    # would say if today's re-normalized series were (illegally) trusted on history.
    close = load_close()
    state = saturation_state(store, keywords, close.index)
    hot = int((state > 0).sum())
    print(f"[LOOKAHEAD DIAGNOSTIC] state>0 on {hot}/{len(state)} days; max {state.max():.2f}")
    results = evaluate_top_state(
        state,
        family="top_search_saturation_LOOKAHEAD",
        close=close,
        n_trials=2,
        ledger_root=SCRATCH_LEDGER,
    )
    report(results)

    # 3. the honest verdict.
    print(
        "\nVERDICT: DATA-BLOCKED — PIT-clean snapshot depth is 0 days; the table "
        "above is a look-ahead-contaminated diagnostic (quarantined ledger) and is "
        "NOT a graded result. Route: forward paper-track — schedule "
        "scripts/trends_archive.py for both baskets and re-grade once as-of depth "
        "covers a full top episode."
    )


if __name__ == "__main__":
    main()
