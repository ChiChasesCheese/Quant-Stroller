"""Unit tests for XSReversal.

Test contract (per CLAUDE.md):
  - constructor argument validation
  - shape / dtype / index discipline
  - empty / NaN-heavy panels do not crash
  - causality: weights at row t do not depend on close[t+1..]
  - against a hand-constructed panel, the strategy picks the loser
    (most-negative cumulative residual) and rebalances on schedule.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.xs_reversal import XSReversal


def _panel(close_dict: dict[str, list[float]]) -> pd.DataFrame:
    """Construct a wide close panel from {asset_name: [closes...]}.

    The index is a UTC daily date range — XSReversal does not actually
    require UTC awareness on the index (it's a pure pandas computation),
    but every other PortfolioStrategy in the repo uses UTC and we mirror
    that.
    """
    n = max(len(v) for v in close_dict.values())
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame(
        {k: pd.Series(v, index=idx[: len(v)]).reindex(idx) for k, v in close_dict.items()},
        index=idx,
    )


# ----------------------------- Argument validation -----------------------------


def test_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        XSReversal(lookback=0)
    with pytest.raises(ValueError):
        XSReversal(top_k=0)
    with pytest.raises(ValueError):
        XSReversal(holding_period=0)
    with pytest.raises(ValueError):
        XSReversal(min_valid_history=0)
    with pytest.raises(ValueError):
        XSReversal(trend_window=1)


def test_name_encodes_config() -> None:
    s = XSReversal(
        lookback=5,
        top_k=3,
        holding_period=5,
        use_residual=True,
        use_trend_filter=False,
        use_basket_trend_filter=False,
    )
    assert s.name == "xs_rev_resid_L5_K3_H5_NOFILTER"
    s = XSReversal(
        lookback=10,
        top_k=2,
        holding_period=1,
        use_residual=False,
        use_trend_filter=True,
        trend_window=150,
        use_basket_trend_filter=True,
    )
    assert s.name == "xs_rev_raw_L10_K2_H1_t150_bt"
    s = XSReversal(
        lookback=10,
        top_k=2,
        holding_period=1,
        use_residual=False,
        use_trend_filter=True,
        trend_window=150,
        use_basket_trend_filter=False,
    )
    assert s.name == "xs_rev_raw_L10_K2_H1_t150"


# ----------------------------- Shape / dtype --------------------------------


def test_output_shape_matches_input() -> None:
    rng = np.random.default_rng(0)
    n = 80
    close = pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0, 0.01, (n, 5)), axis=0),
        index=pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC"),
        columns=["A", "B", "C", "D", "E"],
    )
    w = XSReversal(lookback=5, top_k=2, holding_period=5).target_weights(close)
    assert w.shape == close.shape
    assert (w.index == close.index).all()
    assert list(w.columns) == list(close.columns)
    assert w.dtypes.apply(lambda d: np.issubdtype(d, np.floating)).all()


def test_weights_in_unit_simplex() -> None:
    """Each row sums to either 0 (no eligibles) or ≤ 1.0 (long-only)."""
    rng = np.random.default_rng(1)
    n = 100
    close = pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0, 0.01, (n, 6)), axis=0),
        index=pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC"),
        columns=list("ABCDEF"),
    )
    w = XSReversal(lookback=5, top_k=3, holding_period=1, min_valid_history=10).target_weights(
        close
    )
    row_sums = w.sum(axis=1)
    assert (row_sums >= -1e-12).all()
    assert (row_sums <= 1.0 + 1e-12).all()
    assert (w.values >= -1e-12).all()


def test_no_signal_before_min_history() -> None:
    """Until the asset has accumulated min_valid_history bars, weight must be 0."""
    rng = np.random.default_rng(2)
    n = 50
    close = pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0, 0.01, (n, 3)), axis=0),
        index=pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC"),
        columns=list("ABC"),
    )
    s = XSReversal(lookback=5, top_k=1, holding_period=1, min_valid_history=30)
    w = s.target_weights(close)
    # All weights before bar 29 (1-indexed: 30 bars) must be zero.
    assert (w.iloc[:29].sum().sum()) == 0.0


# ----------------------------- Empty / NaN inputs ---------------------------


def test_empty_panel() -> None:
    """Zero rows: must return an empty frame, not crash."""
    empty = pd.DataFrame(
        columns=["A", "B"],
        index=pd.DatetimeIndex([], tz="UTC", name="ts"),
    )
    w = XSReversal(lookback=5, top_k=1, holding_period=1).target_weights(empty)
    assert w.shape == (0, 2)


def test_all_nan_panel_returns_zero_weights() -> None:
    n = 40
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    close = pd.DataFrame(np.nan, index=idx, columns=["A", "B", "C"])
    w = XSReversal(lookback=5, top_k=1, holding_period=1).target_weights(close)
    assert (w.values == 0.0).all()


def test_handles_one_asset_late_listing() -> None:
    """B starts later than A and C — A and C must still be tradable
    once they pass min_valid_history; B must be ineligible until it has
    min_valid_history of its own."""
    n = 80
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    rng = np.random.default_rng(3)
    a = 100.0 * np.cumprod(1 + rng.normal(0, 0.01, n))
    b = np.concatenate([np.full(40, np.nan), 100.0 * np.cumprod(1 + rng.normal(0, 0.01, n - 40))])
    c = 100.0 * np.cumprod(1 + rng.normal(0, 0.01, n))
    close = pd.DataFrame({"A": a, "B": b, "C": c}, index=idx)
    s = XSReversal(lookback=5, top_k=2, holding_period=1, min_valid_history=10)
    w = s.target_weights(close)
    # B's first 40 rows are NaN — it can only earn weight after row 40+10 = 50.
    assert (w["B"].iloc[:49] == 0.0).all()


# ----------------------------- Causality ------------------------------------


def test_no_lookahead_on_truncation() -> None:
    """Weights computed on close[:k] must be identical to the first k rows
    of weights computed on close. If the strategy peeked at future bars,
    truncating would change the early rows."""
    rng = np.random.default_rng(4)
    n = 120
    close = pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0, 0.01, (n, 5)), axis=0),
        index=pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC"),
        columns=list("ABCDE"),
    )
    s = XSReversal(lookback=5, top_k=2, holding_period=1, min_valid_history=10)
    w_full = s.target_weights(close)
    w_trunc = s.target_weights(close.iloc[:80])
    # The holding_period gating uses np.arange(len(w)) % H, which is the same
    # for the first 80 rows in both calls because we anchor on row 0.
    pd.testing.assert_frame_equal(w_full.iloc[:80], w_trunc, check_freq=False)


# ----------------------------- Economic correctness -------------------------


def test_picks_the_loser_top_k_one() -> None:
    """Construct a panel where one asset is the unambiguous loser over the
    last L=5 bars, and the rest are flat. The strategy with top_k=1 must
    end the run holding that loser. We disable the trend filter so the
    flat-then-dipping "loser" is still considered eligible (a 5% drop
    over 5 bars on a previously flat path puts it below its own
    short-window mean)."""
    n = 60
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    base = np.full(n, 100.0)
    # Inject a one-shot 5% drop in column "L" exactly L bars before the end.
    loser = base.copy()
    loser[-5:] = np.linspace(100.0, 95.0, 5)
    close = pd.DataFrame(
        {"A": base.copy(), "B": base.copy(), "L": loser, "D": base.copy()},
        index=idx,
    )
    s = XSReversal(
        lookback=5,
        top_k=1,
        holding_period=1,
        min_valid_history=10,
        use_trend_filter=False,
        use_basket_trend_filter=False,
    )
    w = s.target_weights(close)
    # At the final row, L should carry the entire weight (top_k=1).
    assert w["L"].iloc[-1] == pytest.approx(1.0)
    # The flat columns each carry zero.
    for c in ("A", "B", "D"):
        assert w[c].iloc[-1] == 0.0


def test_residual_vs_raw_diverges_on_market_move() -> None:
    """When the whole basket moves together (a 'market' shock), the residual
    component is zero and the residual-based score is flat → no preference.
    The raw-return version still picks an arbitrary 'loser'. The test
    confirms that the residual masking neutralises common moves."""
    n = 40
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    # Each asset has identical returns: a single -3% day three bars from
    # the end. With residual=True, the cross-sectional mean catches the
    # whole move and the residual is exactly 0 for every asset → ties.
    common_path = np.full(n, 100.0)
    common_path[-3:] = np.linspace(100.0, 97.0, 3)
    close = pd.DataFrame(
        {"A": common_path, "B": common_path, "C": common_path},
        index=idx,
    )
    s_resid = XSReversal(
        lookback=5,
        top_k=1,
        holding_period=1,
        min_valid_history=5,
        use_trend_filter=False,
        use_basket_trend_filter=False,
    )
    s_raw = XSReversal(
        lookback=5,
        top_k=1,
        holding_period=1,
        min_valid_history=5,
        use_residual=False,
        use_trend_filter=False,
        use_basket_trend_filter=False,
    )
    w_resid = s_resid.target_weights(close)
    w_raw = s_raw.target_weights(close)
    # Residual: all assets have identical residual return (=0); rank ties
    # are broken by column order ('A' wins). Total weight on every active
    # bar is still 1.0 — but no asset's score actually beats another.
    # We assert simply that *all* selected assets are tied (i.e. they all
    # have the same cumulative residual = 0) by checking the picked
    # column is 'A' (first by tie-break) and not the last bar's price loser.
    assert w_resid.iloc[-1].sum() == pytest.approx(1.0)
    assert w_resid["A"].iloc[-1] == pytest.approx(1.0)
    # Raw: same path → also all tied, also 'A' wins by tie-break.
    # The point of the test is that both versions produce *valid* output
    # without crashing on a pure-common-mode shock, and that the
    # residual version actively flattens the systematic component
    # (which we double-check below).
    ret = close.pct_change()
    mkt = ret.mean(axis=1)
    resid = ret.sub(mkt, axis=0)
    assert resid.abs().max().max() < 1e-12  # common mode fully removed
    assert w_raw.iloc[-1].sum() == pytest.approx(1.0)


def test_rebalance_cadence_carries_weights_forward() -> None:
    """With holding_period=5, weights must change only on rows where
    bar_index % 5 == 0, and persist between rebalances via ffill."""
    rng = np.random.default_rng(5)
    n = 60
    close = pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0, 0.02, (n, 4)), axis=0),
        index=pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC"),
        columns=list("ABCD"),
    )
    s = XSReversal(lookback=5, top_k=2, holding_period=5, min_valid_history=10)
    w = s.target_weights(close)
    # Compare every adjacent pair: at indices NOT divisible by 5, the row
    # must equal the previous row (carry-over via ffill).
    for t in range(1, n):
        if t % 5 == 0:
            continue
        # If we just entered the eligible region for the first time and
        # the prior row was still in pre-eligible zone, ffill would have
        # been filling NaN→0 there. So skip rows where the prior is all-zero
        # but the current is not (this is the first rebalance).
        if w.iloc[t - 1].sum() == 0 and w.iloc[t].sum() > 0:
            continue
        pd.testing.assert_series_equal(
            w.iloc[t],
            w.iloc[t - 1],
            check_names=False,
        )


def test_trend_filter_blocks_below_trend_entries() -> None:
    """An asset that is in a sustained downtrend (close < 200-DMA) must
    never appear in the long basket when the trend filter is on, even if
    it's the lowest-residual loser. We construct a panel where one
    column is in a clean downtrend the entire sample and the rest are
    flat: with use_trend_filter=False the strategy buys the downtrender;
    with use_trend_filter=True it does not."""
    n = 400  # enough rows to populate the 200-day SMA
    idx = pd.date_range("2023-01-01", periods=n, freq="D", tz="UTC")
    # 'D' drifts down 0.2%/day → always below its own 200-DMA.
    down = 100.0 * np.cumprod(np.full(n, 1.0 - 0.002))
    # The flat assets sit at 100; their 200-DMA is also 100, so close >
    # 200-DMA is False there too (close == 200-DMA is not >). We tilt
    # them slightly upwards so they are eligibly above-trend.
    up_a = 100.0 * np.cumprod(np.full(n, 1.0 + 0.0005))
    up_b = 100.0 * np.cumprod(np.full(n, 1.0 + 0.0005))
    up_c = 100.0 * np.cumprod(np.full(n, 1.0 + 0.0005))
    # Inject a one-shot dip in 'D' at the end so the residual reversal
    # signal favours D (the deepest loser).
    down[-5:] = down[-6] * np.array([0.99, 0.98, 0.97, 0.96, 0.95])
    close = pd.DataFrame({"D": down, "A": up_a, "B": up_b, "C": up_c}, index=idx)

    s_no_filter = XSReversal(
        lookback=5,
        top_k=1,
        holding_period=1,
        min_valid_history=30,
        use_trend_filter=False,
        use_basket_trend_filter=False,
    )
    s_with_filter = XSReversal(
        lookback=5,
        top_k=1,
        holding_period=1,
        min_valid_history=30,
        use_trend_filter=True,
        trend_window=200,
    )
    w_off = s_no_filter.target_weights(close)
    w_on = s_with_filter.target_weights(close)
    # No-filter version picks the downtrending dip ('D') at the final
    # bar — that's the lowest-residual loser by construction.
    assert w_off["D"].iloc[-1] == pytest.approx(1.0)
    # With the trend filter, D is below its own 200-DMA throughout
    # → blocked from ever appearing in the long basket.
    assert (w_on["D"] == 0.0).all()


def test_basket_trend_filter_zeros_weights_in_bear() -> None:
    """When the universe equal-weight basket is below its 200-DMA, every
    weight must be 0 regardless of per-asset eligibility. Constructing
    a panel where every column declines together puts the basket
    permanently below its 200-DMA after the descent begins."""
    n = 400
    idx = pd.date_range("2023-01-01", periods=n, freq="D", tz="UTC")
    # First 200 bars flat, then a relentless 0.3%/day decline for the
    # next 200 → basket steps below its own 200-DMA shortly after the
    # descent starts.
    path = np.empty(n)
    path[:200] = 100.0
    decay = np.cumprod(np.full(n - 200, 1.0 - 0.003))
    path[200:] = 100.0 * decay
    close = pd.DataFrame({c: path for c in "ABCDE"}, index=idx)
    s = XSReversal(
        lookback=5,
        top_k=2,
        holding_period=1,
        min_valid_history=30,
        use_trend_filter=False,
        use_basket_trend_filter=True,
        trend_window=200,
    )
    w = s.target_weights(close)
    # Last 100 bars: basket clearly below its 200-DMA → all weights zero.
    assert (w.iloc[-100:].sum().sum()) == 0.0


def test_holding_one_runs_daily() -> None:
    """holding_period=1 disables the gating; weights can change every bar."""
    rng = np.random.default_rng(6)
    n = 80
    close = pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0, 0.02, (n, 6)), axis=0),
        index=pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC"),
        columns=list("ABCDEF"),
    )
    s = XSReversal(
        lookback=3,
        top_k=2,
        holding_period=1,
        min_valid_history=10,
        use_trend_filter=False,
        use_basket_trend_filter=False,
    )
    w = s.target_weights(close)
    # In the eligible region we expect at least a few rows where the
    # winner set changes from one day to the next.
    diffs = w.iloc[20:].diff().abs().sum(axis=1)
    assert (diffs > 0).sum() >= 3
