"""quant.papertrack.shadow -- build_shadow_node assembly (qs-x7u0).

Scope, stated the same way ``tests/execution/test_trading_node.py`` states qs-lve.17's own:
these tests prove the node ASSEMBLES -- a certified book's :class:`ShadowRecorder` reaches the
trader, and decisions it evaluates reach the injected
:class:`~quant.experiment.replay_decisions.DecisionRecorder`, persisted to disk. Actually running
the node against a real feed (``node.run()``) needs a real data client and venue credentials --
the manual runbook :mod:`quant.papertrack.shadow`'s own module docstring describes, not exercised
here.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

requires_nautilus = pytest.mark.skipif(
    importlib.util.find_spec("nautilus_trader") is None, reason="nautilus_trader not installed"
)
pytestmark = requires_nautilus


def _fake_bar(bar_type: object, ts_event: int) -> object:
    return SimpleNamespace(
        bar_type=bar_type,
        ts_event=ts_event,
        open=100.0,
        high=101.0,
        low=99.0,
        close=100.5,
        volume=1000.0,
    )


def test_build_shadow_node_assembles_with_the_recorder_wired() -> None:
    from quant.papertrack.shadow import build_shadow_node

    node, recorder = build_shadow_node("overnight_etf", venue="XNAS")
    try:
        assert node.trader.strategies()  # our ShadowRecorder reached the trader
        assert node.is_built
        assert recorder.book == "overnight_etf"
        assert recorder.sequence().decisions == ()  # nothing evaluated yet
    finally:
        node.dispose()


def test_build_shadow_node_wires_decisions_all_the_way_to_the_recorder(tmp_path: Path) -> None:
    """Without a real feed: drive the registered strategy's ``_decide`` directly (mirrors
    ``tests/strategy/test_shadow_recorder.py``'s own hermetic pattern) and confirm the decision
    reaches ``recorder``, persisted to ``log_path``."""
    from quant.experiment.replay_decisions import read_jsonl
    from quant.papertrack.shadow import build_shadow_node

    log_path = tmp_path / "shadow.jsonl"
    node, recorder = build_shadow_node("overnight_etf", venue="XNAS", log_path=log_path)
    try:
        strategy = node.trader.strategies()[0]

        day0 = pd.Timestamp("2023-01-01", tz="UTC").value
        one_day_ns = 86_400_000_000_000
        for day in range(2):
            ts = int(day0 + day * one_day_ns)
            for bt in strategy._bar_types:
                strategy.on_bar(_fake_bar(bt, ts))
        strategy._decide("open")

        assert len(recorder.sequence().decisions) == 1
        assert log_path.exists()
        loaded = read_jsonl(log_path)
        assert loaded.decisions == recorder.sequence().decisions
        assert loaded.book == "overnight_etf"
    finally:
        node.dispose()


def test_unknown_book_is_refused() -> None:
    from quant.papertrack.shadow import build_shadow_node

    with pytest.raises(ValueError, match="unknown book"):
        build_shadow_node("nonexistent_book", venue="XNAS")
