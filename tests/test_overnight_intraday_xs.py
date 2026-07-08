"""Tests for the overnight/intraday factors and the L/S tug-of-war strategy.

Discipline (per CLAUDE.md):
  - dtype / shape / UTC / column-order preserved through the transform;
  - empty and NaN-heavy inputs do not crash and produce sensible output;
  - causality: signals at bar t are invariant to any data past bar t
    (truncation invariance);
  - a hand-constructed price path exercises the rank/sign logic;
  - the signal function is compatible with ``run_experiment``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.overnight import IntradayReturn, OvernightReturn
from quant.strategy.overnight_intraday_xs import OvernightIntradayXS


def _bars_with_open(open_arr: np.ndarray, close_arr: np.ndarray) -> pd.DataFrame:
    """Wrap open+close arrays into the canonical bars schema."""
    n = len(close_arr)
    assert len(open_arr) == n
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame(
        {
            "ts": idx,
            "open": open_arr.astype(float),
            "high": np.maximum(open_arr, close_arr).astype(float),
            "low": np.minimum(open_arr, close_arr).astype(float),
            "close": close_arr.astype(float),
            "volume": np.full(n, 1_000_000.0),
        }
    ).reset_index(drop=True)


def _panel(
    tickers: list[str], data: dict[str, tuple[np.ndarray, np.ndarray]], n: int
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Build (open, close) wide panels from a per-ticker dict."""
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    opens = pd.DataFrame({t: data[t][0] for t in tickers}, index=idx, dtype=float)
    closes = pd.DataFrame({t: data[t][1] for t in tickers}, index=idx, dtype=float)
    return opens, closes


# -----------------------------  Factor tests  -----------------------------


def test_overnight_return_matches_definition() -> None:
    """OvernightReturn[t] == open[t] / close[t-1] - 1."""
    close = np.array([100.0, 102.0, 101.0, 103.0, 105.0])
    open_ = np.array([100.0, 101.5, 102.5, 101.5, 104.0])
    bars = _bars_with_open(open_, close)
    got = OvernightReturn()(bars)
    # First bar has no prior close ⇒ NaN.
    assert pd.isna(got.iloc[0])
    # Subsequent bars are open[t] / close[t-1] - 1.
    expected = pd.Series(
        [
            np.nan,
            open_[1] / close[0] - 1,
            open_[2] / close[1] - 1,
            open_[3] / close[2] - 1,
            open_[4] / close[3] - 1,
        ]
    )
    for i in range(1, 5):
        assert got.iloc[i] == pytest.approx(expected.iloc[i], rel=1e-12)
    assert got.name == "overnight_return"


def test_intraday_return_matches_definition() -> None:
    """IntradayReturn[t] == close[t] / open[t] - 1."""
    close = np.array([100.0, 102.0, 101.0, 103.0, 105.0])
    open_ = np.array([99.0, 101.5, 102.5, 101.5, 104.0])
    bars = _bars_with_open(open_, close)
    got = IntradayReturn()(bars)
    expected = close / open_ - 1.0
    for i in range(5):
        assert got.iloc[i] == pytest.approx(expected[i], rel=1e-12)
    assert got.name == "intraday_return"


def test_overnight_and_intraday_partition_daily_return_when_multiplied() -> None:
    """(1 + overnight)(1 + intraday) == close[t] / close[t-1] — the two
    sessions partition the full-day return with no overlap and no gap."""
    rng = np.random.default_rng(0)
    n = 100
    open_ = 100 + np.cumsum(rng.normal(0, 0.5, n))
    close = open_ + rng.normal(0, 0.3, n)
    bars = _bars_with_open(open_, close)
    overnight = OvernightReturn()(bars)
    intraday = IntradayReturn()(bars)
    combined = (1 + overnight) * (1 + intraday) - 1
    full_day = pd.Series(close).pct_change()
    # Both are NaN at index 0. Everywhere else must match to machine precision.
    for i in range(1, n):
        assert combined.iloc[i] == pytest.approx(full_day.iloc[i], rel=1e-12, abs=1e-14)


def test_overnight_return_handles_nonpositive_prev_close() -> None:
    """A zero / negative prev close is invalid data — factor emits NaN
    rather than a spurious inf or divide-by-zero warning."""
    close = np.array([100.0, 0.0, 101.0])
    open_ = np.array([99.0, 100.5, 101.5])
    bars = _bars_with_open(open_, close)
    got = OvernightReturn()(bars)
    # Bar 2: prev_close is 0 ⇒ NaN.
    assert pd.isna(got.iloc[2])


