"""broker_factory — ``venue_mode`` (paper/sandbox/live) resolves to the right
broker, and sandbox/live are **key-gated hard rejects** (never a silent connect
to a real venue). Tests-as-spec: the real CCXT/Alpaca adapters are patched so
this stays hermetic (no ccxt/alpaca import, no network). Credential fields are
always passed explicitly so init kwargs win over any ambient env (hermetic on a
self-hosted runner that may carry real keys).
"""

from __future__ import annotations

from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import pytest

from quant.broker.alpaca import AlpacaBroker
from quant.broker.ccxt_broker import CCXTBroker
from quant.broker.paper import PaperBroker
from quant.config import Settings
from quant.execution.broker_factory import (
    UNCOVERED_KILL_VENUES,
    LiveBrokerConfigError,
    build_broker_router,
    build_kill_router,
    resolve_brokers,
    venue_mode,
)
from quant.execution.router import BrokerRouter


@contextmanager
def _arming_bypassed():
    """broker_factory tests cover the key/url gate, not live-arming (qs-lve.6, tested
    in test_live_arming.py). Patch the arming guardrail to a no-op so these stay focused
    on what they assert — every live path still goes through arming in production."""
    with patch("quant.execution.live_arming.require_live_armed", lambda *a, **k: None):
        yield


def _settings(**kw: object) -> Settings:
    base: dict[str, object] = dict(
        venue_mode="paper",
        okx_api_key="",
        okx_api_secret="",
        okx_passphrase="",
        alpaca_api_key="",
        alpaca_api_secret="",
        alpaca_base_url="https://paper-api.alpaca.markets",
    )
    base.update(kw)
    return Settings(**base)  # type: ignore[arg-type]


# ------------------------------------------------------------------- paper (default)
def test_venue_mode_default_is_paper() -> None:
    assert venue_mode(_settings()) == "paper"


def test_paper_mode_returns_paper_broker_no_keys_needed() -> None:
    brokers = resolve_brokers(
        "us.stock", settings=_settings(venue_mode="paper"), initial_cash=50_000.0, slippage_bps=3.0
    )
    assert len(brokers) == 1
    assert isinstance(brokers[0], PaperBroker)
    # knobs threaded through
    assert brokers[0].account().cash == 50_000.0


def test_paper_mode_works_for_market_without_live_adapter() -> None:
    # cn.stock has no live adapter, but paper must still work (in-memory sim).
    brokers = resolve_brokers("cn.stock", settings=_settings(venue_mode="paper"))
    assert isinstance(brokers[0], PaperBroker)


# ------------------------------------------------------------------- sandbox / live crypto
def test_sandbox_crypto_builds_ccxt_sandbox_with_okx_keys() -> None:
    s = _settings(
        venue_mode="sandbox", okx_api_key="k", okx_api_secret="sec", okx_passphrase="pass"
    )
    with patch("quant.execution.broker_factory.CCXTBroker") as mock_ccxt:
        resolve_brokers("crypto.spot", settings=s)
    mock_ccxt.assert_called_once_with(
        exchange="okx", api_key="k", api_secret="sec", passphrase="pass", sandbox=True
    )


def test_live_crypto_builds_ccxt_live_no_passphrase() -> None:
    s = _settings(venue_mode="live", okx_api_key="k", okx_api_secret="sec")
    with _arming_bypassed(), patch("quant.execution.broker_factory.CCXTBroker") as mock_ccxt:
        resolve_brokers("crypto.perp", settings=s)
    _, kwargs = mock_ccxt.call_args
    assert kwargs["sandbox"] is False
    assert kwargs["passphrase"] is None  # empty passphrase → None


def test_live_crypto_without_keys_hard_rejects() -> None:
    with _arming_bypassed(), pytest.raises(LiveBrokerConfigError, match="OKX API credentials"):
        resolve_brokers("crypto.spot", settings=_settings(venue_mode="live"))


# ------------------------------------------------------------------- sandbox / live equity
def test_sandbox_equity_builds_alpaca_with_paper_url() -> None:
    s = _settings(
        venue_mode="sandbox",
        alpaca_api_key="k",
        alpaca_api_secret="sec",
        alpaca_base_url="https://paper-api.alpaca.markets",
    )
    with patch("quant.execution.broker_factory.AlpacaBroker") as mock_alpaca:
        resolve_brokers("us.stock", settings=s)
    mock_alpaca.assert_called_once_with()


