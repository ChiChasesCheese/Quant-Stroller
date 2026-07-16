"""The dimension-ladder experiment: is the missing timing premium just missing K?

Two controlled comparisons, both holding the MARKET fixed so "different market"
cannot explain the difference (the confound in the #252 cross-market study):

1. **CN arms** — same A-share market, same OOS window:
   * low-dim arm: 6 index-spread factors (``CNIDX_*``)
   * high-dim arm: 16 individual-stock cross-section factors (``CN_*``, fornax
     jqdata, PIT + tradability-filtered)
   The low-dim arm is ALSO run restricted to the high-dim arm's window, so the
   comparison is window-for-window.

2. **US K-ladder** — same market, same window, K in {5, 20} from the one
   committed store (KJ = K x (7 + K) under the standard recipe).

Everything runs through ``quant.factortiming.allweather`` (one engine, one
recipe, one λ protocol, per-market costs).

Usage:  uv run python research/factor_timing_nagel/dimension_ladder.py
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from quant.data.factors.store import FactorReturnStore
from quant.factortiming.allweather import (
    AllWeatherConfig,
    load_factor_library,
    run_allweather,
)

_OUT = Path(__file__).parent
_CFG = AllWeatherConfig(min_train=96, oos_months=12, zscore_min=24)
_US_SMALL = ["SMB", "HML", "RMW", "CMA", "MOM"]


def _run(name: str, library: pd.DataFrame, cfg: AllWeatherConfig) -> dict:
    res = run_allweather(library, cfg)
    s = res.summary()
    row = {
        "arm": name,
        "k_factors": int(s["n_factors"]),
        "kj": int(s["n_factors"]) * (7 + int(s["n_factors"])),
        **{
            k: s[k]
            for k in (
                "oos_start",
                "oos_end",
                "n_oos_periods",
                "sharpe_timed_gross",
                "sharpe_timed_net",
                "sharpe_static",
                "sharpe_equal_weight",
                "sharpe_naive_lambda0",
                "ann_turnover_x",
                "lambda_diagnosis",
            )
        },
        "timing_premium_gross": round(
            float(s["sharpe_timed_gross"]) - float(s["sharpe_static"]), 4
        ),
        # Lo/MacKinlay-style asymptotic SE of an annualized Sharpe over the OOS span —
        # states the statistical power of each arm (5y CN arms are low-powered).
        "sharpe_se": round(
            float(
                (
                    (1 + 0.5 * float(s["sharpe_timed_gross"]) ** 2)
                    / (int(s["n_oos_periods"]) / cfg.periods_per_year)
                )
                ** 0.5
            ),
            3,
        ),
    }
    print(
        f"[{name}] K={row['k_factors']} KJ={row['kj']} OOS {row['oos_start']}→{row['oos_end']}"
        f" timed={row['sharpe_timed_gross']} (net {row['sharpe_timed_net']})"
        f" static={row['sharpe_static']} λ=0 {row['sharpe_naive_lambda0']}"
        f" premium={row['timing_premium_gross']} [{row['lambda_diagnosis']}]",
        flush=True,
    )
    return row


def main() -> None:
    store = FactorReturnStore()
    rows: list[dict] = []

    # ---- CN arms (the decisive same-market comparison) ----
    # CN_LTREV36 (36m formation, starts ~2010) would truncate the pooled panel —
    # exclude it BEFORE the complete-row filter (coverage decision, same rationale
    # as dropping CN_DP at build time).
    cn_high = load_factor_library(store, markets=("cn.stock",), exclude=("CN_LTREV36",))
    cn_low_full = load_factor_library(store, markets=("cn.index",))
    # window-for-window AND grid-for-grid: both arms run on the SAME month stamps
    # (complete-row filters can drop different months per arm otherwise).
    common_idx = cn_high.index.intersection(cn_low_full.index)
    cn_low = cn_low_full.loc[common_idx]
    cn_high = cn_high.loc[common_idx]
    rows.append(_run("cn_low_dim_6idx", cn_low, _CFG))
    rows.append(_run("cn_high_dim_15stk", cn_high, _CFG))
    # sensitivity: shorter min_train buys ~1y more OOS on the short CN history —
    # reported alongside, not instead of, the headline protocol.
    cfg_sens = AllWeatherConfig(min_train=84, oos_months=12, zscore_min=24)
    rows.append(_run("cn_low_dim_6idx_mt84", cn_low, cfg_sens))
    rows.append(_run("cn_high_dim_15stk_mt84", cn_high, cfg_sens))

    # ---- US K-ladder (same store, same window) ----
    us = load_factor_library(store, markets=("us.stock",))
    us = us.drop(columns=[c for c in ("MKT", "RF") if c in us.columns])
    cfg_us = AllWeatherConfig(min_train=180, oos_months=12, zscore_min=36)
    rows.append(_run("us_k5", us[_US_SMALL], cfg_us))
    rows.append(_run("us_k20", us, cfg_us))

    payload = {
        "question": "is the missing timing premium in small markets just missing dimensionality?",
        "design": "same-market arms: CN 6 index-spreads vs 16 stock-level factors on one window; "
        "US K in {5,20} on one window; one engine/recipe/λ-protocol throughout",
        "results": rows,
    }
    (_OUT / "dimension_ladder_results.json").write_text(json.dumps(payload, indent=2))
    print(f"wrote {_OUT / 'dimension_ladder_results.json'}")


if __name__ == "__main__":
    main()
