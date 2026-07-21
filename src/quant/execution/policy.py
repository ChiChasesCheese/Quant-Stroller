"""ExecutionPolicy — Strategy↔Broker seam for when & what order type.

Speed is not our fight (see research/video_scout/layers/execution-layer.md).
What we *can* control at propshop scale is **style**: taker (cross the spread)
vs post-only maker (rest, save the maker/taker fee gap — ~8 bps/side on
``crypto.perp``).

This module is the declarative policy object (peer of :class:`ExitPolicy`):

* ``plan_order`` turns a desired size into an :class:`OrderIntent` (MARKET vs
  LIMIT + ``post_only``).
* ``to_execution_model`` maps the same intent onto
  :class:`~quant.backtest.execution.ExecutionModel` so the research gate can
  price the style via ``cost_bps()`` / ``savings_bps()``. Wrap with
  :class:`~quant.backtest.costs.ExecutionStyleCost` for the portfolio-drag
  :class:`~quant.backtest.costs.CostModel` seam (do not confuse the names).

Honest **queue / non-fill** evaluation is intentionally out of scope here —
NautilusEngine currently replays MARKET only, and PaperBroker (qs-m7l/qs-8ps)
rests LIMIT orders on a touch-fill mark model with **no queue position and no
post-only reject**, so backtested maker savings are optimistic.
``requires_fill_simulation()`` is the explicit gate: maker/post_only styles may
be cost-priced under an assumed ``maker_fill_prob``, but must not be sold as
e2e-confirmed.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from quant.backtest.execution import ExecutionModel
from quant.core.symbols import Symbol
from quant.core.types import Order, OrderSide, OrderType

ExecutionStyle = Literal["taker", "maker", "post_only"]

_VALID_STYLES: frozenset[str] = frozenset({"taker", "maker", "post_only"})


@dataclass(frozen=True)
class OrderIntent:
    """Planned order before broker submit (policy output, not a venue ack)."""

    client_id: str
    symbol: Symbol
    side: OrderSide
    type: OrderType
    qty: float
    limit_price: float | None = None
    post_only: bool = False

    def to_order(self) -> Order:
        return Order(
            client_id=self.client_id,
            symbol=self.symbol,
            side=self.side,
            type=self.type,
            qty=self.qty,
            limit_price=self.limit_price,
            post_only=self.post_only,
        )


@dataclass(frozen=True)
class ExecutionPolicy:
    """Trading-style policy: taker / maker / post-only.

    ``maker_fill_prob`` / ``chase_unfilled`` are research-gate knobs mirroring
    :class:`~quant.backtest.execution.ExecutionModel` — they do **not** simulate
    a resting book. ``timeout_bars`` and ``limit_offset_bps`` declare live intent
    for a future fill path; offset is applied when planning the limit price.
    """

    style: ExecutionStyle = "taker"
    maker_fill_prob: float = 1.0
    chase_unfilled: bool = True
    timeout_bars: int = 1
    limit_offset_bps: float = 0.0

    def __post_init__(self) -> None:
        if self.style not in _VALID_STYLES:
            raise ValueError(
                f"unknown execution style {self.style!r}; expected one of {sorted(_VALID_STYLES)}"
            )

    def requires_fill_simulation(self) -> bool:
        """True when honest queue-risk e2e needs the limit non-fill path (qs-m7l)."""
        return self.style in ("maker", "post_only")

    def to_execution_model(self, market_full: str) -> ExecutionModel:
        """Map policy style onto the signed-bps research ExecutionModel.

        ``post_only`` prices as passive ``maker`` (same fee side); taker stays
        taker. Fill-prob / chase knobs pass through unchanged.

        This is **not** :class:`~quant.backtest.costs.CostModel` — wrap with
        :class:`~quant.backtest.costs.ExecutionStyleCost` for portfolio drag.
        """
        cost_style = "taker" if self.style == "taker" else "maker"
        return ExecutionModel.from_market(
            market_full,
            style=cost_style,
            maker_fill_prob=self.maker_fill_prob,
            chase_unfilled=self.chase_unfilled,
        )

    def to_cost_model(self, market_full: str) -> ExecutionModel:
        """Deprecated alias for :meth:`to_execution_model` (name collided with CostModel)."""
        return self.to_execution_model(market_full)

    def savings_bps(self, market_full: str) -> float:
        """One-way bps saved vs default taker on ``market_full`` (may be 0).

        For a post-only/maker policy this is
        ``taker_cost_bps - maker_cost_bps`` under full fill + no chase — the
        deterministic fee gap the ticket cites (~8 bps on ``crypto.perp``).
        """
        taker = ExecutionModel.from_market(market_full, style="taker").cost_bps()
        return taker - self.to_execution_model(market_full).cost_bps()

    def plan_order(
        self,
        *,
        client_id: str,
        symbol: Symbol,
        side: OrderSide,
        qty: float,
        ref_price: float,
    ) -> OrderIntent:
        """Build an :class:`OrderIntent` for this style at ``ref_price``.

        * taker → MARKET
        * maker → LIMIT at ref ± offset (not post-only; may take if crossed)
        * post_only → LIMIT + ``post_only=True`` (venue must reject if it would take)
        """
        if self.style == "taker":
            return OrderIntent(
                client_id=client_id,
                symbol=symbol,
                side=side,
                type=OrderType.MARKET,
                qty=qty,
            )
        offset = ref_price * (self.limit_offset_bps / 10_000.0)
        # Improve: buy above ref / sell below ref (more aggressive join).
        limit = ref_price + offset if side == OrderSide.BUY else ref_price - offset
        return OrderIntent(
            client_id=client_id,
            symbol=symbol,
            side=side,
            type=OrderType.LIMIT,
            qty=qty,
            limit_price=limit,
            post_only=self.style == "post_only",
        )
