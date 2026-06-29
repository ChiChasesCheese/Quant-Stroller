"""engine_for factory picks the canonical engine by role."""

from __future__ import annotations

import pytest

from quant.backtest import VectorEngine, engine_for


def test_research_returns_vector_engine() -> None:
    assert isinstance(engine_for("research"), VectorEngine)
    assert isinstance(engine_for(), VectorEngine)  # default


def test_research_passes_kwargs() -> None:
    eng = engine_for("research", session_aware=True)
    assert isinstance(eng, VectorEngine)
    assert eng.session_aware is True


def test_unknown_mode_raises() -> None:
    with pytest.raises(ValueError):
        engine_for("nope")


def test_e2e_returns_nautilus_when_available() -> None:
    pytest.importorskip("nautilus_trader")
    from quant.backtest.nautilus_engine import NautilusEngine

    assert isinstance(engine_for("e2e"), NautilusEngine)
