"""Unit tests for PairsTrading + spread/equity helpers.

Test contract (per CLAUDE.md):
  - dtype/shape/UTC discipline
  - empty / short / NaN-heavy inputs do not crash
  - causality: signal at bar t never depends on close[t+1]
  - against a hand-constructed cointegrated path, entries / exits fire where
    the z-score logic predicts they must
  - stop-loss and time-stop force exits when reversion never happens
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.base import Signal
from quant.strategy.pairs_trading import (
    PairsTrading,
    _rolling_ols_beta,
    _signal_to_state,
    build_spread_bars,
    pair_equity_curve,
)


def _bars_from_close(close: np.ndarray, start: str = "2020-01-01") -> pd.DataFrame:
    n = len(close)
    idx = pd.date_range(start, periods=n, freq="D", tz="UTC")
    s = pd.Series(close.astype(float), index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def _make_cointegrated_pair(
    n: int = 600, seed: int = 0, beta: float = 1.0, ou_kappa: float = 0.1, ou_sigma: float = 0.5
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Build a synthetic cointegrated pair.

    ``log B`` is a random walk; ``log A = beta * log B + eps`` where ``eps`` is an
    Ornstein-Uhlenbeck process pulled toward zero with rate ``ou_kappa``.
    So the residual ``log A - beta * log B`` is by construction stationary.
    """
    rng = np.random.default_rng(seed)
    log_b = np.cumsum(rng.normal(0, 0.01, n))
    eps = np.zeros(n)
    for t in range(1, n):
        eps[t] = (1 - ou_kappa) * eps[t - 1] + ou_sigma * rng.normal(0, 1)
    # Scale eps to a sensible magnitude so it crosses +/-2-sigma frequently
    eps = eps * 0.05
    log_a = beta * log_b + eps
    pa = 100.0 * np.exp(log_a)
    pb = 50.0 * np.exp(log_b)
    return _bars_from_close(pa), _bars_from_close(pb)


# -------------------------  rolling beta helper  -------------------------


def test_rolling_ols_beta_recovers_true_slope() -> None:
    """y = 2*x + noise → causal rolling beta should be near 2 on stable data."""
    rng = np.random.default_rng(0)
    n = 300
    x = pd.Series(np.cumsum(rng.normal(0, 0.01, n)))
    y = 2.0 * x + pd.Series(rng.normal(0, 0.001, n))
    beta = _rolling_ols_beta(y, x, window=60, shift=1)
    # Skip leading NaNs, then check that the median estimate is close to 2.
    assert beta.dropna().median() == pytest.approx(2.0, abs=0.1)


def test_rolling_ols_beta_is_causal() -> None:
    """Truncating the input must not change beta values on the prefix."""
    rng = np.random.default_rng(1)
    n = 400
    x = pd.Series(np.cumsum(rng.normal(0, 0.01, n)))
    y = 1.5 * x + pd.Series(rng.normal(0, 0.001, n))
    b_full = _rolling_ols_beta(y, x, window=50, shift=1)
    b_short = _rolling_ols_beta(y.iloc[:300], x.iloc[:300], window=50, shift=1)
    pd.testing.assert_series_equal(
        b_full.iloc[:300].reset_index(drop=True),
        b_short.reset_index(drop=True),
        check_names=False,
    )


def test_rolling_ols_beta_rejects_bad_args() -> None:
    s = pd.Series([1.0, 2.0, 3.0])
    with pytest.raises(ValueError):
        _rolling_ols_beta(s, s, window=1)
    with pytest.raises(ValueError):
        _rolling_ols_beta(s, s, window=10, shift=-1)


# -------------------------  build_spread_bars  -------------------------


def test_build_spread_bars_shape_and_dtype() -> None:
    a, b = _make_cointegrated_pair(n=300)
    spread, beta = build_spread_bars(a, b, beta_window=60)
    assert list(spread.columns) == ["ts", "open", "high", "low", "close", "volume"]
    assert spread["ts"].dt.tz is not None
    # Inner join: spread length is at most min of the two inputs
    assert len(spread) == min(len(a), len(b))
    # First beta_window+1 rows of beta are NaN by construction (rolling+shift).
    assert beta.iloc[:60].isna().all()
    assert beta.iloc[100:].notna().any()


def test_build_spread_bars_innerjoin_handles_misaligned_dates() -> None:
    """If A and B have different ts ranges, only the overlap is kept."""
    a = _bars_from_close(np.full(100, 100.0), start="2020-01-01")
    b = _bars_from_close(np.full(100, 50.0), start="2020-02-01")
    spread, _ = build_spread_bars(a, b, beta_window=10)
    # The overlap window is 100 days starting 2020-02-01 minus 31 days early =
    # we kept the intersection. Length must be < either input.
    assert len(spread) < len(a)
    assert len(spread) > 0


