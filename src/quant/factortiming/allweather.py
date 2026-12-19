"""All-weather factor-timing tool: one standardized store → one pooled timed book.

The deployment-facing layer over the reproduction engine. Factor returns from every
market live in ONE :class:`~quant.data.factors.store.FactorReturnStore` under the
``(factor_id, date, ret)`` contract — Ken French US ids unprefixed, derived
libraries prefixed by home market (``CN_*`` fornax jqdata cross-section, ``FX_*``
Yahoo majors, ``CRYPTO_*`` OKX; refreshed by
``research/factor_timing_nagel/refresh_derived_factors.py``). Derived factors are
store-resident by design: the catalog maps *vendor-fetched* series, while these are
produced by our own pipelines, so the store IS their source of truth.

Pipeline: ``load_factor_library`` (markets → pooled monthly panel) →
``run_allweather`` → :class:`AllWeatherResult` carrying the OOS evidence (gross/net
Sharpe, benchmarks), the λ risk dashboard (stability diagnosis — an *ex-ante*
do-not-deploy signal), rotation turnover/cost, and the **deployable target book**
(per-factor weights for the next period, gross pinned to 1).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from quant.data.factors.store import FactorReturnStore
from quant.factortiming.managed import ManagedPortfolios, build_managed
from quant.factortiming.predictors import (
    factor_momentum,
    factor_volatility,
    zscore_expanding,
)
from quant.factortiming.shrinkage import kns_weights, ledoit_wolf_identity
from quant.factortiming.timing import (
    TimingConfig,
    TimingResult,
    _annualized_sharpe,
    _block_returns,
    run_factor_timing,
)

# prefix → market; ids without a known prefix are Ken French US series.
_PREFIX_MARKET = {
    "CN_": "cn.stock",
    "CNIDX_": "cn.index",  # the CN index-spread arm — kept a separate pool from cn.stock
    "FX_": "fx.spot",
    "CRYPTO_": "crypto.spot",
}

# per-market ONE-WAY cost (bps) per LEG. A unit factor weight moves TWO legs
# (long + short), so rotation cost = |Δw| x 2 x bps. Intra-factor rebalancing
# (inside each leg) is NOT modelled — every net number carries that caveat.
_LEGS = 2.0
DEFAULT_COSTS_BPS: Mapping[str, float] = {
    "us.stock": 10.0,
    "fx.spot": 3.0,
    "cn.stock": 15.0,
    "cn.index": 15.0,
    "crypto.spot": 25.0,
}

# λ-dashboard thresholds (see diagnose_lambda)
_PINNED_FRACTION = 0.8  # ≥ this fraction of picks at grid max → "pinned_max"
_FLIP_LOG10_GAP = 1.0  # consecutive picks differing by >1 order of magnitude = a flip
_UNSTABLE_FLIPS = 2  # ≥ this many flips in the recent window → "unstable"
_RECENT_WINDOW = 5


# markets where single-name shorting is not directly available — the short leg of an
# L/S factor there must be replaced by an index hedge / refinanced securities lending in deployment.
SHORT_CONSTRAINED_MARKETS = ("cn.stock", "cn.index")


def market_of(factor_id: str) -> str:
    """Home market of a factor id, inferred from its prefix (unprefixed = US/KF)."""
    for prefix, market in _PREFIX_MARKET.items():
        if factor_id.startswith(prefix):
            return market
    return "us.stock"


def load_factor_library(
    store: FactorReturnStore,
    markets: tuple[str, ...],
    *,
    start: pd.Timestamp | None = None,
    end: pd.Timestamp | None = None,
    exclude: tuple[str, ...] = (),
) -> pd.DataFrame:
    """Pooled ``date x factor_id`` panel for the chosen markets (complete rows only).

    Reads every store-resident factor whose :func:`market_of` is in ``markets`` and
    keeps only dates where the whole pooled panel is observed — the mean-variance
    pool needs a complete cross-section. ``exclude`` removes ids BEFORE the
    complete-row filter, so a short-history factor doesn't truncate the pool."""
    ids = [
        f for f in store.list_factors() if market_of(f) in set(markets) and f not in set(exclude)
    ]
    if not ids:
        raise ValueError(f"no factors found for markets {markets!r} in {store.root}")
    long = store.read(ids, start=start, end=end)
    wide = long.pivot(index="date", columns="factor_id", values="ret").sort_index()
    return wide.reindex(columns=sorted(ids)).dropna(how="any")


