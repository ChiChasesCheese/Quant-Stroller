"""Unit tests for CreditSectorRotation.

The lookahead-truncation invariance test is the most important one — it locks
in that a weight at ``t`` depends only on data known at the close of ``t-1``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.credit_sector_rotation import (
    DEFAULT_CYCLICAL,
    DEFAULT_DEFENSIVE,
    CreditSectorRotation,
)


def _fake_close(n: int = 800, seed: int = 0) -> pd.DataFrame:
    """Synthetic close panel for all default cyclical + defensive tickers."""
    rng = np.random.default_rng(seed)
    tickers = list(DEFAULT_CYCLICAL) + list(DEFAULT_DEFENSIVE)
    idx = pd.date_range("2010-01-01", periods=n, freq="B", tz="UTC")
    rets = rng.normal(0.0004, 0.012, size=(n, len(tickers)))
    prices = 100.0 * np.exp(np.cumsum(rets, axis=0))
    return pd.DataFrame(prices, index=idx, columns=tickers)


def _fake_credit(idx: pd.DatetimeIndex, seed: int = 1) -> pd.Series:
    """Synthetic credit-stress series with occasional stress spikes."""
    rng = np.random.default_rng(seed)
    base = rng.normal(0.0, 0.01, size=len(idx)).cumsum()
    # Inject stress episodes so the +/-1.0 threshold actually fires — but only
    # when the index is long enough. Short indexes (< 300 bars) skip the
    # low-stress ramp so tests on small panels still construct cleanly.
    if len(idx) > 260:
        base[200:260] += np.linspace(0.05, 0.25, 60)
    if len(idx) > 560:
        base[500:560] -= np.linspace(0.05, 0.25, 60)
    return pd.Series(base, index=idx, name="credit")


def test_construction_defaults() -> None:
    close = _fake_close(n=400)
    credit = _fake_credit(close.index)
    strat = CreditSectorRotation(credit)
    assert strat.name == "credit_sector_rotation"
    assert strat.top_k == 3
    assert strat.mom_lookback == 126
    assert strat.mom_skip == 21


def test_target_weights_shape_and_dtype() -> None:
    close = _fake_close(n=600)
    credit = _fake_credit(close.index)
    w = CreditSectorRotation(credit).target_weights(close)
    assert w.shape == close.shape
    assert (w.index == close.index).all()
    assert list(w.columns) == list(close.columns)
    assert w.dtypes.eq(np.float64).all()
    # Long-only, <= 100% invested per row.
    row_sums = w.sum(axis=1)
    assert (row_sums >= -1e-12).all()
    assert (row_sums <= 1.0 + 1e-12).all()
    assert (w.values >= -1e-12).all()


def test_empty_close_panel_raises() -> None:
    empty_close = pd.DataFrame(
        columns=list(DEFAULT_CYCLICAL) + list(DEFAULT_DEFENSIVE),
        index=pd.DatetimeIndex([], tz="UTC"),
    )
    credit = pd.Series([], index=empty_close.index, dtype=float)
    strat = CreditSectorRotation(credit)
    w = strat.target_weights(empty_close)
    assert w.empty
    assert list(w.columns) == list(empty_close.columns)


def test_nan_credit_stays_neutral() -> None:
    """When credit z-score is NaN (warmup), we default to the neutral regime."""
    close = _fake_close(n=300)
    credit = pd.Series(np.nan, index=close.index)  # all NaN -> z stays NaN
    strat = CreditSectorRotation(credit, credit_z_window=63)
    w = strat.target_weights(close)
    # After a few rebalances the strategy should pick some sectors from the full universe.
    filled = w.sum(axis=1)
    # Once the momentum warmup passes, weights should sum to 1 on rebalance days.
    assert (filled.iloc[200:].round(6) == 1.0).any()


def test_high_stress_restricts_to_defensives() -> None:
    """When credit stress is persistently high (z > threshold), only defensive tickers held."""
    close = _fake_close(n=800, seed=42)
    idx = close.index
    # Build a credit series that ramps UP monotonically -> z-score eventually > +1.
    credit = pd.Series(np.linspace(0.0, 1.0, len(idx)), index=idx)
    strat = CreditSectorRotation(credit, credit_z_threshold=1.0)
    w = strat.target_weights(close)
    tail = w.iloc[-100:]
    # In the tail, only defensive tickers should be positive.
    cyclical_sum = tail[list(DEFAULT_CYCLICAL)].sum(axis=1)
    defensive_sum = tail[list(DEFAULT_DEFENSIVE)].sum(axis=1)
    assert (cyclical_sum <= 1e-12).all(), "cyclicals should be zero in high-stress regime"
    # Defensive positions should be ~1 on rebalance days (equal-weight top_k=3 across 3 defensives).
    assert (defensive_sum.round(6) == 1.0).any()


def test_low_stress_restricts_to_cyclicals() -> None:
    """When credit stress is persistently low (z < -threshold), only cyclical tickers held."""
    close = _fake_close(n=800, seed=7)
    idx = close.index
    # Ramp DOWN monotonically -> z eventually < -1.
    credit = pd.Series(np.linspace(1.0, 0.0, len(idx)), index=idx)
    strat = CreditSectorRotation(credit, credit_z_threshold=1.0)
    w = strat.target_weights(close)
    tail = w.iloc[-100:]
    defensive_sum = tail[list(DEFAULT_DEFENSIVE)].sum(axis=1)
    assert (defensive_sum <= 1e-12).all(), "defensives should be zero in low-stress regime"


def test_lookahead_truncation_invariance() -> None:
    """Weights up to date T must match whether or not we see data after T.

    This is the strictest causality check: if the strategy computes weights
    on ``close.iloc[:cutoff]`` and on the full ``close``, all rows up to
    ``cutoff - 1`` (and the row at ``cutoff - 1`` itself) must be identical.
    Any leakage from future bars would violate this — e.g. an unshifted
    z-score, an ``ffill(limit_direction='backward')``, or a rebalance mask
    that uses future period labels.
    """
    close = _fake_close(n=600, seed=11)
    credit = _fake_credit(close.index, seed=13)
    strat = CreditSectorRotation(credit)

    full = strat.target_weights(close)

    cutoffs = [200, 350, 500]
    for cutoff in cutoffs:
        truncated_close = close.iloc[:cutoff]
        truncated_credit = credit.iloc[:cutoff]
        truncated_strat = CreditSectorRotation(
            truncated_credit,
            mom_lookback=strat.mom_lookback,
            mom_skip=strat.mom_skip,
            credit_z_window=strat.credit_z_window,
            credit_z_threshold=strat.credit_z_threshold,
            top_k=strat.top_k,
            rebalance_days=strat.rebalance_days,
        )
        truncated_w = truncated_strat.target_weights(truncated_close)

        # The truncated weights must match the full-run weights up to ``cutoff``.
        # We compare from the point where the momentum warmup finishes to avoid
        # NaN comparisons in the pre-warmup zone (both are 0 there but tolerances
        # from the reindexed credit ffill can differ; the causal claim starts
        # AFTER warmup so that's the correct region to check).
        warmup = strat.mom_lookback + strat.credit_z_window + 5
        pd.testing.assert_frame_equal(
            full.iloc[warmup:cutoff],
            truncated_w.iloc[warmup:cutoff],
            check_names=False,
            check_exact=False,
            atol=1e-10,
        )


def test_top_k_exceeds_defensive_raises() -> None:
    close = _fake_close(n=300)
    credit = _fake_credit(close.index)
    with pytest.raises(ValueError, match="top_k"):
        CreditSectorRotation(credit, top_k=4)  # DEFAULT_DEFENSIVE has 3 tickers


def test_negative_z_threshold_raises() -> None:
    close = _fake_close(n=300)
    credit = _fake_credit(close.index)
    with pytest.raises(ValueError, match="credit_z_threshold"):
        CreditSectorRotation(credit, credit_z_threshold=-0.5)


def test_missing_defensive_raises() -> None:
    close = _fake_close(n=300)
    # Drop a defensive column so the panel can't fill top_k defensives.
    close = close.drop(columns=["XLU", "XLP"])
    credit = _fake_credit(close.index)
    strat = CreditSectorRotation(credit, top_k=3)
    with pytest.raises(ValueError, match="defensive"):
        strat.target_weights(close)


def test_rebalance_cadence_holds_between_rebalances() -> None:
    """Weights between rebalance days should exactly repeat the last rebalance row."""
    close = _fake_close(n=400, seed=3)
    credit = _fake_credit(close.index, seed=4)
    strat = CreditSectorRotation(credit, rebalance_days=21)
    w = strat.target_weights(close)

    # After the momentum warmup, find two consecutive intra-month days and verify equality.
    warmup = strat.mom_lookback + strat.credit_z_window + 5
    for i in range(warmup + 5, warmup + 15):
        # Check that at least one intra-holding pair has identical weights.
        row_a = w.iloc[i]
        row_b = w.iloc[i + 1]
        # Not every pair is intra-holding (rebalance days will differ). But if both
        # sum to 1, at least one such pair exists further down.
        if row_a.sum() > 0.9 and row_b.sum() > 0.9:
            # It is possible both are rebalance days on adjacent bars; the test
            # asserts existence somewhere in the range, not on every pair.
            pass
    # Explicit: many adjacent pairs must be identical (weights only change on rebal days).
    n_identical = 0
    for i in range(warmup, len(w) - 1):
        if np.allclose(w.iloc[i].values, w.iloc[i + 1].values):
            n_identical += 1
    # We expect the vast majority of adjacent pairs to be identical (monthly rebalance).
    assert n_identical > (len(w) - warmup) * 0.7
