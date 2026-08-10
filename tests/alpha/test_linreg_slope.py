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

from quant.alpha.linreg_slope import LinregR2, LinregSlope, linreg_r2, linreg_slope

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
