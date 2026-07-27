"""BookSpec cadence axis + the end-to-end frequency-ladder split (qs-lve.12).

Two books, identical except for one config field, must take two different
engine paths end to end:

* ``cadence=None`` (daily, the default) -> reconcile-tick: ``run_track`` replays
  the book through ``LiveEngine.tick``, annualizing at the market's daily
  calendar. Byte-identical to the pre-cadence behaviour.
* ``cadence="minute"`` -> event-driven: tick prints are aggregated by
  ``time_bars`` at the cadence's ``bar_freq`` and fed one at a time into
  ``Strategy.on_bar`` (qs-lve.9), the callback a Nautilus ``TradingNode`` will
  drive in qs-lve.17.

No network, no mocks.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quant.core.cadence import Cadence, EnginePath
from quant.data.tick.aggregate import time_bars
from quant.papertrack import BookSpec, Schedule, run_track
from quant.strategy.base import Signal, Strategy


def _close_panel(n_days: int = 90) -> pd.DataFrame:
    idx = pd.bdate_range("2024-01-02", periods=n_days, tz="UTC")
    t = np.arange(n_days, dtype=float)
    return pd.DataFrame(
        {
            "AAA": 100.0 * (1.004 + 0.003 * np.sin(t / 5.0)).cumprod(),
            "BBB": 50.0 * (1.001 + 0.004 * np.cos(t / 7.0)).cumprod(),
        },
        index=idx,
    )


def _fixed_blend(
    panel: Mapping[str, pd.DataFrame], asof: pd.Timestamp, field: str
) -> dict[str, float]:
    return {"AAA": 0.5, "BBB": 0.4}


def _spec(**overrides: object) -> BookSpec:
    kwargs: dict[str, object] = dict(
        name="cadence_book",
        market="us.stock",
        universe=("AAA", "BBB"),
        target_weights=_fixed_blend,
        schedule=Schedule.monthly(),
        initial_cash=1_000_000.0,
        max_position_pct=0.60,
        max_gross_exposure=1.0,
        slippage_bps=0.0,
        min_trade_notional=0.0,
        expected_fee_bps=0.0,
    )
    kwargs.update(overrides)
    return BookSpec(**kwargs)  # type: ignore[arg-type]


def _rth_ticks(n_minutes: int = 5, per_minute: int = 6) -> pd.DataFrame:
    """Deterministic trade prints inside one XNYS regular session (2024-01-03)."""
    start = pd.Timestamp("2024-01-03 15:00", tz="UTC")  # 10:00 ET, mid-session
    step = pd.Timedelta(seconds=60 // per_minute)
    n = n_minutes * per_minute
    return pd.DataFrame(
        {
            "ts": [start + i * step for i in range(n)],
            "price": 100.0 + np.arange(n, dtype=float) * 0.05,
            "size": np.full(n, 10.0),
        }
    )


class _RisingCloseStrategy(Strategy):
    """Event-native strategy: long while the close rises, flat when it does not."""

    name = "rising_close"

    def __init__(self) -> None:
        self.seen: list[pd.Timestamp] = []
        self._prev: float | None = None

    def signals(self, bars: pd.DataFrame) -> Signal:
        up = bars["close"].diff() > 0
        return Signal(long_entries=up.fillna(False), long_exits=~up.fillna(False))

    def on_bar(self, bar: pd.Series) -> Signal | None:
        ts = pd.Timestamp(bar.name)
        self.seen.append(ts)
        close = float(bar["close"])
        up = self._prev is not None and close > self._prev
        self._prev = close
        idx = pd.DatetimeIndex([ts])
        return Signal(
            long_entries=pd.Series([up], index=idx),
            long_exits=pd.Series([not up], index=idx),
        )


class TestBookSpecCadenceField:
    def test_default_book_is_daily(self) -> None:
        spec = _spec()
        assert spec.cadence is None  # nothing declared
        assert spec.resolved_cadence is Cadence.DAILY  # falls back to the market yaml

    def test_book_cadence_overrides_the_market_default(self) -> None:
        assert _spec(cadence="minute").resolved_cadence is Cadence.MINUTE
        assert _spec(cadence=Cadence.SECOND).resolved_cadence is Cadence.SECOND

    def test_nonsense_cadence_fails_at_construction_not_at_run_time(self) -> None:
        with pytest.raises(ValueError, match="cadence"):
            _spec(cadence="hourly")

    def test_cadence_plan_is_the_resolved_decision(self) -> None:
        plan = _spec(cadence="minute").cadence_plan
        assert plan.market == "us.stock"
        assert plan.engine_path is EnginePath.EVENT_DRIVEN
        assert plan.bar_freq == "1min"
        assert plan.periods_per_year == 97_740

    def test_book_spec_stays_positionally_compatible(self) -> None:
        # cadence is appended last, so existing positional construction is unaffected.
        spec = BookSpec("positional", "us.stock", ("AAA",), _fixed_blend, Schedule.monthly())
        assert spec.cadence is None
        assert spec.resolved_cadence is Cadence.DAILY


class TestDailyPathE2E:
    def test_daily_book_chooses_reconcile_tick_and_replays_through_live_engine(
        self, tmp_path: Path
    ) -> None:
        spec = _spec()
        plan = spec.cadence_plan
        assert plan.engine_path is EnginePath.RECONCILE_TICK
        assert plan.session_aware is False
        assert plan.periods_per_year == 252

        res = run_track(spec, panel={"close": _close_panel()}, out_root=tmp_path)

        # the cron reconcile-tick path really ran: LiveEngine fills, one mark a day
        assert len(res.fills) > 0
        assert not res.equity.empty
        # and it annualized at the plan's factor (daily calendar x 1 mark/bar)
        assert res.periods_per_year == plan.periods_per_year == 252

    def test_daily_track_is_byte_identical_to_the_pre_cadence_behaviour(
        self, tmp_path: Path
    ) -> None:
        # The regression pin at the book level: declaring cadence explicitly must
        # reproduce the un-declared (legacy) run exactly.
        panel = {"close": _close_panel()}
        legacy = run_track(_spec(), panel=panel, out_root=None)
        declared = run_track(_spec(cadence="daily"), panel=panel, out_root=None)
        assert legacy.periods_per_year == declared.periods_per_year
        assert legacy.equity.to_numpy().tobytes() == declared.equity.to_numpy().tobytes()
        assert legacy.metrics.sharpe.hex() == declared.metrics.sharpe.hex()

    def test_run_track_refuses_an_intraday_book_instead_of_mis_annualizing_it(self) -> None:
        # run_track is the DAILY reconcile-tick replay; annualizing a minute book
        # at the daily calendar would silently inflate its Sharpe ~20x. The
        # event-driven replay is qs-lve.13.
        with pytest.raises(NotImplementedError, match="minute"):
            run_track(_spec(cadence="minute"), panel={"close": _close_panel()}, out_root=None)


class TestMinutePathE2E:
    def test_minute_book_aggregates_ticks_at_its_bar_freq_and_drives_on_bar(self) -> None:
        spec = _spec(cadence="minute")
        plan = spec.cadence_plan

        # 1. the cadence picks the event-driven path
        assert plan.engine_path is EnginePath.EVENT_DRIVEN
        assert plan.session_aware is True

        # 2. the cadence picks the time_bars frequency
        freq = plan.bar_freq
        assert freq == "1min"
        ticks = _rth_ticks(n_minutes=5)
        bars = time_bars(ticks, freq)
        assert len(bars) == 4  # the 5th minute is still forming -> withheld
        bars = bars.set_index("ts")

        # 3. every bar is inside the session the cadence declares
        from quant.core.cadence import cadence_session_mask

        assert cadence_session_mask(
            pd.DatetimeIndex(bars.index), plan.cadence, market=spec.market
        ).all()

        # 4. the event path is actually driven, one bar at a time
        strategy = _RisingCloseStrategy()
        assert strategy.supports_events() is True
        emitted = [strategy.on_bar(bars.iloc[k]) for k in range(len(bars))]
        assert all(sig is not None for sig in emitted)
        assert strategy.seen == list(bars.index)
        # monotonically rising synthetic prints -> long from the second bar on
        flags = [bool(sig.long_entries.iloc[0]) for sig in emitted if sig is not None]
        assert flags == [False, True, True, True]

    def test_a_batch_only_strategy_has_no_event_path(self) -> None:
        class _BatchOnly(Strategy):
            def signals(self, bars: pd.DataFrame) -> Signal:
                flat = pd.Series(False, index=bars.index)
                return Signal(long_entries=flat, long_exits=flat)

        assert _BatchOnly().supports_events() is False

    def test_second_cadence_aggregates_at_one_second(self) -> None:
        spec = _spec(cadence="second")
        plan = spec.cadence_plan
        assert plan.bar_freq == "1s"
        bars = time_bars(_rth_ticks(n_minutes=1, per_minute=6), plan.bar_freq)
        # 6 prints 10s apart -> 5 complete 1s buckets (the last is still forming)
        assert len(bars) == 5
        assert plan.periods_per_year == 97_740 * 60

    def test_tick_cadence_has_no_time_bar_and_no_annualization(self) -> None:
        plan = _spec(cadence="tick").cadence_plan
        assert plan.engine_path is EnginePath.EVENT_DRIVEN
        assert plan.bar_freq is None
        assert plan.periods_per_year is None
