"""Unit tests for the PairsTrade strategy.

Test contract (per CLAUDE.md):
  - dtype/shape discipline (signals returned aligned with input, no length drift)
  - constructor argument validation (gates entry_z < stop_z and exit_z < entry_z)
  - empty / NaN-heavy / short-history inputs do not crash
  - causality: signal at bar t does not change if we feed data past t
  - on a hand-constructed cointegrated pair, entries/exits fire where the
    z-score crossing logic predicts.

The strategy is documented in src/quant/strategy/pairs.py — these tests
are the executable form of its contract.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.pairs import PairsSignal, PairsTrade


def _cointegrated_pair(
    n: int = 500,
    hedge: float = 1.5,
    drift: float = 0.0,
    spread_vol: float = 1.0,
    seed: int = 0,
) -> tuple[pd.Series, pd.Series]:
    """Construct a synthetic cointegrated pair.

    ``b`` random-walks; ``a = hedge * b + OU-spread``. The spread is a
    mean-reverting Ornstein-Uhlenbeck process, so the true cointegration
    relationship is known and the spread z-score will cross ±2 cleanly.
    """
    rng = np.random.default_rng(seed)
    b = 100.0 + np.cumsum(rng.normal(drift, 1.0, n))
    # OU spread: x_{t+1} = (1-θ)x_t + sigma ε  with θ ~ 0.05 (slow mean revert)
    theta = 0.05
    sp = np.zeros(n)
    for t in range(1, n):
        sp[t] = (1 - theta) * sp[t - 1] + spread_vol * rng.normal()
    a = hedge * b + sp
    return pd.Series(a), pd.Series(b)


# ---------- Constructor / arg validation ----------


def test_pairs_constructor_defaults_are_sane() -> None:
    p = PairsTrade()
    assert p.hedge_lookback == 60
    assert p.z_lookback == 30
    assert p.entry_z == 2.0
    assert 0 <= p.exit_z < p.entry_z
    assert p.stop_z > p.entry_z
    assert p.name.startswith("pairs_")


@pytest.mark.parametrize(
    "kwargs",
    [
        {"hedge_lookback": 1},
        {"z_lookback": 1},
        {"entry_z": 0.0},
        {"entry_z": -1.0},
        {"exit_z": -0.1},
        {"exit_z": 2.0, "entry_z": 2.0},  # exit not strictly less than entry
        {"exit_z": 2.5, "entry_z": 2.0},
        {"stop_z": 2.0, "entry_z": 2.0},  # stop not strictly greater
        {"stop_z": 1.5, "entry_z": 2.0},
        {"rebalance_hedge": "weekly"},  # unrecognised mode
    ],
)
def test_pairs_rejects_bad_args(kwargs: dict[str, float | int | str]) -> None:
    with pytest.raises(ValueError):
        PairsTrade(**kwargs)  # type: ignore[arg-type]


def test_pairs_entry_snapshot_holds_hedge_constant_in_trade() -> None:
    """In ``rebalance_hedge='entry'`` mode, ``position_b`` should not
    move while ``position_a`` is constant — even though the underlying
    rolling hedge ratio drifts. Verify by checking that ``position_b``
    is piecewise-constant between entries."""
    n = 400
    a, b = _cointegrated_pair(n=n, seed=11)
    p_entry = PairsTrade(hedge_lookback=40, z_lookback=20, rebalance_hedge="entry")
    p_daily = PairsTrade(hedge_lookback=40, z_lookback=20, rebalance_hedge="daily")
    sig_entry = p_entry.signals(a, b)
    sig_daily = p_daily.signals(a, b)
    # position_a is identical between modes (only b changes)
    pd.testing.assert_series_equal(sig_entry.position_a, sig_daily.position_a, check_names=False)
    # Inside a single trade run (position_a constant), position_b under
    # "entry" mode must be constant; under "daily" it can drift.
    in_trade = sig_entry.position_a != 0
    if in_trade.any():
        # Find one in-trade run that lasts >= 3 bars
        runs: list[tuple[int, int]] = []
        start = None
        for i in range(n):
            if in_trade.iloc[i] and start is None:
                start = i
            elif not in_trade.iloc[i] and start is not None:
                runs.append((start, i))
                start = None
        if start is not None:
            runs.append((start, n))
        long_runs = [(s, e) for s, e in runs if e - s >= 5]
        if long_runs:
            s, e = long_runs[0]
            constants = sig_entry.position_b.iloc[s:e].unique()
            assert len(constants) == 1, (
                "entry-snapshot mode should hold position_b constant "
                f"during a trade, got {constants}"
            )


# ---------- Shape / dtype ----------


def test_pairs_signal_dataclass_fields() -> None:
    """PairsSignal contract: four pd.Series fields with matching length."""
    a, b = _cointegrated_pair(n=200, seed=1)
    sig = PairsTrade(hedge_lookback=30, z_lookback=20).signals(a, b)
    assert isinstance(sig, PairsSignal)
    for field in ("position_a", "position_b", "hedge_ratio", "z_score"):
        s = getattr(sig, field)
        assert isinstance(s, pd.Series), f"{field} should be pd.Series"
        assert len(s) == 200, f"{field} length mismatch"


def test_pairs_position_a_is_in_minus_one_zero_plus_one() -> None:
    a, b = _cointegrated_pair(n=300, seed=2)
    sig = PairsTrade(hedge_lookback=40, z_lookback=20).signals(a, b)
    vals = set(sig.position_a.dropna().unique())
    assert vals.issubset({-1.0, 0.0, 1.0}), f"unexpected position_a states: {vals}"


# ---------- Edge cases ----------


def test_pairs_length_mismatch_raises() -> None:
    with pytest.raises(ValueError):
        PairsTrade().signals(pd.Series([1.0, 2.0, 3.0]), pd.Series([1.0, 2.0]))


def test_pairs_short_input_no_signals() -> None:
    """Series shorter than the windows: state must be all zero (warmup region)."""
    a = pd.Series(np.arange(20, dtype=float) + 100.0)
    b = pd.Series(np.arange(20, dtype=float) + 50.0)
    sig = PairsTrade(hedge_lookback=60, z_lookback=30).signals(a, b)
    assert len(sig.position_a) == 20
    assert (sig.position_a == 0).all()
    # position_b is 0 because position_a is 0 (even though hedge is NaN throughout)
    assert (sig.position_b == 0).all()


def test_pairs_handles_leading_nan() -> None:
    """One leg starts later (asset not yet listed). Strategy must hold flat
    through the leading-NaN region and resume when both legs have data."""
    n = 400
    a, b = _cointegrated_pair(n=n, seed=3)
    a_arr = a.to_numpy(copy=True)
    a_arr[:80] = np.nan
    sig = PairsTrade(hedge_lookback=40, z_lookback=20).signals(pd.Series(a_arr), b)
    # No position can fire while one leg is NaN.
    assert (sig.position_a.iloc[:80] == 0).all()


def test_pairs_constant_b_gives_no_signals() -> None:
    """Var(b) == 0 → hedge ratio is NaN forever → no signals fire."""
    n = 200
    a = pd.Series(100.0 + np.linspace(0, 5, n))
    b = pd.Series(np.full(n, 50.0))  # constant
    sig = PairsTrade(hedge_lookback=30, z_lookback=15).signals(a, b)
    assert sig.hedge_ratio.dropna().empty
    assert (sig.position_a == 0).all()


# ---------- Math correctness ----------


def test_pairs_hedge_ratio_matches_rolling_ols() -> None:
    """Hedge ratio at bar t equals OLS slope on close_a regressed on close_b
    over the [t-W, t-1] window (β = Cov/Var). Verify against numpy."""
    n = 300
    a, b = _cointegrated_pair(n=n, hedge=1.5, seed=4)
    window = 40
    sig = PairsTrade(hedge_lookback=window, z_lookback=20).signals(a, b)

    # Pick a bar well past warmup
    t = 250
    a_win = a.iloc[t - window : t].to_numpy()
    b_win = b.iloc[t - window : t].to_numpy()
    expected = float(np.cov(a_win, b_win, ddof=1)[0, 1] / np.var(b_win, ddof=1))
    got = float(sig.hedge_ratio.iloc[t])
    assert got == pytest.approx(expected, rel=1e-9)


def test_pairs_zscore_matches_definition() -> None:
    """z[t] equals (spread[t] - mean(spread[t-W..t-1])) / std(spread[t-W..t-1])."""
    n = 300
    a, b = _cointegrated_pair(n=n, hedge=1.2, seed=5)
    win_hedge, win_z = 30, 20
    sig = PairsTrade(hedge_lookback=win_hedge, z_lookback=win_z).signals(a, b)

    # Pull the implementation's spread = a - hedge * b
    hedge = sig.hedge_ratio
    spread = a.reset_index(drop=True) - hedge * b.reset_index(drop=True)

    t = 250
    win = spread.iloc[t - win_z : t].to_numpy()
    expected = (float(spread.iloc[t]) - float(np.mean(win))) / float(np.std(win))
    got = float(sig.z_score.iloc[t])
    assert got == pytest.approx(expected, rel=1e-9, abs=1e-12)


def test_pairs_entry_fires_on_synthetic_spread_dislocation() -> None:
    """Construct a pair that sits at fair value for 200 days, then have ``a``
    drop sharply (a 6-sigma move in the spread). The strategy should enter
    the long-spread side within a couple of bars of the dislocation."""
    n = 300
    a_arr = np.full(n, 150.0)  # a = 1.5 * b initially
    b_arr = np.full(n, 100.0)
    rng = np.random.default_rng(6)
    # Small noise to give the spread variance > 0 in the lookback
    noise = rng.normal(0, 0.05, n)
    a_arr = a_arr + noise
    b_arr = b_arr + noise / 1.5
    # Inject a sharp dislocation at t=250: a drops by 3.0 (spread to ~ -3)
    a_arr[250:] -= 3.0
    sig = PairsTrade(hedge_lookback=50, z_lookback=30, entry_z=2.0, exit_z=0.5, stop_z=8.0).signals(
        pd.Series(a_arr), pd.Series(b_arr)
    )
    # Some bar from t=250 onward should be long-spread (position_a == +1)
    assert (sig.position_a.iloc[250:260] == 1).any()


def test_pairs_exit_fires_when_spread_reverts() -> None:
    """If we go long the spread and the spread reverts to its mean, we
    should be flat by the time |z| drops below exit_z."""
    n = 400
    a_arr = np.full(n, 150.0)
    b_arr = np.full(n, 100.0)
    rng = np.random.default_rng(7)
    a_arr += rng.normal(0, 0.05, n)
    b_arr += rng.normal(0, 0.03, n)
    # Dislocation at t=250
    a_arr[250:300] -= 3.0
    # Then reversion back at t>=300
    # (continues from current state, spread returns to ~0)
    p = PairsTrade(hedge_lookback=40, z_lookback=20, entry_z=1.5, exit_z=0.5, stop_z=6.0)
    sig = p.signals(pd.Series(a_arr), pd.Series(b_arr))
    # Should enter long-spread during the dislocation
    entered = (sig.position_a.iloc[250:300] == 1).any()
    # After reversion, position must drop back to 0 within a reasonable window
    flat_after = (sig.position_a.iloc[330:] == 0).any()
    assert entered and flat_after


def test_pairs_stop_z_fires_on_runaway_spread() -> None:
    """If we go long the spread but ``a`` keeps falling, hard stop must
    flush the position when |z| exceeds stop_z."""
    n = 400
    rng = np.random.default_rng(8)
    a_arr = 150.0 + rng.normal(0, 0.05, n)
    b_arr = 100.0 + rng.normal(0, 0.05, n)
    # Inject a slow runaway: a drops 0.5 per bar from t=250 onward
    for t in range(250, n):
        a_arr[t] -= 0.5 * (t - 249)
    p = PairsTrade(hedge_lookback=40, z_lookback=20, entry_z=2.0, exit_z=0.3, stop_z=4.0)
    sig = p.signals(pd.Series(a_arr), pd.Series(b_arr))
    # We must NOT still hold the long-spread position 50 bars into the runaway —
    # the stop-out must have flushed us at some point.
    assert (sig.position_a.iloc[300:] == 0).any()


# ---------- Causality ----------


def test_pairs_no_lookahead() -> None:
    """Signals at bar t must be invariant to data after t.

    Truncate the input at 300 and confirm the signal prefix matches the
    full-data run bit-for-bit."""
    n = 500
    a, b = _cointegrated_pair(n=n, seed=9)
    p = PairsTrade(hedge_lookback=40, z_lookback=20)
    sig_full = p.signals(a, b)
    sig_short = p.signals(a.iloc[:300], b.iloc[:300])
    pd.testing.assert_series_equal(
        sig_full.position_a.iloc[:300].reset_index(drop=True),
        sig_short.position_a.reset_index(drop=True),
        check_names=False,
    )
    pd.testing.assert_series_equal(
        sig_full.hedge_ratio.iloc[:300].reset_index(drop=True),
        sig_short.hedge_ratio.reset_index(drop=True),
        check_names=False,
    )
    pd.testing.assert_series_equal(
        sig_full.z_score.iloc[:300].reset_index(drop=True),
        sig_short.z_score.reset_index(drop=True),
        check_names=False,
    )


def test_pairs_position_b_follows_hedge_contract_daily_mode() -> None:
    """In ``rebalance_hedge='daily'`` the contract is exactly
    ``position_b = -hedge_ratio · position_a``. Verify on every in-trade
    bar. The entry-snapshot mode is exercised separately."""
    n = 400
    a, b = _cointegrated_pair(n=n, seed=10)
    sig = PairsTrade(hedge_lookback=40, z_lookback=20, rebalance_hedge="daily").signals(a, b)
    mask = sig.position_a != 0
    if mask.any():
        expected = -sig.hedge_ratio[mask].fillna(0.0) * sig.position_a[mask]
        pd.testing.assert_series_equal(sig.position_b[mask], expected, check_names=False)
