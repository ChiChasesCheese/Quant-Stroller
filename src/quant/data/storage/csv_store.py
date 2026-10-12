"""CSV bar archive: one append-only file per symbol+timeframe.

Human-inspectable, diff-friendly plain CSV. Historically this was the layout of
the *git-committed* ``market_data/`` baseline; since the 2026-07-11 remote-baseline
migration the default root is the **gitignored vendor cache** resolved by
:func:`quant.data.provision.resolve_baseline_root` (``QUANT_DATA_CACHE``), so bar
data no longer flows into git — pass an explicit ``root`` for anything else.
Implements the :class:`~quant.data.storage.base.BarStore` interface, so
``load_bars`` can use it as a drop-in incremental backend."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pandas as pd

from quant.config import PROJECT_ROOT
from quant.core.symbols import Symbol

_COLS = ["ts", "open", "high", "low", "close", "volume"]


class CsvBarStore:
    """Per-symbol CSV bar archive rooted at a **repo-anchored** directory.

    **A relative ``root`` resolves against ``PROJECT_ROOT``** (qs-z040, mirroring qs-e1nu.31's
    :class:`~quant.data.macro.store.MacroStore`), not against whichever directory the process was
    launched from. This store is the one on the **verdict path** — ``CLAUDE.md`` documents
    ``load_bars(..., store=CsvBarStore())`` as the standard offline-baseline call, and 33 research
    scripts write the relative ``CsvBarStore(root="market_data")``. Under cwd anchoring, running
    any of them from somewhere other than the repo root did not yield "no data": it yielded
    **another archive** (an empty one the fetch leg then fills), which is the failure mode that
    changes every Sharpe while every label stays put. The launch directory is not part of a bar
    archive's address.

    ``PROJECT_ROOT`` is *not* unconditionally cwd-independent, so neither is this anchoring:
    :func:`quant.config._resolve_project_root` falls back to ``Path.cwd()`` when the package is
    **pip-installed** and ``parents[2]`` holds no repo markers. Anchoring removes the footgun in a
    source checkout, which is where every caller in this repo runs.

    ``root=None`` still resolves to the gitignored vendor cache
    (:func:`quant.data.provision.resolve_baseline_root`, ``QUANT_DATA_CACHE``), which is already
    absolute — unchanged.

    Constructing a store **touches no filesystem**: ``write_bars`` / ``record_fetch`` already
    ``mkdir`` their own parents, so the unconditional ``__init__`` mkdir only ever served to let a
    read-only caller — ``audit_bars`` asking whether an archive exists, an off-host probe — leave
    an empty tree in somebody else's directory.
    """

    def __init__(self, root: Path | str | None = None) -> None:
        if root is None:
            from quant.data.provision import resolve_baseline_root

            root = resolve_baseline_root()
        path = Path(root)
        self.root = path if path.is_absolute() else PROJECT_ROOT / path

    def _path(self, symbol: Symbol, timeframe: str) -> Path:
        safe_code = symbol.code.replace("/", "_")
        return self.root / symbol.market / symbol.kind / safe_code / timeframe / "bars.csv"

    def _meta_path(self, symbol: Symbol, timeframe: str) -> Path:
        return self._path(symbol, timeframe).with_name("meta.json")

    def _read_raw(self, path: Path) -> pd.DataFrame:
        # qs-3qyx: pandas' default C-parser float precision ("high") is NOT bit-identical
        # across platforms — the same CSV text (byte-identical, confirmed via sha256) parsed
        # a ~15% of ``open``/``high``/``low`` cells to a different last-bit float64 on an
        # x86_64 Linux box vs an ARM64 Mac (``close`` happened to be unaffected on this
        # fixture, which is why the bug hid for months). Harmless for anything that reads
        # values back through normal arithmetic, but ``panel_fingerprint``
        # (``quant.experiment.replay_decisions``) hashes the raw float64 bytes, so a 1-ULP
        # difference is enough to flip a golden-fixture comparison across machines even when
        # every underlying number is "the same" to any decimal precision anyone would ever
        # print. ``float_precision="round_trip"`` delegates to Python's own correctly-rounded
        # ``float()`` (verified identical bit patterns on both machines for the affected
        # strings) instead of the C engine's fast/lossy parser — deterministic across
        # platforms by construction, not just empirically on the two machines checked here.
        df = pd.read_csv(path, float_precision="round_trip")
        df["ts"] = pd.to_datetime(df["ts"], utc=True)
        return df

    def write_bars(self, symbol: Symbol, timeframe: str, df: pd.DataFrame) -> int:
        if df.empty:
            return 0
        path = self._path(symbol, timeframe)
        path.parent.mkdir(parents=True, exist_ok=True)
        incoming = df[_COLS].copy()
        if path.exists():
            combined = (
                pd.concat([self._read_raw(path), incoming])
                .drop_duplicates(subset=["ts"], keep="last")
                .sort_values("ts")
                .reset_index(drop=True)
            )
        else:
            combined = incoming.sort_values("ts").reset_index(drop=True)
        combined.to_csv(path, index=False)
        return len(incoming)

    def read_bars(
        self,
        symbol: Symbol,
        timeframe: str,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> pd.DataFrame:
        path = self._path(symbol, timeframe)
        if not path.exists():
            return pd.DataFrame(columns=_COLS)
        df = self._read_raw(path)
        if start is not None:
            df = df[df["ts"] >= start]
        if end is not None:
            df = df[df["ts"] <= end]
        df = df[_COLS].sort_values("ts").reset_index(drop=True)
        # Equity CSVs infer int64 volume while DuckDB/ccxt carry float64 (crypto
        # volumes are fractional); float64 is the canonical so a store swap can
        # never change the frame a backtest sees.
        return df.astype({"volume": "float64"})

    def coverage(self, symbol: Symbol, timeframe: str) -> tuple[datetime | None, datetime | None]:
        path = self._path(symbol, timeframe)
        if not path.exists():
            return (None, None)
        df = self._read_raw(path)
        if df.empty:
            return (None, None)
        return (df["ts"].min().to_pydatetime(), df["ts"].max().to_pydatetime())

    def fetched_envelope(
        self, symbol: Symbol, timeframe: str
    ) -> tuple[datetime | None, datetime | None]:
        """The recorded *requested* span; falls back to data coverage if none logged."""
        meta = self._meta_path(symbol, timeframe)
        if not meta.exists():
            return self.coverage(symbol, timeframe)
        rec = json.loads(meta.read_text())
        return (
            datetime.fromisoformat(rec["fetched_start"]),
            datetime.fromisoformat(rec["fetched_end"]),
        )

    def symbols(self) -> list[str]:
        """All symbols with stored bars, as ``market.kind.code`` strings.

        Mirrors ``DuckDBStore.symbols``. Codes are the on-disk directory names, so a
        ``/`` in the original code (crypto pairs) round-trips as ``_`` — the returned
        string still resolves to the same files via :meth:`read_bars`."""
        out: set[str] = set()
        for bars in self.root.glob("*/*/*/*/bars.csv"):
            tf_dir = bars.parent
            code_dir = tf_dir.parent
            out.add(f"{code_dir.parent.parent.name}.{code_dir.parent.name}.{code_dir.name}")
        return sorted(out)

    def record_fetch(self, symbol: Symbol, timeframe: str, start: datetime, end: datetime) -> None:
        """Extend the recorded requested envelope to cover [start, end]."""
        lo, hi = self.fetched_envelope(symbol, timeframe)
        lo = start if lo is None else min(lo, start)
        hi = end if hi is None else max(hi, end)
        meta = self._meta_path(symbol, timeframe)
        meta.parent.mkdir(parents=True, exist_ok=True)
        meta.write_text(
            json.dumps({"fetched_start": lo.isoformat(), "fetched_end": hi.isoformat()})
        )
