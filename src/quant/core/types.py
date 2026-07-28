"""Core value types. All time-bearing types are timezone-aware UTC."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer

from quant.core.symbols import Symbol


def _symbol_to_str(s: Symbol) -> str:
    return str(s)


SymbolField = Annotated[Symbol, PlainSerializer(_symbol_to_str, return_type=str)]


class _Base(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True, frozen=True)


class Bar(_Base):
    symbol: SymbolField
    ts: datetime  # bar close time, UTC
    timeframe: str  # '1m', '5m', '1h', '1d'
    open: float
    high: float
    low: float
    close: float
    volume: float


class Tick(_Base):
    symbol: SymbolField
    ts: datetime
    price: float
    size: float


class OrderSide(StrEnum):
    BUY = "buy"
    SELL = "sell"


class OrderType(StrEnum):
    MARKET = "market"
    LIMIT = "limit"


class OrderStatus(StrEnum):
    PENDING = "pending"
    SUBMITTED = "submitted"  # in-flight: sent, venue ack not yet applied
    OPEN = "open"  # venue-acked resting / working
    PARTIAL = "partial"
    FILLED = "filled"
    CANCELED = "canceled"  # we (or the caller) actively canceled/modified it away
    REJECTED = "rejected"
    EXPIRED = "expired"  # venue/local clock judged it unfillable (GTD timeout, contract
    # expiry) -- distinct from CANCELED: nobody asked for this, the price/window just
    # ran out. Conflating the two erases a TCA/reconcile signal (qs-2c17).


class Order(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    id: str | None = None
    client_id: str
    symbol: SymbolField
    side: OrderSide
    type: OrderType
    qty: float
    limit_price: float | None = None
    post_only: bool = False  # maker-guarantee; venue rejects if order would take
    status: OrderStatus = OrderStatus.PENDING
    filled_qty: float = 0.0
    avg_fill_price: float | None = None
    # TCA three prices (optional; PaperTrack/LiveEngine stamp these on fills):
    # decision = mark used to size; arrival = mid when the order hits the broker;
    # fill = avg_fill_price. Absent on pre-TCA call sites / reject paths.
    decision_price: float | None = None
    arrival_price: float | None = None
    created_at: datetime | None = None


class Position(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    symbol: SymbolField
    qty: float
    avg_price: float
    market_price: float | None = None

    @property
    def market_value(self) -> float | None:
        if self.market_price is None:
            return None
        return self.qty * self.market_price

    @property
    def unrealized_pnl(self) -> float | None:
        if self.market_price is None:
            return None
        return (self.market_price - self.avg_price) * self.qty


class Account(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    cash: float
    equity: float
    currency: str = "USD"
    positions: list[Position] = Field(default_factory=list)
