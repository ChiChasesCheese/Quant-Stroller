"""The real-data all-weather book: risk-balanced sleeves + the timed factor alpha.

Assembles `quant.allweather` on fully COMMITTED data (zero network):

* **duration** — synthetic 10y Treasury total-return proxy from the committed
  `market_data/macro` UST10Y yield series: ``ret_t ~= -D * dy_t / 100 + y_{t-1}/12/100``
  with modified duration D=7 (the standard futures-overlay approximation).
* **us_equity / em_equity / ig_credit** — monthly total returns of SPY / EEM / LQD
  from the committed macro store (adjusted closes).
* **factor_alpha** — the timed US factor book's OOS monthly returns
  (`data/oos_us_stock.csv`, produced by cross_market.py; gross of costs — the
  cross-market report carries the cost accounting).

The window is 2004+ (macro store committed depth); the book goes live once every
sleeve has `rp_lookback` months of history. Benchmarks: unlevered 60/40
(SPX/duration) and SPX alone, on the SAME live window.

Usage:  uv run python research/factor_timing_nagel/all_weather.py
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from quant.allweather import all_weather_book
from quant.data.macro.store import MacroStore
from quant.portfolio.construction import risk_contributions

_OUT = Path(__file__).parent
_DATA = _OUT / "data"
_DURATION = 7.0


def _monthly_close(store: MacroStore, sid: str) -> pd.Series:
    df = store.read([sid])
    ser = df.set_index("date")["value"].sort_index()
    return ser.resample("ME").last()


def build_sleeves(store: MacroStore) -> pd.DataFrame:
    y10 = _monthly_close(store, "UST10Y")  # yield in percent
    duration = (-_DURATION * y10.diff() / 100.0 + y10.shift(1) / 12.0 / 100.0).rename("duration")
    sleeves = pd.DataFrame(
        {
            "duration": duration,
            "us_equity": _monthly_close(store, "SPX").pct_change(),
            "em_equity": _monthly_close(store, "EEM").pct_change(),
            "ig_credit": _monthly_close(store, "LQD").pct_change(),
        }
    )
    timed = pd.read_csv(_DATA / "oos_us_stock.csv", index_col=0)
    timed.index = pd.to_datetime(timed.index, utc=True)
    sleeves["factor_alpha"] = timed["timed"].resample("ME").last()
    return sleeves.dropna(how="all")


def _stats(r: pd.Series, ppy: int = 12) -> dict[str, float]:
    r = r.dropna()
    eq = (1.0 + r).cumprod()
    dd = float((eq / eq.cummax() - 1.0).min())
    sd = float(r.std())
    return {
        "sharpe": round(float(r.mean() / sd * np.sqrt(ppy)), 4) if sd > 0 else float("nan"),
        "ann_ret_pct": round(float(r.mean() * ppy * 100), 2),
        "ann_vol_pct": round(float(sd * np.sqrt(ppy) * 100), 2),
        "max_drawdown_pct": round(dd * 100, 2),
        "n_months": len(r),
    }


def main() -> None:
    store = MacroStore()
    sleeves = build_sleeves(store)
    res = all_weather_book(
        sleeves,
        rp_lookback=60,
        rebalance=12,
        target_vol=0.10,
        vol_lookback=36,
        ppy=12,
        max_leverage=3.0,
    )
    live = res.scaled_returns.dropna().index
    bench_6040 = (0.6 * sleeves["us_equity"] + 0.4 * sleeves["duration"]).reindex(live)
    spx = sleeves["us_equity"].reindex(live)

    # Financing honesty: vol-target leverage borrows (lev-1) x the book at the cash
    # rate. UST3M is the funding proxy (institutional funding = cash + a spread, so
    # still slightly optimistic); lagged one month so period t pays the rate known
    # at t-1 — same causality convention as the leverage itself.
    cash = (_monthly_close(store, "UST3M") / 12.0 / 100.0).shift(1).reindex(res.leverage.index)
    financing = (res.leverage - 1.0).clip(lower=0.0) * cash
    scaled_net = (res.scaled_returns - financing).rename("all_weather_net")

    # capital weights & risk contributions AT the last rebalance: use the same
    # trailing-60m covariance window that produced those weights (ending at the
    # period BEFORE the weights first applied), not the latest data.
    ok_w = res.weights.dropna()
    w_last = ok_w.iloc[-1]
    w_set_at = ok_w.index[(ok_w != ok_w.shift()).any(axis=1)][-1]  # last re-estimate date
    pos = sleeves.index.get_loc(w_set_at)
    cov = sleeves.iloc[max(0, pos - 60) : pos].cov()
    rc = risk_contributions(w_last, cov)

    # Single-config honesty: sweep the two knobs that matter (leverage cap x target
    # vol) so the headline isn't a point estimate. Net-of-financing Sharpe per cell.
    sensitivity: dict[str, dict[str, float]] = {}
    for cap in (2.0, 2.5, 3.0):
        for tv in (0.08, 0.10, 0.12):
            r2 = all_weather_book(
                sleeves,
                rp_lookback=60,
                rebalance=12,
                target_vol=tv,
                vol_lookback=36,
                ppy=12,
                max_leverage=cap,
            )
            fin2 = (r2.leverage - 1.0).clip(lower=0.0) * cash.reindex(r2.leverage.index)
            net2 = (r2.scaled_returns - fin2).dropna()
            sd2 = float(net2.std())
            sensitivity[f"cap{cap}_tv{int(tv * 100)}"] = {
                "sharpe_net": round(float(net2.mean() / sd2 * np.sqrt(12)), 3) if sd2 else 0.0,
                "avg_leverage": round(float(r2.leverage.reindex(net2.index).mean()), 2),
            }

    payload = {
        "live_window": [str(live.min().date()), str(live.max().date())],
        "config": {
            "rp_lookback": 60,
            "rebalance": 12,
            "target_vol": 0.10,
            "vol_lookback": 36,
            "max_leverage": 3.0,
            "duration_proxy": f"UST10Y, D={_DURATION}",
        },
        "all_weather_gross": {**res.summary()},
        "all_weather_net_financing": _stats(scaled_net.reindex(live)),
        "benchmark_60_40": _stats(bench_6040),
        "benchmark_spx": _stats(spx),
        "sleeve_stats": {c: _stats(sleeves[c].reindex(live)) for c in sleeves.columns},
        "last_weights": {k: round(float(v), 4) for k, v in w_last.items()},
        "last_risk_contributions": {k: round(float(v), 4) for k, v in rc.items()},
        "sensitivity_net_sharpe": sensitivity,
    }
    (_OUT / "all_weather_results.json").write_text(json.dumps(payload, indent=2))
    pd.DataFrame(
        {
            "all_weather": res.scaled_returns,
            "all_weather_net": scaled_net,
            "book_prevol": res.book_returns,
            "bench_60_40": bench_6040,
            "spx": spx,
            "leverage": res.leverage,
        }
    ).to_csv(_DATA / "all_weather_series.csv")
    res.weights.to_csv(_DATA / "all_weather_weights.csv")

    print(f"live {payload['live_window'][0]} -> {payload['live_window'][1]}")
    for name in (
        "all_weather_gross",
        "all_weather_net_financing",
        "benchmark_60_40",
        "benchmark_spx",
    ):
        print(f"  {name:26s} {payload[name]}")
    print(f"  last weights: {payload['last_weights']}")
    print(f"wrote {_OUT / 'all_weather_results.json'}")


if __name__ == "__main__":
    main()
