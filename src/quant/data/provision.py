"""Bars-baseline provisioning — the remote vendor is the ONLY source of research bars.

Until 2026-07-11 the repo committed a daily us.stock baseline under ``market_data/``;
that snapshot could drift and pollute (the MO and RTX spinoff incidents) and is now
retired. The baseline lives in a **gitignored local cache** (``QUANT_DATA_CACHE``,
default ``<repo>/.baseline_cache``) that :func:`ensure_remote_baseline` fills
incrementally from ``EODHDEODSource`` (key from ``EODHD_API_KEY``) over the universe
manifest ``config/baseline_universe.yaml`` — the basket definition lives in config,
not in data files. ``market_data/`` still holds the *non-bars* committed layers
(macro / reference / sentiment), which this module does not touch.

Reading a populated cache needs no key (CI restores it from actions/cache; a laptop
inherits it from the last provisioning run); only *filling* it does. Repeated runs
are cheap: provisioning goes through the cache-first
:func:`quant.data.ingest.load_bars`, so an already-covered window fetches nothing.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from quant.config import load_yaml, settings
from quant.core.symbols import Symbol

if TYPE_CHECKING:
    from quant.data.base import DataSource

logger = logging.getLogger(__name__)


def resolve_baseline_root() -> Path:
    """The bars-baseline root every consumer should read: the local vendor cache."""
    return Path(settings().quant_data_cache)


def baseline_universe() -> list[dict[str, Any]]:
    """The frozen baseline basket: ``[{code, start}, ...]`` from
    ``config/baseline_universe.yaml`` (real listing dates preserved)."""
    doc = load_yaml("baseline_universe")
    return list(doc["universe"])


def weekly_snap(now: datetime) -> datetime:
    """The most recent Monday 00:00 UTC — the default provisioning horizon.

    Pinning ``end`` to a week boundary (instead of ``now``) makes every re-run within
    the same week a pure cache-envelope hit: zero vendor requests. Combined with a CI
    cache on the baseline root, vendor traffic is at most one small fetch per name per
    week — the deliberate bandwidth/time bypass for CI."""
    monday = now - timedelta(days=now.weekday())
    return monday.replace(hour=0, minute=0, second=0, microsecond=0)


def ensure_remote_baseline(
    root: Path | str | None = None,
    *,
    universe: list[dict[str, Any]] | None = None,
    end: datetime | None = None,
    source: DataSource | None = None,
    max_workers: int = 8,
) -> list[str]:
    """Fill ``root`` (default: the resolved cache) from the remote source, incrementally.

    Fans names out over a thread pool (``max_workers``, default 8) through the
    cache-first :func:`~quant.data.ingest.load_bars` (head/tail gaps only — a covered
    window fetches nothing). Each name is an independent HTTP fetch writing its own
    per-symbol CsvBarStore file, so concurrency is safe and turns a ~1200-name cold
    provision from ~20 min (serial) into a few minutes. ``max_workers=1`` forces the
    serial path. ``source=None`` builds an ``EODHDEODSource`` (``adjusted=True`` — the
    research contract is adjusted total-return close) and fails fast, naming
    ``EODHD_API_KEY``, when the vendor key is missing.

    Per-name **fault tolerance** (essential at S&P 500 PIT scale, ~1200 names of which
    ~730 are delisted): a name that raises — transient network/rate error, a delisted
    ticker whose symbol EODHD can't resolve — is logged and skipped, not fatal. A 404
    is already an empty (non-error) fetch in the source. Returns the list of codes that
    could not be provisioned this run; they self-heal on the next run (still not in the
    cache, so re-attempted). An empty list means every name is covered."""
    from concurrent.futures import ThreadPoolExecutor

    from quant.data.ingest import load_bars
    from quant.data.storage.csv_store import CsvBarStore

    if source is None:
        if not settings().eodhd_api_key:
            raise RuntimeError(
                "provisioning the bars baseline requires EODHD_API_KEY (the remote "
                "source of truth); set it in the environment or .env"
            )
        from quant.data.sources.eodhd_eod_src import EODHDEODSource

        source = EODHDEODSource(adjusted=True)
    root = resolve_baseline_root() if root is None else Path(root)
    universe = baseline_universe() if universe is None else universe
    end = end or weekly_snap(datetime.now(tz=UTC))
    store = CsvBarStore(root=root)

    def _one(entry: dict[str, Any]) -> str | None:
        code = str(entry["code"])
        start = datetime.fromisoformat(str(entry["start"])).replace(tzinfo=UTC)
        try:
            load_bars(
                Symbol(market="us", kind="stock", code=code),
                start,
                end,
                source=source,
                store=store,
            )
            return None
        except Exception as exc:
            # broad by design: one bad name (transient error, unresolvable delisted
            # ticker) must not abort provisioning the other ~1200
            logger.warning("baseline provision skipped %s: %s", code, exc)
            return code

    if max_workers <= 1:
        results = [_one(e) for e in universe]
    else:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            results = list(pool.map(_one, universe))
    failed = [c for c in results if c is not None]
    if failed:
        logger.warning("baseline provision: %d/%d names failed", len(failed), len(universe))
    return failed
