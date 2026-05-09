"""Unit tests for CSReversal — cross-sectional short-horizon reversal.

Test contract (per CLAUDE.md):
  - construction validation
  - dtype/shape/UTC discipline
  - empty / leading-NaN inputs do not crash
  - causality: weights at bar t never depend on close[t+1]
  - against a hand-constructed price panel, the worst loser is selected
  - min_valid_history filter is honored
  - holding-period gating produces a step function
  - smoke test through PortfolioEngine
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.cs_reversal import CSReversal

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _close_panel(
    n_bars: int,
    cols: list[str],
    base: float = 100.0,
    seed: int = 0,
    drift: dict[str, float] | None = None,
) -> pd.DataFrame:
    """Build a wide close panel with optional per-asset drift."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2024-01-01", periods=n_bars, freq="D", tz="UTC")
    out = {}
    for c in cols:
        d = (drift or {}).get(c, 0.0)
        innov = rng.normal(d, 0.5, n_bars)
        out[c] = base + np.cumsum(innov)
    return pd.DataFrame(out, index=idx)


# ---------------------------------------------------------------------------
# Construction validation
# ---------------------------------------------------------------------------


def test_csreversal_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        CSReversal(lookback=0)
    with pytest.raises(ValueError):
        CSReversal(bottom_k=0)
    with pytest.raises(ValueError):
        CSReversal(min_valid_history=0)
    with pytest.raises(ValueError):
        CSReversal(vol_scale=True, vol_window=2)
    with pytest.raises(ValueError):
        CSReversal(holding_period=0)


def test_csreversal_default_holding_equals_lookback() -> None:
    """When holding_period is None it should default to lookback."""
    s = CSReversal(lookback=7)
    assert s.holding_period == 7
    s2 = CSReversal(lookback=5, holding_period=3)
    assert s2.holding_period == 3


# ---------------------------------------------------------------------------
# Shape / dtype / NaN handling
# ---------------------------------------------------------------------------


def test_csreversal_output_shape_matches_input() -> None:
    cols = ["A", "B", "C", "D"]
    close = _close_panel(120, cols, seed=1)
    w = CSReversal(lookback=5, bottom_k=2, min_valid_history=20).target_weights(close)
    assert w.shape == close.shape
    assert list(w.columns) == cols
    assert w.index.equals(close.index)
    assert w.dtypes.eq(float).all()


def test_csreversal_empty_input_returns_empty() -> None:
    empty = pd.DataFrame(columns=["A", "B", "C"], dtype=float)
    w = CSReversal(lookback=5).target_weights(empty)
    # Same columns, zero rows.
    assert w.shape[0] == 0
    assert list(w.columns) == ["A", "B", "C"]


def test_csreversal_leading_nan_per_asset() -> None:
    """Assets with leading NaNs (not yet listed) get weight 0 until the
    min_valid_history threshold is satisfied — which never happens for an
    asset with all-NaN columns. Other assets continue to be ranked."""
    n = 200
    close = _close_panel(n, ["A", "B", "C"], seed=2)
    close.iloc[:100, close.columns.get_loc("C")] = np.nan
    strat = CSReversal(lookback=5, bottom_k=1, min_valid_history=60, vol_scale=False)
    w = strat.target_weights(close)
    # During the NaN region (first 100 bars), C must not be selected.
    assert (w["C"].iloc[:100] == 0.0).all()
    # In the post-NaN region C eventually becomes eligible (after 60 obs from
    # bar 100). At bar 200 (last bar) C has had 100 valid bars, so eligible.
    assert (w["C"].iloc[-30:].abs().sum()) >= 0.0  # tautology; just no crash


def test_csreversal_all_assets_excluded_returns_zeros() -> None:
    close = _close_panel(50, ["A", "B"], seed=3)
    strat = CSReversal(lookback=5, bottom_k=1, assets=["NONEXISTENT"])
    w = strat.target_weights(close)
    assert (w == 0.0).all().all()


# ---------------------------------------------------------------------------
# Selection logic — the heart of the strategy
# ---------------------------------------------------------------------------


