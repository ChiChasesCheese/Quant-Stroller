"""compute_metrics annualizes off the cadence axis (qs-lve.12).

The load-bearing test here is the FIRST one: every existing daily caller must keep
producing byte-identical numbers. The cadence kwargs are strictly additive.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.backtest.metrics import DEFAULT_PERIODS_PER_YEAR, compute_metrics
from quant.core.cadence import CadenceAnnualizationError


def _equity(n: int = 500, seed: int = 7) -> pd.Series:
    rng = np.random.default_rng(seed)
    rets = rng.normal(0.0004, 0.01, n)
    return pd.Series(
        100.0 * np.cumprod(1.0 + rets),
        index=pd.bdate_range("2022-01-03", periods=n, tz="UTC"),
    )


class TestDailyRegressionPin:
    """The old behaviour, pinned to the bit."""

    def test_legacy_default_is_still_252(self) -> None:
        assert DEFAULT_PERIODS_PER_YEAR == 252

    def test_no_kwargs_equals_explicit_252_byte_for_byte(self) -> None:
        eq = _equity()
        legacy = compute_metrics(eq).summary()
        pinned = compute_metrics(eq, periods_per_year=252).summary()
        assert legacy.keys() == pinned.keys()
        for key in legacy:
            # bit-level identity, not approx — annualization must not have moved
            assert float(legacy[key]).hex() == float(pinned[key]).hex(), key

    def test_positional_periods_per_year_still_works(self) -> None:
        eq = _equity()
        assert compute_metrics(eq, 252).sharpe == compute_metrics(eq).sharpe

    def test_daily_us_cadence_reproduces_the_legacy_number_exactly(self) -> None:
        # us.stock daily -> XNYS -> 252 sessions: the SAME constant the bare
        # default used, so opting a daily book into the cadence axis is a no-op.
        eq = _equity()
        legacy = compute_metrics(eq).summary()
        via_cadence = compute_metrics(eq, cadence="daily", market="us.stock").summary()
        for key in legacy:
            assert float(legacy[key]).hex() == float(via_cadence[key]).hex(), key


class TestCadenceDrivenAnnualization:
    def test_crypto_daily_annualizes_at_365_not_252(self) -> None:
        # 24x7 trades every calendar day; 252 under-states a crypto Sharpe.
        eq = _equity()
        crypto = compute_metrics(eq, cadence="daily", market="crypto.spot")
        legacy = compute_metrics(eq)
        assert crypto.sharpe != legacy.sharpe
        assert crypto.sharpe == pytest.approx(legacy.sharpe * np.sqrt(365 / 252), rel=1e-12)

    def test_minute_us_stock_uses_the_session_bounded_factor(self) -> None:
        eq = _equity()
        minute = compute_metrics(eq, cadence="minute", market="us.stock")
        base = compute_metrics(eq, periods_per_year=97_740)
        assert minute.sharpe == base.sharpe
        assert minute.cagr == base.cagr

    def test_minute_crypto_and_minute_us_stock_disagree(self) -> None:
        # Same curve, same cadence, different venue: 525_600 vs 97_740 periods.
        # The Sharpe scales by sqrt of that ratio (~2.32x) — this is exactly the
        # error a hardcoded 252 (or a hardcoded 365*24*60) would bake in.
        eq = _equity()
        us = compute_metrics(eq, cadence="minute", market="us.stock").sharpe
        crypto = compute_metrics(eq, cadence="minute", market="crypto.spot").sharpe
        assert crypto / us == pytest.approx(np.sqrt(525_600 / 97_740), rel=1e-12)
        assert abs(crypto) > abs(us)

    def test_tick_cadence_refuses_to_annualize(self) -> None:
        with pytest.raises(CadenceAnnualizationError):
            compute_metrics(_equity(), cadence="tick", market="crypto.spot")


class TestMisuse:
    def test_passing_both_periods_per_year_and_cadence_is_ambiguous_and_rejected(self) -> None:
        with pytest.raises(ValueError, match="both"):
            compute_metrics(_equity(), periods_per_year=252, cadence="daily", market="us.stock")

    def test_cadence_without_a_market_is_rejected(self) -> None:
        # There is no market-free annualization: the calendar IS the derivation.
        with pytest.raises(ValueError, match="market"):
            compute_metrics(_equity(), cadence="minute")

    def test_market_without_a_cadence_uses_the_market_declared_cadence(self) -> None:
        # us.stock declares cadence: daily -> 252, same as legacy.
        eq = _equity()
        assert compute_metrics(eq, market="us.stock").sharpe == compute_metrics(eq).sharpe

    def test_nonsense_cadence_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="cadence"):
            compute_metrics(_equity(), cadence="hourly", market="us.stock")

    def test_empty_equity_is_still_a_neutral_result(self) -> None:
        res = compute_metrics(pd.Series(dtype=float), cadence="minute", market="us.stock")
        assert res.equity.empty
        assert res.sharpe == 0.0
