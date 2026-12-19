"""Bar timestamp convention (qs-6gv8): bar time = close, interval (start, end].

CONTEXT.md / ``DataSource.fetch_bars`` (see ``src/quant/data/base.py``) declare that a bar's
``ts`` is its **close** time, matching NautilusTrader's ``ts_init`` contract (sort + look-ahead
guard key, defined by Nautilus itself as the close time). Nothing enforces this at runtime — it
holds only because every producer of a ``ts``/panel-index value happens to agree. This file pins
the two seams that would silently diverge first:

1. NautilusTrader's own ``BarDataWrangler`` does NOT derive/verify close time — it takes
   whatever index we hand it and stamps it onto BOTH ``ts_event`` and ``ts_init`` verbatim. So
   the "ts_init = close" invariant is entirely ours to keep; Nautilus will not catch a violation.
2. ``BookNautilusEngine`` (backtest/book_engine.py) keys the whole-book replay's target-weight
   lookup on ``int(bar.ts_event)`` (``:352,355,358,375,405,421``) against a ``targets`` dict built
   from the weights panel's own index (``:322-326``). ``BookNautilusEngine.run`` reindexes the
   caller's weights onto the bars' own timestamp axis (``w.reindex(index=close.index)``) — so if
   a vendor's bar timestamps were ever off by so much as one bar from the panel the strategy
   layer produced, the reindex silently fills every row with 0.0. No exception, no fill, no
   rebalance — exactly the "bar misaligned by one" hazard qs-6gv8 describes, and the class of bug
   the overnight_etf incident (docs/superpowers/specs/2026-07-28-strategy-lifecycle-contract-design.md
   §1) already produced once.
3. qs-l8e2 (T3 of ``docs/superpowers/specs/2026-07-28-cadence-invariant-panel-contract.md``):
   the fine-to-coarse tick AGGREGATION sub-step itself has two candidate implementations —
   R (``quant.data.tick.aggregate.time_bars``, pure pandas, what the research gate uses) and N
   (``tests.helpers.nautilus_bars.nautilus_time_bars``, a thin driver around Nautilus's own
   ``TimeBarAggregator`` with ``BarType`` aggregation source ``INTERNAL`` — the SAME aggregator
   an execution-side ``TradingNode``/``BacktestEngine`` already runs). §1.2 of that spec's
   five-dimension table (bar timestamp / interval open-closed / unfinished-bucket handling /
   no-trade-interval handling / OHLC calculation) is pinned as a canary below: a real
   divergence here is a DISCOVERY to report in the PR, not a difference to silently paper over
   by changing one side to match the other.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("nautilus_trader")


# ---------------------------------------------------------------------------
# 1. NautilusTrader's BarDataWrangler is a verbatim passthrough, not a check.
# ---------------------------------------------------------------------------


def test_bar_data_wrangler_stamps_ts_event_and_ts_init_from_our_index_verbatim() -> None:
    """Nautilus applies NO shift and NO validation of open-vs-close: whatever timestamp we
    put in the DataFrame index becomes both ``ts_event`` and ``ts_init``, unchanged. This is
    why the "ts = close time" convention has to be upheld by our own adapters/panels — Nautilus
    itself provides no safety net, contrary to the intuition that "ts_init = close is required"
    might mean Nautilus derives or validates it."""
    from nautilus_trader.model.data import BarType
    from nautilus_trader.persistence.wranglers import BarDataWrangler
    from nautilus_trader.test_kit.providers import TestInstrumentProvider

    instrument = TestInstrumentProvider.equity(symbol="AAPL", venue="XNAS")
    bar_type = BarType.from_str(f"{instrument.id}-1-DAY-LAST-EXTERNAL")

    idx = pd.date_range("2024-01-02", periods=3, freq="D", tz="UTC")
    df = pd.DataFrame(
        {
            "open": [1.0, 2.0, 3.0],
            "high": [1.1, 2.1, 3.1],
            "low": [0.9, 1.9, 2.9],
            "close": [1.05, 2.05, 3.05],
            "volume": [100.0, 100.0, 100.0],
        },
        index=idx,
    )
    bars = BarDataWrangler(bar_type=bar_type, instrument=instrument).process(df)
    assert len(bars) == 3
    for bar, ts in zip(bars, idx, strict=True):
        expected_ns = int(ts.value)
        assert int(bar.ts_event) == expected_ns, "ts_event must equal our index, unshifted"
        assert int(bar.ts_init) == expected_ns, "ts_init must equal our index, unshifted"


# ---------------------------------------------------------------------------
# 2. book_engine's ts_event-keyed target lookup depends on exact index equality.
# ---------------------------------------------------------------------------


def _bars(n: int, lo: float, hi: float, *, start: str = "2022-01-03") -> pd.DataFrame:
    idx = pd.date_range(start, periods=n, freq="B", tz="UTC")
    px = np.linspace(lo, hi, n)
    eps = (hi - lo) / max(n, 2) * 0.1 + 1e-4
    return pd.DataFrame(
        {"ts": idx, "open": px, "high": px + eps, "low": px - eps, "close": px, "volume": 1e6}
    )


def _engine(**kw: object):  # type: ignore[no-untyped-def]
    from quant.backtest.book_engine import BookNautilusEngine

    return BookNautilusEngine(**kw)  # type: ignore[arg-type]


def test_deployment_fill_lands_exactly_on_the_panel_row_that_ordered_it() -> None:
    """Positive guard for book_engine.py:352 (``targets[code].get(int(bar.ts_event))``):
    when the weights panel's index and the bars' ``ts`` genuinely coincide (the intended,
    documented contract), the deployment fill's timestamp must trace back to the exact panel
    row that changed the target weight — not "the next bar", not "a nearby bar". A silent
    off-by-one here is exactly the kind of look-ahead/look-behind the ticket is about."""
    n = 10
    bars = {"AAA": _bars(n, 100.0, 120.0)}
    idx = pd.DatetimeIndex(bars["AAA"]["ts"]).tz_localize(None)
    w = pd.DataFrame({"AAA": [0.5] * n}, index=idx)
    res = _engine(starting_balance=500_000.0, commission_bps=0.0).run(w, bars, market="us.stock")
    assert len(res.fills) == 1
    fill_ts = pd.Timestamp(res.fills.iloc[0]["ts"])
    # deployment is instructed at the FIRST panel row (weight goes 0 -> 0.5); Nautilus fills
    # on that same bar's close for a market order replay, so the two must agree exactly.
    assert fill_ts.tz_convert("UTC") == idx[0].tz_localize("UTC")


def test_offset_panel_index_silently_drops_every_rebalance() -> None:
    """Canary: this is what "switching vendor can silently misalign by one bar" looks like in
    practice.

    ``BookNautilusEngine.run`` reindexes the caller's weight panel onto the bars' own
    timestamp axis (``w.reindex(index=close.index)``). If a vendor's bar timestamps were ever
    shifted relative to whatever produced the weights panel (e.g. one adapter stamps bar OPEN,
    another stamps bar CLOSE, for the same nominal trading day), the reindex does not raise —
    it fills every row with 0.0, and a "fully invested" book silently backtests as "never
    traded", with zero errors or warnings anywhere in the path. This test pins that failure
    mode so a fix (or an intentional index-alignment step) cannot regress it back to a loud
    failure being mistaken for "it's fine now"."""
    n = 10
    bars = {"AAA": _bars(n, 100.0, 120.0)}
    # shift the WEIGHTS index by exactly one bar relative to the bars' own ts — the same shape
    # of divergence an open-stamped vendor vs a close-stamped vendor would produce.
    offset_idx = pd.DatetimeIndex(bars["AAA"]["ts"]).tz_localize(None) + pd.Timedelta(hours=1)
    w = pd.DataFrame({"AAA": [0.5] * n}, index=offset_idx)
    res = _engine(starting_balance=500_000.0, commission_bps=0.0).run(w, bars, market="us.stock")
    assert res.fills.empty, (
        "misaligned panel/bar timestamps must not silently no-op a fully-invested book; "
        "this documents the CURRENT (silent) behavior — see qs-6gv8 PR description"
    )


# ---------------------------------------------------------------------------
# 3. qs-l8e2 — R (time_bars) vs N (Nautilus INTERNAL aggregation) canary parity.
# ---------------------------------------------------------------------------


def _synthetic_ticks() -> pd.DataFrame:
    """One fixture exercising all five §1.2 dimensions at once:

    - two full 1-minute buckets back to back (14:30, 14:31) -> OHLC calc + close-time ts
    - a THREE-minute gap with zero trades (14:32-14:34) -> no synthetic bar for that span
    - one more tick at 14:35:05, alone in its bucket, never reaching 14:36 -> still-forming
      last bucket, only present when the caller asks to keep it (``drop_partial=False``)
    """
    ts = pd.to_datetime(
        [
            "2024-01-02 14:30:00",
            "2024-01-02 14:30:20",
            "2024-01-02 14:30:50",
            "2024-01-02 14:31:10",
            "2024-01-02 14:31:40",
            "2024-01-02 14:35:05",
        ],
        utc=True,
    )
    return pd.DataFrame(
        {
            "ts": ts,
            "price": [100.0, 101.0, 99.0, 102.0, 103.0, 105.0],
            "size": [1.0, 2.0, 3.0, 4.0, 5.0, 1.0],
            "side": ["B", "S", "B", "B", "S", "B"],
        }
    )


@pytest.mark.parametrize("drop_partial", [True, False], ids=["drop_partial", "keep_partial"])
def test_time_bars_vs_nautilus_internal_aggregation_matches_on_five_dimensions(
    drop_partial: bool,
) -> None:
    """R and N must agree row-for-row: same bar count, same ``ts`` (close-time, so this
    also pins interval open/closed alignment), same OHLCV values, and the same treatment
    of the still-forming last bucket (``drop_partial``) and the three-minute no-trade gap.

    A mismatch here is the finding qs-l8e2's design doc calls out (§1.2): report it with a
    diff table in the PR, do NOT silently adjust one side's parameters to force a match.
    """
    from quant.data.tick.aggregate import time_bars
    from tests.helpers.nautilus_bars import nautilus_time_bars

    ticks = _synthetic_ticks()
    r = time_bars(ticks, "1min", drop_partial=drop_partial)
    n = nautilus_time_bars(ticks, "1min", drop_partial=drop_partial)

    # bar count (dimension: unfinished-bucket handling + no-trade-interval handling)
    assert len(r) == len(n), f"bar count diverges: R={len(r)} N={len(n)}\nR:\n{r}\nN:\n{n}"
    # bar timestamp + interval open/closed (both stamp at bucket close; if R and N disagreed
    # on which side of the boundary is inclusive, the close-time ts values would differ)
    assert r["ts"].tolist() == n["ts"].tolist()
    # OHLCV values (dimension: OHLC calculation)
    pd.testing.assert_frame_equal(r.reset_index(drop=True), n.reset_index(drop=True))
    # no-trade-interval: the 14:32/14:33/14:34 buckets must be silently absent, not
    # synthesized as flat bars, on BOTH sides.
    missing = pd.to_datetime(
        ["2024-01-02 14:33:00", "2024-01-02 14:34:00", "2024-01-02 14:35:00"], utc=True
    )
    assert not set(missing) & set(r["ts"])
    assert not set(missing) & set(n["ts"])


def test_time_bars_vs_nautilus_internal_aggregation_arbitrary_freq_parity() -> None:
    """qs-l8e2: ``time_bars`` (and the Nautilus driver) accept ANY bucket width, not just
    the two cadence-ladder literals ("1min"/"1s") — this pins parity at a width (90s) that
    is neither, using a ``pd.Timedelta`` rather than a string to also exercise the widened
    ``BarFreq`` type (a stand-in for a future ``PeriodicMoment.every: datetime.timedelta``,
    ADR-0011, not yet landed in code)."""
    from quant.data.tick.aggregate import time_bars
    from tests.helpers.nautilus_bars import nautilus_time_bars

    ticks = _synthetic_ticks()
    freq = pd.Timedelta(seconds=90)
    r = time_bars(ticks, freq, drop_partial=False)
    n = nautilus_time_bars(ticks, freq, drop_partial=False)
    assert len(r) > 0
    pd.testing.assert_frame_equal(r.reset_index(drop=True), n.reset_index(drop=True))
