"""Reconnect policy for a live feed (qs-lve.10) — bounded exponential backoff + jitter.

Bounded on purpose. An unbounded retry loop turns "the venue is gone" into "the process
looks alive forever", which is the failure mode that hides an outage from the operator.
When the ladder is exhausted the feed raises :class:`FeedUnrecoverableError` — loudly — after
having already emitted the disconnect gap into the stream.

Jitter is a fraction of the delay, applied symmetrically, so a fleet of reconnecting
processes does not stampede the venue in lockstep. ``rand`` is injectable, so the
schedule is exactly reproducible in tests (``rand=lambda: 0.5`` = no jitter).
"""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass


class FeedDisconnectedError(RuntimeError):
    """Recoverable transport drop — the feed reconnects with backoff.

    A transport raises this from its session generator to say "the socket died, try
    again"; anything else propagates and kills the stream."""


class FeedUnrecoverableError(RuntimeError):
    """Bounded reconnect budget exhausted. The feed stops; it does not pretend."""


@dataclass(frozen=True, slots=True)
class BackoffPolicy:
    """``delay(n) = clamp(initial * factor**(n-1), max_sec)`` ± ``jitter`` fraction."""

    initial_sec: float = 0.5
    max_sec: float = 30.0
    factor: float = 2.0
    jitter: float = 0.25
    #: ``None`` = retry forever (opt-in). Default is bounded.
    max_attempts: int | None = 5

    def __post_init__(self) -> None:
        if self.initial_sec <= 0:
            raise ValueError("initial_sec must be > 0")
        if self.factor < 1.0:
            raise ValueError("factor must be >= 1.0 (a shrinking backoff is not a backoff)")
        if not 0.0 <= self.jitter < 1.0:
            raise ValueError("jitter must be in [0, 1)")
        if self.max_sec < self.initial_sec:
            raise ValueError("max_sec must be >= initial_sec")
        if self.max_attempts is not None and self.max_attempts < 1:
            raise ValueError("max_attempts must be >= 1 or None")

    def delay(self, attempt: int, *, rand: Callable[[], float] = random.random) -> float:
        """Seconds to wait before reconnect ``attempt`` (1-based)."""
        if attempt < 1:
            raise ValueError("attempt is 1-based")
        base = min(self.initial_sec * self.factor ** (attempt - 1), self.max_sec)
        jittered = base * (1.0 + self.jitter * (2.0 * rand() - 1.0))
        return max(0.0, min(jittered, self.max_sec))

    def exhausted(self, attempt: int) -> bool:
        """True when ``attempt`` is past the bounded budget."""
        return self.max_attempts is not None and attempt > self.max_attempts


__all__ = ["BackoffPolicy", "FeedDisconnectedError", "FeedUnrecoverableError"]
