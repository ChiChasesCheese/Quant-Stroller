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


def test_instrument_for_cn_futures_contract_on_ccfx() -> None:
    """A CFFEX dated contract ``IC2509.CCFX`` maps to venue CCFX; its lot is ONE contract in
    index units (the 200 CNY/pt multiplier) and its tick 0.2 pt — both from cn_futures.yaml."""
    from quant.backtest.nautilus_engine import _instrument_for
    from quant.core.instruments import instrument_spec

    spec = instrument_spec("cn.futures")
    ins = _instrument_for("cn.futures.IC2509.CCFX")
    assert ins.id.symbol.value == "IC2509"
    assert ins.id.venue.value == "CCFX"
    assert float(ins.lot_size) == spec.lot_size == 200.0
    assert float(ins.price_increment) == spec.tick_size == 0.2


# --- qs-30mv: instrument_spec is the source of truth for lot/tick, not a -------------
# --- TestInstrumentProvider fixture coincidence --------------------------------------


def test_instrument_for_us_stock_lot_and_tick_match_instrument_spec() -> None:
    """us.stock's yaml says lot_size=1; ``TestInstrumentProvider.equity()`` used to
    return lot_size=100 regardless of market -- a silent mismatch qs-30mv found on the
    one market where the wrong constant is loudest (whole-share US names)."""
    from quant.backtest.nautilus_engine import _instrument_for
    from quant.core.instruments import instrument_spec

    spec = instrument_spec("us.stock")
    ins = _instrument_for("us.stock.AAPL")
    assert float(ins.lot_size) == spec.lot_size == 1.0
    assert float(ins.price_increment) == spec.tick_size


def test_instrument_for_cn_stock_lot_and_tick_match_instrument_spec() -> None:
    """cn.stock's board-lot of 100 must come FROM instrument_spec, not from
    ``TestInstrumentProvider.equity()`` happening to default to 100 for every market it
    is asked for (qs-30mv: the old code passed this test by coincidence, not design --
    it would have returned 100 even if the yaml said otherwise)."""
    from quant.backtest.nautilus_engine import _instrument_for
    from quant.core.instruments import instrument_spec

    spec = instrument_spec("cn.stock")
    ins = _instrument_for("cn.stock.600000.XSHG")
    assert float(ins.lot_size) == spec.lot_size == 100.0
    assert float(ins.price_increment) == spec.tick_size


def test_nautilus_lot_size_is_documented_decorative_not_enforced() -> None:
    """qs-30mv's central finding: nautilus-trader 1.221.0's ``Instrument.make_qty``
    quantizes to the size_increment's DECIMAL PRECISION only (0 decimal places for an
    integer increment) -- never to an integer multiple/step of it, and ``Equity``
    additionally hardcodes ``size_increment=1`` regardless of ``lot_size``. A 150-share
    order on a lot_size=100 instrument is accepted unrounded by Nautilus itself.

    This is why ``target_shares`` (``quant.portfolio.sizing``) remains the SOLE board-lot
    enforcement layer in both the backtest (``BookNautilusEngine._replay``) and the live
    (``LiveEngine``) paths: Nautilus's own Instrument fields are correct, spec-sourced
    metadata now (see the two tests above) but not an enforcement mechanism -- see
    ``_instrument_for``'s docstring for the full writeup and the upstream evidence."""
    from quant.backtest.nautilus_engine import _instrument_for

    ins = _instrument_for("cn.stock.600000.XSHG")
    assert float(ins.lot_size) == 100.0
    # Nautilus passes a non-lot-multiple straight through -- no quantization happens here.
    assert float(ins.make_qty(150)) == 150.0


# --- qs-lve.7: incremental (live-shaped) signal source + backtest-live parity ----


