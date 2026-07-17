from __future__ import annotations

import pytest

from quant.core.symbols import Symbol
from quant.core.types import Account, Position
from quant.execution.wallets import Wallets

AAPL = Symbol.parse("us.stock.AAPL")
MSFT = Symbol.parse("us.stock.MSFT")
JPM = Symbol.parse("us.stock.JPM")


def _account(cash: float, equity: float, positions: list[Position] | None = None) -> Account:
    return Account(cash=cash, equity=equity, positions=positions or [])


# ---- accounting ------------------------------------------------------------


def test_total_used_free_accounting() -> None:
    pos = Position(symbol=AAPL, qty=100.0, avg_price=500.0, market_price=600.0)  # mv 60k
    acct = _account(cash=40_000.0, equity=100_000.0, positions=[pos])
    w = Wallets()
    assert w.total(acct) == 100_000.0
    assert w.used(acct) == 60_000.0
    assert w.free(acct) == 40_000.0


# ---- tradable_balance_ratio ------------------------------------------------


def test_scales_down_gross_to_tradable_ratio() -> None:
    w = Wallets(tradable_balance_ratio=0.5)
    out = w.size_targets({AAPL: 0.5, MSFT: 0.5}, _account(100_000.0, 100_000.0))
    assert out[AAPL] == pytest.approx(0.25)
    assert out[MSFT] == pytest.approx(0.25)
    assert sum(abs(v) for v in out.values()) == pytest.approx(0.5)


def test_does_not_scale_up_when_under_ratio() -> None:
    w = Wallets(tradable_balance_ratio=1.0)
    out = w.size_targets({AAPL: 0.3, MSFT: 0.3}, _account(100_000.0, 100_000.0))
    assert out[AAPL] == pytest.approx(0.3)
    assert out[MSFT] == pytest.approx(0.3)


def test_scaling_preserves_sign_for_shorts() -> None:
    w = Wallets(tradable_balance_ratio=0.5)
    out = w.size_targets({AAPL: 0.5, MSFT: -0.5}, _account(100_000.0, 100_000.0))
    assert out[AAPL] == pytest.approx(0.25)
    assert out[MSFT] == pytest.approx(-0.25)


# ---- max_open_trades -------------------------------------------------------


def test_max_open_trades_keeps_top_by_magnitude() -> None:
    w = Wallets(max_open_trades=2, tradable_balance_ratio=1.0)
    out = w.size_targets({AAPL: 0.3, MSFT: 0.2, JPM: 0.1}, _account(100_000.0, 100_000.0))
    assert set(out) == {AAPL, MSFT}
    assert JPM not in out


# ---- per-stake caps and dust floor -----------------------------------------


def test_max_stake_ratio_caps_single_position() -> None:
    w = Wallets(max_stake_ratio=0.15, tradable_balance_ratio=1.0)
    out = w.size_targets({AAPL: 0.30, MSFT: 0.10}, _account(100_000.0, 100_000.0))
    assert out[AAPL] == pytest.approx(0.15)  # capped
    assert out[MSFT] == pytest.approx(0.10)  # untouched


def test_min_stake_ratio_drops_dust() -> None:
    w = Wallets(min_stake_ratio=0.05, tradable_balance_ratio=1.0)
    out = w.size_targets({AAPL: 0.20, MSFT: 0.02}, _account(100_000.0, 100_000.0))
    assert AAPL in out
    assert MSFT not in out  # below dust floor


def test_combined_cap_topn_then_scale() -> None:
    w = Wallets(max_stake_ratio=0.2, max_open_trades=2, tradable_balance_ratio=0.3)
    out = w.size_targets({AAPL: 0.4, MSFT: 0.3, JPM: 0.1}, _account(100_000.0, 100_000.0))
    # cap -> A0.2,B0.2,C0.1 ; top2 -> A,B ; gross 0.4 -> scale 0.3/0.4 -> 0.15 each
    assert set(out) == {AAPL, MSFT}
    assert out[AAPL] == pytest.approx(0.15)
    assert out[MSFT] == pytest.approx(0.15)


def test_empty_targets_returns_empty() -> None:
    assert Wallets().size_targets({}, _account(100_000.0, 100_000.0)) == {}


def test_zero_weights_are_dropped() -> None:
    out = Wallets().size_targets({AAPL: 0.0, MSFT: 0.2}, _account(100_000.0, 100_000.0))
    assert out == {MSFT: pytest.approx(0.2)}