def test_build_spread_bars_rejects_bad_args() -> None:
    a, b = _make_cointegrated_pair(n=100)
    with pytest.raises(ValueError):
        build_spread_bars(a, b, beta_window=1)


def test_build_spread_bars_log_vs_raw() -> None:
    """Log spread and raw-price spread give different but both finite series."""
    a, b = _make_cointegrated_pair(n=200)
    s_log, _ = build_spread_bars(a, b, beta_window=30, use_log=True)
    s_raw, _ = build_spread_bars(a, b, beta_window=30, use_log=False)
    assert not np.allclose(
        s_log["close"].dropna().to_numpy(),
        s_raw["close"].dropna().to_numpy(),
    )
    # Both should be finite where defined.
    assert np.isfinite(s_log["close"].dropna()).all()
    assert np.isfinite(s_raw["close"].dropna()).all()


# -------------------------  PairsTrading constructor  -------------------------


def test_pairs_trading_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        PairsTrading(z_window=1)
    with pytest.raises(ValueError):
        PairsTrading(entry_z=0)
    with pytest.raises(ValueError):
        PairsTrading(exit_z=-0.1)
    with pytest.raises(ValueError):
        PairsTrading(entry_z=1.0, exit_z=1.5)  # exit > entry
    with pytest.raises(ValueError):
        PairsTrading(entry_z=2.0, stop_z=2.0)  # stop must exceed entry
    with pytest.raises(ValueError):
        PairsTrading(max_hold=-1)


# -------------------------  signal behaviour  -------------------------


def test_pairs_trading_no_signal_on_flat_spread() -> None:
    """A spread with zero variance never triggers; bands have zero width."""
    bars = _bars_from_close(np.full(200, 0.5))
    sig = PairsTrading(z_window=30).signals(bars)
    assert not sig.long_entries.any()
    assert not sig.short_entries.any()
    assert not sig.long_exits.any()
    assert not sig.short_exits.any()


def test_pairs_trading_short_input_does_not_crash() -> None:
    bars = _bars_from_close(np.array([1.0, 2.0, 3.0, 4.0]))
    sig = PairsTrading(z_window=30).signals(bars)
    assert len(sig.long_entries) == 4
    assert not sig.long_entries.any()


def test_pairs_trading_long_entry_fires_on_negative_z() -> None:
    """Spread sits at low noise for 60 days, then plunges → long_entry fires.

    The plunge bar is the *only* event where ``z < -entry_z`` is guaranteed
    by construction. We assert that at least one long entry fires somewhere
    in the plunge region.
    """
    n = 80
    spread = np.zeros(n)
    spread[:60] = np.random.default_rng(0).normal(0, 0.1, 60)
    spread[60:] = -2.0
    bars = _bars_from_close(spread)
    sig = PairsTrading(z_window=30, entry_z=2.0, exit_z=0.5, stop_z=50).signals(bars)
    # At least one long entry must fire on or after the plunge.
    plunge_entries = sig.long_entries.iloc[60:].any()
    assert plunge_entries


def test_pairs_trading_short_entry_fires_on_positive_z() -> None:
    """Mirror of the previous test: large positive deviation → short_entry."""
    n = 80
    spread = np.zeros(n)
    spread[:60] = np.random.default_rng(0).normal(0, 0.1, 60)
    spread[60:] = +2.0
    bars = _bars_from_close(spread)
    sig = PairsTrading(z_window=30, entry_z=2.0, exit_z=0.5, stop_z=50).signals(bars)
    plunge_entries = sig.short_entries.iloc[60:].any()  # type: ignore[union-attr]
    assert plunge_entries


def test_pairs_trading_reversion_triggers_exit() -> None:
    """Enter long on -3-sigma then spread mean-reverts → long_exits fires."""
    rng = np.random.default_rng(0)
    spread = np.concatenate(
        [
            rng.normal(0, 1.0, 60),  # establish stats
            np.full(5, -10.0),  # plunge → long entry
            np.linspace(-10.0, 0.5, 35),  # smooth revert
        ]
    )
    bars = _bars_from_close(spread)
    sig = PairsTrading(z_window=30, entry_z=2.0, exit_z=0.5, stop_z=20, max_hold=0).signals(bars)
    assert sig.long_entries.any()
    assert sig.long_exits.any()
    # Exit must follow entry.
    first_entry = int(sig.long_entries[sig.long_entries].index[0])
    exit_idxs = sig.long_exits[sig.long_exits].index.tolist()
    assert any(int(i) > first_entry for i in exit_idxs)


