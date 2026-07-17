"""Expanding-window out-of-sample harness for high-dimensional factor timing.

Reproduces the evaluation protocol of Lehnherr, Mehta & Nagel (2025):

* a rolling **expanding** window — training grows from ``min_train`` months, each
  rebalance recomputes weights on *all* history to date;
* λ (the weight-shrinkage strength) is chosen once per year to maximise the Sharpe
  ratio over the **cumulative** set of past 12-month validation blocks;
* the chosen weights are then held for the following 12 months out of sample.

Every strategy variant (timed, static, equal-weight, and the λ=0 ablation) is scored
on the *same* out-of-sample blocks, so the Sharpe differences are apples-to-apples.
The realised return each month is ``(w·G_t)/gross_t`` where ``gross_t`` is the
period gross of the implied per-factor weights — i.e. the factor-rotation (layer-3)
constraint applied at realisation."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from quant.factortiming.managed import ManagedPortfolios
from quant.factortiming.shrinkage import kns_weights, ledoit_wolf_identity

_STATIC_LAMBDA = 1e12  # λ→∞ proxy: drives every timing weight to ~0 (raw factors only)


@dataclass(frozen=True)
class TimingConfig:
    min_train: int = 240
    val_months: int = 12
    oos_months: int = 12
    lambdas: tuple[float, ...] = (
        0.0,
        0.01,
        0.03,
        0.1,
        0.3,
        1.0,
        3.0,
        10.0,
        30.0,
        100.0,
        300.0,
        1000.0,
    )
    periods_per_year: int = 12

    def __post_init__(self) -> None:
        # the harness books the naive (un-shrunk) benchmark from the λ=0.0 cell of the
        # per-λ block cache — a grid without it would KeyError deep in assembly.
        if 0.0 not in self.lambdas:
            raise ValueError("TimingConfig.lambdas must include 0.0 (the naive benchmark)")


@dataclass(frozen=True)
class TimingResult:
    oos_returns: pd.Series
    static_returns: pd.Series
    equal_weight_returns: pd.Series
    naive_returns: pd.Series
    chosen_lambda: pd.Series
    # The book actually held each OOS period: per-factor implied weights after the
    # layer-3 gross=1 rescale (date x factor). This is what deployment trades, and
    # what turnover / cost accounting reads.
    implied_weights: pd.DataFrame = field(default_factory=pd.DataFrame)
    config: TimingConfig = field(default_factory=lambda: TimingConfig(), repr=False)

    def _sharpe(self, r: pd.Series) -> float:
        return _annualized_sharpe(r, self.config.periods_per_year)

    def summary(self) -> dict[str, float]:
        return {
            "sharpe_timed": self._sharpe(self.oos_returns),
            "sharpe_static": self._sharpe(self.static_returns),
            "sharpe_equal_weight": self._sharpe(self.equal_weight_returns),
            "sharpe_naive_lambda0": self._sharpe(self.naive_returns),
            "n_oos_months": float(len(self.oos_returns)),
        }


def _annualized_sharpe(returns: pd.Series, periods_per_year: int) -> float:
    r = returns.dropna()
    if len(r) < 2:
        return float("nan")
    sd = float(r.std())
    if sd == 0.0:
        return float("nan")
    return float(r.mean() / sd * np.sqrt(periods_per_year))


def _block_returns(
    g: np.ndarray,
    x: np.ndarray,
    factor_index: np.ndarray,
    n_factors: int,
    w: np.ndarray,
    rows: slice,
) -> tuple[np.ndarray, np.ndarray]:
    """Realised rotation-constrained returns + traded per-factor weights over ``rows``.

    Returns ``(returns, weights)`` where ``weights`` is the (periods x factors) book
    after the layer-3 gross=1 rescale — the exposures actually held each period."""
    g_oos = g[rows]
    x_oos = x[rows]
    raw = g_oos @ w  # w·G_t  (== Σ_k implied_{k,t}·F_{k,t})
    contrib = x_oos * w[None, :]  # per-column implied contribution
    implied = np.zeros((g_oos.shape[0], n_factors), dtype=float)
    np.add.at(implied.T, factor_index, contrib.T)
    gross = np.abs(implied).sum(axis=1)
    gross = np.where(gross <= 0.0, np.nan, gross)
    return np.asarray(raw / gross, dtype=float), implied / gross[:, None]


def _equal_weight_block(
    g: np.ndarray, free_mask: np.ndarray, factor_index: np.ndarray, n_factors: int, rows: slice
) -> np.ndarray:
    """Equal-weight (1/K each factor) benchmark over ``rows`` — mean of the raw factors."""
    free_cols = np.where(free_mask)[0]
    return np.asarray(g[rows][:, free_cols].mean(axis=1), dtype=float)


def run_factor_timing(
    managed: ManagedPortfolios,
    config: TimingConfig | None = None,
) -> TimingResult:
    """Run the full expanding-window OOS factor-timing evaluation.

    Returns a :class:`TimingResult` with aligned monthly OOS return series for the
    timed strategy and its three benchmarks, plus the λ chosen at each rebalance."""
    config = config or TimingConfig()
    g = managed.returns.to_numpy(dtype=float)
    x = managed.predictor_lagged.to_numpy(dtype=float)
    dates = managed.returns.index
    n = g.shape[0]
    fidx = managed.factor_index
    nk = managed.n_factors
    free = managed.free_mask
    oos = config.oos_months

    # annual rebalance positions: first uses exactly `min_train` rows, each needs a
    # full `oos` months of realised returns after it.
    positions = list(range(config.min_train - 1, n - oos, oos))
    if len(positions) < 2:
        raise ValueError(
            f"not enough history: {n} managed months, need >= min_train+2*oos "
            f"({config.min_train + 2 * oos})"
        )

    # Precompute each rebalance's block returns for every candidate λ (+ static + EW).
    # Covariance/mean depend only on the position, so compute once and sweep λ.
    blocks: dict[int, dict[float, tuple[np.ndarray, np.ndarray]]] = {}
    static_blk: dict[int, np.ndarray] = {}
    ew_blk: dict[int, np.ndarray] = {}
    for e in positions:
        rows = slice(e + 1, e + 1 + oos)
        train = g[: e + 1]
        mu = train.mean(axis=0)
        cov, _ = ledoit_wolf_identity(train)
        t_len = train.shape[0]
        per_lambda: dict[float, tuple[np.ndarray, np.ndarray]] = {}
        for lam in config.lambdas:
            w = kns_weights(mu, cov, lam=lam, t=t_len, free_mask=free)
            per_lambda[lam] = _block_returns(g, x, fidx, nk, w, rows)
        blocks[e] = per_lambda
        w_static = kns_weights(mu, cov, lam=_STATIC_LAMBDA, t=t_len, free_mask=free)
        static_blk[e] = _block_returns(g, x, fidx, nk, w_static, rows)[0]
        ew_blk[e] = _equal_weight_block(g, free, fidx, nk, rows)

    # Assemble OOS: block i (i>=1) picks λ maximising cumulative-validation Sharpe over
    # blocks 0..i-1; block 0 is validation-only (the burn-in year).
    timed_parts: list[pd.Series] = []
    static_parts: list[pd.Series] = []
    ew_parts: list[pd.Series] = []
    naive_parts: list[pd.Series] = []
    weight_parts: list[pd.DataFrame] = []
    chosen: dict[pd.Timestamp, float] = {}

    for i in range(1, len(positions)):
        e = positions[i]
        block_dates = dates[e + 1 : e + 1 + oos]
        # choose λ on the concatenated prior validation blocks
        best_lam, best_sr = config.lambdas[0], -np.inf
        for lam in config.lambdas:
            val = np.concatenate([blocks[positions[j]][lam][0] for j in range(i)])
            sr = _annualized_sharpe(pd.Series(val), config.periods_per_year)
            if np.isfinite(sr) and sr > best_sr:
                best_sr, best_lam = sr, lam
        chosen[block_dates[0]] = best_lam
        ret_blk, w_blk = blocks[e][best_lam]
        timed_parts.append(pd.Series(ret_blk, index=block_dates))
        weight_parts.append(pd.DataFrame(w_blk, index=block_dates, columns=managed.factor_names))
        static_parts.append(pd.Series(static_blk[e], index=block_dates))
        ew_parts.append(pd.Series(ew_blk[e], index=block_dates))
        naive_parts.append(pd.Series(blocks[e][0.0][0], index=block_dates))

    return TimingResult(
        oos_returns=pd.concat(timed_parts),
        static_returns=pd.concat(static_parts),
        equal_weight_returns=pd.concat(ew_parts),
        naive_returns=pd.concat(naive_parts),
        chosen_lambda=pd.Series(chosen),
        implied_weights=pd.concat(weight_parts),
        config=config,
    )
