"""The unified data contract: our bars -> staging CSVs -> qlib .bin bundle.

One schema, one exporter (spec requirement 4). Staging CSV per symbol:
``date,open,high,low,close,volume,factor`` — prices already adjusted (CN pre_close
total-return and Yahoo adjusted closes both satisfy this), ``factor=1.0`` (qlib
semantics: factor = adjusted/raw, so 1.0 declares "already adjusted" — the same no-op
convention ``cn_stock_src`` uses). ``dump()`` drives the vendored qlib ``dump_bin``
(the wheel doesn't ship it) to build ``calendars/instruments/features``.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

BAR_COLS = ["ts", "open", "high", "low", "close", "volume"]
STAGE_COLS = ["date", "open", "high", "low", "close", "volume", "factor"]


def stage_bars(frames: dict[str, pd.DataFrame], staging: Path) -> list[Path]:
    """Write per-symbol staging CSVs from bars frames (``quant`` bar schema, daily).

    ``frames`` maps a plain instrument code (e.g. ``AAPL``) to a bars DataFrame with
    columns ``ts/open/high/low/close/volume``. Returns the written paths.
    """
    staging.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for code, bars in frames.items():
        missing = [c for c in BAR_COLS if c not in bars.columns]
        if missing:
            raise ValueError(f"{code}: bars missing columns {missing}")
        df = bars[BAR_COLS].copy()
        df["date"] = pd.to_datetime(df.pop("ts")).dt.strftime("%Y-%m-%d")
        df["factor"] = 1.0
        df = df[STAGE_COLS].dropna(subset=["close"])
        if df.empty:
            continue
        path = staging / f"{code}.csv"
        df.to_csv(path, index=False)
        written.append(path)
    return written


def stage_close_panel(
    close: pd.DataFrame, staging: Path, volume: pd.DataFrame | None = None
) -> list[Path]:
    """Stage a close-only panel (dates x tickers), e.g. the fornax data-cache parquets.

    OHLC all collapse to close (candle-shape expressions are degenerate by
    construction — use only close/volume expressions on such bundles); volume defaults
    to 0 when no panel is given.
    """
    frames: dict[str, pd.DataFrame] = {}
    for code in close.columns:
        c = close[code].dropna()
        if c.empty:
            continue
        v = (
            volume[code].reindex(c.index).fillna(0.0)
            if volume is not None and code in volume.columns
            else pd.Series(0.0, index=c.index)
        )
        frames[str(code)] = pd.DataFrame(
            {"ts": c.index, "open": c, "high": c, "low": c, "close": c, "volume": v}
        ).reset_index(drop=True)
    return stage_bars(frames, staging)


def stage_ohlcv_panels(panels: dict[str, pd.DataFrame], staging: Path) -> list[Path]:
    """Stage aligned OHLCV panels (``{open,high,low,close,volume}``, each dates x tickers)
    into per-symbol CSVs — the full-fidelity path for e.g. ``cn_ohlcv_panels`` (candle-shape
    and volume expressions all work, unlike close-only bundles)."""
    required = ["open", "high", "low", "close", "volume"]
    missing = [f for f in required if f not in panels]
    if missing:
        raise ValueError(f"panels missing fields {missing}")
    close = panels["close"]
    frames: dict[str, pd.DataFrame] = {}
    for code in close.columns:
        c = close[code].dropna()
        if c.empty:
            continue
        frames[str(code)] = pd.DataFrame(
            {"ts": c.index, **{f: panels[f][code].reindex(c.index) for f in required}}
        ).reset_index(drop=True)
    return stage_bars(frames, staging)


def dump(staging: Path, qlib_dir: Path, *, max_workers: int = 4) -> Path:
    """Build the qlib bundle (calendars/instruments/features) from staged CSVs."""
    from qlab.vendored.dump_bin import DumpDataAll

    DumpDataAll(  # type: ignore[no-untyped-call]
        data_path=str(staging),
        qlib_dir=str(qlib_dir),
        max_workers=max_workers,
        date_field_name="date",
        include_fields="open,high,low,close,volume,factor",
    ).dump()
    return qlib_dir


_INITIALIZED: dict[str, bool] = {}


def init_qlib(qlib_dir: Path, region: str = "us") -> None:
    """Idempotent qlib.init on a dumped bundle (re-init on a new dir is allowed)."""
    import qlib

    key = f"{qlib_dir}|{region}"
    if _INITIALIZED.get(key):
        return
    qlib.init(provider_uri=str(qlib_dir), region=region)
    _INITIALIZED.clear()
    _INITIALIZED[key] = True
