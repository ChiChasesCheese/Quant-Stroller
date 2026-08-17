"""trading_node — assemble our Strategy inside a real Nautilus live TradingNode (qs-lve.17).

ADR-0008 chose Nautilus for the live/event-driven path. Its gating checklist has one item the
qs-lve.7 spike left open — a **sandbox socket loop** — because that spike ran hermetically with
no venue credentials and therefore never built an actual live node. This module builds one.

**Why the sandbox tier first, and why that is not a dodge.** Nautilus ships its own
credential-free :class:`SandboxExecutionClient`: a simulated matching venue that lives *inside*
the node and consumes the same data stream a real venue would. So the loop
data → strategy → order → fill can be exercised end to end with **no API keys**, which is
exactly the part of the checklist that was blocked on having none. What still needs testnet
credentials is pointing the DATA client at a real exchange socket; that stays open on the
ticket rather than being quietly declared done.

**The venue-adapter fork is deliberately NOT decided here.** Nautilus ships mature adapters
(okx / binance / bybit / interactive_brokers / polymarket) that overlap our own
:class:`~quant.broker.base.BaseBroker` implementations. Choosing between "wrap BaseBroker in a
custom ExecutionClient" (one execution seam, we keep maintaining venue code) and "use
Nautilus's native adapter" (reuse, but two execution paths that can silently diverge — the
exact hazard the v0.6 event-window parity check (``verify_parity``, retired qs-6yyk.10) existed to catch) needs live
credentials to validate either way. Deciding it now, unvalidatable, would be speculation
dressed as architecture.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Any

DEFAULT_TRADER_ID = "QUANT-001"
#: A sandbox account is funded, not free — starting balances are part of what is simulated.
DEFAULT_BALANCES: tuple[str, ...] = ("1_000_000 USDT",)


def build_sandbox_node_config(
    *,
    trader_id: str = DEFAULT_TRADER_ID,
    venue: str,
    starting_balances: tuple[str, ...] = DEFAULT_BALANCES,
    strategies: list[Any] | None = None,
) -> Any:
    """A :class:`TradingNodeConfig` whose execution venue is Nautilus's credential-free sandbox.

    ``venue`` must be named explicitly: silently defaulting it would let a node quote and fill
    against a venue nobody chose, and venue identity drives instrument resolution, fees and
    OMS semantics."""
    from nautilus_trader.adapters.sandbox.config import SandboxExecutionClientConfig
    from nautilus_trader.config import LiveExecEngineConfig, TradingNodeConfig

    if not venue or not venue.strip():
        raise ValueError("venue must be named explicitly (e.g. 'OKX'); it is not defaulted")

    return TradingNodeConfig(
        trader_id=trader_id,
        exec_engine=LiveExecEngineConfig(reconciliation=True),
        data_clients={},  # the live data client is wired by the caller (qs-lve.10 feed)
        exec_clients={
            venue: SandboxExecutionClientConfig(
                venue=venue,
                starting_balances=list(starting_balances),
                base_currency=None,
                oms_type="NETTING",
                account_type="MARGIN",
                default_leverage=Decimal(1),
            )
        },
        strategies=strategies or [],
    )


def build_sandbox_node(
    *,
    trader_id: str = DEFAULT_TRADER_ID,
    venue: str,
    starting_balances: tuple[str, ...] = DEFAULT_BALANCES,
    strategies: list[Any] | None = None,
    live_strategies: Sequence[Any] = (),
) -> Any:
    """Build (not start) a live :class:`TradingNode` around the sandbox venue.

    Building is the verifiable claim at this tier: the config is valid, the factories resolve,
    and the strategies reach the trader. Starting it against a real socket is the part that
    needs credentials.

    ``strategies`` (unchanged from before qs-x7u0) are declarative
    :class:`~nautilus_trader.config.ImportableStrategyConfig` entries -- Nautilus resolves and
    constructs them itself from a JSON-primitive ``config`` dict, which is why the stock example
    strategy this function defaults to when both arguments are empty (``_default_strategy_config``)
    works that way. ``live_strategies`` (qs-x7u0) is for the opposite case: an ALREADY-CONSTRUCTED
    Nautilus ``Strategy`` object -- e.g. a
    :class:`~quant.strategy.shadow_recorder.ShadowRecorder` built around a live
    ``TradableToken``/``bar_types``/``venue`` triple, none of which are JSON-primitive config a
    declarative ``ImportableStrategyConfig`` could carry. Each is registered via
    ``node.trader.add_strategy(...)`` after ``node.build()`` -- the SAME mechanism
    ``scripts/ib_overnight_node.py`` already uses to attach a live ``BookStrategy`` to its own
    hand-built node, not a new one invented here."""
    from nautilus_trader.adapters.sandbox.factory import SandboxLiveExecClientFactory
    from nautilus_trader.live.node import TradingNode

    if strategies is None:
        strategies = [] if live_strategies else [_default_strategy_config()]
    config = build_sandbox_node_config(
        trader_id=trader_id,
        venue=venue,
        starting_balances=starting_balances,
        strategies=strategies,
    )
    node = TradingNode(config=config)
    node.add_exec_client_factory(venue, SandboxLiveExecClientFactory)
    node.build()
    for strategy in live_strategies:
        node.trader.add_strategy(strategy)
    return node


def _default_strategy_config() -> Any:
    """A minimal Nautilus strategy so the node has something registered.

    Deliberately a stock Nautilus strategy, not one of ours: at this tier we are proving the
    NODE assembles, and using a real trading strategy here would blur "the wiring works" with
    "this strategy works" — two claims that must never be conflated."""
    from nautilus_trader.config import ImportableStrategyConfig

    return ImportableStrategyConfig(
        strategy_path="nautilus_trader.examples.strategies.subscribe:SubscribeStrategy",
        config_path="nautilus_trader.examples.strategies.subscribe:SubscribeStrategyConfig",
        config={"instrument_id": "BTCUSDT-PERP.OKX"},
    )
