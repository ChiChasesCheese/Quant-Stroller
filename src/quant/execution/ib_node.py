"""ib_node -- Interactive Brokers inside a Nautilus live TradingNode (qs-lve.19).

IBKR covers US stocks / options / futures / FX for this book, and unlike Alpaca it has a
**native** Nautilus adapter -- so this path does not go through the BaseBroker bridge
(:mod:`quant.execution.broker_exec_client`). What it does need is to arrive inside the safety
discipline the repo already has rather than beside it.

**Live goes through the existing arming gate, not a new one.**
:func:`quant.execution.live_arming.require_live_armed_venue` is the single fail-closed door to
real money (``live_armed`` plus a recorded per-venue sandbox smoke, qs-lve.6). A new venue that
built its own route would be a second, unguarded door that looks identical to the guarded one
from the outside. ``paper`` needs none of this -- it is not real money.

**Orders are off unless asked for.** IB's own ``read_only_api`` blocks order submission; keeping
it on by default means a misconfigured node connects and observes instead of trading. Same
fail-closed stance as ADR-0008.

**Credentials never enter the config object.** ``DockerizedIBGateway`` reads ``TWS_USERNAME`` /
``TWS_PASSWORD`` from the environment itself. Passing them as arguments would put them in a
config repr, and from there into tracebacks and logs.

**The account number is discovered, not guessed.** Nautilus requires ``account_id`` to match the
logged-in account exactly. We hold a username, not the ``DU...`` paper account number; inventing
one fails at connect time with a message about the account rather than about the invention.
``None`` means ask the gateway (``TWS_ACCOUNT`` / managed accounts).

**One session per username.** IBKR logs out the earlier session when the same credentials log in
elsewhere, so a laptop and fornax can both be *configured* but only one may *run* at a time.
That is a property of the account, not something this module can paper over.

**The gateway container is ours, not Nautilus's** (``dockerized=False`` by default). Nautilus's
:class:`DockerizedIBGateway` hardcodes the container environment, and three settings we need are
not among them:

* ``EXISTING_SESSION_DETECTED_ACTION`` -- with another session live, IBC raises a modal dialog
  and at its default waits forever. Measured 2026-07-27: the gateway reports itself logged in,
  the API port never opens, and every client sees a bare "connection refused" with nothing
  pointing at the real cause.
* ``TZ=UTC`` -- IB requires the gateway to emit UTC market-data timestamps before Nautilus
  connects. A container on local time yields silently shifted bars, which a backtest cannot see.
* ``restart_policy`` -- Nautilus sets ``always``; on a borrowed host a container that resurrects
  after we stopped it is exactly the pollution we promised not to leave.

``scripts/ib_gateway.sh`` runs it instead, and this module connects to it by host/port. Passing
``dockerized=True`` restores the library's behaviour for anyone who wants it.

**Why the functions below still import Nautilus lazily, even though ``nautilus_trader`` is now
a hard dependency (ADR-0010, qs-jao4).** Every runtime import in this module reaches into
``nautilus_trader.adapters.interactive_brokers.*``, and that adapter package itself imports
``ibapi`` at module scope -- ``ibapi`` ships only with the still-optional ``[ib]`` extra
(``nautilus_trader[ib,docker]``, kept optional on purpose: it is one venue's SDK, not "is
Nautilus itself optional"). An unconditional module-level import here would make merely
``import quant.execution.ib_node`` fail with ``ModuleNotFoundError: ibapi`` in any environment
without ``[ib]`` -- exactly the environment ``tests/execution/test_ib_node.py`` (skipped, not
uncollectable, when ``ibapi`` is absent) and CI's default job run in. What *did* change: the
``-> Any`` return types below are now the real Nautilus/IB types, resolved through a
``TYPE_CHECKING``-only import block -- ``from __future__ import annotations`` makes every
annotation a lazy string, so mypy can resolve these names from Nautilus's shipped sources
without ``ibapi`` ever needing to be importable, and Python never evaluates the block at
runtime."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from quant.execution.live_arming import require_live_armed_venue

if TYPE_CHECKING:  # pragma: no cover - typing only, see module docstring
    from nautilus_trader.adapters.interactive_brokers.client import InteractiveBrokersClient
    from nautilus_trader.adapters.interactive_brokers.config import (
        DockerizedIBGatewayConfig,
        InteractiveBrokersDataClientConfig,
        InteractiveBrokersExecClientConfig,
        InteractiveBrokersInstrumentProviderConfig,
    )
    from nautilus_trader.adapters.interactive_brokers.providers import (
        InteractiveBrokersInstrumentProvider,
    )
    from nautilus_trader.config import ImportableStrategyConfig, TradingNodeConfig
    from nautilus_trader.live.node import TradingNode

TradingMode = Literal["paper", "live"]

#: IB Gateway ports. TWS (the desktop app) uses 7497/7496 instead; the dockerized gateway is
#: what a headless host runs, so these are the ones that matter here.
IB_GATEWAY_PORTS: dict[str, int] = {"paper": 4002, "live": 4001}

#: The venue label IB arms against in :mod:`quant.execution.live_arming`.
IB_VENUE = "ib"


def ib_client_id() -> str:
    """Nautilus's own client-id for the IB adapter (``INTERACTIVE_BROKERS``).

    Read from the library rather than restated here. A hand-written copy was wrong on the
    first attempt (``"InteractiveBrokers"``), and the test that should have caught it asserted
    against the same hand-written constant -- self-consistent, and self-consistently wrong. The
    config key, the factory registration and Nautilus's ``IB_VENUE`` all have to agree, so the
    only safe source is the library."""
    from nautilus_trader.adapters.interactive_brokers.common import IB

    return str(IB)


DEFAULT_HOST = "127.0.0.1"
#: Each simultaneous connection to one gateway needs a distinct id; 1 is the conventional first.
DEFAULT_CLIENT_ID = 1


def gateway_port(trading_mode: TradingMode = "paper") -> int:
    try:
        return IB_GATEWAY_PORTS[trading_mode]
    except KeyError:
        raise ValueError(
            f"trading_mode must be 'paper' or 'live', got {trading_mode!r}; there is no third "
            f"mode, and defaulting an unknown one would pick a port at random"
        ) from None


def build_ib_gateway_config(
    *,
    trading_mode: TradingMode = "paper",
    orders_enabled: bool = False,
    timeout: int = 300,
) -> DockerizedIBGatewayConfig:
    """A :class:`DockerizedIBGatewayConfig` for a headless gateway container.

    ``trading_mode="live"`` is refused unless the operator has independently armed IB through
    :func:`require_live_armed_venue` -- the same gate every other live venue passes. ``paper``
    skips it, because paper money is not the thing the gate protects.

    ``orders_enabled`` maps to the inverse of IB's ``read_only_api``: off by default, so a node
    that was merely built cannot trade."""
    from nautilus_trader.adapters.interactive_brokers.config import DockerizedIBGatewayConfig

    if trading_mode not in IB_GATEWAY_PORTS:
        gateway_port(trading_mode)  # raises with the explanation
    if trading_mode == "live":
        require_live_armed_venue(IB_VENUE, label="interactive-brokers")

    return DockerizedIBGatewayConfig(
        # username/password deliberately omitted: the gateway reads TWS_USERNAME /
        # TWS_PASSWORD from the environment, and a config repr must never carry a secret.
        trading_mode=trading_mode,
        read_only_api=not orders_enabled,
        timeout=timeout,
    )


def build_instrument_provider_config(
    *, load_ids: frozenset[str] | None = None, cache_validity_days: int = 1
) -> InteractiveBrokersInstrumentProviderConfig:
    """Instrument provider scoped to an explicit id list.

    IB does not support loading its full universe, and asking for a broad set is how a session
    earns a pacing violation -- so the caller names what it trades."""
    from nautilus_trader.adapters.interactive_brokers.config import (
        InteractiveBrokersInstrumentProviderConfig,
        SymbologyMethod,
    )

    return InteractiveBrokersInstrumentProviderConfig(
        symbology_method=SymbologyMethod.IB_SIMPLIFIED,
        load_ids=load_ids or frozenset(),
        cache_validity_days=cache_validity_days,
    )


def build_ib_data_config(
    *,
    trading_mode: TradingMode = "paper",
    host: str = DEFAULT_HOST,
    client_id: int = DEFAULT_CLIENT_ID,
    load_ids: frozenset[str] | None = None,
    dockerized: bool = False,
    timeout: int = 300,
) -> InteractiveBrokersDataClientConfig:
    """Market-data client config.

    Defaults to ``DELAYED_FROZEN`` data: real-time IB data needs paid subscriptions, and a node
    that silently fell back to delayed data while a strategy assumed real-time would produce a
    backtest-shaped lie. Delayed is the honest default to develop against; asking for real-time
    should be a deliberate act."""
    # Nautilus only re-exports ibapi's own MarketDataTypeEnum, which trips mypy's
    # implicit-reexport check. Take it from ibapi, where it is actually defined -- verified
    # to be the identical object.
    from ibapi.common import MarketDataTypeEnum
    from nautilus_trader.adapters.interactive_brokers.config import (
        InteractiveBrokersDataClientConfig,
    )

    return InteractiveBrokersDataClientConfig(
        ibg_host=host,
        ibg_port=gateway_port(trading_mode),
        ibg_client_id=client_id,
        market_data_type=MarketDataTypeEnum.DELAYED_FROZEN,
        instrument_provider=build_instrument_provider_config(load_ids=load_ids),
        connection_timeout=timeout,
        dockerized_gateway=(
            build_ib_gateway_config(trading_mode=trading_mode, timeout=timeout)
            if dockerized
            else None
        ),
    )


def build_ib_exec_config(
    *,
    trading_mode: TradingMode = "paper",
    account_id: str | None = None,
    orders_enabled: bool = False,
    host: str = DEFAULT_HOST,
    client_id: int = DEFAULT_CLIENT_ID,
    load_ids: frozenset[str] | None = None,
    dockerized: bool = False,
    timeout: int = 300,
) -> InteractiveBrokersExecClientConfig:
    """Execution client config. ``account_id=None`` means discover it from the gateway."""
    from nautilus_trader.adapters.interactive_brokers.config import (
        InteractiveBrokersExecClientConfig,
    )

    return InteractiveBrokersExecClientConfig(
        ibg_host=host,
        ibg_port=gateway_port(trading_mode),
        ibg_client_id=client_id,
        account_id=account_id,
        instrument_provider=build_instrument_provider_config(load_ids=load_ids),
        connection_timeout=timeout,
        dockerized_gateway=(
            build_ib_gateway_config(
                trading_mode=trading_mode, orders_enabled=orders_enabled, timeout=timeout
            )
            if dockerized
            else None
        ),
    )


def build_ib_node_config(
    *,
    trader_id: str = "QUANT-IB-001",
    trading_mode: TradingMode = "paper",
    account_id: str | None = None,
    orders_enabled: bool = False,
    load_ids: frozenset[str] | None = None,
    strategies: list[ImportableStrategyConfig] | None = None,
    dockerized: bool = False,
) -> TradingNodeConfig:
    """A :class:`TradingNodeConfig` with IB wired for both data and execution."""
    from nautilus_trader.config import LiveExecEngineConfig, TradingNodeConfig

    return TradingNodeConfig(
        trader_id=trader_id,
        exec_engine=LiveExecEngineConfig(reconciliation=True),
        # IB's connect and reconcile are slow enough that the library defaults time out; these
        # are the values its own paper-trading example uses.
        timeout_connection=90.0,
        timeout_reconciliation=10.0,
        timeout_portfolio=10.0,
        timeout_disconnection=5.0,
        data_clients={
            ib_client_id(): build_ib_data_config(
                trading_mode=trading_mode, load_ids=load_ids, dockerized=dockerized
            )
        },
        exec_clients={
            ib_client_id(): build_ib_exec_config(
                trading_mode=trading_mode,
                account_id=account_id,
                orders_enabled=orders_enabled,
                load_ids=load_ids,
                dockerized=dockerized,
            )
        },
        strategies=strategies or [],
    )


def build_ib_node(**kwargs: Any) -> TradingNode:
    """Build (not start) a live node with both IB factories registered."""
    from nautilus_trader.adapters.interactive_brokers.factories import (
        InteractiveBrokersLiveDataClientFactory,
        InteractiveBrokersLiveExecClientFactory,
    )
    from nautilus_trader.live.node import TradingNode

    cid = ib_client_id()
    node = TradingNode(config=build_ib_node_config(**kwargs))
    node.add_data_client_factory(cid, InteractiveBrokersLiveDataClientFactory)
    node.add_exec_client_factory(cid, InteractiveBrokersLiveExecClientFactory)
    node.build()
    return node


async def connect_ib_provider(
    *,
    load_ids: frozenset[str],
    host: str = DEFAULT_HOST,
    trading_mode: TradingMode = "paper",
    client_id: int = 41,
    timeout: int = 60,
) -> tuple[InteractiveBrokersClient, InteractiveBrokersInstrumentProvider]:
    """Connect an IB client outside a ``TradingNode`` and load ``load_ids``.

    Returns ``(client, provider)``; the caller owns shutdown.

    **This exists because the startup order is a trap.** ``InteractiveBrokersClient.start()``
    is what launches the request/response tasks; ``wait_until_ready()`` only waits for the
    socket. Skip ``start()`` and every request silently no-ops -- ``load_ids_async`` returns
    normally, the provider holds zero instruments, and nothing raises or logs. Measured
    2026-07-27: three id formats and two loader methods were tried against a healthy gateway
    (raw ``ibapi`` on the same port answered ``reqContractDetails`` immediately) before the
    missing ``start()`` turned out to be the whole story.

    Inside a ``TradingNode`` the factories do this for you, which is why the documented path
    never hits it -- and why anyone driving the client directly, as a smoke test or a one-off
    instrument dump does, hits it every time."""
    import asyncio

    from nautilus_trader.adapters.interactive_brokers.client import InteractiveBrokersClient
    from nautilus_trader.adapters.interactive_brokers.providers import (
        InteractiveBrokersInstrumentProvider,
    )
    from nautilus_trader.cache.cache import Cache
    from nautilus_trader.common.component import LiveClock, MessageBus
    from nautilus_trader.model.identifiers import InstrumentId, TraderId

    clock = LiveClock()
    client = InteractiveBrokersClient(
        loop=asyncio.get_running_loop(),
        msgbus=MessageBus(trader_id=TraderId("IB-PROBE-001"), clock=clock),
        cache=Cache(),
        clock=clock,
        host=host,
        port=gateway_port(trading_mode),
        client_id=client_id,
    )
    provider = InteractiveBrokersInstrumentProvider(
        client=client, clock=clock, config=build_instrument_provider_config(load_ids=load_ids)
    )
    client.start()  # NOT optional — see the docstring; omitting it fails silently
    await client.wait_until_ready(timeout=timeout)
    # load_ids_async takes InstrumentId objects; strings are accepted and ignored.
    await provider.load_ids_async([InstrumentId.from_str(x) for x in sorted(load_ids)])
    return client, provider
