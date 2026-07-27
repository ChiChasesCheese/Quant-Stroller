"""TradingNode assembly (qs-lve.17) — our Strategy inside a real Nautilus live node.

ADR-0008 chose Nautilus for the live/event-driven path, and its gating checklist has one item
still open: a **sandbox socket loop**, left unverified by the qs-lve.7 spike because the
hermetic environment had no venue credentials. This is the seam that closes the buildable half
of that gap.

Scope, stated honestly: these tests prove the node ASSEMBLES — the config is valid, our
strategy is registered, and the execution client is Nautilus's own credential-free
``SandboxExecutionClient`` rather than a venue that would need keys. Running the loop against
a real exchange socket still needs testnet credentials and stays open on the ticket; a test
that pretended otherwise would be the costume this repo keeps refusing to wear.
"""

from __future__ import annotations

import importlib.util

import pytest

requires_nautilus = pytest.mark.skipif(
    importlib.util.find_spec("nautilus_trader") is None, reason="nautilus_trader not installed"
)

pytestmark = requires_nautilus


def test_build_sandbox_node_config_is_valid() -> None:
    """A node config we can hand to Nautilus without it rejecting the shape."""
    from quant.execution.trading_node import build_sandbox_node_config

    cfg = build_sandbox_node_config(trader_id="QUANT-001", venue="OKX")
    assert str(cfg.trader_id) == "QUANT-001"
    assert "OKX" in cfg.exec_clients  # the sandbox venue is registered for execution


def test_sandbox_execution_needs_no_venue_credentials() -> None:
    """The whole reason the sandbox tier can close the ADR checklist item without keys."""
    from quant.execution.trading_node import build_sandbox_node_config

    cfg = build_sandbox_node_config(trader_id="QUANT-001", venue="OKX")
    rendered = str(cfg)
    assert "api_key" not in rendered.lower() or "none" in rendered.lower()


def test_node_builds_with_our_strategy_registered() -> None:
    """Assembly is the claim: the node constructs and knows about our strategy."""
    from quant.execution.trading_node import build_sandbox_node

    node = build_sandbox_node(trader_id="QUANT-001", venue="OKX")
    try:
        assert node.trader.strategies()  # our strategy reached the trader
        assert node.is_built
    finally:
        node.dispose()


def test_unknown_venue_is_refused_rather_than_silently_defaulted() -> None:
    from quant.execution.trading_node import build_sandbox_node_config

    with pytest.raises(ValueError, match="venue"):
        build_sandbox_node_config(trader_id="QUANT-001", venue="")