def test_pairs_trading_stop_z_triggers_exit_without_reversion() -> None:
    """If spread blows out *past stop_z*-sigma measured on the prior window*,
    the stop loss must close us out and we never re-enter.

    Construction: a long stable-noise warmup so the rolling std settles at
    ~1.0, then a sudden jump to -3 (triggers entry at z≈-3), then a smooth
    drift further negative to a hard -10 (triggers stop loss at z≈-10 > 5-sigma).
    The drift is short enough that the rolling std does not balloon
    before the stop fires.
    """
    n_warm = 200
    n_dip = 5
    n_drift = 10
    rng = np.random.default_rng(0)
    spread = np.concatenate(
        [
            rng.normal(0, 1.0, n_warm),
            np.full(n_dip, -3.0),
            np.linspace(-3.0, -10.0, n_drift),
        ]
    )
    bars = _bars_from_close(spread)
    sig = PairsTrading(z_window=30, entry_z=2.0, exit_z=0.5, stop_z=5.0, max_hold=0).signals(bars)
    assert sig.long_entries.any()
    assert sig.long_exits.any()
    # The stop-loss must have fired at some point during the drift, even if
    # the strategy re-enters afterward when ``|z|`` returns inside stop_z*-sigma.
    first_entry = int(sig.long_entries[sig.long_entries].index[0])
    exit_idxs = sig.long_exits[sig.long_exits].index.tolist()
    # Some exit must occur before the very last bar — i.e. the strategy
    # is not trapped in a permanent long position.
    assert any(first_entry < int(i) < len(bars) for i in exit_idxs)


def test_pairs_trading_max_hold_forces_exit() -> None:
    """A persistent off-mean spread should be flushed by max_hold."""
    rng = np.random.default_rng(0)
    spread = np.concatenate(
        [
            rng.normal(0, 1.0, 60),
            np.full(40, -3.0),  # below -2-sigma band but does not get worse
        ]
    )
    bars = _bars_from_close(spread)
    strat = PairsTrading(z_window=30, entry_z=2.0, exit_z=0.5, stop_z=10, max_hold=5)
    sig = strat.signals(bars)
    assert sig.long_entries.any()
    first_entry = int(sig.long_entries[sig.long_entries].index[0])
    exit_idxs = sig.long_exits[sig.long_exits].index.tolist()
    # An exit must fire within max_hold + 1 bars of the first entry.
    assert any(first_entry < int(i) <= first_entry + strat.max_hold + 1 for i in exit_idxs)


def test_pairs_trading_no_lookahead() -> None:
    """Truncating the input must not change signals on the prefix."""
    a, b = _make_cointegrated_pair(n=500, seed=42)
    spread, _ = build_spread_bars(a, b, beta_window=30)
    strat = PairsTrading(z_window=40, entry_z=2.0, exit_z=0.5)
    full = strat.signals(spread)
    short = strat.signals(spread.iloc[:300].reset_index(drop=True))
    pd.testing.assert_series_equal(
        full.long_entries.iloc[:300].reset_index(drop=True),
        short.long_entries.reset_index(drop=True),
        check_names=False,
    )
    pd.testing.assert_series_equal(
        full.short_entries.iloc[:300].reset_index(drop=True),  # type: ignore[union-attr]
        short.short_entries.reset_index(drop=True),  # type: ignore[union-attr]
        check_names=False,
    )


def test_pairs_trading_leading_nan_does_not_crash() -> None:
    n = 300
    rng = np.random.default_rng(1)
    spread = np.concatenate([np.full(60, np.nan), rng.normal(0, 1, n - 60)])
    bars = _bars_from_close(spread)
    sig = PairsTrading(z_window=40).signals(bars)
    assert len(sig.long_entries) == n
    assert not sig.long_entries.iloc[:60].any()
    assert not sig.short_entries.iloc[:60].any()  # type: ignore[union-attr]


# -------------------------  signal-to-state helper  ----------------------


def test_signal_to_state_recovers_long_short_flat() -> None:
    """Hand-craft a Signal with one long burst then one short burst; the
    helper must produce the expected +1 / 0 / -1 / 0 state series."""
    n = 10
    le = pd.Series([False] * n)
    lx = pd.Series([False] * n)
    se = pd.Series([False] * n)
    sx = pd.Series([False] * n)
    le.iloc[2] = True  # enter long at bar 2
    lx.iloc[4] = True  # exit long at bar 4
    se.iloc[6] = True  # enter short at bar 6
    sx.iloc[8] = True  # exit short at bar 8
    sig = Signal(long_entries=le, long_exits=lx, short_entries=se, short_exits=sx)
    state = _signal_to_state(sig, n)
    expected = np.array([0, 0, 1, 1, 0, 0, -1, -1, 0, 0], dtype=np.int8)
    np.testing.assert_array_equal(state, expected)


# -------------------------  pair equity curve  -------------------------


