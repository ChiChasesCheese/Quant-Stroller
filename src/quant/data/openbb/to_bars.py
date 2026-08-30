"""Map OpenBB historical price frames to the DataSource bars contract."""

from __future__ import annotations

import pandas as pd

from quant.data.base import empty_bars

_BAR_COLS = ["ts", "open", "high", "low", "close", "volume"]

__all__ = ["empty_bars", "to_bars"]  # re-exported: quant.data.openbb.source imports it from here


def to_bars(raw: pd.DataFrame) -> pd.DataFrame:
    """Normalize a provider price frame to ``[ts, open, high, low, close, volume]`` UTC.

    Accepts OpenBB-style columns (``date`` or ``timestamp`` for the time axis).
    Missing OHLC columns other than ``close`` are filled with NaN; ``volume``
    defaults to 0. Empty input returns an empty schema frame.
    """
    if raw is None or raw.empty:
        return empty_bars()
    df = raw.copy()
    df.columns = [str(c).lower() for c in df.columns]
    ts_col = next((c for c in ("ts", "date", "timestamp", "datetime") if c in df.columns), None)
    if ts_col is None:
        raise ValueError("OpenBB price frame missing time column (date/timestamp/ts)")
    if "close" not in df.columns:
        raise ValueError("OpenBB price frame missing required column: close")
    out = pd.DataFrame(
        {
            "ts": pd.to_datetime(df[ts_col], utc=True),
            "open": pd.to_numeric(df["open"], errors="coerce") if "open" in df.columns else pd.NA,
            "high": pd.to_numeric(df["high"], errors="coerce") if "high" in df.columns else pd.NA,
            "low": pd.to_numeric(df["low"], errors="coerce") if "low" in df.columns else pd.NA,
            "close": pd.to_numeric(df["close"], errors="coerce"),
            # float64: an integer provider volume would otherwise stay int64, which cannot hold
            # NaN — see the volume paragraph in quant.data.base.DataSource. (The ``fillna(0.0)``
            # is this adapter's own long-standing choice and is left as-is; it predates the
            # contract and changing what a missing figure *means* here is not a dtype fix.)
            "volume": (
                pd.to_numeric(df["volume"], errors="coerce").fillna(0.0).astype("float64")
                if "volume" in df.columns
                else 0.0
            ),
        }
    )
    out = out.dropna(subset=["ts", "close"]).sort_values("ts").drop_duplicates("ts")
    return out.reset_index(drop=True)[_BAR_COLS]
