"""PaperTrack — replay a promoted book through the real execution loop, forever.

See ``spec.BookSpec`` (the declarative book description) and ``track.run_track``
(the deterministic, forward-extending replay + reconcile + persistence).
"""

from quant.papertrack.books import overnight_etf_book, us_diversified_book
from quant.papertrack.spec import BookSpec, Schedule, WeightFn
from quant.papertrack.track import TrackResult, load_field_panels, run_track

__all__ = [
    "BookSpec",
    "Schedule",
    "TrackResult",
    "WeightFn",
    "load_field_panels",
    "overnight_etf_book",
    "run_track",
    "us_diversified_book",
]
