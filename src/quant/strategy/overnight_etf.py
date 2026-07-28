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

**The live/backtest divergence, stated rather than hidden.** The measured book marks on BOTH
open and close: buy at the close, sell at the next open. A live node fed DAILY bars only hears
from the venue after the close, so the exit cannot be placed at the open from a bar callback
alone. :class:`OvernightEtfStrategy` therefore rebalances once per daily bar -- flatten, then
take the new selection -- which holds through the intraday session the backtest deliberately
avoided. That is a DIFFERENT book, and the paper track will show it as a gap; wiring a
separate open-time trigger is the fix, not pretending the two are the same.

The pure functions here (:func:`select_longs`, :func:`target_qty`) carry the whole decision, so
the Nautilus subclass stays thin enough to read and the logic stays testable as arithmetic.
"""

from __future__ import annotations

import math
from typing import Any

import pandas as pd

#: Lookback for the overnight-momentum gate, unchanged from the demoted book.
DEFAULT_WINDOW = 40
#: Gross exposure when fully invested, unchanged from the demoted book.
DEFAULT_GROSS = 0.95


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

        def __init__(self, config: Any) -> None:
            super().__init__(config)
            self._bars: dict[str, list[Any]] = {}

        def on_start(self) -> None:
            for bar_type in self.config.bar_types:
                self.subscribe_bars(bar_type)
                self.log.info(f"subscribed {bar_type}")

        def on_bar(self, bar: Any) -> None:
            code = str(bar.bar_type.instrument_id.symbol)
            self._bars.setdefault(code, []).append(bar)
            # Act once all names have reported the same day, so a selection is never made from
            # a partial cross-section -- that would rank today's names against yesterday's.
            n = len(self.config.bar_types)
            if len({len(v) for v in self._bars.values()}) != 1 or len(self._bars) != n:
                return

            opens = pd.DataFrame({c: [float(b.open) for b in v] for c, v in self._bars.items()})
            closes = pd.DataFrame({c: [float(b.close) for b in v] for c, v in self._bars.items()})
            picks = select_longs(opens, closes, window=self.config.window)
            if picks is None:
                self.log.info(f"warm-up: {len(opens)}/{self.config.window} bars")
                return

            equity = self._equity()
            last = {c: float(v[-1].close) for c, v in self._bars.items()}
            self.log.info(f"rebalance: picks={picks} equity={equity:,.0f}")
            self._flatten()
            for code in picks:
                qty = target_qty(
                    equity=equity,
                    n_slots=len(picks),
                    price=last.get(code, 0.0),
                    gross=self.config.gross,
                )
                if qty <= 0:
                    self.log.warning(
                        f"{code}: no price or no slot — skipping rather than "
                        f"sending an order at an invented price"
                    )
                    continue
                self._market(code, OrderSide.BUY, qty)

        # ------------------------------------------------------------------ helpers

        def _equity(self) -> float:
            account = self.portfolio.account(self.config.venue_obj)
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
                    for bt in self.config.bar_types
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
