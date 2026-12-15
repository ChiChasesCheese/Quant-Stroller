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
def _btc_market(
    *,
    amount_prec: float = 0.001,
    price_prec: float = 0.01,
    min_amount: float | None = 0.001,
    min_cost: float | None = 10.0,
) -> dict:
    """Hermetic ccxt unified-market stub (precision + limits.cost/amount)."""
    return {
        "symbol": "BTC/USDT",
        "precision": {"amount": amount_prec, "price": price_prec},
        "limits": {
            "amount": {"min": min_amount, "max": None},
            "cost": {"min": min_cost, "max": None},
        },
    }


def _ccxt_broker(mock: MagicMock, *, market: dict | None = None) -> CCXTBroker:
    mkt = market if market is not None else _btc_market(min_cost=None, min_amount=None)
    mock.markets = {mkt["symbol"]: mkt}
    mock.market = MagicMock(return_value=mkt)
    # Passthrough precision helpers unless a test already wired them. NB: compare
    # `is not True` — plain `getattr` on a MagicMock auto-creates a truthy child
    # mock, which would silently skip the wiring (float(MagicMock()) == 1.0).
    if getattr(mock, "_precision_wired", False) is not True:
        mock.amount_to_precision = MagicMock(side_effect=lambda _s, a: str(float(a)))
        mock.price_to_precision = MagicMock(side_effect=lambda _s, p: str(float(p)))
    with patch("ccxt.binance", return_value=mock):
        return CCXTBroker(exchange="binance", api_key="k", api_secret="s", sandbox=False)


def test_ccxt_submit_translates_order_and_maps_response() -> None:
    mock = MagicMock()
    mock.create_order.return_value = {"id": "o1", "filled": 0.5, "average": 100.0}
    order = _ccxt_broker(mock).submit(_order())
    mock.create_order.assert_called_once_with(
        "BTC/USDT", "market", "buy", 1.0, None, {"clientOrderId": "c1"}
    )
    assert order.id == "o1"
    assert order.status == OrderStatus.PARTIAL  # sync ack + partial fill
    assert order.filled_qty == 0.5
    assert order.avg_fill_price == 100.0


