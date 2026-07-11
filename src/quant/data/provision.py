"""Baseline provisioning seam — committed snapshot vs the remote source of truth.

The repo historically commits a daily us.stock baseline under ``market_data/`` and
lets tests / CLI / web reports read it offline. That snapshot can drift and pollute
(the MO spinoff incident) and the 2026-07-11 direction is to make the remote vendor
the ONLY source of research data, keeping nothing data-bearing in git. This module
is the switch that makes the migration a config change instead of a code change:

- ``QUANT_DATA_MODE=committed`` (default): everything resolves to the committed
  ``market_data/`` root — byte-identical to the historical behavior.
- ``QUANT_DATA_MODE=remote``: the baseline root becomes a **gitignored local
  cache** (``QUANT_DATA_CACHE``, default ``<repo>/.baseline_cache``) that
  :func:`ensure_remote_baseline` fills incrementally from ``EODHDEODSource``
  (key from ``EODHD_API_KEY``) over the frozen universe manifest
  ``config/baseline_universe.yaml`` — the basket definition now lives in config,
  not in the data files themselves.

``load_us_stock_panels`` (CLI / web / dashboard) resolves its default root through
:func:`resolve_baseline_root`, so flipping the env var migrates the whole stack at
once. Repeated runs are cheap: provisioning goes through the cache-first
:func:`quant.data.ingest.load_bars`, so an already-covered window fetches nothing.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from quant.config import PROJECT_ROOT, load_yaml, settings
from quant.core.symbols import Symbol

if TYPE_CHECKING:
    from quant.data.base import DataSource

_MODES = ("committed", "remote")


def resolve_baseline_root() -> Path:
    """The data root every baseline consumer should read, per ``QUANT_DATA_MODE``.

    ``committed`` -> the committed ``market_data/``; ``remote`` -> the gitignored
    cache root (requires ``EODHD_API_KEY`` — fail fast and name the missing env var
    rather than silently serving stale data)."""
    cfg = settings()
    mode = cfg.quant_data_mode
    if mode not in _MODES:
        raise ValueError(f"QUANT_DATA_MODE must be one of {_MODES}, got {mode!r}")
    if mode == "committed":
        return PROJECT_ROOT / "market_data"
    if not cfg.eodhd_api_key:
        raise RuntimeError(
            "QUANT_DATA_MODE=remote requires EODHD_API_KEY (the remote source of "
            "truth); set it in the environment or .env"
        )
    return Path(cfg.quant_data_cache)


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
    root: Path | str,
    *,
    universe: list[dict[str, Any]] | None = None,
    end: datetime | None = None,
    source: DataSource | None = None,
) -> Path:
    """Fill ``root`` with the baseline universe from the remote source, incrementally.

    Goes name-by-name through the cache-first :func:`~quant.data.ingest.load_bars`
    (head/tail gaps only — a covered window fetches nothing), writing the same
    CsvBarStore layout the committed baseline uses, so every existing reader works
    on the cache unchanged. ``source=None`` builds an ``EODHDEODSource``
    (``adjusted=True`` — the research contract is adjusted total-return close)."""
    from quant.data.ingest import load_bars
    from quant.data.storage.csv_store import CsvBarStore

    if source is None:
        from quant.data.sources.eodhd_eod_src import EODHDEODSource

        source = EODHDEODSource(adjusted=True)
    universe = baseline_universe() if universe is None else universe
    end = end or weekly_snap(datetime.now(tz=UTC))
    store = CsvBarStore(root=root)
    for entry in universe:
        start = datetime.fromisoformat(str(entry["start"])).replace(tzinfo=UTC)
        load_bars(
            Symbol(market="us", kind="stock", code=str(entry["code"])),
            start,
            end,
            source=source,
            store=store,
        )
    return Path(root)
