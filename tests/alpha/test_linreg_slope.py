"""Spec for the linear-regression-slope factor (``quant.alpha.linreg_slope``).

The rolling fit has a closed form, so the tests pin it against the closed form rather than
against a recorded golden: on a perfect line the slope IS the line's slope and R² IS 1.0,
to floating-point tolerance, at every bar from the first full window onward. That is a
stronger statement than "the numbers did not change", and it is what catches an
off-by-one in the window alignment — the failure mode that silently turns a causal factor
into a peeking one.

The panel path is checked against the series path column by column (a wide panel must not
be a different estimator), and causality is checked by truncation the same way
``tests/alpha/test_factor_contract.py`` checks it for every other ``Factor``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.linreg_slope import (
    LinregR2,
    LinregSlope,
    linreg_r2,
    linreg_slope,
    slope_breakout_state,
)

_N = 120


def _idx(n: int = _N) -> pd.DatetimeIndex:
    return pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")


def _line(slope: float, intercept: float = 100.0, n: int = _N) -> pd.Series:
    return pd.Series(intercept + slope * np.arange(n, dtype=float), index=_idx(n))


def _noisy(n: int = _N, seed: int = 7) -> pd.Series:
    rng = np.random.default_rng(seed)
    return pd.Series(100.0 * np.exp(np.cumsum(rng.normal(0, 0.01, n))), index=_idx(n))


# ------------------------------------------------------------------ the closed form


def test_slope_of_a_perfect_line_is_the_lines_slope() -> None:
    out = linreg_slope(_line(2.5), window=20)
    assert isinstance(out, pd.Series)

    fitted = out.iloc[19:]
    assert len(fitted) == _N - 19
    np.testing.assert_allclose(fitted.to_numpy(), 2.5, rtol=1e-10)


def test_the_first_full_window_is_the_first_non_nan() -> None:
    """Bar ``window-1`` is the first bar with ``window`` observations behind it — one bar
    earlier would mean the fit borrowed a bar it does not have."""
    out = linreg_slope(_line(1.0), window=20)
    assert isinstance(out, pd.Series)

    assert out.iloc[:19].isna().all()
    assert out.iloc[19:].notna().all()


def test_a_falling_line_gives_a_negative_slope() -> None:
    out = linreg_slope(_line(-0.75), window=10)
    assert isinstance(out, pd.Series)
    np.testing.assert_allclose(out.iloc[9:].to_numpy(), -0.75, rtol=1e-10)


def test_r2_is_one_on_a_line_and_below_one_on_noise() -> None:
    perfect = linreg_r2(_line(1.5), window=20)
    noisy = linreg_r2(_noisy(), window=20)
    assert isinstance(perfect, pd.Series)
    assert isinstance(noisy, pd.Series)

    np.testing.assert_allclose(perfect.iloc[19:].to_numpy(), 1.0, atol=1e-9)
    assert noisy.iloc[19:].max() < 1.0
    assert noisy.iloc[19:].min() >= 0.0


def test_a_flat_window_has_no_r2_rather_than_an_infinity() -> None:
    """Zero price variance = nothing to explain. NaN (not ``inf``, not a fabricated 1.0)
    is what downstream filters read as 'do not trade'."""
    flat = pd.Series(np.full(_N, 42.0), index=_idx())
    out = linreg_r2(flat, window=20)
    assert isinstance(out, pd.Series)

    assert out.iloc[19:].isna().all()
    assert not np.isinf(out.to_numpy(dtype=float)).any()


def test_price_normalization_is_the_slope_over_the_window_mean_price() -> None:
    px = _noisy()
    raw = linreg_slope(px, window=20)
    normed = linreg_slope(px, window=20, normalize="price")
    assert isinstance(raw, pd.Series)
    assert isinstance(normed, pd.Series)

    expected = raw / px.rolling(20).mean()
    pd.testing.assert_series_equal(normed.dropna(), expected.dropna())


def test_normalized_slope_is_scale_free() -> None:
    """A 100x price level with the same shape must give the same fraction-per-bar — this
    is the property that lets one cross-section hold a $400 ETF and a $40k coin."""
    px = _noisy()
    small = linreg_slope(px, window=20, normalize="price")
    large = linreg_slope(px * 100.0, window=20, normalize="price")
    assert isinstance(small, pd.Series)
    assert isinstance(large, pd.Series)

    pd.testing.assert_series_equal(small, large, rtol=1e-10)


# ------------------------------------------------------------------ shape / panel / errors


def test_the_panel_path_is_the_series_path_column_by_column() -> None:
    panel = pd.DataFrame({"AAA": _noisy(seed=1), "BBB": _noisy(seed=2)})
    wide = linreg_slope(panel, window=20, normalize="price")
    assert isinstance(wide, pd.DataFrame)

    assert list(wide.columns) == ["AAA", "BBB"]
    for col in panel.columns:
        one = linreg_slope(panel[col], window=20, normalize="price")
        assert isinstance(one, pd.Series)
        pd.testing.assert_series_equal(wide[col], one, check_names=False)


def test_a_column_that_starts_late_only_poisons_its_own_windows() -> None:
    """A not-yet-listed asset is NaN; the windows that overlap those NaNs are NaN and the
    ones after are not — and the *other* column is untouched."""
    late = _noisy(seed=3)
    late.iloc[:30] = np.nan
    panel = pd.DataFrame({"OLD": _noisy(seed=4), "NEW": late})

    out = linreg_slope(panel, window=20)
    assert isinstance(out, pd.DataFrame)

    assert out["NEW"].iloc[:49].isna().all()
    assert out["NEW"].iloc[49:].notna().all()
    assert out["OLD"].iloc[19:].notna().all()


@pytest.mark.parametrize("window", [0, 1, -5])
def test_a_window_too_short_to_define_a_line_is_refused(window: int) -> None:
    with pytest.raises(ValueError, match="window must be >= 2"):
        linreg_slope(_noisy(), window=window)
    with pytest.raises(ValueError, match="window must be >= 2"):
        LinregSlope(window=window)


def test_an_unknown_normalization_is_refused_rather_than_ignored() -> None:
    with pytest.raises(ValueError, match="unknown normalize"):
        linreg_slope(_noisy(), window=20, normalize="zscore")  # type: ignore[arg-type]


# ------------------------------------------------------------------ causality


@pytest.mark.parametrize("factor", [LinregSlope(window=20), LinregR2(window=20)])
def test_the_factor_column_is_causal(factor: LinregSlope | LinregR2) -> None:
    """Deleting every bar after t must not change the value at t."""
    bars = pd.DataFrame({"ts": _idx(), "close": _noisy().to_numpy()})
    full = factor(bars)
    trunc = factor(bars.iloc[:-25])

    pd.testing.assert_series_equal(full.iloc[: len(trunc)], trunc)


def test_the_factor_seam_names_its_column() -> None:
    bars = pd.DataFrame({"ts": _idx(), "close": _noisy().to_numpy()})

    assert LinregSlope(window=30)(bars).name == "linreg_slope_30"
    assert LinregR2(window=30)(bars).name == "linreg_r2_30"


# ------------------------------------------------------- the breakout-confirmed variant


def _flip_then_break() -> pd.Series:
    """Down-leg, then an up-leg that first fails to exceed the flip bar's high, then does.

    Constructed so the two events are separable: the slope turns positive *before* price
    exceeds the level armed at the turn. A rule that entered on the flip and a rule that
    entered on the break must therefore disagree on when the position starts.
    """
    down = 100.0 - np.arange(30) * 0.8  # 100.0 -> 76.8
    chop = 76.8 + np.array([0.2, -0.1, 0.3, 0.1, 0.2, 0.4, 0.3, 0.5, 0.6, 0.4] * 3)
    up = chop[-1] + np.arange(1, 41) * 0.9
    return pd.Series(np.concatenate([down, chop, up]), index=_idx(30 + 30 + 40))


def test_the_flip_only_arms_the_level_the_break_opens_the_position() -> None:
    px = _flip_then_break()
    slope = linreg_slope(px, window=10)
    state = slope_breakout_state(px, window=10)
    assert isinstance(slope, pd.Series)
    assert isinstance(state, pd.Series)

    first_pos_slope = int(np.flatnonzero((slope > 0).to_numpy())[0])
    first_long = int(np.flatnonzero((state > 0).to_numpy())[0])
    assert first_long > first_pos_slope, "a position opened on the flip, not on the break"


def test_the_armed_level_cannot_fire_on_its_own_bar() -> None:
    """``HH`` is the max of the flip bar's close and the one before it, so the flip bar's own
    close can never exceed it. A same-bar entry would mean the level was computed from a bar
    the rule had not seen yet."""
    px = _flip_then_break()
    slope = linreg_slope(px, window=10)
    state = slope_breakout_state(px, window=10)
    assert isinstance(slope, pd.Series)
    assert isinstance(state, pd.Series)

    turned_up = (slope > 0) & (slope.shift(1) <= 0)
    became_long = (state > 0) & (state.shift(1).fillna(0) <= 0)
    assert not (turned_up & became_long).any()


def test_state_is_flat_until_the_first_flip_arms_something() -> None:
    state = slope_breakout_state(_line(1.0), window=10)
    assert isinstance(state, pd.Series)
    # a monotone line never flips sign, so no level is ever armed and no trade ever happens
    assert (state == 0).all()


def test_long_only_mode_exits_to_flat_instead_of_reversing() -> None:
    px = pd.Series(np.concatenate([_flip_then_break().to_numpy(), 111.0 - np.arange(40) * 1.1]))
    px.index = _idx(len(px))

    both = slope_breakout_state(px, window=10, allow_short=True)
    long_only = slope_breakout_state(px, window=10, allow_short=False)
    assert isinstance(both, pd.Series)
    assert isinstance(long_only, pd.Series)

    assert (both < 0).any(), "fixture never goes short — it cannot separate the two modes"
    assert not (long_only < 0).any()
    # where the two-sided rule is long, the long-only rule agrees
    pd.testing.assert_series_equal(both[both > 0], long_only[both > 0])


def test_the_breakout_variant_trades_far_less_than_the_sign_rule() -> None:
    """The price confirmation exists to refuse flips price never follows. On noise that has
    to show up as strictly fewer state changes."""
    px = _noisy(n=1000, seed=5)
    sign_state = np.sign(linreg_slope(px, window=20).to_numpy())
    brk = slope_breakout_state(px, window=20)
    assert isinstance(brk, pd.Series)

    sign_flips = int((pd.Series(sign_state).diff().abs() > 0).sum())
    brk_flips = int((brk.diff().abs() > 0).sum())
    assert brk_flips < sign_flips


def test_the_breakout_state_is_causal() -> None:
    px = _noisy(n=400, seed=9)
    full = slope_breakout_state(px, window=20)
    trunc = slope_breakout_state(px.iloc[:-60], window=20)
    assert isinstance(full, pd.Series)
    assert isinstance(trunc, pd.Series)

    pd.testing.assert_series_equal(full.iloc[: len(trunc)], trunc)


def test_the_breakout_panel_path_matches_the_series_path() -> None:
    panel = pd.DataFrame({"AAA": _noisy(seed=1), "BBB": _noisy(seed=2)})
    wide = slope_breakout_state(panel, window=20)
    assert isinstance(wide, pd.DataFrame)

    for col in panel.columns:
        one = slope_breakout_state(panel[col], window=20)
        assert isinstance(one, pd.Series)
        pd.testing.assert_series_equal(wide[col], one, check_names=False)
