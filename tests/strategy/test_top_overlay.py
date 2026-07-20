"""TopOverlay: turn a [0,1] bull-top risk state into ConstructFn position scaling.

Spec: docs/superpowers/specs/2026-07-19-bull-top-detection-overlay-design.md (qs-tp0).
Mirrors tests/macro/test_macro_overlay.py. The state is emitted *contemporaneous*;
the overlay itself applies the one-bar lag, so a same-day top reading can never
touch same-day weights.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.top_overlay import TopOverlay


def _idx(n: int) -> pd.DatetimeIndex:
    return pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")


def _weights(idx: pd.DatetimeIndex) -> pd.DataFrame:
    return pd.DataFrame({"SPY": 1.0, "TLT": 0.0}, index=idx)


def test_zero_state_reproduces_raw_book_bit_for_bit() -> None:
    idx = _idx(6)
    state = pd.Series(0.0, index=idx)
    w = _weights(idx)
    out = TopOverlay(state).apply(w)
    pd.testing.assert_frame_equal(out, w)


def test_full_state_flattens_book_after_one_bar() -> None:
    idx = _idx(4)
    state = pd.Series(1.0, index=idx)
    w = _weights(idx)
    out = TopOverlay(state).apply(w)
    # bar 0 has no prior state -> stays invested; every later bar is flat
    assert out["SPY"].iloc[0] == 1.0
    assert out["SPY"].iloc[1:].eq(0.0).all()


def test_partial_derisk_scales_by_max_derisk() -> None:
    idx = _idx(3)
    state = pd.Series([0.0, 1.0, 1.0], index=idx)
    out = TopOverlay(state, max_derisk=0.4).apply(_weights(idx))
    # state=1 read yesterday -> scale 1 - 0.4 today
    assert out["SPY"].tolist() == [1.0, 1.0, 0.6]


def test_callable_matches_constructfn_signature() -> None:
    idx = _idx(3)
    state = pd.Series([0.0, 1.0, 0.0], index=idx)
    w = _weights(idx)
    overlay = TopOverlay(state)
    bundle = {"close": pd.DataFrame({"SPY": [1, 2, 3], "TLT": [1, 1, 1]}, index=idx)}
    out = overlay(w, bundle)  # used as construct=overlay
    assert out["SPY"].tolist() == [1.0, 1.0, 0.0]


def test_one_bar_lag_last_day_state_cannot_touch_any_weight() -> None:
    idx = _idx(5)
    state = pd.Series(0.0, index=idx)
    w = _weights(idx)
    base = TopOverlay(state).apply(w)
    flipped = state.copy()
    flipped.iloc[-1] = 1.0  # a top called today can only act tomorrow
    perturbed = TopOverlay(flipped).apply(w)
    pd.testing.assert_frame_equal(base, perturbed)


def test_nan_state_keeps_base_weights() -> None:
    # Before the signal warms up the overlay must not de-risk.
    idx = _idx(4)
    state = pd.Series([np.nan, np.nan, 1.0, 1.0], index=idx)
    out = TopOverlay(state).apply(_weights(idx))
    assert out["SPY"].tolist() == [1.0, 1.0, 1.0, 0.0]


def test_state_clipped_into_unit_interval() -> None:
    idx = _idx(3)
    state = pd.Series([-3.0, 2.5, 0.0], index=idx)
    out = TopOverlay(state).apply(_weights(idx))
    # -3 clips to 0 (risk-on), 2.5 clips to 1 (flat next bar)
    assert out["SPY"].tolist() == [1.0, 1.0, 0.0]


def test_sparse_state_ffilled_onto_weight_index() -> None:
    idx = _idx(8)
    state = pd.Series([0.0, 1.0], index=[idx[0], idx[4]])
    out = TopOverlay(state).apply(_weights(idx))
    # last read carries forward: risk-on through bar 4, flat from bar 5 on
    assert out["SPY"].iloc[:5].eq(1.0).all()
    assert out["SPY"].iloc[5:].eq(0.0).all()


def test_step_state_cuts_synthetic_crash_drawdown() -> None:
    # A state that steps to 1 before a crash must cut the max drawdown vs raw.
    idx = _idx(60)
    px = np.concatenate([np.linspace(100, 130, 30), np.linspace(130, 65, 30)])
    close = pd.DataFrame({"SPY": px}, index=idx)
    w = pd.DataFrame({"SPY": 1.0}, index=idx)
    state = pd.Series(0.0, index=idx)
    state.iloc[28:] = 1.0  # top called two bars before the slide
    raw_ret = (w.shift(1) * close.pct_change(fill_method=None)).sum(axis=1)
    ov_w = TopOverlay(state).apply(w)
    ov_ret = (ov_w.shift(1) * close.pct_change(fill_method=None)).sum(axis=1)

    def max_dd(r: pd.Series) -> float:
        eq = (1 + r.fillna(0)).cumprod()
        return float((eq / eq.cummax() - 1).min())

    assert max_dd(ov_ret) > max_dd(raw_ret) + 0.2  # drawdown cut by >20 points
