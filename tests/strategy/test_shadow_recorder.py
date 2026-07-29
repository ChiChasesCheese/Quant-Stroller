"""ShadowRecorder -- a :class:`~quant.strategy.book_strategy.BookStrategy` variant that decides
but never trades (qs-x7u0).

Hermetic throughout: bars are hand-built ``SimpleNamespace`` objects fed straight into
``on_bar``/``_decide`` -- the same pattern ``tests/strategy/test_book_strategy.py`` already uses
to exercise ``_decide`` without a running ``TradingNode``. No sandbox connection, no network:
that is a manual runbook (see ``quant.papertrack.shadow``'s module docstring), not a unit test.
"""

from __future__ import annotations

import importlib.util
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest

from quant.papertrack.books import BOOK_REGISTRY

requires_nautilus = pytest.mark.skipif(
    importlib.util.find_spec("nautilus_trader") is None, reason="nautilus_trader not installed"
)
pytestmark = requires_nautilus


def _fake_bar(
    bar_type: object,
    ts_event: int,
    *,
    o: float = 100.0,
    h: float = 101.0,
    lo: float = 99.0,
    c: float = 100.5,
    v: float = 1000.0,
) -> object:
    return SimpleNamespace(
        bar_type=bar_type, ts_event=ts_event, open=o, high=h, low=lo, close=c, volume=v
    )


def _build_shadow(name: str, on_decision: Any) -> tuple[Any, list[object]]:
    from nautilus_trader.model.data import BarType

    from quant.backtest.nautilus_engine import _instrument_for
    from quant.papertrack.books import certify_book
    from quant.strategy.shadow_recorder import ShadowRecorder

    spec = BOOK_REGISTRY[name]()
    token = certify_book(spec)
    instruments = {code: _instrument_for(f"{spec.market}.{code}") for code in spec.universe}
    bar_types = [BarType.from_str(f"{ins.id}-1-DAY-LAST-EXTERNAL") for ins in instruments.values()]
    venue = next(iter(instruments.values())).id.venue
    strategy = ShadowRecorder(token, bar_types=bar_types, venue=venue, on_decision=on_decision)
    return strategy, bar_types


@pytest.mark.parametrize("name", sorted(BOOK_REGISTRY))
def test_every_registered_book_builds_a_shadow_recorder(name: str) -> None:
    """Universal form of the contract, mirroring ``test_book_strategy``'s own universal test:
    ANY book registered tomorrow must be drivable by ``ShadowRecorder`` with zero per-book code."""
    strategy, _ = _build_shadow(name, on_decision=lambda *_a: None)
    assert strategy is not None


def test_on_decision_forwards_to_the_injected_callback() -> None:
    """The recorded tuple is exactly ``(moment_utc, mark_field, weights)`` -- the same three
    values, same order, as ``quant.experiment.replay_decisions.Decision``'s fields."""
    name = sorted(BOOK_REGISTRY)[0]
    seen: list[tuple[object, object, object]] = []
    strategy, _ = _build_shadow(name, on_decision=lambda m, f, w: seen.append((m, f, w)))

    moment = pd.Timestamp("2023-01-03", tz="UTC")
    strategy._on_decision(moment, "close", None)
    strategy._on_decision(moment, "open", {"AAA": 0.5})

    assert seen == [(moment, "close", None), (moment, "open", {"AAA": 0.5})]


def test_rebalance_is_a_no_op_never_touches_the_portfolio() -> None:
    """The structural guarantee: ``_rebalance`` is REPLACED, not gated. The inherited
    ``BookStrategy._rebalance`` would read ``self.portfolio``/``self._equity()`` here -- neither
    is wired on a bare, unregistered strategy object, so touching either would raise. Getting
    ``None`` back with no exception proves ``ShadowRecorder``'s own override ran instead."""
    strategy, _ = _build_shadow("overnight_etf", on_decision=lambda *_a: None)
    assert strategy._rebalance({"SPY": 0.5, "QQQ": 0.5}) is None


def test_market_raises_if_ever_called_directly() -> None:
    """Defense in depth: even a direct call to ``_market`` -- bypassing ``_decide``/
    ``_rebalance`` entirely -- must refuse rather than submit."""
    strategy, _ = _build_shadow("overnight_etf", on_decision=lambda *_a: None)
    with pytest.raises(AssertionError, match=r"ShadowRecorder\._market must never be called"):
        strategy._market("SPY", side=None, qty=100.0, lot=1.0)


def test_decide_records_but_never_submits_an_order() -> None:
    """End-to-end through the real ``_decide`` path (the one ``on_start``'s timer calls).

    ``overnight_etf_book``'s ``weights()`` closure returns ``{}`` (flatten) for the "open" field
    UNCONDITIONALLY -- see ``quant.papertrack.books.overnight_etf_book`` -- so two days of bars
    (enough for ``_decide``'s own "every instrument has history" guard) already produce a REAL,
    non-``None`` decision without needing the book's 40-day warm-up window to clear. That lets
    this test prove the "no order, ever" claim against an ACTUAL non-trivial decision, not just
    the warm-up ``None`` case ``test_book_strategy.py::TestOnDecisionHook`` already covers.
    """
    seen: list[tuple[object, object, object]] = []
    strategy, bar_types = _build_shadow(
        "overnight_etf", on_decision=lambda m, f, w: seen.append((m, f, w))
    )

    def _boom(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("submit_order must never be called on a ShadowRecorder")

    strategy.submit_order = _boom  # type: ignore[method-assign]

    day0 = pd.Timestamp("2023-01-01", tz="UTC").value
    one_day_ns = 86_400_000_000_000
    for day in range(2):
        ts = int(day0 + day * one_day_ns)
        for bt in bar_types:
            strategy.on_bar(_fake_bar(bt, ts))
    strategy._decide("open")

    assert len(seen) == 1
    _moment, field, weights = seen[0]
    assert field == "open"
    assert weights == {}  # overnight_etf's "open" moment always flattens -- a REAL decision
