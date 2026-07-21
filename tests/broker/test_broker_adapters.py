"""BaseBroker adapters (CCXT + Alpaca): our Order/Position/Account <-> the vendor client.

The adapters are thin translation layers over a live SDK, so the vendor client is mocked
(no network). What matters is the *contract*: an Order maps to the right vendor call and the
vendor's response maps back; balances/positions reshape into our types; supports() gates by
market. PaperBroker (the backtest/paper venue) is covered separately in test_broker_paper.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from quant.broker.ccxt_broker import CCXTBroker
from quant.core.symbols import Symbol
from quant.core.types import Order, OrderSide, OrderStatus, OrderType


def _order(side: OrderSide = OrderSide.BUY, otype: OrderType = OrderType.MARKET) -> Order:
    return Order(
        client_id="c1", symbol=Symbol.parse("crypto.spot.BTC/USDT"), side=side, type=otype, qty=1.0
    )


# ------------------------------------------------------------------- CCXTBroker
def _ccxt_broker(mock: MagicMock) -> CCXTBroker:
    with patch("ccxt.binance", return_value=mock):
        return CCXTBroker(exchange="binance", api_key="k", api_secret="s", sandbox=False)


def test_ccxt_submit_translates_order_and_maps_response() -> None:
    mock = MagicMock()
    mock.create_order.return_value = {"id": "o1", "filled": 0.5, "average": 100.0}
    order = _ccxt_broker(mock).submit(_order())
    mock.create_order.assert_called_once_with("BTC/USDT", "market", "buy", 1.0, None, {})
    assert order.id == "o1"
    assert order.status == OrderStatus.PARTIAL  # sync ack + partial fill
    assert order.filled_qty == 0.5
    assert order.avg_fill_price == 100.0


@pytest.mark.parametrize(
    ("venue_status", "expected"),
    [
        ("canceled", OrderStatus.CANCELED),
        ("expired", OrderStatus.CANCELED),
        ("rejected", OrderStatus.REJECTED),
        ("closed", OrderStatus.FILLED),
    ],
)
def test_ccxt_submit_preserves_terminal_venue_status(
    venue_status: str, expected: OrderStatus
) -> None:
    mock = MagicMock()
    mock.create_order.return_value = {
        "id": "o1",
        "status": venue_status,
        "filled": 0.0,
        "average": None,
    }
    assert _ccxt_broker(mock).submit(_order()).status is expected


def test_ccxt_submit_passes_post_only_param() -> None:
    mock = MagicMock()
    mock.create_order.return_value = {"id": "o2", "filled": 0.0, "average": None}
    o = Order(
        client_id="c1",
        symbol=Symbol.parse("crypto.spot.BTC/USDT"),
        side=OrderSide.BUY,
        type=OrderType.LIMIT,
        qty=1.0,
        limit_price=99.0,
        post_only=True,
    )
    order = _ccxt_broker(mock).submit(o)
    mock.create_order.assert_called_once_with(
        "BTC/USDT", "limit", "buy", 1.0, 99.0, {"postOnly": True}
    )
    assert order.id == "o2"
    # Sync venue ack with no status and zero fill → acked resting (qs-8ps),
    # never left in-flight SUBMITTED.
    assert order.status == OrderStatus.OPEN


def test_ccxt_positions_excludes_stablecoins_and_prices_via_ticker() -> None:
    mock = MagicMock()
    mock.fetch_balance.return_value = {"total": {"BTC": 0.5, "USDT": 1000.0, "ETH": 0.0}}
    mock.fetch_ticker.return_value = {"last": 100.0}
    positions = _ccxt_broker(mock).positions()
    assert len(positions) == 1  # USDT excluded (stablecoin), ETH excluded (zero qty)
    assert positions[0].symbol.code == "BTC/USDT"
    assert positions[0].qty == 0.5
    assert positions[0].market_price == 100.0


def test_ccxt_account_equity_is_cash_plus_position_value() -> None:
    mock = MagicMock()
    mock.fetch_balance.return_value = {"total": {"BTC": 0.5, "USDT": 1000.0}}
    mock.fetch_ticker.return_value = {"last": 100.0}
    acct = _ccxt_broker(mock).account()
    assert acct.cash == 1000.0
    assert acct.equity == 1050.0  # 1000 cash + 0.5 BTC * 100


def test_ccxt_supports_only_crypto() -> None:
    broker = _ccxt_broker(MagicMock())
    assert broker.supports(Symbol.parse("crypto.spot.BTC/USDT"))
    assert not broker.supports(Symbol.parse("us.stock.AAPL"))


def test_ccxt_positions_survives_ticker_error() -> None:
    mock = MagicMock()
    mock.fetch_balance.return_value = {"total": {"BTC": 0.5, "USDT": 1000.0}}
    mock.fetch_ticker.side_effect = RuntimeError("exchange down")
    positions = _ccxt_broker(mock).positions()
    assert len(positions) == 1
    assert positions[0].symbol.code == "BTC/USDT"
    assert positions[0].qty == 0.5
    assert positions[0].market_price is None
    assert positions[0].avg_price == 0.0


# ------------------------------------------------------------------ AlpacaBroker
def _alpaca_broker(client: MagicMock):  # type: ignore[no-untyped-def]
    from quant.broker import alpaca as alpaca_mod

    cfg = MagicMock(alpaca_api_key="k", alpaca_api_secret="s", alpaca_base_url="paper-api")
    with (
        patch.object(alpaca_mod, "settings", return_value=cfg),
        patch("alpaca.trading.client.TradingClient", return_value=client),
    ):
        return alpaca_mod.AlpacaBroker()


def test_alpaca_supports_equities_and_crypto() -> None:
    broker = _alpaca_broker(MagicMock())
    assert broker.supports(Symbol.parse("us.stock.AAPL"))
    assert broker.supports(Symbol.parse("crypto.spot.BTC/USD"))
    assert not broker.supports(Symbol.parse("cn.stock.000001"))


def test_alpaca_rejects_unsupported_market_symbol() -> None:
    from quant.broker.alpaca import _to_alpaca_symbol

    assert _to_alpaca_symbol(Symbol.parse("us.stock.AAPL")) == "AAPL"
    with pytest.raises(ValueError):
        _to_alpaca_symbol(Symbol.parse("cn.stock.000001"))


def test_alpaca_submit_builds_request_and_maps_response() -> None:
    client = MagicMock()
    resp = MagicMock(id="a1", status="accepted", filled_qty=0.0, filled_avg_price=None)
    client.submit_order.return_value = resp
    order = _alpaca_broker(client).submit(
        Order(
            client_id="c1",
            symbol=Symbol.parse("us.stock.AAPL"),
            side=OrderSide.BUY,
            type=OrderType.MARKET,
            qty=3.0,
        )
    )
    req = client.submit_order.call_args.args[0]
    assert req.symbol == "AAPL"
    assert float(req.qty) == 3.0
    assert order.id == "a1"
    assert order.status == OrderStatus.OPEN  # unknown vendor status → acked resting


@pytest.mark.parametrize(
    ("venue_status", "expected"),
    [
        ("filled", OrderStatus.FILLED),
        ("partially_filled", OrderStatus.PARTIAL),
        ("canceled", OrderStatus.CANCELED),
        ("expired", OrderStatus.CANCELED),
        ("rejected", OrderStatus.REJECTED),
    ],
)
def test_alpaca_submit_preserves_terminal_venue_status(
    venue_status: str, expected: OrderStatus
) -> None:
    client = MagicMock()
    client.submit_order.return_value = MagicMock(
        id="a1",
        status=venue_status,
        filled_qty=0.0,
        filled_avg_price=None,
    )
    order = _alpaca_broker(client).submit(
        Order(
            client_id="c1",
            symbol=Symbol.parse("us.stock.AAPL"),
            side=OrderSide.BUY,
            type=OrderType.MARKET,
            qty=3.0,
        )
    )
    assert order.status is expected


def test_alpaca_positions_reshape_equity_and_crypto() -> None:
    client = MagicMock()
    client.get_all_positions.return_value = [
        MagicMock(symbol="AAPL", qty="10", avg_entry_price="150", current_price="160"),
        MagicMock(symbol="BTC/USD", qty="0.5", avg_entry_price="90000", current_price="100000"),
    ]
    positions = _alpaca_broker(client).positions()
    assert [(p.symbol.market, p.symbol.code) for p in positions] == [
        ("us", "AAPL"),
        ("crypto", "BTC/USD"),
    ]
    assert positions[0].qty == 10.0 and positions[0].market_price == 160.0


def test_alpaca_account_maps_cash_equity_and_positions() -> None:
    client = MagicMock()
    client.get_all_positions.return_value = []
    client.get_account.return_value = MagicMock(cash="5000", equity="5200", currency="USD")
    acct = _alpaca_broker(client).account()
    assert acct.cash == 5000.0
    assert acct.equity == 5200.0
    assert acct.currency == "USD"
