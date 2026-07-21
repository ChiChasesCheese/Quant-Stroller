"""PaperTrack — replay a promoted book through the real execution loop, forever.

See ``spec.BookSpec`` (the declarative book description) and ``track.run_track``
(the deterministic, forward-extending replay + reconcile + persistence).
"""

from quant.papertrack.books import overnight_etf_book, us_diversified_book
from quant.papertrack.cn_pead import cn_pead_neutral_book, pead_neutral_weights
from quant.papertrack.spec import BookSpec, Schedule, WalletsConfig, WeightFn
from quant.papertrack.track import TrackResult, load_field_panels, run_track

__all__ = [
    "BookSpec",
    "Schedule",
    "TrackResult",
    "WalletsConfig",
    "WeightFn",
    "cn_pead_neutral_book",
    "load_field_panels",
    "overnight_etf_book",
    "pead_neutral_weights",
    "run_track",
    "us_diversified_book",
]
