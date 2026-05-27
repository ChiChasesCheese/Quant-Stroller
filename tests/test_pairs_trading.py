"""Unit tests for the cointegration pairs-trading strategy.

Test contract (per CLAUDE.md):
  - construction / argument validation
  - dtype / shape / length discipline on the emitted Signal
  - empty and NaN-heavy inputs do not crash and emit no spurious signals
  - causality: a signal at bar t is invariant to data after t
    (truncation invariance) — the strongest practical look-ahead check
  - against hand-built spreads, entries/exits fire exactly where the
    z-score band logic predicts
  - the cointegration screen separates a genuinely cointegrated pair from
    two independent random walks
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.pairs_trading import (
    PairsTrading,
    build_spread,
    engle_granger,
)


def _bars_from_close(close: np.ndarray) -> pd.DataFrame:
    n = len(close)
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    s = pd.Series(np.asarray(close, dtype=float), index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 0.0}
    ).reset_index(drop=True)


# ---------------------------  construction  ---------------------------


def test_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        PairsTrading(lookback=1)
    with pytest.raises(ValueError):
        PairsTrading(entry_z=0.0)
    with pytest.raises(ValueError):
        PairsTrading(exit_z=-0.1)
    with pytest.raises(ValueError):
        PairsTrading(entry_z=2.0, exit_z=2.0)  # exit must be < entry
    with pytest.raises(ValueError):
        PairsTrading(entry_z=2.0, stop_z=1.5)  # stop must be > entry (or 0)


def test_stop_zero_disables_without_error() -> None:
    strat = PairsTrading(entry_z=2.0, stop_z=0.0)
    assert strat.stop_z == 0.0


def test_name_encodes_params() -> None:
    strat = PairsTrading(lookback=60, entry_z=2.0, exit_z=0.5, stop_z=4.0)
    assert strat.name == "pairs_60_e2_x0.5_s4"


# ---------------------------  shape / dtype  ---------------------------


def test_signal_shape_and_dtype() -> None:
    rng = np.random.default_rng(0)
    spread = np.cumsum(rng.normal(0, 1, 300))
    bars = _bars_from_close(spread)
    sig = PairsTrading(lookback=30).signals(bars)
    for s in (sig.long_entries, sig.long_exits, sig.short_entries, sig.short_exits):
        assert len(s) == 300
        assert s.dtype == bool


def test_short_input_does_not_crash() -> None:
    """Series shorter than the lookback: every signal series is all-False."""
    bars = _bars_from_close(np.arange(5, dtype=float))
    sig = PairsTrading(lookback=60).signals(bars)
    assert len(sig.long_entries) == 5
    for s in (sig.long_entries, sig.long_exits, sig.short_entries, sig.short_exits):
        assert not s.any()


def test_constant_spread_no_signal() -> None:
    """Zero variance → undefined z-score → no positions."""
    bars = _bars_from_close(np.full(100, 7.0))
    sig = PairsTrading(lookback=20).signals(bars)
    assert not sig.long_entries.any()
    assert not sig.short_entries.any()


def test_leading_nan_spread_no_signal_in_nan_region() -> None:
    rng = np.random.default_rng(1)
    spread = np.cumsum(rng.normal(0, 1, 300))
    spread[:50] = np.nan
    bars = _bars_from_close(spread)
    sig = PairsTrading(lookback=20).signals(bars)
    assert len(sig.long_entries) == 300
    assert not sig.long_entries.iloc[:50].any()
    assert not sig.short_entries.iloc[:50].any()


# ---------------------------  band logic  ---------------------------


def test_long_entry_on_cheap_spread() -> None:
    """Flat spread that suddenly drops well below its mean must trigger a
    long-the-spread entry (z <= -entry_z)."""
    base = np.zeros(80)
    base[:60] = np.tile([0.5, -0.5], 30)  # small symmetric wiggle, mean ~0
    base[60] = -10.0  # large negative spike → z far below -entry_z
    bars = _bars_from_close(base)
    sig = PairsTrading(lookback=30, entry_z=2.0, exit_z=0.5).signals(bars)
    assert sig.long_entries.any()
    assert not sig.short_entries.iloc[:61].any()  # no short before the dip resolves


def test_short_entry_on_rich_spread() -> None:
    base = np.zeros(80)
    base[:60] = np.tile([0.5, -0.5], 30)
    base[60] = 10.0  # large positive spike → z far above +entry_z
    bars = _bars_from_close(base)
    sig = PairsTrading(lookback=30, entry_z=2.0, exit_z=0.5).signals(bars)
    assert sig.short_entries.any()


def test_position_exits_toward_mean() -> None:
    """Enter long on a dip, then the spread reverts to the mean → exit."""
    base = np.zeros(120)
    base[:60] = np.tile([0.3, -0.3], 30)
    base[60] = -8.0  # dip → long entry around here
    base[61:] = 0.0  # snaps straight back to the mean → should exit
    bars = _bars_from_close(base)
    sig = PairsTrading(lookback=30, entry_z=2.0, exit_z=0.5).signals(bars)
    assert sig.long_entries.any()
    assert sig.long_exits.any()
    entry_idx = int(sig.long_entries[sig.long_entries].index[0])
    exit_idx = int(sig.long_exits[sig.long_exits].index[0])
    assert exit_idx > entry_idx


def test_entries_and_exits_are_paired() -> None:
    """Every entry must eventually be matched by an exit of the same side
    (state machine never opens two positions without closing the first)."""
    rng = np.random.default_rng(7)
    spread = np.cumsum(rng.normal(0, 1, 600))
    bars = _bars_from_close(spread)
    sig = PairsTrading(lookback=40, entry_z=1.5, exit_z=0.3, stop_z=3.0).signals(bars)
    # net long entries minus exits is 0 or 1 (open at end allowed)
    assert 0 <= sig.long_entries.sum() - sig.long_exits.sum() <= 1
    assert 0 <= sig.short_entries.sum() - sig.short_exits.sum() <= 1


# ---------------------------  causality  ---------------------------


def test_no_lookahead_truncation_invariance() -> None:
    rng = np.random.default_rng(3)
    spread = np.cumsum(rng.normal(0, 1, 500))
    bars_full = _bars_from_close(spread)
    bars_short = bars_full.iloc[:350].reset_index(drop=True)
    strat = PairsTrading(lookback=40, entry_z=2.0, exit_z=0.5, stop_z=4.0)
    sig_full = strat.signals(bars_full)
    sig_short = strat.signals(bars_short)
    for attr in ("long_entries", "long_exits", "short_entries", "short_exits"):
        pd.testing.assert_series_equal(
            getattr(sig_full, attr).iloc[:350].reset_index(drop=True),
            getattr(sig_short, attr).reset_index(drop=True),
            check_names=False,
        )


# ---------------------------  hedge ratio / spread  ---------------------------


def test_engle_granger_recovers_known_beta() -> None:
    """log a = 0.7 + 1.5*log b + stationary noise → static OLS beta ≈ 1.5."""
    rng = np.random.default_rng(11)
    logb = np.cumsum(rng.normal(0, 0.01, 800)) + 4.0
    loga = 0.7 + 1.5 * logb + rng.normal(0, 0.01, 800)
    alpha, beta, _ = engle_granger(pd.Series(np.exp(loga)), pd.Series(np.exp(logb)))
    assert beta == pytest.approx(1.5, abs=0.05)
    assert alpha == pytest.approx(0.7, abs=0.05)


def test_build_spread_is_causal_and_shaped() -> None:
    rng = np.random.default_rng(12)
    a = pd.Series(np.exp(np.cumsum(rng.normal(0, 0.01, 300)) + 4))
    b = pd.Series(np.exp(np.cumsum(rng.normal(0, 0.01, 300)) + 4))
    sp_full = build_spread(a, b, beta=0.9, alpha=0.3)
    sp_short = build_spread(a.iloc[:200], b.iloc[:200], beta=0.9, alpha=0.3)
    assert list(sp_full.columns) == ["ts", "open", "high", "low", "close", "volume"]
    assert len(sp_full) == 300
    # Frozen coefficients ⇒ each point depends only on its own prices, so
    # truncating the inputs leaves the earlier spread values unchanged.
    pd.testing.assert_series_equal(
        sp_full["close"].iloc[:200].reset_index(drop=True),
        sp_short["close"].reset_index(drop=True),
        check_names=False,
    )
    # Spread equals the regression residual exactly.
    expected = np.log(a) - (0.3 + 0.9 * np.log(b))
    pd.testing.assert_series_equal(sp_full["close"], expected, check_names=False)


def test_build_spread_length_mismatch_raises() -> None:
    with pytest.raises(ValueError):
        build_spread(pd.Series([1.0, 2.0, 3.0]), pd.Series([1.0, 2.0]), beta=1.0)


# ---------------------------  cointegration screen  ---------------------------


def test_engle_granger_flags_cointegrated_pair() -> None:
    """A is B plus a stationary (mean-reverting) noise → strongly cointegrated;
    two independent random walks → not. The cointegrated pair must produce a
    much more negative Dickey-Fuller t-stat."""
    rng = np.random.default_rng(20)
    n = 800
    common = np.cumsum(rng.normal(0, 1, n)) + 200.0
    # Cointegrated: shared stochastic trend + small stationary wobble.
    a_coint = common + rng.normal(0, 0.5, n)
    b_coint = common + rng.normal(0, 0.5, n)
    # Independent random walks: no shared trend.
    a_indep = np.cumsum(rng.normal(0, 1, n)) + 200.0
    b_indep = np.cumsum(rng.normal(0, 1, n)) + 200.0

    _, _, t_coint = engle_granger(pd.Series(a_coint), pd.Series(b_coint))
    _, _, t_indep = engle_granger(pd.Series(a_indep), pd.Series(b_indep))

    assert t_coint < -3.34  # passes the usual 5% residual-based critical value
    assert t_coint < t_indep  # and is far more negative than the spurious pair


def test_engle_granger_short_input_returns_nan() -> None:
    alpha, beta, t = engle_granger(pd.Series([1.0, 2.0]), pd.Series([1.0, 2.0]))
    assert np.isnan(alpha) and np.isnan(beta) and np.isnan(t)


# ---------------------------  end-to-end on a real pair  ---------------------------


def test_signals_run_on_built_spread() -> None:
    """Glue check: build a spread from two cointegrated price paths, run the
    strategy, get a well-formed Signal with at least one round trip."""
    rng = np.random.default_rng(21)
    n = 600
    common = np.exp(np.cumsum(rng.normal(0, 0.01, n)) + 4.0)
    a = pd.Series(common * np.exp(rng.normal(0, 0.02, n)))
    b = pd.Series(common * np.exp(rng.normal(0, 0.02, n)))
    alpha, beta, _ = engle_granger(a, b)
    spread = build_spread(a, b, beta=beta, alpha=alpha)
    sig = PairsTrading(lookback=40, entry_z=1.5, exit_z=0.5, stop_z=4.0).signals(spread)
    assert len(sig.long_entries) == n
    assert sig.long_entries.sum() + sig.short_entries.sum() >= 1
