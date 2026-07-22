"""Deribit option-name parsing/round-trip (tests-as-spec, mirrors test_symbols.py)."""

from __future__ import annotations

from datetime import date

import pytest

from quant.core.symbols import Symbol
from quant.data.options.instrument import (
    OptionContract,
    parse_option_code,
    parse_option_symbol,
)


def test_parse_basic_call() -> None:
    c = parse_option_code("BTC-28MAR25-100000-C")
    assert c.underlying == "BTC"
    assert c.expiry == date(2025, 3, 28)
    assert c.strike == 100000.0
    assert c.is_call is True
    assert c.right == "C"


def test_parse_put_and_eth() -> None:
    c = parse_option_code("ETH-27JUN25-3500-P")
    assert c.underlying == "ETH"
    assert c.expiry == date(2025, 6, 27)
    assert c.strike == 3500.0
    assert c.is_call is False


@pytest.mark.parametrize(
    "name",
    ["BTC-28MAR25-100000-C", "ETH-1AUG25-4000-P", "BTC-31DEC26-250000-C"],
)
def test_round_trip_name(name: str) -> None:
    assert parse_option_code(name).deribit_name == name


def test_to_symbol_and_back() -> None:
    c = parse_option_code("BTC-28MAR25-100000-C")
    sym = c.to_symbol()
    assert str(sym) == "crypto.option.BTC-28MAR25-100000-C"
    assert sym.market_full == "crypto.option"
    assert parse_option_symbol(sym) == c


@pytest.mark.parametrize(
    "bad",
    [
        "BTC-28MAR25-100000",  # missing right
        "BTC-28MAR25-100000-C-X",  # too many fields
        "BTC-28XXX25-100000-C",  # bad month
        "BTC-32MAR25-100000-C",  # impossible day
        "BTC-28MAR25-0-C",  # non-positive strike
        "BTC-28MAR25-abc-C",  # non-numeric strike
        "BTC-28MAR25-100000-Z",  # bad right
        "-28MAR25-100000-C",  # empty underlying
    ],
)
def test_malformed_raises(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_option_code(bad)


def test_parse_option_symbol_rejects_non_option() -> None:
    with pytest.raises(ValueError):
        parse_option_symbol(Symbol.parse("crypto.spot.BTC/USDT"))


def test_contract_equality_and_frozen() -> None:
    a = OptionContract("BTC", date(2025, 3, 28), 100000.0, True)
    b = parse_option_code("BTC-28MAR25-100000-C")
    assert a == b
    with pytest.raises((AttributeError, Exception)):
        a.strike = 1.0  # type: ignore[misc]  # frozen
