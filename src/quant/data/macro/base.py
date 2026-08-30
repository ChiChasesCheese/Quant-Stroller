"""MacroSource abstract base + the long-format record contract.

A macro record is keyed by ``(series_id, date)`` and carries a single ``value``.
``series_id`` is the *canonical* id from :mod:`quant.data.macro.catalog`
(``UST10Y``, ``VIX``, ...), not a vendor symbol — adapters translate."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime

import pandas as pd

MACRO_COLS = ["series_id", "date", "value"]


def empty_series() -> pd.DataFrame:
    return pd.DataFrame(columns=MACRO_COLS)


class MacroAccessError(RuntimeError):
    """A macro endpoint exists but the current data plan is not entitled to it.

    Raised by the paved-but-dormant indicator source (GDP / unemployment /
    economic-calendar) so that flipping the plan on later is a one-line change,
    not a new integration."""


class StaleFeedError(RuntimeError):
    """A vendor feed answered normally but its newest observation is years old.

    The distinction this type carries is that a **200 is not a liveness proof**. CBOE's
    ``totalpc.csv`` returns HTTP 200 with a well-formed 3k-row history whose last row is
    2019-10-04; a status-only health check files that under "reachable" and the series keeps
    being served as if it were current. Nothing else in the stack can catch it either — the
    frame is schema-valid, monotonic and NaN-free, so ``audit_bars``-style structural checks
    pass, and a caller asking for 2015->today simply receives less than it asked for.

    Raised only when the request would be **silently truncated**: the caller's window extends
    past the feed's last observation. A window that sits entirely inside the frozen span is
    asking for history the archive genuinely has, and is answered normally — a gate that also
    sealed off a complete 2006-2019 archive would be trading one wrong answer for another.

    Deliberately an exception rather than a logged warning, matching
    :class:`~quant.data.sources.raw_src.RawUnavailableError`: a warning in a nightly
    ``macro-ingest`` log is exactly the channel that already failed to notice seven years.
    """

    def __init__(self, message: str, *, last_observation: str | None = None) -> None:
        super().__init__(message)
        self.last_observation = last_observation


def require_fresh_feed(
    *,
    source: str,
    last: pd.Timestamp,
    requested_end: datetime,
    max_stale_days: int,
    remedy: str,
) -> None:
    """Refuse to serve a feed that stops before the window the caller asked for.

    ``max_stale_days`` is the grace a live-but-lagging publisher legitimately needs (a weekend,
    a holiday, a vendor's own posting delay). Past it, a request reaching beyond ``last`` is the
    silent-truncation case :class:`StaleFeedError` documents.
    """
    end = pd.Timestamp(requested_end)
    end = end.tz_localize("UTC") if end.tzinfo is None else end.tz_convert("UTC")
    if end <= last:
        return  # the whole window is inside what the archive really holds
    age_days = (pd.Timestamp.now(tz="UTC") - last).days
    if age_days <= max_stale_days:
        return
    raise StaleFeedError(
        f"{source}: feed answered but its last observation is {last:%Y-%m-%d} "
        f"({age_days}d old, limit {max_stale_days}d) while the request runs to "
        f"{end:%Y-%m-%d} — the answer would be silently truncated. {remedy}",
        last_observation=f"{last:%Y-%m-%d}",
    )


class MacroSource(ABC):
    """Vendor-agnostic macro time-series interface.

    ``fetch`` returns a long-format DataFrame with columns :data:`MACRO_COLS`,
    one row per ``(series_id, date)``, ``date`` tz-aware UTC and sorted ascending.
    Unknown / unsupported series are silently skipped (not an error) so a
    composite source can fill the gap from a fallback."""

    name: str = "base"

    @abstractmethod
    def fetch(
        self,
        series_ids: list[str],
        start: datetime,
        end: datetime,
    ) -> pd.DataFrame:
        """Long-format macro records (columns = :data:`MACRO_COLS`) in [start, end]."""
