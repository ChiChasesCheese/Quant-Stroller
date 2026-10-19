"""NautilusEngine — event-driven, execution-realistic backtest via NautilusTrader.

The *fidelity* gate to the vectorized research engine: it runs our `Strategy`'s
entry/exit signal through NautilusTrader's matching engine (real fills, slippage,
commissions) and returns a `BacktestResult` like the other engines, so reports /
regime / benchmark all work unchanged.

We don't rewrite strategies for Nautilus. A generic replay strategy submits
market **or limit** orders on the strategy's entry/exit bars. The signal source is
pluggable (``signal_source``): ``precompute`` (default) evaluates
`strategy.signals(bars)` over the full history once; ``incremental`` (qs-lve.7,
live-shaped) re-evaluates on ``bars[:k+1]`` at each bar ``k`` — the same truncation
semantics a live ``TradingNode`` sees — so the SAME strategy runs event-driven with
**backtest-live parity** (identical trades for causal strategies; non-causal ones
diverge and are already rejected by the research gate). Nautilus produces the
realistic *fills* (including ``FillModel(prob_fill_on_limit=...)`` queue /
resting-on-price non-fills — qs-m7l); we reconstruct a per-bar mark-to-market
equity curve from those fills + bar closes (Nautilus's account report is
event-indexed, so it doesn't track per-bar unrealized PnL — but reconstructing
NAV from real fills keeps the slippage/commission effect).

``nautilus_trader`` is a hard dependency of this repo (qs-jao4, #575 — the `[nautilus]`
extra is now an empty compatibility shell), so its imports below are module-level like
everywhere else post-jao4, not lazy/function-local (qs-6y5a: this file was jao4's
checklist miss, fixed here)."""

from __future__ import annotations

import re
from typing import Literal

import pandas as pd
from nautilus_trader.backtest.engine import BacktestEngine, BacktestEngineConfig
from nautilus_trader.backtest.models import FillModel, LatencyModel
from nautilus_trader.config import LoggingConfig
from nautilus_trader.model.currencies import USD
from nautilus_trader.model.data import BarType
from nautilus_trader.model.enums import AccountType, OmsType, OrderSide, TimeInForce
from nautilus_trader.model.identifiers import InstrumentId, Symbol, Venue
from nautilus_trader.model.instruments import Equity
from nautilus_trader.model.objects import Money, Price, Quantity
from nautilus_trader.persistence.wranglers import BarDataWrangler
from nautilus_trader.test_kit.providers import TestInstrumentProvider
from nautilus_trader.trading.strategy import Strategy as NautilusStrategy
from nautilus_trader.trading.strategy import StrategyConfig

from quant.backtest.metrics import BacktestResult, compute_metrics
from quant.strategy.base import Strategy

_COMMISSION_RE = re.compile(r"([-+]?\d*\.?\d+)")

OrderReplayType = Literal["market", "limit"]
# Where entry/exit decisions come from. ``precompute`` = signals over the full
# history once (backtest); ``incremental`` = re-evaluate on bars[:k+1] each bar,
# the live TradingNode truncation semantics (qs-lve.7 backtest-live parity).
SignalSource = Literal["precompute", "incremental"]


