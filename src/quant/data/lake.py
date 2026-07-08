"""L0 data-lake loader — the EODHD raw zone into L1 bars / research panels.

The lake (``scripts/eodhd_archive.py``; fornax ``~/workspace/zc/data_lake``) stores
vendor-verbatim EODHD payloads: ``raw/eodhd/eod/<EX>/<CODE>.parquet`` with columns
``date/open/high/low/close/adjusted_close/volume`` plus ``symbol_lists/*.json``. This
module is the ONLY sanctioned reader (layer discipline: L0 stays inside quant.data) —
it derives canonical bars and wide OHLCV panels from it.

Basis (the WMT lesson, 实测 2026-07-06 — see DATA_SOURCES_REPORT.html §1): EODHD's
``close`` is the **raw as-traded print** with phantom moves across splits; only
``adjusted_close`` (splits + dividends + spinoffs) is safe for return-based research.
The default basis here is therefore ``adjusted``: close := adjusted_close, and
open/high/low are rescaled by the same per-row factor so candles stay coherent.
``basis="raw"`` returns the vendor prints for microstructure/audit work.

Root resolution: explicit ``root=`` wins, else ``$QUANT_LAKE_ROOT``, else the fornax
default ``~/workspace/zc/data_lake``.
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Literal

import pandas as pd
from loguru import logger

LAKE_ROOT_ENV = "QUANT_LAKE_ROOT"
_DEFAULT_ROOT = "~/workspace/zc/data_lake"
_COLS = ["ts", "open", "high", "low", "close", "volume"]
_EQUITY_TYPES = ("Common Stock",)


def lake_root(root: Path | str | None = None) -> Path:
    return Path(root or os.environ.get(LAKE_ROOT_ENV) or _DEFAULT_ROOT).expanduser()


def lake_has_exchange(exchange: str, *, root: Path | str | None = None) -> bool:
    """Whether this host's lake carries the EOD tier for one exchange (availability probe)."""
    return (lake_root(root) / "raw" / "eodhd" / "eod" / exchange).is_dir()


def lake_universe(
    exchange: str,
    *,
    root: Path | str | None = None,
    types: tuple[str, ...] = _EQUITY_TYPES,
    include_delisted: bool = True,
) -> list[str]:
    """Instrument codes from the archived symbol lists, filtered by vendor Type."""
    lists_dir = lake_root(root) / "raw" / "eodhd" / "symbol_lists"
    codes: set[str] = set()
    names = [exchange] + ([f"{exchange}_delisted"] if include_delisted else [])
    for name in names:
        path = lists_dir / f"{name}.json"
        if not path.exists():
            raise FileNotFoundError(f"{path} missing — run the archiver 'lists' tier first")
        codes |= {
            r["Code"] for r in json.loads(path.read_text()) if not types or r.get("Type") in types
        }
    return sorted(codes)


def lake_bars(
    exchange: str,
    code: str,
    *,
    root: Path | str | None = None,
    basis: Literal["adjusted", "raw"] = "adjusted",
    start: datetime | None = None,
    end: datetime | None = None,
) -> pd.DataFrame:
    """Canonical bars for one instrument from the lake (empty frame if not archived)."""
    eod = lake_root(root) / "raw" / "eodhd" / "eod" / exchange
    path = eod / f"{code}.parquet"
    if not path.exists() and "." in code:
        # share-class tickers: index files use a dot (BRK.B, BF.B) but EODHD archives
        # them with a dash (BRK-B). Recovers large-caps like Berkshire from the universe.
        alt = eod / f"{code.replace('.', '-')}.parquet"
        if alt.exists():
            path = alt
    if not path.exists():
        return pd.DataFrame(columns=_COLS)
    raw = pd.read_parquet(path)
    if raw.empty:
        return pd.DataFrame(columns=_COLS)
    out = pd.DataFrame({"ts": pd.to_datetime(raw["date"], utc=True)})
    if basis == "adjusted" and "adjusted_close" in raw.columns:
        scale = pd.to_numeric(raw["adjusted_close"], errors="coerce") / pd.to_numeric(
            raw["close"], errors="coerce"
        )
        for col in ("open", "high", "low"):
            out[col] = pd.to_numeric(raw[col], errors="coerce") * scale
        out["close"] = pd.to_numeric(raw["adjusted_close"], errors="coerce")
    else:
        for col in ("open", "high", "low", "close"):
            out[col] = pd.to_numeric(raw[col], errors="coerce")
    out["volume"] = pd.to_numeric(raw["volume"], errors="coerce").astype("float64")
    out = out.dropna(subset=["close"]).drop_duplicates(subset=["ts"]).sort_values("ts")
    if start is not None:
        out = out[out["ts"] >= pd.Timestamp(start, tz="UTC" if start.tzinfo is None else None)]
    if end is not None:
        out = out[out["ts"] <= pd.Timestamp(end, tz="UTC" if end.tzinfo is None else None)]
    return out[_COLS].reset_index(drop=True)


def lake_ohlcv_panels(
    exchange: str,
    codes: list[str],
    *,
    root: Path | str | None = None,
    basis: Literal["adjusted", "raw"] = "adjusted",
    start: datetime | None = None,
    end: datetime | None = None,
) -> dict[str, pd.DataFrame]:
    """Aligned wide ``{open,high,low,close,volume}`` panels (date x code) from the lake.

    Codes without an archived series are skipped (logged), mirroring
    ``cn_ohlcv_panels``' tolerance — the caller sees exactly what data exists.
    """
    fields: dict[str, dict[str, pd.Series]] = {f: {} for f in _COLS[1:]}
    missing: list[str] = []
    for code in codes:
        bars = lake_bars(exchange, code, root=root, basis=basis, start=start, end=end)
        if bars.empty:
            missing.append(code)
            continue
        indexed = bars.set_index("ts")
        for field in fields:
            fields[field][code] = indexed[field]
    if missing:
        logger.info("lake_ohlcv_panels: {} of {} codes not in lake", len(missing), len(codes))
    return {
        field: pd.DataFrame(series).sort_index().sort_index(axis=1)
        for field, series in fields.items()
    }
