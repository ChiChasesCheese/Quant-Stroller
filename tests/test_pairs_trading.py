"""Unit tests for CointegrationPairs (Engle-Granger market-neutral stat-arb).

Test contract (per CLAUDE.md):
  - constructor argument validation
  - output shape / dtype / index discipline (weights match the close panel)
  - empty, too-short, and leading-NaN inputs do not crash
  - the recovered rolling hedge ratio β matches a hand-constructed value
  - a hand-built spread divergence opens a *dollar-neutral* position on the
    correct (short-the-rich-leg) side, and reverts flat
  - causality: weights at bar t are invariant to data after t
  - smoke test through the PortfolioEngine
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.pairs_trading import CointegrationPairs


def _panel_from_logs(log_a: np.ndarray, log_b: np.ndarray) -> pd.DataFrame:
    n = len(log_a)
    idx = pd.date_range("2010-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame({"A": np.exp(log_a), "B": np.exp(log_b)}, index=idx, dtype=float)


# ----------------------------  construction  ----------------------------


def test_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        CointegrationPairs(pairs=[])
    with pytest.raises(ValueError):
        CointegrationPairs(pairs=[("A", "A")])  # same asset
    with pytest.raises(ValueError):
        CointegrationPairs(pairs=[("A", "B")], lookback=10)  # < 20
    with pytest.raises(ValueError):
        CointegrationPairs(pairs=[("A", "B")], z_window=2)  # < 5
    with pytest.raises(ValueError):
        CointegrationPairs(pairs=[("A", "B")], entry_z=1.0, exit_z=1.5)  # exit ≥ entry
    with pytest.raises(ValueError):
        CointegrationPairs(pairs=[("A", "B")], entry_z=2.0, stop_z=2.0)  # stop ≤ entry
    with pytest.raises(ValueError):
        CointegrationPairs(pairs=[("A", "B")], gross=0.0)
    with pytest.raises(ValueError):
        CointegrationPairs(pairs=[("A", "B")], gross=1.5)


# ---------------------------  shape / dtype  ----------------------------


def test_output_shape_dtype_and_index() -> None:
    rng = np.random.default_rng(0)
    y = np.cumsum(rng.normal(0, 0.01, 400)) + np.log(100)
    x = y + 0.02 * rng.normal(0, 1, 400)
    close = _panel_from_logs(x, y)
    # add an extra untraded column to confirm it stays 0 and shape is preserved
    close["C"] = 50.0
    strat = CointegrationPairs([("A", "B")], lookback=60, z_window=20)
    w = strat.target_weights(close)
    assert list(w.columns) == list(close.columns)
    assert w.index.equals(close.index)
    assert all(pd.api.types.is_float_dtype(dt) for dt in w.dtypes)
    assert (w["C"] == 0.0).all()  # untraded asset never gets weight


def test_empty_input_does_not_crash() -> None:
    close = pd.DataFrame({"A": [], "B": []}, index=pd.DatetimeIndex([], tz="UTC"), dtype=float)
    w = CointegrationPairs([("A", "B")]).target_weights(close)
    assert w.shape == (0, 2)


def test_short_input_no_position() -> None:
    rng = np.random.default_rng(1)
    n = 50  # shorter than lookback(90)+z_window(30) warmup
    y = np.cumsum(rng.normal(0, 0.01, n)) + np.log(100)
    close = _panel_from_logs(y, y.copy())
    w = CointegrationPairs([("A", "B")]).target_weights(close)
    assert len(w) == n
    assert (w == 0.0).all().all()


def test_leading_nan_no_position_in_nan_region() -> None:
    rng = np.random.default_rng(2)
    n = 400
    y = np.cumsum(rng.normal(0, 0.01, n)) + np.log(100)
    x = y + 0.02 * rng.normal(0, 1, n)
    close = _panel_from_logs(x, y)
    close.iloc[:80, :] = np.nan  # asset-not-listed pattern
    w = CointegrationPairs([("A", "B")], lookback=60, z_window=20).target_weights(close)
    assert len(w) == n
    assert (w.iloc[:80] == 0.0).all().all()


# ------------------------  known-math: hedge ratio  ---------------------


def test_recovers_known_hedge_ratio() -> None:
    """x = a + b*y + small stationary noise -> rolling beta must recover b."""
    rng = np.random.default_rng(3)
    n = 400
    beta_true = 1.7
    alpha_true = 0.4
    y = np.cumsum(rng.normal(0, 0.02, n)) + np.log(50)
    x = alpha_true + beta_true * y + rng.normal(0, 0.005, n)
    strat = CointegrationPairs([("A", "B")], lookback=120, z_window=20)
    beta, _z = strat._pair_zscore(pd.Series(x), pd.Series(y))
    assert beta.iloc[-1] == pytest.approx(beta_true, rel=0.05)


# ---------------------  known-math: divergence entry  -------------------


def test_enters_dollar_neutral_on_positive_divergence() -> None:
    """A clean +divergence in A's spread must open a short-A / long-B position
    (short the rich leg), with opposite-signed, gross-bounded legs.

    Construction is fully deterministic: B is a gentle linear log-trend (so β is
    estimable and ≈1), and the spread is a small bounded sinusoid (z stays well
    inside ±entry_z, no spurious entries) until a large step at bar 200 that is
    the unambiguous trigger.
    """
    n = 300
    t = np.arange(n)
    y = np.log(100.0) + 0.0005 * t
    spread = 0.004 * np.sin(2 * np.pi * t / 20.0)
    spread[200:] += 0.12  # sustained positive excursion → A becomes "rich"
    x = y + spread
    close = _panel_from_logs(x, y)
    strat = CointegrationPairs([("A", "B")], lookback=90, z_window=20, entry_z=2.0, exit_z=0.5)
    w = strat.target_weights(close)
    active = w[(w["A"] != 0.0) | (w["B"] != 0.0)]
    assert len(active) > 0  # a position was opened
    # On every active bar the legs are dollar-neutral (opposite signs) and the
    # gross stays within the budget.
    assert ((active["A"] * active["B"]) < 0).all()
    assert (active.abs().sum(axis=1) <= 1.0 + 1e-9).all()
    # No entry fires before the injected step (the sinusoid never reaches 2 s.d.).
    assert (w.iloc[:200] == 0.0).all().all()
    # The step shorts the rich leg A (z>0 → short spread → w_A < 0, w_B > 0).
    assert active.iloc[0]["A"] < 0.0
    assert active.iloc[0]["B"] > 0.0


def test_nonpositive_beta_stays_flat() -> None:
    """If the two legs move oppositely (β<0), the pair is not a valid hedge —
    the strategy must never open a position."""
    rng = np.random.default_rng(5)
    n = 400
    y = np.cumsum(rng.normal(0, 0.01, n)) + np.log(100)
    x = -1.0 * y + np.log(100) * 2  # anti-correlated → rolling β < 0
    close = _panel_from_logs(x, y)
    w = CointegrationPairs([("A", "B")], lookback=60, z_window=20).target_weights(close)
    assert (w == 0.0).all().all()


# ----------------------------  causality  -------------------------------


def test_no_lookahead_truncation() -> None:
    """Weights at bar t must be invariant to bars after t."""
    rng = np.random.default_rng(6)
    n = 500
    y = np.cumsum(rng.normal(0, 0.01, n)) + np.log(100)
    x = 1.2 * y + 0.5 + np.cumsum(rng.normal(0, 0.002, n))
    close_full = _panel_from_logs(x, y)
    close_short = close_full.iloc[:350]
    strat = CointegrationPairs([("A", "B")], lookback=90, z_window=30)
    w_full = strat.target_weights(close_full)
    w_short = strat.target_weights(close_short)
    pd.testing.assert_frame_equal(
        w_full.iloc[:350].reset_index(drop=True),
        w_short.reset_index(drop=True),
    )


# ---------------------------  engine smoke  -----------------------------


def test_runs_under_portfolio_engine() -> None:
    rng = np.random.default_rng(7)
    n = 600
    y = np.cumsum(rng.normal(0, 0.01, n)) + np.log(100)
    # mean-reverting spread so there is something to trade
    spread = np.zeros(n)
    for t in range(1, n):
        spread[t] = 0.92 * spread[t - 1] + rng.normal(0, 0.01)
    x = y + spread
    close = _panel_from_logs(x, y)
    from quant.backtest.portfolio_engine import PortfolioEngine

    strat = CointegrationPairs([("A", "B")], lookback=90, z_window=30)
    res = PortfolioEngine(init_cash=10_000.0, fees_bps=5.0, periods_per_year=252).run(
        close, strat.target_weights(close)
    )
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
