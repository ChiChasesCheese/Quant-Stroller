"""Unit tests for the cointegration primitives and the PairsTrading strategy.

Test contract (per CLAUDE.md):
  - dtype / shape / UTC discipline
  - empty / short / NaN-heavy inputs do not crash
  - causality: a signal at bar t never depends on data after t
    (asserted by truncation invariance)
  - hand-constructed paths fire entries / exits exactly where the
    cointegration + z-score logic predicts
  - the math primitives reproduce known analytic results
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.cointegration import (
    RollingZScore,
    adf_tstat,
    half_life,
    hedge_ratio,
    rolling_zscore,
    spread,
)
from quant.strategy.pairs_trading import PairsTradingStrategy


def _bars_from_close(close: np.ndarray) -> pd.DataFrame:
    n = len(close)
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    s = pd.Series(close.astype(float), index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


# -----------------------------  hedge_ratio  ------------------------------


def test_hedge_ratio_recovers_known_coefficients() -> None:
    rng = np.random.default_rng(0)
    x = pd.Series(np.cumsum(rng.normal(0, 1, 2000)) + 100)
    y = 3.0 + 1.5 * x + rng.normal(0, 0.01, len(x))
    alpha, beta = hedge_ratio(y, x)
    assert alpha == pytest.approx(3.0, abs=0.05)
    assert beta == pytest.approx(1.5, abs=0.01)


def test_hedge_ratio_drops_nan_and_rejects_too_few() -> None:
    y = pd.Series([np.nan, 1.0, 2.0, 3.0])
    x = pd.Series([0.0, 1.0, 2.0, 3.0])
    _alpha, beta = hedge_ratio(y, x)
    assert beta == pytest.approx(1.0, abs=1e-9)
    with pytest.raises(ValueError):
        hedge_ratio(pd.Series([1.0]), pd.Series([1.0]))


def test_spread_is_residual() -> None:
    y = pd.Series([10.0, 12.0, 14.0])
    x = pd.Series([1.0, 2.0, 3.0])
    s = spread(y, x, alpha=2.0, beta=4.0)
    # y - (2 + 4x) = [10-6, 12-10, 14-14] = [4, 2, 0]
    assert list(s) == [4.0, 2.0, 0.0]
    assert s.name == "spread"


# ----------------------------  rolling_zscore  ----------------------------


def test_rolling_zscore_known_value() -> None:
    s = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0])
    z = rolling_zscore(s, window=3)
    # last window [3,4,5]: mean 4, pop-std sqrt(2/3); z = (5-4)/std
    expected = (5.0 - 4.0) / np.sqrt(2.0 / 3.0)
    assert z.iloc[-1] == pytest.approx(expected, rel=1e-12)
    assert z.iloc[:2].isna().all()
    assert z.name == "zscore"


def test_rolling_zscore_flat_window_is_nan_not_inf() -> None:
    z = rolling_zscore(pd.Series([5.0] * 10), window=4)
    assert z.isna().all()  # zero std -> NaN, never inf


def test_rolling_zscore_rejects_bad_window() -> None:
    with pytest.raises(ValueError):
        rolling_zscore(pd.Series([1.0, 2.0]), window=1)


def test_rolling_zscore_factor_name_and_compute() -> None:
    f = RollingZScore(window=20)
    assert f.name == "zscore_20"
    out = f(_bars_from_close(100 + np.cumsum(np.random.default_rng(1).normal(0, 1, 50))))
    assert len(out) == 50
    with pytest.raises(ValueError):
        RollingZScore(window=1)


# ------------------------------  half_life  -------------------------------


def test_half_life_finite_for_mean_reverting_and_inf_for_random_walk() -> None:
    rng = np.random.default_rng(2)
    # AR(1) with phi=0.8 -> mean reverting; theoretical half-life = ln2/-ln(0.8)
    n = 5000
    ar = np.zeros(n)
    for t in range(1, n):
        ar[t] = 0.8 * ar[t - 1] + rng.normal(0, 1)
    hl = half_life(pd.Series(ar))
    theo = np.log(2) / -np.log(0.8)
    assert hl == pytest.approx(theo, rel=0.2)

    rw = pd.Series(np.cumsum(rng.normal(0, 1, n)))
    assert half_life(rw) == float("inf") or half_life(rw) > 100


# ------------------------------  adf_tstat  -------------------------------


def test_adf_tstat_separates_stationary_from_unit_root() -> None:
    rng = np.random.default_rng(3)
    n = 3000
    # Strongly mean-reverting -> very negative t-stat.
    ar = np.zeros(n)
    for t in range(1, n):
        ar[t] = 0.5 * ar[t - 1] + rng.normal(0, 1)
    t_stat = adf_tstat(pd.Series(ar), lags=1)
    assert t_stat < -10.0

    # Pure random walk -> t-stat near zero (not significantly negative).
    rw = pd.Series(np.cumsum(rng.normal(0, 1, n)))
    assert adf_tstat(rw, lags=1) > -3.0


def test_adf_tstat_rejects_negative_lags() -> None:
    with pytest.raises(ValueError):
        adf_tstat(pd.Series([1.0, 2.0, 3.0]), lags=-1)


# --------------------------  PairsTrading args  ---------------------------


def test_pairs_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        PairsTradingStrategy(lookback=1)
    with pytest.raises(ValueError):
        PairsTradingStrategy(entry_z=0.0)
    with pytest.raises(ValueError):
        PairsTradingStrategy(exit_z=-1.0)
    with pytest.raises(ValueError):
        PairsTradingStrategy(entry_z=2.0, exit_z=2.0)  # exit must be < entry
    with pytest.raises(ValueError):
        PairsTradingStrategy(entry_z=2.0, stop_z=1.0)  # stop must be > entry


# ------------------------  PairsTrading behaviour  ------------------------


def test_pairs_state_machine_known_path() -> None:
    """Feed a hand-built z path and assert the exact +1/0/-1 position track."""
    strat = PairsTradingStrategy(lookback=2, entry_z=2.0, exit_z=0.5, stop_z=4.0)
    z = pd.Series(
        [
            np.nan,  # warmup -> 0
            0.0,  # flat -> 0
            -2.5,  # <= -entry -> long (+1)
            -1.0,  # still below -exit (-0.5) -> hold +1
            -0.4,  # >= -exit_z -> exit -> 0
            2.5,  # >= entry -> short (-1)
            0.4,  # <= +exit_z -> exit -> 0
            -5.0,  # <= -entry -> long (+1)
            -4.5,  # <= -stop_z -> stop out -> 0
        ]
    )
    pos = strat._positions_from_z(z)
    assert list(pos) == [0, 0, 1, 1, 0, -1, 0, 1, 0]
    assert pos.dtype == np.int8


def test_pairs_constant_spread_no_signal() -> None:
    strat = PairsTradingStrategy(lookback=10)
    sig = strat.signals(_bars_from_close(np.full(60, 5.0)))
    assert not sig.long_entries.any()
    assert sig.short_entries is not None and not sig.short_entries.any()


def test_pairs_short_input_does_not_crash() -> None:
    strat = PairsTradingStrategy(lookback=60)
    sig = strat.signals(_bars_from_close(np.zeros(5)))
    assert len(sig.long_entries) == 5
    assert not sig.long_entries.any()


def test_pairs_handles_leading_nan() -> None:
    rng = np.random.default_rng(4)
    n = 300
    sp = np.cumsum(rng.normal(0, 1, n)) * 0.0  # start flat
    sp = rng.normal(0, 1, n)
    sp[:50] = np.nan
    bars = _bars_from_close(sp)
    pos = PairsTradingStrategy(lookback=30).target_position(bars)
    assert len(pos) == n
    assert (pos.iloc[:50] == 0).all()  # no position taken in NaN region


def test_pairs_long_entry_on_cheap_spread() -> None:
    """A spread that gaps far below its trailing mean must trigger a long-spread
    entry, then exit once it snaps back toward the mean."""
    rng = np.random.default_rng(5)
    sp = rng.normal(0, 0.1, 80)
    sp[70] = -1.0  # deep negative deviation (z well below -2)
    sp[71] = 0.0  # snaps back -> exit
    bars = _bars_from_close(sp)
    strat = PairsTradingStrategy(lookback=60, entry_z=2.0, exit_z=0.5, stop_z=8.0)
    sig = strat.signals(bars)
    assert sig.long_entries.any()
    assert bool(sig.long_entries.iloc[70])
    assert bool(sig.long_exits.iloc[71])


def test_pairs_short_entry_on_rich_spread() -> None:
    rng = np.random.default_rng(6)
    sp = rng.normal(0, 0.1, 80)
    sp[70] = 1.0
    sp[71] = 0.0
    bars = _bars_from_close(sp)
    strat = PairsTradingStrategy(lookback=60, entry_z=2.0, exit_z=0.5, stop_z=8.0)
    sig = strat.signals(bars)
    assert sig.short_entries is not None
    assert bool(sig.short_entries.iloc[70])
    assert sig.short_exits is not None and bool(sig.short_exits.iloc[71])


def test_pairs_target_position_dtype_and_range() -> None:
    rng = np.random.default_rng(7)
    bars = _bars_from_close(np.cumsum(rng.normal(0, 1, 400)))
    pos = PairsTradingStrategy(lookback=40).target_position(bars)
    assert pos.dtype == np.int8
    assert set(np.unique(pos.to_numpy())).issubset({-1, 0, 1})


def test_pairs_no_lookahead() -> None:
    """Truncation invariance: positions on a prefix equal positions on the
    full series truncated to that prefix."""
    rng = np.random.default_rng(8)
    sp = np.cumsum(rng.normal(0, 1, 500)) + rng.normal(0, 2, 500)
    bars_full = _bars_from_close(sp)
    bars_short = bars_full.iloc[:350].reset_index(drop=True)
    strat = PairsTradingStrategy(lookback=60)
    pos_full = strat.target_position(bars_full)
    pos_short = strat.target_position(bars_short)
    pd.testing.assert_series_equal(
        pos_full.iloc[:350].reset_index(drop=True),
        pos_short.reset_index(drop=True),
        check_names=False,
    )
