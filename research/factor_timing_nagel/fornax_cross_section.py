"""FORNAX-ONLY: true individual-name cross-sectional factor timing (CN/US/FX/crypto).

The sandbox studies used index-spread proxies for CN and small fixed baskets for
FX/crypto. This script is the real thing: it reads the fornax raw store through
``ohlcv_panels()`` (jqdata survivorship-free PIT panels for cn.stock, the EODHD
lake + SP500 PIT mask for us.stock, cleaned lake baskets for fx/crypto), builds a
proper cross-sectional style-factor library from hundreds of names, and runs the
SAME timing engine + protocol as everything else in this study.

Factor library (each a monthly decile-spread L/S over the live universe, signals
lagged one month, only PIT members tradeable):

    mom_12_1   momentum (12m skip 1m)          str_1     short-term 1m reversal
    ltr_36     long-term 36m reversal          lowvol_12 low realized vol
    hi52       52-week-high proximity          amihud    illiquidity (|r|/dollar vol)
    dvol       dollar-volume (size/liquidity proxy)      overnight  overnight-minus-intraday

This is raw-only: off-fornax `ohlcv_panels` raises / returns empty and the script
exits with instructions instead of silently degrading (repo fail-loud policy).

Run ON FORNAX (from the repo root, code synced via `scripts/fornax`):

    scripts/fornax 'uv run python research/factor_timing_nagel/fornax_cross_section.py --market cn.stock'
    scripts/fornax 'uv run python research/factor_timing_nagel/fornax_cross_section.py --market us.stock'
    scripts/fornax 'uv run python research/factor_timing_nagel/fornax_cross_section.py --market crypto.spot'
    scripts/fornax 'uv run python research/factor_timing_nagel/fornax_cross_section.py --market fx.spot'

Writes fornax_cross_section_<market>.json next to this file; commit the JSONs back
(research data lane) and the sandbox session integrates them into the report.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.allweather import lambda_flip_rate
from quant.factortiming.managed import build_managed
from quant.factortiming.predictors import (
    factor_momentum,
    factor_volatility,
    zscore_expanding,
)
from quant.factortiming.timing import TimingConfig, run_factor_timing

_OUT = Path(__file__).parent

_DEFAULT_BASKETS = {
    # fixed cleaned lake baskets for the non-membership markets (ohlcv_panels needs codes)
    "fx.spot": [
        "EURUSD",
        "GBPUSD",
        "AUDUSD",
        "NZDUSD",
        "USDJPY",
        "USDCHF",
        "USDCAD",
        "USDSEK",
        "USDNOK",
    ],
    "crypto.spot": [
        "BTC-USD",
        "ETH-USD",
        "LTC-USD",
        "XRP-USD",
        "BCH-USD",
        "ETC-USD",
        "ADA-USD",
        "TRX-USD",
        "DOGE-USD",
        "SOL-USD",
    ],
}


def _monthly(df: pd.DataFrame) -> pd.DataFrame:
    return df.resample("ME").last()


def _decile_ls(monthly_ret: pd.DataFrame, signal: pd.DataFrame, frac: float = 0.1) -> pd.Series:
    """Top-decile minus bottom-decile equal-weight L/S; signal lagged one month."""
    sig = signal.shift(1)
    n = sig.notna().sum(axis=1)
    ranks = sig.rank(axis=1, ascending=False, pct=True)
    long_ret = monthly_ret.where(ranks <= frac).mean(axis=1)
    short_ret = monthly_ret.where(ranks >= 1.0 - frac).mean(axis=1)
    return (long_ret - short_ret).where(n >= 30)  # need a real cross-section


def build_cross_section_factors(market: str, start: str, end: str) -> pd.DataFrame:
    from quant.data.panel import ohlcv_panels

    kwargs: dict = {}
    if market in _DEFAULT_BASKETS:
        kwargs["codes"] = _DEFAULT_BASKETS[market]
    panels = ohlcv_panels(
        market,
        datetime.fromisoformat(start).replace(tzinfo=UTC),
        datetime.fromisoformat(end).replace(tzinfo=UTC),
        **kwargs,
    )
    close_d = panels["close"]
    if close_d.dropna(how="all").empty:
        sys.exit(
            f"[{market}] ohlcv_panels returned no data — this script is fornax-only "
            "(raw store required). Run it via scripts/fornax, see the module docstring."
        )
    open_d = panels.get("open", close_d)
    vol_d = panels.get("volume", close_d * np.nan)

    close = _monthly(close_d)
    ret = close.pct_change()
    ret_d = close_d.pct_change()

    dollar_vol = _monthly((close_d * vol_d).rolling(21).mean())
    amihud = _monthly((ret_d.abs() / (close_d * vol_d).replace(0, np.nan)).rolling(63).mean())
    realvol = _monthly(ret_d.rolling(63).std())
    hi52 = _monthly(close_d / close_d.rolling(252).max())
    overnight_d = open_d / close_d.shift(1) - 1.0
    intraday_d = close_d / open_d - 1.0
    overnight = _monthly((overnight_d - intraday_d).rolling(21).mean())

    factors = pd.DataFrame(
        {
            "mom_12_1": _decile_ls(ret, ret.rolling(12).sum().shift(1)),
            "str_1": _decile_ls(ret, -ret),
            "ltr_36": _decile_ls(ret, -ret.rolling(36).sum()),
            "lowvol_12": _decile_ls(ret, -realvol),
            "hi52": _decile_ls(ret, hi52),
            "amihud": _decile_ls(ret, amihud),
            "dvol": _decile_ls(ret, -dollar_vol),  # small/illiquid minus large
            "overnight": _decile_ls(ret, overnight),
        }
    )
    # small baskets (fx/crypto) can't fill deciles at n>=30 — relax to quartiles there
    if factors.dropna(how="any").empty and market in _DEFAULT_BASKETS:
        factors = pd.DataFrame(
            {
                name: _ls_small(ret, sig)
                for name, sig in {
                    "mom_12_1": ret.rolling(12).sum().shift(1),
                    "str_1": -ret,
                    "lowvol_12": -realvol,
                    "hi52": hi52,
                }.items()
            }
        )
    return factors.dropna(how="any")


def _ls_small(monthly_ret: pd.DataFrame, signal: pd.DataFrame, top: int = 2) -> pd.Series:
    sig = signal.shift(1)
    ranks = sig.rank(axis=1, ascending=False)
    n = sig.notna().sum(axis=1)
    long_ret = monthly_ret.where(ranks <= top).mean(axis=1)
    short_ret = monthly_ret.where(ranks.gt(n - top, axis=0)).mean(axis=1)
    return (long_ret - short_ret).where(n >= 2 * top + 1)


def standard_predictors(factors: pd.DataFrame, min_periods: int = 24) -> dict[str, pd.DataFrame]:
    raw: dict[str, pd.DataFrame] = {}
    for h in (1, 3, 6, 12):
        raw[f"mom{h}"] = factor_momentum(factors, lookback=h)
    for h in (6, 12):
        raw[f"vol{h}"] = factor_volatility(factors, lookback=h)
    mom12 = factor_momentum(factors, lookback=12)
    for d in factors.columns:
        raw[f"xmom_{d}"] = pd.DataFrame({c: mom12[d] for c in factors.columns}, index=factors.index)
    return {k: zscore_expanding(v, min_periods=min_periods) for k, v in raw.items()}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--market", required=True, choices=["cn.stock", "us.stock", "fx.spot", "crypto.spot"]
    )
    ap.add_argument("--start", default="2004-01-01")
    ap.add_argument("--end", default="2026-06-30")
    ap.add_argument("--min-train", type=int, default=120)
    ap.add_argument(
        "--tag",
        default="",
        help="output filename suffix so robustness variants don't overwrite the base run "
        "(e.g. --tag mt96 -> fornax_cross_section_cn_stock_mt96.json)",
    )
    args = ap.parse_args()
    stem = args.market.replace(".", "_") + (f"_{args.tag}" if args.tag else "")

    factors = build_cross_section_factors(args.market, args.start, args.end)
    print(
        f"[{args.market}] factors {factors.shape} "
        f"{factors.index.min().date()} -> {factors.index.max().date()}"
    )
    m = build_managed(factors, standard_predictors(factors))
    res = run_factor_timing(m, TimingConfig(min_train=args.min_train, oos_months=12))
    s = res.summary()
    payload = {
        "market": args.market,
        "config": {"start": args.start, "end": args.end, "min_train": args.min_train},
        "n_factors": m.n_factors,
        "factor_names": m.factor_names,
        "kj": len(m.columns),
        "oos": [str(res.oos_returns.index.min().date()), str(res.oos_returns.index.max().date())],
        "sharpe": {k: round(v, 4) for k, v in s.items()},
        "lambda_flip_rate": round(lambda_flip_rate(res.chosen_lambda), 3),
    }
    out = _OUT / f"fornax_cross_section_{stem}.json"
    out.write_text(json.dumps(payload, indent=2))
    # OOS series contract (PRD §6): the four benchmark series, committable research data
    (_OUT / "data").mkdir(exist_ok=True)
    pd.DataFrame(
        {
            "timed": res.oos_returns,
            "static": res.static_returns,
            "equal_weight": res.equal_weight_returns,
            "naive": res.naive_returns,
        }
    ).to_csv(_OUT / "data" / f"fornax_oos_{stem}.csv")
    print(json.dumps(payload["sharpe"], indent=2))
    print(f"wrote {out} and data/fornax_oos_{stem}.csv")


if __name__ == "__main__":
    main()
