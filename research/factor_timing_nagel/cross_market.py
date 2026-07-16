"""Cross-market extension of the Nagel factor-timing reproduction.

One engine (quant.factortiming), four markets, one standardized recipe:

    market bars -> zero-cost factor library -> managed portfolios (G = X.F)
                -> 3-layer shrinkage + expanding-window OOS
                -> gross AND net-of-cost Sharpe + rotation turnover

Markets & data (all fetched live, then cached under ``data/``):

* **us.stock**   — Ken French FF5+MOM + 15 Hi-Lo decile spreads (monthly, 1963+).
* **fx.spot**    — 8 majors vs USD via Yahoo chart (monthly, 2003+): cross-sectional
  momentum / short-term reversal / long-term (36m) reversal / low-vol L/S baskets +
  a time-series momentum basket.
* **cn.stock**   — 6 EODHD CN indexes (monthly, 2005+): size spread (CSI1000-CSI300),
  mega tilt (SSE50-CSI300), Shenzhen-Shanghai tilt (SZI-SSEC) + cross-sectional
  momentum / reversal / low-vol over the index basket.
* **crypto.spot**— OKX weekly candles (2017-10+): cross-sectional momentum / reversal
  / low-vol over 8 majors + BTC-vs-alts spread + time-series momentum basket.

Causality: every L/S basket at period t is formed on signals through t-1; the timing
engine lags predictors one further period. Costs: net returns subtract the
rotation-layer turnover x a per-market one-way cost assumption (leg-internal
turnover of each factor is NOT modelled — stated in the report).

Usage:  uv run python research/factor_timing_nagel/cross_market.py
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from quant.factortiming.managed import build_managed
from quant.factortiming.predictors import (
    factor_momentum,
    factor_volatility,
    zscore_expanding,
)
from quant.factortiming.timing import TimingConfig, TimingResult, run_factor_timing

_OUT = Path(__file__).parent
_DATA = _OUT / "data"
_UA = {"User-Agent": "Mozilla/5.0"}

# per-market ONE-WAY cost assumption (bps) applied to rotation-layer turnover
COSTS_BPS = {"us.stock": 10.0, "fx.spot": 3.0, "cn.stock": 15.0, "crypto.spot": 25.0}


# ---------------------------------------------------------------- data fetchers


def _cache(name: str, fetch) -> pd.DataFrame:  # type: ignore[no-untyped-def]
    _DATA.mkdir(exist_ok=True)
    path = _DATA / f"{name}.csv"
    if path.exists():
        df = pd.read_csv(path, index_col=0)
        df.index = pd.to_datetime(df.index, utc=True)
        return df
    df = fetch()
    df.to_csv(path)
    return df


def yahoo_monthly_closes(symbols: dict[str, str]) -> pd.DataFrame:
    """Monthly adjusted closes for {column: yahoo_symbol}, stamped at month end UTC."""
    cols = {}
    for name, sym in symbols.items():
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=max&interval=1mo"
        res = requests.get(url, timeout=20, headers=_UA).json()["chart"]["result"][0]
        ts = pd.to_datetime(res["timestamp"], unit="s", utc=True)
        ind = res["indicators"]
        close = (ind.get("adjclose") or [{}])[0].get("adjclose") or ind["quote"][0]["close"]
        ser = pd.Series(close, index=ts).dropna()
        # Yahoo stamps bars intramonth with a time-of-day component; normalize to
        # midnight month-end so the index joins the KF/EODHD calendars exactly.
        ser.index = (ser.index + pd.offsets.MonthEnd(0)).normalize()
        cols[name] = ser[~ser.index.duplicated(keep="last")]
        time.sleep(0.3)
    return pd.DataFrame(cols).sort_index()


def eodhd_monthly_closes(symbols: dict[str, str]) -> pd.DataFrame:
    """Monthly closes from EODHD for {column: eodhd_symbol} (adjusted_close)."""
    key = os.environ["EODHD_API_KEY"]
    cols = {}
    for name, sym in symbols.items():
        url = f"https://eodhd.com/api/eod/{sym}?api_token={key}&period=m&fmt=json"
        rows = requests.get(url, timeout=30).json()
        ser = pd.Series({r["date"]: float(r.get("adjusted_close") or r["close"]) for r in rows})
        ser.index = pd.to_datetime(ser.index, utc=True) + pd.offsets.MonthEnd(0)
        cols[name] = ser[~ser.index.duplicated(keep="last")]
        time.sleep(0.3)
    return pd.DataFrame(cols).sort_index()


def okx_weekly_closes(insts: dict[str, str]) -> pd.DataFrame:
    """Weekly closes from OKX public REST (paginated history-candles)."""
    cols = {}
    for name, inst in insts.items():
        rows: list[list[str]] = []
        after = None
        for _ in range(20):
            url = (
                f"https://www.okx.com/api/v5/market/history-candles?instId={inst}&bar=1W&limit=100"
            )
            if after:
                url += f"&after={after}"
            data = requests.get(url, timeout=20, headers=_UA).json().get("data", [])
            if not data:
                break
            rows.extend(data)
            after = data[-1][0]
            time.sleep(0.15)
        if not rows:
            continue
        ts = pd.to_datetime([int(r[0]) for r in rows], unit="ms", utc=True)
        ser = pd.Series([float(r[4]) for r in rows], index=ts).sort_index()
        cols[name] = ser[~ser.index.duplicated(keep="last")]
    return pd.DataFrame(cols).sort_index()


# ------------------------------------------------------- factor construction


def _ls_basket(returns: pd.DataFrame, signal: pd.DataFrame, top: int) -> pd.Series:
    """Cross-sectional L/S: at t hold top-`top` minus bottom-`top` by signal at t-1."""
    ranks = signal.shift(1).rank(axis=1, ascending=False)
    n_valid = signal.shift(1).notna().sum(axis=1)
    long_mask = ranks.le(top)
    short_mask = ranks.gt(n_valid - top, axis=0) & ranks.notna()
    long_ret = returns.where(long_mask).mean(axis=1)
    short_ret = returns.where(short_mask).mean(axis=1)
    out = (long_ret - short_ret).where(n_valid >= 2 * top + 1)
    return out


def _tsm_basket(returns: pd.DataFrame, lookback: int) -> pd.Series:
    """Time-series momentum: sign of trailing return at t-1, averaged across names."""
    sig = np.sign(returns.rolling(lookback).sum()).shift(1)
    return (sig * returns).mean(axis=1)


def fx_factor_panel() -> pd.DataFrame:
    # XXXUSD quoted directly; JPY/CHF/CAD/SEK/NOK are USDXXX on Yahoo -> invert.
    direct = {"EUR": "EURUSD=X", "GBP": "GBPUSD=X", "NZD": "NZDUSD=X"}
    inverse = {"JPY": "JPY=X", "CHF": "CHF=X", "CAD": "CAD=X", "SEK": "SEK=X", "NOK": "NOK=X"}
    px = _cache("fx_monthly", lambda: yahoo_monthly_closes({**direct, **inverse}))
    rets = px.pct_change()
    for ccy in inverse:  # USDXXX -> XXX vs USD return
        rets[ccy] = (1.0 / px[ccy]).pct_change()
    rets = rets.dropna(how="all")
    return pd.DataFrame(
        {
            "fx_mom": _ls_basket(rets, rets.rolling(12).sum(), top=2),
            "fx_rev": _ls_basket(rets, -rets, top=2),
            "fx_lowvol": _ls_basket(rets, -rets.rolling(12).std(), top=2),
            "fx_tsm": _tsm_basket(rets, 12),
        }
    ).dropna(how="any")


def cn_factor_panel() -> pd.DataFrame:
    idx = {
        "CSI300": "CSI300.INDX",
        "CSI1000": "CSI1000.INDX",
        "SSE50": "SSE50.INDX",
        "SSE180": "SSE180.INDX",
        "SSEC": "SSEC.INDX",
        "SZI": "SZI.INDX",
    }
    px = _cache("cn_monthly", lambda: eodhd_monthly_closes(idx))
    rets = px.pct_change().dropna(how="all")
    basket = rets[list(idx)]
    return pd.DataFrame(
        {
            "cn_size": rets["CSI1000"] - rets["CSI300"],
            "cn_mega": rets["SSE50"] - rets["CSI300"],
            "cn_szsh": rets["SZI"] - rets["SSEC"],
            "cn_mom": _ls_basket(basket, basket.rolling(12).sum(), top=2),
            "cn_rev": _ls_basket(basket, -basket, top=2),
            "cn_lowvol": _ls_basket(basket, -basket.rolling(12).std(), top=2),
        }
    ).dropna(how="any")


def crypto_factor_panel() -> pd.DataFrame:
    coins = {
        "BTC": "BTC-USDT",
        "ETH": "ETH-USDT",
        "LTC": "LTC-USDT",
        "XRP": "XRP-USDT",
        "BCH": "BCH-USDT",
        "ETC": "ETC-USDT",
        "EOS": "EOS-USDT",
        "TRX": "TRX-USDT",
    }
    px = _cache("crypto_weekly", lambda: okx_weekly_closes(coins))
    rets = px.pct_change().dropna(how="all")
    alts = [c for c in rets.columns if c != "BTC"]
    return pd.DataFrame(
        {
            "c_mom": _ls_basket(rets, rets.rolling(12).sum(), top=2),
            "c_rev": _ls_basket(rets, -rets, top=2),
            "c_lowvol": _ls_basket(rets, -rets.rolling(12).std(), top=2),
            "c_btcalt": rets["BTC"] - rets[alts].mean(axis=1),
            "c_tsm": _tsm_basket(rets, 12),
        }
    ).dropna(how="any")


def us_factor_panel(end: str = "2022-12-31") -> pd.DataFrame:
    from datetime import UTC, datetime

    from quant.data.factors.catalog import HIGH_DIM_FACTORS
    from quant.data.factors.ingest import factor_panel

    y, m, d = (int(p) for p in end.split("-"))
    return factor_panel(
        list(HIGH_DIM_FACTORS),
        datetime(1963, 7, 1, tzinfo=UTC),
        datetime(y, m, d, tzinfo=UTC),
    ).dropna(how="any")


def global_factor_panel() -> pd.DataFrame:
    """US + FX + CN factor libraries pooled into ONE monthly book (30 factors).

    This is the hedge-fund answer to 'single markets are too low-dimensional to
    harvest the timing premium': pooling factor libraries across markets restores
    the high-dimensional setting (KJ in the paper's band) on the common window.
    Crypto is excluded (weekly frequency, 2018+ history would truncate the panel)."""
    us = us_factor_panel(end="2026-06-30")
    fx = fx_factor_panel()
    cn = cn_factor_panel()
    pooled = pd.concat([us, fx, cn], axis=1, join="inner").dropna(how="any")
    return pooled


# ------------------------------------------------------------------ the runs


def standard_predictors(factors: pd.DataFrame, min_periods: int) -> dict[str, pd.DataFrame]:
    """The one recipe used in every market: own momentum (4 horizons) + own vol
    (2 horizons) + every factor timed by every factor's 12-period momentum."""
    raw: dict[str, pd.DataFrame] = {}
    for h in (1, 3, 6, 12):
        raw[f"mom{h}"] = factor_momentum(factors, lookback=h)
    for h in (6, 12):
        raw[f"vol{h}"] = factor_volatility(factors, lookback=h)
    mom12 = factor_momentum(factors, lookback=12)
    for d in factors.columns:
        raw[f"xmom_{d}"] = pd.DataFrame({c: mom12[d] for c in factors.columns}, index=factors.index)
    return {k: zscore_expanding(v, min_periods=min_periods) for k, v in raw.items()}


def _sharpe(r: pd.Series, ppy: int) -> float:
    r = r.dropna()
    if len(r) < 2 or float(r.std()) == 0.0:
        return float("nan")
    return float(r.mean() / r.std() * np.sqrt(ppy))


def _factor_cost_bps(name: str) -> float:
    """Map a pooled factor to its home market's one-way cost (by name prefix)."""
    if name.startswith("fx_"):
        return COSTS_BPS["fx.spot"]
    if name.startswith("cn_"):
        return COSTS_BPS["cn.stock"]
    if name.startswith("c_"):
        return COSTS_BPS["crypto.spot"]
    return COSTS_BPS["us.stock"]


def run_market(
    market: str,
    factors: pd.DataFrame,
    *,
    ppy: int,
    min_train: int,
    oos: int,
    zscore_min: int,
) -> tuple[dict, TimingResult]:
    preds = standard_predictors(factors, min_periods=zscore_min)
    m = build_managed(factors, preds)
    res = run_factor_timing(
        m,
        TimingConfig(min_train=min_train, oos_months=oos, periods_per_year=ppy),
    )
    # rotation-layer turnover & net-of-cost series (per-factor cost: each pooled
    # factor pays its home market's one-way bps on its own weight changes)
    dw = res.implied_weights.diff().abs()
    dw.iloc[0] = res.implied_weights.iloc[0].abs()  # entering the book
    cost_vec = pd.Series({c: _factor_cost_bps(c) / 1e4 for c in res.implied_weights.columns})
    turnover = dw.sum(axis=1)
    net = res.oos_returns - (dw * cost_vec).sum(axis=1)
    s = res.summary()
    row = {
        "market": market,
        "n_factors": m.n_factors,
        "factor_names": m.factor_names,
        "kj": len(m.columns),
        "periods_per_year": ppy,
        "min_train": min_train,
        "oos_start": str(res.oos_returns.index.min().date()),
        "oos_end": str(res.oos_returns.index.max().date()),
        "n_oos_periods": int(s["n_oos_months"]),
        "sharpe_timed_gross": round(s["sharpe_timed"], 4),
        "sharpe_timed_net": round(_sharpe(net, ppy), 4),
        "sharpe_static": round(s["sharpe_static"], 4),
        "sharpe_equal_weight": round(s["sharpe_equal_weight"], 4),
        "sharpe_naive_lambda0": round(s["sharpe_naive_lambda0"], 4),
        "ann_turnover_x": round(float(turnover.mean() * ppy), 2),
        "cost_bps_oneway": COSTS_BPS.get(market, "per-factor (home market)"),
        "ann_ret_gross_pct": round(float(res.oos_returns.mean() * ppy * 100), 2),
        "ann_ret_net_pct": round(float(net.mean() * ppy * 100), 2),
        "ann_vol_pct": round(float(res.oos_returns.std() * np.sqrt(ppy) * 100), 2),
        "chosen_lambda_counts": {
            str(float(k)): int(v)
            for k, v in pd.Series(res.chosen_lambda.values).value_counts().sort_index().items()
        },
    }
    return row, res


def main() -> None:
    # Config note: US keeps the paper-like long warm-up (deep history affords it).
    # FX/CN/crypto shorten the z-score warm-up and minimum training window so the
    # OOS span is as long as each market's data allows - a longer test, not a tuned one.
    runs: list[tuple[str, pd.DataFrame, dict]] = [
        ("us.stock", us_factor_panel(), dict(ppy=12, min_train=180, oos=12, zscore_min=36)),
        ("fx.spot", fx_factor_panel(), dict(ppy=12, min_train=96, oos=12, zscore_min=24)),
        ("cn.stock", cn_factor_panel(), dict(ppy=12, min_train=96, oos=12, zscore_min=24)),
        ("crypto.spot", crypto_factor_panel(), dict(ppy=52, min_train=104, oos=52, zscore_min=24)),
        # The pooled global book: US+FX+CN factors in ONE monthly optimisation.
        ("global", global_factor_panel(), dict(ppy=12, min_train=96, oos=12, zscore_min=24)),
    ]
    rows = []
    series: dict[str, dict[str, pd.Series]] = {}
    for market, factors, cfg in runs:
        print(
            f"[{market}] factors={factors.shape} {factors.index.min().date()}"
            f" -> {factors.index.max().date()}"
        )
        row, res = run_market(market, factors, **cfg)
        rows.append(row)
        series[market] = {
            "timed": res.oos_returns,
            "static": res.static_returns,
            "equal_weight": res.equal_weight_returns,
            "naive": res.naive_returns,
        }
        print(
            f"    KJ={row['kj']} OOS {row['oos_start']}->{row['oos_end']}"
            f" timed={row['sharpe_timed_gross']} (net {row['sharpe_timed_net']})"
            f" static={row['sharpe_static']} naive={row['sharpe_naive_lambda0']}"
            f" turnover={row['ann_turnover_x']}x/yr"
        )

    (_OUT / "cross_market_results.json").write_text(
        json.dumps({"cost_model_bps_oneway": COSTS_BPS, "results": rows}, indent=2)
    )
    # persist the OOS return series for the report/charts
    for market, d in series.items():
        pd.DataFrame(d).to_csv(_DATA / f"oos_{market.replace('.', '_')}.csv")
    print(f"\nwrote {_OUT / 'cross_market_results.json'}")


if __name__ == "__main__":
    main()
