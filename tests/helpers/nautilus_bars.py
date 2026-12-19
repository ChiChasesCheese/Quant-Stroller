"""Candidate implementation N (qs-l8e2): NautilusTrader's own INTERNAL bar aggregation.

**Test helper, not production code** (qs-6yyk.1): this driver's only consumers are the two
R-vs-N parity tests below, so it lives in ``tests/helpers`` rather than ``quant.data.tick``.
Import it as ``from tests.helpers.nautilus_bars import nautilus_time_bars``.

``quant.data.tick.aggregate.time_bars`` (implementation **R**) is the reference —
pure pandas, cheap, vectorizable, what ``VectorEngine`` (the research gate) uses to turn
fine-cadence source data into the coarse cadence a book declares (see
``docs/superpowers/specs/2026-07-28-cadence-invariant-panel-contract.md`` §1.2). This
module wires in implementation **N** — NautilusTrader's own
:class:`~nautilus_trader.data.aggregation.TimeBarAggregator`, the SAME aggregator an
execution-side ``TradingNode``/``BacktestEngine`` already runs internally whenever a
strategy subscribes to a ``BarType`` whose aggregation source is ``INTERNAL``
(``nautilus_trader.model.data.BarType.from_str("X-5-MINUTE-LAST-INTERNAL")
.is_internally_aggregated() == True``, verified against nautilus-trader==1.221.0). The
execution path should never maintain a second, hand-rolled aggregator alongside
Nautilus's own — "adopt as-is, do not reimplement" (qs-jcra notes): this module is a THIN driver, not a
reimplementation of bar-building logic.

**Why a driver at all, and not zero code**: ``TimeBarAggregator`` is a event-driven
component — it needs an ``Instrument`` (for price/size precision), a ``Clock`` whose
timers fire ``_build_bar`` at each interval boundary, and a per-tick
``handle_trade_tick`` call. There is no batch "give me a DataFrame, get a DataFrame"
entry point in NautilusTrader itself; the smallest hermetic way to drive it outside a
full ``BacktestEngine``/``TradingNode`` is a ``TestClock`` + manual
``advance_time()``/``handle()`` loop (see the parity tests in
``tests/data/test_bar_timestamp_convention.py`` /
``tests/backtest/test_bar_timestamp_convention.py`` for the reasoning this was chosen
over ``BacktestEngine`` — cheaper to set up, same underlying aggregator class).

**Chosen defaults reproduce our (start, end] / close-time convention out of the box** —
this was verified, not assumed: ``interval_type="left-open"`` (start excluded, end
included) and ``timestamp_on_close=True`` are ``TimeBarAggregator``'s own DEFAULTS, and
they already match the repo-wide bar-timestamp convention CONTEXT.md pins ("bar 时刻") —
no shift/patch was needed to align them. ``build_with_no_updates=False`` is passed
explicitly (its class default is ``True``) to match ``time_bars``' "no synthetic bars"
rule (an interval with zero trades must not emit a flat bar).

``nautilus_trader`` is a hard dependency of this repo (qs-jao4, #575 — the `[nautilus]`
extra is now an empty compatibility shell), so its imports below are module-level like
everywhere else post-jao4, not lazy/function-local.
"""

from __future__ import annotations

from typing import Any

import pandas as pd
from nautilus_trader.common.component import TestClock
from nautilus_trader.data.aggregation import TimeBarAggregator
from nautilus_trader.model.data import BarType, TradeTick
from nautilus_trader.model.enums import AggressorSide
from nautilus_trader.model.identifiers import TradeId
from nautilus_trader.model.instruments import Instrument
from nautilus_trader.model.objects import Price, Quantity
from nautilus_trader.test_kit.providers import TestInstrumentProvider

from quant.data.tick.aggregate import BAR_COLS, BarFreq, _empty_bars, _prepared