class NautilusEngine:
    def __init__(
        self,
        *,
        starting_balance: float = 1_000_000.0,
        trade_fraction: float = 0.95,
        prob_slippage: float = 0.0,
        prob_fill_on_limit: float = 1.0,
        order_type: OrderReplayType = "market",
        limit_offset_bps: float = 0.0,
        random_seed: int | None = None,
        commission_bps: float | None = None,
        signal_source: SignalSource = "precompute",
        latency_model_base_nanos: int = 0,
    ) -> None:
        if order_type not in ("market", "limit"):
            raise ValueError(f"order_type must be 'market' or 'limit', got {order_type!r}")
        if signal_source not in ("precompute", "incremental"):
            raise ValueError(
                f"signal_source must be 'precompute' or 'incremental', got {signal_source!r}"
            )
        if not 0.0 <= prob_fill_on_limit <= 1.0:
            raise ValueError(f"prob_fill_on_limit must be in [0, 1], got {prob_fill_on_limit}")
        if latency_model_base_nanos < 0:
            raise ValueError(
                f"latency_model_base_nanos must be >= 0, got {latency_model_base_nanos}"
            )
        self.starting_balance = starting_balance
        self.trade_fraction = trade_fraction
        self.prob_slippage = prob_slippage
        # Nautilus FillModel: P(fill | market rests on limit). Trade-through still fills.
        # Limit replay must wire this — never assume silent full fill (qs-m7l).
        self.prob_fill_on_limit = prob_fill_on_limit
        self.order_type: OrderReplayType = order_type
        # Passive join offset: BUY limit = close*(1 - bps/1e4), SELL = close*(1 + bps/1e4).
        self.limit_offset_bps = limit_offset_bps
        self.random_seed = random_seed
        self.signal_source: SignalSource = signal_source
        # Per-fill commission (bps of notional) used in the reconstructed equity, so e2e
        # cost is calibratable to your venue. ``None`` defaults to the market yaml's per-side
        # fee (config/markets/<market>.yaml via instrument_spec) when a symbol is given — so
        # the e2e cost is single-sourced with the vectorized path, not Nautilus's test-instrument
        # default. The replay sizes off the constant starting balance, so this fully determines cost.
        self.commission_bps = commission_bps
        # qs-uci7: order-submission round-trip latency (nanoseconds) fed into Nautilus's
        # ``LatencyModel``. Default 0 == no LatencyModel object is attached at all (see
        # _make_latency_model) — the historical backtest behavior (implicit zero latency) is
        # UNCHANGED, this is opt-in only. A daily-cadence book has never needed this (a 100ms
        # order-ack delay is noise against a full trading day); a minute-cadence book should
        # pass a real measured value — see _make_latency_model's docstring for the measurement
        # this repo has today.
        self.latency_model_base_nanos = latency_model_base_nanos

    def _make_fill_model(self) -> object | None:
        """Build Nautilus ``FillModel`` or ``None`` for the market-default path.

        Limit replay always attaches a model (so ``prob_fill_on_limit`` is never
        silently ignored). Market replay only attaches when ``prob_slippage > 0``,
        matching the historical behaviour.
        """
        if self.order_type == "market" and self.prob_slippage <= 0.0:
            return None
        model: object = FillModel(
            prob_fill_on_limit=self.prob_fill_on_limit,
            prob_slippage=self.prob_slippage,
            random_seed=self.random_seed,
        )
        return model

    def _make_latency_model(self) -> object | None:
        """Build Nautilus ``LatencyModel`` or ``None`` (qs-uci7).

        ``latency_model_base_nanos<=0`` (the default) returns ``None`` — no object is attached
        to the venue at all, which is Nautilus's own zero-latency simulation path, so daily-
        cadence golden backtests are byte-for-byte unchanged (never construct
        ``LatencyModel()`` with its own defaults here: that class defaults to a 1-SECOND base
        latency, which would silently change every existing result).

        No measured value is wired as a *default* — this stays explicit opt-in per book. For a
        caller who does want a real number: this repo has no IB Gateway installation, IB
        broker adapter, or gateway start/stop script (contrary to what an earlier ticket note
        assumed) to ping directly, so qs-uci7 measured the closest real, reachable proxy
        instead — round-trip HTTPS latency to Alpaca's paper-trading REST API (the broker this
        repo actually integrates, ``src/quant/broker/alpaca.py``), from this environment:
        warm/keep-alive connection ~75ms, cold (fresh TCP+TLS) ~235ms (8-sample curl probe,
        2026-07-28; not committed as a script — a one-off ``curl -w '%{time_total}'`` loop, no
        local process was started so there was nothing to stop). ~75-100ms is a defensible
        starting point for a minute book's ``latency_model_base_nanos=``; treat it as a
        transport-layer lower bound (real order-matching adds queueing/processing on top), not
        a load-bearing calibration — recalibrate from real fills once a minute PaperTrack book
        exists.
        """
        if self.latency_model_base_nanos <= 0:
            return None
        model: object = LatencyModel(base_latency_nanos=int(self.latency_model_base_nanos))
        return model

    def run(
        self,
        bars: pd.DataFrame,
        strategy: Strategy,
        *,
        symbol: str | None = None,
        periods_per_year: int = 525_600,
    ) -> BacktestResult:
        bars = _clean_ohlc(bars)
        fills = self._nautilus_fills(bars, strategy, symbol)
        # Single source of truth: an unset commission defaults to the market yaml's per-side fee
        # (config/markets/<market>.yaml via instrument_spec), so the e2e cost matches the
        # vectorized path instead of Nautilus's test-instrument default.
        commission_bps = self.commission_bps
        if commission_bps is None and symbol is not None:
            from quant.core.instruments import instrument_spec

            try:
                commission_bps = instrument_spec(".".join(symbol.split(".")[:2])).fee_bps
            except (KeyError, FileNotFoundError, ValueError):
                commission_bps = None
        equity = self._reconstruct_equity(bars, fills, commission_bps)
        result = compute_metrics(equity, periods_per_year=periods_per_year)
        # freqtrade-comparison A1/A7 parity: the vectorized engine derives trade-quality
        # stats (win rate / profit factor / expectancy) from weight segments; here we have
        # something strictly better — REAL fills — so pair them into the same trade schema
        # (`backtest.trades.trade_stats` reads either unchanged) instead of approximating.
        result.trades = _trades_from_fills(
            fills, bars.index, symbol=symbol, commission_bps=commission_bps
        )
        return result

    # ---- Nautilus run -> realistic fills -------------------------------------
    def _nautilus_fills(
        self, bars: pd.DataFrame, strategy: Strategy, symbol: str | None
    ) -> pd.DataFrame:
        instrument = _instrument_for(symbol)
        venue = instrument.id.venue
        currency = instrument.quote_currency

        df = bars  # already cleaned + ts-indexed by run()

        # Entry/exit decision per bar → (enter_long, enter_short, exiting). The
        # order-submission logic in on_bar is identical across sources; only where
        # the decision comes from differs (qs-lve.7 backtest-live parity).
        if self.signal_source == "precompute":
            sig = strategy.signals(bars)

            def _ns(flags: pd.Series | None) -> frozenset[int]:
                if flags is None:
                    return frozenset()
                return frozenset(
                    int(ts.value) for ts, v in zip(df.index, flags.to_numpy(), strict=False) if v
                )

            entry_ns = _ns(sig.long_entries)
            exit_ns = _ns(sig.long_exits)
            short_entry_ns = _ns(sig.short_entries)
            short_exit_ns = _ns(sig.short_exits)

            def _decide(bar) -> tuple[bool, bool, bool]:  # type: ignore[no-untyped-def]
                ts = bar.ts_event
                return (ts in entry_ns, ts in short_entry_ns, ts in exit_ns or ts in short_exit_ns)
        else:
            # incremental: at bar k the strategy sees only bars[:k+1] — the same
            # truncation a live TradingNode sees (on_bar fires once per bar, in order).
            # An event-native strategy (qs-lve.9 on_bar) reacts to the single new bar
            # holding its own state; otherwise we recompute signals over the prefix.
            _seen = {"k": 0}
            _events = strategy.supports_events()

            def _last(flags: pd.Series | None) -> bool:
                return bool(flags.iloc[-1]) if flags is not None and len(flags) else False

            def _decide(bar) -> tuple[bool, bool, bool]:  # type: ignore[no-untyped-def]
                k = _seen["k"]
                _seen["k"] = k + 1
                if _events:
                    s = strategy.on_bar(df.iloc[k])
                    if s is None:
                        return (False, False, False)
                else:
                    s = strategy.signals(df.iloc[: k + 1])
                return (
                    _last(s.long_entries),
                    _last(s.short_entries),
                    _last(s.long_exits) or _last(s.short_exits),
                )

        frac = self.trade_fraction
        bal = self.starting_balance
        use_limit = self.order_type == "limit"
        offset = self.limit_offset_bps / 10_000.0

        bar_type = BarType.from_str(f"{instrument.id}-1-MINUTE-LAST-EXTERNAL")

        class _ReplayConfig(StrategyConfig, frozen=True):  # type: ignore[call-arg,misc]
            bar_type: BarType

        class _Replay(NautilusStrategy):  # type: ignore[misc]
            def on_start(self) -> None:
                self.instrument = self.cache.instrument(self.config.bar_type.instrument_id)
                self.subscribe_bars(self.config.bar_type)

            def _limit_px(self, side: OrderSide, close: float):  # type: ignore[no-untyped-def]
                # Passive join: buy below / sell above by ``limit_offset_bps``.
                raw = close * (1.0 - offset) if side == OrderSide.BUY else close * (1.0 + offset)
                return self.instrument.make_price(raw)

            def _submit(self, side: OrderSide, qty, close: float) -> None:  # type: ignore[no-untyped-def]
                if use_limit:
                    self.submit_order(
                        self.order_factory.limit(
                            self.instrument.id,
                            side,
                            qty,
                            self._limit_px(side, close),
                            time_in_force=TimeInForce.GTC,
                        )
                    )
                else:
                    self.submit_order(self.order_factory.market(self.instrument.id, side, qty))

            def on_bar(self, bar) -> None:  # type: ignore[no-untyped-def]
                flat = self.portfolio.is_flat(self.instrument.id)
                close = float(bar.close)
                open_orders = self.cache.orders_open(instrument_id=self.instrument.id)
                enter_long, enter_short, exiting = _decide(bar)
                # A GTC entry that never filled belongs to the old signal. Cancel it
                # when that signal exits; otherwise a later trade-through can open a
                # stale position after the strategy already said to be flat.
                if flat and exiting and open_orders:
                    self.cancel_orders(open_orders)
                    return
                if enter_long and flat and not open_orders:
                    qty = self.instrument.make_qty(bal * frac / close)
                    self._submit(OrderSide.BUY, qty, close)
                elif enter_short and flat and not open_orders:
                    # SELL-to-open (the MARGIN/NETTING account allows a negative position);
                    # equity reconstruction already marks a short to market.
                    qty = self.instrument.make_qty(bal * frac / close)
                    self._submit(OrderSide.SELL, qty, close)
                elif exiting and not flat and not open_orders:
                    if use_limit:
                        net = float(self.portfolio.net_position(self.instrument.id))
                        if net > 0:
                            self._submit(OrderSide.SELL, self.instrument.make_qty(abs(net)), close)
                        elif net < 0:
                            self._submit(OrderSide.BUY, self.instrument.make_qty(abs(net)), close)
                    else:
                        self.close_all_positions(self.instrument.id)

        engine = BacktestEngine(
            config=BacktestEngineConfig(logging=LoggingConfig(bypass_logging=True))
        )
        engine.add_venue(
            venue=venue,
            oms_type=OmsType.NETTING,
            account_type=AccountType.MARGIN,
            base_currency=currency,
            starting_balances=[Money(self.starting_balance, currency)],
            fill_model=self._make_fill_model(),
            latency_model=self._make_latency_model(),
        )
        engine.add_instrument(instrument)
        engine.add_data(BarDataWrangler(bar_type=bar_type, instrument=instrument).process(df))
        engine.add_strategy(_Replay(config=_ReplayConfig(bar_type=bar_type)))
        engine.run()
        fills = engine.trader.generate_order_fills_report()
        engine.dispose()
        return fills

    # ---- fills + bar closes -> per-bar mark-to-market equity ------------------
    def _reconstruct_equity(
        self, bars: pd.DataFrame, fills: pd.DataFrame, commission_bps: float | None
    ) -> pd.Series:
        df = bars.set_index("ts") if "ts" in bars.columns else bars
        close = df["close"].astype(float)
        cash = self.starting_balance
        position = 0.0
        events: dict[pd.Timestamp, list[tuple[str, float, float, float]]] = {}
        for _, f in fills.iterrows():
            ts = pd.Timestamp(f["ts_last"]) if "ts_last" in f else pd.Timestamp(f["ts_init"])
            side = str(f["side"])
            qty = float(f["filled_qty"]) if "filled_qty" in f else float(f["quantity"])
            px = float(f["avg_px"])
            if commission_bps is not None:
                comm = qty * px * commission_bps / 1e4
            else:
                comm = _parse_commission(f.get("commissions", "0"))
            events.setdefault(ts, []).append((side, qty, px, comm))

        equity = []
        for ts, px_t in close.items():
            for side, qty, fpx, comm in events.get(ts, []):
                if side == "BUY":
                    cash -= qty * fpx + comm
                    position += qty
                else:
                    cash += qty * fpx - comm
                    position -= qty
            equity.append(cash + position * px_t)
        return pd.Series(equity, index=close.index, name="equity")


