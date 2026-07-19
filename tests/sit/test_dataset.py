"""Sample construction: PIT indexing, official valid-sample filter, scaler semantics."""

import numpy as np
import pandas as pd
import pytest

from quant.sit.dataset import (
    SigScaler,
    build_samples,
    paper_splits,
    prices_from_panels,
    time_features_b,
)
from quant.sit.signature import window_signatures


def _prices(n_days: int = 40, n_assets: int = 3, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2021-01-04", periods=n_days)
    values = 50 * np.exp(np.cumsum(rng.normal(0, 0.01, size=(n_days, n_assets)), axis=0))
    return pd.DataFrame(values, index=dates, columns=[f"A{i}" for i in range(n_assets)])


def test_time_features_match_official_encoding() -> None:
    idx = pd.DatetimeIndex(["2020-01-02", "2020-12-31"])
    feats = time_features_b(idx)
    # official freq='b' stack: DayOfWeek, DayOfMonth, DayOfYear, each in [-0.5, 0.5]
    np.testing.assert_allclose(feats[0], [3 / 6 - 0.5, (2 - 1) / 30 - 0.5, (2 - 1) / 365 - 0.5])
    np.testing.assert_allclose(feats[1], [3 / 6 - 0.5, (31 - 1) / 30 - 0.5, (366 - 1) / 365 - 0.5])


def test_sample_indexing_is_point_in_time() -> None:
    window, horizon = 10, 4
    prices = _prices()
    samples = build_samples(prices, window, horizon)
    values = prices.to_numpy()
    own, _ = window_signatures(values, window)

    assert samples.n_samples == len(prices) - window - horizon
    i, t = 5, 2
    # signature window for (sample i, step t) starts at row i+t -> ends at row i+t+window-1,
    # strictly before the predicted day i+window+t
    np.testing.assert_allclose(samples.x_sigs[i, t], own[i + t].astype(np.float32))
    pred_row = i + window + t
    assert samples.pred_dates[i, t] == prices.index[pred_row].to_numpy()
    expected_ret = (values[pred_row + 1] - values[pred_row]) / (values[pred_row] + 1e-8)
    np.testing.assert_allclose(samples.fut_ret[i, t], expected_ret.astype(np.float32), rtol=1e-6)


def test_pred_range_filter_matches_official_rule() -> None:
    window, horizon = 10, 4
    prices = _prices()
    dates = prices.index
    pred_start, pred_end = dates[15], dates[30]
    samples = build_samples(
        prices, window, horizon, pred_start=str(pred_start.date()), pred_end=str(pred_end.date())
    )
    firsts = samples.pred_dates[:, 0].astype("datetime64[ns]")
    assert firsts.min() >= pred_start.to_numpy()
    # official filter bounds dates[i + window + horizon] (the day AFTER the last
    # prediction) by pred_end, so the last predicted day is at most pred_end - 1 row
    last_allowed = dates[dates.get_loc(pred_end) - 1]
    assert samples.pred_dates[:, -1].max() == last_allowed.to_numpy()

    with pytest.raises(ValueError, match="no sample"):
        build_samples(prices, window, horizon, pred_start="2030-01-01")


def test_scaler_standardises_per_position_and_keeps_zero_variance() -> None:
    samples = build_samples(_prices(), 10, 4)
    raw_x = samples.x_sigs.copy()
    scaler = SigScaler.fit(samples)
    scaler.transform_inplace(samples)

    np.testing.assert_allclose(samples.x_sigs.mean(axis=0), 0.0, atol=1e-4)
    np.testing.assert_allclose(samples.x_sigs.std(axis=0), 1.0, atol=1e-3)
    # diagonal cross entries are identically zero -> std 0 -> scale 1 -> stay zero
    diag = np.arange(samples.n_assets)
    assert np.all(samples.cross_sigs[:, :, diag, diag, 0] == 0.0)
    # round-trip against manual standardisation of one position
    manual = (raw_x[:, 0, 0, 0] - raw_x[:, 0, 0, 0].mean()) / raw_x[:, 0, 0, 0].std()
    np.testing.assert_allclose(samples.x_sigs[:, 0, 0, 0], manual, rtol=1e-3)


def test_paper_splits_ranges_and_context_padding() -> None:
    prices = _prices(n_days=260)
    dates = prices.index
    window, horizon = 20, 5
    train, val, test, _ = paper_splits(
        prices,
        window,
        horizon,
        train_range=(str(dates[0].date()), str(dates[99].date())),
        val_range=(str(dates[100].date()), str(dates[159].date())),
        test_range=(str(dates[160].date()), str(dates[-1].date())),
    )
    assert train.n_samples == 100 - window - horizon
    assert val.n_samples == 60 - window - horizon
    # test gets window+1 context rows before test_start -> predictions begin AT test_start
    assert pd.Timestamp(test.pred_dates[0, 0]) == dates[160]
    assert train.x_sigs.dtype == np.float32


def test_prices_from_panels_coverage_and_ffill() -> None:
    dates = pd.bdate_range("2022-01-03", periods=10)
    close = pd.DataFrame({"AAA": np.arange(10.0), "BBB": np.arange(10.0)}, index=dates)
    close.loc[dates[4], "AAA"] = np.nan  # interior gap -> ffilled
    close.loc[dates[:6], "BBB"] = np.nan  # 40% coverage -> dropped at min_coverage=0.9
    out = prices_from_panels({"close": close}, min_coverage=0.9)
    assert list(out.columns) == ["AAA"]
    assert out.loc[dates[4], "AAA"] == 3.0
    assert len(out) == 10
