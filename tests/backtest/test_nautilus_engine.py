"""NautilusEngine — event-driven fidelity backtest via NautilusTrader.

Guarded by importorskip so the core suite stays green without the [nautilus] extra.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("nautilus_trader")

from quant.backtest.nautilus_engine import NautilusEngine
from quant.strategy.base import Signal, Strategy


class _BuyHold(Strategy):
    name = "buyhold"

    def signals(self, bars: pd.DataFrame) -> Signal:
        entries = pd.Series(False, index=bars.index)
        entries.iloc[1] = True  # enter on the 2nd bar, never exit
        exits = pd.Series(False, index=bars.index)
        return Signal(long_entries=entries, long_exits=exits)


class _EntryExit(Strategy):
    name = "entryexit"

    def __init__(self, entry_i: int, exit_i: int) -> None:
        self.entry_i = entry_i
        self.exit_i = exit_i

    def signals(self, bars: pd.DataFrame) -> Signal:
        entries = pd.Series(False, index=bars.index)
        entries.iloc[self.entry_i] = True
        exits = pd.Series(False, index=bars.index)
        exits.iloc[self.exit_i] = True
        return Signal(long_entries=entries, long_exits=exits)


def _rising_bars(n: int = 30, lo: float = 40000.0, hi: float = 44000.0) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=n, freq="1min", tz="UTC")
    px = np.linspace(lo, hi, n)
    eps = (hi - lo) / n * 0.1
    return pd.DataFrame(
        {"ts": idx, "open": px, "high": px + eps, "low": px - eps, "close": px, "volume": 10.0}
    )


def test_runs_and_reflects_the_trade() -> None:
    res = NautilusEngine().run(_rising_bars(), _BuyHold(), periods_per_year=252)
    assert len(res.equity) > 0
    # bought near 40k and held into 44k -> equity must rise
    assert res.equity.iloc[-1] > res.equity.iloc[0]


def test_equity_symbol_runs() -> None:
    # us.stock maps to a Nautilus Equity (USD, whole shares); buy-hold into a rise.
    res = NautilusEngine().run(
        _rising_bars(lo=100.0, hi=120.0), _BuyHold(), symbol="us.stock.AAPL", periods_per_year=252
    )
    assert res.equity.iloc[-1] > res.equity.iloc[0]


def test_fx_symbol_runs() -> None:
    # fx.spot maps to a Nautilus CurrencyPair; fx-scale prices.
    res = NautilusEngine().run(
        _rising_bars(lo=1.10, hi=1.16), _BuyHold(), symbol="fx.spot.EURUSD", periods_per_year=252
    )
    assert res.equity.iloc[-1] > res.equity.iloc[0]


def test_unknown_market_raises() -> None:
    with pytest.raises(ValueError):
        NautilusEngine().run(_rising_bars(), _BuyHold(), symbol="foo.bar.BAZ")


def test_slippage_reduces_equity() -> None:
    bars = _rising_bars()
    clean = NautilusEngine(prob_slippage=0.0).run(bars, _BuyHold(), periods_per_year=252)
    slipped = NautilusEngine(prob_slippage=1.0, random_seed=7).run(
        bars, _BuyHold(), periods_per_year=252
    )
    # adverse slippage on the entry fill -> final equity no higher than the clean run
    assert slipped.equity.iloc[-1] <= clean.equity.iloc[-1]


def test_commission_bps_reduces_equity() -> None:
    # commission_bps overrides the per-fill fee used in the reconstructed equity;
    # a higher fee must lower final equity (one buy fill in buy-hold).
    bars = _rising_bars()
    free = NautilusEngine(commission_bps=0.0).run(bars, _BuyHold(), periods_per_year=252)
    charged = NautilusEngine(commission_bps=50.0).run(bars, _BuyHold(), periods_per_year=252)
    assert charged.equity.iloc[-1] < free.equity.iloc[-1]


def test_commission_bps_magnitude_matches_notional() -> None:
    # the charged commission on the single buy ≈ notional * bps; 100bps costs ~2x 50bps.
    bars = _rising_bars()
    c50 = NautilusEngine(commission_bps=50.0).run(bars, _BuyHold(), periods_per_year=252)
    c100 = NautilusEngine(commission_bps=100.0).run(bars, _BuyHold(), periods_per_year=252)
    free = NautilusEngine(commission_bps=0.0).run(bars, _BuyHold(), periods_per_year=252)
    # position size is independent of the fee, so the final-equity gap == commission charged
    drag50 = free.equity.iloc[-1] - c50.equity.iloc[-1]
    drag100 = free.equity.iloc[-1] - c100.equity.iloc[-1]
    assert drag100 == pytest.approx(2 * drag50, rel=0.05)


def test_buy_hold_has_no_completed_trades() -> None:
    # one fill only (the entry) -> no round trip realized yet, so trade_stats should read
    # as "no trades" rather than fabricating a phantom close.
    res = NautilusEngine().run(_rising_bars(), _BuyHold(), periods_per_year=252)
    assert res.trades is not None
    assert res.trades.empty


def test_round_trip_produces_one_trade_matching_trade_stats_schema() -> None:
    from quant.backtest.trades import trade_stats

    bars = _rising_bars()
    res = NautilusEngine().run(
        bars, _EntryExit(2, 15), symbol="us.stock.AAPL", periods_per_year=252
    )
    assert res.trades is not None
    assert len(res.trades) == 1
    t = res.trades.iloc[0]
    assert t["ticker"] == "us.stock.AAPL"
    assert t["direction"] == 1
    assert t["pnl"] > 0.0  # bought low, sold high on a rising series
    assert t["entry_date"] < t["exit_date"]
    assert t["bars"] == 15 - 2 + 1

    stats = trade_stats(res.trades)  # the SAME trade_stats VectorEngine's harness uses
    assert stats["n_trades"] == 1.0
    assert stats["win_rate"] == 1.0
    assert stats["expectancy"] == pytest.approx(t["pnl"])


def test_commission_lowers_realized_trade_pnl() -> None:
    bars = _rising_bars()
    free = NautilusEngine(commission_bps=0.0).run(bars, _EntryExit(2, 15), periods_per_year=252)
    charged = NautilusEngine(commission_bps=50.0).run(bars, _EntryExit(2, 15), periods_per_year=252)
    assert charged.trades.iloc[0]["pnl"] < free.trades.iloc[0]["pnl"]


def test_instrument_for_cn_stock_with_exchange_suffix() -> None:
    from quant.backtest.nautilus_engine import _instrument_for

    ins = _instrument_for("cn.stock.001309.XSHE")
    assert ins.id.symbol.value == "001309"
    assert ins.id.venue.value == "XSHE"
    assert _instrument_for("cn.stock.600000.XSHG").id.venue.value == "XSHG"
