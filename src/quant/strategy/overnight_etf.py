"""overnight_etf -- the demoted qs-z2m8 close->open ETF book as a native Nautilus Strategy.

**This one sends real orders.** It is the first strategy in this repo wired to an actual broker
execution client rather than a simulated one, so its behaviour is pinned by tests before it is
ever armed, and the signal is left exactly as the demoted book had it -- nothing about going
live is an opportunity to quietly re-tune.

**Honest provenance.** ``overnight_etf`` is DEMOTED (qs-z2m8), not confirmed. Its forward track
on real IB data reads Sharpe +1.33 / CAGR +10.0%, but alongside that: trading costs run
-4.05%/yr (friction eats ~40% of gross) and the drift attribution's residual sits at +2.00%/yr
with the wrong sign, which on a book with no established edge means cost is perturbing the
execution path. Paper trading is how those get settled -- it is not a claim that they are.

**Scheduled moments, not bar arrivals, and the schedule is the BOOK'S.**
:func:`quant.strategy.contract.decision_moments` derives them from the spec's ``mark_fields``
crossed with the market's own session config, so this module holds no times of its own. Driving
off bar arrival instead silently changed the book -- daily bars reach a live node only AFTER the
close, so the entry landed past its moment and the exit had nothing to fire on. That was a
design choice made wrongly the first time, not an inherent live/backtest divergence.

The pure functions here (:func:`select_longs`, :func:`target_qty`) carry the whole decision, so
the Nautilus subclass stays thin enough to read and the logic stays testable as arithmetic.
"""

from __future__ import annotations

import datetime as dt
import math
from datetime import time as _time
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

#: Lookback for the overnight-momentum gate, unchanged from the demoted book.
DEFAULT_WINDOW = 40
#: Gross exposure when fully invested, unchanged from the demoted book.
DEFAULT_GROSS = 0.95


_EXCHANGE_TZ = ZoneInfo("America/New_York")


def next_fire_utc(at: _time, *, now: dt.datetime | None = None) -> dt.datetime:
    """The next UTC instant at which exchange-local ``at`` occurs.

    Rolls to tomorrow once the moment has passed, so a timer set after the fact waits rather
    than firing immediately and trading at the wrong moment."""
    now = (now or dt.datetime.now(dt.UTC)).astimezone(_EXCHANGE_TZ)
    fire = now.replace(hour=at.hour, minute=at.minute, second=0, microsecond=0)
    if fire <= now:
        fire += dt.timedelta(days=1)
    return fire.astimezone(dt.UTC)


def select_longs(
    opens: pd.DataFrame, closes: pd.DataFrame, *, window: int = DEFAULT_WINDOW
) -> list[str] | None:
    """Names whose trailing ``window``-day overnight return sums positive.

    Returns ``None`` during warm-up -- deliberately distinct from ``[]``. "Not enough history
    yet" should leave existing positions alone; "the signal says hold nothing" should flatten
    them. Collapsing the two makes a cold start look like a sell signal."""
    overnight = (opens / closes.shift(1) - 1.0).dropna(how="all")
    if len(overnight) < window:
        return None
    mom = overnight.iloc[-window:].sum()
    return [str(c) for c in mom.index if float(mom.get(c, 0.0)) > 0.0]


def target_qty(*, equity: float, n_slots: int, price: float, gross: float = DEFAULT_GROSS) -> int:
    """Whole shares for one equal-weight slot.

    Rounds DOWN: rounding up overdraws the account, and an overdrawn order is rejected outright
    rather than partially filled -- so the position simply fails to exist, which is a far worse
    outcome than being a share light. Returns 0 for a missing price or an empty selection,
    because an order priced off nothing is worse than no order."""
    if n_slots <= 0 or price <= 0 or equity <= 0:
        return 0
    return math.floor(equity * gross / n_slots / price)


