"""OpenBB → MacroSource bridge (FRED and peers). Not a PIT vintage source."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

import pandas as pd

from quant.data.macro.base import MacroSource, empty_series
from quant.data.macro.catalog import SERIES
from quant.data.openbb.client import require_openbb
from quant.data.openbb.to_macro import to_macro

FetchSeriesFn = Callable[..., pd.DataFrame]


class OpenBBMacroSource(MacroSource):
    """Fetch canonical catalog series via OpenBB providers (default: FRED).

    ``pit`` stays false — revised aggregates need ALFRED vintages
    (:mod:`quant.data.macro.sources.alfred_src`), not latest FRED values.
    """

    name = "openbb_macro"

    def __init__(
        self,
        provider: str = "fred",
        *,
        fetch_fn: FetchSeriesFn | None = None,
    ) -> None:
        self.provider = provider
        self._fetch_fn = fetch_fn

    def fetch(
        self,
        series_ids: list[str],
        start: datetime,
        end: datetime,
    ) -> pd.DataFrame:
        frames: list[pd.DataFrame] = []
        for sid in series_ids:
            meta = SERIES.get(sid)
            fred_id = meta.fred if meta is not None else None
            vendor_id = fred_id or sid
            raw = self._fetch_one(vendor_id, start=start, end=end)
            if raw is None or raw.empty:
                continue
            frames.append(to_macro(raw, series_id=sid))
        if not frames:
            return empty_series()
        return pd.concat(frames, ignore_index=True).sort_values(["series_id", "date"])

    def _fetch_one(self, vendor_id: str, *, start: datetime, end: datetime) -> pd.DataFrame:
        if self._fetch_fn is not None:
            return self._fetch_fn(
                symbol=vendor_id,
                start=start,
                end=end,
                provider=self.provider,
            )
        return _obb_fred_series(
            symbol=vendor_id,
            start=start,
            end=end,
            provider=self.provider,
        )


def _obb_fred_series(
    *,
    symbol: str,
    start: datetime,
    end: datetime,
    provider: str,
) -> pd.DataFrame:
    obb = require_openbb()
    # economy.fred_series is the stable FRED entry on current ODP builds.
    fn = getattr(getattr(obb, "economy", None), "fred_series", None)
    if fn is None:
        raise RuntimeError("installed OpenBB build has no economy.fred_series")
    result: Any = fn(
        symbol=symbol,
        start_date=start.date().isoformat(),
        end_date=end.date().isoformat(),
        provider=provider,
    )
    if hasattr(result, "to_df"):
        return result.to_df()
    if isinstance(result, pd.DataFrame):
        return result
    raise TypeError(f"unexpected OpenBB macro result type: {type(result)!r}")
