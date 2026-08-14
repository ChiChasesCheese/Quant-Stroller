"""In-memory paper broker for crypto **options** — the `crypto.option` order path.

`qs-cob3` (spec ``docs/superpowers/specs/2026-07-22-crypto-options-book-design.md``
Phase 3). This is a :class:`~quant.broker.base.BaseBroker` subclass, *not* a parallel
options ABC: ``submit`` / ``cancel`` / ``modify`` / ``acknowledge`` / ``positions`` /
``account`` keep the same contract as :class:`~quant.broker.paper.PaperBroker`, and
``BrokerRouter.for_symbol`` dispatches to it purely on the ``crypto.option`` prefix.
It is fully hermetic — no venue, no network, no keys.

Why a separate class at all: three things about a written option are structurally
different from spot/perp, and every one of them is exactly what the naked
short-variance diagnostic (``research/crypto_vrp_harvest_e2e.py``, ~2.6 "Sharpe")
priced at zero.

1. **Shorts lock collateral.** Selling premium is not free negative exposure; it ties
   up margin, and margin — not cash — is what caps how much a small book can sell.
2. **Contracts die.** A position that reaches expiry *settles* (long receives
   intrinsic, short is assigned and pays it). It never silently persists, which is how
   a naive option backtest carries a free position forever.
3. **The book is wide.** A seller crosses a real bid/ask on every entry *and* exit.
   On the accumulated Deribit chain the median half-spread for what a seller would
   actually trade (<10d, ATM±5%) is **1.20 vol points**, p75 ≈ 27 (research-log
   2026-07-26) — orders of magnitude worse than the 12 bps spot haircut.

Units (read this before wiring a caller — the two-currency convention is the one
real footgun here). Deribit BTC/ETH options are *inverse*: premium is quoted **in the
coin**, per unit of underlying, while the account here is denominated in the
settlement currency (USD by default).

- ``bid`` / ``ask`` / ``mark`` arguments are **coin** premium per unit of underlying
  (Deribit's native quote: ``0.05`` = 0.05 BTC).
- ``underlying`` is the underlying index in the **settlement currency** (USD).
- Internally, and in every :class:`~quant.core.types.Position` / ``Account`` this
  broker returns, premium is the settlement-currency value per contract
  (``coin_premium * contract_size * underlying``). A short therefore carries a
  negative ``market_value`` — the liability it actually is.

**Simplifications, all deliberately conservative** (the rule for this build: when a
real venue rule is not modelled, over-charge, never under-charge):

- *Margin* is a flat ``trading.short_margin_pct`` (0.15, Deribit's **ATM** rate) of the
  underlying notional, plus the position's current mark liability (mirroring the
  ``+ mark_price`` term in Deribit's schedule). Deribit tapers the percentage toward a
  0.10 floor as a short goes OTM, and **portfolio margin** nets the legs of a straddle
  — both would charge *less* than we do. Not modelled: we over-margin OTM shorts and
  multi-leg books, i.e. this broker lets you sell **less** premium than Deribit would.
- *Fees* are ``fees.taker_bps`` / ``fees.maker_bps`` (3 bps) of the **underlying**
  notional — Deribit's actual base. Deribit then caps the fee at **12.5% of the
  premium**; that cap is **not** modelled, so cheap (deep-OTM, near-dated) contracts
  are over-charged. Deliberate: the cap only ever reduces the bill.
- *Liquidation* is crude on purpose: one all-or-nothing force-close of every short when
  equity falls below maintenance, filled ``gap_through_pct`` **through** the quoted ask.
  No partial ladder, no auction, no insurance fund. It exists so that a paper sell-vol
  book cannot report smooth rent while quietly running an account it would have lost.
- *Settlement price* is the last known index, not Deribit's 30-minute pre-expiry
  average. Assignment is cash, at 08:00 UTC on the expiry date.
- **Not modelled here at all**: funding on the delta-hedge leg. That leg is a
  ``crypto.perp`` order and belongs to the perp broker; per the spec the delta hedge is
  a ``Strategy``, never broker special-casing. Anyone quoting a P&L from this broker
  alone is quoting an unhedged book.
- No queue-position model (``PaperBroker.queue_ahead_multiple``): the chain snapshots
  carry no per-level traded volume, so a queue proxy would be invented, not measured.
  Resting limits fill on a genuine two-sided cross (``ask <= limit`` to buy), which is
  already stricter than a mid-touch.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, time
from uuid import uuid4

from quant.broker.base import BaseBroker
from quant.broker.order_state import ensure_mutable, transition
from quant.config import market_config
from quant.core.market_structure import MarketStructure
from quant.core.symbols import Symbol
from quant.core.types import Account, Order, OrderSide, OrderStatus, OrderType, Position
from quant.data.options.instrument import OptionContract, parse_option_symbol

#: Deribit settles every expiry at 08:00 UTC on the named date.
SETTLEMENT_TIME = time(8, 0)


class OptionMarketDataError(RuntimeError):
    """A margin / settlement calculation needs an underlying index that was never set.

    Raised rather than defaulted: a missing index would silently price collateral (or an
    assignment) at zero, which reads as "this short is free"."""


@dataclass(frozen=True)
class OptionSettlement:
    """One expired contract, settled in cash at the underlying index."""

    symbol: Symbol
    contracts: float  # signed: negative = a written contract that was assigned
    settlement_price: float  # underlying index in settlement currency
    intrinsic: float  # settlement-currency intrinsic per contract
    fee: float  # delivery fee charged (ITM only), settlement currency
    cash_flow: float  # signed cash hitting the account, fee included


@dataclass(frozen=True)
class OptionLiquidation:
    """A short force-closed after a maintenance-margin breach, filled through the ask."""

    symbol: Symbol
    contracts: float  # signed size that was closed (negative = the short being bought back)
    fill_price: float  # settlement-currency premium per contract actually paid
    quoted_price: float  # what the screen showed before the gap-through haircut


def _settlement_ts(contract: OptionContract) -> datetime:
    return datetime.combine(contract.expiry, SETTLEMENT_TIME, tzinfo=UTC)


class PaperOptionsBroker(BaseBroker):
    """Paper venue for ``crypto.option.*`` — margined shorts, real spreads, real expiry.

    Mirrors :class:`~quant.broker.paper.PaperBroker`'s lifecycle (market orders fill
    immediately; limits go ``SUBMITTED`` -> :meth:`acknowledge` -> ``OPEN`` and rest until
    the book crosses them) and adds the option-specific machinery documented at module
    level. Structural constants (contract size, lot size, tick, short margin, fees) come
    from ``config/markets/crypto_option.yaml`` via :class:`MarketStructure` /
    :func:`market_config`; **none of them are relaxed for small capital** (``CLAUDE.md``
    §资金规模) — the Deribit 0.1-contract lot floor bites harder at small size, and that
    is a finding, not a knob."""

    name = "paper-options"
    supported_markets = ("crypto.option",)

    def __init__(
        self,
        initial_cash: float = 100_000.0,
        *,
        market: str = "crypto.option",
        half_spread_pct: float = 0.025,
        gap_through_pct: float = 0.20,
        maintenance_margin_pct: float | None = None,
        delivery_fee_bps: float = 1.5,
        limit_expire_marks: int | None = None,
        chase_on_expire: bool = False,
        currency: str = "USD",
        now: datetime | None = None,
        positions: list[Position] | None = None,
    ) -> None:
        """``half_spread_pct`` — the premium fraction :meth:`set_mark` puts on each side
        when a caller has a mark but no two-sided quote. The 2.5% default is *derived*,
        not measured directly: the measured 1.20-vol-point ATM half-spread
        (research-log 2026-07-26) is ~2.4% of a short-dated ATM premium at 50 vol. It is a
        calm-regime **prior** for one point on the surface — pass real ``bid``/``ask``
        from the chain snapshot via :meth:`set_quote` for anything that will be quoted as
        a result. ``gap_through_pct`` is how far through the ask a forced liquidation
        fills. ``maintenance_margin_pct`` defaults to half the initial rate (Deribit's
        own ratio)."""
        self.structure = MarketStructure.from_market(market)
        if not self.structure.is_option:
            raise ValueError(f"{market!r} is not an option market (trading.instrument_kind)")
        cfg = market_config(market)
        trading = cfg.get("trading", {})
        fees = cfg.get("fees", {})
        self.market = market
        self.contract_size = self.structure.contract_size
        self.lot_size = float(trading.get("lot_size") or 0.0)
        self.tick_size = float(trading.get("tick_size") or 0.0)
        self.taker_bps = float(fees.get("taker_bps") or 0.0)
        self.maker_bps = float(fees.get("maker_bps") or 0.0)
        margin_pct = self.structure.short_margin_pct
        if margin_pct is None:  # pragma: no cover - guarded by the yaml contract
            raise ValueError(f"{market!r} declares no trading.short_margin_pct")
        self.short_margin_pct = float(margin_pct)
        self.maintenance_margin_pct = (
            self.short_margin_pct / 2.0
            if maintenance_margin_pct is None
            else maintenance_margin_pct
        )
        self.half_spread_pct = half_spread_pct
        self.gap_through_pct = gap_through_pct
        self.delivery_fee_bps = delivery_fee_bps
        self.limit_expire_marks = limit_expire_marks
        self.chase_on_expire = chase_on_expire
        self.currency = currency

        self._cash = initial_cash
        self._positions: dict[str, Position] = {str(p.symbol): p for p in positions or []}
        self._orders: dict[str, Order] = {}
        self._quotes: dict[str, tuple[float, float]] = {}
        self._underlying: dict[str, float] = {}
        self._resting_age: dict[str, int] = {}
        self._now = now
        self.settlements: list[OptionSettlement] = []
        self.liquidations: list[OptionLiquidation] = []

    # ------------------------------------------------------------------ clock
    def now(self) -> datetime:
        """Broker time. Explicit when driven by a backtest/replay, wall-clock otherwise."""
        return self._now if self._now is not None else datetime.now(tz=UTC)

    def set_time(self, now: datetime) -> list[OptionSettlement]:
        """Advance the clock, settling anything that expired on the way (never silently held)."""
        self._now = now
        return self.settle_expiries()

    # ------------------------------------------------------------------ market data
    def set_quote(
        self,
        symbol: Symbol,
        *,
        bid: float,
        ask: float,
        underlying: float | None = None,
        ts: datetime | None = None,
    ) -> None:
        """Push a two-sided option quote (**coin** premium) + the underlying index (USD).

        This is the preferred entry point: a seller's cost is the spread it crosses, and
        the chain snapshot carries real ``bid``/``ask``. Advancing ``ts`` settles any
        contract that expired first, then re-checks maintenance margin."""
        if bid < 0 or ask < 0 or ask < bid:
            raise ValueError(f"invalid option quote bid={bid} ask={ask}")
        contract = parse_option_symbol(symbol)
        if underlying is not None:
            if underlying <= 0:
                raise ValueError(f"underlying index must be positive, got {underlying}")
            self._underlying[contract.underlying] = underlying
        self._index(contract)  # fail loud now rather than mis-margin later
        if ts is not None:
            self._now = ts
            self.settle_expiries()
        self._quotes[str(symbol)] = (bid, ask)
        self._reprice(symbol)
        self._process_resting(symbol)
        self._check_liquidation()

    def set_mark(
        self,
        symbol: Symbol,
        price: float,
        volume: float = 0.0,
        *,
        underlying: float | None = None,
        ts: datetime | None = None,
    ) -> None:
        """Mark-only fallback: synthesize a quote at ``price * (1 ∓ half_spread_pct)``.

        Signature-compatible with :meth:`PaperBroker.set_mark` so a generic driver
        (``LiveEngine``) can push marks unchanged; ``volume`` is accepted and ignored (no
        queue model — see the module docstring). Using this instead of :meth:`set_quote`
        means the spread is a *prior*, not a measurement — say so in any result."""
        del volume
        half = max(0.0, price * self.half_spread_pct)
        self.set_quote(symbol, bid=price - half, ask=price + half, underlying=underlying, ts=ts)

    def set_underlying(self, underlying: str, price: float, ts: datetime | None = None) -> None:
        """Push the underlying index alone (e.g. a BTC move between chain snapshots).

        Margin and settlement both key off this, so a spot crash re-margins the book —
        and can liquidate it — even with no fresh option quote."""
        if price <= 0:
            raise ValueError(f"underlying index must be positive, got {price}")
        self._underlying[underlying] = price
        if ts is not None:
            self._now = ts
            self.settle_expiries()
        self._check_liquidation()

    def get_order(self, order_id: str) -> Order | None:
        return self._orders.get(order_id)

    # ------------------------------------------------------------------ order path
    def submit(self, order: Order) -> Order:
        if order.id is not None and order.id in self._orders:
            return self._orders[order.id]  # retry-safe: no double-submit
        if not self.supports(order.symbol):
            order.status = OrderStatus.REJECTED
            return order
        try:
            contract = parse_option_symbol(order.symbol)
        except ValueError:
            order.status = OrderStatus.REJECTED
            return order
        if self.now() >= _settlement_ts(contract):
            # The contract-life gate at order level: no trading a name past its expiry
            # (the panel-level twin is market_structure.enforce_contract_life).
            order.status = OrderStatus.REJECTED
            return order
        if not self._lot_ok(order.qty):
            order.status = OrderStatus.REJECTED
            return order
        if str(order.symbol) not in self._quotes:
            order.status = OrderStatus.REJECTED
            return order
        if order.type == OrderType.LIMIT:
            return self._submit_limit(order)
        return self._submit_market(order)

    def _lot_ok(self, qty: float) -> bool:
        """Deribit's 0.1-contract minimum/increment — a structural floor, never relaxed."""
        if qty <= 0:
            return False
        if self.lot_size <= 0:
            return True
        lots = qty / self.lot_size
        return abs(lots - round(lots)) < 1e-9 and round(lots) >= 1

    def _snap_tick(self, price: float) -> float:
        if self.tick_size <= 0:
            return price
        return round(price / self.tick_size) * self.tick_size

    def _submit_market(self, order: Order) -> Order:
        bid, ask = self._quotes[str(order.symbol)]
        order.arrival_price = (bid + ask) / 2.0
        # A taker pays the offer / hits the bid — the seller friction the diagnostic ignored.
        return self._fill_at(order, ask if order.side == OrderSide.BUY else bid, taker=True)

    def _submit_limit(self, order: Order) -> Order:
        if order.limit_price is None or self._snap_tick(order.limit_price) <= 0:
            # Sub-tick (or missing) limits are rejected, not silently rounded to zero —
            # tick_size is a structural constraint, not a display convention.
            order.status = OrderStatus.REJECTED
            return order
        bid, ask = self._quotes[str(order.symbol)]
        order.limit_price = self._snap_tick(order.limit_price)
        if order.post_only and self._crosses(order, bid, ask):
            order.status = OrderStatus.REJECTED  # maker-only order that would take
            return order
        order.arrival_price = (bid + ask) / 2.0
        order.id = uuid4().hex
        order.status = transition(OrderStatus.PENDING, OrderStatus.SUBMITTED)
        order.filled_qty = 0.0
        order.avg_fill_price = None
        order.created_at = datetime.now(tz=UTC)
        self._orders[order.id] = order
        return order

    def acknowledge(self, order_id: str) -> Order:
        order = self._require(order_id)
        if order.status in (OrderStatus.OPEN, OrderStatus.PARTIAL, OrderStatus.FILLED):
            return order  # idempotent re-ack
        order.status = transition(order.status, OrderStatus.OPEN)
        quote = self._quotes.get(str(order.symbol))
        if quote is not None and self._marketable(order, *quote):
            # Marketable on arrival: the order crossed the book, so it pays the taker fee
            # (and fills at its own limit, which is at or worse than the touch).
            return self._fill_at(order, float(order.limit_price or 0.0), taker=True)
        self._resting_age[order_id] = 0
        return order

    def modify(
        self,
        order_id: str,
        *,
        qty: float | None = None,
        limit_price: float | None = None,
    ) -> Order:
        order = self._require(order_id)
        ensure_mutable(order.status, action="modify")
        if qty is not None:
            order.qty = qty
        if limit_price is not None:
            order.limit_price = self._snap_tick(limit_price)
        return order

    def cancel(self, order_id: str) -> None:
        order = self._require(order_id)
        ensure_mutable(order.status, action="cancel")
        order.status = transition(order.status, OrderStatus.CANCELED)
        self._resting_age.pop(order_id, None)

    def open_orders(self) -> list[Order]:
        return [o for o in self._orders.values() if o.status in (OrderStatus.OPEN,)]

    @staticmethod
    def _marketable(order: Order, bid: float, ask: float) -> bool:
        """Has the *opposite* side of the book reached this limit?

        Stricter than PaperBroker's single-mark touch: a resting buy needs a real offer
        at or below its limit, not a mid that merely brushed it."""
        px = order.limit_price
        if px is None:
            return False
        return ask <= px if order.side == OrderSide.BUY else bid >= px

    @staticmethod
    def _crosses(order: Order, bid: float, ask: float) -> bool:
        px = order.limit_price
        if px is None:
            return False
        return px >= ask if order.side == OrderSide.BUY else px <= bid

    def _process_resting(self, symbol: Symbol) -> None:
        key = str(symbol)
        bid, ask = self._quotes[key]
        for oid, order in list(self._orders.items()):
            if str(order.symbol) != key or order.status != OrderStatus.OPEN:
                continue
            if self._marketable(order, bid, ask):
                self._fill_at(order, float(order.limit_price or 0.0), taker=False)
                self._resting_age.pop(oid, None)
                continue
            age = self._resting_age.get(oid, 0) + 1
            self._resting_age[oid] = age
            if self.limit_expire_marks is not None and age >= self.limit_expire_marks:
                if self.chase_on_expire:
                    taker_px = ask if order.side == OrderSide.BUY else bid
                    self._fill_at(order, taker_px, taker=True)
                else:
                    order.status = transition(order.status, OrderStatus.EXPIRED)
                self._resting_age.pop(oid, None)

    # ------------------------------------------------------------------ accounting
    def _index(self, contract: OptionContract) -> float:
        px = self._underlying.get(contract.underlying)
        if px is None:
            raise OptionMarketDataError(
                f"no underlying index for {contract.underlying!r} — cannot margin or settle "
                f"{contract.deribit_name}; push one via set_quote(..., underlying=) "
                "or set_underlying()"
            )
        return px

    def _to_settlement_ccy(self, symbol: Symbol, coin_premium: float) -> float:
        """Coin premium per unit of underlying -> settlement-currency premium per contract."""
        return coin_premium * self.contract_size * self._index(parse_option_symbol(symbol))

    def _notional(self, symbol: Symbol, contracts: float) -> float:
        return abs(contracts) * self.contract_size * self._index(parse_option_symbol(symbol))

    def _mark_price(self, symbol: Symbol) -> float | None:
        quote = self._quotes.get(str(symbol))
        if quote is None:
            return None
        return self._to_settlement_ccy(symbol, (quote[0] + quote[1]) / 2.0)

    def _reprice(self, symbol: Symbol) -> None:
        key = str(symbol)
        pos = self._positions.get(key)
        mark = self._mark_price(symbol)
        if pos is not None and mark is not None:
            self._positions[key] = pos.model_copy(update={"market_price": mark})

    @staticmethod
    def _equity_of(cash: float, positions: dict[str, Position]) -> float:
        return cash + sum((p.market_value or 0.0) for p in positions.values())

    def _margin_of(self, positions: dict[str, Position], *, pct: float) -> float:
        """Collateral a book of written contracts locks: ``pct * notional + mark liability``.

        The second term mirrors Deribit's ``+ mark_price``: a short you could buy back for
        more than you sold it needs that difference collateralized too. Longs contribute
        nothing (their loss is bounded by the premium already paid)."""
        total = 0.0
        for pos in positions.values():
            if pos.qty >= 0:
                continue
            price = pos.market_price if pos.market_price is not None else pos.avg_price
            total += pct * self._notional(pos.symbol, pos.qty) + abs(pos.qty) * price
        return total

    def margin_used(self) -> float:
        """Initial margin locked by the written contracts in the book (BaseBroker seam)."""
        return self._margin_of(self._positions, pct=self.short_margin_pct)

    def free_collateral(self) -> float:
        """Equity not pledged against shorts — what a further sale can actually consume."""
        return self._equity_of(self._cash, self._positions) - self.margin_used()

    def _upsert(
        self,
        positions: dict[str, Position],
        symbol: Symbol,
        qty_delta: float,
        fill_price: float,
    ) -> dict[str, Position]:
        """Pure position update (used both to *simulate* a fill and to commit it)."""
        out = dict(positions)
        key = str(symbol)
        mark = self._mark_price(symbol) or fill_price
        existing = out.get(key)
        if existing is None:
            if qty_delta != 0:
                out[key] = Position(
                    symbol=symbol, qty=qty_delta, avg_price=fill_price, market_price=mark
                )
            return out
        new_qty = existing.qty + qty_delta
        if abs(new_qty) < 1e-12:
            out.pop(key, None)
            return out
        if existing.qty * qty_delta < 0:
            # Opposite signs alone do NOT mean "shrinking" (qs-9f45, same defect and same
            # fix as qs-7hjy in paper.py). An opposite-sign fill either *reduces* the
            # existing leg or *flips past flat*, and the two carry different cost bases —
            # so the discriminant is magnitude, not sign.
            #
            # Reversal: the old leg is fully closed and a brand-new leg opens at this
            # fill, so the new position's cost IS the fill. Carrying the old average
            # forward would hand it a price this venue never quoted for it.
            # Reduction: the surviving leg's cost basis is untouched by closing part
            # of it, so the old average stands.
            #
            # Written options make the stale average worse than a reporting error: a
            # reversal is precisely the act that *creates a short leg*, and `_margin_of`
            # falls back to `avg_price` when a leg has no mark — collateralizing a short
            # at the long entry price it replaced would under-post margin and push the
            # liquidation line out.
            #
            # This is the rule the resident keeper already applies (its "flipped past
            # flat" branch — quant.execution.positions.PositionState.apply), which is
            # why a reversal through paper used to reconcile against it as a price
            # break. `abs(qty_delta) == abs(existing.qty)` cannot reach here: it means
            # `new_qty == 0.0` exactly, popped as flat above.
            reverses = abs(qty_delta) > abs(existing.qty)
            avg = fill_price if reverses else existing.avg_price
        else:
            avg = (existing.avg_price * existing.qty + fill_price * qty_delta) / new_qty
        out[key] = Position(symbol=symbol, qty=new_qty, avg_price=avg, market_price=mark)
        return out

    def _fee(self, symbol: Symbol, contracts: float, *, taker: bool) -> float:
        """Deribit's fee base is the **underlying** notional, not the premium.

        The venue's 12.5%-of-premium cap is not applied (see module docstring): omitting
        it can only over-charge, which is the safe direction for a seller's P&L."""
        bps = self.taker_bps if taker else self.maker_bps
        return bps / 10_000.0 * self._notional(symbol, contracts)

    def _fill_at(self, order: Order, coin_premium: float, *, taker: bool) -> Order:
        """Fill ``order`` at a coin-denominated premium, subject to cash **and** margin."""
        price = self._to_settlement_ccy(order.symbol, coin_premium)
        fee = self._fee(order.symbol, order.qty, taker=taker)
        gross = price * order.qty
        qty_delta = order.qty if order.side == OrderSide.BUY else -order.qty
        new_cash = self._cash + (-gross - fee if order.side == OrderSide.BUY else gross - fee)
        prospective = self._upsert(self._positions, order.symbol, qty_delta, price)
        if new_cash < 0:
            order.status = OrderStatus.REJECTED  # no financing: premium is paid in cash
            return order
        equity = self._equity_of(new_cash, prospective)
        if self._margin_of(prospective, pct=self.short_margin_pct) > equity:
            # The constraint that actually caps a seller book. Never relaxed for small size.
            order.status = OrderStatus.REJECTED
            return order

        self._cash = new_cash
        self._positions = prospective
        if order.id is None:
            order.id = uuid4().hex
        order.status = transition(order.status, OrderStatus.FILLED)
        order.filled_qty = order.qty
        order.avg_fill_price = price
        order.created_at = order.created_at or datetime.now(tz=UTC)
        self._orders[order.id] = order
        self._resting_age.pop(order.id, None)
        return order

    def _require(self, order_id: str) -> Order:
        order = self._orders.get(order_id)
        if order is None:
            raise LookupError(f"unknown order_id={order_id}")
        return order

    # ------------------------------------------------------------------ expiry / risk
    def settle_expiries(self, now: datetime | None = None) -> list[OptionSettlement]:
        """Cash-settle every position whose expiry has passed; assignment is not optional.

        Long receives ``max(S-K, 0)`` (call) / ``max(K-S, 0)`` (put) per unit of
        underlying, the short pays it — that is the whole left tail a short-vol book
        carries. ITM settlements are charged ``delivery_fee_bps`` of the underlying
        notional on both sides (Deribit's delivery fee; its 12.5%-of-value cap is again
        not modelled, so the charge is an upper bound). Settles at the *last known* index,
        not Deribit's 30-minute pre-expiry average."""
        if now is not None:
            self._now = now
        clock = self.now()
        settled: list[OptionSettlement] = []
        for key, pos in list(self._positions.items()):
            contract = parse_option_symbol(pos.symbol)
            if clock < _settlement_ts(contract):
                continue
            index = self._index(contract)
            intrinsic_per_unit = (
                max(index - contract.strike, 0.0)
                if contract.is_call
                else max(contract.strike - index, 0.0)
            )
            intrinsic = intrinsic_per_unit * self.contract_size
            notional = self._notional(pos.symbol, pos.qty)
            fee = self.delivery_fee_bps / 10_000.0 * notional if intrinsic > 0.0 else 0.0
            cash_flow = pos.qty * intrinsic - fee
            self._cash += cash_flow
            self._positions.pop(key, None)
            self._quotes.pop(key, None)
            record = OptionSettlement(
                symbol=pos.symbol,
                contracts=pos.qty,
                settlement_price=index,
                intrinsic=intrinsic,
                fee=fee,
                cash_flow=cash_flow,
            )
            settled.append(record)
            self.settlements.append(record)
        # Resting orders on a dead contract cannot fill; expire them rather than leak.
        # The contract's clock ran out, not ours or the caller's cancel -- EXPIRED, not
        # CANCELED (qs-2c17).
        for oid, order in list(self._orders.items()):
            if order.status not in (OrderStatus.SUBMITTED, OrderStatus.OPEN):
                continue
            if clock >= _settlement_ts(parse_option_symbol(order.symbol)):
                order.status = transition(order.status, OrderStatus.EXPIRED)
                self._resting_age.pop(oid, None)
        return settled

    def _check_liquidation(self) -> None:
        """Force-close the shorts when equity drops below maintenance margin.

        Crude by design (module docstring): one all-or-nothing sweep, filled
        ``gap_through_pct`` through the quoted ask, because the screen price is exactly
        what a short-gamma book does *not* get in the move that liquidates it. Cash and
        equity are allowed to go negative — a blown account must show up as blown."""
        if not any(p.qty < 0 for p in self._positions.values()):
            return
        equity = self._equity_of(self._cash, self._positions)
        if equity >= self._margin_of(self._positions, pct=self.maintenance_margin_pct):
            return
        for key, pos in list(self._positions.items()):
            if pos.qty >= 0:
                continue
            quote = self._quotes.get(key)
            if quote is None:
                continue
            quoted = self._to_settlement_ccy(pos.symbol, quote[1])
            fill = quoted * (1.0 + self.gap_through_pct)
            contracts = abs(pos.qty)
            self._cash -= fill * contracts + self._fee(pos.symbol, contracts, taker=True)
            self._positions = self._upsert(self._positions, pos.symbol, contracts, fill)
            self.liquidations.append(
                OptionLiquidation(
                    symbol=pos.symbol,
                    contracts=contracts,
                    fill_price=fill,
                    quoted_price=quoted,
                )
            )

    # ------------------------------------------------------------------ BaseBroker
    def positions(self) -> list[Position]:
        return list(self._positions.values())

    def account(self) -> Account:
        return Account(
            cash=self._cash,
            equity=self._equity_of(self._cash, self._positions),
            currency=self.currency,
            positions=self.positions(),
        )
