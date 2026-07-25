"""PaperTrack — replay a promoted book through the real execution loop, forever.

See ``spec.BookSpec`` (the declarative book description) and ``track.run_track``
(the deterministic, forward-extending replay + reconcile + persistence).

Confirmed → incubation feed (qs-av1): :func:`register_confirmed` +
:func:`feed_incubation_from_papertrack` → ``promote(incubation_returns=)``.
"""

from quant.papertrack.books import overnight_etf_book, us_diversified_book
from quant.papertrack.cn_pead import cn_pead_neutral_book, pead_neutral_weights
from quant.papertrack.incubation_feed import (
    ConfirmedRegistration,
    book_decay_inputs_from_papertrack,
    feed_incubation_from_papertrack,
    incubation_returns_for_confirmed,
    load_confirmed_registry,
    load_papertrack_returns,
    register_confirmed,
    write_paper_returns,
)
from quant.papertrack.spec import BookSpec, Schedule, WalletsConfig, WeightFn
from quant.papertrack.track import TrackResult, load_field_panels, run_track

__all__ = [
    "BookSpec",
    "ConfirmedRegistration",
    "Schedule",
    "TrackResult",
    "WalletsConfig",
    "WeightFn",
    "book_decay_inputs_from_papertrack",
    "cn_pead_neutral_book",
    "feed_incubation_from_papertrack",
    "incubation_returns_for_confirmed",
    "load_confirmed_registry",
    "load_field_panels",
    "load_papertrack_returns",
    "overnight_etf_book",
    "pead_neutral_weights",
    "register_confirmed",
    "run_track",
    "us_diversified_book",
    "write_paper_returns",
]
