"""panel_view as-of semantics canary (qs-6vwx, T6 of the cadence-invariance design's §7 graph).

Design: docs/superpowers/specs/2026-07-28-cadence-invariant-panel-contract.md §3. The rule under
test: **"already-completed bar, never a partial one" — and the two consumers (VectorEngine batch,
BookStrategy/papertrack incremental) must apply the SAME judgment, not two.** Concretely (§3's
"specific rule"): given a moment ``M``, the visible row for a symbol is the LAST bar with
``ts <= M`` (the bar's own ``(start, end]`` interval — qs-6gv8 — has already closed by ``M``);
strictly earlier bars remain visible too; nothing later is; and if no bar has closed by ``M`` the
cell is ``NaN``, never a value read off a still-forming bucket.

This file pins the four edge cases the design's §3/§1.2 call out, each run against THREE bar
sources sharing one synthetic tick fixture — coarse bars authored directly (no aggregation
involved at all), coarse bars built by aggregation implementation R
(``quant.data.tick.aggregate.time_bars``), and by implementation N
(``quant.data.tick.nautilus_bars.nautilus_time_bars``, qs-l8e2) — so the same as-of judgment is
shown to hold whether or not a fine-to-coarse aggregation step sits underneath it (§1.2/§4's
cadence-invariance claim). Every case's assertion is applied through ONE shared loop over the
batch call (full history in one ``panel_view`` call) and the incremental call (bars truncated to
"everything with a ``ts`` at or before the moment" — the live BookStrategy/papertrack shape) —
literally the same code, not a forked batch-assertion vs incremental-assertion, because that
forking is exactly what §1.1 argues is unnecessary and what this canary exists to keep unnecessary.

Hermetic throughout: no network, synthetic ticks only.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from quant.core.symbols import Symbol
from quant.data.panel_view import panel_view
from quant.data.tick.aggregate import time_bars
from quant.data.tick.nautilus_bars import nautilus_time_bars
from quant.strategy.contract import DecisionMoment, SessionAnchor

_TZ = ZoneInfo("UTC")
_DAY = "2024-01-02"
_FIELDS = ("open", "high", "low", "close", "volume")


def _ts(hms: str) -> pd.Timestamp:
    return pd.Timestamp(f"{_DAY} {hms}", tz="UTC")


def _ticks() -> pd.DataFrame:
    """Seven trade prints across three 5-minute buckets:

    * ``(09:30, 09:35]`` — three prints, fully elapsed -> closes, ts=09:35:00 (bucket 1)
    * ``(09:35, 09:40]`` — three prints, fully elapsed -> closes, ts=09:40:00 (bucket 2)
    * ``(09:40, 09:45]`` — one print at 09:41:00, the interval never fully elapses within this
      fixture -> ``drop_partial=True`` (both R and N) withholds it forever; it must NEVER surface
      as a visible row, no matter how far past its own start a queried moment lands (case 4).
    """
    rows = [
        ("09:30:10", 100.0, 1.0),
        ("09:32:40", 101.0, 2.0),
        ("09:34:59", 99.0, 3.0),
        ("09:36:05", 102.0, 1.0),
        ("09:38:30", 103.0, 2.0),
        ("09:39:59", 104.0, 4.0),
        ("09:41:00", 105.0, 1.0),  # forming 3rd bucket -- dropped, never emitted
    ]
    return pd.DataFrame(
        {
            "ts": [_ts(h) for h, _, _ in rows],
            "price": [p for _, p, _ in rows],
            "size": [s for _, _, s in rows],
        }
    )


# Ground truth for the two buckets that actually complete -- computed by hand from ``_ticks()``,
# independent of either aggregation implementation, so ``_direct_coarse_bars`` below is a THIRD,
# non-aggregated source to compare against (not merely R vs N).
_BUCKET1 = {
    "ts": _ts("09:35:00"),
    "open": 100.0,
    "high": 101.0,
    "low": 99.0,
    "close": 99.0,
    "volume": 6.0,
}
_BUCKET2 = {
    "ts": _ts("09:40:00"),
    "open": 102.0,
    "high": 104.0,
    "low": 102.0,
    "close": 104.0,
    "volume": 7.0,
}


def _direct_coarse_bars() -> pd.DataFrame:
    """Coarse 5-minute bars authored directly (no tick, no aggregator involved at all) — the
    "grep the day's OHLCV off a vendor's native 5-minute feed" shape §1.2's diff table calls the
    reference for what a fine-to-coarse aggregation path must reproduce."""
    return pd.DataFrame([_BUCKET1, _BUCKET2])[["ts", "open", "high", "low", "close", "volume"]]


def _r_aggregated_bars() -> pd.DataFrame:
    return time_bars(_ticks(), "5min", drop_partial=True)


def _n_aggregated_bars() -> pd.DataFrame:
    return nautilus_time_bars(_ticks(), "5min", drop_partial=True)


_BAR_SOURCES = {
    "direct_coarse": _direct_coarse_bars,
    "aggregated_R": _r_aggregated_bars,
    "aggregated_N": _n_aggregated_bars,
}


def _reference_bars() -> pd.DataFrame:
    """A second instrument's already-closed bar, always before every case's moment below.

    ``panel_view``'s row axis (``_day_grid``) is derived from bar PRESENCE, not a calendar — a
    day only exists in the returned panel once *some* bar (any symbol) has closed on it. A live
    incremental caller legitimately already knows "today" from any other instrument in the same
    book before this one's own first bar of the day has closed; seeding the day this way (rather
    than asserting on a batch/incremental SHAPE difference that is a day-grid-construction
    question, not an as-of-rule question) keeps this file's scope to §3 as the ticket scopes it."""
    return pd.DataFrame(
        [{"ts": _ts("09:01:00"), "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0}]
    )


@dataclass(frozen=True)
class _AsofCase:
    id: str
    at: dt.time
    expected: dict[str, float] | None  # None => every field must read NaN


_CASES = [
    _AsofCase(
        # spec §3 edge 1: moment lands EXACTLY on a bar's own close instant. The interval is
        # (start, end] -- right-closed -- so the bar closing AT the moment is visible, not the
        # one before it.
        "moment_at_bar_close_boundary_is_visible",
        dt.time(9, 40, 0),
        _BUCKET2,
    ),
    _AsofCase(
        # spec §3 edge 2: moment lands INSIDE a still-forming bucket ((09:35,09:40], closes at
        # 09:40 -- 09:38 is strictly before that). The forming bucket must not leak a partial
        # OHLC; the visible row is the last bar that HAS closed (bucket 1).
        "moment_mid_forming_bar_sees_previous_closed_bar",
        dt.time(9, 38, 0),
        _BUCKET1,
    ),
    _AsofCase(
        # spec §3 edge 3: moment is earlier than the day's first bar close (09:35). Nothing has
        # closed yet -- NaN, not a fabricated partial row.
        "moment_before_first_bar_closes_is_nan",
        dt.time(9, 32, 0),
        None,
    ),
    _AsofCase(
        # spec §3 edge 2's sharper twin: moment is PAST the forming 3rd bucket's own START
        # (09:40) -- if the as-of rule ever degraded to "nearest bar by start time" instead of
        # "last CLOSED bar", this is where it would wrongly surface the forming bucket's partial
        # OHLC. Because drop_partial=True means that bucket is NEVER emitted by either
        # aggregator, the correctly-implemented answer stays pinned at bucket 2 no matter how
        # far past 09:40 the moment advances (tested here at 09:42, i.e. two minutes into the
        # forming bucket 2's would-be successor).
        "moment_inside_a_never_closing_bucket_still_sees_last_real_close",
        dt.time(9, 42, 0),
        _BUCKET2,
    ),
]


@pytest.mark.parametrize("case", _CASES, ids=[c.id for c in _CASES])
@pytest.mark.parametrize("source_name", sorted(_BAR_SOURCES), ids=sorted(_BAR_SOURCES))
def test_asof_visible_row_batch_and_incremental_agree(case: _AsofCase, source_name: str) -> None:
    sym = Symbol.parse("us.stock.AAA")
    ref_sym = Symbol.parse("us.stock.REF")
    coarse = _BAR_SOURCES[source_name]()
    moment = DecisionMoment(anchor=SessionAnchor.CLOSE, field="close", at=case.at, tz=_TZ)
    day = pd.Timestamp(_DAY, tz="UTC")
    moment_instant = pd.Timestamp(f"{_DAY} {case.at.isoformat()}", tz="UTC")

    full_bars = {sym: coarse, ref_sym: _reference_bars()}
    incremental_bars = {
        # the live shape: only bars whose ts has already happened by the moment are known yet.
        sym: coarse[coarse["ts"] <= moment_instant].reset_index(drop=True),
        ref_sym: _reference_bars(),
    }

    # ONE judgment, applied to both call shapes in the same loop -- not two assertion blocks.
    for label, bars in (("batch", full_bars), ("incremental", incremental_bars)):
        out = panel_view(bars, (moment,), _FIELDS)
        row = {field: out[field].loc[day, "AAA"] for field in _FIELDS}
        if case.expected is None:
            for field in _FIELDS:
                assert pd.isna(row[field]), (
                    f"{label}/{source_name}/{case.id}: expected NaN {field} (nothing closed "
                    f"yet), got {row[field]!r}"
                )
        else:
            for field in _FIELDS:
                assert row[field] == pytest.approx(case.expected[field]), (
                    f"{label}/{source_name}/{case.id}: {field} mismatch — the visible row must "
                    f"be the full already-closed OHLCV bar, never a partial reconstruction"
                )


def test_direct_and_both_aggregated_coarse_sources_produce_bit_identical_panel_view_output() -> (
    None
):
    """§4's crux run directly (not just implied transitively through shared expected constants
    above): the SAME moments fed direct coarse bars, R-aggregated bars, and N-aggregated bars
    must produce bit-identical field panels. A real divergence here would be the §1.2 finding
    the design doc describes ("a discovery to report, not a difference to paper over") — none is
    expected once T1 (qs-uupk, already landed on this branch) fixed the aggregator's timestamp
    basis, and this test is what would catch a regression of that fix."""
    sym = Symbol.parse("us.stock.AAA")
    # each case's moment is realized on the SAME single calendar day here, so all of them would
    # collide under multi-moment ambiguity rules if declared together -- run one at a time
    # instead, mirroring how ``_governing_moment_for`` is actually exercised elsewhere.
    outs = {
        name: {
            c.id: panel_view(
                {sym: builder()},
                (DecisionMoment(anchor=SessionAnchor.CLOSE, field="close", at=c.at, tz=_TZ),),
                _FIELDS,
            )
            for c in _CASES
        }
        for name, builder in _BAR_SOURCES.items()
    }
    names = sorted(outs)
    base = outs[names[0]]
    for other in names[1:]:
        for case_id in base:
            for field in _FIELDS:
                pd.testing.assert_frame_equal(
                    base[case_id][field],
                    outs[other][case_id][field],
                    check_exact=True,
                    obj=f"{other} vs {names[0]} / {case_id} / {field}",
                )


def test_forming_bucket_never_surfaces_as_a_partial_row_even_with_keep_partial_ticks() -> None:
    """Belt-and-suspenders on §3's "no partial OHLC, ever": re-derive the R/N bars WITHOUT
    ``drop_partial`` (i.e. deliberately construct the partial 3rd bucket this time — one lone
    tick at 09:41:00, force-flushed at the bucket's nominal close 09:45:00 by BOTH aggregators,
    verified identical: R and N agree the force-flushed row's ``ts`` is 09:45:00, open=high=low=
    close=105.0, volume=1.0) and confirm ``panel_view`` treats it exactly like any other row: NOT
    visible one nanosecond before its own ``ts`` (09:44:59.999999999, still bucket 2), visible
    exactly AT its own ``ts`` (09:45:00 — same right-closed boundary as case 1 above).

    This proves the "never fabricate a partial bar" discipline lives in the aggregator
    (``drop_partial``), not as a second, redundant check inside ``panel_view`` — ``panel_view``
    trusts its ``bars`` input's own ``ts`` to mean "closed by ts" (§3's literal contract) and
    applies ts<=moment uniformly, whatever produced that ``ts``. The earlier cases' "bucket 2
    stays visible past 09:40" result was because the aggregator withheld the partial bar
    (drop_partial=True everywhere else in this file), not because panel_view special-cased it."""
    ticks = _ticks()
    r_kept = time_bars(ticks, "5min", drop_partial=False)
    n_kept = nautilus_time_bars(ticks, "5min", drop_partial=False)
    partial_row = {
        "ts": _ts("09:45:00"),
        "open": 105.0,
        "high": 105.0,
        "low": 105.0,
        "close": 105.0,
        "volume": 1.0,
    }
    for label, kept in (("R", r_kept), ("N", n_kept)):
        assert len(kept) == 3, label
        pd.testing.assert_series_equal(
            kept.iloc[2], pd.Series(partial_row, name=2), check_exact=True, check_names=False
        )

    sym = Symbol.parse("us.stock.AAA")
    day = pd.Timestamp(_DAY, tz="UTC")
    just_before = DecisionMoment(
        anchor=SessionAnchor.CLOSE, field="close", at=dt.time(9, 44, 59, 999999), tz=_TZ
    )
    exactly_at = DecisionMoment(
        anchor=SessionAnchor.CLOSE, field="close", at=dt.time(9, 45, 0), tz=_TZ
    )
    for label, kept in (("R", r_kept), ("N", n_kept)):
        before = panel_view({sym: kept}, (just_before,), ("close",))
        assert before["close"].loc[day, "AAA"] == pytest.approx(_BUCKET2["close"]), label
        at_close = panel_view({sym: kept}, (exactly_at,), ("close",))
        assert at_close["close"].loc[day, "AAA"] == pytest.approx(105.0), label
