"""Search-attention typed family: Google Trends concept-keyword interest, snapshotted as-of.

Signal #3 of the 逃顶 (bull-top) family — "板块对应热度词搜索量开始下降": concept-keyword
search interest (HBM / 存储 / 光互联 …) rolling over means attention has saturated and the
marginal buyer is thinning.

The hard part is PIT. Google Trends returns interest **normalized 0-100 within the
requested window**, and it **re-normalizes on every pull** — the same historical date's
value differs between a pull made in 2024 and one made in 2026. So a value is only honest
*as of the day it was pulled*. Each record therefore carries an ``as_of`` (the pull date);
a signal at time ``t`` may read only snapshots with ``as_of <= t`` (see ``store.read_as_of``
/ ``pit.saturation_state``). Using today's re-normalized series on history is lookahead and
is forbidden — hence the snapshot store rather than a single mutable series.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

import pandas as pd

RECORD_COLS = [
    "keyword",  # the search term (concept word, e.g. "HBM")
    "date",  # the observation date (UTC midnight) the interest value is for
    "interest",  # Google's 0-100 normalized interest for that date, within the pull window
    "as_of",  # the pull date (UTC midnight) — the PIT anchor; the value is honest only as-of this
]


def empty_records() -> pd.DataFrame:
    return pd.DataFrame(columns=RECORD_COLS)


class TrendSource(ABC):
    name: str = "base"

    @abstractmethod
    def fetch(
        self, keywords: list[str], as_of: pd.Timestamp, *, timeframe: str = "today 5-y"
    ) -> pd.DataFrame:
        """Long-format interest records (columns = RECORD_COLS) for one as-of pull."""