# ----------------------------  Strategy tests  ----------------------------


def test_strategy_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        OvernightIntradayXS(lookback=0)
    with pytest.raises(ValueError):
        OvernightIntradayXS(holding=0)
    with pytest.raises(ValueError):
        OvernightIntradayXS(top_frac=0.0)
    with pytest.raises(ValueError):
        OvernightIntradayXS(top_frac=0.7)
    with pytest.raises(ValueError):
        OvernightIntradayXS(min_history=0)


def test_strategy_rejects_misaligned_panels() -> None:
    n = 20
    idx1 = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    idx2 = pd.date_range("2020-02-01", periods=n, freq="D", tz="UTC")
    o = pd.DataFrame(np.ones((n, 3)), index=idx1, columns=["A", "B", "C"])
    c = pd.DataFrame(np.ones((n, 3)), index=idx2, columns=["A", "B", "C"])
    with pytest.raises(ValueError):
        OvernightIntradayXS().target_weights(o, c)


def test_strategy_dollar_neutral_and_gross_two() -> None:
    """Every non-empty row must sum to zero (dollar-neutral) and have a
    gross exposure of exactly 2.0 (long leg 1.0, short leg 1.0)."""
    rng = np.random.default_rng(1)
    n, m = 250, 20
    open_ = 100 + np.cumsum(rng.normal(0, 0.5, size=(n, m)), axis=0)
    close = open_ + rng.normal(0, 0.3, size=(n, m))
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    tickers = [f"T{i:02d}" for i in range(m)]
    o = pd.DataFrame(open_, index=idx, columns=tickers)
    c = pd.DataFrame(close, index=idx, columns=tickers)
    w = OvernightIntradayXS(lookback=5, holding=5, top_frac=0.2, min_history=30).target_weights(
        o, c
    )
    active = w.abs().sum(axis=1) > 0
    net = w.sum(axis=1)
    gross = w.abs().sum(axis=1)
    # Net exposure ≈ 0 on every active row.
    assert (net[active].abs() < 1e-10).all()
    # Gross ≈ 2 on active rows.
    assert (np.abs(gross[active] - 2.0) < 1e-10).all()


def test_strategy_empty_input_does_not_crash() -> None:
    idx = pd.DatetimeIndex([], tz="UTC")
    o = pd.DataFrame(index=idx, columns=["A", "B"], dtype=float)
    c = pd.DataFrame(index=idx, columns=["A", "B"], dtype=float)
    w = OvernightIntradayXS().target_weights(o, c)
    assert w.empty
    assert list(w.columns) == ["A", "B"]


def test_strategy_short_history_returns_zero_weights() -> None:
    """When there is not enough history to compute the score, weights are 0."""
    n, m = 10, 5  # min_history default 60 ⇒ nothing eligible.
    rng = np.random.default_rng(2)
    open_ = 100 + rng.normal(0, 1, (n, m))
    close = open_ + rng.normal(0, 0.5, (n, m))
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    tickers = [f"T{i}" for i in range(m)]
    o = pd.DataFrame(open_, index=idx, columns=tickers)
    c = pd.DataFrame(close, index=idx, columns=tickers)
    w = OvernightIntradayXS(lookback=3, min_history=60).target_weights(o, c)
    assert (w.abs().sum(axis=1) == 0).all()


