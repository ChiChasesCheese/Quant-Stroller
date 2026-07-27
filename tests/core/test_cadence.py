"""Cadence axis (qs-lve.12) — the frequency ladder as a first-class config axis.

Spec: ``docs/architecture/live-and-event-driven.md`` §4. These tests ARE the spec:
a cadence tier picks the live engine path, the annualization factor, and the session
edges. No network — annualization comes from ``exchange_calendars`` bundled data.
"""

from __future__ import annotations

import dataclasses

import pandas as pd
import pytest

from quant.core.cadence import (
    DEFAULT_CADENCE,
    Cadence,
    CadenceAnnualizationError,
    CadencePlan,
    EnginePath,
    cadence_session_mask,
    engine_path,
    market_cadence,
    periods_per_year,
    resolve_cadence,
    session_aware_for,
)


class TestCadenceType:
    def test_the_ladder_is_exactly_four_tiers(self) -> None:
        assert [c.value for c in Cadence] == ["daily", "minute", "second", "tick"]

    def test_the_enum_is_the_twin_of_the_config_schema_vocabulary(self) -> None:
        # The vocabulary lives in quant.config_markets (which must not import
        # quant.core — import-linter acyclicity); this pins the two together so the
        # schema can never accept a rung the enum does not have.
        from quant.config_markets import CADENCE_ALIASES, CADENCE_VALUES

        assert tuple(c.value for c in Cadence) == CADENCE_VALUES
        assert set(CADENCE_ALIASES.values()) <= set(CADENCE_VALUES)
        assert DEFAULT_CADENCE.value in CADENCE_VALUES

    def test_parse_accepts_canonical_names_case_insensitively(self) -> None:
        assert Cadence.parse("daily") is Cadence.DAILY
        assert Cadence.parse(" MINUTE ") is Cadence.MINUTE
        assert Cadence.parse("Second") is Cadence.SECOND
        assert Cadence.parse(Cadence.TICK) is Cadence.TICK

    def test_parse_accepts_the_unambiguous_bar_freq_aliases(self) -> None:
        # "1min"/"1s"/"1d" are the pandas offset aliases the bar seam already speaks.
        assert Cadence.parse("1d") is Cadence.DAILY
        assert Cadence.parse("1D") is Cadence.DAILY
        assert Cadence.parse("1min") is Cadence.MINUTE
        assert Cadence.parse("1s") is Cadence.SECOND

    @pytest.mark.parametrize(
        "bad",
        ["", "hourly", "1m", "5min", "weekly", "monthly", "day", "ticks", "none"],
    )
    def test_parse_rejects_nonsense_with_the_valid_set_in_the_message(self, bad: str) -> None:
        # "1m" is deliberately rejected: pandas reads it as month-end, humans as minute.
        with pytest.raises(ValueError, match="cadence"):
            Cadence.parse(bad)

    def test_parse_rejects_non_string(self) -> None:
        with pytest.raises(TypeError):
            Cadence.parse(60)  # type: ignore[arg-type]

    def test_ordering_runs_coarse_to_fine(self) -> None:
        assert Cadence.DAILY < Cadence.MINUTE < Cadence.SECOND < Cadence.TICK
        assert Cadence.TICK > Cadence.DAILY
        assert Cadence.MINUTE <= Cadence.MINUTE
        assert sorted(Cadence, key=lambda c: c.rank)[0] is Cadence.DAILY
        # ordering is by ladder rank, NOT by the lexicographic str order it inherits
        assert sorted([Cadence.TICK, Cadence.DAILY, Cadence.MINUTE]) == [
            Cadence.DAILY,
            Cadence.MINUTE,
            Cadence.TICK,
        ]

    def test_ordering_against_a_non_cadence_is_a_type_error(self) -> None:
        with pytest.raises(TypeError):
            _ = Cadence.DAILY < "minute"

    def test_bar_freq_maps_each_tier_to_the_time_bars_frequency(self) -> None:
        assert Cadence.DAILY.bar_freq == "1D"
        assert Cadence.MINUTE.bar_freq == "1min"
        assert Cadence.SECOND.bar_freq == "1s"
        # tick has NO time bar — it is the raw event stream (tick/volume bars are a
        # different clock, chosen per strategy, not implied by the cadence tier).
        assert Cadence.TICK.bar_freq is None

    def test_bar_freq_is_a_valid_pandas_offset(self) -> None:
        for cadence in (Cadence.DAILY, Cadence.MINUTE, Cadence.SECOND):
            freq = cadence.bar_freq
            assert freq is not None
            assert pd.Timedelta(freq) > pd.Timedelta(0)

    def test_is_intraday_splits_the_ladder_at_the_daily_boundary(self) -> None:
        assert Cadence.DAILY.is_intraday is False
        assert all(c.is_intraday for c in (Cadence.MINUTE, Cadence.SECOND, Cadence.TICK))

    def test_default_is_daily_so_every_existing_book_keeps_its_shape(self) -> None:
        assert DEFAULT_CADENCE is Cadence.DAILY


