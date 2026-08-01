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

The check sits at the top of :func:`build_ib_node_config` -- the one construction point every
live path passes -- and is deliberately independent of ``dockerized``. It used to sit inside
:func:`build_ib_gateway_config`, which is only built when ``dockerized=True``; since that
defaults to ``False`` everywhere (this module runs its own container), the door was real and
installed on a branch nobody takes, and this paragraph asserted a protection that was not
there (qs-qi6c). Naming the call site here is deliberate: a reader should be able to *check*
the claim, not take it.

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

**The functions below used to import Nautilus lazily even after ``nautilus_trader`` became a
hard dependency (ADR-0010, qs-jao4), because every runtime import here reaches into
``nautilus_trader.adapters.interactive_brokers.*``, and that adapter package itself imports
``ibapi`` at module scope -- ``ibapi`` shipped only with the then-optional ``[ib]`` extra
(``nautilus_trader[ib,docker]``). qs-k3ob promoted ``[ib]`` to a hard dependency too (the user
overruled the "one venue's SDK stays opt-in" stance), so ``ibapi`` is now present in every
install and that guard no longer protects anything -- the imports below are plain module-level
imports, and the ``TYPE_CHECKING``-only block they used to hide behind is gone.

**Three shells cover risk asymmetrically, and none of them knows it (qs-p8js, 2026-07-28;
extended to a third shell and adjudicated, qs-snpp, 2026-07-29).** Nautilus's own
``RiskEngine`` (``max_order_submit_rate`` / ``max_order_modify_rate`` /
``max_notional_per_order``) and this repo's :class:`~quant.execution.risk.RiskManager`
(``price_band_pct`` / ``max_symbol_position_pct`` / ``max_order_notional`` / drawdown breaker)
protect different shells, not the same one twice:

- **LiveEngine / BrokerRouter** (``execution/engine.py``, CCXT/Alpaca) -- never builds a
  Nautilus Kernel/TradingNode, so ``RiskEngineConfig`` is simply unused. Repo
  ``RiskManager``: wired (``self.risk.check(order, account, mark)`` in ``LiveEngine.tick``).
