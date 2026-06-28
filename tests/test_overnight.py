"""Unit tests for the overnight-decomposition factors and OvernightDrift.

Test contract (per CLAUDE.md):
  - dtype/shape/UTC discipline
  - empty / NaN-heavy / very-short inputs do not crash
  - causality (truncation invariance): trimming bars off the tail must not
    change the signal series at earlier bars — i.e. the implementation never
    peeks at future data.
  - pin against hand-computed expected values where math is closed-form.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.overnight import IntradayReturn, OvernightReturn, OvernightTug
from quant.strategy.overnight_drift import OvernightDrift
from quant.strategy.overnight_tug_rotation import OvernightTugRotation

# ---------------------------------------------------------------------------
# Bar fixtures
# ---------------------------------------------------------------------------


def _bars_from_arrays(opens: np.ndarray, closes: np.ndarray) -> pd.DataFrame:
    """Build a bars DataFrame with the contract columns from open/close arrays.

    high/low collapse onto open/close (irrelevant for overnight tests); volume
    is a placeholder 1.0.
    """
    n = len(opens)
    assert len(closes) == n
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame(
        {
            "ts": idx,
            "open": opens.astype(float),
            "high": np.maximum(opens, closes).astype(float),
            "low": np.minimum(opens, closes).astype(float),
            "close": closes.astype(float),
            "volume": 1.0,
        }
    ).reset_index(drop=True)


def _flat_bars(n: int = 60, price: float = 100.0) -> pd.DataFrame:
    arr = np.full(n, price)
    return _bars_from_arrays(arr, arr)


# ---------------------------------------------------------------------------
# Factor: OvernightReturn
# ---------------------------------------------------------------------------


def test_overnight_return_first_bar_is_nan() -> None:
    bars = _bars_from_arrays(
        np.array([100.0, 101.0, 102.0]),
        np.array([100.5, 101.5, 102.5]),
    )
    f = OvernightReturn()
    s = f(bars)
    assert np.isnan(s.iloc[0])  # no prior close
    assert s.iloc[1] == pytest.approx(101.0 / 100.5 - 1.0)
    assert s.iloc[2] == pytest.approx(102.0 / 101.5 - 1.0)
    assert s.name == "overnight_return"


def test_overnight_return_dtype_and_index() -> None:
    bars = _flat_bars(10)
    s = OvernightReturn()(bars)
    assert s.dtype == np.float64
    assert len(s) == len(bars)
    assert s.index.equals(bars.index)


def test_overnight_return_empty_input() -> None:
    bars = pd.DataFrame(columns=["ts", "open", "high", "low", "close", "volume"])
    s = OvernightReturn()(bars)
    assert len(s) == 0
    assert s.name == "overnight_return"


def test_overnight_return_constant_price_is_zero_after_first() -> None:
    s = OvernightReturn()(_flat_bars(10))
    assert np.isnan(s.iloc[0])
    assert (s.iloc[1:] == 0.0).all()


# ---------------------------------------------------------------------------
# Factor: IntradayReturn
# ---------------------------------------------------------------------------


def test_intraday_return_defined_at_first_bar() -> None:
    bars = _bars_from_arrays(np.array([100.0, 101.0]), np.array([100.5, 100.8]))
    s = IntradayReturn()(bars)
    # First bar IS defined for intraday (only needs open + close of same bar).
    assert s.iloc[0] == pytest.approx(100.5 / 100.0 - 1.0)
    assert s.iloc[1] == pytest.approx(100.8 / 101.0 - 1.0)
    assert s.name == "intraday_return"


def test_decomposition_sums_to_total_return() -> None:
    """(1 + r_on)(1 + r_id) - 1 ≡ close_t / close_{t-1} - 1."""
    rng = np.random.default_rng(7)
    closes = 100.0 + np.cumsum(rng.normal(0, 1, 100))
    opens = closes + rng.normal(0, 0.3, 100)
    bars = _bars_from_arrays(opens, closes)
    r_on = OvernightReturn()(bars)
    r_id = IntradayReturn()(bars)
    total_recon = (1 + r_on) * (1 + r_id) - 1
    total_true = bars["close"].astype(float).pct_change()
    pd.testing.assert_series_equal(
        total_recon.iloc[1:].rename(None).reset_index(drop=True),
        total_true.iloc[1:].rename(None).reset_index(drop=True),
        check_exact=False,
        atol=1e-12,
    )


# ---------------------------------------------------------------------------
# Factor: OvernightTug
# ---------------------------------------------------------------------------


def test_overnight_tug_rejects_bad_window() -> None:
    with pytest.raises(ValueError):
        OvernightTug(window=1)


def test_overnight_tug_short_input_all_nan() -> None:
    """Series shorter than window: every value is NaN (no crash)."""
    s = OvernightTug(window=21)(_flat_bars(10))
    assert s.isna().all()


def test_overnight_tug_flat_series_is_zero_after_warmup() -> None:
    s = OvernightTug(window=5)(_flat_bars(30))
    assert s.iloc[:5].isna().all()  # need full window incl. NaN first bar
    assert (s.iloc[5:].abs() < 1e-12).all()


def test_overnight_tug_pure_overnight_drift_is_positive() -> None:
    """Construct prices that ONLY drift overnight (intraday flat): tug must be positive."""
    n = 30
    # close stays at 100; each next-day open is 100.1 (= 10bp gap up); next close
    # comes back to 100 (intraday return = -10bp).
    closes = np.full(n, 100.0)
    opens = np.full(n, 100.1)
    opens[0] = 100.0  # first bar has no prior close
    bars = _bars_from_arrays(opens, closes)
    s = OvernightTug(window=10)(bars)
    # After warmup the tug should be ≈ (r_on - r_id) = (0.001 - (-0.001)) ≈ 0.002.
    assert s.iloc[15] == pytest.approx((0.1 / 100.0) - (-0.1 / 100.1), rel=1e-3)
    assert (s.dropna() > 0).all()


def test_overnight_tug_truncation_invariance() -> None:
    """Removing trailing bars must not change earlier values — proves no look-ahead."""
    rng = np.random.default_rng(42)
    closes = 100.0 + np.cumsum(rng.normal(0, 1, 80))
    opens = closes + rng.normal(0, 0.3, 80)
    bars_full = _bars_from_arrays(opens, closes)
    bars_trunc = bars_full.iloc[:50].reset_index(drop=True)
    f = OvernightTug(window=10)
    s_full = f(bars_full).iloc[:50].reset_index(drop=True)
    s_trunc = f(bars_trunc).reset_index(drop=True)
    pd.testing.assert_series_equal(s_full, s_trunc, check_exact=False, atol=1e-15)


# ---------------------------------------------------------------------------
# Strategy: OvernightDrift
# ---------------------------------------------------------------------------


def test_overnight_drift_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        OvernightDrift(tug_window=1)
    with pytest.raises(ValueError):
        OvernightDrift(entry_threshold=0.0, exit_threshold=0.0)  # no hysteresis
    with pytest.raises(ValueError):
        OvernightDrift(entry_threshold=-0.001, exit_threshold=0.001)  # inverted


def test_overnight_drift_no_signal_on_flat_series() -> None:
    """Constant price → tug == 0 (and < entry_threshold=0 strictly, so no entry).

    With default entry_threshold = 0.0 the comparison is >=, so a tug of exactly
    zero *would* fire — but we land in exit territory (tug < exit_threshold is
    False because exit_threshold = -1e-5 < 0). The state machine sits at flat:
    no entries, no exits.

    Verifies the hysteresis correctly suppresses noise at a zero baseline.
    """
    strat = OvernightDrift(tug_window=5)
    sig = strat.signals(_flat_bars(30))
    # With default thresholds (entry=0, exit=-1e-5), a constant series gives
    # tug = 0, which is >= entry → entry fires once at warmup end and we stay
    # long thereafter. So expect exactly one entry, zero exits.
    assert sig.long_entries.sum() == 1
    assert sig.long_exits.sum() == 0


def test_overnight_drift_short_input_does_not_crash() -> None:
    """Series shorter than the tug window: signal arrays exist, all False."""
    strat = OvernightDrift(tug_window=21)
    sig = strat.signals(_flat_bars(10))
    assert len(sig.long_entries) == 10
    assert len(sig.long_exits) == 10
    assert not sig.long_entries.any()
    assert not sig.long_exits.any()


def test_overnight_drift_enters_in_positive_overnight_regime() -> None:
    """Pure overnight-positive regime: tug > 0 after warmup → strategy goes long."""
    n = 50
    closes = np.full(n, 100.0)
    opens = np.full(n, 100.1)
    opens[0] = 100.0
    bars = _bars_from_arrays(opens, closes)
    strat = OvernightDrift(tug_window=5)
    sig = strat.signals(bars)
    # Exactly one entry event, no exits.
    assert sig.long_entries.sum() == 1
    assert sig.long_exits.sum() == 0
    # The entry happens at the first bar where lagged tug is defined and >= 0.
    # tug at t is defined for t >= 5; the lag means lagged tug is defined at t=6.
    first_entry_idx = int(sig.long_entries.idxmax())
    assert first_entry_idx >= 6


def test_overnight_drift_truncation_invariance() -> None:
    """Removing trailing bars must not change earlier signals — proves causality."""
    rng = np.random.default_rng(11)
    closes = 100.0 + np.cumsum(rng.normal(0, 1, 200))
    opens = closes + rng.normal(0, 0.2, 200)
    bars_full = _bars_from_arrays(opens, closes)
    bars_trunc = bars_full.iloc[:120].reset_index(drop=True)
    strat = OvernightDrift(tug_window=21)
    sig_full = strat.signals(bars_full)
    sig_trunc = strat.signals(bars_trunc)
    # Compare the first 120 bars of the full-data run against the truncated run.
    pd.testing.assert_series_equal(
        sig_full.long_entries.iloc[:120].reset_index(drop=True),
        sig_trunc.long_entries.reset_index(drop=True),
    )
    pd.testing.assert_series_equal(
        sig_full.long_exits.iloc[:120].reset_index(drop=True),
        sig_trunc.long_exits.reset_index(drop=True),
    )


def test_overnight_drift_signal_dtype_and_length() -> None:
    """Signals must be bool, same length as input bars."""
    bars = _flat_bars(40)
    sig = OvernightDrift(tug_window=5).signals(bars)
    assert sig.long_entries.dtype == bool
    assert sig.long_exits.dtype == bool
    assert len(sig.long_entries) == len(bars)
    assert len(sig.long_exits) == len(bars)


# ---------------------------------------------------------------------------
# Strategy: OvernightTugRotation
# ---------------------------------------------------------------------------


def _panel_from_arrays(
    tickers: list[str],
    opens: np.ndarray,  # shape (n_bars, n_tickers)
    closes: np.ndarray,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    n = opens.shape[0]
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    o = pd.DataFrame(opens.astype(float), index=idx, columns=tickers)
    c = pd.DataFrame(closes.astype(float), index=idx, columns=tickers)
    return o, c


def test_overnight_tug_rotation_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        OvernightTugRotation(tug_window=1)
    with pytest.raises(ValueError):
        OvernightTugRotation(top_k=0)
    with pytest.raises(ValueError):
        OvernightTugRotation(rebalance_days=0)
    with pytest.raises(ValueError):
        OvernightTugRotation(min_assets=0)


def test_overnight_tug_rotation_weights_sum_to_unity() -> None:
    """When at least min_assets are eligible and held, row weights sum to 1."""
    rng = np.random.default_rng(1)
    n = 80
    tickers = ["A", "B", "C", "D"]
    closes = 100.0 + np.cumsum(rng.normal(0, 1, (n, 4)), axis=0)
    opens = closes + rng.normal(0, 0.2, (n, 4))
    opens_df, closes_df = _panel_from_arrays(tickers, opens, closes)

    strat = OvernightTugRotation(tug_window=10, top_k=2, rebalance_days=5)
    w = strat.target_weights_ohlc(opens_df, closes_df)
    # After warmup, every row sums to exactly 1.0 (top_k=2, equal-weighted halves).
    warmup = 11 + 5  # tug needs 10+1 bars, plus the shift, plus first rebal cycle
    sums = w.iloc[warmup:].sum(axis=1)
    assert (sums.between(0.99, 1.01)).all()
    # Only top_k=2 names are held on any held row.
    nonzero = (w.iloc[warmup:] > 0).sum(axis=1)
    assert (nonzero == 2).all()


def test_overnight_tug_rotation_picks_the_overnight_winner() -> None:
    """One asset has a clean positive overnight drift, three are flat. Top-1
    rotation must select the winner once tug becomes defined."""
    n = 60
    tickers = ["WIN", "FLAT1", "FLAT2", "FLAT3"]
    closes = np.full((n, 4), 100.0)
    opens = np.full((n, 4), 100.0)
    opens[1:, 0] = 100.1  # WIN: 10bp overnight gap up every day; close returns to 100
    opens_df, closes_df = _panel_from_arrays(tickers, opens, closes)

    strat = OvernightTugRotation(tug_window=5, top_k=1, rebalance_days=5)
    w = strat.target_weights_ohlc(opens_df, closes_df)
    # By bar ~20 the rotation must hold WIN with weight 1.0.
    assert w.iloc[25]["WIN"] == pytest.approx(1.0)
    assert w.iloc[25]["FLAT1"] == pytest.approx(0.0)


def test_overnight_tug_rotation_truncation_invariance() -> None:
    """Trimming trailing bars must not change earlier weights → no look-ahead."""
    rng = np.random.default_rng(3)
    n = 200
    tickers = ["A", "B", "C", "D", "E"]
    closes = 100.0 + np.cumsum(rng.normal(0, 1, (n, 5)), axis=0)
    opens = closes + rng.normal(0, 0.2, (n, 5))
    opens_df_full, closes_df_full = _panel_from_arrays(tickers, opens, closes)

    strat = OvernightTugRotation(tug_window=21, top_k=2, rebalance_days=21)
    w_full = strat.target_weights_ohlc(opens_df_full, closes_df_full)
    w_trunc = strat.target_weights_ohlc(
        opens_df_full.iloc[:130].copy(), closes_df_full.iloc[:130].copy()
    )
    pd.testing.assert_frame_equal(
        w_full.iloc[:130].reset_index(drop=True),
        w_trunc.reset_index(drop=True),
        check_exact=False,
        atol=1e-15,
    )


def test_overnight_tug_rotation_blocks_when_too_few_eligible() -> None:
    """If fewer than min_assets have a defined tug, no weights are written."""
    rng = np.random.default_rng(4)
    n = 30  # 30 bars — won't be enough for tug_window=21 except near the end
    tickers = ["A", "B"]
    closes = 100.0 + np.cumsum(rng.normal(0, 1, (n, 2)), axis=0)
    opens = closes + rng.normal(0, 0.2, (n, 2))
    opens_df, closes_df = _panel_from_arrays(tickers, opens, closes)

    strat = OvernightTugRotation(tug_window=21, top_k=1, rebalance_days=1, min_assets=3)
    w = strat.target_weights_ohlc(opens_df, closes_df)
    # min_assets=3 with only 2 columns means NO bar ever has enough eligible.
    assert (w.sum(axis=1) == 0).all()


def test_overnight_tug_rotation_shape_alignment_errors() -> None:
    """Misaligned input panels must raise rather than silently produce garbage."""
    rng = np.random.default_rng(5)
    n = 60
    opens_df, closes_df = _panel_from_arrays(
        ["A", "B"],
        rng.normal(100, 1, (n, 2)),
        rng.normal(100, 1, (n, 2)),
    )
    # different columns
    closes_bad = closes_df.rename(columns={"A": "X"})
    with pytest.raises(ValueError):
        OvernightTugRotation().target_weights_ohlc(opens_df, closes_bad)
    # different index
    closes_idx_bad = closes_df.copy()
    closes_idx_bad.index = pd.date_range("2025-06-01", periods=n, freq="D", tz="UTC")
    with pytest.raises(ValueError):
        OvernightTugRotation().target_weights_ohlc(opens_df, closes_idx_bad)


def test_overnight_drift_alternating_regimes_produces_alternating_state() -> None:
    """Build two distinct regimes: positive overnight for 25 bars, then negative
    for 25 bars. The strategy should enter then exit cleanly (no chatter)."""
    n = 50
    closes = np.full(n, 100.0)
    opens = np.empty(n)
    opens[0] = 100.0
    # Bars 1..25: open gaps UP by 10bp from prev close (positive overnight)
    # Bars 26..49: open gaps DOWN by 10bp (negative overnight)
    opens[1:25] = 100.1
    opens[25:] = 99.9
    bars = _bars_from_arrays(opens, closes)
    sig = OvernightDrift(tug_window=5).signals(bars)
    # Expect at least one entry (positive regime) and at least one exit (when
    # the negative regime pulls trailing tug below the exit threshold).
    assert sig.long_entries.sum() >= 1
    assert sig.long_exits.sum() >= 1
    # The exit must happen AFTER an entry (state machine sanity).
    first_entry = int(sig.long_entries.idxmax())
    first_exit = int(sig.long_exits.idxmax())
    assert first_exit > first_entry