def standard_predictors(factors: pd.DataFrame, *, zscore_min: int) -> dict[str, pd.DataFrame]:
    """The one predictor recipe (same as the cross-market study): own momentum at
    1/3/6/12 periods + own vol at 6/12 + every factor timed by every factor's
    12-period momentum. All causally standardised (expanding z-score)."""
    raw: dict[str, pd.DataFrame] = {}
    for h in (1, 3, 6, 12):
        raw[f"mom{h}"] = factor_momentum(factors, lookback=h)
    for h in (6, 12):
        raw[f"vol{h}"] = factor_volatility(factors, lookback=h)
    mom12 = factor_momentum(factors, lookback=12)
    for d in factors.columns:
        raw[f"xmom_{d}"] = pd.DataFrame({c: mom12[d] for c in factors.columns}, index=factors.index)
    return {k: zscore_expanding(v, min_periods=zscore_min) for k, v in raw.items()}


def diagnose_lambda(picks: pd.Series, *, grid_max: float) -> str:
    """Classify the yearly λ picks into a deploy/no-deploy risk signal.

    - ``pinned_max``: the engine keeps choosing maximum shrinkage — it sees no
      timing signal; hold the static book instead of paying timing turnover.
    - ``unstable``: recent picks flip across orders of magnitude — the validation
      window cannot identify λ; treat any timing edge as unproven.
    - ``stable``: picks live in one order-of-magnitude regime — the precondition
      (not proof) for deploying the timed book."""
    vals = picks.dropna().astype(float)
    if len(vals) == 0:
        return "unstable"
    if (vals == grid_max).mean() >= _PINNED_FRACTION:
        return "pinned_max"
    recent = vals.tail(_RECENT_WINDOW).to_numpy()
    logs = np.log10(recent + 1e-3)
    flips = int((np.abs(np.diff(logs)) > _FLIP_LOG10_GAP).sum())
    return "unstable" if flips >= _UNSTABLE_FLIPS else "stable"


@dataclass(frozen=True)
class AllWeatherConfig:
    min_train: int = 120
    oos_months: int = 12
    periods_per_year: int = 12
    zscore_min: int = 24
    lambdas: tuple[float, ...] = TimingConfig().lambdas
    costs_bps: Mapping[str, float] = field(default_factory=lambda: dict(DEFAULT_COSTS_BPS))

    def timing(self) -> TimingConfig:
        return TimingConfig(
            min_train=self.min_train,
            oos_months=self.oos_months,
            periods_per_year=self.periods_per_year,
            lambdas=self.lambdas,
        )


@dataclass(frozen=True)
class AllWeatherResult:
    timing: TimingResult
    net_returns: pd.Series
    turnover: pd.Series
    lambda_diagnosis: str
    deploy_lambda: float
    target_weights: pd.Series  # deployable next-period book (gross = 1)
    target_asof: pd.Timestamp
    config: AllWeatherConfig = field(repr=False)

    @property
    def target_gross_by_market(self) -> dict[str, float]:
        gross = self.target_weights.abs()
        out: dict[str, float] = {}
        for fid, g in gross.items():
            m = market_of(str(fid))
            out[m] = out.get(m, 0.0) + float(g)
        return out

    def summary(self) -> dict[str, object]:
        ppy = self.config.periods_per_year
        s = self.timing.summary()
        return {
            "n_factors": len(self.target_weights),
            "oos_start": str(self.timing.oos_returns.index.min().date()),
            "oos_end": str(self.timing.oos_returns.index.max().date()),
            "n_oos_periods": int(s["n_oos_months"]),
            "sharpe_timed_gross": round(s["sharpe_timed"], 4),
            "sharpe_timed_net": round(_annualized_sharpe(self.net_returns, ppy), 4),
            "sharpe_static": round(s["sharpe_static"], 4),
            "sharpe_equal_weight": round(s["sharpe_equal_weight"], 4),
            "sharpe_naive_lambda0": round(s["sharpe_naive_lambda0"], 4),
            "ann_turnover_x": round(float(self.turnover.mean() * ppy), 2),
            "lambda_diagnosis": self.lambda_diagnosis,
            "deploy_lambda": float(self.deploy_lambda),
            "target_asof": str(self.target_asof.date()),
            "target_gross_by_market": {
                k: round(v, 4) for k, v in self.target_gross_by_market.items()
            },
            "cost_model": "rotation-layer x2 legs; excludes intra-factor turnover",
            "short_constrained_markets": sorted(
                {m for m in self.target_gross_by_market if m in SHORT_CONSTRAINED_MARKETS}
            ),
        }


