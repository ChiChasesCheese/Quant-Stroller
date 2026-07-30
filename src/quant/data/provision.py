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

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pandas as pd

from quant.config import load_yaml, settings
from quant.core.symbols import Symbol

if TYPE_CHECKING:
    from quant.data.base import DataSource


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
) -> Path:
    """Fill ``root`` (default: the resolved cache) from the remote source, incrementally.

    Goes name-by-name through the cache-first :func:`~quant.data.ingest.load_bars`
    (head/tail gaps only — a covered window fetches nothing), writing the same
    CsvBarStore layout the retired committed baseline used, so every existing reader
    works on the cache unchanged. ``source=None`` builds an ``EODHDEODSource``
    (``adjusted=True`` — the research contract is adjusted total-return close) and
    fails fast, naming ``EODHD_API_KEY``, when the vendor key is missing."""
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


def baseline_close_panel(*, provision: bool = True) -> pd.DataFrame:
    """The US baseline basket as one ``date x ticker`` adjusted-close panel.

    The single place that reads the bars baseline off disk. It exists because 24 research
    scripts had hand-copied the byte-identical loop

    .. code-block:: python

        bars = CsvBarStore(root="market_data")
        names = sorted(p.name for p in Path("market_data/us/stock").iterdir() if p.is_dir())

    and that root — the committed baseline — was retired on 2026-07-11 in favour of the
    gitignored cache. Twenty-four copies of a path meant twenty-four scripts died with
    ``FileNotFoundError`` the day it moved, on fornax as well as locally, and none of them could
    be run again to reproduce their own ledger rows. A duplicated *constant* is a nuisance; a
    duplicated *data-access loop* is a fleet of scripts that rot together.

    ``provision=False`` skips the vendor top-up and reads whatever the cache already holds —
    for offline / no-key contexts that only need the covered window.
    """
    from quant.data.storage.csv_store import CsvBarStore

    root = ensure_remote_baseline() if provision else resolve_baseline_root()
    store = CsvBarStore(root=root)
    cols: dict[str, pd.Series] = {}
    for entry in baseline_universe():
        code = str(entry["code"])
        df = store.read_bars(Symbol(market="us", kind="stock", code=code), "1d")
        if not df.empty:
            cols[code] = df.set_index("ts")["close"]
    if not cols:
        raise RuntimeError(
            f"bars baseline at {root} is empty — run quant.data.provision."
            "ensure_remote_baseline() (needs EODHD_API_KEY) or point QUANT_DATA_CACHE at a "
            "populated cache"
        )
    return pd.DataFrame(cols).sort_index()