# (step, Nautilus BarAggregation name) for the largest whole unit that evenly divides
# ``delta`` — finest fallback is MILLISECOND, which always divides evenly (pandas
# Timedelta resolution). Mirrors the "any Δ, not just two literal strings" widening
# ``time_bars`` itself got (see ``aggregate.BarFreq``) — the finer of PeriodicMoment's
# arbitrary ``every`` still needs A bar spec Nautilus's ``BarType.from_str`` can parse.
_UNIT_MS: tuple[tuple[int, str], ...] = (
    (86_400_000, "DAY"),
    (3_600_000, "HOUR"),
    (60_000, "MINUTE"),
    (1_000, "SECOND"),
)


def _bar_spec(delta: pd.Timedelta) -> tuple[int, str]:
    """``(step, aggregation)`` for the coarsest Nautilus unit that evenly divides ``delta``."""
    total_ms = int(delta / pd.Timedelta(milliseconds=1))
    if total_ms <= 0:
        raise ValueError(f"freq must be positive, got {delta}")
    for unit_ms, name in _UNIT_MS:
        if total_ms % unit_ms == 0:
            return total_ms // unit_ms, name
    return total_ms, "MILLISECOND"


def _default_instrument() -> Instrument:
    # High size precision (6dp) so fractional trade sizes (crypto-shaped fixtures)
    # round-trip without truncation; qs-l8e2's canary fixtures use small integer sizes,
    # for which any precision choice is exact — this just widens what the SAME
    # driver can hermetically compare against without callers needing to know that.
    return TestInstrumentProvider.btcusdt_binance()


def nautilus_time_bars(
    ticks: pd.DataFrame,
    freq: BarFreq = "1min",
    *,
    drop_partial: bool = True,
    instrument: Instrument | None = None,
) -> pd.DataFrame:
    """Aggregate trade prints into OHLCV bars via Nautilus's own INTERNAL bar aggregator.

    Same contract as :func:`quant.data.tick.aggregate.time_bars` — columns
    ``BAR_COLS``, UTC, ascending, ``ts`` = bucket close — so the two are directly
    comparable row-for-row (the canary parity tests do exactly that). ``instrument``
    defaults to a synthetic BTCUSDT.BINANCE instrument (2dp price / 6dp size) purely
    to supply Nautilus's required price/size precision; pass one explicitly for a
    tighter/wider precision fixture.
    """
    if ticks.empty:
        return _empty_bars()
    t = _prepared(ticks)
    delta = pd.Timedelta(freq)
    step, unit = _bar_spec(delta)

    inst = instrument if instrument is not None else _default_instrument()
    bar_type = BarType.from_str(f"{inst.id}-{step}-{unit}-LAST-INTERNAL")
    assert bar_type.is_internally_aggregated()

    bars: list[Any] = []
    clock = TestClock()
    clock.set_time(int(t["ts"].iloc[0].value))
    aggregator = TimeBarAggregator(
        inst,
        bar_type,
        bars.append,
        clock,
        interval_type="left-open",  # (start, end] -- matches R's close-time convention
        timestamp_on_close=True,  # ts = bucket close, not open -- matches R
        build_with_no_updates=False,  # no synthetic bars for empty intervals -- matches R
    )

    for i, row in enumerate(t.itertuples(index=False)):
        ns = int(row.ts.value)
        for handler in clock.advance_time(ns):
            handler.handle()
        tick = TradeTick(
            inst.id,
            Price(row.price, precision=inst.price_precision),
            Quantity(row.size, precision=inst.size_precision),
            AggressorSide.NO_AGGRESSOR,
            TradeId(str(i)),
            ns,
            ns,
        )
        aggregator.handle_trade_tick(tick)

    if not drop_partial:
        # Force-flush the still-forming final bucket: advance the clock straight to the
        # aggregator's own next timer boundary (no need to recompute it independently).
        for handler in clock.advance_time(aggregator.next_close_ns):
            handler.handle()

    if not bars:
        return _empty_bars()
    rows = [
        {
            "ts": pd.Timestamp(bar.ts_event, unit="ns", tz="UTC"),
            "open": float(bar.open),
            "high": float(bar.high),
            "low": float(bar.low),
            "close": float(bar.close),
            "volume": float(bar.volume),
        }
        for bar in bars
    ]
    return pd.DataFrame(rows, columns=BAR_COLS)
