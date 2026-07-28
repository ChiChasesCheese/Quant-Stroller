"""Research should conform by DEFAULT, not by crossing a gate.

The registry + seal make a non-conforming book unrunnable, which is necessary but is still a
wall: research is written in one shape and must be REWRITTEN to trade. That rewrite is where
tonight's divergence came from -- the live strategy was a second implementation, and nothing
made it agree with the first.

The shapes differ for a real reason, not by accident:

    research   SignalFn = (bundle) -> DataFrame          # whole history at once, vectorised
    execution  WeightFn = (panel, asof, field) -> dict   # one moment, structurally causal

The research form CAN see the future; the execution form cannot. So the adapter must not just
reshape -- it must prove the reshaped signal is the same signal, which is only true if the
research function was causal to begin with. A vectorised signal that peeks produces different
values once it is fed only history, and that difference is the whole point of checking.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest


def _bundle(n: int = 120, seed: int = 4) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2024-01-02", periods=n, tz="UTC")
    close = pd.DataFrame(
        {c: 100 * np.cumprod(1 + rng.normal(0.0004, 0.01, n)) for c in ("AAA", "BBB", "CCC")},
        index=idx,
    )
    return {"close": close}


def _causal_momentum(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """A well-behaved research signal: every row uses only data at or before that row."""
    c = bundle["close"]
    mom = c.pct_change(21, fill_method=None)
    return mom.rank(axis=1, pct=True).fillna(0.0)


def _peeking_signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """The failure mode the adapter must catch: a shift(-1) is invisible in a vectorised
    backtest's shape but is tomorrow's information."""
    c = bundle["close"]
    fwd = c.pct_change(21, fill_method=None).shift(-1)
    return fwd.rank(axis=1, pct=True).fillna(0.0)


def test_a_causal_research_signal_becomes_a_book_weight_fn_unchanged() -> None:
    """Conformance for free: no rewriting, so nothing to diverge."""
    from quant.strategy.research_adapter import as_weight_fn

    bundle = _bundle()
    weight_fn = as_weight_fn(_causal_momentum, top_n=2)
    asof = bundle["close"].index[-1]

    weights = weight_fn(bundle, asof, "close")
    assert weights is not None
    assert len(weights) == 3 and sum(weights.values()) == pytest.approx(1.0)
    assert sum(1 for w in weights.values() if w > 0) == 2


def test_a_peeking_research_signal_is_caught_when_it_is_made_causal() -> None:
    """The check that earns the adapter its keep. Reshaping alone would silently produce a
    DIFFERENT signal from the one the research measured -- and a strategy trading a signal
    nobody measured is exactly what the contract exists to prevent."""
    from quant.strategy.research_adapter import assert_causal

    bundle = _bundle()
    assert_causal(_causal_momentum, bundle)  # no raise

    with pytest.raises(ValueError, match="future"):
        assert_causal(_peeking_signal, bundle)


def test_warmup_returns_none_so_the_book_keeps_its_current_targets() -> None:
    from quant.strategy.research_adapter import as_weight_fn

    bundle = _bundle(n=5)
    weight_fn = as_weight_fn(_causal_momentum, top_n=2)
    assert weight_fn(bundle, bundle["close"].index[-1], "close") is None
