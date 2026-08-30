"""broker_factory — resolve ``venue_mode`` into concrete ``BaseBroker`` instances.

The ONE dry-run↔live switch is *which broker the router routes to*
(``execution/engine.py`` docstring; ADR-0008). Historically ``src/`` hard-coded
``PaperBroker`` while the real ``CCXTBroker`` / ``AlpacaBroker`` adapters were
only exercised in tests — there was **no config switch** injecting a real venue
into ``BrokerRouter``. This seam closes that gap:

- ``venue_mode`` selects the venue: ``paper`` (in-memory sim, the default) /
  ``sandbox`` (venue testnet) / ``live`` (real fills).
- ``live`` is **default-off** and **key-gated**: a missing or inconsistent live
  config is a hard reject (``LiveBrokerConfigError``), never a silent connect to
  a real venue. ``venue_mode`` is distinct from ``trade_mode`` (the long/short
  market-structure gate) — see ``CONTEXT.md``.

Deliberately **out of scope** here (later ``qs-lve`` tickets): the live
market-data feed that supplies marks (``qs-lve.10``), startup reconciliation
(``qs-lve.3``), the real-time risk gate (``qs-lve.4``). ``paper`` stays the
default so the daily / papertrack paths are byte-identical until an operator
explicitly arms a real venue.
"""

from __future__ import annotations

from typing import Literal

from loguru import logger

from quant.broker.alpaca import AlpacaBroker
from quant.broker.base import BaseBroker
from quant.broker.ccxt_broker import CCXTBroker
from quant.broker.paper import PaperBroker
from quant.broker.paper_options import PaperOptionsBroker
from quant.config import Settings
from quant.config import settings as _settings
from quant.core.types import Position
from quant.execution.router import BrokerRouter

VenueMode = Literal["paper", "sandbox", "live"]

# Markets that have a live venue adapter today. Crypto default venue = okx
# (CLAUDE.md); us.stock → Alpaca. Everything else is paper-only until an adapter
# exists (cn.stock / onchain.eth have none).
_CRYPTO_MARKETS: tuple[str, ...] = ("crypto.spot", "crypto.perp")
_ALPACA_MARKETS: tuple[str, ...] = ("us.stock",)
# Markets whose paper venue is NOT the generic cash PaperBroker. `crypto.option` needs a
# margined, expiring, two-sided-quote venue (qs-cob3) — PaperBroker would silently model a
# written option as free negative exposure that never expires.
_OPTION_MARKETS: tuple[str, ...] = ("crypto.option",)

# One representative market per live adapter (qs-nl2f, `quant kill`'s router): CCXTBroker
# already supports both crypto.spot AND crypto.perp from a single instance, so resolving
# "crypto.spot" is enough to cover both — resolving "crypto.perp" too would just build a
# SECOND, redundant CCXTBroker.
_KILL_MARKETS: tuple[str, ...] = ("crypto.spot", "us.stock")

# Venues the kill CLI can never reach because they don't run inside this process's
# BrokerRouter at all: the Nautilus TradingNode shell (`execution/ib_node.py`, IBKR real-
# money path) is a separate execution engine with its own message bus (qs-p8js Q2 finding
# — kill and submit already share one path *within* a shell; TradingNode is a second shell
# entirely). `quant kill` must report this rather than silently pretending coverage.
UNCOVERED_KILL_VENUES: tuple[str, ...] = (
    "ib (Nautilus TradingNode — separate process/message-bus, not reachable from "
    "BrokerRouter; see execution/ib_node.py)",
)


class LiveBrokerConfigError(RuntimeError):
    """``venue_mode`` is ``sandbox``/``live`` but the broker config is missing or
    inconsistent (no keys, or an endpoint that contradicts the requested mode)."""


def venue_mode(settings: Settings | None = None) -> VenueMode:
    """The configured venue mode (default ``paper``)."""
    return (settings or _settings()).venue_mode


def resolve_brokers(
    market: str,
    *,
    mode: VenueMode | None = None,
    initial_cash: float = 100_000.0,
    slippage_bps: float = 2.0,
    positions: list[Position] | None = None,
    settings: Settings | None = None,
) -> list[BaseBroker]:
    """Resolve ``market`` + ``venue_mode`` into the broker(s) behind a router.

    ``paper`` → in-memory ``PaperBroker`` (no venue, no keys), except ``crypto.option``,
    which gets the margined :class:`~quant.broker.paper_options.PaperOptionsBroker`
    (``slippage_bps`` is ignored there — an option's cost is the bid/ask it crosses, not a
    bps haircut on a mid). No live/sandbox options venue exists yet, so those modes still
    raise for ``crypto.option``. ``sandbox`` /
    ``live`` → the real adapter for ``market`` (CCXT testnet/live for crypto,
    Alpaca paper/live for us.stock). Missing keys or a mode/endpoint mismatch
    raise :class:`LiveBrokerConfigError` — the switch never *silently* connects
    to a real venue.

    ``positions`` (qs-e1nu.8) seeds a **simulated** venue from a caller's persisted
    snapshot (``TradeDB.load_account``): a paper broker is an in-memory dict that dies
    with the process, so "what this venue holds" can only come from local state. It is a
    hard reject for ``sandbox``/``live`` rather than a no-op — there the venue's own
    positions ARE the truth, seeding it with local state would fabricate exactly the
    agreement ``boot_reconcile`` exists to test for, and a silently-ignored argument is
    how that becomes a surprise. Kept here rather than at the call site so venue
    construction stays single-sourced: the factory is the thing that knows which venues
    are simulated.
    """
    cfg = settings or _settings()
    m: VenueMode = mode or cfg.venue_mode

    if m == "paper":
        if market in _OPTION_MARKETS:
            return [
                PaperOptionsBroker(initial_cash=initial_cash, market=market, positions=positions)
            ]
        return [
            PaperBroker(initial_cash=initial_cash, slippage_bps=slippage_bps, positions=positions)
        ]

    if positions is not None:
        raise LiveBrokerConfigError(
            f"venue_mode={m!r}: refusing to seed a real venue with {len(positions)} locally "
            f"persisted position(s) — a live/sandbox venue's own positions are the truth, and "
            f"boot_reconcile diffs local state AGAINST them"
        )

    # live real-money path: enforce the qs-lve.6 arming guardrails (explicit live_armed
    # + a recorded sandbox smoke) BEFORE any real broker is constructed. sandbox (venue
    # testnet, no real money) is key-gated below but needs no arming. Lazy import keeps
    # the live_arming → broker_factory dependency one-directional.
    if m == "live":
        from quant.execution.live_arming import require_live_armed

        require_live_armed(market, settings=cfg)

    if market in _CRYPTO_MARKETS:
        return [_ccxt_broker(cfg, sandbox=(m == "sandbox"))]
    if market in _ALPACA_MARKETS:
        return [_alpaca_broker(cfg, mode=m)]

    raise LiveBrokerConfigError(
        f"venue_mode={m!r}: no live broker adapter for market {market!r} "
        f"(live adapters exist only for {_CRYPTO_MARKETS + _ALPACA_MARKETS}; "
        f"use venue_mode='paper' for this market)"
    )


