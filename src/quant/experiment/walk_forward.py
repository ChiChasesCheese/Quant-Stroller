"""Rolling re-estimation walk-forward (Davey WF + purged/embargo splits).

Default ``run_experiment`` freezes one ``signal_fn`` across all purged OOS folds.
This module adds the optional path where parameters are selected on each (or the
first) purged *training* window, applied only to the following OOS fold, and
stitched — emitting a ``param_drift`` curve as stability evidence.

Modes
-----
``once``
    Fit the grid once on the first fold's train window; freeze those params for
    every subsequent OOS fold.
``rolling``
    Re-fit the grid on every fold's train window (classic walk-forward).
"""

from __future__ import annotations

import itertools
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Literal

import numpy as np
import pandas as pd

from quant.backtest.engine import SignalFn
from quant.experiment.splits import purged_embargo_split

ReestimateMode = Literal["once", "rolling"]
SignalFactory = Callable[..., SignalFn]


def grid_combinations(grid: Mapping[str, Sequence[Any]]) -> list[dict[str, Any]]:
    """Materialize a non-empty parameter grid in deterministic insertion order."""
    keys = list(grid)
    if not keys:
        return [{}]
    empty = [key for key in keys if not grid[key]]
    if empty:
        raise ValueError(f"parameter grid dimensions must be non-empty: {empty}")
    return [
        dict(zip(keys, values, strict=True))
        for values in itertools.product(*(grid[k] for k in keys))
    ]


def grid_size(grid: Mapping[str, Sequence[Any]]) -> int:
    """Cartesian product size of ``grid`` (at least 1 for an empty grid)."""
    return len(grid_combinations(grid))


def _sharpe(returns: pd.Series, periods_per_year: int) -> float:
    r = returns.dropna()
    if len(r) < 2:
        return float("nan")
    sd = float(r.std(ddof=1))
    if sd <= 0 or not np.isfinite(sd):
        return float("nan")
    return float(r.mean() / sd * np.sqrt(periods_per_year))


def _portfolio_on(
    signal_fn: SignalFn,
    bundle: dict[str, pd.DataFrame],
    dates: pd.DatetimeIndex,
    *,
    fee: float | pd.DataFrame,
) -> tuple[pd.Series, pd.DataFrame, pd.DataFrame]:
    """Causal portfolio returns / weights / asset rets on ``dates`` (no lookahead)."""
    close = bundle["close"]
    if len(dates) == 0:
        empty = pd.DataFrame()
        return pd.Series(dtype=float), empty, empty
    end = dates.max()
    win = {k: v.loc[:end] for k, v in bundle.items()}
    w = signal_fn(win).shift(1).reindex(close.loc[:end].index).fillna(0.0)
    w_slice = w.loc[dates]
    rets = close.pct_change(fill_method=None).loc[dates]
    dw = w_slice.diff().abs().fillna(0.0)
    if isinstance(fee, pd.DataFrame):
        cost = (dw * fee.reindex(index=dw.index, columns=dw.columns).fillna(0.0)).sum(axis=1)
    else:
        cost = dw.sum(axis=1) * fee
    port = (w_slice * rets).sum(axis=1) - cost
    return port, w_slice, rets


def select_params(
    signal_factory: SignalFactory,
    bundle: dict[str, pd.DataFrame],
    train: pd.DatetimeIndex,
    *,
    grid: Mapping[str, Sequence[Any]],
    fee: float | pd.DataFrame,
    periods_per_year: int,
) -> tuple[dict[str, Any], float]:
    """Pick the grid combo with the best in-sample Sharpe on ``train`` only."""
    best_params: dict[str, Any] | None = None
    best_sr = float("-inf")
    for params in grid_combinations(grid):
        signal_fn = signal_factory(**params)
        port, _, _ = _portfolio_on(signal_fn, bundle, train, fee=fee)
        sr = _sharpe(port, periods_per_year)
        score = sr if np.isfinite(sr) else float("-inf")
        if score > best_sr:
            best_sr = score
            best_params = params
    if best_params is None:  # pragma: no cover - combinations are always non-empty
        best_params = {}
        best_sr = float("nan")
    return best_params, float(best_sr) if np.isfinite(best_sr) else float("nan")


def reestimate_oos_returns(
    signal_factory: SignalFactory,
    bundle: dict[str, pd.DataFrame],
    *,
    grid: Mapping[str, Sequence[Any]],
    n_folds: int,
    embargo: int,
    fee: float | pd.DataFrame,
    mode: ReestimateMode = "rolling",
    periods_per_year: int = 252,
) -> tuple[pd.Series, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Purged walk-forward with per-window (or once) parameter re-estimation.

    Returns ``(oos_returns, oos_weights, oos_asset_returns, param_drift)``.
    ``param_drift`` has one row per fold: selected params, IS Sharpe, OOS Sharpe.

    Note ``param_drift``'s ``oos_sharpe`` is NOT the same statistic as
    :class:`quant.experiment.harness.FoldStats`'s ``sharpes[i]``, even though both are "the
    Sharpe of fold i" and both end up in ``ExperimentResult.detail`` on this path. This one is
    **pre-financing** (the financing charge is applied later, in ``precompute_experiment``) and
    is computed straight off the fold return series by :func:`_sharpe`, so it keeps the fold's
    first bar. ``FoldStats.sharpes`` is post-financing and goes through an equity-curve
    round-trip, which consumes that first bar. The gap is real (measured at ~0.2 of Sharpe on a
    charged book), so a reader comparing the two columns is not looking at a bug — but they must
    know which basis they are on. Unlike this column, ``FoldStats`` is produced on every path.
    """
    if mode not in ("once", "rolling"):
        raise ValueError(f"mode must be 'once' or 'rolling', got {mode!r}")

    close = bundle["close"]
    folds = purged_embargo_split(close.index, n_folds=n_folds, embargo=embargo)
    pieces: list[pd.Series] = []
    weight_pieces: list[pd.DataFrame] = []
    return_pieces: list[pd.DataFrame] = []
    drift_rows: list[dict[str, Any]] = []

    frozen: dict[str, Any] | None = None
    for fold_i, (train, test) in enumerate(folds):
        if mode == "once":
            if frozen is None:
                frozen, is_sr = select_params(
                    signal_factory,
                    bundle,
                    train,
                    grid=grid,
                    fee=fee,
                    periods_per_year=periods_per_year,
                )
            else:
                is_sr = float("nan")
            params = frozen
        else:
            params, is_sr = select_params(
                signal_factory,
                bundle,
                train,
                grid=grid,
                fee=fee,
                periods_per_year=periods_per_year,
            )

        signal_fn = signal_factory(**params)
        port, w_test, rets_test = _portfolio_on(signal_fn, bundle, test, fee=fee)
        pieces.append(port)
        weight_pieces.append(w_test)
        return_pieces.append(rets_test)
        drift_rows.append(
            {
                "fold": fold_i,
                "train_end": train.max(),
                "test_start": test.min(),
                "test_end": test.max(),
                "is_sharpe": is_sr,
                "oos_sharpe": _sharpe(port, periods_per_year),
                **params,
            }
        )

    if not pieces:
        empty = pd.DataFrame()
        return pd.Series(dtype=float), empty, empty, pd.DataFrame(columns=["fold"])

    weights = pd.concat(weight_pieces).sort_index().fillna(0.0)
    returns = pd.concat(return_pieces).reindex_like(weights).fillna(0.0)
    oos = pd.concat(pieces)
    drift = pd.DataFrame(drift_rows)
    return oos, weights, returns, drift