class TestEnginePath:
    """Section 4: daily keeps the cron reconcile-tick; intraday goes event-driven."""

    def test_daily_stays_on_the_cron_reconcile_tick(self) -> None:
        assert engine_path(Cadence.DAILY) is EnginePath.RECONCILE_TICK

    @pytest.mark.parametrize("cadence", [Cadence.MINUTE, Cadence.SECOND, Cadence.TICK])
    def test_intraday_tiers_go_event_driven(self, cadence: Cadence) -> None:
        assert engine_path(cadence) is EnginePath.EVENT_DRIVEN

    def test_engine_path_accepts_a_raw_string(self) -> None:
        assert engine_path("minute") is EnginePath.EVENT_DRIVEN

    def test_engine_path_is_exactly_two_options(self) -> None:
        # Two live paths, not three — we never double-open a second live engine.
        assert {p.value for p in EnginePath} == {"reconcile_tick", "event_driven"}


class TestAnnualization:
    """periods_per_year is DERIVED from the market calendar — never guessed."""

    def test_daily_us_equity_is_unchanged_at_252(self) -> None:
        # Regression pin: every existing daily backtest annualizes at the XNYS
        # session count. This number must not move.
        assert periods_per_year(Cadence.DAILY, "XNYS") == 252

    def test_daily_matches_the_legacy_clock_helper_byte_for_byte(self) -> None:
        from quant.core.clock import daily_periods_per_year

        for calendar in ("XNYS", "XSHG", "24x7", "24x5", "not-a-real-calendar"):
            assert periods_per_year(Cadence.DAILY, calendar) == daily_periods_per_year(calendar)

    def test_minute_us_stock_is_session_bounded_not_wall_clock(self) -> None:
        # XNYS trades 6.5h/session over 252 sessions — with three 2024 half-days
        # (Jul 3, Nov 29, Dec 24) that is 97_740 real trading minutes, NOT
        # 365*24*60 = 525_600 and NOT even the nominal 390*252 = 98_280.
        ppy = periods_per_year(Cadence.MINUTE, "XNYS")
        assert ppy == 97_740
        assert ppy < 390 * 252  # half-days are counted honestly
        assert ppy < 525_600  # a US book does not trade overnight

    def test_minute_crypto_spot_is_24x7_because_crypto_never_closes(self) -> None:
        # Crypto genuinely trades every wall-clock minute: 1440 * 365.
        assert periods_per_year(Cadence.MINUTE, "24x7") == 525_600

    def test_minute_us_stock_is_far_smaller_than_crypto_for_the_same_cadence(self) -> None:
        # The whole point of deriving from a calendar: the SAME cadence annualizes
        # ~5.4x differently on a session-bounded venue vs a 24/7 one.
        us = periods_per_year(Cadence.MINUTE, "XNYS")
        crypto = periods_per_year(Cadence.MINUTE, "24x7")
        assert crypto / us > 5.0

    def test_minute_cn_stock_excludes_the_lunch_break(self) -> None:
        # XSHG is 09:30-11:30 + 13:00-15:00 = 240 min/session, not the 330 minutes
        # between open and close. 242 sessions in 2024.
        assert periods_per_year(Cadence.MINUTE, "XSHG") == 242 * 240

    def test_minute_fx_is_weekday_continuous(self) -> None:
        # 24x5: 24h a day, ~252 weekday sessions a year.
        assert periods_per_year(Cadence.MINUTE, "24x5") == 252 * 1440

    def test_second_is_exactly_sixty_times_minute(self) -> None:
        for calendar in ("XNYS", "XSHG", "24x7", "24x5"):
            assert periods_per_year(Cadence.SECOND, calendar) == 60 * periods_per_year(
                Cadence.MINUTE, calendar
            )

    def test_tick_has_no_honest_factor_and_raises(self) -> None:
        # Ticks arrive irregularly; "ticks per year" is not derivable from a
        # calendar. Guessing one would be a lie, so we refuse.
        with pytest.raises(CadenceAnnualizationError, match="tick"):
            periods_per_year(Cadence.TICK, "XNYS")
        with pytest.raises(CadenceAnnualizationError):
            periods_per_year(Cadence.TICK, "24x7")

    def test_intraday_on_an_unknown_calendar_raises_instead_of_guessing(self) -> None:
        # daily falls back to 252 (legacy, pinned above); intraday has no such
        # defensible fallback — a made-up session length is a fabricated Sharpe.
        with pytest.raises(CadenceAnnualizationError, match="calendar"):
            periods_per_year(Cadence.MINUTE, "not-a-real-calendar")


