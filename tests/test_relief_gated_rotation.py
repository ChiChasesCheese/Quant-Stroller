"""ReliefGatedRotation: gated relative rotation between a growth and a defensive ETF.

Mirrors the macro-overlay test conventions (tests/macro/test_macro_overlay.py):
construction, shape/dtype, empty/NaN tolerance, and — the load-bearing one — a
lookahead counter-example proving the gate never uses future macro data (perturbing a
future observation leaves every earlier weight byte-identical). No network.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.macro.indicators import macro_risk_off_score
from quant.strategy.relief_gated_rotation import ReliefGatedRotation

COLS = ["QQQ", "DIA"]


def _idx(n: int) -> pd.DatetimeIndex:
    return pd.date_range("2010-01-01", periods=n, freq="B", tz="UTC")


def _close(
    n: int, *, g_drift: float = 0.0006, d_drift: float = 0.0003, seed: int = 0
) -> pd.DataFrame:
    idx = _idx(n)
    rng = np.random.default_rng(seed)
    g = 100 * np.cumprod(1 + g_drift + rng.normal(0, 0.01, n))
    d = 100 * np.cumprod(1 + d_drift + rng.normal(0, 0.008, n))
    return pd.DataFrame({"QQQ": g, "DIA": d}, index=idx)


def _relief_inputs(n: int, seed: int = 1) -> tuple[pd.Series, pd.Series, pd.Series]:
    idx = _idx(n)
    rng = np.random.default_rng(seed)
    risk = np.clip(0.5 + 0.45 * np.sin(np.linspace(0, 8 * np.pi, n)) + rng.normal(0, 0.03, n), 0, 1)
    spread = pd.Series(2.0 - 2.5 * risk, index=idx)
    vix = pd.Series(14 + 22 * risk, index=idx)
    credit = pd.Series(0.3 * risk, index=idx)
    return spread, vix, credit


# --------------------------------------------------------------------- construction


def test_construction_shape_dtype_and_sums_to_one() -> None:
    close = _close(400)
    score = macro_risk_off_score(*_relief_inputs(400))
    w = ReliefGatedRotation(score, gate_weight=0.5).target_weights(close)
    assert list(w.columns) == COLS
    assert w.index.equals(close.index)
    assert all(np.issubdtype(dt, np.floating) for dt in w.dtypes)
    # fully-invested long-only book: every row sums to 1, no negative weights
    np.testing.assert_allclose(w.sum(axis=1).to_numpy(), 1.0, atol=1e-9)
    assert (w.to_numpy() >= -1e-12).all()
    assert (w.to_numpy() <= 1.0 + 1e-12).all()


def test_invalid_params_raise() -> None:
    for kw in ({"lookback": 1}, {"z_window": 1}, {"gate_weight": 1.5}, {"holding": 0}):
        with pytest.raises(ValueError):
            ReliefGatedRotation(None, **kw)  # type: ignore[arg-type]


def test_missing_column_raises() -> None:
    close = _close(120).rename(columns={"DIA": "SPY"})
    with pytest.raises(KeyError):
        ReliefGatedRotation(None, gate_weight=0.0).target_weights(close)


# ---------------------------------------------------------------- baseline vs gate


def test_gate_weight_zero_equals_no_score_baseline() -> None:
    """gate_weight=0 must ignore the relief score entirely (the naked-momentum baseline)."""
    close = _close(400)
    score = macro_risk_off_score(*_relief_inputs(400))
    with_score = ReliefGatedRotation(score, gate_weight=0.0).target_weights(close)
    without = ReliefGatedRotation(None, gate_weight=0.0).target_weights(close)
    pd.testing.assert_frame_equal(with_score, without)


def test_none_score_is_pure_momentum() -> None:
    """With no relief score the regime tilt is 0 → weights driven only by momentum."""
    close = _close(400)
    w0 = ReliefGatedRotation(None, gate_weight=0.0).target_weights(close)
    w_gate = ReliefGatedRotation(None, gate_weight=0.9).target_weights(close)
    # gate_weight changes nothing when there is no score (regime_tilt == 0 either way)
    pd.testing.assert_frame_equal(w0, w_gate)


def test_gate_tilts_growth_in_relief_and_defensive_in_stress() -> None:
    """Full-gate book: relief (score≈0) → all QQQ; stress (score≈1) → all DIA."""
    idx = _idx(300)
    close = _close(300)
    relief_score = pd.Series(0.0, index=idx)  # constant relief
    stress_score = pd.Series(1.0, index=idx)  # constant stress
    w_relief = ReliefGatedRotation(relief_score, gate_weight=1.0, holding=1).target_weights(close)
    w_stress = ReliefGatedRotation(stress_score, gate_weight=1.0, holding=1).target_weights(close)
    assert w_relief["QQQ"].iloc[-1] > 0.9  # relief leans growth
    assert w_stress["DIA"].iloc[-1] > 0.9  # stress leans defensive


# ---------------------------------------------------------------- degenerate input


def test_empty_close_returns_empty_frame() -> None:
    empty = pd.DataFrame(columns=COLS, dtype=float)
    w = ReliefGatedRotation(None, gate_weight=0.5).target_weights(empty)
    assert list(w.columns) == COLS
    assert w.empty


def test_leading_nans_never_produce_nan_weights() -> None:
    """Assets not yet listed (leading NaN) → warmup neutral, weights still finite and sum to 1."""
    close = _close(300)
    close.iloc[:50, close.columns.get_loc("QQQ")] = np.nan  # QQQ "not yet listed"
    score = macro_risk_off_score(*_relief_inputs(300))
    w = ReliefGatedRotation(score, gate_weight=0.5).target_weights(close)
    assert not w.isna().any().any()
    np.testing.assert_allclose(w.sum(axis=1).to_numpy(), 1.0, atol=1e-9)


def test_unknown_score_falls_back_to_momentum_only() -> None:
    """Before the macro score warms up (NaN), the gate must not act — book = pure momentum."""
    close = _close(400)
    score = macro_risk_off_score(*_relief_inputs(400))  # leading NaN during warmup
    gated = ReliefGatedRotation(score, gate_weight=0.5, holding=1).target_weights(close)
    baseline = ReliefGatedRotation(None, gate_weight=0.0, holding=1).target_weights(close)
    warm = score.notna()
    pre = ~warm.reindex(close.index).ffill().fillna(False)
    # on bars before ANY confident score, gated weights equal the pure-momentum baseline
    assert pre.iloc[0]
    pd.testing.assert_frame_equal(gated[pre], baseline[pre])


# ---------------------------------------------------- lookahead / truncation invariance


def test_truncation_invariance_no_lookahead() -> None:
    """Weights on [:-k] must be identical whether computed on the full or a truncated panel.

    This is the runtime truncation gate's contract: the strategy uses only backward data."""
    close = _close(500)
    score = macro_risk_off_score(*_relief_inputs(500))
    strat = ReliefGatedRotation(score, gate_weight=0.6, holding=1)
    full = strat.target_weights(close)
    trunc = strat.target_weights(close.iloc[:-30])
    pd.testing.assert_frame_equal(full.iloc[:-30], trunc)


