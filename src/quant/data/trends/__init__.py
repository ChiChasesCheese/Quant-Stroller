"""Search-attention typed family (source / store / pit).

Google Trends concept-keyword interest, snapshotted **as-of** because Trends
re-normalizes on every pull. Signal #3 of the 逃顶 bull-top family: concept-word
search interest (HBM / 存储 / 光互联) rolling over = attention saturated. The PIT
anchor is the pull ``as_of``; a signal at ``t`` reads only ``as_of <= t``
snapshots (``store.read_as_of``), so today's re-normalized series can never be
read on history.
"""

from quant.data.trends.base import RECORD_COLS, TrendSource, empty_records
from quant.data.trends.pit import saturation_state
from quant.data.trends.source import PytrendsSource, normalize_iot
from quant.data.trends.store import TrendStore

__all__ = [
    "RECORD_COLS",
    "PytrendsSource",
    "TrendSource",
    "TrendStore",
    "empty_records",
    "normalize_iot",
    "saturation_state",
]
