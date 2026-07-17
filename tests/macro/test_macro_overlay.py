"""MacroRegimeOverlay: de-risk the book in macro risk-off, ConstructFn-compatible."""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.macro.overlay import MacroRegimeOverlay


def _idx(n: int) -> pd.DatetimeIndex:
    return pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")


def _weights(idx: pd.DatetimeIndex) -> pd.DataFrame:
    return pd.DataFrame({"SPY": 1.0, "TLT": 0.0}, index=idx)


def test_risk_off_rows_scaled_to_cash() -> None:
    idx = _idx(4)
    risk_on = pd.Series([True, True, False, False], index=idx)
    w = _weights(idx)
    out = MacroRegimeOverlay(risk_on, risk_off_scale=0.0).apply(w)
    assert out["SPY"].tolist() == [1.0, 1.0, 0.0, 0.0]


def test_risk_off_partial_derisk() -> None:
    idx = _idx(2)
    risk_on = pd.Series([True, False], index=idx)
    out = MacroRegimeOverlay(risk_on, risk_off_scale=0.3).apply(_weights(idx))
    assert out["SPY"].tolist() == [1.0, 0.3]


def test_callable_matches_constructfn_signature() -> None:
    idx = _idx(3)
    risk_on = pd.Series([True, False, True], index=idx)
    w = _weights(idx)
    overlay = MacroRegimeOverlay(risk_on, risk_off_scale=0.0)
    bundle = {"close": pd.DataFrame({"SPY": [1, 2, 3], "TLT": [1, 1, 1]}, index=idx)}
    out = overlay(w, bundle)  # used as construct=overlay
    assert out["SPY"].tolist() == [1.0, 0.0, 1.0]


def test_unknown_state_keeps_base_weights() -> None:
    # Before the macro signal warms up (NaN), the overlay must not de-risk
    # (only acts on a confident risk-off read).
    idx = _idx(3)
    risk_on = pd.Series([np.nan, True, False], index=idx, dtype="object")
    out = MacroRegimeOverlay(risk_on, risk_off_scale=0.0).apply(_weights(idx))
    assert out["SPY"].tolist() == [1.0, 1.0, 0.0]


def test_from_macro_builds_causal_state() -> None:
    idx = _idx(500)
    rng = np.random.default_rng(3)
    spread = pd.Series(np.linspace(2, -1, 500) + rng.normal(0, 0.05, 500), index=idx)
    vix = pd.Series(np.linspace(12, 34, 500) + rng.normal(0, 1, 500), index=idx)
    credit = pd.Series(np.linspace(0, 0.3, 500) + rng.normal(0, 0.005, 500), index=idx)
    w = pd.DataFrame({"SPY": 1.0}, index=idx)
    overlay = MacroRegimeOverlay.from_macro(spread, vix, credit, risk_off_scale=0.0)
    out = overlay.apply(w)
    assert out["SPY"].iloc[-1] == 0.0  # risk-off at the stressed end -> flat
    assert out["SPY"].iloc[0] == 1.0  # warmup -> stays invested


def test_apply_is_causal_in_state() -> None:
    idx = _idx(5)
    risk_on = pd.Series([True, True, True, True, True], index=idx)
    w = _weights(idx)
    base = MacroRegimeOverlay(risk_on, risk_off_scale=0.0).apply(w)
    flipped = risk_on.copy()
    flipped.iloc[-1] = False  # change only the last day's state
    perturbed = MacroRegimeOverlay(flipped, risk_off_scale=0.0).apply(w)
    pd.testing.assert_frame_equal(base.iloc[:-1], perturbed.iloc[:-1])