_TRADE_COLS = ["ticker", "entry_date", "exit_date", "direction", "pnl", "bars"]


def _trades_from_fills(
    fills: pd.DataFrame, index: pd.Index, *, symbol: str | None, commission_bps: float | None
) -> pd.DataFrame:
    """Pair consecutive real fills into a trade list (same schema as
    ``backtest.trades.trades_from_weights``: ticker/entry_date/exit_date/direction/pnl/bars).

    The replay strategy (``_Replay.on_bar``) only opens a new position while flat, so fills
    strictly alternate open/close — the first fill of a pair opens (BUY=long, SELL=short),
    the next closes it. ``bars`` counts index positions from entry to exit inclusive, matching
    the vectorized engine's convention. An unpaired trailing fill (open position at the end
    of the run, e.g. buy-and-hold) has no exit and is dropped — it isn't a realized trade yet.
    """
    ticker = symbol or ""
    if fills.empty:
        return pd.DataFrame(columns=_TRADE_COLS)

    def _fill_commission(qty: float, px: float, cell: object) -> float:
        if commission_bps is not None:
            return qty * px * commission_bps / 1e4
        return _parse_commission(cell)

    events = []
    for _, f in fills.iterrows():
        ts = pd.Timestamp(f["ts_last"]) if "ts_last" in f else pd.Timestamp(f["ts_init"])
        side = str(f["side"])
        qty = float(f["filled_qty"]) if "filled_qty" in f else float(f["quantity"])
        px = float(f["avg_px"])
        comm = _fill_commission(qty, px, f.get("commissions", "0"))
        events.append((ts, side, qty, px, comm))
    events.sort(key=lambda e: e[0])

    rows: list[dict[str, object]] = []
    open_event: tuple[pd.Timestamp, str, float, float, float] | None = None
    for ts, side, qty, px, comm in events:
        if open_event is None:
            open_event = (ts, side, qty, px, comm)
            continue
        entry_ts, entry_side, _entry_qty, entry_px, entry_comm = open_event
        direction = 1 if entry_side == "BUY" else -1
        gross = qty * (px - entry_px) if direction == 1 else qty * (entry_px - px)
        pnl = gross - entry_comm - comm
        bars_held = int(index.searchsorted(ts) - index.searchsorted(entry_ts)) + 1
        rows.append(
            {
                "ticker": ticker,
                "entry_date": entry_ts,
                "exit_date": ts,
                "direction": direction,
                "pnl": pnl,
                "bars": bars_held,
            }
        )
        open_event = None
    return pd.DataFrame(rows, columns=_TRADE_COLS)


