"""CompositeMacroSource — primary vendor first, fallback fills only the gaps.

The default wiring is EODHD (paid, higher-quality yields) primary with Yahoo
(free) fallback: whatever the plan can't serve (or whatever 403s) is fetched
from Yahoo instead, per series. A series the primary already returned is never
re-requested from the fallback."""

from __future__ import annotations

from datetime import datetime

import pandas as pd

from quant.data.macro.base import MacroSource, empty_series


class CompositeMacroSource(MacroSource):
    name = "composite"

    def __init__(self, primary: MacroSource, fallback: MacroSource) -> None:
        self.primary = primary
        self.fallback = fallback
        self.name = f"composite({primary.name}->{fallback.name})"

    def fetch(self, series_ids: list[str], start: datetime, end: datetime) -> pd.DataFrame:
        primary_df = self.primary.fetch(series_ids, start, end)
        covered = set(primary_df["series_id"].unique()) if not primary_df.empty else set()
        missing = [sid for sid in series_ids if sid not in covered]

        frames = [primary_df] if not primary_df.empty else []
        if missing:
            fallback_df = self.fallback.fetch(missing, start, end)
            if not fallback_df.empty:
                frames.append(fallback_df)
        if not frames:
            return empty_series()
        return pd.concat(frames).sort_values(["series_id", "date"]).reset_index(drop=True)
