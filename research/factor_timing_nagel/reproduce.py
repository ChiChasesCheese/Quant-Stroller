"""Reproduce Lehnherr, Mehta & Nagel (2025), "Optimal Factor Timing in a
High-Dimensional Setting" (Financial Analysts Journal 81(2)).

Runs the full pipeline on **real** Ken French factor returns (fetched once, then
served from the committed ``market_data/factors`` cache):

    factor returns  ─► factor-specific predictors ─► managed portfolios (G = X·F)
                    ─► 3-layer shrinkage + expanding-window OOS ─► Sharpe table

Two configurations, both reported by :func:`main`:

* **base** — the FF factor set x a handful of factor-specific predictors
  (momentum/vol/reversal). Modest dimension; timing beats the static book.
* **high-dim** — the same factors x a large predictor bank (many horizons +
  cross-factor momentum/vol) so KJ ≈ the training length. Here the un-shrunk
  (λ=0) book *collapses* while the shrunk book holds — the paper's headline.

Scope honesty: the paper's exact 0.81 also uses macroeconomic predictors and the
long/short valuation *spreads* of each factor (CRSP/Compustat leg holdings). Those
aren't obtainable offline, so this reproduces the *methodology* and its qualitative
result on the predictors computable from the return series themselves. Extending to
the paper's 131-factor JKP universe is a catalog addition, not an engine change.

Usage:  uv run python research/factor_timing_nagel/reproduce.py
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.data.factors.catalog import FF5_TIMING_FACTORS, HIGH_DIM_FACTORS
from quant.data.factors.ingest import factor_panel
from quant.factortiming.managed import build_managed
from quant.factortiming.predictors import (
    factor_momentum,
    factor_volatility,
    zscore_expanding,
)
from quant.factortiming.timing import TimingConfig, run_factor_timing

_START = datetime(1963, 7, 1, tzinfo=UTC)
_END = datetime(2022, 12, 31, tzinfo=UTC)
_OUT = Path(__file__).parent


def _base_predictors(factors: pd.DataFrame) -> dict[str, pd.DataFrame]:
    raw = {
        "mom12": factor_momentum(factors, lookback=12),
        "vol12": factor_volatility(factors, lookback=12),
        "rev1": -factors,
        "mom6": factor_momentum(factors, lookback=6),
    }
    return {k: zscore_expanding(v, min_periods=36) for k, v in raw.items()}


def _high_dim_predictors(factors: pd.DataFrame) -> dict[str, pd.DataFrame]:
    raw: dict[str, pd.DataFrame] = {}
    for h in (1, 3, 6, 12, 24, 36):
        raw[f"mom{h}"] = factor_momentum(factors, lookback=h)
        raw[f"vol{h}"] = factor_volatility(factors, lookback=max(h, 3))
    mom12 = factor_momentum(factors, lookback=12)
    vol12 = factor_volatility(factors, lookback=12)
    for d in factors.columns:
        raw[f"xmom_{d}"] = pd.DataFrame({c: mom12[d] for c in factors.columns}, index=factors.index)
        raw[f"xvol_{d}"] = pd.DataFrame({c: vol12[d] for c in factors.columns}, index=factors.index)
    return {k: zscore_expanding(v, min_periods=36) for k, v in raw.items()}


def _wide_predictor_bank(factors: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """A large factor-specific predictor bank: own momentum/vol at many horizons +
    every factor timed by every other factor's 12m momentum and volatility. With the
    ~20-factor high-dim book this crosses the paper's thousand-plus managed-portfolio
    scale (KJ >> the training length T)."""
    raw: dict[str, pd.DataFrame] = {}
    for h in (1, 2, 3, 4, 6, 9, 12, 18, 24, 30, 36, 48, 60):
        raw[f"mom{h}"] = factor_momentum(factors, lookback=h)
    for h in (3, 6, 12, 24, 36, 48):
        raw[f"vol{h}"] = factor_volatility(factors, lookback=h)
    mom6 = factor_momentum(factors, lookback=6)
    mom12 = factor_momentum(factors, lookback=12)
    vol12 = factor_volatility(factors, lookback=12)
    # every factor timed by every other factor's momentum (2 horizons) and volatility
    for d in factors.columns:
        raw[f"xm12_{d}"] = pd.DataFrame({c: mom12[d] for c in factors.columns}, index=factors.index)
        raw[f"xm6_{d}"] = pd.DataFrame({c: mom6[d] for c in factors.columns}, index=factors.index)
        raw[f"xvol_{d}"] = pd.DataFrame({c: vol12[d] for c in factors.columns}, index=factors.index)
    return {k: zscore_expanding(v, min_periods=36) for k, v in raw.items()}


def _annualized(returns: pd.Series) -> dict[str, float]:
    r = returns.dropna()
    return {
        "ann_return_pct": float(r.mean() * 12 * 100),
        "ann_vol_pct": float(r.std() * np.sqrt(12) * 100),
    }


def _run(name: str, factors: pd.DataFrame, preds: dict[str, pd.DataFrame], min_train: int) -> dict:
    m = build_managed(factors, preds)
    res = run_factor_timing(m, TimingConfig(min_train=min_train, oos_months=12))
    s = res.summary()
    out = {
        "config": name,
        "n_factors": m.n_factors,
        "n_managed_portfolios": len(m.columns),
        "min_train_months": min_train,
        "oos_start": str(res.oos_returns.index.min().date()),
        "oos_end": str(res.oos_returns.index.max().date()),
        "sharpe": {k: round(v, 4) for k, v in s.items() if k.startswith("sharpe")},
        "n_oos_months": int(s["n_oos_months"]),
        "annualized": {
            "timed": _annualized(res.oos_returns),
            "static": _annualized(res.static_returns),
            "equal_weight": _annualized(res.equal_weight_returns),
            "naive_lambda0": _annualized(res.naive_returns),
        },
        "chosen_lambda_counts": {
            str(float(k)): int(v)
            for k, v in pd.Series(res.chosen_lambda.values).value_counts().sort_index().items()
        },
    }
    return out


def main() -> None:
    ff = factor_panel(list(FF5_TIMING_FACTORS), _START, _END).dropna(how="any")
    # The high-dim book: FF5+MOM plus the deep-history Ken French Hi-Lo decile spreads
    # (~20 real anomaly factors). Crossed with the wide predictor bank this reaches the
    # paper's thousand-plus managed-portfolio scale from free, reachable data.
    hd = factor_panel(list(HIGH_DIM_FACTORS), _START, _END).dropna(how="any")
    results = [
        _run("base", ff, _base_predictors(ff), min_train=240),
        _run("high_dim_ff", ff, _high_dim_predictors(ff), min_train=120),
        _run("high_dim_spreads", hd, _wide_predictor_bank(hd), min_train=180),
    ]
    payload = {
        "paper": "Lehnherr, Mehta & Nagel (2025), FAJ 81(2)",
        "ff_factors": list(FF5_TIMING_FACTORS),
        "high_dim_factors": list(HIGH_DIM_FACTORS),
        "data_source": "Ken French Data Library (quant.data.factors); JKP 131-factor "
        "universe wired via JKPFactorSource (WRDS-gated, see README)",
        "results": results,
    }
    (_OUT / "reproduction_results.json").write_text(json.dumps(payload, indent=2))
    for r in results:
        print(
            f"\n[{r['config']}] KJ={r['n_managed_portfolios']} "
            f"OOS {r['oos_start']}->{r['oos_end']} (n={r['n_oos_months']})"
        )
        for k, v in r["sharpe"].items():
            print(f"    {k}: {v}")
    print(f"\nwrote {_OUT / 'reproduction_results.json'}")


if __name__ == "__main__":
    main()