def _deploy_lambda(managed: ManagedPortfolios, config: AllWeatherConfig) -> float:
    """λ* for the NEXT rebalance: argmax Sharpe over ALL completed validation blocks.

    Mirrors the harness's yearly selection exactly, but includes the final block
    (which the backtest could only use as OOS) — the deploy-time information set."""
    g = managed.returns.to_numpy(dtype=float)
    n = g.shape[0]
    oos = config.oos_months
    free = managed.free_mask
    positions = list(range(config.min_train - 1, n - oos, oos))
    if not positions:
        raise ValueError(
            f"not enough history for deploy-lambda: {n} managed periods, "
            f"need >= {config.min_train + oos}"
        )
    x = managed.predictor_lagged.to_numpy(dtype=float)
    fidx = managed.factor_index
    nk = managed.n_factors
    per_lambda: dict[float, list[np.ndarray]] = {lam: [] for lam in config.lambdas}
    for e in positions:
        rows = slice(e + 1, e + 1 + oos)
        train = g[: e + 1]
        mu = train.mean(axis=0)
        cov, _ = ledoit_wolf_identity(train)
        for lam in config.lambdas:
            w = kns_weights(mu, cov, lam=lam, t=train.shape[0], free_mask=free)
            per_lambda[lam].append(_block_returns(g, x, fidx, nk, w, rows)[0])
    best_lam, best_sr = config.lambdas[0], -np.inf
    for lam, blocks in per_lambda.items():
        sr = _annualized_sharpe(pd.Series(np.concatenate(blocks)), config.periods_per_year)
        if np.isfinite(sr) and sr > best_sr:
            best_sr, best_lam = sr, lam
    return float(best_lam)


def _target_book(
    managed: ManagedPortfolios,
    predictors: dict[str, pd.DataFrame],
    lam: float,
) -> pd.Series:
    """The deployable next-period book: full-sample KNS weights collapsed through the
    LATEST (unlagged) predictor values, gross rescaled to 1."""
    from quant.factortiming.managed import CONST_PREDICTOR
    from quant.factortiming.shrinkage import implied_factor_weights, rescale_rotation

    g = managed.returns.to_numpy(dtype=float)
    mu = g.mean(axis=0)
    cov, _ = ledoit_wolf_identity(g)
    w = kns_weights(mu, cov, lam=lam, t=g.shape[0], free_mask=managed.free_mask)
    # X_T per managed column: the CURRENT predictor value drives the t+1 book
    x_next = np.empty(len(managed.columns), dtype=float)
    for i, col in enumerate(managed.columns):
        fname, pname = col.rsplit("__", 1)
        if pname == CONST_PREDICTOR:
            x_next[i] = 1.0
        else:
            x_next[i] = float(predictors[pname][fname].iloc[-1])
    x_next = np.nan_to_num(x_next, nan=0.0)  # an unobservable predictor contributes 0
    implied = implied_factor_weights(w, x_next, managed.factor_index, managed.n_factors)
    book = rescale_rotation(implied)
    return pd.Series(book, index=managed.factor_names)


def run_allweather(
    library: pd.DataFrame,
    config: AllWeatherConfig | None = None,
) -> AllWeatherResult:
    """Full evaluation + deploy pass over a pooled factor library panel."""
    config = config or AllWeatherConfig()
    preds = standard_predictors(library, zscore_min=config.zscore_min)
    managed = build_managed(library, preds)
    res = run_factor_timing(managed, config.timing())

    # rotation-layer turnover, charged at each factor's home-market cost
    dw = res.implied_weights.diff().abs()
    if len(dw) > 0:
        dw.iloc[0] = res.implied_weights.iloc[0].abs()
    cost_vec = pd.Series(
        {c: _LEGS * config.costs_bps.get(market_of(str(c)), 0.0) / 1e4 for c in res.implied_weights}
    )
    turnover = dw.sum(axis=1)
    net = res.oos_returns - (dw * cost_vec).sum(axis=1)

    lam_star = _deploy_lambda(managed, config)
    target = _target_book(managed, preds, lam_star)
    return AllWeatherResult(
        timing=res,
        net_returns=net,
        turnover=turnover,
        lambda_diagnosis=diagnose_lambda(res.chosen_lambda, grid_max=max(config.lambdas)),
        deploy_lambda=lam_star,
        target_weights=target,
        target_asof=library.index[-1],
        config=config,
    )