def _parse_commission(cell: object) -> float:
    m = _COMMISSION_RE.search(str(cell))
    return float(m.group(1)) if m else 0.0


def _clean_ohlc(bars: pd.DataFrame) -> pd.DataFrame:
    """ts-indexed bars with OHLC clamped (high=max, low=min) and NaN-OHLC rows dropped.

    Nautilus validates ``high >= low`` strictly and rejects NaN bars; real intraday
    vendor data occasionally has a glitched/empty print, so we sanitize once up front
    (the same frame feeds both the matching engine and the equity reconstruction)."""
    df = (bars.set_index("ts") if "ts" in bars.columns else bars).copy()
    ohlc = ["open", "high", "low", "close"]
    df = df.dropna(subset=ohlc)
    df["high"] = df[ohlc].max(axis=1)
    df["low"] = df[ohlc].min(axis=1)
    if "volume" in df.columns:  # Nautilus rejects NaN volume (Quantity)
        df["volume"] = df["volume"].fillna(0.0).clip(lower=0.0)
    return df


# Known crypto bases -> Nautilus test instruments (USDT-quoted Binance pairs).
_CRYPTO_PROVIDERS = {"BTC": "btcusdt_binance", "ETH": "ethusdt_binance", "ADA": "adausdt_binance"}


