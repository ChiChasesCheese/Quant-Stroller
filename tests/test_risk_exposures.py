"""Spec for causal style/sector factor-exposure builders (Citadel-PRD F1).

The factor risk model (:class:`quant.risk.FactorModel`) and the neutralizer
(:func:`quant.risk.factor_neutralize`) both need a design matrix of *exposures* — how much
each name loads on each style/sector factor. These builders produce that from data we already
have (close, optionally volume, a sector map), strictly causally: an exposure on date ``t``
uses only information available at ``t`` (backward rolling windows + shifts), so it composes
with the truncation gate. Style exposures are cross-sectionally z-scored so they are
comparable and the regression is well-scaled.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.features import cs_zscore
from quant.risk.exposures import sector_dummies, style_exposures


def _prices(seed: int = 0, n_names: int = 50, n_dates: int = 800):
    rng = np.random.default_rng(seed)
    names = [f"N{i:02d}" for i in range(n_names)]
    dates = pd.date_range("2015-01-01", periods=n_dates, freq="B", tz="UTC")
    steps = rng.standard_normal((n_dates, n_names)) * 0.012
    close = pd.DataFrame(100.0 * np.exp(np.cumsum(steps, axis=0)), index=dates, columns=names)
    volume = pd.DataFrame(rng.uniform(1e5, 1e6, (n_dates, n_names)), index=dates, columns=names)
    return close, volume


def test_raw_momentum_is_12_1_and_causal() -> None:
    close, _ = _prices()
    ex = style_exposures(close, standardize=False)
    expected = close.shift(21) / close.shift(252) - 1.0
    pd.testing.assert_frame_equal(ex["momentum"], expected, check_names=False)


def test_raw_volatility_matches_trailing_std() -> None:
    close, _ = _prices(seed=1)
    ex = style_exposures(close, standardize=False, vol_window=60)
    expected = close.pct_change(fill_method=None).rolling(60).std()
    pd.testing.assert_frame_equal(ex["volatility"], expected, check_names=False)


def test_beta_recovers_a_known_loading() -> None:
    # Build returns with a controlled market beta: name k has r = k-th loading * market + noise.
    rng = np.random.default_rng(3)
    n_dates = 900
    dates = pd.date_range("2015-01-01", periods=n_dates, freq="B", tz="UTC")
    mkt = rng.standard_normal(n_dates) * 0.01
    betas = np.array([0.5, 1.0, 2.0])
    names = ["LO", "MID", "HI"]
    noise = rng.standard_normal((n_dates, 3)) * 0.002
    r = betas[None, :] * mkt[:, None] + noise
    close = pd.DataFrame(100.0 * np.exp(np.cumsum(r, axis=0)), index=dates, columns=names)
    ex = style_exposures(close, standardize=False, beta_window=252)
    # last-date beta exposure should be close to the true loadings.
    last = ex["beta"].iloc[-1]
    assert last["HI"] > last["MID"] > last["LO"]
    assert abs(last["HI"] - 2.0) < 0.4
    assert abs(last["LO"] - 0.5) < 0.4


def test_standardized_exposures_are_zscored_per_date() -> None:
    close, _ = _prices(seed=2)
    ex = style_exposures(close)  # standardize=True by default
    mom = ex["momentum"]
    # on a fully-populated late date, the cross-section is ~ mean 0, std 1.
    row = mom.iloc[-1].dropna()
    assert abs(float(row.mean())) < 1e-6
    assert abs(float(row.std(ddof=0)) - 1.0) < 0.2


def test_liquidity_present_only_with_volume() -> None:
    close, volume = _prices(seed=4)
    assert "liquidity" not in style_exposures(close, standardize=False)
    ex = style_exposures(close, volume=volume, standardize=False)
    assert "liquidity" in ex
    # log dollar-volume is finite on late dates.
    assert np.isfinite(ex["liquidity"].iloc[-1].to_numpy()).all()


def test_exposures_are_truncation_causal() -> None:
    close, volume = _prices(seed=5)
    full = style_exposures(close, volume=volume)
    trunc = style_exposures(close.iloc[:-40], volume=volume.iloc[:-40])
    # every exposure's early rows are byte-identical whether or not the future exists.
    for key, panel in trunc.items():
        pd.testing.assert_frame_equal(panel, full[key].iloc[: len(panel)], check_names=False)


def test_sector_dummies_are_one_hot() -> None:
    close, _ = _prices(seed=6, n_names=6, n_dates=10)
    sector_map = {
        "N00": "tech",
        "N01": "tech",
        "N02": "energy",
        "N03": "energy",
        "N04": "health",
        "N05": "health",
    }
    dummies = sector_dummies(sector_map, close.index, close.columns)
    assert set(dummies) == {"sector_tech", "sector_energy", "sector_health"}
    # exactly one sector is 1 for each name on each date.
    stacked = sum(d for d in dummies.values())
    assert np.allclose(stacked.to_numpy(), 1.0)
    assert dummies["sector_tech"]["N00"].iloc[0] == 1.0
    assert dummies["sector_tech"]["N02"].iloc[0] == 0.0


def test_market_intercept_off_by_default_is_byte_identical() -> None:
    close, volume = _prices(seed=9)
    baseline = style_exposures(close, volume=volume)
    explicit_off = style_exposures(close, volume=volume, market_intercept=False)
    assert set(baseline) == {"momentum", "short_reversal", "volatility", "beta", "liquidity"}
    assert set(explicit_off) == set(baseline)
    for key in baseline:
        pd.testing.assert_frame_equal(explicit_off[key], baseline[key], check_names=False)


def test_market_intercept_adds_constant_one_column() -> None:
    close, volume = _prices(seed=10)
    ex = style_exposures(close, volume=volume, market_intercept=True)
    assert "market" in ex
    market = ex["market"]
    assert market.shape == close.shape
    assert (market.index == close.index).all()
    assert (market.columns == close.columns).all()
    assert (market.to_numpy() == 1.0).all()


def test_market_intercept_does_not_perturb_other_exposures() -> None:
    close, volume = _prices(seed=11)
    without = style_exposures(close, volume=volume)
    with_intercept = style_exposures(close, volume=volume, market_intercept=True)
    for key in without:
        pd.testing.assert_frame_equal(with_intercept[key], without[key], check_names=False)
    assert set(with_intercept) == set(without) | {"market"}


def test_market_intercept_raw_also_constant_one_unstandardized() -> None:
    close, _ = _prices(seed=12)
    ex = style_exposures(close, standardize=False, market_intercept=True)
    assert (ex["market"].to_numpy() == 1.0).all()


def test_market_intercept_composes_with_factor_model_fit() -> None:
    from quant.risk import FactorModel

    close, volume = _prices(seed=13)
    ex = style_exposures(close, volume=volume, market_intercept=True)
    returns = close.pct_change(fill_method=None)
    fm = FactorModel.fit(returns, ex)
    assert list(fm.factor_cov.index) == list(ex)
    assert "market" in fm.factor_cov.index
    # a non-degenerate covariance: finite, symmetric, and the market row/col has some variance.
    cov = fm.factor_cov.to_numpy()
    assert np.isfinite(cov).all()
    np.testing.assert_allclose(cov, cov.T, atol=1e-10)
    assert fm.factor_cov.loc["market", "market"] > 0.0
    # factor returns were estimated for at least some dates (regression didn't degenerate).
    assert fm.factor_returns["market"].notna().sum() > 0


# --- F1 扩充:size 子项 ---------------------------------------------------------------


def _shares(names: list[str], seed: int = 100) -> pd.Series:
    rng = np.random.default_rng(seed)
    # spread across ~3 orders of magnitude so the cross-section of ln(mcap) is non-degenerate.
    return pd.Series(rng.uniform(5e6, 5e9, len(names)), index=names)


def test_size_off_by_default_is_byte_identical() -> None:
    close, volume = _prices(seed=20)
    baseline = style_exposures(close, volume=volume)
    # passing shares data but NOT flipping size=True must leave the output byte-identical.
    with_data_off = style_exposures(
        close, volume=volume, shares_outstanding=_shares(list(close.columns))
    )
    assert set(baseline) == {"momentum", "short_reversal", "volatility", "beta", "liquidity"}
    assert set(with_data_off) == set(baseline)
    for key in baseline:
        pd.testing.assert_frame_equal(with_data_off[key], baseline[key], check_names=False)


def test_size_requires_shares_outstanding() -> None:
    close, _ = _prices(seed=21)
    with pytest.raises(ValueError, match="shares_outstanding"):
        style_exposures(close, size=True)


def test_size_is_zscored_log_market_cap() -> None:
    close, _ = _prices(seed=22)
    shares = _shares(list(close.columns))
    ex = style_exposures(close, size=True, shares_outstanding=shares)
    assert "size" in ex
    expected = cs_zscore(np.log(close.mul(shares, axis=1)))
    pd.testing.assert_frame_equal(ex["size"], expected, check_names=False)


def test_size_raw_is_log_market_cap_unstandardized() -> None:
    close, _ = _prices(seed=23)
    shares = _shares(list(close.columns))
    ex = style_exposures(close, standardize=False, size=True, shares_outstanding=shares)
    expected = np.log(close.mul(shares, axis=1))
    pd.testing.assert_frame_equal(ex["size"], expected, check_names=False)


def test_size_missing_shares_is_nan_not_guessed() -> None:
    close, _ = _prices(seed=24)
    names = list(close.columns)
    shares = _shares(names).drop(names[0])  # first name has no shares
    ex = style_exposures(close, standardize=False, size=True, shares_outstanding=shares)
    assert ex["size"][names[0]].isna().all()
    assert np.isfinite(ex["size"][names[1]].iloc[-1])


def test_size_accepts_dict_shares() -> None:
    close, _ = _prices(seed=25)
    shares = _shares(list(close.columns))
    from_series = style_exposures(close, size=True, shares_outstanding=shares)["size"]
    from_dict = style_exposures(close, size=True, shares_outstanding=dict(shares))["size"]
    pd.testing.assert_frame_equal(from_series, from_dict, check_names=False)


def test_size_composes_with_factor_model_fit() -> None:
    from quant.risk import FactorModel

    close, volume = _prices(seed=26)
    shares = _shares(list(close.columns))
    ex = style_exposures(
        close, volume=volume, market_intercept=True, size=True, shares_outstanding=shares
    )
    assert "size" in ex
    returns = close.pct_change(fill_method=None)
    fm = FactorModel.fit(returns, ex)
    assert "size" in fm.factor_cov.index
    assert np.isfinite(fm.factor_cov.to_numpy()).all()
    assert fm.factor_returns["size"].notna().sum() > 0


# --- F1 扩充:行业哑变量子项 ----------------------------------------------------------


def _sector_map(names: list[str]) -> dict[str, str]:
    cats = ["tech", "energy", "health", "financials"]
    return {n: cats[i % len(cats)] for i, n in enumerate(names)}


def test_sector_off_by_default_is_byte_identical() -> None:
    close, volume = _prices(seed=30)
    baseline = style_exposures(close, volume=volume)
    with_data_off = style_exposures(
        close, volume=volume, sector_map=_sector_map(list(close.columns))
    )
    assert set(with_data_off) == set(baseline)
    for key in baseline:
        pd.testing.assert_frame_equal(with_data_off[key], baseline[key], check_names=False)


def test_sector_requires_sector_map() -> None:
    close, _ = _prices(seed=31)
    with pytest.raises(ValueError, match="sector_map"):
        style_exposures(close, sector=True)


def test_sector_adds_one_hot_dummy_columns_not_zscored() -> None:
    close, _ = _prices(seed=32, n_names=8)
    smap = _sector_map(list(close.columns))
    ex = style_exposures(close, sector=True, sector_map=smap)
    dummy_keys = {k for k in ex if k.startswith("sector_")}
    assert dummy_keys == {f"sector_{s}" for s in set(smap.values())}
    # one-hot: exactly one sector is 1 for every name on every date, values are literal 0/1.
    stacked = sum(ex[k] for k in dummy_keys)
    assert np.allclose(stacked.to_numpy(), 1.0)
    for k in dummy_keys:
        vals = set(np.unique(ex[k].to_numpy()))
        assert vals <= {0.0, 1.0}


def test_sector_dummies_match_standalone_builder() -> None:
    close, _ = _prices(seed=33, n_names=6)
    smap = _sector_map(list(close.columns))
    ex = style_exposures(close, sector=True, sector_map=smap)
    standalone = sector_dummies(smap, close.index, close.columns)
    for k, panel in standalone.items():
        pd.testing.assert_frame_equal(ex[k], panel, check_names=False)


def test_size_and_sector_truncation_causal() -> None:
    close, volume = _prices(seed=34)
    shares = _shares(list(close.columns))
    smap = _sector_map(list(close.columns))
    kw = dict(
        volume=volume,
        size=True,
        shares_outstanding=shares,
        sector=True,
        sector_map=smap,
        market_intercept=True,
    )
    full = style_exposures(close, **kw)  # type: ignore[arg-type]
    trunc = style_exposures(
        close.iloc[:-40],
        volume=volume.iloc[:-40],
        **{  # type: ignore[arg-type]
            k: v for k, v in kw.items() if k != "volume"
        },
    )
    for key, panel in trunc.items():
        pd.testing.assert_frame_equal(panel, full[key].iloc[: len(panel)], check_names=False)


def test_style_exposures_feed_factor_model_and_neutralize() -> None:
    from quant.risk import FactorModel, factor_neutralize

    close, volume = _prices(seed=7)
    ex = style_exposures(close, volume=volume)
    returns = close.pct_change(fill_method=None)
    fm = FactorModel.fit(returns, ex)
    assert list(fm.factor_cov.index) == list(ex)
    # a book neutralized against these real exposures has ~zero net exposure to each.
    w = pd.DataFrame(
        np.random.default_rng(8).standard_normal(close.shape),
        index=close.index,
        columns=close.columns,
    )
    book = factor_neutralize(ex)(w, {"close": close})
    late = book.index[-1]
    for panel in ex.values():
        net = float((book.loc[late] * panel.loc[late].fillna(0.0)).sum())
        assert abs(net) < 1e-6
