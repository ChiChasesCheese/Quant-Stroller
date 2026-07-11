"""Dataset registry for the data lab — availability probes, symbol listing, bounds.

One responsibility: map dataset ids onto the repo's existing readers
(``CsvBarStore`` / ``lake`` / ``cn_ashare`` / ``MacroStore``) and report,
truthfully, which of them this host can actually serve. Locally that means the
local baseline cache only; on fornax the lake/jqdata panels light up. The data
roots are resolved through module-level functions so tests can monkeypatch them.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import HTTPException

from quant.web.schemas import DatasetInfo, SymbolEntry

if TYPE_CHECKING:
    import pandas as pd

    from quant.data.storage.csv_store import CsvBarStore

PANEL_MARKETS: dict[str, str] = {
    "panel.us_stock": "us.stock",
    "panel.cn_stock": "cn.stock",
    "panel.fx_spot": "fx.spot",
    "panel.crypto_spot": "crypto.spot",
}
_LAKE_EXCHANGES: dict[str, str] = {"us.stock": "US", "fx.spot": "FOREX", "crypto.spot": "CC"}

MAX_PANEL_CODES = 100
MAX_PANEL_DAYS = 1830
MAX_SYMBOL_LIMIT = 200


def _bar_store() -> CsvBarStore:
    from quant.data.storage.csv_store import CsvBarStore

    return CsvBarStore()


def _macro_root() -> Path:
    from quant.data.macro.store import MacroStore

    return MacroStore().root


def _lake_has(exchange: str) -> bool:
    from quant.data.lake import lake_has_exchange

    return lake_has_exchange(exchange)


def _cn_available() -> bool:
    from quant.data.cn_ashare import cn_daily_available

    return cn_daily_available()


def _probe(dataset_id: str) -> str | None:
    """None when servable from this host, else a human-readable reason."""
    if dataset_id == "bars":
        store = _bar_store()
        if not Path(store.root).is_dir() or not store.symbols():
            return f"no bars under {store.root} — provision the baseline cache first"
        return None
    if dataset_id == "macro":
        root = _macro_root()
        if not any(root.glob("*.csv")):
            return f"no committed macro series under {root}"
        return None
    # NOTE: L0 layout knowledge (roots, markers) stays in the data tier — the web
    # tier only calls its availability probes, and the reasons stay marker-free
    # (tests/test_layer_discipline.py scans this file).
    market = PANEL_MARKETS[dataset_id]
    if market == "cn.stock":
        if not _cn_available():
            return "jqdata root not present on this host (fornax-only)"
        return None
    if not _lake_has(_LAKE_EXCHANGES[market]):
        return "lake root not present on this host (fornax-only)"
    return None


def catalog() -> list[DatasetInfo]:
    """Every registered dataset with its honest availability on this host."""
    out: list[DatasetInfo] = []
    for dataset_id, title, kind in (
        ("bars", "单标的日线(基线缓存)", "bars"),
        ("panel.us_stock", "US L2 面板(lake + SP500 PIT)", "panel"),
        ("panel.cn_stock", "CN L2 面板(jqdata,复权)", "panel"),
        ("panel.fx_spot", "FX L2 面板(lake)", "panel"),
        ("panel.crypto_spot", "Crypto L2 面板(lake)", "panel"),
        ("macro", "宏观序列(committed CSV)", "macro"),
    ):
        reason = _probe(dataset_id)
        out.append(
            DatasetInfo(
                id=dataset_id,
                title=title,
                kind=kind,
                available=reason is None,
                unavailable_reason=reason,
                market=PANEL_MARKETS.get(dataset_id),
            )
        )
    return out


def _require_available(dataset_id: str) -> None:
    if dataset_id != "bars" and dataset_id != "macro" and dataset_id not in PANEL_MARKETS:
        raise HTTPException(status_code=404, detail=f"unknown dataset {dataset_id!r}")
    reason = _probe(dataset_id)
    if reason is not None:
        raise HTTPException(status_code=503, detail=f"dataset {dataset_id!r} unavailable: {reason}")


def read_bars(symbol: str, start: str | None = None, end: str | None = None) -> pd.DataFrame:
    """Committed bars for one symbol, date-indexed OHLCV. Read-only: never fetches.

    ``load_bars`` is deliberately NOT used here — its cache-first contract fetches
    missing head/tail gaps from the vendor, and a web read endpoint must stay offline.
    """
    from quant.core.symbols import Symbol

    _require_available("bars")
    try:
        sym = Symbol.parse(symbol)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    bars = _bar_store().read_bars(sym, "1d", start=_utc(start), end=_utc(end))
    if bars.empty:
        raise HTTPException(status_code=404, detail=f"no bars for {symbol!r} in the baseline cache")
    return bars.set_index("ts")[["open", "high", "low", "close", "volume"]]


def read_panel(market: str, start: str, end: str, codes: list[str] | None = None) -> pd.DataFrame:
    """A bounded L2 panel slice as a LONG table (Perspective pivots long natively).

    Validation order matters: unknown market → 404, bound violations → 422,
    host missing the data root → 503 — so a malformed request is reported as
    malformed even on a host that couldn't serve it anyway.
    """
    dataset_id = next((d for d, m in PANEL_MARKETS.items() if m == market), None)
    if dataset_id is None:
        raise HTTPException(status_code=404, detail=f"unknown panel market {market!r}")
    start_dt, end_dt = _utc(start), _utc(end)
    assert start_dt is not None and end_dt is not None  # required params upstream
    if codes is not None and len(codes) > MAX_PANEL_CODES:
        raise HTTPException(
            status_code=422,
            detail=f"{len(codes)} codes exceeds the {MAX_PANEL_CODES}-code slice cap",
        )
    if (end_dt - start_dt).days > MAX_PANEL_DAYS:
        raise HTTPException(
            status_code=422,
            detail=f"window exceeds the {MAX_PANEL_DAYS}-day slice cap",
        )
    _require_available(dataset_id)

    from quant.data.panel import ohlcv_panels

    panels = ohlcv_panels(market, start_dt, end_dt, codes=codes)
    long = _melt_panels(panels)
    if codes:
        long = long[long["code"].isin(codes)]
    return long


def _melt_panels(panels: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """``{field: (date x code) wide}`` -> long ``date, code, <fields...>``."""
    import pandas as pd

    fields = [f for f in ("open", "high", "low", "close", "volume", "vwap") if f in panels]
    parts = []
    for field in fields:
        stacked = panels[field].stack()
        stacked.name = field
        parts.append(stacked)
    long = pd.concat(parts, axis=1).reset_index()
    long.columns = ["date", "code", *fields]
    return long.sort_values(["date", "code"]).reset_index(drop=True)


def read_macro(series: list[str], start: str, end: str) -> pd.DataFrame:
    """Committed macro series as a long ``date, series_id, value`` table.

    Reads ``MacroStore`` directly (not the cache-first ``load_macro``, which
    would fetch gaps from vendors) — same offline rule as :func:`read_bars`.
    """
    import pandas as pd

    from quant.data.macro.store import MacroStore

    _require_available("macro")
    start_dt, end_dt = _utc(start), _utc(end)
    long = MacroStore().read(
        series,
        start=pd.Timestamp(start_dt) if start_dt else None,
        end=pd.Timestamp(end_dt) if end_dt else None,
    )
    return (
        long[["date", "series_id", "value"]]
        .sort_values(["date", "series_id"])
        .reset_index(drop=True)
    )


def _utc(day: str | None) -> datetime | None:
    if day is None:
        return None
    try:
        return datetime.fromisoformat(day).replace(tzinfo=UTC)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"bad date {day!r}") from exc


def list_symbols(dataset_id: str, q: str = "", limit: int = 50) -> list[SymbolEntry]:
    """Search a dataset's symbols; bars entries carry stored coverage dates."""
    _require_available(dataset_id)
    limit = max(1, min(limit, MAX_SYMBOL_LIMIT))
    needle = q.lower()

    if dataset_id == "bars":
        from quant.core.symbols import Symbol

        store = _bar_store()
        names = [s for s in store.symbols() if needle in s.lower()][:limit]
        out = []
        for name in names:
            start, end = store.coverage(Symbol.parse(name), "1d")
            out.append(
                SymbolEntry(
                    symbol=name,
                    start=start.date().isoformat() if start else None,
                    end=end.date().isoformat() if end else None,
                )
            )
        return out

    if dataset_id == "macro":
        names = sorted(p.stem for p in _macro_root().glob("*.csv"))
        return [SymbolEntry(symbol=n, start=None, end=None) for n in names if needle in n.lower()][
            :limit
        ]

    market = PANEL_MARKETS[dataset_id]
    if market == "cn.stock":
        from quant.data.cn_ashare import cn_daily_codes

        codes = cn_daily_codes()
    else:
        from quant.data.lake import lake_universe

        codes = lake_universe(_LAKE_EXCHANGES[market])
    return [SymbolEntry(symbol=c, start=None, end=None) for c in codes if needle in c.lower()][
        :limit
    ]