class _ThresholdCross(Strategy):
    """Causal: long on an up-cross of ``enter_at``, exit on an up-cross of
    ``exit_at`` (``exit_at > enter_at`` → a completed round trip on a rising path).

    Reads only ``close`` and ``close.shift(1)`` — no lookahead — so computing on
    ``bars[:k+1]`` (the incremental / live-shaped source) yields the same flag at
    bar ``k`` as computing on the full history. Non-causal strategies would diverge.
    """

    name = "threshold"

    def __init__(self, enter_at: float, exit_at: float) -> None:
        self.enter_at = enter_at
        self.exit_at = exit_at

    def signals(self, bars: pd.DataFrame) -> Signal:
        close = bars["close"]
        prev = close.shift(1)
        long_entries = (prev <= self.enter_at) & (close > self.enter_at)
        long_exits = (prev <= self.exit_at) & (close > self.exit_at)
        return Signal(long_entries=long_entries.fillna(False), long_exits=long_exits.fillna(False))


def test_signal_source_validation() -> None:
    with pytest.raises(ValueError):
        NautilusEngine(signal_source="bogus")  # type: ignore[arg-type]


def test_incremental_source_produces_the_trade() -> None:
    # Crosses 42k on the way up (exit threshold never reached) → enter and hold
    # into the rise. The incremental (live-shaped) source must actually trade.
    res = NautilusEngine(signal_source="incremental").run(
        _rising_bars(), _ThresholdCross(enter_at=42000.0, exit_at=1e12), periods_per_year=252
    )
    assert res.equity.iloc[-1] > res.equity.iloc[0]


def test_incremental_matches_precompute_for_causal_strategy() -> None:
    """Backtest-live parity (qs-lve.7): for a *causal* strategy the incremental
    signal source (bar k sees only bars[:k+1], the live truncation semantics)
    makes the SAME completed trades and the SAME equity curve as precompute."""
    bars = _rising_bars()
    pre = NautilusEngine(signal_source="precompute").run(
        bars, _ThresholdCross(enter_at=42000.0, exit_at=43500.0), periods_per_year=252
    )
    inc = NautilusEngine(signal_source="incremental").run(
        bars, _ThresholdCross(enter_at=42000.0, exit_at=43500.0), periods_per_year=252
    )
    pd.testing.assert_series_equal(pre.equity, inc.equity)
    assert len(pre.trades) == len(inc.trades) >= 1
    pd.testing.assert_frame_equal(pre.trades, inc.trades)


# --- qs-lve.9: event-native Strategy (on_bar) runs through the incremental source --


class _EventThresholdCross(Strategy):
    """Event-native twin of _ThresholdCross: same causal cross logic, but decided
    in a STATEFUL on_bar (remembers prev close) instead of batch signals()."""

    name = "event-threshold"

    def __init__(self, enter_at: float, exit_at: float) -> None:
        self.enter_at = enter_at
        self.exit_at = exit_at
        self._prev: float | None = None

    def signals(self, bars: pd.DataFrame) -> Signal:
        close = bars["close"]
        prev = close.shift(1)
        le = (prev <= self.enter_at) & (close > self.enter_at)
        lx = (prev <= self.exit_at) & (close > self.exit_at)
        return Signal(long_entries=le.fillna(False), long_exits=lx.fillna(False))

    def on_bar(self, bar: pd.Series) -> Signal | None:
        c = float(bar["close"])
        p = self._prev
        self._prev = c
        le = p is not None and p <= self.enter_at < c
        lx = p is not None and p <= self.exit_at < c
        idx = pd.Index([bar.name])
        return Signal(
            long_entries=pd.Series([le], index=idx),
            long_exits=pd.Series([lx], index=idx),
        )


def test_event_native_strategy_matches_signals_twin_via_incremental() -> None:
    """qs-lve.9: an on_bar event strategy, driven per-bar by the incremental source,
    makes the SAME trades + equity as its batch-signals twin (_ThresholdCross)."""
    bars = _rising_bars()
    sig_twin = NautilusEngine(signal_source="incremental").run(
        bars, _ThresholdCross(enter_at=42000.0, exit_at=43500.0), periods_per_year=252
    )
    event = NautilusEngine(signal_source="incremental").run(
        bars, _EventThresholdCross(enter_at=42000.0, exit_at=43500.0), periods_per_year=252
    )
    pd.testing.assert_series_equal(sig_twin.equity, event.equity)
    assert len(sig_twin.trades) == len(event.trades) >= 1
    pd.testing.assert_frame_equal(sig_twin.trades, event.trades)
