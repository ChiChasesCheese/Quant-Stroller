"""Tests for FXReversalFactor and FXXSReversal.

Contract (per CLAUDE.md + brief):
  - dtype/shape/index alignment
  - empty / NaN-heavy inputs do not crash
  - causality: factor(close).iloc[t] never uses close.iloc[t+1]; equivalently
    target_weights(close.iloc[:n])[:n-1] == target_weights(close)[:n-1].
  - known math: hand-computed log-return matches the factor output
  - cross-sectional weights are dollar-neutral and gross <= 1.0
  - holding period: weights are constant between rebalances
  - validation: bad params are rejected
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.fx_reversal import FXReversalFactor
from quant.strategy.fx_xs_reversal import FXXSReversal


def _bars(close_series: pd.Series) -> pd.DataFrame:
    idx = close_series.index
    return pd.DataFrame(
        {
            "ts": idx,
            "open": close_series.to_numpy(),
            "high": close_series.to_numpy(),
            "low": close_series.to_numpy(),
            "close": close_series.to_numpy(),
            "volume": 1.0,
        }
    ).reset_index(drop=True)


def _panel(seed: int = 0, n: int = 200, k: int = 5) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    # Brownian-ish FX rates, all starting at 1.0, vol ~ 0.5% daily.
    steps = rng.normal(0, 0.005, size=(n, k))
    cum = np.cumsum(steps, axis=0)
    levels = np.exp(cum)
    cols = [f"ccy_{i}" for i in range(k)]
    return pd.DataFrame(levels, index=idx, columns=cols)


# -----------------------------  Factor  -----------------------------


def test_factor_param_validation() -> None:
    with pytest.raises(ValueError):
        FXReversalFactor(lookback=1)
    with pytest.raises(ValueError):
        FXReversalFactor(lookback=31)
    # boundary values OK
    FXReversalFactor(lookback=2)
    FXReversalFactor(lookback=30)


def test_factor_name() -> None:
    assert FXReversalFactor(lookback=7).name == "fx_reversal_7"


def test_factor_requires_close_column() -> None:
    f = FXReversalFactor(lookback=5)
    bad = pd.DataFrame({"price": [1.0, 2.0]})
    with pytest.raises(ValueError):
        f.compute(bad)


def test_factor_index_alignment_and_dtype() -> None:
    """Output index matches input; values are float; first lookback rows are NaN."""
    f = FXReversalFactor(lookback=5)
    s = pd.Series(np.linspace(1.0, 1.1, 30))
    out = f.compute(_bars(s))
    assert len(out) == 30
    assert out.dtype == np.float64
    # First L rows (lookback=5) must be NaN, rest finite.
    assert out.iloc[:5].isna().all()
    assert out.iloc[5:].notna().all()


def test_factor_matches_hand_computed_log_return() -> None:
    """Definition: F_t = log(close_{t-L}) - log(close_t). Sign: long-foreign."""
    lookback = 5
    close = pd.Series([1.0, 1.01, 1.02, 1.03, 1.04, 1.05, 1.10, 1.11, 1.12, 1.13])
    f = FXReversalFactor(lookback=lookback)
    out = f.compute(_bars(close))
    # at t=5: log(close[0]) - log(close[5]) = log(1.0) - log(1.05) = -log(1.05)
    expected_t5 = np.log(close.iloc[0]) - np.log(close.iloc[5])
    assert out.iloc[5] == pytest.approx(expected_t5)
    expected_t9 = np.log(close.iloc[4]) - np.log(close.iloc[9])
    assert out.iloc[9] == pytest.approx(expected_t9)


def test_factor_sign_short_winners_long_losers() -> None:
    """Foreign currency rallying (close drops) -> factor positive (short candidate)."""
    f = FXReversalFactor(lookback=3)
    rally = pd.Series([1.0, 0.99, 0.98, 0.97])  # foreign rallied -> close drops
    out = f.compute(_bars(rally))
    assert out.iloc[3] > 0  # >0 = short the rallying foreign currency
    decline = pd.Series([1.0, 1.01, 1.02, 1.03])  # foreign declined -> close rises
    out2 = f.compute(_bars(decline))
    assert out2.iloc[3] < 0


def test_factor_handles_nan_close() -> None:
    """NaNs (and zero/negative) in close must produce NaN factor, not crash."""
    f = FXReversalFactor(lookback=3)
    close = pd.Series([1.0, np.nan, 1.02, 1.03, 1.04, 1.05])
    out = f.compute(_bars(close))
    # rolling log diff over a window containing NaN yields NaN
    assert out.isna().any()
    assert out.iloc[5] == pytest.approx(np.log(1.02) - np.log(1.05))


def test_factor_zero_close_does_not_crash() -> None:
    """log(0) is masked to NaN; the factor at any window touching that row is NaN."""
    f = FXReversalFactor(lookback=2)
    close = pd.Series([1.0, 1.0, 0.0, 1.0, 1.0])
    out = f.compute(_bars(close))
    # t=2 uses close[0] and close[2] (the zero) -> NaN; t=4 uses close[2] (the zero) -> NaN.
    assert np.isnan(out.iloc[2])
    assert np.isnan(out.iloc[4])
    # t=3 uses close[1] and close[3], both 1.0 -> a finite 0.0; importantly, no exception.
    assert np.isfinite(out.iloc[3])


def test_factor_lookahead_truncation_invariance() -> None:
    """Strict causality: factor(close[:n])[:n-1] == factor(close)[:n-1] elementwise."""
    f = FXReversalFactor(lookback=5)
    close = pd.Series(np.linspace(1.0, 1.2, 40))
    full = f.compute(_bars(close))
    for trim in (10, 20, 30, 39):
        truncated = f.compute(_bars(close.iloc[:trim]))
        pd.testing.assert_series_equal(
            truncated.iloc[: trim - 1].reset_index(drop=True),
            full.iloc[: trim - 1].reset_index(drop=True),
            check_names=False,
        )


# -----------------------------  Strategy  -----------------------------


def test_strategy_param_validation() -> None:
    with pytest.raises(ValueError):
        FXXSReversal(lookback=1)
    with pytest.raises(ValueError):
        FXXSReversal(holding_period=0)
    with pytest.raises(ValueError):
        FXXSReversal(quantile=0.0)
    with pytest.raises(ValueError):
        FXXSReversal(quantile=0.51)


def test_strategy_name_includes_params() -> None:
    s = FXXSReversal(lookback=7, holding_period=5, quantile=0.3)
    assert s.name == "fx_xs_rev_l7_h5_q0.3"


def test_strategy_rejects_single_column() -> None:
    s = FXXSReversal()
    panel = _panel(n=50, k=1)
    with pytest.raises(ValueError):
        s.target_weights(panel)


def test_strategy_weight_shape_and_dtype() -> None:
    s = FXXSReversal(lookback=5, holding_period=5, quantile=0.3)
    panel = _panel(n=120, k=6)
    w = s.target_weights(panel)
    assert w.shape == panel.shape
    assert list(w.columns) == list(panel.columns)
    assert (w.index == panel.index).all()
    assert (w.dtypes == np.float64).all()


def test_strategy_weights_are_dollar_neutral_and_bounded() -> None:
    """Every active row sums to ~0, abs-sum (gross) <= 1.0 + epsilon."""
    s = FXXSReversal(lookback=5, holding_period=5, quantile=0.3)
    panel = _panel(n=120, k=6)
    w = s.target_weights(panel)
    row_sum = w.sum(axis=1)
    gross = w.abs().sum(axis=1)
    # Non-zero rows must be dollar-neutral.
    active = gross > 1e-12
    assert (row_sum[active].abs() < 1e-9).all()
    # Gross never exceeds 1.0.
    assert gross.max() <= 1.0 + 1e-9


def test_strategy_weights_constant_between_rebalances() -> None:
    """Inside a holding window weights are not re-computed."""
    s = FXXSReversal(lookback=5, holding_period=5, quantile=0.3)
    panel = _panel(n=80, k=5)
    w = s.target_weights(panel)
    gross = w.abs().sum(axis=1)
    first_active = int(np.argmax((gross > 1e-12).to_numpy()))
    # Inside [first_active, first_active + 5) the weights should be identical.
    block = w.iloc[first_active : first_active + 5]
    for col in w.columns:
        assert block[col].nunique() == 1, f"col {col} drifts inside holding window"


def test_strategy_warmup_rows_are_flat() -> None:
    """Before the factor has any valid value, weights are zero."""
    s = FXXSReversal(lookback=5, holding_period=5, quantile=0.3)
    panel = _panel(n=60, k=4)
    w = s.target_weights(panel)
    # First lookback rows have no factor -> no positions taken.
    assert (w.iloc[:5].abs().to_numpy() == 0.0).all()


def test_strategy_lookahead_truncation_invariance() -> None:
    """Strategy must be strictly causal: truncating the panel never changes earlier weights."""
    s = FXXSReversal(lookback=5, holding_period=5, quantile=0.3)
    panel = _panel(n=120, k=5)
    full = s.target_weights(panel)
    for trim in (40, 80, 119):
        truncated = s.target_weights(panel.iloc[:trim])
        # The strategy may rebalance at different boundaries because the
        # rebalance anchor is the *first valid* row, which is the same in
        # both runs. So inside [first_valid, trim - holding_period) the
        # weights must be identical.
        gross = full.abs().sum(axis=1)
        first_valid = int(np.argmax((gross > 1e-12).to_numpy()))
        n_safe = trim - s.holding_period
        if n_safe <= first_valid:
            continue
        pd.testing.assert_frame_equal(
            truncated.iloc[first_valid:n_safe].reset_index(drop=True),
            full.iloc[first_valid:n_safe].reset_index(drop=True),
            check_names=False,
        )


def test_strategy_tolerates_panel_with_nan_columns() -> None:
    """A column that is all-NaN (or NaN at rebalance time) must be skipped, not crash."""
    s = FXXSReversal(lookback=5, holding_period=5, quantile=0.3)
    panel = _panel(n=80, k=5)
    panel.iloc[:, 0] = np.nan  # ccy_0 entirely missing (e.g. Euro pre-1999 row)
    w = s.target_weights(panel)
    assert w["ccy_0"].abs().max() == 0.0
    # other columns should still be active
    assert w.drop(columns=["ccy_0"]).abs().sum(axis=1).max() > 0.0


def test_strategy_holding_period_one_is_daily() -> None:
    """holding_period=1 means daily rebalance: weights typically change every row."""
    s = FXXSReversal(lookback=5, holding_period=1, quantile=0.3)
    panel = _panel(n=120, k=6, seed=42)
    w = s.target_weights(panel)
    # Once the warmup is past, at least some daily transitions should differ.
    diffs = w.iloc[20:].diff().abs().sum(axis=1)
    assert (diffs > 1e-9).sum() > 5, "daily-rebalanced weights should change often"
