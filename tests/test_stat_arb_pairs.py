"""Unit tests for StatArbPairs.

Contract (per CLAUDE.md):
  - dtype / shape / UTC discipline
  - empty / NaN-heavy inputs do not crash
  - causality: weights at bar t never depend on close[t+1]
  - against a hand-constructed cointegrated path, entry / exit logic
    fires where the z-score arithmetic predicts.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.stat_arb_pairs import StatArbPairs


def _make_panel(close: dict[str, np.ndarray]) -> pd.DataFrame:
    """Build a (ts x asset) wide close panel with UTC DatetimeIndex."""
    n = len(next(iter(close.values())))
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame(close, index=idx)


# ---------------------------- constructor tests ----------------------------


def test_rejects_empty_pairs() -> None:
    with pytest.raises(ValueError):
        StatArbPairs(pairs=[])


def test_rejects_self_pair() -> None:
    with pytest.raises(ValueError):
        StatArbPairs(pairs=[("AAPL", "AAPL")])


def test_rejects_bad_windows() -> None:
    with pytest.raises(ValueError):
        StatArbPairs(pairs=[("A", "B")], beta_window=5)
    with pytest.raises(ValueError):
        StatArbPairs(pairs=[("A", "B")], z_window=5)


def test_rejects_bad_thresholds() -> None:
    with pytest.raises(ValueError):
        StatArbPairs(pairs=[("A", "B")], entry_z=0.0)
    with pytest.raises(ValueError):
        StatArbPairs(pairs=[("A", "B")], exit_z=-0.1)
    # exit_z must be strictly less than entry_z (hysteresis).
    with pytest.raises(ValueError):
        StatArbPairs(pairs=[("A", "B")], entry_z=1.0, exit_z=1.0)


def test_rejects_negative_max_hold() -> None:
    with pytest.raises(ValueError):
        StatArbPairs(pairs=[("A", "B")], max_hold=-1)


# ---------------------------- output shape tests ----------------------------


def test_output_shape_matches_input() -> None:
    rng = np.random.default_rng(0)
    n = 300
    panel = _make_panel(
        {
            "A": 100 + np.cumsum(rng.normal(0, 1, n)),
            "B": 100 + np.cumsum(rng.normal(0, 1, n)),
        }
    )
    strat = StatArbPairs(pairs=[("A", "B")], beta_window=30, z_window=30)
    w = strat.target_weights(panel)
    assert w.shape == panel.shape
    assert (w.index == panel.index).all()
    assert list(w.columns) == list(panel.columns)


def test_weights_in_valid_range() -> None:
    """Each row's weights must be in [0, 1] and sum to ≤ 1.0 (long-only)."""
    rng = np.random.default_rng(1)
    n = 300
    panel = _make_panel(
        {
            "A": 100 + np.cumsum(rng.normal(0, 1, n)),
            "B": 100 + np.cumsum(rng.normal(0, 1, n)),
            "C": 100 + np.cumsum(rng.normal(0, 1, n)),
        }
    )
    strat = StatArbPairs(pairs=[("A", "B"), ("A", "C")], beta_window=30, z_window=30)
    w = strat.target_weights(panel)
    assert (w.values >= -1e-12).all()
    assert (w.sum(axis=1) <= 1.0 + 1e-9).all()


def test_missing_column_raises() -> None:
    panel = _make_panel({"A": np.ones(100), "B": np.ones(100)})
    strat = StatArbPairs(pairs=[("A", "Z")], beta_window=20, z_window=20)
    with pytest.raises(KeyError):
        strat.target_weights(panel)


# ---------------------------- behavior tests ----------------------------


def test_constant_prices_produce_no_signal() -> None:
    """If both legs are constant, beta is undefined (var=0) and z is NaN.
    The strategy must remain in cash without crashing."""
    panel = _make_panel({"A": np.full(200, 100.0), "B": np.full(200, 50.0)})
    strat = StatArbPairs(pairs=[("A", "B")], beta_window=30, z_window=30, max_hold=10)
    w = strat.target_weights(panel)
    assert (w.sum(axis=1) == 0.0).all()


def test_short_input_does_not_crash() -> None:
    """Series shorter than the windows: weights should be all zeros."""
    panel = _make_panel({"A": np.arange(1, 6, dtype=float), "B": np.arange(1, 6, dtype=float)})
    strat = StatArbPairs(pairs=[("A", "B")], beta_window=30, z_window=30)
    w = strat.target_weights(panel)
    assert (w.sum(axis=1) == 0.0).all()


def test_fixed_beta_missing_pair_raises() -> None:
    """If ``betas`` is provided, every pair must be present."""
    with pytest.raises(ValueError):
        StatArbPairs(
            pairs=[("A", "B"), ("A", "C")],
            betas={("A", "B"): 1.0},
            z_window=30,
        )


def test_leading_nans_handled() -> None:
    """Asset listed mid-sample (leading NaN) must not crash and must not
    produce signals while the rolling stats are NaN."""
    rng = np.random.default_rng(2)
    n = 400
    a = 100 + np.cumsum(rng.normal(0, 1, n))
    b = a * 0.8 + rng.normal(0, 0.5, n) + 20.0
    a[:50] = np.nan
    panel = _make_panel({"A": a, "B": b})
    strat = StatArbPairs(pairs=[("A", "B")], beta_window=30, z_window=30)
    w = strat.target_weights(panel)
    # In the leading NaN region the spread is undefined → no allocation.
    assert (w.iloc[:50].sum(axis=1) == 0.0).all()