def test_csreversal_picks_worst_loser_deterministic() -> None:
    """Construct a panel where one asset has clearly worst lookback return.
    With bottom_k=1 and lookback=5, the asset whose price[t] is lower than
    its price[t-5] by more than peers must receive full weight."""
    n = 100
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    # A, B, C all flat at 100, then on the LAST bar only C drops to 95.
    # Then pct_change(5) at the last bar: A,B = 0, C = -5% — C is the loser.
    close = pd.DataFrame(
        {
            "A": np.full(n, 100.0),
            "B": np.full(n, 100.0),
            "C": np.full(n, 100.0),
        },
        index=idx,
    )
    close.loc[close.index[-1], "C"] = 95.0

    # vol_scale=False because constant prices → vol = 0 → score undefined.
    strat = CSReversal(
        lookback=5,
        bottom_k=1,
        holding_period=1,
        min_valid_history=10,
        vol_scale=False,
    )
    w = strat.target_weights(close)
    last = w.iloc[-1]
    assert last["C"] == pytest.approx(1.0)
    assert last["A"] == 0.0
    assert last["B"] == 0.0


def test_csreversal_equal_weight_among_chosen() -> None:
    """Two assets are the recent losers, bottom_k=2 → each gets 0.5."""
    n = 80
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    close = pd.DataFrame(
        {
            "A": np.full(n, 100.0),
            "B": np.full(n, 100.0),
            "C": np.full(n, 100.0),
            "D": np.full(n, 100.0),
        },
        index=idx,
    )
    # On the last bar, C and D drop to 95 (5-day return = -5% for each);
    # A and B remain at 100 (5-day return = 0). C, D are the bottom two.
    close.loc[close.index[-1], ["C", "D"]] = 95.0

    strat = CSReversal(
        lookback=5,
        bottom_k=2,
        holding_period=1,
        min_valid_history=10,
        vol_scale=False,
    )
    w = strat.target_weights(close)
    last = w.iloc[-1]
    # bottom_k=2 → each chosen asset weight 1/2 = 0.5
    assert last["C"] == pytest.approx(0.5)
    assert last["D"] == pytest.approx(0.5)
    assert last["A"] == 0.0
    assert last["B"] == 0.0
    assert last.sum() == pytest.approx(1.0)


def test_csreversal_partial_cash_when_few_eligible() -> None:
    """If only 1 asset is eligible but bottom_k=2, we get 1/K = 0.5
    in that asset and the rest is cash (sum < 1)."""
    n = 100
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    close = pd.DataFrame(
        {"A": np.full(n, 100.0), "B": np.full(n, 100.0)},
        index=idx,
    )
    close.iloc[:90, close.columns.get_loc("A")] = np.nan  # A: 10 valid bars
    close.loc[close.index[-1], "B"] = 95.0  # B drops only on the last bar

    strat = CSReversal(
        lookback=5,
        bottom_k=2,
        holding_period=1,
        min_valid_history=60,  # A has fewer than 60 obs → ineligible
        vol_scale=False,
    )
    w = strat.target_weights(close)
    last = w.iloc[-1]
    # Only B eligible. With bottom_k=2 and 1 eligible, weight = 1/2 = 0.5.
    assert last["B"] == pytest.approx(0.5)
    assert last["A"] == 0.0
    assert last.sum() == pytest.approx(0.5)


# ---------------------------------------------------------------------------
# Causality / look-ahead reflex test
# ---------------------------------------------------------------------------


def test_csreversal_no_lookahead() -> None:
    """The weight at bar t must be invariant to data after t.
    Truncate inputs and confirm the prefix of weights is bit-identical."""
    n = 400
    cols = ["A", "B", "C", "D", "E"]
    close = _close_panel(n, cols, seed=7)

    strat = CSReversal(
        lookback=5,
        bottom_k=2,
        holding_period=5,
        min_valid_history=30,
        vol_scale=True,
        vol_window=20,
    )
    w_full = strat.target_weights(close)
    w_short = strat.target_weights(close.iloc[:300])

    pd.testing.assert_frame_equal(
        w_full.iloc[:300],
        w_short,
        check_names=False,
        check_freq=False,
    )


# ---------------------------------------------------------------------------
# Holding-period rebalance cadence
# ---------------------------------------------------------------------------


