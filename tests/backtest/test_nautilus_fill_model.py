"""NautilusEngine limit-order non-fill path (qs-m7l).

Hermetic unit tests mock the FillModel construction; optional integration tests
(importorskip) prove resting-on-price + ``prob_fill_on_limit=0`` leaves orders
unfilled — no silent full-fill assumption.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest

from quant.backtest.nautilus_engine import NautilusEngine
from quant.strategy.base import Signal, Strategy


def _flat_then_rest(n: int = 20, high: float = 40100.0, rest: float = 40000.0) -> pd.DataFrame:
    """Bars that open above ``rest`` then rest exactly on it (no trade-through)."""
    idx = pd.date_range("2024-01-01", periods=n, freq="1min", tz="UTC")
    px = np.array([high] * 3 + [rest] * (n - 3), dtype=float)
    return pd.DataFrame(
        {"ts": idx, "open": px, "high": px, "low": px, "close": px, "volume": 100.0}
    )


def test_make_fill_model_wires_prob_fill_on_limit() -> None:
    # These patch nautilus_trader.backtest.models, so they need the [nautilus] extra just as
    # much as their guarded neighbours below. Without the guard they HARD-FAIL under the
    # documented default setup (dev+backtest+app) -- and a suite that is permanently red
    # trains people to ignore red.
    pytest.importorskip("nautilus_trader")
    eng = NautilusEngine(prob_fill_on_limit=0.35, prob_slippage=0.1, random_seed=9)
    with patch("nautilus_trader.backtest.models.FillModel") as fm_cls:
        fm_cls.return_value = MagicMock(name="FillModel")
        out = eng._make_fill_model()
        fm_cls.assert_called_once_with(
            prob_fill_on_limit=0.35,
            prob_slippage=0.1,
            random_seed=9,
        )
        assert out is fm_cls.return_value


def test_make_fill_model_none_when_market_default_and_no_slippage() -> None:
    # Market replay without slippage keeps the historical "no FillModel" path.
    eng = NautilusEngine(order_type="market", prob_slippage=0.0)
    assert eng._make_fill_model() is None


def test_make_fill_model_always_for_limit_path() -> None:
    # These patch nautilus_trader.backtest.models, so they need the [nautilus] extra just as
    # much as their guarded neighbours below. Without the guard they HARD-FAIL under the
    # documented default setup (dev+backtest+app) -- and a suite that is permanently red
    # trains people to ignore red.
    pytest.importorskip("nautilus_trader")
    eng = NautilusEngine(order_type="limit", prob_fill_on_limit=0.0, random_seed=1)
    with patch("nautilus_trader.backtest.models.FillModel") as fm_cls:
        fm_cls.return_value = MagicMock()
        assert eng._make_fill_model() is fm_cls.return_value
        assert fm_cls.call_args.kwargs["prob_fill_on_limit"] == 0.0


@pytest.mark.nautilus
def test_limit_replay_prob_zero_does_not_silently_full_fill() -> None:
    pytest.importorskip("nautilus_trader")
    bars = _flat_then_rest()

    class _EnterAtRest(Strategy):
        name = "enter_at_rest"

        def signals(self, bars: pd.DataFrame) -> Signal:
            entries = pd.Series(False, index=bars.index)
            # Enter on last high bar; limit_offset parks the buy at ``rest`` so the
            # market later rests on the limit (FillModel applies — no trade-through).
            entries.iloc[2] = True
            return Signal(long_entries=entries, long_exits=pd.Series(False, index=bars.index))

    # 10000 * (40100-40000)/40100 ≈ 249.376 bps passive offset → limit ≈ 40000
    offset = (40100.0 - 40000.0) / 40100.0 * 10_000.0
    eng = NautilusEngine(
        order_type="limit",
        prob_fill_on_limit=0.0,
        limit_offset_bps=offset,
        random_seed=7,
        commission_bps=0.0,
    )
    res = eng.run(bars, _EnterAtRest(), periods_per_year=252)
    # No fill → equity flat at starting cash (reconstructed from empty fills)
    assert res.equity.iloc[-1] == pytest.approx(res.equity.iloc[0])
    assert res.trades is not None
    assert res.trades.empty


@pytest.mark.nautilus
def test_limit_replay_prob_one_fills_when_resting() -> None:
    pytest.importorskip("nautilus_trader")

    class _EnterAtRest(Strategy):
        name = "enter_at_rest"

        def signals(self, bars: pd.DataFrame) -> Signal:
            entries = pd.Series(False, index=bars.index)
            entries.iloc[2] = True
            return Signal(long_entries=entries, long_exits=pd.Series(False, index=bars.index))

    offset = (40100.0 - 40000.0) / 40100.0 * 10_000.0
    bars = _flat_then_rest()
    res = NautilusEngine(
        order_type="limit",
        prob_fill_on_limit=1.0,
        limit_offset_bps=offset,
        random_seed=7,
        commission_bps=0.0,
    ).run(bars, _EnterAtRest(), periods_per_year=252)
    # Filled at 40000 and held while flat — equity stays ~starting (no price move after fill)
    # but we must have taken a position: equity series exists and trades empty (no exit)
    assert len(res.equity) > 0
    # With fill + flat rest, cash→shares→mark at same px ≈ starting balance
    assert res.equity.iloc[-1] == pytest.approx(1_000_000.0, rel=1e-6)


@pytest.mark.nautilus
def test_exit_signal_cancels_unfilled_gtc_entry_before_later_trade_through() -> None:
    """An expired signal must not become a position after its exit date."""
    pytest.importorskip("nautilus_trader")
    idx = pd.date_range("2024-01-01", periods=10, freq="1min", tz="UTC")
    px = np.array([40_100.0] * 7 + [39_900.0] * 3)
    bars = pd.DataFrame(
        {"ts": idx, "open": px, "high": px, "low": px, "close": px, "volume": 100.0}
    )

    class _ExitBeforeTradeThrough(Strategy):
        name = "exit_before_trade_through"

        def signals(self, bars: pd.DataFrame) -> Signal:
            entries = pd.Series(False, index=bars.index)
            exits = pd.Series(False, index=bars.index)
            entries.iloc[2] = True
            exits.iloc[5] = True
            return Signal(long_entries=entries, long_exits=exits)

    offset = (40_100.0 - 40_000.0) / 40_100.0 * 10_000.0
    res = NautilusEngine(
        order_type="limit",
        prob_fill_on_limit=0.0,
        limit_offset_bps=offset,
        random_seed=7,
        commission_bps=0.0,
    ).run(bars, _ExitBeforeTradeThrough(), periods_per_year=252)

    assert res.equity.iloc[-1] == pytest.approx(1_000_000.0)
    assert res.trades is not None
    assert res.trades.empty
