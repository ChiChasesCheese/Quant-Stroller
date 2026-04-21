import pytest

from quant.core.symbols import Symbol


def test_parse_us_stock() -> None:
    s = Symbol.parse("us.stock.AAPL")
    assert s == Symbol("us", "stock", "AAPL")
    assert s.market_full == "us.stock"
    assert str(s) == "us.stock.AAPL"


def test_parse_crypto_with_slash() -> None:
    s = Symbol.parse("crypto.spot.BTC/USDT")
    assert s.code == "BTC/USDT"
    assert s.market_full == "crypto.spot"


def test_parse_invalid() -> None:
    with pytest.raises(ValueError):
        Symbol.parse("AAPL")
    with pytest.raises(ValueError):
        Symbol.parse("us..AAPL")


def test_frozen_hashable() -> None:
    s1 = Symbol.parse("us.stock.AAPL")
    s2 = Symbol.parse("us.stock.AAPL")
    assert hash(s1) == hash(s2)
    assert {s1, s2} == {s1}
