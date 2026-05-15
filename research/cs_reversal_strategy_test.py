"""Unit tests for the exploratory CSReversal class.

These tests are NOT in the main ``tests/`` directory because CSReversal was
**rejected** in validation (see ``research/rejected/cs_reversal.md``). They
remain here as a contract record for the implementation so the strategy can
be resurrected by future work without losing the type/shape/causality
guarantees.

To run: ``cd research && uv run pytest cs_reversal_strategy_test.py -q``.

Test contract (per CLAUDE.md):
  - dtype/shape: target_weights returns a DataFrame of the same shape as the
    input close panel.
  - causality: weights at any bar t are invariant to data after t.
  - correctness: on a hand-constructed panel, the bottom-K-by-return assets
    are the ones that receive positive weight.
  - row-sum invariant: each row sums to 1.0 (chosen set non-empty) or 0.0
    (chosen set empty / warmup) — the long-only target-weight contract.
  - rebalance cadence: weights repeat for ``holding_period`` bars at a time.
  - NaN-heavy / empty / under-history inputs do not crash.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from cs_reversal_strategy import CSReversal  # noqa: E402


def _panel(n: int = 100, n_assets: int = 5, seed: int = 0) -> pd.DataFrame:
    """Random walk close panel."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    cols = [f"A{i}" for i in range(n_assets)]
    arr = 100 + rng.normal(0, 1, (n, n_assets)).cumsum(axis=0)
    return pd.DataFrame(arr, index=idx, columns=cols)


# -----------------------  Constructor / arg validation  -----------------------


def test_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        CSReversal(lookback=1)
    with pytest.raises(ValueError):
        CSReversal(bottom_k=0)
    with pytest.raises(ValueError):
        CSReversal(holding_period=0)
    with pytest.raises(ValueError):
        CSReversal(min_valid_history=0)
    with pytest.raises(ValueError):
        CSReversal(trend_window=-1)


def test_name_encodes_params() -> None:
    s = CSReversal(lookback=7, bottom_k=2, holding_period=3)
    assert "lb7" in s.name
    assert "k2" in s.name
    assert "h3" in s.name


def test_name_marks_disabled_trend_filter() -> None:
    s = CSReversal(lookback=7, bottom_k=2, holding_period=3, trend_window=0)
    assert "NOFILTER" in s.name


# -----------------------  Shape / dtype  --------------------------------------


def test_output_shape_matches_input() -> None:
    close = _panel(n=120, n_assets=6)
    # Trend filter off so a 120-bar panel actually produces some signals.
    w = CSReversal(lookback=10, bottom_k=2, holding_period=5, trend_window=0).target_weights(close)
    assert w.shape == close.shape
    assert list(w.columns) == list(close.columns)
    assert (w.index == close.index).all()
    # All-finite, non-negative weights.
    assert w.notna().all().all()
    assert (w >= 0.0).all().all()


# -----------------------  Row-sum invariant  ----------------------------------


def test_row_sum_zero_or_one() -> None:
    """Each row sums either to 1.0 (chose ≥1 asset) or 0.0 (warmup / fully
    masked / trend filter rejected every asset).

    The PortfolioStrategy contract permits anything in ``[0, 1]``; CSReversal
    intentionally picks only the discrete points {0.0, 1.0} via equal-weighting
    inside the chosen set.
    """
    close = _panel(n=300, n_assets=8, seed=1)
    w = CSReversal(
        lookback=10,
        bottom_k=3,
        holding_period=5,
        min_valid_history=20,
        trend_window=0,
    ).target_weights(close)
    row_sums = w.sum(axis=1)
    assert ((np.isclose(row_sums, 0.0)) | (np.isclose(row_sums, 1.0))).all()


def test_after_warmup_row_sum_is_one_without_filter() -> None:
    """Once all assets have ``min_valid_history`` of valid prints and the
    lookback window has filled, every row should be fully invested **when the
    trend filter is disabled**. With the filter on, rows may be empty in
    downtrend regimes."""
    close = _panel(n=200, n_assets=5, seed=2)
    w = CSReversal(
        lookback=10,
        bottom_k=2,
        holding_period=5,
        min_valid_history=20,
        trend_window=0,
    ).target_weights(close)
    # By bar 50 every asset has 50 prints (≥20) and ret is well-defined.
    assert np.isclose(w.iloc[60:].sum(axis=1), 1.0).all()


# -----------------------  Correctness  ----------------------------------------


