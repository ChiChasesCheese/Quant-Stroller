"""book_strategy -- ONE Nautilus :class:`~nautilus_trader.trading.strategy.Strategy` that
drives ANY certified book (qs-wnok).

**The last duplicated implementation.** ``overnight_etf.py`` was a hand-written Nautilus
strategy that re-derived, from scratch, everything a :class:`~quant.papertrack.spec.BookSpec`
already computes: which names to hold (``select_longs`` copied ``overnight_etf_book``'s own
closure), how much of each (``target_qty`` re-derived ``gross/n_slots`` sizing instead of
reading the weight ``target_weights`` already produced), and when to trade (a
``_on_moment`` dispatch keyed on a hardcoded ``"open"``/``"close"`` string). A book added
tomorrow got NONE of this for free -- someone would hand-write a second (soon third)
divergence-prone Strategy, exactly how ``overnight_etf`` forked from its own book on
2026-07-27 (see ``docs/superpowers/specs/2026-07-28-strategy-lifecycle-contract-design.md``).

**What is generic here vs what stays per-book.** A :class:`~quant.strategy.contract.TradableToken`
carries a certified spec's ``target_weights`` callable and its ``moments`` (already resolved
against the market calendar) -- that is EVERY book-specific fact this class needs. Subscribing
bars/quotes, arming one Nautilus timer per moment, replaying accumulated bars into the same
``(field -> DataFrame)`` panel shape ``target_weights`` was measured against, and sizing the
result off live equity are identical for every book, so they live here exactly once. The
broker-specific plumbing that builds ``bar_types``/``venue`` from a book's ``universe`` (IB
symbology, exchange routing, ...) stays in the launcher script (``scripts/ib_overnight_node.py``)
-- this class never learns a venue exists beyond the ``Venue`` object it is handed.

**Sizing is the shared primitive, not a second one.** ``quant.portfolio.sizing.target_shares``
is the SAME function :class:`~quant.backtest.book_engine.BookNautilusEngine` (backtest) and
:class:`~quant.execution.engine.LiveEngine` (paper/live via ``BaseBroker``) already size with, so
a book's live-via-Nautilus sizing can never silently diverge from its measured backtest sizing
the way ``target_qty``'s hand-rolled ``math.floor(equity*gross/n_slots/price)`` could. ``lot``
comes from ``quant.core.instruments.instrument_spec(market)`` -- the market yaml, not the
Nautilus ``Instrument`` bound to the order's ``instrument_id``. Nautilus's own instrument fields
are decorative here on purpose (see the open ticket for "Nautilus Instrument fields are decorative" --
search bd for that title): every engine in this repo enforces lot/tick in its OWN layer off the
yaml, precisely so a ``TestInstrumentProvider`` fixture's default lot of 1 (backtest) can never
quietly stand in for a real board lot (A-share 100) at the one place it would matter.

**Reconciliation, not flatten-then-rebuy.** ``overnight_etf.py``'s ``_flatten()`` closed EVERY
open position before ``_enter()`` bought the new picks -- so a name that was a pick yesterday
and stays a pick today got fully sold and immediately rebought, doubling its turnover for no
change in end state. This class instead sizes each name to ``target_shares(equity, weight,
price, lot=lot)`` and submits only the delta against ``self.portfolio.net_position`` -- an
unchanged target trades nothing. This is a genuine, named difference in execution MECHANICS
(the qs-wnok differential table calls it out explicitly), not a decision change:
``quant.experiment.replay_decisions`` compares ``target_weights`` OUTPUT, never how a strategy
turns that output into orders, so it cannot see this and does not need to -- the design spec
(``strategy-lifecycle-contract-design.md`` §4) defines "same behavior" as "same decisions",
deliberately excluding the fill layer. Delta reconciliation is also not a new idea introduced
here: it is the SAME convention ``LiveEngine.tick`` and ``BookNautilusEngine``'s internal replay
strategy already use everywhere else a book trades -- this brings ``overnight_etf``'s live path
into that convention rather than inventing a third one.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Protocol, cast

import pandas as pd
from nautilus_trader.model.enums import OrderSide
from nautilus_trader.model.objects import Quantity
from nautilus_trader.trading.strategy import Strategy

from quant.core.instruments import instrument_spec
from quant.portfolio.sizing import target_shares
from quant.strategy.contract import (
    PeriodicMoment,
    SessionMoment,
    TradableBook,
    TradableToken,
    session_bounds_utc,
)

#: Causal weight callback, same shape as ``quant.papertrack.spec.WeightFn`` -- redeclared
#: rather than imported (see ``_TokenSpec`` docstring below for why).
WeightFn = Callable[[Mapping[str, pd.DataFrame], pd.Timestamp, str], "dict[str, float] | None"]


class _TokenSpec(TradableBook, Protocol):
    """Structural twin of :class:`~quant.papertrack.spec.BookSpec` -- only what this module
    reads off ``token.spec``, beyond the ``market``/``mark_fields`` :class:`TradableBook`
    already guarantees.

    Deliberately NOT ``quant.papertrack.spec.BookSpec`` by name: ``quant.papertrack`` already
    imports ``quant.strategy.contract`` (for ``certify_tradable``), so importing ``BookSpec``
    back from here would close a cycle ``uv run lint-imports``'s acyclic-siblings contract
    forbids. See ``CONTEXT.md``'s "Protocol cycle-breaking" entry for the general pattern -- this and
    ``quant.experiment.replay_decisions.ReplayableBook`` are the same solution to the same
    seam, two of four instances listed there."""

    @property
    def name(self) -> str: ...
    @property
    def target_weights(self) -> WeightFn: ...


def size_target(*, equity: float, weight: float, price: float, lot: float) -> float:
    """Board-lot-rounded target position for ``weight`` of ``equity`` at ``price``.

    A thin, directly-testable name for ``quant.portfolio.sizing.target_shares`` -- not a second
    implementation of it. Retires ``overnight_etf.target_qty``, which re-derived the same
    arithmetic from scratch (``math.floor(equity*gross/n_slots/price)``, where ``gross/n_slots``
    was itself a hand-rolled equal-weight fraction) instead of taking the weight
    ``target_weights`` already computed and hand it straight to the primitive every other engine
    in this repo already sizes with."""
    return target_shares(equity, weight, price, lot=lot)


def _align_to_boundary(now: dt.datetime, every: dt.timedelta) -> dt.datetime:
    """The next UTC instant on an ``every``-spaced grid anchored at the UTC epoch, at or after
    ``now``. A 24x7 :class:`PeriodicMoment` has no session open to count from, so it counts from
    a fixed, market-independent origin instead — this keeps two 24x7 books declaring the same
    ``every`` firing in lock-step regardless of when either one happened to start."""
    epoch = dt.datetime(1970, 1, 1, tzinfo=dt.UTC)
    elapsed = (now - epoch) % every
    return now if elapsed == dt.timedelta(0) else now + (every - elapsed)


def _timer_kwargs(
    moment: SessionMoment | PeriodicMoment, market: str, *, now: dt.datetime | None = None
) -> dict[str, Any]:
    """Compile ONE declared moment into :meth:`Clock.set_timer`'s kwargs (ADR-0011 decision 4).

    Both :class:`SessionMoment` and :class:`PeriodicMoment` are ``TimerMoment``s — this is the
    one place either shape becomes a real Nautilus timer call, so a book cannot express a moment
    ``BookStrategy`` cannot schedule (an ``EventMoment`` -- reactive, subscription-driven, not a
    ``Clock`` timer at all -- raises here rather than being silently ignored; it is not landed
    by this ticket).

    * :class:`SessionMoment` -- unchanged shape from before this ticket: fires once a day
      (``interval=timedelta(days=1)``, now read off ``moment.interval`` instead of a literal),
      no ``stop_time`` (a single daily fire needs no window to clip).
    * :class:`PeriodicMoment` -- ``interval=moment.every``; ``within="session"`` bounds the
      timer to the market's own open/close via ``stop_time`` (Nautilus's OWN native window
      clipping — see ``Clock.set_timer``'s signature — so nobody here rebuilds an RTH mask);
      ``within="24x7"`` has no session to bound to, so ``stop_time=None`` (unbounded) and the
      start aligns to the next ``every``-spaced UTC boundary instead of a session open.
    """
    if isinstance(moment, SessionMoment):
        return {
            "interval": moment.interval,
            "start_time": moment.next_utc(now=now),
            "stop_time": None,
        }
    if isinstance(moment, PeriodicMoment):
        if moment.within == "24x7":
            start = _align_to_boundary(now or dt.datetime.now(dt.UTC), moment.every)
            return {"interval": moment.every, "start_time": start, "stop_time": None}
        open_utc, close_utc = session_bounds_utc(market)
        return {"interval": moment.every, "start_time": open_utc, "stop_time": close_utc}
    raise TypeError(
        f"BookStrategy cannot compile {moment!r} to a Nautilus timer -- an EventMoment compiles "
        f"to a subscription + throttled callback, not Clock.set_timer, and is not landed by this "
        f"ticket (ADR-0011)"
    )


def _quantity(qty: float, *, lot: float) -> Any:
    """Whole-share ``Quantity`` when ``lot`` rounds to integers (every book registered today);
    decimal ``Quantity`` otherwise (``lot <= 0`` -- fractional sizing, e.g. crypto/FX)."""
    if lot >= 1.0:
        return Quantity.from_int(int(qty))
    return Quantity.from_str(f"{qty:.8f}")


class BookStrategy(Strategy):  # type: ignore[misc]
    """Drives ANY certified book live -- no per-book Nautilus subclass (qs-wnok).

    ``# type: ignore[misc]``: Nautilus's ``Strategy`` is a Cython class with no stub, so mypy
    sees its own type as ``Any`` regardless of import timing -- same as every other Nautilus
    strategy in this repo, unrelated to genericity.

    ``bar_types``/``venue`` are broker-specific plumbing (how ``token.spec``'s ``universe`` maps
    to instrument ids on ONE venue) and stay the caller's job -- this class only ever learns
    about the ``Venue`` object it is handed, never how it was derived."""

    def __init__(self, token: TradableToken, *, bar_types: Sequence[Any], venue: Any) -> None:
        # Nautilus's Strategy enforces that `config` is a StrategyConfig, so neither the token
        # nor the bar types/venue are passed through it -- Nautilus's config is Nautilus's
        # contract, and smuggling our own objects through it would fail a type check that
        # exists for good reason. They are injected as plain attributes instead.
        super().__init__()
        self._token = token
        self._spec = cast(_TokenSpec, token.spec)
        self._bar_types = tuple(bar_types)
        self._iid_by_code = {
            str(bt.instrument_id.symbol): bt.instrument_id for bt in self._bar_types
        }
        self._venue = venue
        self._bars: dict[str, list[Any]] = {}
        self._quotes: dict[str, float] = {}

    def on_start(self) -> None:
        for bar_type in self._bar_types:
            self.subscribe_bars(bar_type)
            # Quote ticks alongside the daily bars: the SIGNAL is whatever cadence the book
            # declares, but the PRICE used to size an order should be the live quote, not a
            # close that is minutes stale by the time we act.
            self.subscribe_quote_ticks(bar_type.instrument_id)
        # Moments come from the TOKEN -- i.e. from the book crossed with the market calendar,
        # never from constants here. A strategy with its own idea of when to trade has already
        # forked from the book it is supposed to run (quant.strategy.contract).
        for i, moment in enumerate(self._token.moments):
            name = moment.field if isinstance(moment, SessionMoment) else f"periodic_{i}"
            kwargs = _timer_kwargs(moment, self._spec.market)
            self.clock.set_timer(name=name, callback=self._on_moment, **kwargs)
            self.log.info(f"{self._spec.name}: {name} moment -> {kwargs!r}")

    def on_quote_tick(self, tick: Any) -> None:
        """Freshest tradable price per name. Bars say what happened; the quote says what we
        can actually transact at right now, and the two differ by exactly the gap that turns
        a backtest fill into a live one."""
        self._quotes[str(tick.instrument_id.symbol)] = float(tick.bid_price + tick.ask_price) / 2

    def on_bar(self, bar: Any) -> None:
        """Accumulate history only. Bars do not TRIGGER a decision -- the clock does (see
        ``on_start``): a daily bar reaches a live node only after the close, so acting on its
        arrival would put the entry after the moment it is supposed to happen."""
        self._bars.setdefault(str(bar.bar_type.instrument_id.symbol), []).append(bar)

    def _on_moment(self, event: Any) -> None:
        # The timer is named after the mark field it realises (see on_start), so the BOOK's
        # own `target_weights(panel, asof, field)` decides what happens at this field -- never
        # a hardcoded "open flattens / close enters" check in strategy code.
        self._decide(str(getattr(event, "name", "")))

    def _decide(self, field: str) -> None:
        n = len(self._bar_types)
        if len(self._bars) != n or len({len(v) for v in self._bars.values()}) != 1:
            self.log.info(
                f"{self._spec.name}: decision skipped ({len(self._bars)}/{n} names have history)"
            )
            return
        panel = self._panel()
        asof = max(
            (frame.index.max() for frame in panel.values() if len(frame.index)), default=None
        )
        if asof is None:
            return
        weights = self._spec.target_weights(panel, asof, field)
        # `asof` is already UTC-aware here: `_panel()` builds every index with `tz="UTC"`.
        self._on_decision(asof, field, weights)
        if weights is None:
            self.log.info(f"{self._spec.name}: warm-up at {field}")
            return
        self.log.info(f"{self._spec.name}: {field} moment weights={dict(weights)}")
        self._rebalance(weights)

    def _on_decision(
        self, moment_utc: pd.Timestamp, field: str, weights: Mapping[str, float] | None
    ) -> None:
        """Extension point: fires for EVERY evaluated decision, including a warm-up ``None`` --
        called unconditionally, before ``_rebalance`` ever runs (qs-x7u0).

        No-op here: :class:`BookStrategy` IS the trading path and needs no observer of its own
        decisions. :class:`~quant.strategy.shadow_recorder.ShadowRecorder` overrides this to
        record ``(moment_utc, field, weights)`` in the same vocabulary
        :mod:`quant.experiment.replay_decisions` uses (``Decision``), and ALSO overrides
        ``_rebalance`` to never reach ``_market``/``submit_order`` -- so shadow mode is
        structurally incapable of trading (the code path is replaced, not gated by a runtime
        flag), not merely told not to. See
        ``docs/superpowers/specs/2026-07-28-strategy-lifecycle-contract-design.md`` §4B."""
        return None

    def _panel(self) -> dict[str, pd.DataFrame]:
        """The accumulated bars, reshaped into the same ``(field -> DataFrame)`` panel shape
        ``target_weights`` is measured against (``quant.papertrack.track.load_field_panels``) --
        one column per name, index = that name's own bar timestamps (pandas aligns/unions the
        per-name series, so a name missing a date reads as NaN there, never a misalignment)."""
        fields = ("open", "high", "low", "close", "volume")
        out: dict[str, pd.DataFrame] = {}
        for field in fields:
            cols: dict[str, pd.Series] = {}
            for code, bars in self._bars.items():
                idx = pd.DatetimeIndex(
                    [pd.Timestamp(b.ts_event, unit="ns", tz="UTC") for b in bars]
                )
                cols[code] = pd.Series([float(getattr(b, field)) for b in bars], index=idx)
            out[field] = pd.DataFrame(cols)
        return out

    # ---------------------------------------------------------------------- sizing / orders

    def _rebalance(self, weights: Mapping[str, float]) -> None:
        """Size every name the decision touches -- either a new target weight, or a currently
        held position the decision left out of ``weights`` (read as target 0, i.e. flatten).
        A name un-mentioned by ``weights`` and never held is untouched, never synthesized."""
        equity = self._equity()
        # instrument_spec(market) -- not Nautilus's own Instrument -- is the lot/tick authority
        # BookNautilusEngine and LiveEngine already share (qs-6b3); see the module docstring.
        lot = instrument_spec(self._spec.market).lot_size
        held = {c for c in self._iid_by_code if self._position_qty(c) != 0.0}
        for code in sorted(set(weights) | held):
            weight = float(weights.get(code, 0.0))
            price = self._quotes.get(code) or self._last_close(code)
            if price is None or price <= 0:
                self.log.warning(
                    f"{self._spec.name}: {code} no usable price — skipping rather than "
                    f"sending an order at an invented one"
                )
                continue
            target = size_target(equity=equity, weight=weight, price=price, lot=lot)
            delta = target - self._position_qty(code)
            if abs(delta) < max(lot, 1.0):
                continue
            side = OrderSide.BUY if delta > 0 else OrderSide.SELL
            self._market(code, side, abs(delta), lot=lot)

    def _last_close(self, code: str) -> float | None:
        bars = self._bars.get(code)
        return float(bars[-1].close) if bars else None

    def _position_qty(self, code: str) -> float:
        iid = self._iid_by_code.get(code)
        if iid is None:
            return 0.0
        return float(self.portfolio.net_position(iid))

    def _equity(self) -> float:
        account = self.portfolio.account(self._venue)
        if account is None:
            return 0.0
        total = account.balances_total()
        return float(next(iter(total.values())).as_double()) if total else 0.0

    def _market(self, code: str, side: Any, qty: float, *, lot: float) -> None:
        """Submit straight to Nautilus -- this class carries no risk gate of its own
        (qs-snpp, 2026-07-29 adjudication).

        Every order this method builds goes through ``self.submit_order()`` with no
        :class:`~quant.execution.risk.RiskManager` call anywhere in between. That is not an
        oversight: :class:`BookStrategy` is Nautilus-native (it runs inside whatever
        ``TradingNode``/``BacktestEngine`` its caller registered it on), and its ONLY
        pre-trade risk protection is whatever Nautilus ``RiskEngine`` that node was built
        with. For the sole current caller (``scripts/ib_overnight_node.py`` via
        :func:`quant.execution.ib_node.build_ib_node`), that is
        :func:`~quant.execution.ib_node.build_ib_node_config`'s
        ``LiveRiskEngineConfig(max_notional_per_order=...)`` (qs-9d0t, #593) -- see
        ``quant.execution.ib_node``'s module docstring for the full three-shell risk table.
        A future caller that registers this class on a node with an unconfigured
        ``RiskEngineConfig`` gets that node's (weaker) default, not a silent gap this method
        would otherwise plug -- the gate lives at the node, not here, by design."""
        iid = self._iid_by_code.get(code)
        if iid is None:
            return
        quantity = _quantity(qty, lot=lot)
        order = self.order_factory.market(instrument_id=iid, order_side=side, quantity=quantity)
        self.submit_order(order)
        self.log.info(f"{self._spec.name}: submitted {side} {quantity} {iid}")
