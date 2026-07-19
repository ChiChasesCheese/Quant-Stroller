"""EODHD raw-zone reader — the ``eodhd`` vendor backend of the raw → bars → panel pipeline.

Data stages (see CONTEXT.md, ADR-0002): **raw** = the only materialized entity, vendor-verbatim
parquet under ``<root>/raw/<vendor>/…``; **bars** = single-symbol canonical adjusted series,
derived here on read; **panel** = the aligned cross-section, derived in ``panel.py``. This
module is the EODHD backend: it reads ``raw/eodhd/eod/<EX>/<CODE>.parquet`` (columns
``date/open/high/low/close/adjusted_close/volume`` + ``symbol_lists/*.json``, written by
``scripts/eodhd_archive.py``) and turns it into bars/panels. CN's jqdata is a *separate* raw
backend (``sources/cn_stock_src.py`` + ``cn_ashare.py``, its own adapter). Adding a vendor =
add a ``raw/<vendor>/`` zone + its adapter; the ``DataSource`` ABC is the per-vendor
normalization seam, and everything is vendor-agnostic from the bars stage onward.

Only sanctioned reader of the EODHD raw zone (layer discipline: raw stays inside quant.data;
``test_layer_discipline`` enforces it). Basis (the WMT lesson, 实测 2026-07-06 — see
DATA_SOURCES_REPORT.html §1): EODHD's ``close`` is the **as-traded print** with phantom moves
across splits; only ``adjusted_close`` (splits + dividends + spinoffs) is safe for return-based
research. Default basis ``adjusted``: close := adjusted_close, open/high/low rescaled by the same
per-row factor so candles stay coherent. ``basis="raw"`` returns the vendor prints for audit.

Root resolution: explicit ``root=`` wins, else ``$QUANT_RAW_ROOT``, else the fornax default
``~/workspace/zc/data_lake`` (the physical dir keeps its name pending a coordinated fornax
rename — see ADR-0002).
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Literal

import pandas as pd
from loguru import logger

from quant.core.clock import to_utc

RAW_ROOT_ENV = "QUANT_RAW_ROOT"
_DEFAULT_ROOT = "~/workspace/zc/data_lake"
_COLS = ["ts", "open", "high", "low", "close", "volume"]
_EQUITY_TYPES = ("Common Stock",)


def raw_root(root: Path | str | None = None) -> Path:
    return Path(root or os.environ.get(RAW_ROOT_ENV) or _DEFAULT_ROOT).expanduser()


def raw_has_exchange(exchange: str, *, root: Path | str | None = None) -> bool:
    """Whether this host's raw carries the EOD tier for one exchange (availability probe)."""
    return (raw_root(root) / "raw" / "eodhd" / "eod" / exchange).is_dir()


def raw_symbol_records(
    exchange: str,
    *,
    root: Path | str | None = None,
    include_delisted: bool = True,
) -> list[dict[str, object]]:
    """Verbatim symbol-list rows (``Code``/``Name``/``Exchange``/``Type``/...) for an exchange.

    The EODHD ``US.json`` list is one row per instrument and carries the listing venue in an
    ``Exchange`` field (NASDAQ/NYSE/… for real listings, PINK/NMFQS/OTCGREY/… for deep-OTC
    tiers). Callers that need to filter on venue (e.g. the small-cap universe drops OTC junk)
    read these rows directly; :func:`raw_universe` is the Type-only convenience over them."""
    lists_dir = raw_root(root) / "raw" / "eodhd" / "symbol_lists"
    rows: list[dict[str, object]] = []
    names = [exchange] + ([f"{exchange}_delisted"] if include_delisted else [])
    for name in names:
        path = lists_dir / f"{name}.json"
        if not path.exists():
            raise FileNotFoundError(f"{path} missing — run the archiver 'lists' tier first")
        rows.extend(json.loads(path.read_text()))
    return rows


def raw_universe(
    exchange: str,
    *,
    root: Path | str | None = None,
    types: tuple[str, ...] = _EQUITY_TYPES,
    include_delisted: bool = True,
) -> list[str]:
    """Instrument codes from the archived symbol lists, filtered by vendor Type."""
    rows = raw_symbol_records(exchange, root=root, include_delisted=include_delisted)
    codes = {str(r["Code"]) for r in rows if not types or r.get("Type") in types}
    return sorted(codes)


def raw_bars(
    exchange: str,
    code: str,
    *,
    root: Path | str | None = None,
    basis: Literal["adjusted", "raw"] = "adjusted",
    start: datetime | str | None = None,
    end: datetime | str | None = None,
) -> pd.DataFrame:
    """Canonical bars for one instrument from the raw (empty frame if not archived)."""
    eod = raw_root(root) / "raw" / "eodhd" / "eod" / exchange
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
        out = out[out["ts"] >= to_utc(start)]
    if end is not None:
        out = out[out["ts"] <= to_utc(end)]
    return out[_COLS].reset_index(drop=True)


def raw_ohlcv_panels(
    exchange: str,
    codes: list[str],
    *,
    root: Path | str | None = None,
    basis: Literal["adjusted", "raw"] = "adjusted",
    start: datetime | None = None,
    end: datetime | None = None,
) -> dict[str, pd.DataFrame]:
    """Aligned wide ``{open,high,low,close,volume}`` panels (date x code) from the raw.

    Codes without an archived series are skipped (logged), mirroring
    ``cn_ohlcv_panels``' tolerance — the caller sees exactly what data exists.
    """
    fields: dict[str, dict[str, pd.Series]] = {f: {} for f in _COLS[1:]}
    missing: list[str] = []
    for code in codes:
        bars = raw_bars(exchange, code, root=root, basis=basis, start=start, end=end)
        if bars.empty:
            missing.append(code)
            continue
        indexed = bars.set_index("ts")
        for field in fields:
            fields[field][code] = indexed[field]
    if missing:
        logger.info("raw_ohlcv_panels: {} of {} codes not in raw", len(missing), len(codes))
    return {
        field: pd.DataFrame(series).sort_index().sort_index(axis=1)
        for field, series in fields.items()
    }