def _price_precision_for(tick_size: float) -> int:
    """Decimal places implied by a yaml ``tick_size`` (0.01 -> 2, 1.0 -> 0)."""
    from decimal import Decimal

    exponent = Decimal(str(tick_size)).as_tuple().exponent
    return max(0, -int(exponent)) if isinstance(exponent, int) else 0


def _equity_from_spec(market_full: str, code: str, venue: str):  # type: ignore[no-untyped-def]
    """Build a Nautilus ``Equity`` whose id/venue/price_increment/lot_size all come from
    ``instrument_spec(market_full)`` (config/markets/<market>.yaml) -- the SAME source of
    truth :func:`quant.portfolio.sizing.target_shares` uses, instead of
    ``TestInstrumentProvider.equity()``'s market-blind fixture defaults (qs-30mv)."""
    from quant.core.instruments import instrument_spec

    spec = instrument_spec(market_full)
    precision = _price_precision_for(spec.tick_size)
    return Equity(
        instrument_id=InstrumentId(symbol=Symbol(code), venue=Venue(venue)),
        raw_symbol=Symbol(code),
        # a LABEL only: the book ledger is kept in Python, and its currency is checked against
        # the yaml's trading.currency in book_engine.book_account_currency (qs-2ytu.26)
        currency=USD,
        price_precision=precision,
        price_increment=Price(spec.tick_size, precision=precision),
        lot_size=Quantity.from_int(int(spec.lot_size)),
        ts_event=0,
        ts_init=0,
    )