class TestSessionBoundaries:
    """Cadence drives the session edges the intraday path masks on."""

    def test_daily_is_not_session_aware(self) -> None:
        # A daily bar IS the session; masking it by minute-of-day is meaningless.
        assert session_aware_for(Cadence.DAILY) is False

    @pytest.mark.parametrize("cadence", [Cadence.MINUTE, Cadence.SECOND, Cadence.TICK])
    def test_intraday_is_session_aware(self, cadence: Cadence) -> None:
        assert session_aware_for(cadence) is True

    def test_minute_mask_drops_overnight_bars_for_us_stock(self) -> None:
        idx = pd.to_datetime(
            [
                "2024-01-03 13:00",  # 08:00 ET pre-market
                "2024-01-03 16:00",  # 11:00 ET RTH
                "2024-01-03 20:00",  # 15:00 ET RTH
                "2024-01-03 22:00",  # 17:00 ET after close
                "2024-01-06 16:00",  # Saturday
            ],
            utc=True,
        )
        mask = cadence_session_mask(idx, Cadence.MINUTE, market="us.stock")
        assert mask.tolist() == [False, True, True, False, False]

    def test_minute_mask_keeps_everything_for_crypto(self) -> None:
        idx = pd.date_range("2024-01-06 00:00", periods=8, freq="1min", tz="UTC")
        assert cadence_session_mask(idx, Cadence.MINUTE, market="crypto.spot").all()

    def test_daily_mask_is_all_true_because_daily_bars_are_already_sessions(self) -> None:
        idx = pd.to_datetime(["2024-01-03", "2024-01-06"], utc=True)  # incl. a Saturday
        assert cadence_session_mask(idx, Cadence.DAILY, market="us.stock").all()

    def test_extended_hours_widens_the_minute_mask_opt_in_only(self) -> None:
        idx = pd.to_datetime(["2024-01-03 10:00", "2024-01-03 22:00"], utc=True)  # 05:00/17:00 ET
        rth = cadence_session_mask(idx, Cadence.MINUTE, market="us.stock")
        ext = cadence_session_mask(idx, Cadence.MINUTE, market="us.stock", extended=True)
        assert rth.tolist() == [False, False]
        assert ext.tolist() == [True, True]


class TestMarketConfigPlumbing:
    def test_every_shipped_market_declares_a_cadence(self) -> None:
        from quant.config import market_ids

        for market in market_ids():
            assert isinstance(market_cadence(market), Cadence)

    def test_every_shipped_market_is_daily_today(self) -> None:
        # Honest current state: nothing is on the event loop yet (qs-lve.13 is the
        # first intraday book). This test is the tripwire on that claim.
        from quant.config import market_ids

        assert {market_cadence(m) for m in market_ids()} == {Cadence.DAILY}

    def test_book_override_beats_the_market_default(self) -> None:
        # Documented precedence: BookSpec (specific) > market yaml > DAILY.
        assert resolve_cadence("us.stock") is Cadence.DAILY
        assert resolve_cadence("us.stock", override="minute") is Cadence.MINUTE
        assert resolve_cadence("us.stock", override=Cadence.TICK) is Cadence.TICK
        assert resolve_cadence("us.stock", override=None) is Cadence.DAILY

    def test_a_nonsense_override_is_rejected_at_resolve_time(self) -> None:
        with pytest.raises(ValueError, match="cadence"):
            resolve_cadence("us.stock", override="hourly")


class TestCadencePlan:
    """The resolved decision qs-lve.17 consumes to configure a TradingNode."""

    def test_daily_us_stock_plan(self) -> None:
        plan = CadencePlan.resolve("us.stock")
        assert plan.cadence is Cadence.DAILY
        assert plan.calendar == "XNYS"
        assert plan.engine_path is EnginePath.RECONCILE_TICK
        assert plan.periods_per_year == 252
        assert plan.bar_freq == "1D"
        assert plan.session_aware is False

    def test_minute_us_stock_plan(self) -> None:
        plan = CadencePlan.resolve("us.stock", cadence="minute")
        assert plan.engine_path is EnginePath.EVENT_DRIVEN
        assert plan.periods_per_year == 97_740
        assert plan.bar_freq == "1min"
        assert plan.session_aware is True

    def test_second_crypto_plan(self) -> None:
        plan = CadencePlan.resolve("crypto.spot", cadence="second")
        assert plan.calendar == "24x7"
        assert plan.engine_path is EnginePath.EVENT_DRIVEN
        assert plan.periods_per_year == 365 * 86_400
        assert plan.bar_freq == "1s"

    def test_tick_plan_carries_no_annualization_and_says_so(self) -> None:
        plan = CadencePlan.resolve("crypto.spot", cadence="tick")
        assert plan.engine_path is EnginePath.EVENT_DRIVEN
        assert plan.bar_freq is None
        assert plan.periods_per_year is None  # None == "no honest factor", not 0
        with pytest.raises(CadenceAnnualizationError):
            plan.require_periods_per_year()

    def test_require_periods_per_year_returns_the_int_when_it_exists(self) -> None:
        assert CadencePlan.resolve("us.stock").require_periods_per_year() == 252

    def test_plan_is_frozen_so_a_resolved_decision_cannot_drift(self) -> None:
        plan = CadencePlan.resolve("us.stock")
        with pytest.raises(dataclasses.FrozenInstanceError):
            plan.cadence = Cadence.TICK  # type: ignore[misc]
