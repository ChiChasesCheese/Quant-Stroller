"""Contract + causality + edge-case tests for the MAX / lottery-preference stack.

Two layers:
    - Factor (``MaxLottery``): single-name rolling MAX; shape/dtype, window
      validation, NaN handling, truncation invariance.
    - Cross-sectional builder (``max_lottery_ls_weights``) + strategy container
      (``LotteryAnomaly``): dollar-neutral L/S weight construction, rebalance
      gating, causality invariance.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.lottery import MaxLottery, max_lottery_ls_weights
from quant.strategy.lottery_anomaly import LotteryAnomaly

# ---------- helpers ----------


def _bars_with_returns(
    daily_returns: list[float], *, start: str = "2024-01-01", start_price: float = 100.0
) -> pd.DataFrame:
    """Synthetic OHLC frame with a *known* daily return sequence.

    close_t = close_{t-1} * (1 + daily_returns[t]), open_t = close_{t-1},
    high/low bracket. Perfect for pinpointing what MAX must equal.
    """
    n = len(daily_returns)
    idx = pd.date_range(start, periods=n, freq="D", tz="UTC")
    close = np.empty(n)
    close[0] = start_price
    for i in range(1, n):
        close[i] = close[i - 1] * (1.0 + daily_returns[i])
    open_ = np.empty(n)
    open_[0] = start_price
    open_[1:] = close[:-1]
    return pd.DataFrame(
        {
            "ts": idx,
            "open": open_,
            "high": np.maximum(open_, close),
            "low": np.minimum(open_, close),
            "close": close,
            "volume": 1.0,
        }
    ).reset_index(drop=True)


def _panel_bundle(
    returns: dict[str, list[float]], *, start: str = "2024-01-01", start_price: float = 100.0
) -> dict[str, pd.DataFrame]:
    """Multi-name close panel: ``{ticker: [daily rets]}`` -> ``bundle`` for the harness."""
    n = len(next(iter(returns.values())))
    idx = pd.date_range(start, periods=n, freq="D", tz="UTC")
    close_cols: dict[str, np.ndarray] = {}
    for tkr, rets in returns.items():
        assert len(rets) == n
        c = np.empty(n)
        c[0] = start_price
        for i in range(1, n):
            c[i] = c[i - 1] * (1.0 + rets[i])
        close_cols[tkr] = c
    close = pd.DataFrame(close_cols, index=idx)
    return {"close": close}


# ---------- MaxLottery factor ----------


def test_max_lottery_equals_biggest_daily_return_in_window() -> None:
    # Window sees ten +0.5%s and one +5% jump — MAX must equal the jump.
    # Layout: index 0 = base (NaN return); indices 1..10 = ten +0.5% ; index 10 = +5%
    # actually index 10 is one of them; explicit: ret[10] = +5%.
    rets = [0.0] + [0.005] * 9 + [0.05] + [0.005] * 20
    bars = _bars_with_returns(rets)
    f = MaxLottery(window=15)
    out = f(bars)
    peak_idx = 10  # day of the +5% jump
    # First valid MAX only appears once the window is full (need 15 valid rets).
    # ret[0] is NaN by construction (pct_change), so 15 valid rets first occur at index 15.
    # After that, and for the next 15 - (15 - peak_idx) = 10 bars, the window still
    # holds the jump. Check the range [15, peak_idx + 15).
    for i in range(15, peak_idx + 15):
        assert out.iloc[i] == pytest.approx(0.05, rel=1e-6)


def test_max_lottery_is_positive_for_typical_returns() -> None:
    """Any positive daily return in the window should yield a positive MAX."""
    rets = [0.0] + [0.002] * 40
    bars = _bars_with_returns(rets)
    f = MaxLottery(window=20)
    val = f(bars).dropna().iloc[-1]
    assert val > 0.0


def test_max_lottery_name_and_length() -> None:
    f = MaxLottery(window=30)
    bars = _bars_with_returns([0.0] * 50)
    out = f(bars)
    assert out.name == "max_lottery_30"
    assert len(out) == len(bars)


def test_max_lottery_first_window_minus_one_rows_are_nan() -> None:
    """Strict min_periods=window ⇒ MAX only defined once the window is full."""
    f = MaxLottery(window=10)
    bars = _bars_with_returns([0.0] * 30)
    out = f(bars)
    # ``pct_change`` NaN at index 0 + window of 10 ⇒ first valid at index >= 10.
    first_valid = out.first_valid_index()
    assert first_valid is not None and first_valid >= 10


def test_max_lottery_window_validation() -> None:
    with pytest.raises(ValueError):
        MaxLottery(window=1)
    with pytest.raises(ValueError):
        MaxLottery(window=20, min_periods=0)
    with pytest.raises(ValueError):
        MaxLottery(window=20, min_periods=21)


def test_max_lottery_handles_empty_frame() -> None:
    f = MaxLottery(window=10)
    empty = pd.DataFrame({"ts": [], "open": [], "high": [], "low": [], "close": [], "volume": []})
    out = f(empty)
    assert len(out) == 0


def test_max_lottery_handles_nan_close() -> None:
    """A NaN close in the middle of the series should not break MAX computation."""
    rets = [0.0, 0.01, 0.02, 0.03, 0.04, 0.05, 0.06, 0.07]
    bars = _bars_with_returns(rets)
    bars.loc[3, "close"] = np.nan
    f = MaxLottery(window=3)
    out = f(bars)
    # After the NaN, MAX should still eventually recover to a finite number
    assert out.dropna().shape[0] > 0


def test_max_lottery_lookahead_truncation_invariance() -> None:
    """Appending future rows must NOT change the MAX at any past bar."""
    long_rets = [0.0] + [0.001] * 100
    short_rets = long_rets[:60]
    long_bars = _bars_with_returns(long_rets)
    short_bars = _bars_with_returns(short_rets)
    f = MaxLottery(window=20)
    long_out = f(long_bars)
    short_out = f(short_bars)
    # First 60 rows must be identical.
    pd.testing.assert_series_equal(
        long_out.iloc[:60].reset_index(drop=True),
        short_out.iloc[:60].reset_index(drop=True),
        check_names=False,
    )


# ---------- max_lottery_ls_weights cross-sectional builder ----------


def test_ls_weights_dollar_neutral() -> None:
    """Dollar-neutral: for every row with both sides populated, sum ≈ 0."""
    # Three names: A grinder (low MAX), B big jumper (high MAX), C middle.
    rets = {
        "A": [0.0] + [0.001] * 60,  # steady tiny gains → low MAX
        "B": [0.0] + [-0.001] * 30 + [0.10] + [-0.001] * 29,  # single 10% pop → high MAX
        "C": [0.0] + [0.003] * 60,  # modest gains → middle MAX
    }
    bundle = _panel_bundle(rets)
    w = max_lottery_ls_weights(bundle, lookback=10, holding=1, quantile=0.34)
    # After the window fills, at least one row should be dollar-neutral.
    nonzero_rows = w.abs().sum(axis=1) > 0
    if nonzero_rows.any():
        # Where the weights are active, the row sum must be ~0 (long = short in $).
        row_sum = w[nonzero_rows].sum(axis=1).abs().max()
        assert row_sum < 1e-9


def test_ls_weights_long_low_max_short_high_max() -> None:
    """After the window fills, name B (has the biggest single-day pop)
    should be in the SHORT leg (negative weight)."""
    rets = {
        "A": [0.0] + [0.001] * 60,
        "B": [0.0] + [-0.001] * 30 + [0.10] + [-0.001] * 29,
        "C": [0.0] + [0.003] * 60,
    }
    bundle = _panel_bundle(rets)
    # Quintile 1/3: with 3 names, quantile=0.34 puts 1 name in each bucket.
    w = max_lottery_ls_weights(bundle, lookback=10, holding=1, quantile=0.34)
    # On the pop day + a few after, B is high-MAX. Look at a row well into the
    # holding window post-pop.
    check_row = 35  # ~5 bars after the pop, window=10 still sees it
    assert w.iloc[check_row]["B"] < 0.0
    # A (steady tiny) should be long (bottom MAX).
    assert w.iloc[check_row]["A"] > 0.0


def test_ls_weights_long_only_mode() -> None:
    """long_short=False ⇒ short leg is zero, sum on active rows = +1."""
    rets = {
        "A": [0.0] + [0.001] * 60,
        "B": [0.0] + [-0.001] * 30 + [0.10] + [-0.001] * 29,
        "C": [0.0] + [0.003] * 60,
    }
    bundle = _panel_bundle(rets)
    w = max_lottery_ls_weights(bundle, lookback=10, holding=1, quantile=0.34, long_short=False)
    assert (w >= 0).all().all()
    # Rows with any activity should sum to +1.
    active = w.sum(axis=1) > 0
    if active.any():
        assert (w[active].sum(axis=1) - 1.0).abs().max() < 1e-9


def test_ls_weights_holding_period_gating() -> None:
    """Between rebalances (holding > 1), weights carry forward from the last
    rebalance bar. So consecutive non-rebalance rows must have identical weights."""
    rets = {
        "A": [0.0] + [0.001] * 60,
        "B": [0.0] + [-0.001] * 30 + [0.10] + [-0.001] * 29,
        "C": [0.0] + [0.003] * 60,
    }
    bundle = _panel_bundle(rets)
    w = max_lottery_ls_weights(bundle, lookback=10, holding=5, quantile=0.34)
    # Rows 40, 41, 42, 43 (all between rebalance bars 40 and 45) should be identical.
    for tkr in ["A", "B", "C"]:
        assert w.iloc[40][tkr] == pytest.approx(w.iloc[41][tkr])
        assert w.iloc[41][tkr] == pytest.approx(w.iloc[42][tkr])
        assert w.iloc[42][tkr] == pytest.approx(w.iloc[43][tkr])


def test_ls_weights_empty_bundle() -> None:
    """Empty close panel ⇒ empty output (no crash)."""
    bundle = {"close": pd.DataFrame()}
    w = max_lottery_ls_weights(bundle, lookback=5, holding=1)
    assert w.empty


def test_ls_weights_pit_masked_cells_excluded() -> None:
    """NaN cells in ``close`` (non-member / delisted PIT-mask) must be excluded
    from the ranking and receive zero weight."""
    rets = {
        "A": [0.0] + [0.001] * 60,
        "B": [0.0] + [-0.001] * 30 + [0.10] + [-0.001] * 29,
        "C": [0.0] + [0.003] * 60,
    }
    bundle = _panel_bundle(rets)
    # NaN out B's close everywhere after bar 40 (simulate a member exit).
    bundle["close"].loc[bundle["close"].index[40:], "B"] = np.nan
    w = max_lottery_ls_weights(bundle, lookback=10, holding=1, quantile=0.34)
    # B must get zero weight on the NaN rows.
    assert (w.loc[bundle["close"].index[40:], "B"] == 0.0).all()


def test_ls_weights_causal_truncation_invariance() -> None:
    """Extending the panel with future rows must NOT change past-bar weights.

    The fundamental no-lookahead invariant: signal at t reads only [.., t]."""
    rets_long = {
        "A": [0.0] + [0.001] * 100,
        "B": [0.0] + [-0.001] * 30 + [0.10] + [-0.001] * 69,
        "C": [0.0] + [0.003] * 100,
    }
    bundle_long = _panel_bundle(rets_long)
    bundle_short = {"close": bundle_long["close"].iloc[:60].copy()}

    w_long = max_lottery_ls_weights(bundle_long, lookback=10, holding=1, quantile=0.34)
    w_short = max_lottery_ls_weights(bundle_short, lookback=10, holding=1, quantile=0.34)
    pd.testing.assert_frame_equal(
        w_long.iloc[:60].reset_index(drop=True),
        w_short.iloc[:60].reset_index(drop=True),
    )


def test_ls_weights_param_validation() -> None:
    bundle = _panel_bundle({"A": [0.0] * 30, "B": [0.0] * 30})
    with pytest.raises(ValueError):
        max_lottery_ls_weights(bundle, lookback=1)
    with pytest.raises(ValueError):
        max_lottery_ls_weights(bundle, lookback=10, holding=0)
    with pytest.raises(ValueError):
        max_lottery_ls_weights(bundle, lookback=10, quantile=0.0)
    with pytest.raises(ValueError):
        max_lottery_ls_weights(bundle, lookback=10, quantile=0.6)


# ---------- LotteryAnomaly strategy container ----------


def test_lottery_anomaly_delegates_to_builder() -> None:
    """Strategy is a thin wrapper; its weights must equal the free-function output."""
    rets = {
        "A": [0.0] + [0.001] * 60,
        "B": [0.0] + [-0.001] * 30 + [0.10] + [-0.001] * 29,
        "C": [0.0] + [0.003] * 60,
    }
    bundle = _panel_bundle(rets)
    strat = LotteryAnomaly(lookback=10, holding=1, quantile=0.34)
    w_strat = strat.target_weights(bundle)
    w_fn = max_lottery_ls_weights(bundle, lookback=10, holding=1, quantile=0.34)
    pd.testing.assert_frame_equal(w_strat, w_fn)


def test_lottery_anomaly_callable_delegates() -> None:
    rets = {
        "A": [0.0] + [0.001] * 60,
        "B": [0.0] + [-0.001] * 30 + [0.10] + [-0.001] * 29,
        "C": [0.0] + [0.003] * 60,
    }
    bundle = _panel_bundle(rets)
    strat = LotteryAnomaly(lookback=10, holding=1, quantile=0.34)
    pd.testing.assert_frame_equal(strat(bundle), strat.target_weights(bundle))


def test_lottery_anomaly_param_validation() -> None:
    with pytest.raises(ValueError):
        LotteryAnomaly(lookback=1)
    with pytest.raises(ValueError):
        LotteryAnomaly(lookback=20, holding=0)
    with pytest.raises(ValueError):
        LotteryAnomaly(lookback=20, quantile=0.0)
    with pytest.raises(ValueError):
        LotteryAnomaly(lookback=20, quantile=0.6)
