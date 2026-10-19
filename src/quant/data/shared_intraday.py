"""Reader for the shared EODHD hourly mirror — contract ``us.intraday_1h_shared``.

xch maintains ``~/dataset/eodhd`` on fornax; its ``intraday/1h/US/{code}.parquet`` holds
regular-session hourly bars for ~23.5k US tickers from 2020-10 (the wide, shallow intraday
axis — our own ``raw/eodhd/intraday`` covers only ~545 large caps). We READ it and never
write it (``config/data_contracts/us_intraday_1h_shared.yaml``). This module is the one
place that knows where it lives, so research reads hourly bars through here instead of
globbing the mirror (``tests/data/test_layer_discipline.py``).

What the reader normalizes, per the contract's hazards:

* ``datetime`` is an ISO string in UTC → ``ts`` (tz-aware UTC), sorted, de-duplicated;
  ``session_date`` is the America/New_York trading day the bar belongs to.
* each day ends with a zero-range ``16:00`` closing print with NaN volume — a quote, not a
  bar — which is dropped (it would otherwise read as a 0-volume flat hour).
* bars are **unadjusted**. ``adjust=True`` multiplies open/high/low/close by the daily vendor
  ``adjusted_close/close`` scale of the bar's session date, looked up through
  :func:`quant.data.raw.raw_adjustment_scale` — the cadence-invariant §2.2 seam, so hourly
  and daily prices sit on one basis. Bars whose session date has no daily scale are dropped
  (no basis, no trust). Volume stays a raw share count, as in :func:`quant.data.raw.raw_bars`.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

import pandas as pd

from quant.core.clock import to_utc

SHARED_ROOT_ENV = "QUANT_EODHD_SHARED"
_DEFAULT_SHARED_ROOT = "~/dataset/eodhd"
_SESSION_TZ = "America/New_York"
_PRICE_COLS = ("open", "high", "low", "close")
BAR_COLS = ["ts", "session_date", "open", "high", "low", "close", "volume"]


def shared_eodhd_root(root: Path | str | None = None) -> Path:
    """The shared EODHD mirror root — ``QUANT_EODHD_SHARED`` if set, else ``~/dataset/eodhd``."""
    return Path(root or os.environ.get(SHARED_ROOT_ENV) or _DEFAULT_SHARED_ROOT).expanduser()


def _empty() -> pd.DataFrame:
    return pd.DataFrame({c: pd.Series(dtype="float64") for c in BAR_COLS}).astype(
        {"ts": "datetime64[ns, UTC]", "session_date": "datetime64[ns]"}
    )


def shared_intraday_1h_bars(
    code: str,
    *,
    exchange: str = "US",
    root: Path | str | None = None,
    raw_root: Path | str | None = None,
    start: datetime | str | None = None,
    end: datetime | str | None = None,
    adjust: bool = True,
) -> pd.DataFrame:
    """Regular-session hourly bars for one ticker (empty frame if the mirror lacks it).

    ``root`` overrides the shared mirror root; ``raw_root`` the raw zone that supplies the
    daily adjustment scale when ``adjust=True``."""
    path = shared_eodhd_root(root) / "intraday" / "1h" / exchange / f"{code}.parquet"
    if not path.exists():
        return _empty()
    raw = pd.read_parquet(path)
    if raw.empty:
        return _empty()
    out = pd.DataFrame({"ts": pd.to_datetime(raw["datetime"], utc=True)})
    for col in (*_PRICE_COLS, "volume"):
        out[col] = pd.to_numeric(raw[col], errors="coerce").astype("float64")
    local = out["ts"].dt.tz_convert(_SESSION_TZ)
    closing_print = (local.dt.hour == 16) & (local.dt.minute == 0) & out["volume"].isna()
    out = out[~closing_print & out["close"].notna()].copy()
    out["session_date"] = local[out.index].dt.tz_localize(None).dt.normalize()
    out = out.drop_duplicates(subset=["ts"], keep="last").sort_values("ts")
    if start is not None:
        out = out[out["ts"] >= to_utc(start)]
    if end is not None:
        out = out[out["ts"] <= to_utc(end)]
    if adjust and not out.empty:
        from quant.data.raw import raw_adjustment_scale

        scale = raw_adjustment_scale(exchange, code, root=raw_root)
        by_day = pd.Series(scale.to_numpy(), index=scale.index.tz_localize(None).normalize())
        by_day = by_day[~by_day.index.duplicated(keep="last")]
        factor = out["session_date"].map(by_day)
        out = out[factor.notna()].copy()
        for col in _PRICE_COLS:
            out[col] = out[col] * factor[out.index]
    return out[BAR_COLS].reset_index(drop=True)


def shared_intraday_1h_panels(
    codes: Sequence[str],
    *,
    exchange: str = "US",
    root: Path | str | None = None,
    raw_root: Path | str | None = None,
    start: datetime | str | None = None,
    end: datetime | str | None = None,
    adjust: bool = True,
) -> dict[str, pd.DataFrame]:
    """Aligned wide ``{open,high,low,close,volume}`` (ts x code) hourly panels; codes the
    mirror lacks are skipped (the caller sees exactly what data exists)."""
    fields: dict[str, dict[str, pd.Series]] = {f: {} for f in (*_PRICE_COLS, "volume")}
    for code in codes:
        bars = shared_intraday_1h_bars(
            code,
            exchange=exchange,
            root=root,
            raw_root=raw_root,
            start=start,
            end=end,
            adjust=adjust,
        )
        if bars.empty:
            continue
        indexed = bars.set_index("ts")
        for field in fields:
            fields[field][code] = indexed[field]
    return {
        field: pd.DataFrame(series).sort_index().sort_index(axis=1)
        for field, series in fields.items()
    }
