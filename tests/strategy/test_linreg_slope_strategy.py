"""Spec for ``LinregSlopeStrategy`` — the single-instrument slope trend rule.

Mirrors ``tests/strategy/test_bb_reversion.py``'s shape: deterministic synthetic bars whose
regime is known by construction, then assertions about *when* the state flips rather than
about how many trades came out. The state (in while slope > 0) is the contract, so the
tests pin entries/exits as transitions of that state and pin the R² filter as something
that flattens rather than flips.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.linreg_slope import LinregSlopeStrategy

_W = 10


def _bars(close: np.ndarray) -> pd.DataFrame:
    idx = pd.date_range("2020-01-01", periods=len(close), freq="B", tz="UTC")
    return pd.DataFrame(
        {
            "ts": idx,
            "open": close,
            "high": close * 1.001,
            "low": close * 0.999,
            "close": close,
            "volume": 1e6,
        }
    )


def _v_shape(up: int = 40, down: int = 40) -> np.ndarray:
    """Clean rise then a clean fall — one long window, one flat/short window."""
    return np.concatenate([100.0 + np.arange(up), 100.0 + up - np.arange(1, down + 1)])


def test_a_rising_leg_produces_exactly_one_entry_and_the_fall_closes_it() -> None:
    sig = LinregSlopeStrategy(window=_W).signals(_bars(_v_shape()))

    assert sig.long_entries.sum() == 1
    assert sig.long_exits.sum() == 1
    entry = int(np.flatnonzero(sig.long_entries.to_numpy())[0])
    exit_ = int(np.flatnonzero(sig.long_exits.to_numpy())[0])
    # first full window ends at bar W-1, and the whole window is rising by then
    assert entry == _W - 1
    assert exit_ > 40  # only after the turn has filled enough of the window to flip the sign


def test_the_slope_turns_before_price_returns_to_the_entry_level() -> None:
    """The selling point of the rule: a fitted line rolls over mid-decline, it does not
    wait for the price to cross back through where the position was opened."""
    close = _v_shape()
    sig = LinregSlopeStrategy(window=_W).signals(_bars(close))

    exit_ = int(np.flatnonzero(sig.long_exits.to_numpy())[0])
    entry = int(np.flatnonzero(sig.long_entries.to_numpy())[0])
    assert close[exit_] > close[entry]


def test_no_state_before_the_first_full_window() -> None:
    sig = LinregSlopeStrategy(window=_W).signals(_bars(_v_shape()))

    assert not sig.long_entries.iloc[: _W - 1].any()
    assert not sig.long_exits.iloc[: _W - 1].any()


def test_short_side_is_off_unless_asked_for() -> None:
    bars = _bars(_v_shape())

    assert LinregSlopeStrategy(window=_W).signals(bars).short_entries is None

    shorted = LinregSlopeStrategy(window=_W, allow_short=True).signals(bars)
    assert shorted.short_entries is not None
    assert shorted.short_entries.sum() == 1
    assert shorted.short_exits is not None


def test_the_r2_filter_flattens_a_noisy_window_instead_of_flipping_it() -> None:
    """Noise still has a definite slope sign — that is the rule's weakness. A high R²
    floor must remove those entries, and must not manufacture short entries in their
    place (the state simply becomes 'none')."""
    rng = np.random.default_rng(11)
    close = 100.0 * np.exp(np.cumsum(rng.normal(0, 0.01, 300)))
    bars = _bars(close)

    unfiltered = LinregSlopeStrategy(window=20, allow_short=True).signals(bars)
    filtered = LinregSlopeStrategy(window=20, allow_short=True, r2_min=0.9).signals(bars)

    assert filtered.long_entries.sum() < unfiltered.long_entries.sum()
    assert filtered.short_entries is not None
    assert unfiltered.short_entries is not None
    assert filtered.short_entries.sum() <= unfiltered.short_entries.sum()


def test_signals_are_causal() -> None:
    """Deleting the tail must not change any earlier entry/exit — the property the
    ``truncation_invariance`` gate enforces on the research path."""
    close = _v_shape(60, 60)
    strat = LinregSlopeStrategy(window=_W, allow_short=True)
    full = strat.signals(_bars(close))
    trunc = strat.signals(_bars(close[:-30]))

    pd.testing.assert_series_equal(
        full.long_entries.iloc[: len(trunc.long_entries)], trunc.long_entries
    )
    pd.testing.assert_series_equal(full.long_exits.iloc[: len(trunc.long_exits)], trunc.long_exits)


def _valley(down: int = 40, up: int = 60) -> np.ndarray:
    """Fall then rise — the shape the breakout rule needs, because only a negative→positive
    slope flip arms the long level. A pure up-then-down V never arms anything."""
    return np.concatenate([100.0 - np.arange(down), 100.0 - down + np.arange(1, up + 1)])


def test_the_breakout_variant_enters_later_than_the_sign_variant() -> None:
    """Same window, same bars: the confirmed rule cannot be in before the sign rule, because
    its entry needs a price break that happens after the flip that the sign rule trades."""
    close = _valley()
    bars = _bars(close)

    sign_first = int(np.flatnonzero(LinregSlopeStrategy(window=_W).signals(bars).long_entries)[0])
    brk = LinregSlopeStrategy(window=_W, confirm="breakout").signals(bars)
    brk_entries = np.flatnonzero(brk.long_entries.to_numpy())

    assert len(brk_entries) >= 1
    assert int(brk_entries[0]) > sign_first


def test_an_unknown_confirmation_mode_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown confirm"):
        LinregSlopeStrategy(window=_W, confirm="pullback")  # type: ignore[arg-type]


def test_the_breakout_signals_are_causal() -> None:
    close = _valley()
    strat = LinregSlopeStrategy(window=_W, allow_short=True, confirm="breakout")
    full = strat.signals(_bars(close))
    trunc = strat.signals(_bars(close[:-30]))

    pd.testing.assert_series_equal(
        full.long_entries.iloc[: len(trunc.long_entries)], trunc.long_entries
    )