def build_strategy_class() -> type:
    """Define the Nautilus subclass on first use, keeping ``nautilus_trader`` a lazy import
    (the ``[nautilus]`` extra stays optional, as everywhere else in this package)."""
    from nautilus_trader.model.enums import OrderSide
    from nautilus_trader.trading.strategy import Strategy

    class OvernightEtfStrategy(Strategy):  # type: ignore[misc]
        """Daily-bar rebalance: flatten, then take the current overnight-momentum selection."""

        def __init__(self, book: Any) -> None:
            # Nautilus's Strategy enforces that `config` is a StrategyConfig, so the BOOK is
            # not passed through it -- Nautilus's config is Nautilus's contract, and smuggling
            # our own object through it would fail a type check that exists for good reason.
            # The book is injected as a plain attribute instead.
            super().__init__()
            self.book = book
            self._bars: dict[str, list[Any]] = {}
            self._quotes: dict[str, float] = {}

        def on_start(self) -> None:
            for bar_type in self.book.bar_types:
                self.subscribe_bars(bar_type)
                # Quote ticks alongside the daily bars: the SIGNAL is daily (overnight returns
                # need one open and one close), but the PRICE used to size an order should be
                # the live quote, not a close that is minutes stale by the time we act.
                self.subscribe_quote_ticks(bar_type.instrument_id)
            # Moments come from the BOOK crossed with the market calendar, never from
            # constants here — a strategy with its own idea of when to trade has already
            # forked from the book it is supposed to be running (see quant.strategy.contract).
            for moment in self.book.moments:
                fire = moment.next_utc()
                self.clock.set_timer(
                    name=moment.field,
                    interval=dt.timedelta(days=1),
                    start_time=fire,
                    callback=self._on_moment,
                )
                self.log.info(f"{moment.field} moment {moment.at} {moment.tz} → {fire.isoformat()}")

        def on_quote_tick(self, tick: Any) -> None:
            """Freshest tradable price per name. Bars say what happened; the quote says what we
            can actually transact at right now, and the two differ by exactly the gap that
            turns a backtest fill into a live one."""
            self._quotes[str(tick.instrument_id.symbol)] = (
                float(tick.bid_price + tick.ask_price) / 2
            )

        def on_bar(self, bar: Any) -> None:
            """Accumulate history only. Bars no longer TRIGGER trading -- the clock does.

            A daily bar reaches a live node after the close, so acting on its arrival would put
            the entry after the moment it is supposed to happen and leave the exit with nothing
            to fire on at all."""
            self._bars.setdefault(str(bar.bar_type.instrument_id.symbol), []).append(bar)

        def _on_moment(self, event: Any) -> None:
            # The timer is named after the mark field it realises, so the book's own
            # declaration decides what happens — "open" flattens, "close" enters.
            field = str(getattr(event, "name", ""))
            if field == "open":
                self.log.info("open moment — flattening")
                self._flatten()
                return
            self._enter()

        def _enter(self) -> None:
            n = len(self.book.bar_types)
            if len(self._bars) != n or len({len(v) for v in self._bars.values()}) != 1:
                self.log.info(f"entry skipped: {len(self._bars)}/{n} names have history")
                return
            opens = pd.DataFrame({c: [float(b.open) for b in v] for c, v in self._bars.items()})
            closes = pd.DataFrame({c: [float(b.close) for b in v] for c, v in self._bars.items()})
            picks = select_longs(opens, closes, window=self.book.window)
            if picks is None:
                self.log.info(f"warm-up: {len(opens)}/{self.book.window} bars")
                return

            equity = self._equity()
            self.log.info(f"entry moment: picks={picks} equity={equity:,.0f}")
            self._flatten()
            for code in picks:
                # Live quote first; the last close is the fallback when no quote has arrived.
                price = self._quotes.get(code) or float(self._bars[code][-1].close)
                qty = target_qty(
                    equity=equity, n_slots=len(picks), price=price, gross=self.book.gross
                )
                if qty <= 0:
                    self.log.warning(
                        f"{code}: no usable price — skipping rather than sending "
                        f"an order at an invented one"
                    )
                    continue
                self._market(code, OrderSide.BUY, qty)

        # ------------------------------------------------------------------ helpers

        def _equity(self) -> float:
            account = self.portfolio.account(self.book.venue_obj)
            if account is None:
                return 0.0
            total = account.balances_total()
            return float(next(iter(total.values())).as_double()) if total else 0.0

        def _flatten(self) -> None:
            """Close every open position before taking the new selection. A position that
            survives a rebalance is exposure nobody chose this bar."""
            for pos in self.cache.positions_open(strategy_id=self.id):
                self.close_position(pos)

        def _market(self, code: str, side: Any, qty: int) -> None:
            from nautilus_trader.model.identifiers import InstrumentId
            from nautilus_trader.model.objects import Quantity

            iid = next(
                (
                    bt.instrument_id
                    for bt in self.book.bar_types
                    if str(bt.instrument_id.symbol) == code
                ),
                None,
            )
            if iid is None or not isinstance(iid, InstrumentId):
                return
            order = self.order_factory.market(
                instrument_id=iid, order_side=side, quantity=Quantity.from_int(qty)
            )
            self.submit_order(order)
            self.log.info(f"submitted {side} {qty} {iid}")

    return OvernightEtfStrategy