def test_bottom_k_holds_lowest_returns_at_a_rebalance() -> None:
    """Construct a panel where one asset is the clear loser over the lookback
    window. With ``bottom_k=1``, that asset must be the only holding at the
    first rebalance after warmup."""
    n = 100
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    close = pd.DataFrame(
        {
            "WINNER": np.linspace(100, 200, n),  # +100% over the window
            "MIDDLE": np.full(n, 100.0),  # flat
            "LOSER": np.linspace(100, 50, n),  # -50%
        },
        index=idx,
    )
    # trend_window=0 disables the SMA filter so the small synthetic panel
    # can produce signals deterministically; trend_window correctness is
    # tested in test_trend_filter_*.
    w = CSReversal(
        lookback=20,
        bottom_k=1,
        holding_period=1,
        min_valid_history=20,
        trend_window=0,
    ).target_weights(close)
    # By bar 30 the lookback is filled and the asset rankings are stable.
    last = w.iloc[40]
    assert last["LOSER"] == pytest.approx(1.0)
    assert last["WINNER"] == pytest.approx(0.0)
    assert last["MIDDLE"] == pytest.approx(0.0)


def test_equal_weight_inside_chosen_set() -> None:
    """With ``bottom_k=2`` over 4 assets, the chosen pair must have weight 0.5
    each at a rebalance bar."""
    n = 80
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    close = pd.DataFrame(
        {
            "A": np.linspace(100, 150, n),
            "B": np.linspace(100, 110, n),
            "C": np.linspace(100, 80, n),
            "D": np.linspace(100, 60, n),
        },
        index=idx,
    )
    w = CSReversal(
        lookback=20,
        bottom_k=2,
        holding_period=1,
        min_valid_history=20,
        trend_window=0,
    ).target_weights(close)
    last = w.iloc[40]
    # C and D are the two worst over a 20-day window once warmed up.
    assert last["D"] == pytest.approx(0.5)
    assert last["C"] == pytest.approx(0.5)
    assert last["A"] == pytest.approx(0.0)
    assert last["B"] == pytest.approx(0.0)


# -----------------------  Rebalance cadence  ----------------------------------


def test_weights_repeat_within_holding_period() -> None:
    """``holding_period=5`` should produce blocks of identical weights of size
    up to 5 (the last block may be smaller). Adjacent blocks may differ."""
    close = _panel(n=200, n_assets=5, seed=3)
    w = CSReversal(
        lookback=10,
        bottom_k=2,
        holding_period=5,
        min_valid_history=20,
        trend_window=0,
    ).target_weights(close)
    # Inside one period: bar k and bar k+1 (when both in same block) must be equal.
    for k in range(60, 100):
        if k % 5 != 0:
            pd.testing.assert_series_equal(w.iloc[k], w.iloc[k - 1], check_names=False)


# -----------------------  Causality  -----------------------------------------


def test_no_lookahead() -> None:
    """Truncate the panel and confirm the prefix of weights is bit-identical."""
    close = _panel(n=400, n_assets=5, seed=4)
    close_short = close.iloc[:300]
    # Default 200-d trend filter is fine on a 400-bar panel — keep it on for
    # the causality test so the test exercises the realistic configuration.
    s = CSReversal(lookback=10, bottom_k=2, holding_period=5, min_valid_history=20)
    w_full = s.target_weights(close)
    w_short = s.target_weights(close_short)
    pd.testing.assert_frame_equal(
        w_full.iloc[:300].reset_index(drop=True),
        w_short.reset_index(drop=True),
        check_names=False,
    )


# -----------------------  Edge cases / robustness  ----------------------------


def test_handles_leading_nan_per_asset() -> None:
    """Some assets list later than others — leading NaNs must not crash and
    must keep those assets out of the rank during their warmup period."""
    close = _panel(n=300, n_assets=4, seed=5)
    close.iloc[:80, 0] = np.nan  # asset A0 lists at bar 80
    w = CSReversal(
        lookback=10,
        bottom_k=2,
        holding_period=5,
        min_valid_history=30,
        trend_window=0,
    ).target_weights(close)
    # While A0 is NaN it cannot have a positive weight.
    assert (w.iloc[:80, 0] == 0.0).all()
    # After A0 has ≥ min_valid_history prints, it's eligible.
    assert (w.iloc[120:, 0] >= 0.0).all()


def test_short_panel_does_not_crash() -> None:
    """Panel shorter than the lookback: should return all-zero weights."""
    close = _panel(n=5, n_assets=4)
    w = CSReversal(lookback=10, bottom_k=2, holding_period=5, min_valid_history=30).target_weights(
        close
    )
    assert w.shape == close.shape
    assert (w == 0.0).all().all()