def build_broker_router(
    market: str,
    *,
    mode: VenueMode | None = None,
    initial_cash: float = 100_000.0,
    slippage_bps: float = 2.0,
    settings: Settings | None = None,
) -> BrokerRouter:
    """Convenience: :func:`resolve_brokers` wrapped in a ``BrokerRouter``."""
    return BrokerRouter(
        resolve_brokers(
            market,
            mode=mode,
            initial_cash=initial_cash,
            slippage_bps=slippage_bps,
            settings=settings,
        )
    )


def build_kill_router(
    *,
    mode: VenueMode | None = None,
    settings: Settings | None = None,
) -> BrokerRouter:
    """Build the ``BrokerRouter`` behind ``quant kill`` (qs-nl2f): every broker this
    process can reach, resolved fresh from config — never the in-flight one a live
    engine happens to be holding, since a kill must work from an *independent*
    process (qs-p8js Q2: a stuck scheduler must not be able to make itself
    uncancellable).

    ``paper`` mode collapses to a single ``PaperBroker`` — it already supports every
    paper market from one instance (see :data:`_KILL_MARKETS`'s comment), and since
    it is in-memory only, a fresh instance in a new process starts with nothing to
    kill anyway (documented on ``PaperBroker.open_orders``). ``sandbox``/``live``
    build one adapter per live venue (CCXT for crypto, Alpaca for us.stock) via the
    same key-gated :func:`resolve_brokers` path everything else uses — a kill never
    gets a laxer credential check than a normal order.
    """
    cfg = settings or _settings()
    m: VenueMode = mode or cfg.venue_mode
    if m == "paper":
        return BrokerRouter(resolve_brokers("us.stock", mode=m, settings=cfg))
    brokers: list[BaseBroker] = []
    for market in _KILL_MARKETS:
        brokers.extend(resolve_brokers(market, mode=m, settings=cfg))
    return BrokerRouter(brokers)


def _ccxt_broker(cfg: Settings, *, sandbox: bool) -> CCXTBroker:
    if not (cfg.okx_api_key and cfg.okx_api_secret):
        logger.error(
            "venue_mode: OKX_API_KEY/OKX_API_SECRET not set — refusing to build a {} CCXT broker",
            "sandbox" if sandbox else "live",
        )
        raise LiveBrokerConfigError(
            "OKX API credentials not set (okx_api_key / okx_api_secret) — cannot arm a "
            "sandbox/live crypto venue"
        )
    return CCXTBroker(
        exchange="okx",
        api_key=cfg.okx_api_key,
        api_secret=cfg.okx_api_secret,
        passphrase=cfg.okx_passphrase or None,
        sandbox=sandbox,
    )


def _alpaca_broker(cfg: Settings, *, mode: VenueMode) -> AlpacaBroker:
    if not (cfg.alpaca_api_key and cfg.alpaca_api_secret):
        logger.error(
            "venue_mode: ALPACA_API_KEY/ALPACA_API_SECRET not set — refusing to build a "
            "{} Alpaca broker",
            mode,
        )
        raise LiveBrokerConfigError(
            "Alpaca API credentials not set (alpaca_api_key / alpaca_api_secret) — cannot "
            "arm a sandbox/live equity venue"
        )
    # Alpaca derives paper-vs-live from the base URL. Require the endpoint to match
    # the requested mode so 'live' can never silently route to paper (or vice versa).
    is_paper_url = "paper" in cfg.alpaca_base_url
    if mode == "live" and is_paper_url:
        raise LiveBrokerConfigError(
            "venue_mode='live' but ALPACA_BASE_URL points at paper trading "
            f"({cfg.alpaca_base_url!r}) — set a live endpoint to arm live"
        )
    if mode == "sandbox" and not is_paper_url:
        raise LiveBrokerConfigError(
            "venue_mode='sandbox' but ALPACA_BASE_URL is not a paper endpoint "
            f"({cfg.alpaca_base_url!r})"
        )
    return AlpacaBroker()