- **Nautilus TradingNode** (this module, IBKR; also :class:`~quant.strategy.book_strategy.
  BookStrategy` whenever it is driven by :func:`build_ib_node`) -- Nautilus ``RiskEngine``:
  rate limits on by library default; ``max_notional_per_order`` explicit as of qs-9d0t (see
  :func:`build_ib_node_config`; previously empty dict = unbounded). Repo ``RiskManager``: NOT
  wired -- ``BookStrategy._market()`` submits straight to ``self.submit_order()``, relying
  entirely on whatever Nautilus ``RiskEngine`` the node it is registered to was built with
  (for the only current caller, ``build_ib_node``'s ``LiveRiskEngineConfig`` above) -- see
  that method's own docstring.
- **BookNautilusEngine** (backtest gate, ``experiment/book_e2e.py`` /
  ``backtest/book_engine.py``) -- Nautilus ``RiskEngine``: library default
  (``BacktestEngineConfig()`` built unconfigured): rate limits on, ``max_notional_per_order=
  {}`` i.e. NO cap -- **exempt on purpose** (qs-snpp): the $125k IB fat-finger cap is an
  IB-venue-specific number (``settings().ib_max_notional_per_order_usd``), and this gate runs
  every market the repo supports (cn.stock/crypto/fx/...), most of which never touch IB --
  baking one venue's constant into a market-agnostic gate would be the parallel-API problem
  CLAUDE.md warns against. Repo ``RiskManager``: wired, but **opt-in** via ``risk=`` (qs-snpp)
  -- ``None`` by default, so every pre-qs-snpp caller is unaffected. A caller passing the SAME
  ``max_position_pct``/``max_gross_exposure`` ``run_track`` uses makes this gate track the
  live path instead of silently disagreeing with it.

This is the natural result of qs-df69 (LiveEngine narrows but does not retire; venues keep
separate shells), not a bug -- but it means no shell's config, read on its own, tells you what
actually guards it. ``max_notional_per_order`` closed the one gap that mattered for the IB
TradingNode shell: IB is the real-money venue and, before qs-9d0t, had no absolute per-order
notional cap at all. Merging the risk stacks stays out of scope and is qs-df69's call, not
this module's.

**Why the backtest gate's two mechanisms get opposite verdicts, not just "wired or not".** The
IB notional cap is a fat-finger BACKSTOP scaled to one venue's config
(``ib_max_notional_per_order_usd = 125_000 == 0.25 * the $500k propshop AUM ceiling`` -- see
``quant.config``'s field docstring); a correctly-sized book should never legitimately need to
trip it, so reproducing it inside a market-agnostic backtest gate would test a venue-specific
policy knob, not execution fidelity. ``max_position_pct``/``max_gross_exposure`` are different
in kind: they are NOT baked into any book's ``target_weights()`` output (no book's weight
function clips to its own spec's cap) -- ``RiskManager.check()`` is the ONLY place that
enforces them, and it runs on every order in ``run_track``'s live path. A backtest gate that
never applies that check can pass a decision the live path would have partially refused --
a genuine execution-fidelity gap this gate exists to catch, not a config-scope question the
way the IB cap is. Full adjudication, the ``RiskGate`` Protocol (a structural type, not a
concrete cross-package import -- see its own docstring for the acyclic-siblings constraint
that rules out importing ``RiskManager`` here), and the audit-trail convention
(``reason="risk_denied"``) live on :class:`~quant.backtest.book_engine.BookNautilusEngine`'s
class docstring."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any, Literal

from ibapi.common import MarketDataTypeEnum
from nautilus_trader.adapters.interactive_brokers.client import InteractiveBrokersClient
from nautilus_trader.adapters.interactive_brokers.common import IB
from nautilus_trader.adapters.interactive_brokers.config import (
    DockerizedIBGatewayConfig,
    InteractiveBrokersDataClientConfig,
    InteractiveBrokersExecClientConfig,
    InteractiveBrokersInstrumentProviderConfig,
    SymbologyMethod,
)
from nautilus_trader.adapters.interactive_brokers.factories import (
    InteractiveBrokersLiveDataClientFactory,
    InteractiveBrokersLiveExecClientFactory,
)
from nautilus_trader.adapters.interactive_brokers.providers import (
    InteractiveBrokersInstrumentProvider,
)
from nautilus_trader.cache.cache import Cache
from nautilus_trader.common.component import LiveClock, MessageBus
from nautilus_trader.config import (
    ImportableStrategyConfig,
    LiveExecEngineConfig,
    LiveRiskEngineConfig,
    TradingNodeConfig,
)
from nautilus_trader.live.node import TradingNode
from nautilus_trader.model.identifiers import InstrumentId, TraderId

from quant.config import settings
from quant.execution.broker_factory import LiveBrokerConfigError
from quant.execution.live_arming import require_live_armed_venue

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


def default_ib_max_notional_per_order(
    load_ids: frozenset[str] | None, *, cap_usd: int | None = None
) -> dict[str, int]:
    """Flat fat-finger notional cap (USD), one entry per id in ``load_ids``.

    Scoped to ``load_ids`` -- the instruments this node was actually built to trade -- rather
    than a hardcoded universe restated here: a name added to a book's universe but missed here
    would silently trade uncapped, which is the exact failure this ticket (qs-9d0t) exists to
    close. When the caller builds a node for ``us_diversified`` (25 symbols,
    :data:`quant.papertrack.books.US_DIVERSIFIED_SYMS`) via ``load_ids=
    frozenset(instrument_ids_for(spec.universe))`` -- see ``scripts/ib_overnight_node.py`` for
    the pattern -- this covers exactly that universe. ``load_ids=None`` (nothing to trade)
    yields an empty cap, same as an empty ``load_ids``.

    ``cap_usd`` defaults to ``settings().ib_max_notional_per_order_usd`` -- see that field's
    docstring for where the number comes from. Every instrument gets the SAME flat cap: this is
    a fat-finger backstop, not a position-sizing model (that stays on the BrokerRouter shell's
    ``RiskManager``, not wired into this shell -- see the module docstring)."""
    cap = settings().ib_max_notional_per_order_usd if cap_usd is None else cap_usd
    return {instrument_id: cap for instrument_id in (load_ids or frozenset())}


def build_ib_node_config(
    *,
    trader_id: str = "QUANT-IB-001",
    trading_mode: TradingMode = "paper",
    account_id: str | None = None,
    orders_enabled: bool = False,
    load_ids: frozenset[str] | None = None,
    strategies: list[ImportableStrategyConfig] | None = None,
    dockerized: bool = False,
    max_notional_per_order: Mapping[str, int] | None = None,
) -> TradingNodeConfig:
    """A :class:`TradingNodeConfig` with IB wired for both data and execution.

    ``max_notional_per_order`` feeds Nautilus's own pre-trade ``RiskEngine`` -- the only
    absolute per-order notional guard this shell has (see the module docstring's shell table).
    ``None`` (the default) fills in :func:`default_ib_max_notional_per_order` for ``load_ids``.
    An explicit empty mapping is refused the moment ``orders_enabled=True``: fail-closed, same
    stance as ``read_only_api`` above -- an armed node with no notional cap would run truly
    unbounded, and a config typo that dropped the cap must raise loudly here rather than arm
    silently."""
    # THE fail-closed door to real money, at the one construction point every live path must
    # pass. It used to live in build_ib_gateway_config, which is only built when
    # dockerized=True -- and dockerized defaults to False everywhere, because this module runs
    # its own container. So the door was real and installed on a branch nobody takes: an unarmed
    # caller got a live exec client on port 4001, and the module docstring above asserted a
    # protection that was not there (qs-qi6c).
    #
    # Checked for read-only too. A read-only live session still reaches the real account, and
    # the next edit only has to flip orders_enabled; fail-closed does not bargain over which
    # half of a live connection is dangerous.
    if trading_mode == "live":
        require_live_armed_venue(IB_VENUE, label="interactive-brokers")
    if max_notional_per_order is None:
        max_notional_per_order = default_ib_max_notional_per_order(load_ids)
    if orders_enabled and not max_notional_per_order:
        raise LiveBrokerConfigError(
            "orders_enabled=True with an empty max_notional_per_order: the IB TradingNode shell "
            "has no other absolute-money order-size guard (qs-9d0t) -- pass a non-empty mapping, "
            "or leave max_notional_per_order=None with a non-empty load_ids to get "
            "default_ib_max_notional_per_order()'s default, rather than arming with no cap"
        )
    return TradingNodeConfig(
        trader_id=trader_id,
        exec_engine=LiveExecEngineConfig(reconciliation=True),
        risk_engine=LiveRiskEngineConfig(max_notional_per_order=dict(max_notional_per_order)),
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
