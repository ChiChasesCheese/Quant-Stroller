"""Explicit order lifecycle + in-flight confirmation barrier.

In-flight = ``OrderStatus.SUBMITTED`` (message sent, venue ack not yet applied).
Cancel/modify while in-flight raise :class:`InFlightBarrierError` — never defer
to a venue error. Venue-acked resting orders use ``OrderStatus.OPEN``.
"""

from __future__ import annotations

from quant.core.types import OrderStatus

IN_FLIGHT: frozenset[OrderStatus] = frozenset({OrderStatus.SUBMITTED})

MUTABLE: frozenset[OrderStatus] = frozenset(
    {OrderStatus.PENDING, OrderStatus.OPEN, OrderStatus.PARTIAL}
)

TERMINAL: frozenset[OrderStatus] = frozenset(
    {OrderStatus.FILLED, OrderStatus.CANCELED, OrderStatus.REJECTED, OrderStatus.EXPIRED}
)

_ALLOWED: dict[OrderStatus, frozenset[OrderStatus]] = {
    OrderStatus.PENDING: frozenset(
        {OrderStatus.SUBMITTED, OrderStatus.REJECTED, OrderStatus.CANCELED, OrderStatus.FILLED}
    ),
    OrderStatus.SUBMITTED: frozenset(
        {
            OrderStatus.OPEN,
            OrderStatus.PARTIAL,
            OrderStatus.FILLED,
            OrderStatus.REJECTED,
            OrderStatus.EXPIRED,  # e.g. the underlying contract settles before venue ack
        }
    ),
    OrderStatus.OPEN: frozenset(
        {OrderStatus.PARTIAL, OrderStatus.FILLED, OrderStatus.CANCELED, OrderStatus.EXPIRED}
    ),
    OrderStatus.PARTIAL: frozenset(
        {OrderStatus.PARTIAL, OrderStatus.FILLED, OrderStatus.CANCELED, OrderStatus.EXPIRED}
    ),
    OrderStatus.FILLED: frozenset(),
    OrderStatus.CANCELED: frozenset(),
    OrderStatus.REJECTED: frozenset(),
    OrderStatus.EXPIRED: frozenset(),
}


class InFlightBarrierError(RuntimeError):
    """Cancel/modify rejected because the order is still awaiting venue ack."""


class IllegalOrderTransitionError(ValueError):
    """Requested status change is not allowed by the order state machine."""


def is_in_flight(status: OrderStatus) -> bool:
    return status in IN_FLIGHT


def ensure_mutable(status: OrderStatus, *, action: str) -> None:
    """Raise :class:`InFlightBarrierError` if *status* is still awaiting ack."""
    if is_in_flight(status):
        raise InFlightBarrierError(
            f"cannot {action} in-flight order (status={status.value}); wait for venue ack"
        )
    if status in TERMINAL:
        raise IllegalOrderTransitionError(f"cannot {action} terminal order (status={status.value})")
    if status not in MUTABLE:
        raise IllegalOrderTransitionError(f"cannot {action} order in status={status.value}")


def transition(current: OrderStatus, new: OrderStatus) -> OrderStatus:
    """Validate and return *new* if ``current → new`` is a legal transition."""
    allowed = _ALLOWED.get(current, frozenset())
    if new not in allowed:
        raise IllegalOrderTransitionError(f"illegal transition {current.value} → {new.value}")
    return new


def _reachable(start: OrderStatus) -> frozenset[OrderStatus]:
    """Every status the lifecycle can still legally arrive at from *start*."""
    seen: set[OrderStatus] = set()
    frontier: list[OrderStatus] = [start]
    while frontier:
        for nxt in _ALLOWED.get(frontier.pop(), frozenset()):
            if nxt not in seen:
                seen.add(nxt)
                frontier.append(nxt)
    return frozenset(seen)


def advance(current: OrderStatus, reported: OrderStatus) -> OrderStatus:
    """Clamp a venue-REPORTED status onto the lifecycle graph: advance, or stay put.

    Venue adapters do not get a clean single-hop stream. A synchronous submit response
    describes the order *after* the venue already collapsed ``submitted → open → filled``
    into one message, and a reconnect replays old messages after newer ones. So this is
    not :func:`transition` wrapped in ``try``/``except``:

    * anything REACHABLE from ``current`` is accepted — the intermediate hops really
      happened, we just never saw them (``PENDING → OPEN`` is the common case: we sent
      the message and the venue acked in one round trip);
    * anything else is a regression or a stale replay, and is IGNORED — ``current``
      comes back unchanged rather than raising, because a venue message we cannot
      explain must not take the process down mid-submit.

    Legality of each individual hop still comes from :func:`transition`; this only
    decides what to do when the state machine says no. A repeat of the current status
    is a no-op by construction (a status is not reachable from itself unless the graph
    says so, and the fallback returns ``current`` either way).
    """
    try:
        return transition(current, reported)
    except IllegalOrderTransitionError:
        return reported if reported in _reachable(current) else current
