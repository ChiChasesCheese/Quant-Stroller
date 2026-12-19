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
``test_layer_discipline`` enforces it). Basis (the WMT lesson, measured 2026-07-06 — see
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
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

import pandas as pd
from loguru import logger

from quant.core.clock import to_utc
from quant.data.base import empty_bars

RAW_ROOT_ENV = "QUANT_RAW_ROOT"
_DEFAULT_ROOT = "~/workspace/zc/data_lake"
_COLS = ["ts", "open", "high", "low", "close", "volume"]
_EQUITY_TYPES = ("Common Stock",)


def raw_root(root: Path | str | None = None) -> Path:
    return Path(root or os.environ.get(RAW_ROOT_ENV) or _DEFAULT_ROOT).expanduser()


def raw_has_exchange(exchange: str, *, root: Path | str | None = None) -> bool:
    """Whether this host's raw carries the EOD tier for one exchange (availability probe)."""
    return (raw_root(root) / "raw" / "eodhd" / "eod" / exchange).is_dir()


def raw_exchange_codes(exchange: str, *, root: Path | str | None = None) -> list[str]:
    """Every code this host has archived EOD bars for, on one exchange.

    The sibling of :func:`raw_has_exchange`: that one answers "is this exchange here at all", this
    one answers "which series". It reads the directory rather than a symbol list because
    ``raw/eodhd/symbol_lists`` only covers ``US`` — an INDX or GBOND study has no manifest to read,
    and enumerating a basket is exactly what a cross-sectional study must do before it can declare
    a universe. It belongs here (and not in the research script that wanted it) because globbing
    the raw zone is a data-layer privilege: ``tests/data/test_layer_discipline.py`` forbids research
    code from touching those paths at all.

    Empty list off-host — same contract as every other reader here, so a caller can distinguish
    "no such exchange" from "no matching codes" via :func:`raw_has_exchange`.
    """
    eod = raw_root(root) / "raw" / "eodhd" / "eod" / exchange
    if not eod.is_dir():
        return []
    return sorted(p.stem for p in eod.glob("*.parquet"))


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


def _eod_path(exchange: str, code: str, root: Path | str | None) -> Path | None:
    """Resolve the archived EOD parquet path for one instrument, or None if not archived.

    Shared by :func:`raw_bars` and :func:`raw_adjustment_scale` so the share-class dot/dash
    fallback (index files carry a dot — BRK.B, BF.B — but EODHD archives them with a dash,
    BRK-B) lives in exactly one place."""
    eod = raw_root(root) / "raw" / "eodhd" / "eod" / exchange
    path = eod / f"{code}.parquet"
    if not path.exists() and "." in code:
        alt = eod / f"{code.replace('.', '-')}.parquet"
        if alt.exists():
            path = alt
    return path if path.exists() else None


def _vendor_adjustment_scale(raw: pd.DataFrame) -> pd.Series:
    """``adjusted_close / close`` — the ONE per-row vendor multiplier :func:`raw_bars` applies
    to open/high/low under ``basis="adjusted"`` (module docstring, the WMT lesson). Extracted
    into its own function so :func:`raw_adjustment_scale` can look this exact multiplier up
    without a second derivation (qs-spuj §2.2: the scale is computed in exactly one place)."""
    return pd.to_numeric(raw["adjusted_close"], errors="coerce") / pd.to_numeric(
        raw["close"], errors="coerce"
    )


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
    path = _eod_path(exchange, code, root)
    if path is None:
        return empty_bars()
    raw = pd.read_parquet(path)
    if raw.empty:
        return empty_bars()
    out = pd.DataFrame({"ts": pd.to_datetime(raw["date"], utc=True)})
    if basis == "adjusted" and "adjusted_close" in raw.columns:
        scale = _vendor_adjustment_scale(raw)
        for col in ("open", "high", "low"):
            out[col] = pd.to_numeric(raw[col], errors="coerce") * scale
        out["close"] = pd.to_numeric(raw["adjusted_close"], errors="coerce")
    else:
        for col in ("open", "high", "low", "close"):
            out[col] = pd.to_numeric(raw[col], errors="coerce")
    out["volume"] = pd.to_numeric(raw["volume"], errors="coerce").astype("float64")
    # keep="last" — NOT pandas' default (qs-e1nu.21, review #653). This zone is a local archive
    # that gets re-ingested, and EODHD restates ``adjusted_close`` after a corporate action, so a
    # repeated ``date`` here can genuinely DIFFER: the later-appended row is the vendor's
    # revision. The default kept the stale one. Worse, it disagreed with
    # :func:`raw_adjustment_scale` below, which has always used ``keep="last"`` on this same
    # file order — so on a differing duplicate the two picked different rows, and the qs-spuj
    # §2.2 guarantee those two functions exist to make ("the scale is computed in exactly one
    # place, never re-derived") was already broken. Deduplicating on FILE order rather than after
    # the sort is deliberate and is what makes them agree: file order is the archiver's append
    # order, and agreement requires both functions to rank the copies the same way.
    out = out.dropna(subset=["close"]).drop_duplicates(subset=["ts"], keep="last").sort_values("ts")
    if start is not None:
        out = out[out["ts"] >= to_utc(start)]
    if end is not None:
        out = out[out["ts"] <= to_utc(end)]
    return out[_COLS].reset_index(drop=True)


def raw_adjustment_scale(
    exchange: str,
    code: str,
    *,
    root: Path | str | None = None,
    start: datetime | str | None = None,
    end: datetime | str | None = None,
) -> pd.Series:
    """Date-indexed vendor adjustment scale for one instrument — the cadence-invariant panel
    contract's §2.2 LOOKUP seam (design:
    ``docs/superpowers/specs/2026-07-28-cadence-invariant-panel-contract.md``).

    Returns exactly the ``adjusted_close/close`` multiplier :func:`raw_bars` already applies to
    open/high/low under ``basis="adjusted"`` — computed by the SAME
    :func:`_vendor_adjustment_scale` helper, never re-derived. A caller that needs the
    multiplier ITSELF (to apply to bars from a DIFFERENT source at the same (code, trading day)
    — e.g. a fine-cadence IB/tick aggregate with no vendor ``adjusted_close`` of its own, qs-spuj
    §2.2) looks it up here by (code, day) instead of reimplementing the ratio. Empty series if
    the instrument is not archived or carries no ``adjusted_close`` column (nothing to look
    up — vendor-side news/basket feeds without a corporate-action basis)."""
    path = _eod_path(exchange, code, root)
    if path is None:
        return pd.Series(dtype="float64")
    raw = pd.read_parquet(path)
    if raw.empty or "adjusted_close" not in raw.columns:
        return pd.Series(dtype="float64")
    ts = pd.to_datetime(raw["date"], utc=True)
    scale = _vendor_adjustment_scale(raw)
    out = pd.Series(scale.to_numpy(), index=pd.DatetimeIndex(ts)).dropna()
    out = out[~out.index.duplicated(keep="last")].sort_index()
    if start is not None:
        out = out[out.index >= to_utc(start)]
    if end is not None:
        out = out[out.index <= to_utc(end)]
    return out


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


# -- corporate-actions & sentiment / news axes ---------------------------------
# Endpoints archived alongside eod by scripts/eodhd_archive.py (t2 div/splits, t3
# sentiments, news tier) as ``raw/eodhd/<kind>/US/<code>.json`` — see ADR-0006 /
# ``config/data_contracts/us_news.yaml``. These read-time views turn the
# vendor-verbatim JSON into canonical, PIT-safe frames. They are NOT on the bars
# critical path (return-adjustment is baked into ``adjusted_close``); they feed
# their own research axes via DataProviders (dividend yield, news sentiment) and the
# splits view is an adjustment-audit control.


def _raw_events(kind: str, code: str, root: Path | str | None) -> list[dict[str, object]] | None:
    """Load one ``raw/eodhd/<kind>/US/<code>.json`` list, or None if not archived.

    Shares ``raw_bars``' share-class fallback: index files carry a dot (BRK.B) but the
    archiver writes the EODHD Code, which uses a dash (BRK-B)."""
    base = raw_root(root) / "raw" / "eodhd" / kind / "US"
    path = base / f"{code}.json"
    if not path.exists() and "." in code:
        alt = base / f"{code.replace('.', '-')}.json"
        if alt.exists():
            path = alt
    if not path.exists():
        return None
    parsed = json.loads(path.read_text())
    return parsed if isinstance(parsed, list) else None


def _clip(
    out: pd.DataFrame, start: datetime | str | None, end: datetime | str | None
) -> pd.DataFrame:
    if start is not None:
        out = out[out["ts"] >= to_utc(start)]
    if end is not None:
        out = out[out["ts"] <= to_utc(end)]
    return out.reset_index(drop=True)


def raw_dividends(
    code: str,
    *,
    root: Path | str | None = None,
    start: datetime | str | None = None,
    end: datetime | str | None = None,
) -> pd.DataFrame:
    """US cash dividends for one instrument (empty frame if not archived).

    Columns ``ts`` (ex-date, UTC), ``value`` (split/spinoff-adjusted per share),
    ``unadjusted`` (as-declared), ``currency``, ``period``. **PIT**: a dividend is
    knowable at its ex-date (the EODHD ``date`` field) — that is the observation stamp.
    """
    cols = ["ts", "value", "unadjusted", "currency", "period"]
    rows = _raw_events("div", code, root)
    if not rows:
        return pd.DataFrame(columns=cols)
    df = pd.DataFrame(rows)
    out = pd.DataFrame({"ts": pd.to_datetime(df["date"], utc=True)})
    out["value"] = pd.to_numeric(df["value"], errors="coerce")
    out["unadjusted"] = pd.to_numeric(df.get("unadjustedValue"), errors="coerce")
    out["currency"] = df.get("currency")
    out["period"] = df.get("period")
    out = out.dropna(subset=["value"]).drop_duplicates(subset=["ts"], keep="last").sort_values("ts")
    return _clip(out[cols], start, end)


def _split_ratio(raw_split: object) -> float:
    """Parse EODHD ``"2.000000/1.000000"`` (new/old) into a float factor (2.0)."""
    try:
        num, den = str(raw_split).split("/")
        return float(num) / float(den)
    except (ValueError, ZeroDivisionError):
        return float("nan")


def raw_splits(
    code: str,
    *,
    root: Path | str | None = None,
    start: datetime | str | None = None,
    end: datetime | str | None = None,
) -> pd.DataFrame:
    """US stock splits for one instrument (empty frame if not archived).

    Columns ``ts`` (effective date, UTC), ``ratio`` (new/old, e.g. a 2-for-1 → 2.0).
    **Audit-only**: ``raw_bars`` already bakes splits into ``adjusted_close``; this view
    exists to independently reconstruct/verify that adjustment, not to feed returns.
    """
    cols = ["ts", "ratio"]
    rows = _raw_events("splits", code, root)
    if not rows:
        return pd.DataFrame(columns=cols)
    df = pd.DataFrame(rows)
    out = pd.DataFrame({"ts": pd.to_datetime(df["date"], utc=True)})
    out["ratio"] = df["split"].map(_split_ratio)
    out = out.dropna(subset=["ratio"]).drop_duplicates(subset=["ts"], keep="last").sort_values("ts")
    return _clip(out[cols], start, end)


def raw_ex_dates(
    code: str,
    *,
    root: Path | str | None = None,
    start: datetime | str | None = None,
    end: datetime | str | None = None,
) -> pd.DatetimeIndex:
    """Known corporate-action ex-dates (splits + cash dividends) for one instrument in
    [start,end] — a sorted union of :func:`raw_splits`'/:func:`raw_dividends`' own ``ts``
    columns, not a new corporate-action detector. Feeds :func:`ex_date_free_window` (qs-spuj
    §2.3's window-selection guard for the cadence-invariance contract)."""
    splits = raw_splits(code, root=root, start=start, end=end)
    divs = raw_dividends(code, root=root, start=start, end=end)
    parts = [s["ts"] for s in (splits, divs) if not s.empty]
    if not parts:
        return pd.DatetimeIndex([], tz="UTC")
    combined = pd.concat(parts, ignore_index=True)
    return pd.DatetimeIndex(sorted(pd.DatetimeIndex(combined).unique()))


@dataclass(frozen=True)
class ExDateWindowCheck:
    """One instrument's eligibility for a cadence-invariance comparison over some [start,end]
    window — the §2.3 exemption is a WINDOW-SELECTION decision, never a silent runtime skip."""

    code: str
    ex_dates: tuple[pd.Timestamp, ...]

    @property
    def eligible(self) -> bool:
        """True if the window contains no known ex-date for this instrument."""
        return not self.ex_dates


def ex_date_free_window(
    codes: list[str],
    start: datetime | str,
    end: datetime | str,
    *,
    root: Path | str | None = None,
) -> dict[str, ExDateWindowCheck]:
    """§2.3's explicit window-selection guard, reusable by cadence-invariance fixture/test code
    (qs-uou4): for each code, whether ``[start, end]`` contains a KNOWN split/dividend ex-date.

    A cadence-invariance test builds its book x window pairs so
    ``all(c.eligible for c in ex_date_free_window(codes, start, end).values())`` holds BEFORE
    treating a daily-vs-aggregated comparison as unqualified (per the design's §2.3: stock
    intraday cadence-invariance is not (yet) supported across an ex-date, because the vendor
    adjustment table has no intraday resolution — there is no honest answer for "which factor
    applies at 10:30 on split day"). A window that fails eligibility must either be shrunk to
    dodge the offending date(s) this function names, or the comparison explicitly marked
    ``pytest.xfail(strict=True)`` with a reason pointing at them (see
    ``tests/papertrack/test_dryrun_book_suite.py``'s ``_KNOWN_FINDINGS`` for the established
    pattern) — never silently skipped at runtime. crypto/fx codes have no ex-date concept; this
    helper is only meaningful for equities and always returns ``eligible=True`` (no ex-dates
    exist to find) for a code with no archived splits/dividends."""
    return {
        code: ExDateWindowCheck(code, tuple(raw_ex_dates(code, root=root, start=start, end=end)))
        for code in codes
    }


def raw_sentiments(
    code: str,
    *,
    root: Path | str | None = None,
    start: datetime | str | None = None,
    end: datetime | str | None = None,
) -> pd.DataFrame:
    """US daily news-sentiment for one instrument (empty frame if not archived).

    Columns ``ts`` (UTC day), ``normalized`` (polarity in ~[-1, 1]), ``count`` (# news
    items that day). **PIT**: day *T*'s aggregate is only complete after *T* closes — a
    causal consumer must lag ≥1 session before trading on it (never same-day sentiment →
    same-day entry). Enforced by the sentiment DataProvider, not here.
    """
    cols = ["ts", "normalized", "count"]
    rows = _raw_events("sentiments", code, root)
    if not rows:
        return pd.DataFrame(columns=cols)
    df = pd.DataFrame(rows)
    out = pd.DataFrame({"ts": pd.to_datetime(df["date"], utc=True)})
    out["normalized"] = pd.to_numeric(df["normalized"], errors="coerce")
    out["count"] = pd.to_numeric(df["count"], errors="coerce").astype("Int64")
    out = (
        out.dropna(subset=["normalized"])
        .drop_duplicates(subset=["ts"], keep="last")
        .sort_values("ts")
    )
    return _clip(out[cols], start, end)


def _article_sentiment_field(sent: object, key: str) -> float:
    """Pull one numeric key from an EODHD per-article ``sentiment`` object."""
    if not isinstance(sent, dict):
        return float("nan")
    try:
        return float(sent[key])
    except (KeyError, TypeError, ValueError):
        return float("nan")


def raw_news(
    code: str,
    *,
    root: Path | str | None = None,
    start: datetime | str | None = None,
    end: datetime | str | None = None,
) -> pd.DataFrame:
    """US news articles (fulltext + per-article sentiment) for one instrument.

    Empty typed frame if not archived. Path ``raw/eodhd/news/US/{code}.json``
    (``us.news`` contract). Columns ``ts`` (article timestamp, UTC), ``title``,
    ``content``, ``link`` (dedup key — last revision wins), ``symbols``, ``tags``,
    and flattened sentiment ``polarity`` / ``neg`` / ``neu`` / ``pos``. **PIT**: an
    article dated *t* is knowable at *t*; tradeable consumers must apply the same
    ≥next-session lag as :func:`raw_sentiments`.
    """
    cols = [
        "ts",
        "title",
        "content",
        "link",
        "symbols",
        "tags",
        "polarity",
        "neg",
        "neu",
        "pos",
    ]
    rows = _raw_events("news", code, root)
    if not rows:
        return pd.DataFrame(columns=cols)
    df = pd.DataFrame(rows)
    out = pd.DataFrame({"ts": pd.to_datetime(df["date"], utc=True)})
    out["title"] = df["title"] if "title" in df.columns else None
    out["content"] = df["content"] if "content" in df.columns else None
    out["link"] = df["link"] if "link" in df.columns else None
    out["symbols"] = df["symbols"] if "symbols" in df.columns else None
    out["tags"] = df["tags"] if "tags" in df.columns else None
    sent = df["sentiment"] if "sentiment" in df.columns else pd.Series([None] * len(df))
    for key in ("polarity", "neg", "neu", "pos"):
        out[key] = sent.map(lambda s, k=key: _article_sentiment_field(s, k))
    out = (
        out.dropna(subset=["link"]).drop_duplicates(subset=["link"], keep="last").sort_values("ts")
    )
    return _clip(out[cols], start, end)
