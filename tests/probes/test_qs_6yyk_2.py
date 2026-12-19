"""The whole ``quant.data.feed`` package retired (qs-6yyk.2, shrink epic qs-6yyk).

Evidence (audit D1 + X12, PROBED): the only ``FeedTransport`` implementation is
``feed/replay.py::ReplayTransport`` (a test double); the only ``LiveFeed`` implementation is
``ReconnectingFeed``; inbound references from src/research/scripts are 0 (only 5 files in
``tests/data/feed/`` consume it); runtime probe -- 9 production entry points load 200 quant
modules, and ``quant.data.feed`` is not among them; ``execution/engine.py`` (``LiveEngine``,
ADR-0010 KEEP) does not import feed; ``docs/architecture/live-and-event-driven.md`` states "no
vendor transport in the repo"; ADR-0008 classes the L1 feed handler as native to Nautilus
``DataClient``. ``feed/marks.py::FeedMarks`` is "shaped for LiveHeartbeat.run" but
``execution/heartbeat.py`` never imports it -- it retires with the package (the fate of
heartbeat itself is another ticket, qs-6yyk.26; this probe does not touch
``quant.execution.heartbeat``).

This is the wrap-up probe of a task ticket, not a bug probe: red then green within the same PR,
so **no** xfail marker -- its role is a permanent regression guard (if anyone adds
``quant.data.feed`` back, it goes red immediately).

The positive control pins "the probe measures the feed package, not quant.data as a whole":
``quant.data.base.DataSource`` / ``quant.execution.engine.LiveEngine`` /
``quant.execution.heartbeat`` are still importable.
"""

from __future__ import annotations

from importlib.util import find_spec


def test_feed_package_is_gone() -> None:
    assert find_spec("quant.data.feed") is None, (
        "quant.data.feed should have been retired (zero vendor transports, zero src consumers, see qs-6yyk.2)"
    )


def test_feed_submodules_are_gone() -> None:
    # find_spec() raises ModuleNotFoundError (rather than returning None) when the
    # *parent* package is already absent -- which is exactly the retired state here.
    for module in (
        "quant.data.feed.base",
        "quant.data.feed.events",
        "quant.data.feed.marks",
        "quant.data.feed.reconnect",
        "quant.data.feed.replay",
        "quant.data.feed.sequencer",
    ):
        try:
            spec = find_spec(module)
        except ModuleNotFoundError:
            spec = None
        assert spec is None, f"{module} should have retired together with quant.data.feed"


def test_data_front_door_no_longer_exports_feed_names() -> None:
    import quant.data as data

    retired = {
        "LiveFeed",
        "FeedTransport",
        "ReconnectingFeed",
        "ReplayFeed",
        "ReplayTransport",
        "FeedMarks",
        "FeedSequencer",
        "FeedGap",
        "pump_marks",
    }
    assert retired.isdisjoint(set(data.__all__))
    assert not any(hasattr(data, name) for name in retired)


def test_surviving_data_front_door_still_importable_positive_control() -> None:
    """Positive control: the same criterion applied to a surviving module must say "present" --
    proving the probe measures feed, not spelling.
    """
    assert find_spec("quant.data.base") is not None
    assert find_spec("quant.data.tick") is not None  # sibling typed family, unaffected

    from quant.data import DataSource, load_bars

    assert DataSource is not None
    assert callable(load_bars)


def test_live_engine_still_importable_positive_control() -> None:
    """execution/engine.py (LiveEngine, ADR-0010 KEEP) never imports feed and is unaffected by this
    ticket.
    """
    from quant.execution.engine import LiveEngine

    assert LiveEngine is not None


def test_heartbeat_still_importable_positive_control() -> None:
    """FeedMarks retires with the package, but the fate of execution/heartbeat.py itself is another
    ticket (qs-6yyk.26); not touched.
    """
    import quant.execution.heartbeat as heartbeat

    assert heartbeat is not None