@pytest.mark.parametrize(
    ("venue_status", "expected"),
    [
        ("canceled", OrderStatus.CANCELED),
        ("expired", OrderStatus.EXPIRED),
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


def test_ccxt_submit_routes_the_venue_status_through_the_lifecycle_machine() -> None:
    """qs-p6sx: pins that ``advance`` is WIRED here, nothing more.

    Production cannot reach this branch — orders arrive at submit() freshly built
    (PENDING), and the whole range of the ccxt map is reachable from PENDING, so
    ``advance`` is an identity on every real call. The FILLED precondition below is
    manufactured; it exists so that removing the ``advance`` call breaks a test instead
    of silently un-wiring the adapter from the state machine. What ``advance`` itself
    guarantees is tested over the full status product in tests/broker/test_order_state."""
    mock = MagicMock()
    mock.create_order.return_value = {"id": "o1", "status": "open", "filled": 0.0, "average": None}
    already_filled = _order()
    already_filled.status = OrderStatus.FILLED

    assert _ccxt_broker(mock).submit(already_filled).status is OrderStatus.FILLED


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
        "BTC/USDT", "limit", "buy", 1.0, 99.0, {"postOnly": True, "clientOrderId": "c1"}
    )
    assert order.id == "o2"
    # Sync venue ack with no status and zero fill → acked resting (qs-8ps),
    # never left in-flight SUBMITTED.
    assert order.status == OrderStatus.OPEN


def test_ccxt_submit_rounds_qty_via_amount_to_precision() -> None:
    mock = MagicMock()
    mock.create_order.return_value = {"id": "o2", "filled": 0.0, "average": None}
    mock.amount_to_precision = MagicMock(return_value="0.123")
    mock._precision_wired = True
    broker = _ccxt_broker(mock, market=_btc_market(min_cost=None))
    order = broker.submit(_order())
    mock.amount_to_precision.assert_called_once_with("BTC/USDT", 1.0)
    mock.create_order.assert_called_once_with(
        "BTC/USDT", "market", "buy", 0.123, None, {"clientOrderId": "c1"}
    )
    assert order.qty == 0.123


def test_ccxt_submit_rounds_limit_price_via_price_to_precision() -> None:
    mock = MagicMock()
    mock.create_order.return_value = {"id": "o3", "filled": 0.0, "average": None}
    mock.amount_to_precision = MagicMock(return_value="1")
    mock.price_to_precision = MagicMock(return_value="50123.4")
    mock._precision_wired = True
    broker = _ccxt_broker(mock, market=_btc_market(min_cost=None))
    raw = Order(
        client_id="c1",
        symbol=Symbol.parse("crypto.spot.BTC/USDT"),
        side=OrderSide.BUY,
        type=OrderType.LIMIT,
        qty=1.0,
        limit_price=50123.456,
    )
    order = broker.submit(raw)
    mock.price_to_precision.assert_called_once_with("BTC/USDT", 50123.456)
    mock.create_order.assert_called_once_with(
        "BTC/USDT", "limit", "buy", 1.0, 50123.4, {"clientOrderId": "c1"}
    )
    assert order.limit_price == 50123.4


def test_ccxt_submit_rejects_below_min_cost() -> None:
    mock = MagicMock()
    mock.amount_to_precision = MagicMock(return_value="0.0001")
    mock._precision_wired = True
    mock.fetch_ticker.return_value = {"last": 100.0}  # notional = 0.01 << min_cost 10
    broker = _ccxt_broker(mock, market=_btc_market(min_cost=10.0, min_amount=None))
    with pytest.raises(ValueError, match="min cost"):
        broker.submit(_order())
    mock.create_order.assert_not_called()


def test_ccxt_submit_rejects_below_min_amount() -> None:
    mock = MagicMock()
    mock.amount_to_precision = MagicMock(return_value="0.00001")
    mock._precision_wired = True
    broker = _ccxt_broker(mock, market=_btc_market(min_amount=0.001, min_cost=None))
    with pytest.raises(ValueError, match="min amount"):
        broker.submit(_order())
    mock.create_order.assert_not_called()


def test_ccxt_market_info_reads_mock_markets() -> None:
    mock = MagicMock()
    mkt = _btc_market(min_cost=5.0)
    broker = _ccxt_broker(mock, market=mkt)
    info = broker.market_info("BTC/USDT")
    assert info["limits"]["cost"]["min"] == 5.0
    mock.load_markets.assert_not_called()  # already populated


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


def recorded_ccxt_open_order_payload() -> dict:
    """The recorded ``fetch_open_orders`` row, as one shared source of truth.

    A factory, not a module constant: callers mutate/attach it to their own mock, and a
    shared dict would leak state between tests. Public (no underscore) because
    ``tests/execution/test_boot_reconcile.py`` replays THIS payload through the
    boot-reconcile paths (qs-e1nu.1) — the point of the replay is that both suites read
    one recording, so a hand-copy over there could not silently drift from this one.
    """
    return {
        "id": "o-open",
        "clientOrderId": "c-open",
        "symbol": "BTC/USDT",
        "side": "buy",
        "type": "limit",
        "amount": 1.0,
        "filled": 0.0,
        "average": None,
        "price": 99.0,
        "status": "open",
    }


def test_ccxt_open_orders_maps_fetch_open_orders() -> None:
    """qs-nl2f: cancel_all discovers targets via open_orders() -- must actually ask the
    venue (fetch_open_orders), not inherit BaseBroker's empty default."""
    mock = MagicMock()
    mock.fetch_open_orders.return_value = [recorded_ccxt_open_order_payload()]
    orders = _ccxt_broker(mock).open_orders()
    assert [o.id for o in orders] == ["o-open"]
    assert orders[0].client_id == "c-open"
    assert orders[0].status == OrderStatus.OPEN
    assert orders[0].limit_price == 99.0
    mock.fetch_open_orders.assert_called_once()


def test_ccxt_open_orders_empty_when_none_resting() -> None:
    mock = MagicMock()
    mock.fetch_open_orders.return_value = []
    assert _ccxt_broker(mock).open_orders() == []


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


def test_ccxt_withholds_a_client_id_the_venue_would_reject() -> None:
    """qs-rnyt: an id outside 1-32 letters/digits goes out without clientOrderId, as before."""
    mock = MagicMock()
    mock.create_order.return_value = {"id": "o1", "filled": 0.0, "average": None}
    o = _order()
    o.client_id = "live-crypto.spot.BTC/USDT"
    _ccxt_broker(mock).submit(o)
    mock.create_order.assert_called_once_with("BTC/USDT", "market", "buy", 1.0, None, {})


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
    assert req.client_order_id == "c1"  # qs-rnyt: the venue can look the order up by our id
    assert order.id == "a1"
    assert order.status == OrderStatus.OPEN  # unknown vendor status → acked resting


@pytest.mark.parametrize(
    ("venue_status", "expected"),
    [
        ("filled", OrderStatus.FILLED),
        ("partially_filled", OrderStatus.PARTIAL),
        ("canceled", OrderStatus.CANCELED),
        ("expired", OrderStatus.EXPIRED),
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


def test_alpaca_submit_routes_the_venue_status_through_the_lifecycle_machine() -> None:
    """qs-p6sx, mirroring the ccxt case: pins that ``advance`` is wired, nothing more.

    Same caveat — the FILLED precondition is unreachable in production, so this is a
    wiring test, not evidence of a live defense."""
    client = MagicMock()
    client.submit_order.return_value = MagicMock(
        id="a1", status="new", filled_qty=0.0, filled_avg_price=None
    )
    already_filled = Order(
        client_id="c1",
        symbol=Symbol.parse("us.stock.AAPL"),
        side=OrderSide.BUY,
        type=OrderType.MARKET,
        qty=3.0,
        status=OrderStatus.FILLED,
    )

    assert _alpaca_broker(client).submit(already_filled).status is OrderStatus.FILLED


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


def recorded_alpaca_accepted_order_payload() -> MagicMock:
    """The recorded pre-market ``accepted`` order, as one shared source of truth.

    A factory, not a module constant: a MagicMock records its own calls/attribute writes,
    so sharing one instance across tests would leak state. Public for the same reason as
    :func:`recorded_ccxt_open_order_payload` — ``tests/execution/test_boot_reconcile.py``
    replays THIS recording (qs-e1nu.1).
    """
    return MagicMock(
        id="o-accepted",
        symbol="SPY",
        side=MagicMock(value="buy"),
        qty="1",
        status="accepted",
        filled_qty="0",
        filled_avg_price=None,
        limit_price="1.0",
    )


def test_alpaca_open_orders_includes_accepted_not_just_new() -> None:
    """Real-account probe (2026-07-27): a limit order submitted pre-market sat at venue
    status ``accepted`` and ``open_orders()`` returned NOTHING — the order was live and
    invisible. Boot-reconcile (qs-lve.3) diffs this set against the local TradeDB before
    the first tick, so a resting order the venue holds but we cannot see is how a live
    engine DOUBLE-SUBMITS. Alpaca's OPEN query status covers new/accepted/partially_filled;
    the adapter must ask for it rather than inherit the empty default."""
    client = MagicMock()
    client.get_orders.return_value = [recorded_alpaca_accepted_order_payload()]
    broker = _alpaca_broker(client)
    orders = broker.open_orders()
    assert [o.id for o in orders] == ["o-accepted"]
    assert client.get_orders.called, "must query the venue, not return the empty default"


def test_alpaca_acknowledge_polls_the_venue_for_current_state() -> None:
    """A live engine has to learn that a resting order filled. Without ``acknowledge`` the
    adapter raised NotImplementedError (found by probing the real paper account), leaving
    the OMS loop unable to close."""
    client = MagicMock()
    client.get_order_by_id.return_value = MagicMock(
        id="o1",
        symbol="SPY",
        side=MagicMock(value="buy"),
        qty="2",
        status="filled",
        filled_qty="2",
        filled_avg_price="410.5",
        limit_price=None,
    )
    broker = _alpaca_broker(client)
    got = broker.acknowledge("o1")
    assert got.id == "o1"
    assert got.status is OrderStatus.FILLED
    assert got.filled_qty == 2.0
    assert got.avg_fill_price == 410.5


def test_alpaca_withholds_a_client_id_the_venue_rule_rejects() -> None:
    """qs-rnyt: an id outside the shared venue rule is not sent; Alpaca assigns its own."""
    client = MagicMock()
    client.submit_order.return_value = MagicMock(
        id="a1", status="accepted", filled_qty=0.0, filled_avg_price=None
    )
    _alpaca_broker(client).submit(
        Order(
            client_id="live-us.stock.AAPL",
            symbol=Symbol.parse("us.stock.AAPL"),
            side=OrderSide.BUY,
            type=OrderType.MARKET,
            qty=1.0,
        )
    )
    assert client.submit_order.call_args.args[0].client_order_id is None
