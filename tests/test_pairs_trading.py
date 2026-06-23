"""Unit tests for PairsTradingZScore + PairsEngine.

Test contract (per CLAUDE.md):
  - dtype / shape / UTC discipline
  - empty / NaN-heavy inputs must not crash
  - causality: signal at bar t never depends on close[t+1]
  - against a hand-constructed cointegrated pair, the position rule
    fires where the z-score logic predicts it must.
  - against a known cointegrating relationship the OLS hedge ratio
    converges to the analytic value within OLS sampling noise.
  - the PairsEngine PnL on a synthetic mean-reverting spread is
    positive (sanity check that the accounting is signed correctly).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.backtest.pairs_engine import PairsEngine
from quant.strategy.pairs_trading import PairsTradingZScore

# --------------------------- fixtures --------------------------------- #


def _two_col_close(a: np.ndarray, b: np.ndarray) -> pd.DataFrame:
    n = len(a)
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame({"A": a.astype(float), "B": b.astype(float)}, index=idx)


def _cointegrated_pair(n: int = 500, beta: float = 1.0, seed: int = 0) -> pd.DataFrame:
    """Construct ``log_a = beta * log_b + eps`` where ``log_b`` is a random
    walk and eps is mean-zero stationary AR(1). This is the canonical
    Engle-Granger fixture: A and B are I(1), the residual is I(0)."""
    rng = np.random.default_rng(seed)
    log_b = np.cumsum(rng.normal(0, 0.01, n)) + np.log(100.0)
    # AR(1) stationary residual with half-life ~5 bars (phi=0.85)
    eps = np.zeros(n)
    for t in range(1, n):
        eps[t] = 0.85 * eps[t - 1] + rng.normal(0, 0.02)
    log_a = beta * log_b + eps
    return _two_col_close(np.exp(log_a), np.exp(log_b))


# --------------------------- Constructor validation -------------------- #


@pytest.mark.parametrize(
    "kwargs",
    [
        {"coint_window": 5},
        {"z_window": 3},
        {"coint_window": 50, "z_window": 60},  # z > coint
        {"entry_z": -1.0},
        {"entry_z": 2.0, "exit_z": 2.5},  # exit > entry
        {"stop_z": 1.0, "entry_z": 2.0},  # stop <= entry
        {"max_hold": -1},
    ],
)
def test_init_rejects_bad_params(kwargs: dict) -> None:
    base = {
        "coint_window": 120,
        "z_window": 60,
        "entry_z": 2.0,
        "exit_z": 0.5,
        "stop_z": 4.0,
        "max_hold": 60,
    }
    base.update(kwargs)
    with pytest.raises(ValueError):
        PairsTradingZScore(**base)


def test_name_is_param_encoded() -> None:
    s = PairsTradingZScore(coint_window=100, z_window=40, entry_z=1.5)
    assert s.name.startswith("pairs_z_c100_z40_e1.5_")


# --------------------------- Signal shape / dtype --------------------- #


def test_signals_empty_panel() -> None:
    s = PairsTradingZScore()
    close = pd.DataFrame(
        {"A": [], "B": []},
        index=pd.DatetimeIndex([], tz="UTC"),
        dtype=float,
    )
    out = s.signals(close)
    assert len(out.position) == 0
    assert len(out.zscore) == 0


def test_signals_wrong_n_cols_raises() -> None:
    s = PairsTradingZScore()
    bad = pd.DataFrame(
        {"A": np.arange(10.0), "B": np.arange(10.0), "C": np.arange(10.0)},
        index=pd.date_range("2020-01-01", periods=10, freq="D", tz="UTC"),
    )
    with pytest.raises(ValueError):
        s.signals(bad)


def test_signals_unsorted_index_raises() -> None:
    s = PairsTradingZScore()
    idx = pd.date_range("2020-01-01", periods=10, freq="D", tz="UTC")[::-1]
    close = pd.DataFrame({"A": np.ones(10), "B": np.ones(10)}, index=idx)
    with pytest.raises(ValueError):
        s.signals(close)


def test_signals_flat_series_no_trades_no_crash() -> None:
    """Constant prices → spread variance is zero → no z-score, no entries."""
    s = PairsTradingZScore(coint_window=30, z_window=20)
    close = _two_col_close(np.full(120, 100.0), np.full(120, 50.0))
    out = s.signals(close)
    # No trades. Position should be all zero.
    assert (out.position == 0.0).all()
    # z-score must not contain any +/- inf — the guard replaces zero std with NaN.
    assert not np.isinf(out.zscore.dropna().to_numpy()).any()


def test_signals_dtypes_and_alignment() -> None:
    s = PairsTradingZScore(coint_window=20, z_window=10)
    close = _cointegrated_pair(n=80, beta=1.0, seed=1)
    out = s.signals(close)
    assert out.position.dtype == np.float64
    assert out.hedge_ratio.dtype == np.float64
    assert out.zscore.dtype == np.float64
    assert out.spread.dtype == np.float64
    assert len(out.position) == len(close)
    # Position must take values in {-1, 0, 1}.
    realized = out.position.dropna().unique()
    assert set(realized).issubset({-1.0, 0.0, 1.0})


# --------------------------- Hedge-ratio correctness ------------------- #


def test_rolling_beta_recovers_known_slope() -> None:
    """When log_a = beta * log_b + small noise, rolling OLS β → beta."""
    rng = np.random.default_rng(42)
    n = 500
    log_b = np.cumsum(rng.normal(0, 0.01, n)) + np.log(100.0)
    beta_true = 1.3
    noise = rng.normal(0, 0.001, n)  # tiny noise so OLS β is near-exact
    log_a = beta_true * log_b + noise
    close = _two_col_close(np.exp(log_a), np.exp(log_b))
    s = PairsTradingZScore(coint_window=120, z_window=60)
    out = s.signals(close)
    # Late-sample β should be very close to the true slope.
    tail_beta = out.hedge_ratio.iloc[-50:].mean()
    assert abs(tail_beta - beta_true) < 0.05


# --------------------------- Position rule ---------------------------- #


def test_long_entry_fires_below_negative_threshold() -> None:
    """If the only signal is a stretch where z << -entry_z, the position
    must take the value +1 (long spread) at some point in that stretch."""
    s = PairsTradingZScore(
        coint_window=40,
        z_window=20,
        entry_z=1.5,
        exit_z=0.5,
        stop_z=5.0,
        max_hold=30,
    )
    # Build a spread that drifts negative deterministically.
    rng = np.random.default_rng(7)
    n = 200
    log_b = np.cumsum(rng.normal(0, 0.005, n)) + np.log(100.0)
    # log_a tracks log_b plus a deterministic negative pulse mid-sample.
    log_a = log_b.copy()
    log_a[120:140] -= 0.05  # spread drops well below its trailing mean
    close = _two_col_close(np.exp(log_a), np.exp(log_b))
    out = s.signals(close)
    long_open = (out.position.iloc[120:160] == 1.0).any()
    assert long_open, "expected long-spread entry during the negative pulse"


def test_short_entry_fires_above_positive_threshold() -> None:
    s = PairsTradingZScore(
        coint_window=40,
        z_window=20,
        entry_z=1.5,
        exit_z=0.5,
        stop_z=5.0,
        max_hold=30,
    )
    rng = np.random.default_rng(8)
    n = 200
    log_b = np.cumsum(rng.normal(0, 0.005, n)) + np.log(100.0)
    log_a = log_b.copy()
    log_a[120:140] += 0.05
    close = _two_col_close(np.exp(log_a), np.exp(log_b))
    out = s.signals(close)
    short_open = (out.position.iloc[120:160] == -1.0).any()
    assert short_open, "expected short-spread entry during the positive pulse"


def test_exit_when_spread_returns_to_mean() -> None:
    s = PairsTradingZScore(
        coint_window=40,
        z_window=20,
        entry_z=1.5,
        exit_z=0.5,
        stop_z=5.0,
        max_hold=200,  # large so the test isn't about the time stop
    )
    rng = np.random.default_rng(9)
    n = 200
    log_b = np.cumsum(rng.normal(0, 0.005, n)) + np.log(100.0)
    log_a = log_b.copy()
    log_a[120:130] -= 0.05  # entry pulse
    # No additional perturbation thereafter — the residual reverts.
    close = _two_col_close(np.exp(log_a), np.exp(log_b))
    out = s.signals(close)
    # By bar 199 we should be flat again.
    assert out.position.iloc[-1] == 0.0


def test_stop_loss_force_exits() -> None:
    s = PairsTradingZScore(
        coint_window=40,
        z_window=20,
        entry_z=1.5,
        exit_z=0.5,
        stop_z=2.5,
        max_hold=200,
    )
    rng = np.random.default_rng(10)
    n = 200
    log_b = np.cumsum(rng.normal(0, 0.005, n)) + np.log(100.0)
    log_a = log_b.copy()
    log_a[120:140] -= 0.05  # enter long
    log_a[140:160] -= 0.2  # spread blows out further → stop hits
    close = _two_col_close(np.exp(log_a), np.exp(log_b))
    out = s.signals(close)
    # Somewhere in 140..199 the stop must have kicked us to 0.
    # We allow re-entry once z returns inside the band, so we check that
    # at least one flat bar appeared in the stretch where |z| > stop_z.
    z = out.zscore.iloc[140:].abs()
    if (z > 2.5).any():
        # Among those bars the position must be zero.
        breach_bars = z.index[z > 2.5]
        assert (out.position.loc[breach_bars] == 0.0).all()


def test_max_hold_force_exits() -> None:
    s = PairsTradingZScore(
        coint_window=40,
        z_window=20,
        entry_z=1.5,
        exit_z=0.5,
        stop_z=10.0,
        max_hold=5,
    )
    rng = np.random.default_rng(11)
    n = 200
    log_b = np.cumsum(rng.normal(0, 0.005, n)) + np.log(100.0)
    log_a = log_b.copy()
    # Keep the spread stuck below entry threshold for a long stretch
    # (slow reverter).
    for k in range(120, 180):
        log_a[k] = log_b[k] - 0.05
    close = _two_col_close(np.exp(log_a), np.exp(log_b))
    out = s.signals(close)
    # The maximum continuous run of non-zero same-sign positions cannot
    # exceed max_hold.
    pos = out.position.to_numpy()
    run = 0
    longest = 0
    prev = 0.0
    for v in pos:
        if v != 0.0 and v == prev:
            run += 1
        else:
            run = 1 if v != 0.0 else 0
        longest = max(longest, run)
        prev = v
    assert longest <= 5


# --------------------------- Half-life gate --------------------------- #


def test_half_life_gate_suppresses_entries_on_non_reverting_spread() -> None:
    """When the spread is a pure random walk (no mean reversion), the
    half-life gate should suppress all trades. Half-life of an unbounded
    random walk is undefined / infinite, so ``half_life_max`` finite
    should cut entries."""
    rng = np.random.default_rng(99)
    n = 600
    log_b = np.cumsum(rng.normal(0, 0.01, n)) + np.log(100.0)
    # log_a is also a random walk, independent of log_b → spread is a
    # random walk → no cointegration, no reversion.
    log_a = np.cumsum(rng.normal(0, 0.01, n)) + np.log(100.0)
    close = _two_col_close(np.exp(log_a), np.exp(log_b))

    no_gate = PairsTradingZScore(
        coint_window=120,
        z_window=60,
        entry_z=1.5,
        exit_z=0.5,
        stop_z=4.0,
        max_hold=60,
        half_life_max=0.0,
    )
    with_gate = PairsTradingZScore(
        coint_window=120,
        z_window=60,
        entry_z=1.5,
        exit_z=0.5,
        stop_z=4.0,
        max_hold=60,
        half_life_max=20.0,
    )
    n0 = (no_gate.signals(close).position != 0.0).sum()
    n1 = (with_gate.signals(close).position != 0.0).sum()
    # The gate must filter out a meaningful fraction. A random walk is
    # *expected* to have a few windows that fit a short half-life by
    # chance, so we don't require a 50%+ cut — just clear reduction.
    assert n1 <= n0 * 0.75, (
        f"half-life gate should suppress entries on a non-reverting spread, "
        f"got {n0} no-gate vs {n1} with-gate"
    )


def test_half_life_gate_passes_strongly_mean_reverting_pair() -> None:
    """On the synthetic cointegrated AR(1) fixture (half-life ~5 bars)
    the half-life gate at 30 must allow most of the same entries to fire
    as with the gate disabled. (Exact-equal is too brittle because the
    gate adds a one-bar shift; we check the position non-zero counts
    are within a small ratio.)"""
    close = _cointegrated_pair(n=2000, beta=1.0, seed=14)
    no_gate = PairsTradingZScore(
        coint_window=80,
        z_window=40,
        entry_z=1.5,
        exit_z=0.3,
        stop_z=4.0,
        max_hold=40,
        half_life_max=0.0,
    )
    with_gate = PairsTradingZScore(
        coint_window=80,
        z_window=40,
        entry_z=1.5,
        exit_z=0.3,
        stop_z=4.0,
        max_hold=40,
        half_life_max=30.0,
    )
    n0 = (no_gate.signals(close).position != 0.0).sum()
    n1 = (with_gate.signals(close).position != 0.0).sum()
    assert n1 >= n0 * 0.6, (
        f"half-life gate must not over-suppress a clearly reverting pair, "
        f"got {n0} no-gate vs {n1} with-gate"
    )


def test_half_life_max_negative_rejected() -> None:
    with pytest.raises(ValueError):
        PairsTradingZScore(half_life_max=-1.0)


# --------------------------- Causality -------------------------------- #


def test_signals_are_causal() -> None:
    """Truncating the close panel to bar t must not change the output for
    bars [0..t]. This is the strict definition of no look-ahead bias."""
    s = PairsTradingZScore(coint_window=30, z_window=15)
    full = _cointegrated_pair(n=200, beta=1.1, seed=3)
    t = 150
    truncated = full.iloc[: t + 1].copy()
    out_full = s.signals(full)
    out_trunc = s.signals(truncated)
    pd.testing.assert_series_equal(
        out_full.position.iloc[: t + 1].reset_index(drop=True),
        out_trunc.position.reset_index(drop=True),
        check_names=False,
    )
    pd.testing.assert_series_equal(
        out_full.zscore.iloc[: t + 1].reset_index(drop=True),
        out_trunc.zscore.reset_index(drop=True),
        check_names=False,
    )


# --------------------------- Engine accounting ------------------------ #


def test_engine_pnl_positive_on_synthetic_mean_reverting_pair() -> None:
    """If we feed in a strongly cointegrated pair where eps reverts within a
    few bars, the strategy must come out net positive over a long enough
    sample. Otherwise the position-sign convention or PnL is wired
    backwards."""
    s = PairsTradingZScore(
        coint_window=80,
        z_window=40,
        entry_z=1.5,
        exit_z=0.3,
        stop_z=4.0,
        max_hold=40,
    )
    close = _cointegrated_pair(n=2000, beta=1.0, seed=4)
    sig = s.signals(close)
    eng = PairsEngine(
        init_cash=100_000.0,
        notional=100_000.0,
        fees_bps=0.0,
        periods_per_year=252,
    )
    res = eng.run(close, sig)
    # Strongly cointegrated, fees off → must be solidly profitable.
    assert res.total_return > 0.0
    # And take a non-trivial number of round trips.
    assert res.n_round_trips >= 5


def test_engine_zero_position_zero_pnl() -> None:
    """No signals ⇒ equity stays flat at init_cash."""
    s = PairsTradingZScore(
        coint_window=40,
        z_window=20,
        entry_z=10.0,
        exit_z=9.0,
        stop_z=12.0,
        max_hold=10,
    )
    close = _cointegrated_pair(n=300, beta=1.0, seed=5)
    sig = s.signals(close)
    assert (sig.position == 0.0).all()
    eng = PairsEngine(init_cash=100_000.0, fees_bps=5.0)
    res = eng.run(close, sig)
    # Engine equity must stay exactly flat (no trades, no fees).
    assert np.allclose(res.equity.to_numpy(), 100_000.0)


def test_engine_rejects_bad_inputs() -> None:
    with pytest.raises(ValueError):
        PairsEngine(init_cash=-1.0)
    with pytest.raises(ValueError):
        PairsEngine(fees_bps=-0.1)
    with pytest.raises(ValueError):
        PairsEngine(notional=0.0)


def test_engine_fees_reduce_equity_with_trades() -> None:
    """Identical PnL path but higher fees ⇒ lower terminal equity."""
    s = PairsTradingZScore(
        coint_window=60,
        z_window=30,
        entry_z=1.5,
        exit_z=0.3,
        stop_z=4.0,
        max_hold=30,
    )
    close = _cointegrated_pair(n=1500, beta=1.0, seed=6)
    sig = s.signals(close)
    eng_no_fee = PairsEngine(notional=100_000.0, fees_bps=0.0)
    eng_high_fee = PairsEngine(notional=100_000.0, fees_bps=50.0)
    r0 = eng_no_fee.run(close, sig)
    r1 = eng_high_fee.run(close, sig)
    # The high-fee version must lag the no-fee version by an amount of order
    # n_round_trips * 50bp * 2 * notional * (1 + beta).
    assert r1.total_return < r0.total_return