def test_entry_fires_on_synthetic_cointegrated_dislocation() -> None:
    """Construct a clean cointegrated pair with a *known* beta: log(A) = beta·log(B) + eps
    where eps is an OU process. Inject a 4-stdev deviation at a known bar and assert
    the strategy enters within a few bars after.

    We pass beta explicitly to remove the rolling-beta adaptation as a confounder
    — this is the production workflow anyway (beta is a structural property
    estimated on a calibration window upstream).
    """
    rng = np.random.default_rng(3)
    n = 500
    # Common stochastic factor.
    factor = np.cumsum(rng.normal(0, 0.01, n))
    # eps: AR(1) with persistence 0.85 (≈ 4-bar half-life).
    eps = np.zeros(n)
    for t in range(1, n):
        eps[t] = 0.85 * eps[t - 1] + rng.normal(0, 0.01)
    # Inject a large positive jump in eps at bar 400 (means A overshoots B).
    eps[400:404] += 0.08
    log_a = factor + eps
    log_b = factor
    panel = _make_panel({"A": np.exp(log_a) * 100, "B": np.exp(log_b) * 100})
    strat = StatArbPairs(
        pairs=[("A", "B")],
        betas={("A", "B"): 1.0},
        z_window=60,
        entry_z=2.0,
        exit_z=0.5,
        max_hold=30,
    )
    w = strat.target_weights(panel)
    # After the jump, spread = log_a - 1.0*log_b = eps goes positive →
    # strategy should allocate to B (the cheap leg). Look for non-zero
    # weight on B within 10 bars after the shock.
    window = w.iloc[400:415]
    assert (window["B"] > 0).any(), "expected long-B entry after positive spread shock"


def test_no_lookahead_truncation_invariance() -> None:
    """Causality stress test: truncating future data must not change any
    weight in the kept prefix."""
    rng = np.random.default_rng(4)
    n = 600
    a = 100 + np.cumsum(rng.normal(0, 1, n))
    b = a * 0.7 + 30 + np.cumsum(rng.normal(0, 0.3, n))
    panel_full = _make_panel({"A": a, "B": b})
    panel_short = panel_full.iloc[:400].copy()

    strat = StatArbPairs(pairs=[("A", "B")], beta_window=60, z_window=60, max_hold=20)
    w_full = strat.target_weights(panel_full)
    w_short = strat.target_weights(panel_short)

    pd.testing.assert_frame_equal(
        w_full.iloc[:400].reset_index(drop=True),
        w_short.reset_index(drop=True),
        check_names=False,
    )


def test_max_hold_forces_exit() -> None:
    """If the spread enters a position and *never* mean-reverts, the
    max_hold time-stop must force a flat state."""
    rng = np.random.default_rng(5)
    n = 600
    # Pair that enters the band early then drifts away forever (B keeps
    # tracking A by a slowly widening gap).
    a = np.cumsum(rng.normal(0, 0.5, n)) + 100
    b = a.copy()
    b[300:] = a[300:] - np.linspace(0, 50, n - 300)  # B underperforms forever
    panel = _make_panel({"A": a, "B": b})
    strat = StatArbPairs(
        pairs=[("A", "B")],
        beta_window=60,
        z_window=60,
        entry_z=2.0,
        exit_z=0.5,
        max_hold=10,
    )
    w = strat.target_weights(panel)
    # Within any 11-bar window starting after the drift begins, the strategy
    # cannot stay in the same position for >10 consecutive bars.
    # Check by counting max consecutive non-zero rows for each column.
    for col in ("A", "B"):
        nz = (w[col] > 0).astype(int).to_numpy()
        # max run length of 1s
        run_lengths = []
        cur = 0
        for v in nz:
            if v:
                cur += 1
            else:
                if cur:
                    run_lengths.append(cur)
                cur = 0
        if cur:
            run_lengths.append(cur)
        if run_lengths:
            assert max(run_lengths) <= strat.max_hold, (
                f"{col}: max run {max(run_lengths)} exceeds max_hold {strat.max_hold}"
            )


def test_two_pairs_sum_to_at_most_one() -> None:
    """When multiple pairs are simultaneously active, gross exposure must
    not exceed 1.0 — capital is split, not duplicated."""
    rng = np.random.default_rng(6)
    n = 500
    a = 100 + np.cumsum(rng.normal(0, 1, n))
    b = a * 0.7 + 30 + rng.normal(0, 0.5, n)
    c = a * 1.1 - 10 + rng.normal(0, 0.5, n)
    d = a * 0.9 + 5 + rng.normal(0, 0.5, n)
    panel = _make_panel({"A": a, "B": b, "C": c, "D": d})
    strat = StatArbPairs(pairs=[("A", "B"), ("C", "D")], beta_window=30, z_window=30, max_hold=20)
    w = strat.target_weights(panel)
    assert (w.sum(axis=1) <= 1.0 + 1e-9).all()


def test_runs_under_portfolio_engine() -> None:
    """Smoke test through the full multi-asset backtest pipeline."""
    from quant.backtest.portfolio_engine import PortfolioEngine

    rng = np.random.default_rng(7)
    n = 500
    a = 100 + np.cumsum(rng.normal(0, 0.5, n))
    b = a * 0.7 + 30 + np.cumsum(rng.normal(0, 0.2, n))
    panel = _make_panel({"A": a, "B": b})

    strat = StatArbPairs(pairs=[("A", "B")], beta_window=60, z_window=60, max_hold=20)
    w = strat.target_weights(panel)
    eng = PortfolioEngine(init_cash=10_000.0, fees_bps=5.0, periods_per_year=252)
    res = eng.run(panel, w)
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
