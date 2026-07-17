"""Sample construction for SIT — rolling signature windows over a close panel.

Replicates the official ``Dataset_Sig`` exactly (window indexing, valid-sample
filter, future-return convention, calendar features, feature scaling), but
computes each window's signatures once via :mod:`quant.sit.signature` instead of
re-deriving them per (sample, horizon-step) in Python loops.

Point-in-time layout for a sample starting at row ``i`` with window ``W`` and
horizon ``H``: horizon step ``t`` predicts the close-to-close return of day
``i+W+t`` -> ``i+W+t+1``, and its signature window covers rows
``[i+t, i+W+t)`` — i.e. features end the day *before* the predicted return
starts, so no step sees its own future.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from numpy.typing import NDArray

from quant.sit.signature import window_signatures

FloatArray = NDArray[np.float64]
Float32Array = NDArray[np.float32]

_RET_EPS = 1e-8  # official denominator guard in future-return computation


def time_features_b(index: pd.DatetimeIndex) -> FloatArray:
    """Business-day calendar features, official ``time_features(..., freq='b')`` order.

    Day-of-week / day-of-month / day-of-year, each affine-scaled to ``[-0.5, 0.5]``.
    """
    return np.stack(
        [
            index.dayofweek.to_numpy() / 6.0 - 0.5,
            (index.day.to_numpy() - 1) / 30.0 - 0.5,
            (index.dayofyear.to_numpy() - 1) / 365.0 - 0.5,
        ],
        axis=-1,
    )


@dataclass(frozen=True)
class SitSamples:
    """Materialised sample tensors for one chronological split.

    ``n`` samples x ``horizon`` steps x ``n_assets`` assets; ``x_sigs`` carries the
    2 own-signature features, ``cross_sigs`` the pairwise cross-signature (trailing
    singleton channel matches the official cache layout).
    """

    x_sigs: Float32Array  # (n, horizon, n_assets, 2)
    cross_sigs: Float32Array  # (n, horizon, n_assets, n_assets, 1)
    fut_ret: Float32Array  # (n, horizon, n_assets)
    date_feats: Float32Array  # (n, horizon, 3)
    pred_dates: NDArray[np.datetime64]  # (n, horizon) — day whose next-day return is predicted
    assets: list[str]

    @property
    def n_samples(self) -> int:
        return int(self.x_sigs.shape[0])

    @property
    def horizon(self) -> int:
        return int(self.x_sigs.shape[1])

    @property
    def n_assets(self) -> int:
        return int(self.x_sigs.shape[2])


@dataclass(frozen=True)
class SigScaler:
    """The official per-flattened-position standardiser.

    The official code fits ``sklearn.StandardScaler`` on rows of
    ``concat(x_sigs.ravel(), cross_sigs.ravel())`` — so every (horizon-step,
    asset, feature) position gets its own mean/std across training samples.
    Zero-variance positions (e.g. the cross diagonal) keep scale 1, as sklearn does.
    """

    mean_x: FloatArray  # (horizon, n_assets, 2)
    std_x: FloatArray
    mean_cross: FloatArray  # (horizon, n_assets, n_assets, 1)
    std_cross: FloatArray

    @staticmethod
    def fit(samples: SitSamples) -> SigScaler:
        mean_x = samples.x_sigs.mean(axis=0, dtype=np.float64)
        std_x = samples.x_sigs.std(axis=0, dtype=np.float64)
        mean_c = samples.cross_sigs.mean(axis=0, dtype=np.float64)
        std_c = samples.cross_sigs.std(axis=0, dtype=np.float64)
        return SigScaler(
            mean_x=mean_x,
            std_x=np.where(std_x == 0.0, 1.0, std_x),
            mean_cross=mean_c,
            std_cross=np.where(std_c == 0.0, 1.0, std_c),
        )

    def transform_inplace(self, samples: SitSamples) -> SitSamples:
        """Standardise ``samples`` in place (arrays are large; no copies) and return it."""
        np.subtract(samples.x_sigs, self.mean_x, out=samples.x_sigs, casting="unsafe")
        np.divide(samples.x_sigs, self.std_x, out=samples.x_sigs, casting="unsafe")
        np.subtract(samples.cross_sigs, self.mean_cross, out=samples.cross_sigs, casting="unsafe")
        np.divide(samples.cross_sigs, self.std_cross, out=samples.cross_sigs, casting="unsafe")
        return samples


def build_samples(
    prices: pd.DataFrame,
    window: int,
    horizon: int,
    *,
    pred_start: str | None = None,
    pred_end: str | None = None,
) -> SitSamples:
    """Materialise every valid sample from a ``date x asset`` close-price frame.

    Mirrors the official valid-sample rule: start rows ``i`` in
    ``range(T - window - horizon)`` kept when the first predicted day
    (``dates[i+window]``) is ``>= pred_start`` and the day *after* the last
    predicted day (``dates[i+window+horizon]``) is ``<= pred_end``.
    """
    if prices.isna().to_numpy().any():
        raise ValueError("prices contain NaN — forward-fill / trim before building samples")
    values = prices.to_numpy(dtype=np.float64)
    dates = pd.DatetimeIndex(prices.index)
    n_days = len(dates)

    max_start = n_days - window - horizon
    if max_start <= 0:
        raise ValueError(f"need > {window + horizon} rows, got {n_days}")
    starts = np.arange(max_start)
    first_pred = dates[starts + window]
    after_last = dates[starts + window + horizon]
    keep = np.ones(max_start, dtype=bool)
    if pred_start is not None:
        keep &= first_pred >= pd.Timestamp(pred_start)
    if pred_end is not None:
        keep &= after_last <= pd.Timestamp(pred_end)
    starts = starts[keep]
    if starts.size == 0:
        raise ValueError("no sample satisfies pred_start / pred_end")

    own, cross = window_signatures(values, window)

    # Sample i, step t -> window starting at row starts[i] + t.
    win_idx = starts[:, None] + np.arange(horizon)[None, :]
    x_sigs = own[win_idx].astype(np.float32)
    cross_sigs = cross[win_idx][..., None].astype(np.float32)

    pred_idx = win_idx + window  # day whose next-day return is predicted
    fut_ret = ((values[pred_idx + 1] - values[pred_idx]) / (values[pred_idx] + _RET_EPS)).astype(
        np.float32
    )
    feats = time_features_b(dates)
    date_feats = feats[pred_idx].astype(np.float32)
    pred_dates = dates.to_numpy()[pred_idx]

    return SitSamples(
        x_sigs=x_sigs,
        cross_sigs=cross_sigs,
        fut_ret=fut_ret,
        date_feats=date_feats,
        pred_dates=pred_dates,
        assets=[str(c) for c in prices.columns],
    )


def _between(prices: pd.DataFrame, start: object, end: object) -> pd.DataFrame:
    idx = pd.DatetimeIndex(prices.index)
    mask = (idx >= pd.Timestamp(str(start))) & (idx <= pd.Timestamp(str(end)))
    return prices.loc[mask]


def paper_splits(
    prices: pd.DataFrame,
    window: int,
    horizon: int,
    *,
    train_range: tuple[str, str] = ("2000-01-01", "2016-12-31"),
    val_range: tuple[str, str] = ("2017-01-01", "2019-12-31"),
    test_range: tuple[str, str] = ("2020-01-01", "2024-12-31"),
) -> tuple[SitSamples, SitSamples, SitSamples, SigScaler]:
    """The official chronological protocol: split, fit scaler on train, scale all three.

    Train and validation windows are cut hard at their ranges (so their earliest
    samples burn ``window + horizon`` rows as context, exactly as the official
    code does); the test frame is padded with ``window + 1`` context rows before
    ``test_start`` and then filtered on prediction dates.
    """
    train = build_samples(_between(prices, train_range[0], train_range[1]), window, horizon)
    val = build_samples(_between(prices, val_range[0], val_range[1]), window, horizon)

    test_start, test_end = test_range
    ix = int(prices.index.get_indexer([pd.Timestamp(test_start)], method="bfill")[0])
    ctx_start = prices.index[max(ix - (window + 1), 0)]
    test = build_samples(
        _between(prices, ctx_start, test_end),
        window,
        horizon,
        pred_start=test_start,
        pred_end=test_end,
    )

    scaler = SigScaler.fit(train)
    for split in (train, val, test):
        scaler.transform_inplace(split)
    return train, val, test, scaler


def prices_from_panels(
    panels: dict[str, pd.DataFrame],
    *,
    min_coverage: float = 1.0,
) -> pd.DataFrame:
    """Adapt an ``ohlcv_panels(...)`` bundle to the dense close frame SIT needs.

    Keeps assets whose close series covers at least ``min_coverage`` of the panel's
    rows, forward-fills interior gaps, then drops any leading rows still missing.
    The paper's protocol assumes a survivor-free dense panel — on fornax pass a
    PIT-masked panel and accept the coverage cut, and read the caveat in
    ``research/sit_reproduction/README.md`` before quoting results.
    """
    close = panels["close"]
    coverage = close.notna().mean(axis=0)
    kept = close.loc[:, coverage >= min_coverage].ffill()
    return kept.dropna(axis=0, how="any")
