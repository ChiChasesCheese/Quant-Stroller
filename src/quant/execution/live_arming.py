"""live_arming — the fail-closed guardrail between a configured venue and real money.

``broker_factory`` (qs-lve.2) already key-gates ``venue_mode="live"``: a missing key
raises :class:`LiveBrokerConfigError`. But a key + ``venue_mode="live"`` alone must
NOT be enough to send real orders — that is one config typo away from an accident.
This module (qs-lve.6) is the SAFETY SIDE: two independent preconditions the operator
must satisfy, on top of the key gate, before ``live`` is allowed to build a real broker.

The SEC 15c3-5 "market access" discipline (ADR-0008): correctness before features, and
**fail-closed** — every ambiguous or missing precondition is a hard reject, never a
silent downgrade to paper.

Two guardrails, both enforced only for ``venue_mode="live"`` (``sandbox`` = venue
testnet, no real money, so it needs keys but not arming):

1. **Explicit arming** — ``Settings.live_armed`` must be ``True``. ``venue_mode="live"``
   set alone (the common misconfig) is rejected: arming is a second, independent switch.
2. **Sandbox-smoke attestation** — a prior successful sandbox round-trip must have been
   recorded for the venue (:func:`record_sandbox_smoke`, written by an operator smoke
   command). Going live with a venue that has never round-tripped in sandbox is rejected.

The attestation is a small JSON file under ``Settings.live_arming_dir`` — presence +
matching venue is the check. This module owns the *guardrail*; the actual sandbox
round-trip that legitimately produces an attestation is boot-reconcile territory
(qs-lve.3) and is deliberately out of scope here.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from loguru import logger

from quant.config import Settings
from quant.config import settings as _settings
from quant.execution.broker_factory import LiveBrokerConfigError

# The venue label a market arms against — the same grouping broker_factory routes on.
# A market with no live adapter never reaches the live-arming path (broker_factory
# rejects it first), so only the armable venues need a label here.
_VENUE_FOR_MARKET: dict[str, str] = {
    "crypto.spot": "okx",
    "crypto.perp": "okx",
    "us.stock": "alpaca",
}

# Venues that can be armed directly, without going through a market. The market->venue map
# above is single-valued, which stopped being sufficient once two live venues served the same
# market (IBKR and Alpaca both trade us.stock, qs-lve.19). A node-level integration picks its
# venue directly rather than inferring one from a market, so it arms by venue.
_ARMABLE_VENUES: frozenset[str] = frozenset({"okx", "alpaca", "ib"})


class LiveArmingError(LiveBrokerConfigError):
    """``venue_mode="live"`` but a live-arming precondition is unmet (not armed, or no
    recorded sandbox smoke). A subclass of :class:`LiveBrokerConfigError` so existing
    ``broker_factory`` callers that catch the base type keep working."""


def venue_for_market(market: str) -> str:
    """The venue label ``market`` arms against (raises for a market with no live venue)."""
    try:
        return _VENUE_FOR_MARKET[market]
    except KeyError:
        raise LiveArmingError(
            f"market {market!r} has no live venue to arm "
            f"(armable venues: {sorted(_VENUE_FOR_MARKET)})"
        ) from None


def _require_armable_venue(venue: str) -> str:
    if venue not in _ARMABLE_VENUES:
        raise LiveArmingError(f"venue {venue!r} is not armable (known: {sorted(_ARMABLE_VENUES)})")
    return venue


def _attestation_path(cfg: Settings, venue: str) -> Path:
    return Path(cfg.live_arming_dir) / f"{venue}.smoke.json"


def record_sandbox_smoke(
    market: str,
    *,
    settings: Settings | None = None,
    when: datetime | None = None,
    detail: str = "",
) -> Path:
    """Attest that ``market``'s venue round-tripped once in sandbox — the precondition
    :func:`require_live_armed` checks. Written by an operator smoke command AFTER a real
    sandbox round-trip; this function only records the fact. ``when`` is injectable for
    deterministic tests. Returns the attestation path."""
    return record_sandbox_smoke_venue(
        venue_for_market(market), settings=settings, when=when, detail=detail
    )


def record_sandbox_smoke_venue(
    venue: str,
    *,
    settings: Settings | None = None,
    when: datetime | None = None,
    detail: str = "",
) -> Path:
    """Attest a sandbox round-trip for ``venue`` directly.

    The venue form exists because a market no longer identifies a venue uniquely: IBKR and
    Alpaca both trade ``us.stock``. Attestations stay per-VENUE either way, so one venue's
    smoke never arms another."""
    cfg = settings or _settings()
    _require_armable_venue(venue)
    path = _attestation_path(cfg, venue)
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = (when or datetime.now(UTC)).astimezone(UTC).isoformat()
    path.write_text(
        json.dumps({"venue": venue, "recorded_at": stamp, "detail": detail}, indent=2) + "\n"
    )
    logger.info("live-arming: recorded sandbox smoke for {} at {}", venue, stamp)
    return path


def has_sandbox_smoke(market: str, *, settings: Settings | None = None) -> bool:
    """Whether a sandbox-smoke attestation exists for ``market``'s venue."""
    return has_sandbox_smoke_venue(venue_for_market(market), settings=settings)


def has_sandbox_smoke_venue(venue: str, *, settings: Settings | None = None) -> bool:
    """Whether a sandbox-smoke attestation exists for ``venue``."""
    cfg = settings or _settings()
    path = _attestation_path(cfg, venue)
    if not path.is_file():
        return False
    try:
        return bool(json.loads(path.read_text()).get("venue") == venue)
    except (json.JSONDecodeError, OSError):
        return False


def require_live_armed(market: str, *, settings: Settings | None = None) -> None:
    """Enforce the two live-arming guardrails for ``market``; raise :class:`LiveArmingError`
    on the first unmet precondition. Called by ``broker_factory.resolve_brokers`` only for
    ``venue_mode="live"``. Fail-closed: no silent downgrade — an unmet precondition stops
    the live path, it does not fall back to paper."""
    require_live_armed_venue(venue_for_market(market), settings=settings, label=market)


def require_live_armed_venue(
    venue: str, *, settings: Settings | None = None, label: str | None = None
) -> None:
    """Enforce the same two guardrails for a venue chosen directly (qs-lve.19).

    :func:`require_live_armed` delegates here, so there is exactly ONE gate to real money --
    a second implementation for a new venue would be an unguarded door that looks identical
    to the guarded one. ``label`` only shapes the message (a market name reads better than a
    venue when the caller had one)."""
    cfg = settings or _settings()
    _require_armable_venue(venue)
    market = label or venue

    if not cfg.live_armed:
        logger.error(
            "live-arming: venue_mode='live' for {} but live_armed is False — refusing to "
            "arm real money (set live_armed=True to independently arm)",
            venue,
        )
        raise LiveArmingError(
            f"venue_mode='live' for {market!r} but Settings.live_armed is False — arming "
            "is a second, independent switch; venue_mode alone never trades real money"
        )

    if not has_sandbox_smoke_venue(venue, settings=cfg):
        logger.error(
            "live-arming: venue_mode='live' + armed for {} but no recorded sandbox smoke — "
            "refusing to go live on a venue that never round-tripped in sandbox",
            venue,
        )
        raise LiveArmingError(
            f"venue_mode='live' for {market!r} but no sandbox-smoke attestation for venue "
            f"{venue!r} (run a sandbox smoke and record_sandbox_smoke() first)"
        )

    logger.warning("live-arming: {} ARMED for LIVE real-money trading", venue)
