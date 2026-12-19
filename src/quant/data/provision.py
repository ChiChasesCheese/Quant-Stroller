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
import requests

from quant.config import load_yaml, redact_exception_chain, settings
from quant.core.symbols import Symbol

if TYPE_CHECKING:
    from quant.data.base import DataSource

#: HTTP statuses that mean "your credential, not your request": the key is absent,
#: expired, revoked, or not entitled to the route.
_AUTH_STATUSES = frozenset({401, 403})


class BaselineAuthError(RuntimeError):
    """The vendor rejected the credential while filling the baseline cache.

    Split out from every other provisioning failure because the correct *response*
    differs, and only a type can carry that distinction across the call stack. A rejected
    key is an environment problem — the cache simply cannot be filled, exactly as when no
    key is configured at all — so the ``baseline_data`` gate turns it into a skip
    (qs-wm55). A malformed payload or an unreachable host is a *data* problem and must
    keep failing loudly: an exception class that meant "anything went wrong" would let a
    corrupt baseline be skipped away in silence, which is worse than the ERROR it replaced.
    """

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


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
        try:
            load_bars(
                Symbol(market="us", kind="stock", code=str(entry["code"])),
                start,
                end,
                source=source,
                store=store,
            )
        except requests.RequestException as exc:
            # Redact in place and re-raise bare: mutating ``args`` changes what ``str(exc)``
            # prints while ``raise`` keeps the original traceback, so a non-auth failure
            # still shows every frame that produced it. Belt-and-braces — the EODHD adapter
            # already redacts its own raise site — because this is the seam EVERY vendor
            # reaches the baseline through, including ones added later (qs-wm55).
            #
            # Base class, and the whole ``__cause__``/``__context__`` chain: a transport
            # failure carries the URL inside an *exception object* (``ConnectionError`` ->
            # ``MaxRetryError``) which hangs off ``__context__``, so rewriting only this
            # exception's ``args`` left the key printing one hop down (qs-e1nu.18 N1). That
            # path leaks a LIVE key, not the dead one that motivated the ticket.
            redact_exception_chain(exc)
            # ``RequestException.response`` defaults to None, so a transport failure falls
            # through to the bare re-raise below — only a real HTTP status can be auth.
            status = getattr(exc.response, "status_code", None)
            if status in _AUTH_STATUSES:
                raise BaselineAuthError(
                    f"the vendor rejected the credential (HTTP {status}) while provisioning "
                    "the bars baseline — the key is missing, expired or unentitled; rotate "
                    "EODHD_API_KEY",
                    status=status,
                ) from exc
            raise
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


def baseline_ohlcv_panels(
    *, provision: bool = True, fields: tuple[str, ...] = ("open", "high", "low", "close", "volume")
) -> dict[str, pd.DataFrame]:
    """OHLCV panels for the baseline basket — multi-field version of :func:`baseline_close_panel` (qs-q3dn).

    The close-only entry point cannot cover nine research scripts: they need open/high/low/volume
    to compute intraday range, microstructure and liquidity filters. Without this entry point
    those nine scripts would each hand-copy the disk-read loop again — and "hand-copied disk-read
    loops" is exactly what this ticket exists to eliminate; adding an entry point that does not
    cover them would leave the debt in place.

    All fields share one (date x code) grid, so elementwise operations such as ``high - low``
    align directly.
    """
    from quant.data.storage.csv_store import CsvBarStore

    root = ensure_remote_baseline() if provision else resolve_baseline_root()
    store = CsvBarStore(root=root)
    cols: dict[str, dict[str, pd.Series]] = {f: {} for f in fields}
    for entry in baseline_universe():
        code = str(entry["code"])
        df = store.read_bars(Symbol(market="us", kind="stock", code=code), "1d")
        if df.empty:
            continue
        indexed = df.set_index("ts")
        for f in fields:
            if f in indexed.columns:
                cols[f][code] = indexed[f]
    if not any(cols[f] for f in fields):
        raise RuntimeError(
            f"bars baseline at {root} is empty — run quant.data.provision."
            "ensure_remote_baseline() (needs EODHD_API_KEY) or point QUANT_DATA_CACHE at a "
            "populated cache"
        )
    grid = pd.DataFrame(cols["close"]).sort_index().index if cols.get("close") else None
    out = {f: pd.DataFrame(cols[f]).sort_index() for f in fields}
    if grid is not None:
        out = {f: df.reindex(index=grid) for f, df in out.items()}
    return out
