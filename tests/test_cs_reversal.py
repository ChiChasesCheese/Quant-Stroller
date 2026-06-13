"""Unit tests for CSReversal.

Contract from CLAUDE.md:
  - dtype / shape discipline, UTC index
  - empty / NaN-heavy / leading-NaN panel does not crash
  - causality: weights at bar t never depend on close[t+1]
  - hand-constructed price paths produce the cross-sectional ordering the
    spec promises
  - integration smoke test through PortfolioEngine
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.cs_reversal import CSReversal


def _panel(closes: dict[str, np.ndarray]) -> pd.DataFrame:
    """Wide panel from a dict {ticker: close_array}, all same length."""
    lens = {len(v) for v in closes.values()}
    assert len(lens) == 1, "all series must share the same length"
    n = lens.pop()
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame(closes, index=idx).astype(float)


# -------------------------- construction & guards --------------------------


def test_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        CSReversal(lookback=0)
    with pytest.raises(ValueError):
        CSReversal(top_k=0)
    with pytest.raises(ValueError):
        CSReversal(holding_period=0)
    with pytest.raises(ValueError):
        CSReversal(vol_window=1)
    with pytest.raises(ValueError):
        CSReversal(trend_window=1)
    with pytest.raises(ValueError):
        CSReversal(asset_trend_window=1)
    with pytest.raises(ValueError):
        CSReversal(min_valid_history=0)


# ----------------------------- shape & dtype -----------------------------


def test_output_shape_matches_input() -> None:
    rng = np.random.default_rng(0)
    n = 400
    close = _panel(
        {
            "SPY": 100 + np.cumsum(rng.normal(0, 1, n)),
            "A": 100 + np.cumsum(rng.normal(0, 1, n)),
            "B": 100 + np.cumsum(rng.normal(0, 1, n)),
            "C": 100 + np.cumsum(rng.normal(0, 1, n)),
        }
    )
    strat = CSReversal(lookback=5, top_k=1, holding_period=3, vol_window=30, trend_window=50)
    w = strat.target_weights(close)
    assert w.shape == close.shape
    assert list(w.columns) == list(close.columns)
    assert w.index.equals(close.index)
    assert w.dtypes.apply(lambda d: np.issubdtype(d, np.floating)).all()


def test_weights_row_sum_le_one() -> None:
    """Long-only, no leverage: each row of weights must be in [0, 1+eps]."""
    rng = np.random.default_rng(1)
    n = 500
    close = _panel(
        {
            "SPY": 100 + np.cumsum(rng.normal(0.02, 1, n)),
            "A": 100 + np.cumsum(rng.normal(0, 1.5, n)),
            "B": 100 + np.cumsum(rng.normal(0, 0.8, n)),
            "C": 100 + np.cumsum(rng.normal(0, 1.2, n)),
        }
    )
    w = CSReversal(
        lookback=5, top_k=2, holding_period=3, vol_window=30, trend_window=100
    ).target_weights(close)
    sums = w.sum(axis=1)
    assert (sums <= 1.0 + 1e-9).all()
    assert (sums >= 0.0 - 1e-9).all()


def test_regime_asset_never_gets_weight() -> None:
    """SPY is the regime gauge — its weight column must be exactly zero."""
    rng = np.random.default_rng(2)
    n = 400
    close = _panel(
        {
            "SPY": 100 + np.cumsum(rng.normal(0, 1, n)),
            "A": 100 + np.cumsum(rng.normal(0, 1, n)),
            "B": 100 + np.cumsum(rng.normal(0, 1, n)),
        }
    )
    w = CSReversal(
        regime_asset="SPY", lookback=5, top_k=1, holding_period=1, vol_window=30
    ).target_weights(close)
    assert (w["SPY"] == 0.0).all()


# ----------------------------- empty & NaN -----------------------------


def test_short_panel_does_not_crash() -> None:
    """Shorter than any rolling window — output must be valid all-zero shape."""
    close = _panel(
        {
            "SPY": np.linspace(100, 110, 10),
            "A": np.linspace(100, 90, 10),
            "B": np.linspace(100, 100, 10),
        }
    )
    w = CSReversal(
        lookback=5, top_k=1, vol_window=5, trend_window=5, min_valid_history=5
    ).target_weights(close)
    assert w.shape == close.shape
    # The first lookback bars cannot have valid returns -> weight 0
    assert (w.iloc[:5].sum(axis=1) == 0.0).all()


def test_handles_leading_nan_listings() -> None:
    """Asset listed mid-sample (META-style) — must not bleed signals during NaN."""
    n = 400
    rng = np.random.default_rng(3)
    close = _panel(
        {
            "SPY": 100 + np.cumsum(rng.normal(0.05, 1, n)),
            "A": 100 + np.cumsum(rng.normal(0, 1, n)),
            "B": 100 + np.cumsum(rng.normal(0, 1, n)),
            "C": 100 + np.cumsum(rng.normal(0, 1, n)),
        }
    )
    close.loc[close.index[:200], "C"] = np.nan
    w = CSReversal(
        lookback=5,
        top_k=1,
        holding_period=1,
        vol_window=30,
        trend_window=50,
        min_valid_history=60,
        use_regime=False,
    ).target_weights(close)
    # C cannot have positive weight while it's NaN (cumulative count < 60).
    assert (w["C"].iloc[:200] == 0.0).all()


# ----------------------- selection arithmetic -----------------------


def test_buys_the_biggest_loser_no_regime() -> None:
    """Construct a panel where one name has a sharp recent drop. With the
    regime filter disabled, that name must end up holding all the weight."""
    n = 200
    close = _panel(
        {
            "A": np.linspace(100, 120, n),  # boring uptrend
            "B": np.linspace(100, 130, n),  # boring uptrend
            "LOSER": np.linspace(100, 130, n).copy(),
        }
    )
    # Inject a 10 % drop at the very last bar for LOSER.
    close.iloc[-1, close.columns.get_loc("LOSER")] = 130 * 0.9
    w = CSReversal(
        lookback=3,
        top_k=1,
        holding_period=1,
        vol_window=10,
        trend_window=10,
        regime_asset=None,
        use_regime=False,
        min_valid_history=10,
    ).target_weights(close)
    # On the final bar the strategy should pick LOSER alone (top_k=1).
    final = w.iloc[-1]
    chosen = final[final > 1e-9].index.tolist()
    assert chosen == ["LOSER"]


def test_regime_filter_gates_all_weight_when_market_below_sma() -> None:
    """If the regime asset trades below its long-term SMA the whole row of
    weights collapses to zero. Construct a downtrend on the regime asset."""
    n = 300
    close = _panel(
        {
            "SPY": np.linspace(200, 100, n),  # screaming downtrend
            "A": np.full(n, 100.0) + np.random.default_rng(4).normal(0, 1, n),
            "B": np.full(n, 100.0) + np.random.default_rng(5).normal(0, 1, n),
        }
    )
    w = CSReversal(
        lookback=5,
        top_k=1,
        holding_period=1,
        vol_window=20,
        trend_window=100,
        regime_asset="SPY",
        use_regime=True,
        min_valid_history=20,
    ).target_weights(close)
    # After at least trend_window bars, regime must read "off" -> all zeros.
    tail = w.iloc[150:].sum(axis=1)
    assert (tail == 0.0).all()


def test_asset_trend_filter_rejects_falling_knife() -> None:
    """If a name is in a sustained downtrend below its own SMA, it must not
    be chosen as a 'loser to buy' regardless of recent ranking."""
    n = 400
    rng = np.random.default_rng(10)
    close = _panel(
        {
            "SPY": 100 + np.cumsum(rng.normal(0.05, 0.5, n)),  # boring uptrend
            "FALLER": np.linspace(200, 50, n),  # screaming downtrend
            "A": 100 + np.cumsum(rng.normal(0, 0.5, n)),
            "B": 100 + np.cumsum(rng.normal(0, 0.5, n)),
        }
    )
    on = CSReversal(
        lookback=5,
        top_k=1,
        holding_period=1,
        vol_window=20,
        trend_window=20,
        asset_trend_window=100,
        use_asset_trend=True,
        use_regime=False,
        min_valid_history=20,
    ).target_weights(close)
    off = CSReversal(
        lookback=5,
        top_k=1,
        holding_period=1,
        vol_window=20,
        trend_window=20,
        asset_trend_window=100,
        use_asset_trend=False,
        use_regime=False,
        min_valid_history=20,
    ).target_weights(close)
    # With filter ON, FALLER must never get weight after warmup.
    assert (on["FALLER"].iloc[150:] == 0.0).all()
    # With filter OFF, FALLER should sometimes get weight (it is always the
    # biggest loser).
    assert off["FALLER"].iloc[150:].sum() > 0.0


def test_regime_filter_off_increases_invested_fraction() -> None:
    """use_regime=False can only ever produce more (≥) gross exposure than
    use_regime=True on the same panel, since the regime acts as a gate."""
    rng = np.random.default_rng(6)
    n = 400
    close = _panel(
        {
            "SPY": 100 + np.cumsum(rng.normal(-0.01, 1, n)),  # mild down drift
            "A": 100 + np.cumsum(rng.normal(0, 1, n)),
            "B": 100 + np.cumsum(rng.normal(0, 1, n)),
            "C": 100 + np.cumsum(rng.normal(0, 1, n)),
        }
    )
    on = CSReversal(
        lookback=5,
        top_k=1,
        holding_period=1,
        vol_window=30,
        trend_window=100,
        use_regime=True,
    ).target_weights(close)
    off = CSReversal(
        lookback=5,
        top_k=1,
        holding_period=1,
        vol_window=30,
        trend_window=100,
        use_regime=False,
    ).target_weights(close)
    assert off.sum(axis=1).sum() >= on.sum(axis=1).sum()


# --------------------------- causality ---------------------------


def test_no_lookahead() -> None:
    """Weights at bar t are invariant to data after t. Truncate, recompute,
    compare prefix."""
    rng = np.random.default_rng(7)
    n = 500
    close = _panel(
        {
            "SPY": 100 + np.cumsum(rng.normal(0.05, 1, n)),
            "A": 100 + np.cumsum(rng.normal(0, 1, n)),
            "B": 100 + np.cumsum(rng.normal(0, 1.5, n)),
            "C": 100 + np.cumsum(rng.normal(0, 0.8, n)),
        }
    )
    strat = CSReversal(lookback=5, top_k=2, holding_period=3, vol_window=30, trend_window=50)
    w_full = strat.target_weights(close)
    w_short = strat.target_weights(close.iloc[:300])
    pd.testing.assert_frame_equal(
        w_full.iloc[:300].reset_index(drop=True),
        w_short.reset_index(drop=True),
        check_dtype=False,
    )


# --------------------------- engine integration ---------------------------


def test_runs_under_portfolio_engine() -> None:
    """Smoke test through PortfolioEngine on a tiny synthetic panel."""
    from quant.backtest.portfolio_engine import PortfolioEngine

    rng = np.random.default_rng(8)
    n = 600
    close = _panel(
        {
            "SPY": 100 + np.cumsum(rng.normal(0.05, 1, n)),
            "A": 100 + np.cumsum(rng.normal(0, 1.2, n)),
            "B": 100 + np.cumsum(rng.normal(0, 1.0, n)),
            "C": 100 + np.cumsum(rng.normal(0, 0.8, n)),
        }
    )
    strat = CSReversal(lookback=5, top_k=2, holding_period=3, vol_window=30, trend_window=100)
    w = strat.target_weights(close)
    engine = PortfolioEngine(init_cash=100_000.0, fees_bps=5.0, periods_per_year=252)
    res = engine.run(close, w)
    assert len(res.equity) == n
    # No NaNs in the equity curve and a finite Sharpe.
    assert res.equity.notna().all()
    assert np.isfinite(res.sharpe)


def test_holding_period_reduces_turnover() -> None:
    """Longer holding_period should produce ≤ turnover than holding_period=1."""
    rng = np.random.default_rng(9)
    n = 500
    close = _panel(
        {
            "SPY": 100 + np.cumsum(rng.normal(0.05, 1, n)),
            "A": 100 + np.cumsum(rng.normal(0, 1.2, n)),
            "B": 100 + np.cumsum(rng.normal(0, 1.0, n)),
            "C": 100 + np.cumsum(rng.normal(0, 0.8, n)),
        }
    )
    base = dict(lookback=5, top_k=1, vol_window=30, trend_window=100, use_regime=False)
    w1 = CSReversal(holding_period=1, **base).target_weights(close)
    w7 = CSReversal(holding_period=7, **base).target_weights(close)
    turn1 = w1.diff().abs().sum().sum()
    turn7 = w7.diff().abs().sum().sum()
    assert turn7 <= turn1