def _instrument_for(symbol: str | None):  # type: ignore[no-untyped-def]
    """Map a ``<market>.<kind>.<code>`` symbol to a Nautilus instrument.

    ``None`` defaults to BTC/USDT (back-compat). crypto.spot uses the known USDT-quoted
    test pairs; fx.spot a CurrencyPair (both still ``TestInstrumentProvider`` fixtures --
    out of this ticket's scope, see qs-odmp for crypto options). us.stock / cn.stock build
    a real ``Equity`` from ``instrument_spec(market)`` (:func:`_equity_from_spec`) so
    ``price_increment``/``lot_size`` reflect the market yaml rather than a fixture default
    that happened to read 100 for every market regardless of what the yaml said (qs-30mv:
    this is why the old cn.stock board lot "worked" -- lot_size=100 was the fixture's
    constant, not something the yaml drove -- while us.stock silently got the same wrong
    100, just with no test loud enough to notice).

    **Nautilus's own Instrument fields are correct now, but they remain metadata, not
    enforcement.** nautilus-trader 1.221.0's ``Instrument.make_qty`` quantizes to the
    ``size_increment``'s DECIMAL PRECISION only (0 decimal places for an integer
    increment) -- never to an integer multiple/step of it -- and ``Equity`` additionally
    hardcodes ``size_increment=1`` regardless of ``lot_size`` (see
    ``nautilus_trader/model/instruments/equity.pyx``). A 150-share order against a
    lot_size=100 instrument is accepted unrounded by Nautilus itself; verified in
    ``tests/backtest/test_nautilus_engine.py::test_nautilus_lot_size_is_documented_decorative_not_enforced``.
    So retiring :func:`quant.portfolio.sizing.target_shares`'s Python-side lot rounding in
    favor of native Nautilus enforcement (qs-30mv's first-choice remedy, in full) is not
    achievable with this nautilus-trader version -- it is a genuine upstream limitation,
    not a design choice we made. ``target_shares`` stays the SOLE board-lot enforcement
    layer for both :class:`~quant.backtest.book_engine.BookNautilusEngine` (backtest) and
    :class:`~quant.execution.engine.LiveEngine` (live/paper); the two must never disagree
    on ``lot_size`` (that's a ``spec.lot_size == instrument.lot_size`` invariant, tested).
    Venue and quote currency are read off the returned instrument."""
    if symbol is None:
        return TestInstrumentProvider.btcusdt_binance()
    parts = symbol.split(".", 2)  # code may itself contain dots (cn "001309.XSHE")
    if len(parts) != 3:
        raise ValueError(f"NautilusEngine: cannot parse symbol {symbol!r}")
    market, kind, code = parts
    market_full = f"{market}.{kind}"
    if market_full == "crypto.spot":
        base = code.split("/")[0].upper()
        if base not in _CRYPTO_PROVIDERS:
            raise ValueError(
                f"NautilusEngine: crypto {base} not in {sorted(_CRYPTO_PROVIDERS)} "
                "(extend _CRYPTO_PROVIDERS or build a CurrencyPair)"
            )
        return getattr(TestInstrumentProvider, _CRYPTO_PROVIDERS[base])()
    if market_full == "us.stock":
        return _equity_from_spec(market_full, code, "XNAS")
    if market_full == "cn.stock":
        # A-share equity: exchange suffix (.XSHE/.XSHG) becomes the venue.
        base, _, suffix = code.partition(".")
        venue = "XSHG" if suffix == "XSHG" else "XSHE"
        return _equity_from_spec(market_full, base, venue)
    if market_full == "cn.futures":
        # CFFEX dated contract ``IC2509.CCFX``: venue CCFX. Built as a fully-funded linear
        # instrument in UNITS OF THE INDEX (price = index points, lot_size = the 200-unit
        # multiplier = one contract), not a Nautilus ``FuturesContract``: the book engine sizes
        # and books cash as ``qty * px`` in those units (target_shares / reconstruct_book_equity),
        # so a contract-denominated qty with a Nautilus-side multiplier would disagree with it.
        base, _, suffix = code.partition(".")
        return _equity_from_spec(market_full, base, suffix or "CCFX")
    if market_full == "fx.spot":
        pair = code if "/" in code else f"{code[:3]}/{code[3:]}"
        return TestInstrumentProvider.default_fx_ccy(pair)
    raise ValueError(f"NautilusEngine: no instrument mapping for {market_full!r}")
