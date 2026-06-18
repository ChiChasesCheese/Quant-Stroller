"""Unit tests for CointPairsRotation.

Test contract (per CLAUDE.md):
  - construction validation
  - dtype/shape preservation on the wide close panel
  - causality: weights at bar t never depend on close[t+1]
  - degenerate inputs (constant prices, NaN-heavy, uncorrelated pair)
    do not crash and do not generate signals
  - against a synthetic cointegrated pair with a known dislocation,
    the strategy rotates into the cheap leg
  - rejection of non-2-column panels (interface contract)
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.coint_pairs_rotation import CointPairsRotation


def _wide(close_a: np.ndarray, close_b: np.ndarray, label: str = "AB") -> pd.DataFrame:
    n = len(close_a)
    assert len(close_b) == n
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame({label[0]: close_a, label[1]: close_b}, index=idx, dtype=float)


# -------------------- construction / interface tests --------------------


def test_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        CointPairsRotation(window=5)
    with pytest.raises(ValueError):
        CointPairsRotation(entry_z=0.0)
    with pytest.raises(ValueError):
        CointPairsRotation(exit_z=-0.1)
    with pytest.raises(ValueError):
        CointPairsRotation(entry_z=1.0, exit_z=1.5)
    with pytest.raises(ValueError):
        CointPairsRotation(entry_z=1.0, exit_z=1.0)
    with pytest.raises(ValueError):
        CointPairsRotation(min_corr=1.5)


def test_rejects_wrong_column_count() -> None:
    strat = CointPairsRotation()
    idx = pd.date_range("2020-01-01", periods=100, freq="D", tz="UTC")
    one_col = pd.DataFrame({"A": np.linspace(1, 2, 100)}, index=idx)
    three_col = pd.DataFrame({"A": np.ones(100), "B": np.ones(100), "C": np.ones(100)}, index=idx)
    with pytest.raises(ValueError):
        strat.target_weights(one_col)
    with pytest.raises(ValueError):
        strat.target_weights(three_col)


# -------------------- degenerate inputs --------------------


def test_no_signal_on_constant_prices() -> None:
    """Both legs flat → spread variance is zero → no entries."""
    strat = CointPairsRotation(window=30, entry_z=1.5, exit_z=0.5, min_corr=0.0)
    n = 200
    close = _wide(np.full(n, 100.0), np.full(n, 50.0))
    w = strat.target_weights(close)
    assert w.shape == close.shape
    assert (w.sum().sum()) == 0.0


def test_handles_short_input() -> None:
    """Series shorter than window → all-zero weights, no crash."""
    strat = CointPairsRotation(window=60, entry_z=1.5, exit_z=0.5)
    n = 30
    close = _wide(
        100 + np.cumsum(np.random.default_rng(0).normal(0, 1, n)),
        50 + np.cumsum(np.random.default_rng(1).normal(0, 0.5, n)),
    )
    w = strat.target_weights(close)
    assert w.shape == close.shape
    assert (w.sum().sum()) == 0.0


def test_handles_leading_nan() -> None:
    """Leading NaNs (asset-not-listed) must not crash and must produce 0
    weights in the NaN region."""
    rng = np.random.default_rng(7)
    n = 400
    a = 100 + np.cumsum(rng.normal(0, 1, n))
    b = 0.5 * a + np.cumsum(rng.normal(0, 0.3, n))
    a[:80] = np.nan
    b[:80] = np.nan
    close = _wide(a, b)
    strat = CointPairsRotation(window=60)
    w = strat.target_weights(close)
    assert w.iloc[:80].abs().sum().sum() == 0.0


def test_uncorrelated_pair_stays_mostly_flat() -> None:
    """When the cointegration filter rejects (corr below threshold), the
    strategy must spend most of its time flat."""
    rng = np.random.default_rng(11)
    n = 800
    # Two random walks with no shared driver — correlation should hover near 0.
    a = 100 + np.cumsum(rng.normal(0, 1, n))
    b = 100 + np.cumsum(rng.normal(0, 1, n))
    close = _wide(a, b)
    strat = CointPairsRotation(window=60, entry_z=1.5, exit_z=0.5, min_corr=0.8)
    w = strat.target_weights(close)
    invested = (w.sum(axis=1) > 0).mean()
    # Should rarely be invested — the high correlation filter rejects.
    assert invested < 0.15


# -------------------- causality --------------------


def test_no_lookahead() -> None:
    """Weights at any bar t must be invariant to future data. Verify by
    truncating the input and comparing the prefix of the wide output."""
    rng = np.random.default_rng(13)
    n = 500
    # Construct a cointegrated pair so we will actually generate trades.
    common = np.cumsum(rng.normal(0, 1, n))
    a = 100 + common + rng.normal(0, 0.3, n)
    b = 50 + 0.5 * common + rng.normal(0, 0.2, n)
    full = _wide(a, b)
    short = full.iloc[:380].copy()

    strat = CointPairsRotation(window=40, entry_z=1.5, exit_z=0.4, min_corr=0.5)
    w_full = strat.target_weights(full).iloc[:380].reset_index(drop=True)
    w_short = strat.target_weights(short).reset_index(drop=True)
    pd.testing.assert_frame_equal(w_full, w_short, check_names=False)


# -------------------- correctness against synthetic regime --------------------


def test_signal_fires_on_dislocation() -> None:
    """Cointegrated pair where A spikes anomalously above its equilibrium
    relationship to B → the strategy must rotate into B (the cheap leg)."""
    rng = np.random.default_rng(17)
    n = 400
    common = np.cumsum(rng.normal(0, 1, n))
    a = 100 + common + rng.normal(0, 0.2, n)
    b = 50 + 0.5 * common + rng.normal(0, 0.1, n)
    # Inject a synthetic dislocation: A spikes up over the last 30 bars,
    # B continues normally.  Spread = log(A) - β log(B) should explode
    # positive → strategy goes long B.
    a[-30:] = a[-30:] * np.linspace(1.0, 1.10, 30)
    close = _wide(a, b)
    strat = CointPairsRotation(window=60, entry_z=1.5, exit_z=0.5, min_corr=0.5)
    w = strat.target_weights(close)
    # In the dislocation region, the strategy should at some point hold B.
    last_30 = w.iloc[-30:]
    assert (last_30["B"] > 0).any(), "expected at least one bar long the cheap leg B"


def test_exit_zone_clears_position() -> None:
    """Once the spread mean-reverts inside the exit band, weights drop to zero."""
    rng = np.random.default_rng(19)
    n = 500
    common = np.cumsum(rng.normal(0, 1, n))
    a = 100 + common + rng.normal(0, 0.2, n)
    b = 50 + 0.5 * common + rng.normal(0, 0.1, n)
    # Big positive shock to A in the middle, then full reversion.
    bump_start, bump_end = 200, 230
    a[bump_start:bump_end] *= 1.08
    close = _wide(a, b)
    strat = CointPairsRotation(window=60, entry_z=1.5, exit_z=0.3, min_corr=0.5)
    w = strat.target_weights(close)
    # After the shock has fully reverted (say, by t=320), the position should
    # be flat for at least one bar in the final stretch.
    tail = w.iloc[350:]
    assert (tail.sum(axis=1) == 0.0).any()


def test_hysteresis_band_holds_position() -> None:
    """In the band exit_z < |z| < entry_z, weights must not flip; they ffill
    the prior decision. Constructed with a slow drift through that band."""
    # Deterministic monotonic drift in A relative to B → z slides upward smoothly.
    n = 300
    t = np.arange(n)
    common = np.cumsum(np.sin(t / 7.0))  # smooth deterministic-ish path
    a = 100 + common
    b = 100 + 0.5 * common
    # Inject a sustained dislocation that decays linearly.
    a = a + np.r_[np.zeros(150), np.linspace(2.0, 0.1, n - 150)]
    close = _wide(a, b)
    strat = CointPairsRotation(window=40, entry_z=2.0, exit_z=0.5, min_corr=0.5)
    w = strat.target_weights(close)
    # Within any reasonably long run inside the band, the state should be
    # approximately piecewise constant.  We can check that the per-bar
    # change-rate of the long-B leg is well below 100%.
    flips = w["B"].diff().abs().sum()
    assert flips <= 4.0, f"too many regime flips ({flips}); hysteresis is broken"


# -------------------- pipeline smoke test --------------------


def test_runs_through_portfolio_engine() -> None:
    """Full-stack smoke test: weights run cleanly through the portfolio engine
    and yield finite metrics."""
    from quant.backtest.portfolio_engine import PortfolioEngine

    rng = np.random.default_rng(23)
    n = 800
    common = np.cumsum(rng.normal(0, 1, n))
    a = 100 + common + rng.normal(0, 0.4, n)
    b = 80 + 0.6 * common + rng.normal(0, 0.3, n)
    close = _wide(a, b)
    strat = CointPairsRotation(window=60, entry_z=1.5, exit_z=0.5, min_corr=0.5)
    w = strat.target_weights(close)
    engine = PortfolioEngine(init_cash=10_000.0, fees_bps=5.0, periods_per_year=252)
    res = engine.run(close, w)
    assert len(res.equity) == n
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert np.isfinite(res.summary()[key])
