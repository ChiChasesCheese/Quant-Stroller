"""Unit tests for TermSlopeCarry (Factor) + BondCarryTiming (Strategy).

Test contract (per CLAUDE.md):
  - dtype/shape/UTC discipline
  - argument validation
  - empty / NaN-heavy inputs do not crash
  - causality: no future slope leaks back into an earlier bar's carry
  - lookahead reversal test: truncating the tail cannot change earlier signals
  - regime story: a curve-inversion regime forces exits; a bull run stays long
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.bond_carry import TermSlopeCarry, build_term_slope
from quant.strategy.bond_carry import BondCarryTiming


def _rising_bars(n: int, seed: int = 0) -> pd.DataFrame:
    """A gently rising close (bond in a bull), so the momentum filter stays on."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2005-01-03", periods=n, freq="B", tz="UTC")
    ret = rng.normal(loc=0.0005, scale=0.005, size=n)
    close = 100.0 * np.exp(np.cumsum(ret))
    return pd.DataFrame(
        {"ts": idx, "open": close, "high": close, "low": close, "close": close, "volume": 1.0}
    ).reset_index(drop=True)


def _falling_bars(n: int, seed: int = 1) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2005-01-03", periods=n, freq="B", tz="UTC")
    ret = rng.normal(loc=-0.0005, scale=0.005, size=n)
    close = 100.0 * np.exp(np.cumsum(ret))
    return pd.DataFrame(
        {"ts": idx, "open": close, "high": close, "low": close, "close": close, "volume": 1.0}
    ).reset_index(drop=True)


