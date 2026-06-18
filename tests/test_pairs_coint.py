"""Unit tests for PairsCointegration.

Contract under test:
  - constructor argument validation
  - shape / dtype / index alignment of Signal series
  - empty and short inputs do not crash
  - NaN-tolerant on leading missing values (asset not yet listed)
  - causality: signals at bar t are invariant to data after t
  - against a hand-constructed AR(1) spread, entries fire on z>= entry_z,
    exits fire when z reverts below exit_z
  - hard-stop fires when |z| breaches stop_z
  - max_hold time stop kicks in when reversion never comes
  - long-spread and short-spread are mutually exclusive
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.pairs_coint import PairsCointegration, _rolling_hedge_ratio

# ---------- builders ----------


def _pair_bars(a: np.ndarray, b: np.ndarray) -> pd.DataFrame:
    n = len(a)
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame({"ts": idx, "a": a.astype(float), "b": b.astype(float)}).reset_index(
        drop=True
    )


def _cointegrated_pair(
    n: int, *, beta_true: float = 1.0, ar_phi: float = 0.85, seed: int = 0
) -> tuple[np.ndarray, np.ndarray]:
    """Construct two prices sharing one I(1) common trend plus a stationary
    AR(1) spread. The spread half-life is ``log(0.5)/log(phi)``; with
    ``phi=0.85`` that's about 4.3 bars, giving the strategy fast feedback
    in tests."""
    rng = np.random.default_rng(seed)
    trend = np.cumsum(rng.normal(0, 1, n))
    # AR(1) spread with stationary variance ~ 1/(1-phi^2).
    spread = np.zeros(n)
    eps = rng.normal(0, 1, n)
    for t in range(1, n):
        spread[t] = ar_phi * spread[t - 1] + eps[t]
    a = 100.0 + trend + spread
    b = (100.0 + trend) / beta_true
    return a, b


# ---------- constructor / config ----------


def test_constructor_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        PairsCointegration(beta_window=1)
    with pytest.raises(ValueError):
        PairsCointegration(z_window=1)
    with pytest.raises(ValueError):
        PairsCointegration(entry_z=0.0)
    with pytest.raises(ValueError):
        PairsCointegration(exit_z=-0.1)
    with pytest.raises(ValueError):
        # exit must be < entry
        PairsCointegration(entry_z=2.0, exit_z=2.0)
    with pytest.raises(ValueError):
        # stop must be > entry
        PairsCointegration(entry_z=2.0, stop_z=2.0)
    with pytest.raises(ValueError):
        PairsCointegration(max_hold=-1)


def test_name_encodes_params() -> None:
    s = PairsCointegration(beta_window=40, z_window=20, entry_z=1.5, max_hold=15)
    assert "b40" in s.name and "z20" in s.name and "e1.5" in s.name and "h15" in s.name


# ---------- bars-contract / NaN / shape ----------


def test_signals_require_a_and_b_columns() -> None:
    s = PairsCointegration()
    bad = pd.DataFrame({"ts": pd.date_range("2024", periods=10, freq="D", tz="UTC")})
    with pytest.raises(KeyError):
        s.signals(bad)


def test_signals_shape_dtype_alignment() -> None:
    a, b = _cointegrated_pair(400, seed=1)
    bars = _pair_bars(a, b)
    sig = PairsCointegration(beta_window=30, z_window=20).signals(bars)
    for series in (
        sig.long_entries,
        sig.long_exits,
        sig.short_entries,
        sig.short_exits,
    ):
        assert series is not None
        assert len(series) == len(bars)
        assert series.dtype == bool


def test_signals_handles_short_input() -> None:
    a, b = _cointegrated_pair(20, seed=2)
    bars = _pair_bars(a, b)
    sig = PairsCointegration(beta_window=60, z_window=30).signals(bars)
    # Not enough history — strategy never trades.
    assert not sig.long_entries.any()
    assert not sig.short_entries.any()


def test_signals_tolerates_leading_nans() -> None:
    a, b = _cointegrated_pair(300, seed=3)
    a = a.copy()
    b = b.copy()
    a[:50] = np.nan  # asset A not yet listed
    bars = _pair_bars(a, b)
    sig = PairsCointegration(beta_window=30, z_window=20).signals(bars)
    # No entries while either leg is NaN.
    assert not sig.long_entries.iloc[:50].any()
    assert not sig.short_entries.iloc[:50].any()


# ---------- causality (lookahead reductio) ----------


def test_no_lookahead_signals_prefix_invariant() -> None:
    a, b = _cointegrated_pair(500, seed=4)
    bars_full = _pair_bars(a, b)
    bars_short = bars_full.iloc[:300].reset_index(drop=True)
    strat = PairsCointegration(beta_window=30, z_window=20)
    sig_full = strat.signals(bars_full)
    sig_short = strat.signals(bars_short)
    for full_s, short_s in [
        (sig_full.long_entries, sig_short.long_entries),
        (sig_full.long_exits, sig_short.long_exits),
        (sig_full.short_entries, sig_short.short_entries),
        (sig_full.short_exits, sig_short.short_exits),
    ]:
        assert full_s is not None and short_s is not None
        pd.testing.assert_series_equal(
            full_s.iloc[:300].reset_index(drop=True),
            short_s.reset_index(drop=True),
            check_names=False,
        )


# ---------- math against the known generator ----------


def test_compute_spread_recovers_hedge_ratio_on_clean_pair() -> None:
    """When a = beta * b + small noise, rolling β should converge near beta_true."""
    rng = np.random.default_rng(5)
    n = 500
    b = 100.0 + np.cumsum(rng.normal(0, 1, n))
    beta_true = 1.7
    noise = rng.normal(0, 0.3, n)
    a = beta_true * b + noise
    bars = _pair_bars(a, b)
    strat = PairsCointegration(beta_window=60, z_window=30)
    diag = strat.compute_spread(bars)
    # The last few β estimates should sit very close to beta_true.
    tail_beta = diag["beta"].tail(50).mean()
    assert abs(tail_beta - beta_true) < 0.05


def test_rolling_hedge_ratio_matches_dot_product_formula() -> None:
    """Pin the implementation to its own closed-form OLS expression."""
    rng = np.random.default_rng(6)
    n = 50
    a = pd.Series(rng.normal(0, 1, n))
    b = pd.Series(rng.normal(0, 1, n))
    w = 10
    beta = _rolling_hedge_ratio(a, b, w)
    # Recompute the last point by hand.
    ai = a.iloc[-w:].to_numpy()
    bi = b.iloc[-w:].to_numpy()
    expected = float(np.sum(ai * bi) / np.sum(bi * bi))
    assert beta.iloc[-1] == pytest.approx(expected, rel=1e-9, abs=1e-9)


# ---------- state-machine logic on hand-built z paths ----------


def _strategy_from_z(z: np.ndarray, strat: PairsCointegration) -> pd.DataFrame:
    """Drive the strategy directly with a synthetic z-series by monkey-patching
    compute_spread. Lets us assert the state machine in isolation from the
    rolling-OLS / z-score math."""
    n = len(z)

    def fake_compute_spread(self: object, bars: pd.DataFrame) -> pd.DataFrame:
        return pd.DataFrame(
            {
                "beta": np.ones(n),
                "spread": z,
                "mu": np.zeros(n),
                "sigma": np.ones(n),
                "z": z,
            }
        )

    strat.compute_spread = fake_compute_spread.__get__(strat, type(strat))  # type: ignore[method-assign]
    # We need min_periods=0 to test from bar 0.
    strat.min_periods = 0
    fake_bars = _pair_bars(np.ones(n), np.ones(n))
    sig = strat.signals(fake_bars)
    return pd.DataFrame(
        {
            "z": z,
            "long_entry": sig.long_entries.to_numpy(),
            "long_exit": sig.long_exits.to_numpy(),
            "short_entry": sig.short_entries.to_numpy() if sig.short_entries is not None else False,
            "short_exit": sig.short_exits.to_numpy() if sig.short_exits is not None else False,
        }
    )


def test_state_long_entry_on_low_z_and_exit_on_reversion() -> None:
    # z dips to -2.5 (entry), then reverts to -0.2 (inside exit band).
    z = np.array([0.0, 0.0, -1.5, -2.5, -1.0, -0.2, 0.5])
    strat = PairsCointegration(entry_z=2.0, exit_z=0.5, stop_z=4.0, max_hold=0)
    out = _strategy_from_z(z, strat)
    # Long entry at t=3 (z=-2.5 ≤ -entry_z), exit at t=5 (z=-0.2 ≥ -exit_z).
    assert bool(out.loc[3, "long_entry"])
    assert bool(out.loc[5, "long_exit"])
    # No spurious short signals on this monotonic-up path
    assert not out["short_entry"].any()


def test_state_short_entry_on_high_z_and_exit_on_reversion() -> None:
    z = np.array([0.0, 0.0, 1.5, 2.5, 1.0, 0.2, -0.5])
    strat = PairsCointegration(entry_z=2.0, exit_z=0.5, stop_z=4.0, max_hold=0)
    out = _strategy_from_z(z, strat)
    assert bool(out.loc[3, "short_entry"])
    assert bool(out.loc[5, "short_exit"])
    assert not out["long_entry"].any()


def test_state_hard_stop_closes_on_blowout() -> None:
    # Long entered at z=-2.5, then spread keeps widening to z=-4.5 → hard stop.
    z = np.array([0.0, -2.5, -3.0, -3.5, -4.5, -4.0])
    strat = PairsCointegration(entry_z=2.0, exit_z=0.5, stop_z=4.0, max_hold=0)
    out = _strategy_from_z(z, strat)
    assert bool(out.loc[1, "long_entry"])
    # Hard stop fires at t=4 (|z| = 4.5 ≥ stop_z).
    assert bool(out.loc[4, "long_exit"])


def test_state_no_entry_when_zscore_already_past_stop() -> None:
    # If the very first observation has |z| > stop_z, we do NOT fade — the
    # cointegration assumption is too suspect for an entry.
    z = np.array([-5.0, -4.0, -3.0, -2.5, -1.0])
    strat = PairsCointegration(entry_z=2.0, exit_z=0.5, stop_z=4.0, max_hold=0)
    out = _strategy_from_z(z, strat)
    assert not out["long_entry"].iloc[:2].any()  # both points past stop_z
    # First permissible bar: |z|=3.0 — still ≥ entry_z and < stop_z → long entry.
    assert bool(out.loc[2, "long_entry"])


def test_state_max_hold_forces_exit() -> None:
    # Enter long at t=1, then z stays at -1.0 forever (between exit_z and entry_z).
    z = np.full(20, -1.0)
    z[0] = 0.0
    z[1] = -2.5  # entry
    strat = PairsCointegration(entry_z=2.0, exit_z=0.5, stop_z=4.0, max_hold=5)
    out = _strategy_from_z(z, strat)
    assert bool(out.loc[1, "long_entry"])
    # The exit must fire by entry + max_hold.
    exit_idx = out.index[out["long_exit"]].tolist()
    assert len(exit_idx) >= 1
    assert min(exit_idx) <= 1 + strat.max_hold


def test_state_long_and_short_mutually_exclusive() -> None:
    """We never emit a long_entry and short_entry on the same bar, and we
    never re-enter on the same side until the corresponding exit fired."""
    rng = np.random.default_rng(7)
    z = rng.normal(0, 2.0, 1000)
    strat = PairsCointegration(entry_z=2.0, exit_z=0.5, stop_z=4.0, max_hold=10)
    out = _strategy_from_z(z, strat)
    same_bar = out["long_entry"] & out["short_entry"]
    assert not same_bar.any()
    # Walk the trade log: every entry must be followed by an exit on the
    # same side before another entry on either side fires.
    pos = 0
    for _, row in out.iterrows():
        if pos == 0:
            if row["long_entry"]:
                pos = 1
            elif row["short_entry"]:
                pos = -1
        elif pos == 1:
            assert not row["short_entry"], "switched short while long"
            if row["long_exit"]:
                pos = 0
        else:  # pos == -1
            assert not row["long_entry"], "switched long while short"
            if row["short_exit"]:
                pos = 0


# ---------- end-to-end against a known mean-reverting spread ----------


def test_strategy_makes_money_on_known_mean_reverting_spread() -> None:
    """Sanity check: on a textbook stationary spread the entry/exit rule must
    book a positive PnL — otherwise we got the sign wrong somewhere."""
    a, b = _cointegrated_pair(2000, beta_true=1.0, ar_phi=0.9, seed=8)
    bars = _pair_bars(a, b)
    strat = PairsCointegration(beta_window=60, z_window=30, max_hold=30)
    sig = strat.signals(bars)
    diag = strat.compute_spread(bars)
    spread = diag["spread"]

    # Realize the spread-side PnL using the entry/exit booleans:
    # +1 on long-spread bars (between entry and exit), -1 on short-spread bars.
    n = len(bars)
    position = np.zeros(n)
    pos = 0
    for t in range(n):
        if sig.long_entries.iloc[t]:
            pos = 1
        elif sig.short_entries.iloc[t]:
            pos = -1
        if sig.long_exits.iloc[t] or sig.short_exits.iloc[t]:
            pos = 0
        position[t] = pos
    pnl = position[:-1] * spread.diff().shift(-1).to_numpy()[:-1]
    pnl_total = float(np.nansum(pnl))
    assert pnl_total > 0, f"strategy lost {pnl_total:.2f} on a textbook stationary spread"