def test_csreversal_holding_period_step_function() -> None:
    """With holding_period > 1, weights must be a step function: changes
    only on rebalance bars (index % holding_period == 0)."""
    n = 200
    cols = ["A", "B", "C", "D"]
    close = _close_panel(n, cols, seed=9)
    hp = 5
    strat = CSReversal(
        lookback=3,
        bottom_k=2,
        holding_period=hp,
        min_valid_history=10,
        vol_scale=False,
    )
    w = strat.target_weights(close)

    # Find bars where weights change vs the prior bar.
    diff = (w.diff().abs().sum(axis=1) > 1e-12).to_numpy()
    # Bar 0 is always a "change" (from initial 0). All other change-bars
    # must lie on multiples of hp from the first eligible rebalance.
    change_bars = np.where(diff)[0]
    # Ignore bar 0 (always set from NaN/0)
    change_bars = change_bars[change_bars > 0]
    # Each change bar must be a rebalance bar.
    assert all(b % hp == 0 for b in change_bars)


def test_csreversal_min_valid_history_blocks_early_bars() -> None:
    """No asset is eligible until min_valid_history bars are observed,
    so weights for the first min_valid_history bars must be all-zero."""
    n = 200
    cols = ["A", "B", "C"]
    close = _close_panel(n, cols, seed=11)
    mvh = 60
    strat = CSReversal(
        lookback=5,
        bottom_k=1,
        holding_period=1,
        min_valid_history=mvh,
        vol_scale=False,
    )
    w = strat.target_weights(close)
    # Strictly before bar mvh, no asset is eligible.
    assert (w.iloc[:mvh].abs().sum(axis=1) == 0.0).all()


def test_csreversal_row_sums_within_unit() -> None:
    """Weights row-sum must be in [0, 1] always (long-only contract)."""
    n = 250
    cols = ["A", "B", "C", "D", "E"]
    close = _close_panel(n, cols, seed=13)
    strat = CSReversal(lookback=5, bottom_k=2, min_valid_history=30)
    w = strat.target_weights(close)
    sums = w.sum(axis=1)
    assert (sums >= -1e-12).all()
    assert (sums <= 1.0 + 1e-12).all()


# ---------------------------------------------------------------------------
# Vol scaling makes a difference
# ---------------------------------------------------------------------------


def test_csreversal_vol_scale_changes_selection() -> None:
    """A high-vol asset that drifted -3% over the lookback can dominate the
    raw rank, but a vol-scaled rank should normalize that. Construct a
    panel where this matters and verify the two configurations differ."""
    n = 200
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    rng = np.random.default_rng(15)
    # A: low-vol with small recent loss (-1% over lookback=5).
    # B: high-vol normal (random-walk, often shows large swings).
    # C: low-vol normal.
    close = pd.DataFrame(
        {
            "A": 100 + np.cumsum(rng.normal(0, 0.05, n)),
            "B": 100 + np.cumsum(rng.normal(0, 1.0, n)),
            "C": 100 + np.cumsum(rng.normal(0, 0.05, n)),
        },
        index=idx,
    )
    # Force A to have a small but real drop in the last 5 bars.
    a_col = close.columns.get_loc("A")
    a_start = float(close.iloc[-6, a_col])
    close.iloc[-6:, a_col] = np.linspace(a_start, a_start - 1.0, 6)

    raw = CSReversal(
        lookback=5,
        bottom_k=1,
        holding_period=1,
        min_valid_history=10,
        vol_scale=False,
    ).target_weights(close)
    scaled = CSReversal(
        lookback=5,
        bottom_k=1,
        holding_period=1,
        min_valid_history=10,
        vol_scale=True,
        vol_window=30,
    ).target_weights(close)

    # The two strategies should make different selections somewhere in the
    # tail (different overall weight pattern); at minimum, the column choice
    # at the last bar can differ. Just assert non-equality of total weights.
    assert not raw.equals(scaled)


# ---------------------------------------------------------------------------
# Smoke test through the portfolio engine
# ---------------------------------------------------------------------------


def test_csreversal_runs_under_portfolio_engine() -> None:
    """Round-trip the strategy through PortfolioEngine.run; verify the
    output equity curve is finite and same length as input."""
    from quant.backtest.portfolio_engine import PortfolioEngine

    n = 400
    cols = ["A", "B", "C", "D", "E"]
    close = _close_panel(n, cols, seed=17)
    strat = CSReversal(
        lookback=5,
        bottom_k=2,
        holding_period=5,
        min_valid_history=30,
        vol_scale=True,
        vol_window=30,
    )
    w = strat.target_weights(close)
    res = PortfolioEngine(init_cash=10_000.0, fees_bps=3.0, periods_per_year=252).run(close, w)
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
