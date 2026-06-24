"""Unit tests for TSMomentum (time-series momentum, AQR-style).

Coverage (per CLAUDE.md "tests as the spec" contract):
  - Constructor argument validation.
  - Output shape, dtype, index/column alignment.
  - Empty input does not crash.
  - NaN handling: leading-NaN columns (late-listed assets) are excluded
    until their history exceeds ``min_valid_history``.
  - Sign-of-signal semantics: positive-return asset gets weight > 0;
    negative-return asset gets weight == 0.
  - Inverse-vol sizing: a lower-vol asset receives a larger pre-cap
    weight than a higher-vol asset, all else equal.
  - Per-asset cap is honoured.
  - Long-only no-leverage normalization: row sums never exceed 1.0.
  - Causality (no look-ahead): truncating the panel at time T does not
    change the weights at any t ≤ T. This is the lookahead reflex test.
  - Rebalance gating: weights only change on rebalance bars.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.tsmom import TSMomentum

# --------------------------- helpers ----------------------------


def _idx(n: int) -> pd.DatetimeIndex:
    return pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")


def _panel_from_close(close_arr: np.ndarray, cols: list[str]) -> pd.DataFrame:
    return pd.DataFrame(close_arr, index=_idx(close_arr.shape[0]), columns=cols)


def _trend_panel(
    n: int = 600,
    drifts: dict[str, float] | None = None,
    vols: dict[str, float] | None = None,
    seed: int = 0,
) -> pd.DataFrame:
    """Geometric-Brownian-motion close panel.

    drifts: per-column annualized drift (mu). Default {'A': 0.20, 'B': -0.10}.
    vols:   per-column annualized stdev. Default {'A': 0.10, 'B': 0.30}.
    """
    drifts = drifts or {"A": 0.20, "B": -0.10}
    vols = vols or {"A": 0.10, "B": 0.30}
    cols = list(drifts.keys())
    rng = np.random.default_rng(seed)
    dt = 1.0 / 252.0
    arr = np.zeros((n, len(cols)), dtype=float)
    for j, c in enumerate(cols):
        mu, sigma = drifts[c], vols[c]
        # Pure GBM with deterministic drift dominating noise on average.
        eps = rng.normal(0.0, 1.0, size=n)
        log_ret = (mu - 0.5 * sigma * sigma) * dt + sigma * np.sqrt(dt) * eps
        arr[:, j] = 100.0 * np.exp(np.cumsum(log_ret))
    return _panel_from_close(arr, cols)


# --------------------------- ctor tests ---------------------------


def test_ctor_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        TSMomentum(lookback=1)
    with pytest.raises(ValueError):
        TSMomentum(vol_window=1)
    with pytest.raises(ValueError):
        TSMomentum(target_vol=0.0)
    with pytest.raises(ValueError):
        TSMomentum(max_weight_per_asset=0.0)
    with pytest.raises(ValueError):
        TSMomentum(max_weight_per_asset=1.5)
    with pytest.raises(ValueError):
        TSMomentum(rebalance_period=0)
    with pytest.raises(ValueError):
        TSMomentum(periods_per_year=0)


def test_ctor_min_valid_history_default() -> None:
    s = TSMomentum(lookback=100, vol_window=30)
    assert s.min_valid_history == 130
    s2 = TSMomentum(lookback=100, vol_window=30, min_valid_history=200)
    assert s2.min_valid_history == 200


# --------------------------- shape / dtype ---------------------------


def test_empty_input_returns_empty_frame() -> None:
    strat = TSMomentum()
    empty = pd.DataFrame(columns=["A", "B"], dtype=float)
    out = strat.target_weights(empty)
    assert out.shape == (0, 2)
    assert list(out.columns) == ["A", "B"]
    assert out.dtypes.apply(lambda d: np.issubdtype(d, np.floating)).all()


def test_output_shape_and_index_alignment() -> None:
    close = _trend_panel(n=600)
    out = TSMomentum().target_weights(close)
    assert out.shape == close.shape
    assert out.index.equals(close.index)
    assert list(out.columns) == list(close.columns)
    assert out.dtypes.apply(lambda d: np.issubdtype(d, np.floating)).all()


def test_rejects_non_dataframe() -> None:
    with pytest.raises(TypeError):
        TSMomentum().target_weights(pd.Series([1, 2, 3], dtype=float))  # type: ignore[arg-type]


# --------------------------- causality reflex ---------------------------


def test_causality_truncation_invariance() -> None:
    """Truncating future bars must not change earlier weights.

    This is the canonical lookahead trap. If any rolling stat secretly
    peeks at close[t+1] or later, weights at t will move when we hand
    the strategy a longer panel.
    """
    full = _trend_panel(n=700, seed=42)
    cut_at = 400
    truncated = full.iloc[:cut_at].copy()

    w_full = TSMomentum().target_weights(full).iloc[:cut_at]
    w_trunc = TSMomentum().target_weights(truncated)

    # Align columns and index just in case.
    pd.testing.assert_frame_equal(w_full, w_trunc, check_dtype=False)


# --------------------------- signal semantics ---------------------------


def test_positive_drift_asset_held_negative_dropped() -> None:
    """Up-trending asset should accumulate positive weight; down-trending zero."""
    # Strong drift / low vol so the 252-day return is reliably the right sign
    # at almost every bar in the tail half.
    close = _trend_panel(
        n=800,
        drifts={"UP": 0.40, "DN": -0.30},
        vols={"UP": 0.08, "DN": 0.08},
        seed=7,
    )
    # Daily rebalance: the rebalance gating in a monthly cadence can lock in a
    # rare negative-signal day for 21 bars at a time. Daily exposes the raw
    # per-bar decision directly, which is the property we want to assert.
    strat = TSMomentum(lookback=252, vol_window=60, target_vol=0.10, rebalance_period=1)
    w = strat.target_weights(close)

    # Tail half, well past warmup.
    tail = w.iloc[600:]
    assert (tail["UP"] > 0).mean() > 0.95
    assert (tail["DN"] == 0).mean() > 0.95


def test_inverse_vol_sizing_orders_correctly() -> None:
    """Same positive sign, lower vol ⇒ larger pre-cap weight.

    Use a very large cap so the cap never binds.
    """
    close = _trend_panel(
        n=700,
        drifts={"LOWVOL": 0.15, "HIGHVOL": 0.15},
        vols={"LOWVOL": 0.05, "HIGHVOL": 0.40},
        seed=11,
    )
    # max_weight 1.0 + target_vol 0.05 ⇒ LOWVOL wants ~1.0, HIGHVOL ~0.125,
    # so a long-only rescale will still preserve the ordering.
    strat = TSMomentum(
        lookback=252,
        vol_window=60,
        target_vol=0.05,
        max_weight_per_asset=1.0,
        rebalance_period=1,
    )
    w = strat.target_weights(close)
    tail = w.iloc[400:]
    # On bars where both are positive (typical here), LOWVOL > HIGHVOL.
    both_pos = (tail["LOWVOL"] > 0) & (tail["HIGHVOL"] > 0)
    assert both_pos.sum() > 50  # plenty of paired bars
    assert (tail.loc[both_pos, "LOWVOL"] > tail.loc[both_pos, "HIGHVOL"]).all()


# --------------------------- caps and budget ---------------------------


def test_per_asset_cap_is_honoured() -> None:
    close = _trend_panel(
        n=600,
        drifts={"A": 0.30, "B": 0.20},
        vols={"A": 0.04, "B": 0.04},
        seed=3,
    )
    cap = 0.20
    strat = TSMomentum(
        lookback=252,
        vol_window=60,
        target_vol=0.10,  # 0.10/0.04 = 2.5 would otherwise be the raw weight
        max_weight_per_asset=cap,
        rebalance_period=1,
    )
    w = strat.target_weights(close)
    # After warmup, no single weight should exceed cap.
    tail = w.iloc[400:]
    assert (tail.values <= cap + 1e-12).all()


def test_row_sum_never_exceeds_one() -> None:
    # Five strongly trending, low-vol assets — would each want huge weight,
    # forcing the long-only normalizer to fire.
    drifts = {f"X{i}": 0.30 for i in range(5)}
    vols = {f"X{i}": 0.03 for i in range(5)}
    close = _trend_panel(n=600, drifts=drifts, vols=vols, seed=21)
    strat = TSMomentum(
        lookback=252,
        vol_window=60,
        target_vol=0.10,  # 0.10/0.03 ≈ 3.33 raw per asset
        max_weight_per_asset=1.0,
        rebalance_period=1,
    )
    w = strat.target_weights(close)
    assert (w.sum(axis=1) <= 1.0 + 1e-12).all()


def test_under_budget_when_few_signals_positive() -> None:
    """When most assets are reliably in downtrend, cash residual dominates.

    The negative-drift assets are configured so their drift dwarfs their
    noise vol, making the 252-day return reliably negative — without that
    the noise easily flips the sign of the past-year return.
    """
    close = _trend_panel(
        n=800,
        drifts={"UP": 0.30, "DN1": -0.40, "DN2": -0.50, "DN3": -0.60},
        vols={"UP": 0.10, "DN1": 0.08, "DN2": 0.10, "DN3": 0.08},
        seed=13,
    )
    strat = TSMomentum(
        lookback=252,
        vol_window=60,
        target_vol=0.10,
        max_weight_per_asset=0.30,
        rebalance_period=1,
    )
    w = strat.target_weights(close)
    tail = w.iloc[600:]
    # The negative-drift assets should never hold weight on this tail.
    assert (tail[["DN1", "DN2", "DN3"]].values == 0.0).all()
    # Per-asset cap is 0.30 and only UP ever holds → row sum ≤ 0.30 always.
    assert (tail.sum(axis=1) <= 0.30 + 1e-9).all()
    # And cash residual ≥ 0.70 with high frequency.
    assert ((1.0 - tail.sum(axis=1)) >= 0.70 - 1e-9).mean() > 0.9


# --------------------------- NaN / late-listed handling ---------------------------


def test_late_listed_asset_is_excluded_until_history_built() -> None:
    """Leading NaNs in one column must not contaminate weights."""
    base = _trend_panel(n=500, drifts={"A": 0.20}, vols={"A": 0.10}, seed=5)
    late = _trend_panel(n=500, drifts={"B": 0.25}, vols={"B": 0.10}, seed=6)["B"]
    # B starts only at bar 200.
    late_padded = late.copy()
    late_padded.iloc[:200] = np.nan
    close = pd.concat([base, late_padded.rename("B")], axis=1)

    strat = TSMomentum(lookback=100, vol_window=30, target_vol=0.10, rebalance_period=1)
    w = strat.target_weights(close)
    # B's first valid close is iloc[200]; cumsum hits min_valid_history=130
    # exactly at iloc[200 + 130 - 1] = iloc[329]. Anything before is ineligible.
    assert (w["B"].iloc[:329] == 0.0).all()
    # After warmup the strategy is allowed to hold B (uptrend, low vol).
    assert (w["B"].iloc[400:] > 0).mean() > 0.5


def test_all_nan_panel_does_not_crash() -> None:
    n = 300
    close = pd.DataFrame(np.full((n, 3), np.nan), index=_idx(n), columns=["A", "B", "C"])
    out = TSMomentum().target_weights(close)
    assert (out.fillna(0.0) == 0.0).all().all()


# --------------------------- rebalance gating ---------------------------


def test_rebalance_period_holds_weights_constant_between_rebalances() -> None:
    close = _trend_panel(n=500, seed=2)
    strat = TSMomentum(lookback=100, vol_window=30, target_vol=0.10, rebalance_period=21)
    w = strat.target_weights(close)
    # Pick a bar comfortably past warmup where the period gate is engaged.
    # The gating fills weights forward; pick two adjacent non-rebalance bars
    # and assert weights are identical.
    for t in [200, 201, 350, 351]:
        # t and t-1 mod 21 ≠ 0 ⇒ ffill semantics ⇒ same row.
        if t % 21 != 0 and (t - 1) % 21 != 0:
            pd.testing.assert_series_equal(w.iloc[t], w.iloc[t - 1], check_names=False)


def test_daily_rebalance_changes_weights() -> None:
    close = _trend_panel(n=500, seed=99)
    strat = TSMomentum(lookback=100, vol_window=30, target_vol=0.10, rebalance_period=1)
    w = strat.target_weights(close)
    # On daily rebalance, weights *should* move at least sometimes.
    tail_diff = w.iloc[300:].diff().abs().sum().sum()
    assert tail_diff > 0
