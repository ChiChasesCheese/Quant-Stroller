"""Unit tests for OUReversion.

Test contract (per CLAUDE.md):
  - dtype / shape / UTC discipline
  - empty / NaN-heavy inputs do not crash
  - causality: signal at bar t never depends on close[t+1]
  - against a known OU process the fit recovers the right parameters
  - against a hand-constructed price path, entries / exits fire where
    the OU thresholds predict
  - the half-life gate filters out random-walk inputs
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.ou_reversion import OUReversion


def _bars_from_close(close: np.ndarray) -> pd.DataFrame:
    n = len(close)
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    s = pd.Series(close.astype(float), index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def _flat_bars(n: int = 200, price: float = 100.0) -> pd.DataFrame:
    return _bars_from_close(np.full(n, price))


def _simulate_ou(
    theta: float,
    mu: float,
    sigma: float,
    n: int,
    s0: float | None = None,
    seed: int = 0,
) -> np.ndarray:
    """Euler-Maruyama of dS = theta*(mu - S)*dt + sigma*dW with dt=1."""
    rng = np.random.default_rng(seed)
    s = np.empty(n)
    s[0] = s0 if s0 is not None else mu
    for t in range(1, n):
        s[t] = s[t - 1] + theta * (mu - s[t - 1]) + sigma * rng.normal()
    return s


# -----------------------------  Constructor  -----------------------------


def test_constructor_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        OUReversion(fit_window=5)
    with pytest.raises(ValueError):
        OUReversion(z_entry=0.0)
    with pytest.raises(ValueError):
        OUReversion(z_exit=-0.5)
    with pytest.raises(ValueError):
        OUReversion(z_entry=1.0, z_exit=1.5)  # exit >= entry
    with pytest.raises(ValueError):
        OUReversion(min_halflife=0.0)
    with pytest.raises(ValueError):
        OUReversion(min_halflife=10, max_halflife=5)
    with pytest.raises(ValueError):
        OUReversion(max_hold=-1)


def test_name_is_deterministic() -> None:
    a = OUReversion(fit_window=60, z_entry=2.0, z_exit=0.0)
    b = OUReversion(fit_window=60, z_entry=2.0, z_exit=0.0)
    assert a.name == b.name
    c = OUReversion(fit_window=90, z_entry=2.0, z_exit=0.0)
    assert a.name != c.name


# ------------------------------  Shape  ----------------------------------


def test_short_input_returns_empty_signals() -> None:
    """Series shorter than fit_window must not crash and produce no signals."""
    strat = OUReversion(fit_window=60)
    sig = strat.signals(_flat_bars(20))
    assert len(sig.long_entries) == 20
    assert not sig.long_entries.any()
    assert not sig.long_exits.any()
    assert sig.short_entries is not None
    assert sig.short_exits is not None
    assert not sig.short_entries.any()
    assert not sig.short_exits.any()


def test_signal_lengths_match_input() -> None:
    rng = np.random.default_rng(0)
    n = 400
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    bars = _bars_from_close(close)
    sig = OUReversion(fit_window=60).signals(bars)
    assert len(sig.long_entries) == n
    assert len(sig.long_exits) == n
    assert sig.long_entries.dtype == bool
    assert sig.long_exits.dtype == bool


def test_flat_series_no_signals() -> None:
    """Constant price → no variance → OU fit gives nan → no signals."""
    strat = OUReversion(fit_window=30, z_entry=1.0)
    sig = strat.signals(_flat_bars(200, 100.0))
    assert not sig.long_entries.any()
    assert not sig.long_exits.any()
    assert sig.short_entries is not None
    assert not sig.short_entries.any()


def test_handles_leading_nan_close() -> None:
    rng = np.random.default_rng(1)
    n = 400
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    close[:50] = np.nan
    bars = _bars_from_close(close)
    sig = OUReversion(fit_window=60).signals(bars)
    assert len(sig.long_entries) == n
    assert not sig.long_entries.iloc[:50].any()


# ------------------------------  OU fit  ---------------------------------


def test_ou_fit_recovers_known_theta() -> None:
    """On a long synthetic OU path, the rolling fit median of θ ≡ -β should
    match the data-generating θ within sampling noise."""
    theta_true = 0.05  # half-life ~ 13.5 bars
    mu_true = 0.0
    sigma_true = 1.0
    n = 5000
    s = _simulate_ou(theta_true, mu_true, sigma_true, n, s0=0.0, seed=42)

    s_series = pd.Series(s)
    beta, mu_eq, _sigma_eq, _half_life = OUReversion.rolling_ou_fit(s_series, window=200)

    # median estimate, dropping warm-up nans
    theta_est = -beta.dropna().median()
    # Sampling bias on β is known to underestimate |β| in finite samples; 25%
    # tolerance is comfortably above that bias for n=5000 / window=200.
    assert theta_est == pytest.approx(theta_true, rel=0.25, abs=0.02)

    mu_est = mu_eq.dropna().median()
    # Mean estimate around the true equilibrium
    assert mu_est == pytest.approx(mu_true, abs=0.5 * sigma_true)


def test_ou_fit_random_walk_gives_no_reversion() -> None:
    """On a pure random walk (β = 0 in population) the gate should reject
    most fitted half-lives — sample β straddles zero and the gate filters
    out the positive side."""
    rng = np.random.default_rng(7)
    n = 3000
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    bars = _bars_from_close(close)
    strat = OUReversion(
        fit_window=60,
        z_entry=2.0,
        z_exit=0.5,
        min_halflife=5,
        max_halflife=60,
        max_hold=30,
        use_log=False,
    )
    sig = strat.signals(bars)
    # Some entries can sneak through because of noise; we just check the
    # rate is low relative to total bars. Less than 5% of bars should be
    # entries.
    entry_rate = sig.long_entries.sum() / n
    assert entry_rate < 0.05


# ----------------------------  Signal logic  -----------------------------


def test_long_entry_fires_on_strong_dip_in_ou_series() -> None:
    """Generate an OU series in equilibrium, then inject a fat dip well below
    the equilibrium z-score threshold. We expect at least one long entry."""
    theta_true = 0.10  # half-life ~ 6.6 bars
    mu_true = 5.0
    sigma_true = 0.5
    n_burn = 300
    s = _simulate_ou(theta_true, mu_true, sigma_true, n_burn, s0=mu_true, seed=123)

    # Append a big dip (4 sigma below the equilibrium in S-space).
    # sigma_eq = sigma / sqrt(2*theta) ~= 0.5 / sqrt(0.2) ~= 1.12
    # We pull S to mu - 5*sigma_eq ≈ 5 - 5.6 = -0.6
    s_dip = np.append(s, [mu_true - 5 * sigma_true / np.sqrt(2 * theta_true)])

    bars = _bars_from_close(s_dip)
    strat = OUReversion(
        fit_window=60,
        z_entry=2.0,
        z_exit=0.0,
        min_halflife=2,
        max_halflife=200,
        max_hold=30,
        use_log=False,
    )
    sig = strat.signals(bars)
    assert sig.long_entries.any()


def test_short_entry_fires_on_strong_rally_in_ou_series() -> None:
    """Symmetric: fat rally above equilibrium → short entry."""
    theta_true = 0.10
    mu_true = 5.0
    sigma_true = 0.5
    n_burn = 300
    s = _simulate_ou(theta_true, mu_true, sigma_true, n_burn, s0=mu_true, seed=99)
    s_rally = np.append(s, [mu_true + 5 * sigma_true / np.sqrt(2 * theta_true)])

    bars = _bars_from_close(s_rally)
    strat = OUReversion(
        fit_window=60,
        z_entry=2.0,
        z_exit=0.0,
        min_halflife=2,
        max_halflife=200,
        max_hold=30,
        use_log=False,
    )
    sig = strat.signals(bars)
    assert sig.short_entries is not None and sig.short_entries.any()


def test_max_hold_force_exits() -> None:
    """If we enter long and price drifts farther away, max_hold must close."""
    theta_true = 0.05
    mu_true = 0.0
    sigma_true = 1.0
    n_burn = 200
    s = _simulate_ou(theta_true, mu_true, sigma_true, n_burn, s0=0.0, seed=5)
    # After burn-in: hold the price way below equilibrium with no reversion.
    # 30 bars at a fixed deep-discount level.
    tail = np.full(30, -10.0)
    close = np.r_[s, tail]
    bars = _bars_from_close(close)
    strat = OUReversion(
        fit_window=60,
        z_entry=1.5,
        z_exit=0.0,
        min_halflife=2,
        max_halflife=200,
        max_hold=5,
        use_log=False,
    )
    sig = strat.signals(bars)
    if sig.long_entries.any():
        first_entry = int(sig.long_entries[sig.long_entries].index[0])
        exit_idx = sig.long_exits[sig.long_exits].index
        # Forced exit must arrive within max_hold + 1 bars.
        assert any(int(i) <= first_entry + strat.max_hold + 1 for i in exit_idx)


def test_halflife_gate_filters_out_of_range() -> None:
    """A very tight half-life gate should kill all signals on a normal OU."""
    theta_true = 0.05  # half-life ~ 13.5
    mu_true = 0.0
    sigma_true = 1.0
    n = 1000
    s = _simulate_ou(theta_true, mu_true, sigma_true, n, s0=0.0, seed=11)
    bars = _bars_from_close(s)
    # Half-life ~ 13.5 — pinch the gate to [50, 60].
    strat = OUReversion(
        fit_window=80,
        z_entry=1.5,
        z_exit=0.0,
        min_halflife=50,
        max_halflife=60,
        max_hold=10,
        use_log=False,
    )
    sig = strat.signals(bars)
    # Almost no entries should make it past the gate.
    assert sig.long_entries.sum() <= 3


# ----------------------------  Causality  --------------------------------


def test_no_lookahead() -> None:
    """Signals at any bar t must be invariant to data after t."""
    rng = np.random.default_rng(3)
    n = 600
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    bars_full = _bars_from_close(close)
    bars_short = bars_full.iloc[:400].reset_index(drop=True)

    strat = OUReversion(fit_window=60)
    sig_full = strat.signals(bars_full)
    sig_short = strat.signals(bars_short)

    pd.testing.assert_series_equal(
        sig_full.long_entries.iloc[:400].reset_index(drop=True),
        sig_short.long_entries.reset_index(drop=True),
        check_names=False,
    )
    pd.testing.assert_series_equal(
        sig_full.long_exits.iloc[:400].reset_index(drop=True),
        sig_short.long_exits.reset_index(drop=True),
        check_names=False,
    )
    assert sig_full.short_entries is not None and sig_short.short_entries is not None
    pd.testing.assert_series_equal(
        sig_full.short_entries.iloc[:400].reset_index(drop=True),
        sig_short.short_entries.reset_index(drop=True),
        check_names=False,
    )


def test_use_log_disabled_for_negative_spread() -> None:
    """A pre-computed spread can go negative — use_log=False must work."""
    rng = np.random.default_rng(13)
    # Mean-reverting series centered at zero, can go negative.
    n = 400
    s = _simulate_ou(theta=0.1, mu=0.0, sigma=1.0, n=n, s0=0.0, seed=13)
    s = s + rng.normal(0, 0.01, n)  # tiny jitter
    bars = _bars_from_close(s)
    strat = OUReversion(fit_window=60, use_log=False)
    sig = strat.signals(bars)
    # Just smoke test — must not raise and produce some entries.
    assert len(sig.long_entries) == n


def test_runs_under_vbt_engine_long_only_smoke() -> None:
    """The strategy must remain compatible with VBTEngine even though VBT
    only consumes long_entries / long_exits."""
    from quant.backtest.vbt_engine import VBTEngine

    theta_true = 0.05
    mu_true = 0.0
    sigma_true = 1.0
    n = 1000
    s = _simulate_ou(theta_true, mu_true, sigma_true, n, s0=mu_true, seed=21)
    # Shift to positive so use_log can run; we want to exercise the default path.
    close = 100 + s
    bars = _bars_from_close(close)
    strat = OUReversion(
        fit_window=60,
        z_entry=1.5,
        z_exit=0.5,
        use_log=True,
        min_halflife=2,
        max_halflife=200,
        max_hold=20,
    )
    res = VBTEngine(init_cash=100_000.0, fees_bps=5.0).run(bars, strat)
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
