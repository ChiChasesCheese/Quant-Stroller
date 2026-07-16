"""Dimension dose-response: is the timing premium REALLY (just) about dimensionality?

The cross-market study found single small markets (K=4-6 factors) show no timing
premium while high-dimensional books do. Three confounds could explain the small
markets' failure instead of dimension: (a) shorter samples, (b) cruder factor
libraries, (c) unstable lambda selection. This experiment holds the market fixed
(US, the deepest & cleanest factor set) and varies ONLY the dimension:

* K in {4, 8, 12, 16, 20} factors taken as PREFIXES of the pre-registered
  ``HIGH_DIM_FACTORS`` catalog order (no cherry-picking), plus disjoint /
  seeded-random subsets at each K < 20 to measure dispersion across factor choice.
* Predictor recipe fixed (the cross-market standard: own mom 1/3/6/12 + own vol
  6/12 + cross-factor mom12 + const), so KJ = K x (7 + K): 44 / 120 / 228 / 368 / 540.
* Two windows: FULL (1963+, min_train=180 - the US luxury) and SHORT (2004+,
  min_train=96 - matched to the FX/CN data length), so dimension and sample
  length are separated.

Reading the output: if K=4 on US already shows no premium even on the FULL
window, dimension is the binding constraint everywhere and the small markets'
failure needs no other explanation. If K=4 on US works on FULL but dies on
SHORT, sample length shares the blame.

Usage:  uv run python research/factor_timing_nagel/dimension_study.py
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.allweather import lambda_flip_rate
from quant.data.factors.catalog import HIGH_DIM_FACTORS
from quant.data.factors.ingest import factor_panel
from quant.factortiming.managed import build_managed
from quant.factortiming.predictors import (
    factor_momentum,
    factor_volatility,
    zscore_expanding,
)
from quant.factortiming.timing import TimingConfig, run_factor_timing

_OUT = Path(__file__).parent
_K_GRID = (4, 8, 12, 16, 20)
_N_RANDOM = 4  # seeded random subsets per K (dispersion), in addition to the prefix
_SEED = 20260716  # fixed & documented - vary the subset, never the verdict


def _standard_predictors(factors: pd.DataFrame, min_periods: int) -> dict[str, pd.DataFrame]:
    raw: dict[str, pd.DataFrame] = {}
    for h in (1, 3, 6, 12):
        raw[f"mom{h}"] = factor_momentum(factors, lookback=h)
    for h in (6, 12):
        raw[f"vol{h}"] = factor_volatility(factors, lookback=h)
    mom12 = factor_momentum(factors, lookback=12)
    for d in factors.columns:
        raw[f"xmom_{d}"] = pd.DataFrame({c: mom12[d] for c in factors.columns}, index=factors.index)
    return {k: zscore_expanding(v, min_periods=min_periods) for k, v in raw.items()}


def _subsets(k: int, rng: np.random.Generator) -> list[tuple[str, list[str]]]:
    """Prefix subset (pre-registered order) + seeded random subsets for dispersion."""
    all_names = list(HIGH_DIM_FACTORS)
    subs: list[tuple[str, list[str]]] = [("prefix", all_names[:k])]
    if k < len(all_names):
        for i in range(_N_RANDOM):
            pick = sorted(rng.choice(len(all_names), size=k, replace=False).tolist())
            subs.append((f"rand{i}", [all_names[j] for j in pick]))
    return subs


def _run_one(factors: pd.DataFrame, *, min_train: int, zscore_min: int) -> dict[str, float]:
    preds = _standard_predictors(factors, min_periods=zscore_min)
    m = build_managed(factors, preds)
    res = run_factor_timing(m, TimingConfig(min_train=min_train, oos_months=12))
    s = res.summary()
    # the SAME function the tool ships (quant.allweather.lambda_flip_rate), so the
    # study's numbers and the deployed monitor can never drift apart
    flips = lambda_flip_rate(res.chosen_lambda)
    return {
        "kj": float(len(m.columns)),
        "sharpe_timed": s["sharpe_timed"],
        "sharpe_static": s["sharpe_static"],
        "sharpe_naive": s["sharpe_naive_lambda0"],
        "premium_vs_static": s["sharpe_timed"] - s["sharpe_static"],
        "premium_vs_naive": s["sharpe_timed"] - s["sharpe_naive_lambda0"],
        "n_oos": s["n_oos_months"],
        "lambda_flip_rate": flips,
    }


def main() -> None:
    full = factor_panel(
        list(HIGH_DIM_FACTORS),
        datetime(1963, 7, 1, tzinfo=UTC),
        datetime(2022, 12, 31, tzinfo=UTC),
    ).dropna(how="any")
    short = full[full.index >= pd.Timestamp("2004-01-01", tz="UTC")]
    windows = {
        "full_1963": dict(panel=full, min_train=180, zscore_min=36),
        "short_2004": dict(panel=short, min_train=96, zscore_min=24),
    }

    # Generate every subset ONCE, before the window loop, so both windows evaluate
    # the IDENTICAL factor sets — otherwise the full-vs-short comparison at K<20
    # would be confounded by different random draws (review finding #3).
    rng = np.random.default_rng(_SEED)
    subsets_by_k = {k: _subsets(k, rng) for k in _K_GRID}

    rows: list[dict] = []
    for win_name, cfg in windows.items():
        panel: pd.DataFrame = cfg["panel"]  # type: ignore[assignment]
        for k in _K_GRID:
            for sub_name, names in subsets_by_k[k]:
                r = _run_one(
                    panel[names],
                    min_train=int(cfg["min_train"]),  # type: ignore[arg-type]
                    zscore_min=int(cfg["zscore_min"]),  # type: ignore[arg-type]
                )
                rows.append({"window": win_name, "k": k, "subset": sub_name, "factors": names, **r})
                print(
                    f"[{win_name}] K={k:2d} {sub_name:6s} KJ={int(r['kj']):4d} "
                    f"timed={r['sharpe_timed']:6.3f} static={r['sharpe_static']:6.3f} "
                    f"naive={r['sharpe_naive']:6.3f} premium={r['premium_vs_static']:+.3f} "
                    f"λflip={r['lambda_flip_rate']:.2f}"
                )

    (_OUT / "dimension_study.json").write_text(
        json.dumps({"seed": _SEED, "k_grid": list(_K_GRID), "rows": rows}, indent=2)
    )
    print(f"\nwrote {_OUT / 'dimension_study.json'}")


if __name__ == "__main__":
    main()
