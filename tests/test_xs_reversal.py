"""Unit tests for XSReversal — cross-sectional short-horizon reversal.

Contract checks (per CLAUDE.md test discipline):
  - constructor argument validation
  - shape / dtype / no-crash on empty, NaN, short panels
  - causality: signal at bar t is invariant to data after t
  - trend filter actually filters (asset below SMA is never selected)
  - cross-section semantics: when the basket has a clear loser-of-the-week
    that also sits above its 200-DMA, that asset shows up in the weights
  - ablation: turning the trend filter off only widens the candidate set,
    never narrows it
  - smoke test through the PortfolioEngine pipeline
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.xs_reversal import XSReversal

# ----------------------------- helpers -----------------------------


def _close_panel(close: np.ndarray, columns: list[str]) -> pd.DataFrame:
    """Build a (ts x asset) close panel; rows = bars, cols = tickers."""
    n = close.shape[0]
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame(close.astype(float), index=idx, columns=columns)


def _gbm_panel(n: int, k: int, seed: int = 0, drift: float = 0.0003) -> pd.DataFrame:
    """k assets, n bars, independent geometric Brownian motion paths."""
    rng = np.random.default_rng(seed)
    rets = rng.normal(drift, 0.012, size=(n, k))
    paths = 100.0 * np.exp(np.cumsum(rets, axis=0))
    cols = [f"A{i}" for i in range(k)]
    return _close_panel(paths, cols)


# ----------------------------- ctor -----------------------------


def test_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        XSReversal(lookback=1)
    with pytest.raises(ValueError):
        XSReversal(top_k=0)
    with pytest.raises(ValueError):
        XSReversal(holding_period=0)
    with pytest.raises(ValueError):
        XSReversal(trend_window=1)
    with pytest.raises(ValueError):
        XSReversal(trend_window=200, min_valid_history=50)


def test_name_encodes_params() -> None:
    s = XSReversal(lookback=7, top_k=3, holding_period=5, trend_window=200)
    assert s.name == "xs_rev_l7_k3_h5_t200"
    s2 = XSReversal(lookback=7, top_k=3, holding_period=5, trend_window=200, use_trend_filter=False)
    assert s2.name.endswith("NOFILTER")


# ----------------------------- shape / dtype -----------------------------


def test_weights_have_panel_shape_and_sum_to_at_most_one() -> None:
    panel = _gbm_panel(n=400, k=5, seed=1)
    w = XSReversal(
        lookback=5, top_k=2, holding_period=5, trend_window=100, min_valid_history=110
    ).target_weights(panel)
    assert w.shape == panel.shape
    assert list(w.columns) == list(panel.columns)
    # Row sums in [0, 1] modulo float noise. 1.0 when basket is full, 0.0 in cash.
    row_sums = w.sum(axis=1)
    assert (row_sums >= -1e-12).all()
    assert (row_sums <= 1.0 + 1e-12).all()


def test_short_panel_does_not_crash_and_yields_all_zero() -> None:
    """Panel shorter than the trend window: no row passes the eligibility gate
    so the strategy stays in cash for the whole sample."""
    panel = _gbm_panel(n=30, k=5, seed=2)
    w = XSReversal(lookback=5, top_k=2, trend_window=200, min_valid_history=210).target_weights(
        panel
    )
    assert w.shape == panel.shape
    assert (w.fillna(0.0).abs().sum().sum()) == 0.0


def test_empty_panel_returns_empty_weights() -> None:
    panel = _close_panel(np.empty((0, 3)), ["A", "B", "C"])
    w = XSReversal().target_weights(panel)
    assert w.shape == (0, 3)


def test_handles_leading_nan_listings() -> None:
    """Two assets with leading-NaN ('not listed yet') series. The strategy must
    not crash and must not select an asset whose history is shorter than
    min_valid_history."""
    panel = _gbm_panel(n=400, k=3, seed=3)
    # Asset 1 doesn't 'list' until bar 250.
    panel.iloc[:250, 1] = np.nan
    w = XSReversal(lookback=5, top_k=1, trend_window=100, min_valid_history=110).target_weights(
        panel
    )
    # Before its 'listing date' + min_valid_history, A1 cannot be chosen.
    assert (w.iloc[:360, 1] == 0.0).all()


# ----------------------------- causality -----------------------------


def test_no_lookahead() -> None:
    """Truncate the panel and verify the prefix of weights is bit-identical."""
    panel = _gbm_panel(n=400, k=5, seed=4)
    strat = XSReversal(
        lookback=5, top_k=2, holding_period=5, trend_window=100, min_valid_history=110
    )
    w_full = strat.target_weights(panel)
    w_short = strat.target_weights(panel.iloc[:300])
    pd.testing.assert_frame_equal(w_full.iloc[:300], w_short, check_freq=False)


# ----------------------------- trend filter semantics -----------------------------


def test_trend_filter_rejects_asset_below_sma() -> None:
    """Construct a 2-asset panel where asset 0 is in a clear downtrend
    (close < 200-DMA at all times after warm-up) and asset 1 is in a clear
    uptrend. Both have synthetic 5-day drawdowns at the same bars. The
    trend filter must keep us out of asset 0 always."""
    n, w = 600, 200
    # asset 0: monotone down from 200 to 80
    a0 = np.linspace(200, 80, n)
    # asset 1: monotone up from 80 to 200
    a1 = np.linspace(80, 200, n)
    # Add identical 5-day drawdowns at the same times so the ranker has
    # something to pick from. Both assets dip ~5% twice late in the sample.
    for t in (500, 550):
        a0[t : t + 5] *= 0.95
        a1[t : t + 5] *= 0.95
    panel = _close_panel(np.column_stack([a0, a1]), ["DOWN", "UP"])
    strat = XSReversal(
        lookback=5, top_k=1, holding_period=5, trend_window=w, min_valid_history=w + 10
    )
    weights = strat.target_weights(panel)
    # DOWN must never have a non-zero weight (always below its own SMA).
    assert (weights["DOWN"] == 0.0).all()


def test_trend_filter_off_widens_eligibility() -> None:
    """Turning the filter off cannot reduce the number of bars on which
    the strategy is invested. (It can only add candidates, never remove.)"""
    panel = _gbm_panel(n=600, k=4, seed=5)
    on = XSReversal(
        lookback=5, top_k=2, trend_window=100, min_valid_history=110, use_trend_filter=True
    )
    off = XSReversal(
        lookback=5, top_k=2, trend_window=100, min_valid_history=110, use_trend_filter=False
    )
    bars_invested_on = (on.target_weights(panel).sum(axis=1) > 0).sum()
    bars_invested_off = (off.target_weights(panel).sum(axis=1) > 0).sum()
    assert bars_invested_off >= bars_invested_on


# ----------------------------- cross-section semantics -----------------------------


def test_picks_the_worst_performer_in_an_uptrending_basket() -> None:
    """Three assets all above their 200-DMA at all times. One has a clear
    5-day drawdown right at the rebalance bar — that asset must show up in
    the bottom-K basket on the immediately following weight assignment."""
    n, w = 600, 200
    base = np.linspace(100, 200, n)  # smooth uptrend, above SMA everywhere
    a0 = base.copy()
    a1 = base.copy()
    a2 = base.copy()
    # Inject a sharp 5-day drawdown on asset 1 ending at bar 595.
    dip_end = 595
    a1[dip_end - 4 : dip_end + 1] *= 0.92
    panel = _close_panel(np.column_stack([a0, a1, a2]), ["X", "Y", "Z"])
    strat = XSReversal(
        lookback=5, top_k=1, holding_period=5, trend_window=w, min_valid_history=w + 10
    )
    weights = strat.target_weights(panel)
    # On the rebalance bar at or just after the dip, Y must have been chosen.
    # We tolerate the holding-period quantization by checking a small window.
    chosen_y = (weights["Y"].iloc[dip_end : dip_end + 6] > 0).any()
    assert chosen_y, "asset Y (the 5-day loser inside the uptrend) should be in the basket"


def test_holding_period_freezes_weights_between_rebalances() -> None:
    """With holding_period=5, weights must change at most every 5 bars."""
    panel = _gbm_panel(n=600, k=5, seed=6)
    strat = XSReversal(
        lookback=5, top_k=2, holding_period=5, trend_window=100, min_valid_history=110
    )
    w = strat.target_weights(panel)
    # After the warm-up region, compare weights at bars 300 and 301 — they
    # must be equal unless 301 is itself a rebalance bar (301 % 5 == 1, so no).
    pd.testing.assert_series_equal(w.iloc[300], w.iloc[301], check_names=False)


# ----------------------------- integration smoke test -----------------------------


def test_runs_under_portfolio_engine() -> None:
    """Smoke test through the actual PortfolioEngine. Random panel, small K.
    We don't assert performance, just that we get a finite equity curve."""
    from quant.backtest.portfolio_engine import PortfolioEngine

    panel = _gbm_panel(n=500, k=6, seed=7)
    strat = XSReversal(
        lookback=5, top_k=2, holding_period=5, trend_window=100, min_valid_history=110
    )
    weights = strat.target_weights(panel)
    res = PortfolioEngine(init_cash=100_000.0, fees_bps=5.0, periods_per_year=252).run(
        panel, weights
    )
    assert len(res.equity) == len(panel)
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in res.summary()
        assert np.isfinite(res.summary()[key])
