"""ReliefGatedRotation — gate blend, baseline identity, truncation (qs-i2c)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.relief_gated_rotation import ReliefGatedRotation


def _idx(n: int) -> pd.DatetimeIndex:
    return pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")


def _qqq_dia_panel(n: int = 400) -> pd.DataFrame:
    """Synthetic closes: QQQ trends up harder than DIA after warmup."""
    rng = np.random.default_rng(7)
    idx = _idx(n)
    q = 100.0 * np.exp(np.cumsum(rng.normal(0.0012, 0.015, n)))
    d = 100.0 * np.exp(np.cumsum(rng.normal(0.0004, 0.012, n)))
    return pd.DataFrame({"QQQ": q, "DIA": d}, index=idx)


def test_weights_sum_to_one_long_only() -> None:
    close = _qqq_dia_panel()
    score = pd.Series(0.2, index=close.index)  # mild relief
    w = ReliefGatedRotation(score, lookback=20, z_window=60, holding=1).target_weights(close)
    assert list(w.columns) == ["QQQ", "DIA"]
    np.testing.assert_allclose(w.sum(axis=1).to_numpy(), 1.0, atol=1e-9)
    assert (w.to_numpy() >= -1e-12).all()
    assert (w.to_numpy() <= 1.0 + 1e-12).all()


def test_gate_weight_zero_matches_naked_baseline() -> None:
    close = _qqq_dia_panel()
    score = pd.Series(np.linspace(0.0, 1.0, len(close)), index=close.index)
    naked = ReliefGatedRotation(score, gate_weight=0.0, lookback=20, z_window=60, holding=1)
    # gate_weight=0 ignores score; None score disables the gate (≡ gate_weight=0).
    w0 = naked.target_weights(close)
    w_none = ReliefGatedRotation(
        None, gate_weight=0.5, lookback=20, z_window=60, holding=1
    ).target_weights(close)
    pd.testing.assert_frame_equal(w0, w_none)
    # And gate_weight=0 must ignore a wildly stressed score (same as ungated).
    stressed = ReliefGatedRotation(
        pd.Series(1.0, index=close.index), gate_weight=0.0, lookback=20, z_window=60, holding=1
    )
    pd.testing.assert_frame_equal(w0, stressed.target_weights(close))
    gated = ReliefGatedRotation(score, gate_weight=0.5, lookback=20, z_window=60, holding=1)
    assert not w0.equals(gated.target_weights(close))  # sanity: live gate moves weights


def test_full_relief_leans_growth_vs_full_stress() -> None:
    close = _qqq_dia_panel(n=300)
    # Kill momentum influence so the gate dominates.
    relief = ReliefGatedRotation(
        pd.Series(0.0, index=close.index),
        gate_weight=1.0,
        lookback=20,
        z_window=60,
        holding=1,
    ).target_weights(close)
    stress = ReliefGatedRotation(
        pd.Series(1.0, index=close.index),
        gate_weight=1.0,
        lookback=20,
        z_window=60,
        holding=1,
    ).target_weights(close)
    # relief → regime_tilt=+1 → w_QQQ=1; stress → -1 → w_QQQ=0
    assert relief["QQQ"].iloc[-1] == pytest.approx(1.0)
    assert stress["QQQ"].iloc[-1] == pytest.approx(0.0)


def test_nan_score_is_neutral_not_crash() -> None:
    close = _qqq_dia_panel(n=120)
    score = pd.Series(np.nan, index=close.index)
    w = ReliefGatedRotation(
        score, gate_weight=1.0, lookback=10, z_window=30, holding=1
    ).target_weights(close)
    # Neutral regime → 50/50 when gate_weight=1 and mom unused... actually gate_weight=1
    # with NaN→0 regime_tilt → combined=0 → 50/50.
    np.testing.assert_allclose(w["QQQ"].iloc[-1], 0.5, atol=1e-9)


def test_truncation_invariance() -> None:
    close = _qqq_dia_panel(n=350)
    score = pd.Series(np.linspace(0.1, 0.9, len(close)), index=close.index)
    strat = ReliefGatedRotation(score, lookback=21, z_window=63, gate_weight=0.5, holding=5)
    k = len(close) - 40
    full = strat.target_weights(close)
    # Truncate score the same way a causal consumer would.
    trunc_strat = ReliefGatedRotation(
        score.iloc[:k], lookback=21, z_window=63, gate_weight=0.5, holding=5
    )
    trunc = trunc_strat.target_weights(close.iloc[:k])
    np.testing.assert_allclose(
        full.iloc[:k].to_numpy(), trunc.to_numpy(), atol=1e-8, err_msg="look-ahead detected"
    )


def test_missing_columns_raise() -> None:
    close = _qqq_dia_panel(n=50)[["QQQ"]]
    with pytest.raises(KeyError, match="DIA"):
        ReliefGatedRotation(None, holding=1).target_weights(close)
