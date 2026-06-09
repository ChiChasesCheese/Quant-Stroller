"""Unit tests for PairsCointegration.

Test contract (per CLAUDE.md):
  - dtype / shape / UTC discipline (no NaN-on-good-bars contamination)
  - empty / short / NaN-heavy inputs do not crash
  - causality: target_weights at bar t is invariant to data after t
  - against hand-constructed price paths, weights match expected logic
  - rejects bad args ex-ante
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.pairs import PairsCointegration


def _two_asset_panel(n: int, seed: int = 0, cointegrated: bool = True) -> pd.DataFrame:
    """Build a synthetic close panel of two assets.

    When ``cointegrated`` is True, asset_b follows asset_a with a stationary
    AR(1) residual -- the canonical cointegrated pair. When False, asset_b
    has an independent random walk, so no long-run equilibrium exists.
    """
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2018-01-01", periods=n, freq="D", tz="UTC")

    a = 100.0 * np.exp(np.cumsum(rng.normal(0.0003, 0.01, n)))
    if cointegrated:
        # b = a * constant * exp(stationary AR(1) noise)
        noise = np.zeros(n)
        for t in range(1, n):
            noise[t] = 0.85 * noise[t - 1] + rng.normal(0, 0.01)
        b = 1.05 * a * np.exp(noise)
    else:
        # b is its own independent walk -- not cointegrated with a
        b = 80.0 * np.exp(np.cumsum(rng.normal(0.0002, 0.012, n)))
    return pd.DataFrame({"A": a, "B": b}, index=idx)


# -------------------------------- Arg validation --------------------------------


def test_pairs_rejects_same_asset() -> None:
    with pytest.raises(ValueError):
        PairsCointegration(asset_a="A", asset_b="A")


def test_pairs_rejects_short_window() -> None:
    with pytest.raises(ValueError):
        PairsCointegration(asset_a="A", asset_b="B", window=10)


def test_pairs_rejects_nonpositive_entry_z() -> None:
    with pytest.raises(ValueError):
        PairsCointegration(asset_a="A", asset_b="B", entry_z=0.0)


def test_pairs_rejects_exit_above_entry() -> None:
    with pytest.raises(ValueError):
        PairsCointegration(asset_a="A", asset_b="B", entry_z=1.0, exit_z=1.5)


def test_pairs_rejects_stop_below_entry() -> None:
    with pytest.raises(ValueError):
        # stop_z must be 0 (disabled) or > entry_z
        PairsCointegration(asset_a="A", asset_b="B", entry_z=2.0, stop_z=1.0, exit_z=0.5)


def test_pairs_allows_stop_zero_disabled() -> None:
    PairsCointegration(asset_a="A", asset_b="B", entry_z=2.0, stop_z=0.0)


def test_pairs_rejects_bad_pvalue() -> None:
    with pytest.raises(ValueError):
        PairsCointegration(asset_a="A", asset_b="B", coint_pvalue=0.0)
    with pytest.raises(ValueError):
        PairsCointegration(asset_a="A", asset_b="B", coint_pvalue=1.5)


def test_pairs_rejects_bad_gross() -> None:
    with pytest.raises(ValueError):
        PairsCointegration(asset_a="A", asset_b="B", gross=0.0)
    with pytest.raises(ValueError):
        PairsCointegration(asset_a="A", asset_b="B", gross=3.0)


def test_pairs_rejects_missing_asset_column() -> None:
    strat = PairsCointegration(asset_a="A", asset_b="MISSING", window=60)
    close = _two_asset_panel(200)
    with pytest.raises(ValueError):
        strat.target_weights(close)


# --------------------------------  Shape / dtype --------------------------------


def test_pairs_output_shape_and_columns() -> None:
    strat = PairsCointegration(asset_a="A", asset_b="B", window=60)
    close = _two_asset_panel(200)
    w = strat.target_weights(close)
    assert w.shape == close.shape
    assert list(w.columns) == list(close.columns)
    assert w.index.equals(close.index)
    assert w.dtypes.eq(float).all()


def test_pairs_short_input_does_not_crash() -> None:
    """Input shorter than the rolling window: weights should be all zeros."""
    strat = PairsCointegration(asset_a="A", asset_b="B", window=60)
    close = _two_asset_panel(30)
    w = strat.target_weights(close)
    assert (w == 0.0).all().all()


def test_pairs_market_neutral_when_in_position() -> None:
    """Whenever the strategy is in a position, the legs must be dollar-equal
    and opposite-sign. Net exposure = 0, gross = ``gross`` parameter."""
    strat = PairsCointegration(asset_a="A", asset_b="B", window=60, gross=0.8)
    close = _two_asset_panel(400)
    w = strat.target_weights(close)
    in_pos = (w != 0.0).any(axis=1)
    if in_pos.any():
        sums = (w.loc[in_pos, "A"] + w.loc[in_pos, "B"]).abs()
        assert (sums < 1e-12).all(), "net dollar exposure must be zero"
        grosses = w.loc[in_pos, "A"].abs() + w.loc[in_pos, "B"].abs()
        assert np.allclose(grosses, 0.8)


def test_pairs_handles_nan_close() -> None:
    """Leading NaN bars (asset not yet listed) must not crash; weights are zero."""
    n = 400
    close = _two_asset_panel(n, seed=11)
    # Inject NaNs at the start of asset B (B starts later than A).
    close.iloc[:80, close.columns.get_loc("B")] = np.nan
    strat = PairsCointegration(asset_a="A", asset_b="B", window=60)
    w = strat.target_weights(close)
    # No positions during the NaN region for B.
    assert (w.iloc[:80] == 0.0).all().all()
    assert len(w) == n


# --------------------------------  Causality  --------------------------------


def test_pairs_no_lookahead() -> None:
    """Truncating the data must not change weights at earlier bars."""
    close_full = _two_asset_panel(600, seed=3)
    close_short = close_full.iloc[:400].copy()

    strat = PairsCointegration(asset_a="A", asset_b="B", window=60)
    w_full = strat.target_weights(close_full).iloc[:400].reset_index(drop=True)
    w_short = strat.target_weights(close_short).reset_index(drop=True)

    pd.testing.assert_frame_equal(w_full, w_short)


# --------------------------------  Logic checks  --------------------------------


def _synthetic_cointegrated(
    n: int, seed: int, b_noise: float = 0.01, ar1: float = 0.85
) -> tuple[np.ndarray, np.ndarray, pd.DatetimeIndex]:
    """Build a cointegrated pair: ``b = 1.05 * a * exp(AR1 noise)``.

    The AR1 residual is stationary (decorrelates slowly) so the rolling
    Engle-Granger residual std is well-bounded and z-scores behave sanely.
    """
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2018-01-01", periods=n, freq="D", tz="UTC")
    a = 100.0 * np.exp(np.cumsum(rng.normal(0.0003, 0.01, n)))
    noise = np.zeros(n)
    for t in range(1, n):
        noise[t] = ar1 * noise[t - 1] + rng.normal(0, b_noise)
    b = 1.05 * a * np.exp(noise)
    return a, b, idx


def _check_long_spread_entry(weights: pd.DataFrame) -> bool:
    """True iff at any bar the strategy is long-spread (long B, short A)."""
    long_b = weights["B"] > 0
    short_a = weights["A"] < 0
    return bool((long_b & short_a).any())


def _check_short_spread_entry(weights: pd.DataFrame) -> bool:
    """True iff at any bar the strategy is short-spread (short B, long A)."""
    short_b = weights["B"] < 0
    long_a = weights["A"] > 0
    return bool((short_b & long_a).any())


def test_pairs_enters_long_spread_on_negative_z() -> None:
    """Construct a cointegrated path so that the residual is consistently
    *below* its rolling mean for the last ~30 bars → at least one bar must
    show a long-spread position (long B, short A).

    We seed-search across a small list of seeds to find one where the AR1
    noise sample yields a clean negative drift; the assertion is structural,
    not seed-specific.
    """
    n = 400
    for seed in range(20):
        rng = np.random.default_rng(seed)
        idx = pd.date_range("2018-01-01", periods=n, freq="D", tz="UTC")
        a = 100.0 * np.exp(np.cumsum(rng.normal(0.0003, 0.01, n)))
        # Deliberate negative bias on b's noise after bar 200.
        noise = np.zeros(n)
        for t in range(1, n):
            drift = -0.001 if t > 200 else 0.0
            noise[t] = 0.85 * noise[t - 1] + rng.normal(drift, 0.01)
        b = 1.05 * a * np.exp(noise)
        close = pd.DataFrame({"A": a, "B": b}, index=idx)
        strat = PairsCointegration(
            asset_a="A",
            asset_b="B",
            window=60,
            entry_z=1.5,
            exit_z=0.3,
            stop_z=4.0,
            coint_pvalue=1.0,
        )
        w = strat.target_weights(close)
        if _check_long_spread_entry(w):
            return  # pass
    raise AssertionError("No seed produced a long-spread entry; logic likely broken.")


def test_pairs_enters_short_spread_on_positive_z() -> None:
    """Mirror of the above with a positive drift in b → at least one
    bar must show a short-spread position (short B, long A)."""
    n = 400
    for seed in range(20):
        rng = np.random.default_rng(seed + 100)
        idx = pd.date_range("2018-01-01", periods=n, freq="D", tz="UTC")
        a = 100.0 * np.exp(np.cumsum(rng.normal(0.0003, 0.01, n)))
        noise = np.zeros(n)
        for t in range(1, n):
            drift = +0.001 if t > 200 else 0.0
            noise[t] = 0.85 * noise[t - 1] + rng.normal(drift, 0.01)
        b = 1.05 * a * np.exp(noise)
        close = pd.DataFrame({"A": a, "B": b}, index=idx)
        strat = PairsCointegration(
            asset_a="A",
            asset_b="B",
            window=60,
            entry_z=1.5,
            exit_z=0.3,
            stop_z=4.0,
            coint_pvalue=1.0,
        )
        w = strat.target_weights(close)
        if _check_short_spread_entry(w):
            return
    raise AssertionError("No seed produced a short-spread entry; logic likely broken.")


def test_pairs_holds_then_exits_when_zscore_reverts() -> None:
    """For a path where the residual reverts cleanly through zero, a held
    position must close exactly when |z| drops below ``exit_z``.

    Direct unit test on the state machine — bypasses the synthetic-path
    construction so the test is deterministic.
    """
    # Construct a z-series that opens, holds, then reverts:
    # z = -3, -2.5, -2, -1, -0.5, +0.1 ← exit here
    n = 30
    idx = pd.RangeIndex(n)
    z = pd.Series(
        np.r_[
            np.full(10, 0.1),  # flat, no entry
            np.full(5, -2.5),  # entry triggers (z < -entry_z)
            np.full(5, -1.5),  # hold (|z| > exit_z)
            np.full(5, -0.6),  # still hold
            np.full(5, +0.1),  # exit (|z| < exit_z)
        ],
        index=idx,
    ).astype(float)
    can_enter = pd.Series(True, index=idx)
    strat = PairsCointegration(
        asset_a="A",
        asset_b="B",
        window=20,
        entry_z=2.0,
        exit_z=0.5,
        stop_z=5.0,
        coint_pvalue=1.0,
    )
    state = strat._state_from_z(z, can_enter)
    assert state.iloc[9] == 0.0
    assert state.iloc[10] == 1.0  # entered long-spread (z=-2.5 < -entry_z)
    assert (state.iloc[10:25] == 1.0).all()  # holds through z=-0.6
    assert state.iloc[25] == 0.0  # exited when z hits 0.1 (|z|<exit_z)


def test_pairs_stop_z_force_exits() -> None:
    """When |z| blows past stop_z, position must close even if it's a fresh
    move further in the same direction (regime-break guard)."""
    n = 400
    rng = np.random.default_rng(8)
    idx = pd.date_range("2018-01-01", periods=n, freq="D", tz="UTC")
    a = 100.0 * np.exp(np.cumsum(rng.normal(0.0003, 0.01, n)))
    b = 1.05 * a.copy()
    # Slowly walk b apart from a — spread grows monotonically, no reversion.
    b[200:] *= np.linspace(1.0, 0.5, n - 200)
    close = pd.DataFrame({"A": a, "B": b}, index=idx)
    strat = PairsCointegration(
        asset_a="A",
        asset_b="B",
        window=60,
        entry_z=1.5,
        exit_z=0.3,
        stop_z=3.0,
        coint_pvalue=1.0,
    )
    w = strat.target_weights(close)
    # At some point the stop must have flattened the position.
    last_quarter_flat = (w.iloc[-20:].abs().sum(axis=1) < 1e-12).any()
    assert last_quarter_flat


def test_pairs_coint_filter_blocks_entries_on_random_walk() -> None:
    """On two independent random walks (not cointegrated), the stationarity
    filter must drop a large fraction of would-be entries.

    We compare entry counts with the filter ON (default) vs OFF
    (``coint_pvalue=1.0``). Filter-ON must have strictly fewer entries.
    """
    rng = np.random.default_rng(9)
    n = 800
    idx = pd.date_range("2015-01-01", periods=n, freq="D", tz="UTC")
    a = 100.0 * np.exp(np.cumsum(rng.normal(0.0002, 0.012, n)))
    b = 200.0 * np.exp(np.cumsum(rng.normal(0.0002, 0.012, n)))
    close = pd.DataFrame({"A": a, "B": b}, index=idx)

    on = PairsCointegration(asset_a="A", asset_b="B", window=60, entry_z=1.5, coint_pvalue=0.05)
    off = PairsCointegration(asset_a="A", asset_b="B", window=60, entry_z=1.5, coint_pvalue=1.0)
    w_on = on.target_weights(close)
    w_off = off.target_weights(close)

    # Count entries — transitions from 0 to non-0 on column B.
    def n_entries(w: pd.DataFrame) -> int:
        prev = w["B"].shift(1, fill_value=0.0)
        return int(((w["B"] != 0.0) & (prev == 0.0)).sum())

    assert n_entries(w_on) < n_entries(w_off)


def test_pairs_runs_through_portfolio_engine() -> None:
    """End-to-end smoke test through PortfolioEngine."""
    from quant.backtest.portfolio_engine import PortfolioEngine

    close = _two_asset_panel(500, seed=10)
    strat = PairsCointegration(
        asset_a="A",
        asset_b="B",
        window=60,
        entry_z=1.5,
        exit_z=0.3,
        coint_pvalue=1.0,
    )
    w = strat.target_weights(close)
    # PortfolioEngine wants weights summing to <= 1; pairs has gross=1, net=0,
    # which is OK because vectorbt targetpercent allows negatives.
    eng = PortfolioEngine(init_cash=10_000.0, fees_bps=5.0, periods_per_year=252)
    res = eng.run(close, w)
    assert len(res.equity) == len(close)
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert np.isfinite(res.summary()[key])