def test_live_equity_with_live_url_builds() -> None:
    s = _settings(
        venue_mode="live",
        alpaca_api_key="k",
        alpaca_api_secret="sec",
        alpaca_base_url="https://api.alpaca.markets",
    )
    with _arming_bypassed(), patch("quant.execution.broker_factory.AlpacaBroker") as mock_alpaca:
        resolve_brokers("us.stock", settings=s)
    mock_alpaca.assert_called_once_with()


def test_live_equity_with_paper_url_hard_rejects() -> None:
    s = _settings(
        venue_mode="live",
        alpaca_api_key="k",
        alpaca_api_secret="sec",
        alpaca_base_url="https://paper-api.alpaca.markets",
    )
    with _arming_bypassed(), pytest.raises(LiveBrokerConfigError, match="points at paper"):
        resolve_brokers("us.stock", settings=s)


def test_sandbox_equity_with_live_url_hard_rejects() -> None:
    s = _settings(
        venue_mode="sandbox",
        alpaca_api_key="k",
        alpaca_api_secret="sec",
        alpaca_base_url="https://api.alpaca.markets",
    )
    with pytest.raises(LiveBrokerConfigError, match="not a paper endpoint"):
        resolve_brokers("us.stock", settings=s)


def test_live_equity_without_keys_hard_rejects() -> None:
    with _arming_bypassed(), pytest.raises(LiveBrokerConfigError, match="Alpaca API credentials"):
        resolve_brokers("us.stock", settings=_settings(venue_mode="live"))


# ------------------------------------------------------------------- unsupported market
def test_live_unsupported_market_hard_rejects() -> None:
    with _arming_bypassed(), pytest.raises(LiveBrokerConfigError, match="no live broker adapter"):
        resolve_brokers("cn.stock", settings=_settings(venue_mode="live"))


# ------------------------------------------------------------------- router wrapper
def test_build_broker_router_paper_returns_router() -> None:
    router = build_broker_router("us.stock", settings=_settings())
    assert isinstance(router, BrokerRouter)
    assert router.account().equity == 100_000.0


# ------------------------------------------------------------------- build_kill_router
def test_build_kill_router_paper_mode_is_a_single_paper_broker() -> None:
    """paper mode collapses to ONE PaperBroker (it already supports every paper market
    from one instance) rather than one-per-market duplicates that would misroute a
    flatten's by-symbol lookups (qs-nl2f)."""
    router = build_kill_router(settings=_settings())
    assert len(router._brokers) == 1
    assert isinstance(router._brokers[0], PaperBroker)


def test_build_kill_router_sandbox_covers_crypto_and_equity_via_broker_factory() -> None:
    s = _settings(
        venue_mode="sandbox",
        okx_api_key="k",
        okx_api_secret="sec",
        alpaca_api_key="k",
        alpaca_api_secret="sec",
    )
    with (
        patch("quant.execution.broker_factory.CCXTBroker") as mock_ccxt,
        patch("quant.execution.broker_factory.AlpacaBroker") as mock_alpaca,
    ):
        mock_ccxt.return_value = MagicMock(spec=CCXTBroker)
        mock_alpaca.return_value = MagicMock(spec=AlpacaBroker)
        router = build_kill_router(settings=s)
    assert len(router._brokers) == 2
    mock_ccxt.assert_called_once()
    mock_alpaca.assert_called_once()


def test_build_kill_router_live_without_keys_hard_rejects_same_as_normal_orders() -> None:
    """A kill must never get a LAXER credential gate than a normal submit -- it goes
    through the same resolve_brokers key-gated path."""
    with (
        _arming_bypassed(),
        pytest.raises(LiveBrokerConfigError, match=r"OKX API credentials|Alpaca API credentials"),
    ):
        build_kill_router(settings=_settings(venue_mode="live"))


def test_uncovered_kill_venues_names_the_ib_tradingnode_shell() -> None:
    # Static, mode-independent fact: the kill router can never reach the Nautilus
    # TradingNode shell (separate process/message-bus, qs-p8js Q2) -- the CLI must
    # report this rather than silently pretending full coverage.
    assert any("TradingNode" in v for v in UNCOVERED_KILL_VENUES)