def _steep_slope(n: int) -> pd.Series:
    """A steady steep curve at ~2%: z-score is ~0 after warm-up (constant),
    which means all bars land at exactly the z=0 threshold. Add mild noise
    so the z-score is well-defined."""
    idx = pd.date_range("2005-01-03", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(42)
    return pd.Series(2.0 + rng.normal(0, 0.05, n), index=idx)


def _regime_slope(n: int) -> pd.Series:
    """Half steep (~2%), half inverted (~-0.5%) — carry z-score should swing
    from positive to negative across the regime break."""
    idx = pd.date_range("2005-01-03", periods=n, freq="B", tz="UTC")
    half = n // 2
    values = np.concatenate([np.full(half, 2.0), np.full(n - half, -0.5)])
    return pd.Series(values + np.random.default_rng(7).normal(0, 0.02, n), index=idx)


# -----------------------------  Factor tests  -----------------------------


def test_termslope_rejects_bad_args() -> None:
    idx = pd.date_range("2005-01-03", periods=10, freq="B", tz="UTC")
    slope = pd.Series(np.arange(10, dtype=float), index=idx)
    with pytest.raises(ValueError):
        TermSlopeCarry(slope, z_window=10)  # < 20
    with pytest.raises(ValueError):
        TermSlopeCarry(slope, z_window=100, z_min_periods=1)
    with pytest.raises(ValueError):
        TermSlopeCarry(slope, z_window=50, z_min_periods=100)  # min>window
    with pytest.raises(TypeError):
        TermSlopeCarry(slope=[1.0, 2.0, 3.0])  # type: ignore[arg-type]


def test_termslope_name_encodes_window() -> None:
    idx = pd.date_range("2005-01-03", periods=30, freq="B", tz="UTC")
    slope = pd.Series(1.0, index=idx)
    f = TermSlopeCarry(slope, z_window=250, z_min_periods=60)
    assert f.name == "term_slope_z_250"


def test_termslope_shape_and_index_match_bars() -> None:
    n = 500
    bars = _rising_bars(n)
    slope = _steep_slope(n)
    z = TermSlopeCarry(slope, z_window=50, z_min_periods=20).compute(bars)
    assert len(z) == n
    assert z.dtype == float
    # First ``z_min_periods - 1`` bars carry NaN.
    assert z.iloc[:19].isna().all()
    # Once warmed up we produce numeric values.
    assert z.iloc[100:].notna().any()


def test_termslope_regime_shift_flips_sign() -> None:
    """Slope steep → z > 0 after warm-up; slope inverted → z << 0 after enough
    inverted history has accumulated in the trailing window."""
    n = 1200
    bars = _rising_bars(n)
    slope = _regime_slope(n)
    z = TermSlopeCarry(slope, z_window=252, z_min_periods=60).compute(bars)
    # Warm-up region (bars 100 .. n//2 - 20): the trailing window is
    # dominated by the steep half → z should be roughly ~0 or slightly
    # positive relative to its own history.
    steep_z = z.iloc[100 : n // 2 - 20].mean()
    # After the regime break: trailing window fills with inverted values →
    # relative to the recent mean the inverted regime sits ~at z=0 too, but the
    # *transition* bars — right after the break, when the window still holds
    # mostly steep — produce sharply negative z. Sample those.
    transition_z = z.iloc[n // 2 + 30 : n // 2 + 100].mean()
    assert transition_z < steep_z, (steep_z, transition_z)


def test_termslope_ffill_across_bond_holidays() -> None:
    """A bars date the slope series is missing should get the previous known
    slope, not NaN."""
    idx = pd.date_range("2005-01-03", periods=800, freq="B", tz="UTC")
    # Slope defined every 3rd business day only.
    slope_idx = idx[::3]
    slope = pd.Series(np.linspace(1.0, 3.0, len(slope_idx)), index=slope_idx)
    bars = _rising_bars(800)
    z = TermSlopeCarry(slope, z_window=100, z_min_periods=30).compute(bars)
    # After warm-up bars should have finite z (ffill picked up a stale slope
    # on every date the slope series had a hole).
    assert z.iloc[200:].notna().all()


def test_termslope_no_lookahead_truncation_invariant() -> None:
    """The z-score at bar t depends only on slope observations at or before t.

    Truncating the tail of both `slope` and `bars` past index `k` must not
    change the first `k` values of z."""
    n = 800
    bars = _rising_bars(n)
    slope = _steep_slope(n)
    z_full = TermSlopeCarry(slope, z_window=252, z_min_periods=60).compute(bars)
    k = 500
    bars_trunc = bars.iloc[:k].reset_index(drop=True)
    slope_trunc = slope.iloc[:k]
    z_trunc = TermSlopeCarry(slope_trunc, z_window=252, z_min_periods=60).compute(bars_trunc)
    # NaN handling: compare both dropna-aligned.
    a = z_full.iloc[:k].to_numpy()
    b = z_trunc.to_numpy()
    m = ~(np.isnan(a) | np.isnan(b))
    assert m.any(), "no overlap window — test is vacuous"
    np.testing.assert_allclose(a[m], b[m], rtol=1e-10, atol=1e-12)


def test_build_term_slope_alignment() -> None:
    idx_long = pd.date_range("2005-01-03", periods=100, freq="B", tz="UTC")
    idx_short = pd.date_range("2005-01-05", periods=100, freq="B", tz="UTC")
    long_y = pd.Series(np.linspace(4.0, 5.0, 100), index=idx_long)
    short_y = pd.Series(np.linspace(1.0, 2.0, 100), index=idx_short)
    slope = build_term_slope(long_y, short_y)
    # Only the intersection of dates survives.
    assert slope.index.isin(idx_long).all()
    assert slope.index.isin(idx_short).all()
    # Slope = long - short in percent.
    common = slope.index[0]
    assert slope.loc[common] == pytest.approx(long_y.loc[common] - short_y.loc[common])


def test_build_term_slope_rejects_bad_types() -> None:
    idx = pd.date_range("2005-01-03", periods=10, freq="B", tz="UTC")
    s = pd.Series(np.arange(10, dtype=float), index=idx)
    with pytest.raises(TypeError):
        build_term_slope([1.0, 2.0], s)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        build_term_slope(s, [1.0, 2.0])  # type: ignore[arg-type]


# ----------------------------  Strategy tests  ----------------------------


def test_bondcarrytiming_rejects_bad_args() -> None:
    idx = pd.date_range("2005-01-03", periods=10, freq="B", tz="UTC")
    slope = pd.Series(np.arange(10, dtype=float), index=idx)
    with pytest.raises(ValueError):
        BondCarryTiming(slope, carry_z_window=10)
    with pytest.raises(ValueError):
        BondCarryTiming(slope, carry_z_window=100, carry_z_min_periods=1)
    with pytest.raises(ValueError):
        BondCarryTiming(slope, carry_z_window=100, carry_z_min_periods=200)
    with pytest.raises(ValueError):
        BondCarryTiming(slope, mom_window=1)
    with pytest.raises(TypeError):
        BondCarryTiming(slope=[1.0])  # type: ignore[arg-type]


def test_bondcarrytiming_signal_shape() -> None:
    n = 500
    bars = _rising_bars(n)
    slope = _steep_slope(n)
    strat = BondCarryTiming(slope, carry_z_window=100, carry_z_min_periods=40, mom_window=20)
    sig = strat.signals(bars)
    assert len(sig.long_entries) == n
    assert len(sig.long_exits) == n
    assert sig.long_entries.dtype == bool
    assert sig.long_exits.dtype == bool
    # Never both an entry and an exit on the same bar.
    assert not (sig.long_entries & sig.long_exits).any()


def test_bondcarrytiming_flat_before_warmup() -> None:
    """No entries can fire before the carry z-score has enough observations."""
    n = 400
    bars = _rising_bars(n)
    slope = _steep_slope(n)
    strat = BondCarryTiming(slope, carry_z_window=200, carry_z_min_periods=100, mom_window=63)
    sig = strat.signals(bars)
    # First `max(carry_z_min_periods, mom_window) + 1` bars must be flat: z or
    # mom is NaN so the fillna(False) keeps `want_long` False.
    warmup = max(strat.carry_z_min_periods, strat.mom_window) + 1
    assert not sig.long_entries.iloc[:warmup].any()


def test_bondcarrytiming_inverted_regime_exits() -> None:
    """When the slope regime flips to inverted the transition drives a
    strongly negative carry z, and the strategy must exit (or never enter)."""
    n = 1500
    bars = _rising_bars(n, seed=3)
    slope = _regime_slope(n)
    strat = BondCarryTiming(
        slope,
        carry_z_window=252,
        carry_z_min_periods=100,
        mom_window=63,
    )
    sig = strat.signals(bars)
    # Reconstruct the state to check flat-time after the regime break.
    state = sig.long_entries.astype(int).cumsum() > sig.long_exits.astype(int).cumsum()
    # From ~mid-sample onwards the carry z crashes negative — expect at least
    # some flat time in the tail. (Rising ETF alone can't reproduce this via
    # the momentum filter; the driver is the carry gate.)
    tail_state = state.iloc[n // 2 + 200 :]
    assert (tail_state == False).any(), "regime break didn't force any flat time"  # noqa: E712


def test_bondcarrytiming_momentum_filter_avoids_downtrend() -> None:
    """Falling bond ETF (2022-style) with a permanently steep curve: the carry
    gate says 'go long' but the momentum filter must block entries."""
    n = 800
    bars = _falling_bars(n, seed=5)
    slope = _steep_slope(n)
    strat = BondCarryTiming(
        slope, carry_z_window=200, carry_z_min_periods=60, mom_window=63, mom_threshold=0.0
    )
    sig = strat.signals(bars)
    # Total long-time should be limited on a persistently falling series — the
    # 3m momentum filter kicks in as soon as the trend establishes.
    assert sig.long_entries.sum() < n // 2


def test_bondcarrytiming_lookahead_truncation_invariant() -> None:
    """Truncating both the bars and slope past bar k cannot change any
    entry/exit event at bar t < k."""
    n = 900
    bars = _rising_bars(n, seed=11)
    slope = _steep_slope(n)
    strat_full = BondCarryTiming(slope, carry_z_window=252, carry_z_min_periods=60, mom_window=63)
    sig_full = strat_full.signals(bars)

    k = 600
    bars_trunc = bars.iloc[:k].reset_index(drop=True)
    slope_trunc = slope.iloc[:k]
    strat_trunc = BondCarryTiming(
        slope_trunc, carry_z_window=252, carry_z_min_periods=60, mom_window=63
    )
    sig_trunc = strat_trunc.signals(bars_trunc)

    pd.testing.assert_series_equal(
        sig_full.long_entries.iloc[:k].reset_index(drop=True),
        sig_trunc.long_entries.reset_index(drop=True),
        check_names=False,
    )
    pd.testing.assert_series_equal(
        sig_full.long_exits.iloc[:k].reset_index(drop=True),
        sig_trunc.long_exits.reset_index(drop=True),
        check_names=False,
    )