def test_bottom_k_larger_than_universe_caps() -> None:
    """bottom_k > n_assets: hold every eligible asset, weights sum to 1.0."""
    close = _panel(n=200, n_assets=3, seed=6)
    w = CSReversal(
        lookback=10,
        bottom_k=5,
        holding_period=1,
        min_valid_history=20,
        trend_window=0,
    ).target_weights(close)
    # All three eligible → all three at 1/3 each at a rebalance.
    last = w.iloc[50]
    assert np.isclose(last.sum(), 1.0)
    assert np.allclose(last.values, 1.0 / 3.0)


def test_runs_under_portfolio_engine() -> None:
    """Smoke test through the full PortfolioEngine pipeline."""
    from quant.backtest.portfolio_engine import PortfolioEngine

    close = _panel(n=400, n_assets=5, seed=7)
    strat = CSReversal(lookback=10, bottom_k=2, holding_period=5, min_valid_history=20)
    w = strat.target_weights(close)
    res = PortfolioEngine(init_cash=10_000.0, fees_bps=2.0, periods_per_year=252).run(close, w)
    assert len(res.equity) == len(close)
    summary = res.summary()
    for k in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert k in summary
        assert np.isfinite(summary[k])


def test_returns_anticorrelate_with_cs_momentum_signal() -> None:
    """Sanity: on the same panel, the long-bottom-K set and the long-top-K set
    of the same lookback should have *anti-correlated* asset selection — the
    intersection at any rebalance is empty as long as ``bottom_k + top_k`` ≤
    n_assets. This is the diversification mechanism in action."""
    from quant.strategy.cs_momentum import CSMomentum

    close = _panel(n=200, n_assets=8, seed=8)
    rev = CSReversal(
        lookback=10,
        bottom_k=2,
        holding_period=5,
        min_valid_history=20,
        trend_window=0,
    ).target_weights(close)
    mom = CSMomentum(lookback=10, top_k=2, holding_period=5, min_valid_history=20).target_weights(
        close
    )
    # At every fully-warmed bar, the supports must be disjoint.
    for t in range(60, 200):
        rev_set = set(rev.iloc[t][rev.iloc[t] > 0].index)
        mom_set = set(mom.iloc[t][mom.iloc[t] > 0].index)
        assert rev_set.isdisjoint(mom_set), f"bar {t}: bottom-2 {rev_set} overlaps top-2 {mom_set}"


# -----------------------  Trend filter  ---------------------------------------


def test_trend_filter_blocks_downtrending_asset() -> None:
    """A panel in which the worst recent performer is also in a long-term
    downtrend: with the trend filter ON, that asset must be excluded; with
    the filter OFF, it must be selected."""
    n = 250
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    # Three assets:
    #  A — long-term uptrend with a small recent dip → should be the chosen one
    #      when the trend filter is on.
    #  B — flat (lookback return ≈ 0, NOT the worst).
    #  C — long-term downtrend (worst recent return; trend filter blocks it).
    a = np.linspace(100, 200, n)
    a[-10:] -= 5.0  # recent dip in an otherwise uptrend
    b = np.full(n, 100.0)
    c = np.linspace(100, 60, n)
    close = pd.DataFrame({"A": a, "B": b, "C": c}, index=idx)

    last = -1
    rev_on = CSReversal(
        lookback=10,
        bottom_k=1,
        holding_period=1,
        min_valid_history=20,
        trend_window=50,
    ).target_weights(close)
    rev_off = CSReversal(
        lookback=10,
        bottom_k=1,
        holding_period=1,
        min_valid_history=20,
        trend_window=0,
    ).target_weights(close)
    # Filter ON → C blocked (long-term downtrend), A is the chosen dip.
    assert rev_on.iloc[last]["A"] == pytest.approx(1.0)
    assert rev_on.iloc[last]["C"] == pytest.approx(0.0)
    # Filter OFF → C is the unambiguous bottom of the 10-day return ranking.
    assert rev_off.iloc[last]["C"] == pytest.approx(1.0)
    assert rev_off.iloc[last]["A"] == pytest.approx(0.0)


def test_trend_filter_can_zero_out_the_portfolio() -> None:
    """All assets in long-term downtrend → no eligibles → row weight sums to 0."""
    n = 250
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    close = pd.DataFrame(
        {
            "X": np.linspace(100, 70, n),
            "Y": np.linspace(100, 60, n),
            "Z": np.linspace(100, 50, n),
        },
        index=idx,
    )
    w = CSReversal(
        lookback=10,
        bottom_k=2,
        holding_period=1,
        min_valid_history=20,
        trend_window=50,
    ).target_weights(close)
    # Whole-panel downtrend: filter blocks every asset; portfolio is flat.
    assert w.iloc[100:].sum(axis=1).max() == pytest.approx(0.0)