def test_strategy_hand_case_long_short_sign() -> None:
    """Two names. Name A: high overnight, low intraday consistently → should
    be LONG. Name B: low overnight, high intraday → should be SHORT.

    We build a 400-day path so the min_history default is satisfied.
    """
    n = 400
    rng = np.random.default_rng(3)

    # Random walk in log-space so prices stay positive.
    base_a = 100.0
    base_b = 100.0
    # A: overnight_ret ~ +0.20% (bias up), intraday_ret ~ -0.15%
    on_a = 0.002 + rng.normal(0, 0.001, n)
    intr_a = -0.0015 + rng.normal(0, 0.001, n)
    # B: overnight_ret ~ -0.15%, intraday_ret ~ +0.20%
    on_b = -0.0015 + rng.normal(0, 0.001, n)
    intr_b = 0.002 + rng.normal(0, 0.001, n)

    open_a = np.empty(n)
    close_a = np.empty(n)
    open_b = np.empty(n)
    close_b = np.empty(n)
    close_a[0] = base_a
    open_a[0] = base_a
    close_b[0] = base_b
    open_b[0] = base_b
    for t in range(1, n):
        open_a[t] = close_a[t - 1] * (1 + on_a[t])
        close_a[t] = open_a[t] * (1 + intr_a[t])
        open_b[t] = close_b[t - 1] * (1 + on_b[t])
        close_b[t] = open_b[t] * (1 + intr_b[t])

    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    o = pd.DataFrame({"A": open_a, "B": open_b}, index=idx)
    c = pd.DataFrame({"A": close_a, "B": close_b}, index=idx)
    w = OvernightIntradayXS(lookback=5, holding=1, top_frac=0.5, min_history=30).target_weights(
        o, c
    )
    active = w.abs().sum(axis=1) > 0
    # With top_frac=0.5 and 2 names, the deterministic tie-break picks one long
    # and one short. Verify A is long and B is short on active rows.
    a_weights = w.loc[active, "A"]
    b_weights = w.loc[active, "B"]
    assert (a_weights > 0).all()
    assert (b_weights < 0).all()


def test_strategy_causality_truncation_invariance() -> None:
    """Extending the tail of the input must not change the weights on any
    prefix bar. This is the lookahead invariance check."""
    rng = np.random.default_rng(4)
    n, m = 300, 8
    open_ = 100 + np.cumsum(rng.normal(0, 0.5, size=(n, m)), axis=0)
    close = open_ + rng.normal(0, 0.3, size=(n, m))
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    tickers = [f"T{i}" for i in range(m)]
    o_full = pd.DataFrame(open_, index=idx, columns=tickers)
    c_full = pd.DataFrame(close, index=idx, columns=tickers)
    o_short = o_full.iloc[:200].copy()
    c_short = c_full.iloc[:200].copy()

    strat = OvernightIntradayXS(lookback=5, holding=5, top_frac=0.25, min_history=30)
    w_full = strat.target_weights(o_full, c_full)
    w_short = strat.target_weights(o_short, c_short)

    pd.testing.assert_frame_equal(
        w_full.iloc[:200].reset_index(drop=True),
        w_short.reset_index(drop=True),
        check_names=False,
    )


def test_strategy_rebalance_holds_between_dates() -> None:
    """With holding=5, weights must stay constant between rebalance bars."""
    rng = np.random.default_rng(5)
    n, m = 500, 6
    open_ = 100 + np.cumsum(rng.normal(0, 0.5, size=(n, m)), axis=0)
    close = open_ + rng.normal(0, 0.3, size=(n, m))
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    tickers = [f"T{i}" for i in range(m)]
    o = pd.DataFrame(open_, index=idx, columns=tickers)
    c = pd.DataFrame(close, index=idx, columns=tickers)
    w = OvernightIntradayXS(lookback=3, holding=5, top_frac=0.5, min_history=30).target_weights(
        o, c
    )
    # For any rebalance day 5k, day 5k+1..5k+4 must equal 5k.
    active_rows = np.where(w.abs().sum(axis=1) > 0)[0]
    if len(active_rows) > 5:
        base = active_rows[0]
        # skip forward to a proper rebalance point (base % 5 == 0)
        base = ((base + 4) // 5) * 5
        if base + 4 < n:
            for k in range(1, 5):
                pd.testing.assert_series_equal(
                    w.iloc[base + k].reset_index(drop=True),
                    w.iloc[base].reset_index(drop=True),
                    check_names=False,
                )


def test_signal_fn_bundle_contract() -> None:
    """signal_fn adapter reads open+close from a bundle for run_experiment."""
    rng = np.random.default_rng(6)
    n, m = 200, 5
    open_ = 100 + np.cumsum(rng.normal(0, 0.5, size=(n, m)), axis=0)
    close = open_ + rng.normal(0, 0.3, size=(n, m))
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    tickers = [f"T{i}" for i in range(m)]
    bundle = {
        "open": pd.DataFrame(open_, index=idx, columns=tickers),
        "close": pd.DataFrame(close, index=idx, columns=tickers),
    }
    strat = OvernightIntradayXS(lookback=3, holding=5, min_history=30)
    w = strat.signal_fn(bundle)
    assert w.shape == (n, m)
    assert list(w.columns) == tickers
    # bundle missing keys -> KeyError
    with pytest.raises(KeyError):
        strat.signal_fn({"close": bundle["close"]})