def test_future_macro_cannot_change_past_weights() -> None:
    """Counter-example: perturbing a FUTURE macro observation leaves earlier weights unchanged.

    If the gate ever peeked ahead, flipping tomorrow's VIX/spread/credit would ripple back
    into today's book — this asserts it does not."""
    n = 500
    spread, vix, credit = _relief_inputs(n)
    close = _close(n)
    base_score = macro_risk_off_score(spread, vix, credit)
    strat = ReliefGatedRotation(base_score, gate_weight=0.7, holding=1)
    base_w = strat.target_weights(close)

    # slam the last observation into extreme stress
    vix2, spread2, credit2 = vix.copy(), spread.copy(), credit.copy()
    vix2.iloc[-1] = 200.0
    spread2.iloc[-1] = -5.0
    credit2.iloc[-1] = 5.0
    perturbed_score = macro_risk_off_score(spread2, vix2, credit2)
    perturbed_w = ReliefGatedRotation(perturbed_score, gate_weight=0.7, holding=1).target_weights(
        close
    )
    pd.testing.assert_frame_equal(base_w.iloc[:-1], perturbed_w.iloc[:-1])


def test_leaky_forward_macro_would_break_invariance() -> None:
    """Positive control: a deliberately look-ahead gate (macro shifted -1, i.e. using
    tomorrow's state today) DOES change past weights when the future is perturbed — proving
    the invariance test above has teeth."""
    n = 400
    spread, vix, credit = _relief_inputs(n)
    close = _close(n)
    leaky = macro_risk_off_score(spread, vix, credit).shift(-1)  # look one bar into the future
    base_w = ReliefGatedRotation(leaky, gate_weight=0.8, holding=1).target_weights(close)

    vix2 = vix.copy()
    vix2.iloc[300] = 300.0  # perturb a single future bar
    leaky2 = macro_risk_off_score(spread, vix2, credit).shift(-1)
    perturbed_w = ReliefGatedRotation(leaky2, gate_weight=0.8, holding=1).target_weights(close)
    # score is itself lagged one bar; after .shift(-1) the spike at 300 lands on bar 300.
    # Include that bar so the positive control has teeth (iloc[:300] would miss it).
    assert not np.allclose(base_w["QQQ"].iloc[:301], perturbed_w["QQQ"].iloc[:301])


def test_from_macro_matches_manual_score() -> None:
    close = _close(400)
    spread, vix, credit = _relief_inputs(400)
    via_cls = ReliefGatedRotation.from_macro(spread, vix, credit, gate_weight=0.5).target_weights(
        close
    )
    manual = ReliefGatedRotation(
        macro_risk_off_score(spread, vix, credit), gate_weight=0.5
    ).target_weights(close)
    pd.testing.assert_frame_equal(via_cls, manual)


def test_from_macro_panel_builds_inputs() -> None:
    idx = _idx(400)
    spread, vix, credit = _relief_inputs(400)
    # reconstruct a wide macro panel the classmethod knows how to slice
    panel = pd.DataFrame(
        {
            "UST10Y": 3.0 + spread / 2,
            "UST3M": 3.0 - spread / 2,
            "VIX": vix,
            "HYG": pd.Series(80.0, index=idx) * np.exp(-credit),
            "LQD": pd.Series(80.0, index=idx),
        },
        index=idx,
    )
    strat = ReliefGatedRotation.from_macro_panel(panel, gate_weight=0.5)
    w = strat.target_weights(_close(400))
    assert list(w.columns) == COLS
    np.testing.assert_allclose(w.sum(axis=1).to_numpy(), 1.0, atol=1e-9)
