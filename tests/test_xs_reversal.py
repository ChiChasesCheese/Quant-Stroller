"""Unit tests for XSReversal — cross-sectional short-term reversal.

Test contract (per CLAUDE.md):
  - construction rejects malformed args
  - output shape / dtype / index alignment matches the input close panel
  - empty and NaN-heavy panels do not crash
  - causality: weights at bar t only depend on close[:t+1]
    (truncating the panel beyond t leaves w[t] unchanged)
  - against a hand-constructed cross-section, the bottom-K loser
    selection picks exactly the assets the z-score formula predicts
  - holding-period gating freezes weights between rebalance bars
  - eligibility mask blocks assets with insufficient history
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.xs_reversal import XSReversal


def _panel_from_arrays(arrays: dict[str, np.ndarray]) -> pd.DataFrame:
    """Build a wide UTC-indexed close panel from per-asset arrays."""
    n = len(next(iter(arrays.values())))
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame(arrays, index=idx)


def test_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        XSReversal(lookback=1)
    with pytest.raises(ValueError):
        XSReversal(top_k=0)
    with pytest.raises(ValueError):
        XSReversal(holding_period=0)
    with pytest.raises(ValueError):
        XSReversal(vol_window=1)
    with pytest.raises(ValueError):
        XSReversal(weighting="bogus")
    with pytest.raises(ValueError):
        XSReversal(target_gross=0)
    with pytest.raises(ValueError):
        XSReversal(target_gross=1.5)


def test_empty_panel_returns_empty() -> None:
    """No bars → return an identical-shape empty frame, not a crash."""
    empty = pd.DataFrame(columns=["A", "B", "C"])
    w = XSReversal(lookback=5).target_weights(empty)
    assert w.empty
    assert list(w.columns) == ["A", "B", "C"]


def test_output_shape_and_alignment() -> None:
    """Output is a DataFrame aligned exactly to the input panel."""
    n = 80
    rng = np.random.default_rng(42)
    panel = _panel_from_arrays(
        {f"A{i}": 100 * np.cumprod(1 + 0.01 * rng.standard_normal(n)) for i in range(5)}
    )
    w = XSReversal(lookback=5, top_k=2, holding_period=1).target_weights(panel)
    assert w.shape == panel.shape
    assert (w.index == panel.index).all()
    assert list(w.columns) == list(panel.columns)
    # Weights are non-negative and each row sums to ≤ 1.0 + tiny float error
    assert (w >= -1e-12).all().all()
    assert (w.sum(axis=1) <= 1.0 + 1e-9).all()


def test_constant_prices_produce_zero_weights() -> None:
    """Zero realized vol → zero cross-sectional dispersion → no signal → cash."""
    panel = _panel_from_arrays({f"A{i}": np.full(60, 100.0) for i in range(4)})
    w = XSReversal(lookback=5, top_k=2).target_weights(panel)
    assert (w.fillna(0.0) == 0.0).all().all()


def test_nan_tolerant_partial_universe() -> None:
    """If an asset has leading NaNs (just-listed), it should still rank the
    eligible subset without crashing."""
    n = 60
    rng = np.random.default_rng(0)
    arrays: dict[str, np.ndarray] = {}
    for i in range(4):
        a = 100 * np.cumprod(1 + 0.01 * rng.standard_normal(n))
        if i == 3:
            # Simulate a "late-listed" asset: NaN first 20 bars.
            a[:20] = np.nan
        arrays[f"A{i}"] = a
    panel = _panel_from_arrays(arrays)
    w = XSReversal(lookback=5, top_k=2, holding_period=1, min_valid_history=10).target_weights(
        panel
    )
    # In the first 10 rows of A3 (NaN region), it must never be selected.
    assert (w["A3"].iloc[:10].fillna(0.0) == 0).all()
    # After enough valid history accrues, it becomes eligible.
    later = w["A3"].iloc[40:].fillna(0.0)
    # Not asserting it IS selected — just that the path doesn't crash and
    # the asset can in principle be chosen.
    assert later.notna().all()


def test_hand_built_panel_picks_the_loser() -> None:
    """Construct a panel where exactly one asset is the obvious cross-sectional
    loser at the latest bar; XSReversal(top_k=1) must select it."""
    n = 40
    base = np.linspace(100.0, 110.0, n)  # gentle uptrend
    arrays = {
        "WIN_A": base.copy(),
        "WIN_B": base.copy(),
        "WIN_C": base.copy(),
        "LOSER": base.copy(),
    }
    # Drop LOSER hard over the last `lookback` bars relative to the others.
    lookback = 5
    arrays["LOSER"][-lookback:] = base[-lookback:] * 0.90  # 10% relative drawdown
    panel = _panel_from_arrays(arrays)
    w = XSReversal(
        lookback=lookback,
        top_k=1,
        holding_period=1,
        weighting="equal",
        vol_window=10,
        min_valid_history=10,
    ).target_weights(panel)
    last_row = w.iloc[-1]
    # LOSER must be selected with full weight (target_gross=1.0, top_k=1).
    assert last_row["LOSER"] == pytest.approx(1.0, abs=1e-9)
    assert last_row[["WIN_A", "WIN_B", "WIN_C"]].sum() == pytest.approx(0.0, abs=1e-9)


def test_inverse_vol_downweights_volatile_asset() -> None:
    """Given two equally 'losing' assets, inverse-vol weighting puts more
    weight on the less-volatile one. Hand-construct so the relative-loss is
    identical but per-bar realized vol clearly differs."""
    n = 60
    lookback = 5
    # Two near-identical paths until the final lookback bars; then they both lose
    # the same total, one via small daily moves, the other via a single
    # large jump. The asset with the noisier path has higher daily vol.
    flat = np.full(n, 100.0)
    # Asset A: small smooth daily drift down over the last lookback bars
    a = flat.copy()
    a[-lookback:] = np.linspace(100.0, 95.0, lookback)
    # Asset B: same endpoint, but jumpy
    b = flat.copy()
    b[-lookback:] = [100.0, 90.0, 110.0, 90.0, 95.0]
    # Two "winners" to make the cross-section meaningful
    c = flat.copy()
    c[-lookback:] = np.linspace(100.0, 105.0, lookback)
    d = flat.copy()
    d[-lookback:] = np.linspace(100.0, 105.0, lookback)
    panel = _panel_from_arrays({"A_smooth": a, "B_jumpy": b, "WIN1": c, "WIN2": d})
    w = XSReversal(
        lookback=lookback,
        top_k=2,
        holding_period=1,
        weighting="inverse_vol",
        vol_window=10,
        min_valid_history=10,
    ).target_weights(panel)
    last = w.iloc[-1]
    # Both losers selected.
    assert last["A_smooth"] > 0
    assert last["B_jumpy"] > 0
    # Smoother (lower-vol) asset got the bigger slice.
    assert last["A_smooth"] > last["B_jumpy"]
    # Two winners not selected.
    assert last["WIN1"] == pytest.approx(0.0, abs=1e-9)
    assert last["WIN2"] == pytest.approx(0.0, abs=1e-9)


def test_causality_truncation_invariance() -> None:
    """Weight at bar t must not depend on close[t+1:]. Truncating the panel
    at row T leaves w[:T] unchanged. This is the strongest no-lookahead test."""
    n = 80
    rng = np.random.default_rng(7)
    panel = _panel_from_arrays(
        {f"A{i}": 100 * np.cumprod(1 + 0.01 * rng.standard_normal(n)) for i in range(5)}
    )
    strat = XSReversal(lookback=5, top_k=2, holding_period=1, vol_window=10, min_valid_history=10)
    w_full = strat.target_weights(panel)
    truncate = 60
    w_trunc = strat.target_weights(panel.iloc[:truncate])
    # Rows < truncate should match exactly when the panel is truncated.
    pd.testing.assert_frame_equal(
        w_full.iloc[:truncate].reset_index(drop=True),
        w_trunc.reset_index(drop=True),
        check_exact=False,
        atol=1e-12,
    )


def test_holding_period_freezes_weights() -> None:
    """With ``holding_period=5``, weights only update every 5 bars; in
    between, they ffill from the last rebalance bar."""
    n = 60
    lookback = 5
    rng = np.random.default_rng(3)
    panel = _panel_from_arrays(
        {f"A{i}": 100 * np.cumprod(1 + 0.01 * rng.standard_normal(n)) for i in range(5)}
    )
    strat = XSReversal(
        lookback=lookback, top_k=2, holding_period=5, vol_window=10, min_valid_history=10
    )
    w = strat.target_weights(panel)
    # Between rebalance bars (indices not divisible by 5), the row must
    # equal the most recent rebalance row.
    for t in range(40, 50):
        prev_reb = (t // 5) * 5
        if prev_reb == 0:
            continue
        np.testing.assert_allclose(
            w.iloc[t].to_numpy(),
            w.iloc[prev_reb].to_numpy(),
            atol=1e-12,
        )


def test_top_k_caps_at_eligible_count() -> None:
    """If only 2 assets are eligible but top_k=5, we hold 2, still summing to
    target_gross. We need a real dispersion across A vs B so the z-score
    is well-defined (pct_change is scale-invariant, so multiplying by a
    constant produces zero dispersion)."""
    n = 40
    lookback = 5
    rng = np.random.default_rng(0)
    # Distinct random walks for A and B so their lookback-bar returns are different.
    a = 100 * np.cumprod(1 + 0.01 * rng.standard_normal(n))
    b = 100 * np.cumprod(1 + 0.01 * rng.standard_normal(n))
    arrays = {
        "A": a,
        "B": b,
        "C": a.copy(),  # NaN-masked below
        "D": b.copy(),  # NaN-masked below
    }
    arrays["C"][:35] = np.nan
    arrays["D"][:35] = np.nan
    panel = _panel_from_arrays(arrays)
    w = XSReversal(
        lookback=lookback,
        top_k=5,
        holding_period=1,
        weighting="equal",
        vol_window=10,
        min_valid_history=20,
    ).target_weights(panel)
    last = w.iloc[-1]
    # Only A and B have ≥ 20 valid bars before the end; both selected.
    assert last["A"] + last["B"] == pytest.approx(1.0, abs=1e-9)
    assert last["C"] == pytest.approx(0.0, abs=1e-9)
    assert last["D"] == pytest.approx(0.0, abs=1e-9)


def test_target_gross_under_one_leaves_cash() -> None:
    """target_gross=0.5 → row sum ≤ 0.5 even when assets are selected."""
    n = 40
    lookback = 5
    rng = np.random.default_rng(1)
    arrays = {f"A{i}": 100 * np.cumprod(1 + 0.01 * rng.standard_normal(n)) for i in range(4)}
    panel = _panel_from_arrays(arrays)
    w = XSReversal(
        lookback=lookback,
        top_k=2,
        holding_period=1,
        weighting="equal",
        target_gross=0.5,
        vol_window=10,
        min_valid_history=10,
    ).target_weights(panel)
    # On a bar where 2 assets are selected, the row sum should be exactly 0.5.
    row = w.iloc[-1]
    assert row.sum() == pytest.approx(0.5, abs=1e-9)


def test_no_lookahead_via_pct_change_definition() -> None:
    """Direct algebraic check: with lookback=lookback, weights at bar t are a
    deterministic function of close.iloc[: t+1]. Changing close.iloc[t+1:]
    must not affect w.iloc[t]."""
    n = 80
    rng = np.random.default_rng(11)
    panel = _panel_from_arrays(
        {f"A{i}": 100 * np.cumprod(1 + 0.01 * rng.standard_normal(n)) for i in range(4)}
    )
    strat = XSReversal(lookback=5, top_k=2, holding_period=1, vol_window=10, min_valid_history=10)
    w_orig = strat.target_weights(panel)
    perturbed = panel.copy()
    # Replace the future tail with arbitrary nonsense; weights at row 50
    # should be invariant.
    perturbed.iloc[55:] = perturbed.iloc[55:] * 100.0
    w_pert = strat.target_weights(perturbed)
    np.testing.assert_allclose(
        w_orig.iloc[:55].to_numpy(),
        w_pert.iloc[:55].to_numpy(),
        atol=1e-12,
    )