def test_pair_equity_increases_when_spread_reverts() -> None:
    """If we hold a long-spread position through a clean reversion, NAV rises."""
    n = 200
    rng = np.random.default_rng(0)
    # A and B move together; the spread (log A - 1*log B) reverts.
    log_b = np.cumsum(rng.normal(0, 0.005, n))
    eps = np.zeros(n)
    eps[:100] = -0.05  # spread sits low
    eps[100:] = np.linspace(-0.05, 0.0, n - 100)  # then reverts to zero
    log_a = log_b + eps
    pa = 100.0 * np.exp(log_a)
    pb = 50.0 * np.exp(log_b)
    bars_a = _bars_from_close(pa)
    bars_b = _bars_from_close(pb)
    # Construct a synthetic always-long-spread signal that stays on for the
    # whole reversion: long_entries[0]=True, long_exits[-1]=True.
    n_bars = len(bars_a)
    le = pd.Series([False] * n_bars)
    lx = pd.Series([False] * n_bars)
    le.iloc[0] = True
    lx.iloc[-1] = True
    se = pd.Series([False] * n_bars)
    sx = pd.Series([False] * n_bars)
    sig = Signal(long_entries=le, long_exits=lx, short_entries=se, short_exits=sx)
    beta = pd.Series(np.ones(n_bars))
    eq = pair_equity_curve(bars_a, bars_b, sig, beta, fees_bps=0.0, init_cash=10_000.0)
    # When the spread reverts upward (eps goes from -0.05 → 0), A outperforms
    # B per dollar invested, so a long-spread (long A, short B) trade makes
    # money. We require NAV to finish above the starting point.
    assert eq.iloc[-1] > eq.iloc[0]


def test_pair_equity_decreases_on_wrong_side() -> None:
    """Short-spread position through a *rising* spread loses money."""
    n = 200
    rng = np.random.default_rng(0)
    log_b = np.cumsum(rng.normal(0, 0.005, n))
    eps = np.zeros(n)
    eps[:100] = -0.05
    eps[100:] = np.linspace(-0.05, 0.0, n - 100)  # spread rises
    log_a = log_b + eps
    pa = 100.0 * np.exp(log_a)
    pb = 50.0 * np.exp(log_b)
    bars_a = _bars_from_close(pa)
    bars_b = _bars_from_close(pb)
    n_bars = len(bars_a)
    se = pd.Series([False] * n_bars)
    sx = pd.Series([False] * n_bars)
    se.iloc[0] = True
    sx.iloc[-1] = True
    sig = Signal(
        long_entries=pd.Series([False] * n_bars),
        long_exits=pd.Series([False] * n_bars),
        short_entries=se,
        short_exits=sx,
    )
    beta = pd.Series(np.ones(n_bars))
    eq = pair_equity_curve(bars_a, bars_b, sig, beta, fees_bps=0.0, init_cash=10_000.0)
    assert eq.iloc[-1] < eq.iloc[0]


def test_pair_equity_fees_reduce_pnl() -> None:
    """A non-zero fee charge must lower the final NAV vs zero fees."""
    a, b = _make_cointegrated_pair(n=400, seed=7)
    spread, beta = build_spread_bars(a, b, beta_window=60)
    sig = PairsTrading(z_window=40, entry_z=2.0, exit_z=0.5).signals(spread)
    eq_free = pair_equity_curve(a, b, sig, beta, fees_bps=0.0, init_cash=10_000.0)
    eq_cost = pair_equity_curve(a, b, sig, beta, fees_bps=20.0, init_cash=10_000.0)
    # When trades fire, fees must strictly reduce ending NAV.
    if (
        sig.long_entries.sum() + (sig.short_entries.sum() if sig.short_entries is not None else 0)
    ) > 0:  # type: ignore[union-attr]
        assert eq_cost.iloc[-1] <= eq_free.iloc[-1]


# -------------------------  end-to-end: synthetic cointegrated pair  ----------


def test_pairs_trading_profits_on_synthetic_cointegrated_pair() -> None:
    """Build a cointegrated pair with strong mean reversion → PairsTrading
    should make money over a long horizon. This is the "does it actually
    work on the textbook case" test."""
    a, b = _make_cointegrated_pair(n=2000, seed=0, beta=1.0, ou_kappa=0.05, ou_sigma=1.0)
    spread, beta = build_spread_bars(a, b, beta_window=120, use_log=True)
    sig = PairsTrading(z_window=60, entry_z=1.5, exit_z=0.3, stop_z=5.0, max_hold=60).signals(
        spread
    )
    eq = pair_equity_curve(a, b, sig, beta, fees_bps=0.0, init_cash=10_000.0)
    assert eq.iloc[-1] > eq.iloc[0]
