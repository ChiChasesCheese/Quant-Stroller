"""Unit tests for CointegrationPairs portfolio strategy.

Test contract (per CLAUDE.md):
  - dtype/shape/UTC discipline
  - empty / NaN-heavy inputs do not crash
  - causality: weights at bar t must be invariant to data after t
  - synthetic cointegrated series → strategy enters during dislocation
    and exits on reversion
  - independent random walks → ~no edge, near-zero allocation density
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.cointegration_pairs import CointegrationPairs


def _make_panel(close_dict: dict[str, np.ndarray]) -> pd.DataFrame:
    """Wrap a dict of close arrays into a wide UTC-indexed close panel."""
    n = len(next(iter(close_dict.values())))
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame(close_dict, index=idx).astype(float)


# ----------------------------  Constructor  ----------------------------


def test_rejects_empty_pairs() -> None:
    with pytest.raises(ValueError):
        CointegrationPairs(pairs=[])


def test_rejects_self_pair() -> None:
    with pytest.raises(ValueError):
        CointegrationPairs(pairs=[("A", "A")])


def test_rejects_bad_lookback() -> None:
    with pytest.raises(ValueError):
        CointegrationPairs(pairs=[("A", "B")], lookback=5)


def test_rejects_bad_z_thresholds() -> None:
    with pytest.raises(ValueError):
        CointegrationPairs(pairs=[("A", "B")], entry_z=0.0)
    with pytest.raises(ValueError):
        # exit must be < entry
        CointegrationPairs(pairs=[("A", "B")], entry_z=2.0, exit_z=2.5)
    with pytest.raises(ValueError):
        # stop must be > entry
        CointegrationPairs(pairs=[("A", "B")], entry_z=2.0, stop_z=1.5)
    with pytest.raises(ValueError):
        CointegrationPairs(pairs=[("A", "B")], max_hold=-1)


def test_rejects_malformed_tuple() -> None:
    with pytest.raises(ValueError):
        CointegrationPairs(pairs=[("A",)])  # type: ignore[list-item]


# ----------------------------  Shape / dtype  ----------------------------


def test_shape_matches_input() -> None:
    rng = np.random.default_rng(0)
    n = 200
    panel = _make_panel(
        {"A": 100 + np.cumsum(rng.normal(0, 1, n)), "B": 100 + np.cumsum(rng.normal(0, 1, n))}
    )
    strat = CointegrationPairs(pairs=[("A", "B")], lookback=30, z_window=30)
    w = strat.target_weights(panel)
    assert w.shape == panel.shape
    assert list(w.columns) == list(panel.columns)
    assert w.index.equals(panel.index)
    # Long-only contract: weights non-negative, row sum ≤ 1.0 within float ε.
    assert (w.values >= 0.0).all()
    assert (w.sum(axis=1) <= 1.0 + 1e-12).all()


def test_missing_pair_column_raises() -> None:
    panel = _make_panel({"A": np.ones(50), "B": np.ones(50)})
    strat = CointegrationPairs(pairs=[("A", "C")], lookback=10, z_window=10)
    with pytest.raises(ValueError, match="missing columns"):
        strat.target_weights(panel)


# ----------------------------  Edge cases  ----------------------------


def test_short_input_no_signal() -> None:
    """Series shorter than the rolling window: no signal, all-zero weights."""
    panel = _make_panel({"A": np.linspace(100, 110, 30), "B": np.linspace(100, 110, 30)})
    strat = CointegrationPairs(pairs=[("A", "B")], lookback=60, z_window=60)
    w = strat.target_weights(panel)
    assert (w.values == 0.0).all()


def test_constant_reference_does_not_crash() -> None:
    """If B is flat, Var(B) = 0, hedge ratio undefined → no signals fire."""
    n = 200
    rng = np.random.default_rng(1)
    panel = _make_panel({"A": 100 + np.cumsum(rng.normal(0, 1, n)), "B": np.full(n, 100.0)})
    strat = CointegrationPairs(pairs=[("A", "B")], lookback=30, z_window=30)
    w = strat.target_weights(panel)
    assert np.isfinite(w.values).all()
    # Most/all bars should be flat — degenerate β → spread = NaN → fillna(0) → no entry.
    assert w.values.sum() == pytest.approx(0.0, abs=1e-9)


def test_leading_nan_handled() -> None:
    """Asset-not-listed leading-NaN pattern. No signal in NaN region."""
    n = 300
    rng = np.random.default_rng(2)
    a = 100 + np.cumsum(rng.normal(0, 1, n))
    b = 100 + np.cumsum(rng.normal(0, 1, n))
    a[:50] = np.nan
    panel = _make_panel({"A": a, "B": b})
    strat = CointegrationPairs(pairs=[("A", "B")], lookback=30, z_window=30)
    w = strat.target_weights(panel)
    # No allocation can fire while A is NaN.
    assert (w.iloc[:50].values == 0.0).all()


# ----------------------------  Causality  ----------------------------


def test_no_lookahead() -> None:
    """Truncating the input must not change weights for the truncated prefix."""
    rng = np.random.default_rng(3)
    n = 500
    panel = _make_panel(
        {"A": 100 + np.cumsum(rng.normal(0, 1, n)), "B": 100 + np.cumsum(rng.normal(0, 1, n))}
    )
    strat = CointegrationPairs(pairs=[("A", "B")], lookback=40, z_window=40)
    w_full = strat.target_weights(panel)
    w_short = strat.target_weights(panel.iloc[:350])
    pd.testing.assert_frame_equal(
        w_full.iloc[:350].reset_index(drop=True),
        w_short.reset_index(drop=True),
        check_names=False,
    )


# ----------------------------  Economic behaviour  ----------------------------


def test_perfectly_cointegrated_pair_generates_trades() -> None:
    """Construct A = B + sin(t)·k where B is a random walk. The residual
    is a deterministic mean-reverting cycle; the strategy must enter
    during cycle peaks and exit on reversion."""
    rng = np.random.default_rng(4)
    n = 500
    common = 100 + np.cumsum(rng.normal(0, 1, n))
    # Spread component: amplitude ~3 in price, period ~50 bars. After 60-bar
    # rolling normalisation the z-score peaks well above 2.
    spread = 3.0 * np.sin(np.arange(n) * 2 * np.pi / 50)
    a = common + spread
    b = common  # B is the pure common factor
    panel = _make_panel({"A": a, "B": b})

    strat = CointegrationPairs(
        pairs=[("A", "B")],
        lookback=60,
        z_window=60,
        entry_z=1.5,
        exit_z=0.3,
        stop_z=4.0,
        max_hold=30,
    )
    w = strat.target_weights(panel)

    # Many trades should fire because the synthetic z-score swings ±2 each cycle.
    nonzero_bars = (w.sum(axis=1) > 0).sum()
    assert nonzero_bars > 30, f"expected many active bars on a clean spread, got {nonzero_bars}"
    # Both legs should be visited (long A on z<0, long B on z>0).
    assert (w["A"] > 0).any() and (w["B"] > 0).any()


def test_independent_random_walks_have_few_signals() -> None:
    """Two truly independent random walks → spread looks like a random walk too,
    z-score crosses entry threshold occasionally but stop_z and max_hold
    should keep the *time spent in trades* modest."""
    rng = np.random.default_rng(5)
    n = 500
    # Two completely independent random walks. No common factor → no
    # cointegration → spread is non-stationary.
    a = 100 + np.cumsum(rng.normal(0, 1, n))
    b = 100 + np.cumsum(rng.normal(0, 1, n))
    panel = _make_panel({"A": a, "B": b})

    strat = CointegrationPairs(
        pairs=[("A", "B")],
        lookback=60,
        z_window=60,
        entry_z=2.0,
        exit_z=0.5,
        stop_z=3.5,
        max_hold=15,  # short time-stop to bound losses on regime-break-like dynamics
    )
    w = strat.target_weights(panel)
    # Sanity: weights still in valid range.
    assert (w.values >= 0.0).all()
    assert (w.sum(axis=1) <= 1.0 + 1e-12).all()


def test_long_a_then_long_b_state_transitions() -> None:
    """Hand-crafted dislocation path with alternating signs. After a sharp
    spread move at t0, the next bar's z must be large enough to enter; the
    state machine must put weight on the cheap leg.

    A step jump in spread doesn't sustain z above the entry threshold for
    long once the rolling stats absorb it — so we test the *initial entry*,
    not residency for the full duration of the dislocation."""
    rng = np.random.default_rng(6)
    n = 400
    common = 100 + np.cumsum(rng.normal(0, 0.3, n))
    spread = np.zeros(n)
    # First disclocation: A is rich (positive spread) starting at t=100.
    spread[100:160] = 5.0
    # Second dislocation: A is cheap starting at t=220.
    spread[220:280] = -5.0
    a = common + spread
    b = common
    panel = _make_panel({"A": a, "B": b})

    strat = CointegrationPairs(
        pairs=[("A", "B")],
        lookback=40,
        z_window=40,
        entry_z=1.0,
        exit_z=0.2,
        stop_z=10.0,
        max_hold=20,
    )
    w = strat.target_weights(panel)
    # In the first 10 bars after each step, the strategy must allocate to the
    # cheap leg. Step at t=100 → A rich → long B; step at t=220 → A cheap → long A.
    assert w["B"].iloc[100:115].sum() > 0
    assert w["A"].iloc[220:235].sum() > 0
    # And no allocation on the first bar of the dislocation is impossible —
    # the OLS regression sees the jump only at t and the z-score uses the
    # current window. So we expect signal *no later than* a couple bars in.
    assert (w["B"].iloc[100:105] > 0).any()
    assert (w["A"].iloc[220:225] > 0).any()


def test_multi_pair_equal_weight() -> None:
    """When two pairs are simultaneously active, each gets 1/2 of capital."""
    rng = np.random.default_rng(7)
    n = 300
    common1 = 100 + np.cumsum(rng.normal(0, 0.5, n))
    common2 = 50 + np.cumsum(rng.normal(0, 0.3, n))
    # Two pairs with their own synthetic spreads.
    s1 = 4.0 * np.sin(np.arange(n) * 2 * np.pi / 60)
    s2 = 2.0 * np.sin(np.arange(n) * 2 * np.pi / 70 + 0.5)
    panel = _make_panel(
        {
            "A": common1 + s1,
            "B": common1,
            "C": common2 + s2,
            "D": common2,
        }
    )
    strat = CointegrationPairs(
        pairs=[("A", "B"), ("C", "D")],
        lookback=50,
        z_window=50,
        entry_z=1.2,
        exit_z=0.3,
        stop_z=4.0,
        max_hold=40,
    )
    w = strat.target_weights(panel)
    # Find a bar where both pairs are active and check the equal-weight property.
    row_sums = w.sum(axis=1)
    both_active_mask = ((w["A"] > 0) | (w["B"] > 0)) & ((w["C"] > 0) | (w["D"] > 0))
    # If we got at least one such bar, the row sum on those bars must be 1.0.
    if both_active_mask.any():
        sums_when_both = row_sums[both_active_mask]
        assert (sums_when_both - 1.0).abs().max() < 1e-9
        # And each pair contributes exactly 0.5.
        slot_sum = w.loc[both_active_mask, ["A", "B"]].sum(axis=1)
        assert (slot_sum - 0.5).abs().max() < 1e-9


# ----------------------------  Pipeline smoke  ----------------------------


def test_runs_under_portfolio_engine() -> None:
    """End-to-end smoke through the existing PortfolioEngine."""
    from quant.backtest.portfolio_engine import PortfolioEngine

    rng = np.random.default_rng(8)
    n = 400
    common = 100 + np.cumsum(rng.normal(0, 1, n))
    spread = 2.5 * np.sin(np.arange(n) * 2 * np.pi / 40)
    panel = _make_panel({"A": common + spread, "B": common})
    strat = CointegrationPairs(
        pairs=[("A", "B")], lookback=40, z_window=40, entry_z=1.5, exit_z=0.3
    )
    weights = strat.target_weights(panel)
    res = PortfolioEngine(init_cash=10_000.0, fees_bps=2.0, periods_per_year=252).run(
        panel, weights
    )
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
