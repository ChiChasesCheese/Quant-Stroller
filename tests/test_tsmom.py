"""Unit tests for TSMOM strategy + LongShortEngine.

Contract (per CLAUDE.md):
  - dtype / shape discipline (DataFrames aligned to input index)
  - empty / NaN-heavy inputs do not crash
  - causality: weights at bar t never depend on close[t+1] (truncation test)
  - sign agrees with hand-computed momentum on synthetic monotone paths
  - leverage cap honoured
  - against a hand-constructed return series, the long-short engine's
    portfolio return equals the math-by-hand value bar-by-bar
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.backtest.long_short_engine import LongShortEngine, walk_forward_sharpe
from quant.strategy.tsmom import TSMOM


def _close_panel(
    n: int,
    cols: list[str] | None = None,
    seed: int = 0,
    drift: dict[str, float] | None = None,
) -> pd.DataFrame:
    cols = cols or ["A", "B", "C"]
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2014-01-01", periods=n, freq="D", tz="UTC")
    data = {}
    for c in cols:
        d = (drift or {}).get(c, 0.0)
        rets = rng.normal(d, 0.01, n)
        data[c] = 100.0 * np.exp(np.cumsum(rets))
    return pd.DataFrame(data, index=idx)


# ----------------------------  Constructor checks  ----------------------------


def test_tsmom_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        TSMOM(lookback=1)
    with pytest.raises(ValueError):
        TSMOM(vol_lookback=1)
    with pytest.raises(ValueError):
        TSMOM(vol_target_annual=-0.1)
    with pytest.raises(ValueError):
        TSMOM(rebalance_days=0)
    with pytest.raises(ValueError):
        TSMOM(max_gross_leverage=0.0)
    with pytest.raises(ValueError):
        TSMOM(periods_per_year=0)
    with pytest.raises(ValueError):
        TSMOM(min_history=1)


def test_tsmom_name_includes_params() -> None:
    s = TSMOM(lookback=120, vol_target_annual=0.15, rebalance_days=5)
    assert "120" in s.name and "vt15" in s.name and "r5" in s.name
    s2 = TSMOM(lookback=120, vol_target_annual=None)
    assert "eq" in s2.name


# ----------------------------  Shape / dtype  --------------------------------


def test_tsmom_output_shape_matches_input() -> None:
    close = _close_panel(800, cols=["X", "Y"])
    w = TSMOM().target_weights(close)
    assert w.shape == close.shape
    assert w.index.equals(close.index)
    assert list(w.columns) == list(close.columns)
    assert w.dtypes.apply(lambda d: np.issubdtype(d, np.floating)).all()


def test_tsmom_empty_panel_does_not_crash() -> None:
    empty = pd.DataFrame(index=pd.DatetimeIndex([], tz="UTC"))
    w = TSMOM().target_weights(empty)
    assert w.shape == (0, 0)


def test_tsmom_short_history_returns_all_zero_weights() -> None:
    """Fewer bars than min_history → eligibility gate forces all zeros."""
    close = _close_panel(50, cols=["A", "B"])  # min_history default 252
    w = TSMOM().target_weights(close)
    assert (w == 0).all().all()


# ----------------------------  Signal direction  -----------------------------


def test_tsmom_long_on_rising_short_on_falling() -> None:
    """On strictly monotone series the lookback return sign is determined."""
    n = 800
    idx = pd.date_range("2014-01-01", periods=n, freq="D", tz="UTC")
    rising = pd.Series(100.0 * np.exp(np.linspace(0, 0.5, n)), index=idx)
    falling = pd.Series(100.0 * np.exp(np.linspace(0, -0.5, n)), index=idx)
    close = pd.DataFrame({"UP": rising, "DOWN": falling})
    w = TSMOM(lookback=252, rebalance_days=1).target_weights(close)
    last = w.iloc[-1]
    assert last["UP"] > 0
    assert last["DOWN"] < 0


# ----------------------------  Leverage cap  ---------------------------------


def test_tsmom_respects_gross_leverage_cap() -> None:
    """Five assets, vol-target sizing → without cap, gross would exceed 1.0."""
    close = _close_panel(800, cols=list("ABCDE"))
    w = TSMOM(max_gross_leverage=1.0).target_weights(close)
    gross = w.abs().sum(axis=1)
    # Tiny float slack; on warm-up bars gross is 0 (no positions yet).
    assert (gross <= 1.0 + 1e-9).all()
    # And the cap binds at least once in a 800-bar synthetic sample:
    assert (gross > 0.99).any()


def test_tsmom_vol_target_disabled_equal_weight_sign() -> None:
    """``vol_target_annual=None`` → weights are exactly ±1 (pre-cap), then
    scaled to fit the gross cap. With cap = N (=5), no rescaling, weights
    stay ±1 per asset."""
    close = _close_panel(800, cols=list("ABCDE"))
    w = TSMOM(vol_target_annual=None, max_gross_leverage=5.0).target_weights(close)
    # After warm-up, every cell should be -1, 0, or +1 (sign of momentum).
    after_warm = w.iloc[500:]
    assert set(np.unique(after_warm.values.round(6))).issubset({-1.0, 0.0, 1.0})


# ----------------------------  Causality / no-lookahead  ---------------------


def test_tsmom_no_lookahead_via_truncation() -> None:
    """Weights at bar t must be invariant to data after t."""
    close = _close_panel(800, cols=["A", "B", "C"], seed=5)
    full = TSMOM(lookback=252).target_weights(close)
    short = TSMOM(lookback=252).target_weights(close.iloc[:600])
    pd.testing.assert_frame_equal(
        full.iloc[:600].reset_index(drop=True),
        short.reset_index(drop=True),
        check_freq=False,
    )


# ----------------------------  NaN handling  ---------------------------------


def test_tsmom_handles_leading_nan() -> None:
    """Asset listed mid-sample: leading NaNs must not produce signals."""
    close = _close_panel(800, cols=["EARLY", "LATE"])
    close.iloc[:300, close.columns.get_loc("LATE")] = np.nan
    w = TSMOM(min_history=252).target_weights(close)
    # LATE must be zero during its NaN region.
    assert (w["LATE"].iloc[:300] == 0).all()
    # And eligibility kicks in only AFTER `min_history` valid points.
    assert (w["LATE"].iloc[300 : 300 + 252] == 0).all()


# ----------------------------  Rebalance cadence  ----------------------------


def test_tsmom_rebalance_holds_weights_between_rebalances() -> None:
    close = _close_panel(800, cols=["A", "B"])
    w = TSMOM(rebalance_days=21).target_weights(close)
    # After warm-up, consecutive non-rebalance bars should have equal weights.
    after = w.iloc[400:421]
    # If row 400 % 21 != 0 it might also be a ffill bar; we just check that
    # at MOST one transition happens in 21 consecutive bars.
    transitions = (after.diff().abs().sum(axis=1) > 1e-12).sum()
    assert transitions <= 1


# ----------------------------  LongShortEngine  ------------------------------


def test_lse_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        LongShortEngine(init_cash=0)
    with pytest.raises(ValueError):
        LongShortEngine(fees_bps=-1.0)
    with pytest.raises(ValueError):
        LongShortEngine(periods_per_year=0)


def test_lse_misaligned_inputs_raise() -> None:
    close = _close_panel(50, cols=["A", "B"])
    weights = pd.DataFrame(0.0, index=close.index, columns=["X", "Y"])
    with pytest.raises(ValueError):
        LongShortEngine().run(close, weights)
    weights2 = pd.DataFrame(
        0.0,
        index=close.index[:-1],
        columns=close.columns,
    )
    with pytest.raises(ValueError):
        LongShortEngine().run(close, weights2)


def test_lse_zero_weights_is_flat() -> None:
    close = _close_panel(50)
    weights = pd.DataFrame(0.0, index=close.index, columns=close.columns)
    res = LongShortEngine(fees_bps=0).run(close, weights)
    # No positions, no costs → equity flat at init_cash.
    assert (res.equity == res.equity.iloc[0]).all()
    assert res.sharpe == 0.0


def test_lse_portfolio_return_matches_hand_calc() -> None:
    """One asset, weight = +1 throughout, no fees → portfolio return on
    bar t equals the asset return on bar t (after one-bar exec shift)."""
    idx = pd.date_range("2024-01-01", periods=10, freq="D", tz="UTC")
    close = pd.DataFrame({"X": [100, 102, 103, 101, 105, 110, 108, 112, 115, 113]}, index=idx)
    weights = pd.DataFrame(1.0, index=idx, columns=["X"])
    res = LongShortEngine(fees_bps=0, init_cash=1.0).run(close, weights)
    # Weight at bar 0 is 1 but exec-shifted to 0 → no return on bar 0.
    asset_ret = close["X"].pct_change().fillna(0.0)
    expected = (1.0 + asset_ret).cumprod()
    expected.iloc[0] = 1.0
    pd.testing.assert_series_equal(
        res.equity.reset_index(drop=True),
        expected.reset_index(drop=True),
        check_names=False,
        check_freq=False,
    )


def test_lse_short_position_pnl_signs_correct() -> None:
    """Short an asset that rises → portfolio loses money."""
    idx = pd.date_range("2024-01-01", periods=20, freq="D", tz="UTC")
    close = pd.DataFrame({"X": 100.0 * np.exp(np.linspace(0, 0.1, 20))}, index=idx)
    weights = pd.DataFrame(-0.5, index=idx, columns=["X"])
    res = LongShortEngine(fees_bps=0).run(close, weights)
    assert res.total_return < 0


def test_lse_fees_charge_on_turnover() -> None:
    """Constant-weight strategy charges fees only on the initial entry."""
    idx = pd.date_range("2024-01-01", periods=20, freq="D", tz="UTC")
    close = pd.DataFrame({"X": [100.0] * 20}, index=idx)
    weights = pd.DataFrame(1.0, index=idx, columns=["X"])
    res = LongShortEngine(fees_bps=10.0, init_cash=1.0).run(close, weights)
    # Initial turnover = 1.0 (going from 0 to 1.0 long). After exec shift,
    # the turnover hits bar 1, not bar 0. Net return drop = 10bps = 0.001.
    assert res.equity.iloc[-1] == pytest.approx(1.0 - 0.001, rel=1e-6)


def test_lse_carries_diagnostics() -> None:
    close = _close_panel(800)
    w = TSMOM(lookback=252).target_weights(close)
    res = LongShortEngine(fees_bps=2.0).run(close, w)
    assert res.weights is not None
    assert res.turnover is not None
    assert res.gross_exposure is not None
    assert res.net_exposure is not None
    assert res.asset_contrib is not None
    assert (res.gross_exposure >= 0).all()
    assert (res.turnover >= 0).all()


# ----------------------------  Walk-forward  ---------------------------------


def test_walk_forward_returns_n_rows() -> None:
    close = _close_panel(1500, cols=["A", "B", "C"], seed=1)
    folds = walk_forward_sharpe(
        close,
        strategy_factory=lambda: TSMOM(lookback=126, vol_lookback=30, rebalance_days=5),
        n_splits=3,
        fees_bps=2.0,
        init_train_frac=0.4,
    )
    assert len(folds) == 3
    assert {"fold", "start", "end", "n_bars", "sharpe", "max_dd"}.issubset(folds.columns)
    # n_bars sums roughly to (1 - init_train_frac) * total bars.
    assert folds["n_bars"].sum() == int(1500 * 0.6)


def test_walk_forward_rejects_bad_args() -> None:
    close = _close_panel(500)
    with pytest.raises(ValueError):
        walk_forward_sharpe(close, lambda: TSMOM(), n_splits=0)
    with pytest.raises(ValueError):
        walk_forward_sharpe(close, lambda: TSMOM(), init_train_frac=0.0)
    with pytest.raises(ValueError):
        walk_forward_sharpe(close, lambda: TSMOM(), init_train_frac=1.0)
