"""CN 市场中性三因子 book —— PEAD + 行业中性低换手 + 行业中性低波,IF8888 对冲。

industry_neutral_sweep(2026-07-08)后 loturn/lowvol 中性化转正腿(0.368/0.281),PEAD 0.536,
三者机制不同(基本面惊喜 / 流动性 / 风险),可能真正交。之前 PEAD×反转失败是反转为负腿——
这次三个都是正腿。测:两两相关 + 风险平价组合 Sharpe 能否 > 单腿并向 0.95 闸推进。
"""

from __future__ import annotations

import os
import tempfile
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd

from quant.alpha.providers import OHLCVProvider
from quant.core.market_structure import MarketStructure
from quant.data.cn_ashare import cn_fin_forecast
from quant.experiment.harness import run_experiment
from quant.experiment.idiosyncratic import MARKET_HEDGE_COL, hedge_book
from quant.experiment.vault_gate import panel_signal

MARKET, WINDOW, PPY = "cn.stock", 60, 243.0


def _events(root=None):
    df = cn_fin_forecast(root)
    s = (
        pd.to_numeric(df["profit_ratio_min"], errors="coerce")
        + pd.to_numeric(df["profit_ratio_max"], errors="coerce")
    ) / 2.0
    return (
        pd.DataFrame({"pub": pd.to_datetime(df["pub_date"], utc=True), "code": df["code"], "s": s})
        .dropna(subset=["pub", "s"])
        .sort_values("pub")
        .reset_index(drop=True)
    )


def _event_panel(ev, value):
    wide = ev.dropna(subset=[value]).pivot_table(
        index="pub", columns="code", values=value, aggfunc="last"
    )
    grid = pd.date_range(
        wide.index.min(), wide.index.max() + pd.tseries.offsets.BDay(WINDOW), freq="B", tz="UTC"
    )
    return wide.reindex(grid).ffill(limit=WINDOW).shift(1)


def _if_price(close_index):
    fp = os.path.expanduser("~/dataset/cn_futures/continuous/IF8888.CCFX.parquet")
    s = pd.read_parquet(fp).set_index("date")["close"]
    s = s[s > 0]
    idx = pd.to_datetime(s.index)
    s.index = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
    return s.reindex(close_index).ffill().rename(MARKET_HEDGE_COL)


def _industry_panel(close):
    fp = os.path.expanduser("~/dataset/cn_stock/industry_pit/industry_pit.parquet")
    ind = pd.read_parquet(fp)[["date", "code", "sw_l1"]].dropna(subset=["sw_l1"])
    ind["date"] = pd.to_datetime(ind["date"], utc=True)
    wide = ind.pivot_table(index="date", columns="code", values="sw_l1", aggfunc="last")
    return wide.reindex(index=close.index, columns=close.columns).ffill()


def _neutralize(factor, ind):
    f = factor.stack(dropna=False).rename("f")
    g = ind.reindex(index=factor.index, columns=factor.columns).stack(dropna=False).rename("g")
    d = pd.concat([f, g], axis=1)
    d["date"] = d.index.get_level_values(0)
    res = (d["f"] - d.groupby(["date", "g"])["f"].transform("mean")).unstack()
    return res.reindex(index=factor.index, columns=factor.columns)


def _sharpe(r):
    sd = float(r.std())
    return float(r.mean()) / sd * np.sqrt(PPY) if sd > 0 else float("nan")


def _halves(r):
    m = len(r) // 2
    return round(_sharpe(r.iloc[:m]), 2), round(_sharpe(r.iloc[m:]), 2)


def _max_dd(r):
    eq = (1 + r).cumprod()
    return float((eq / eq.cummax() - 1).min())


def _hedged_oos(fac, close, tmp, fam):
    base = MarketStructure.from_market(MARKET).as_construct()
    ch = close.copy()
    ch[MARKET_HEDGE_COL] = _if_price(close.index)
    res = run_experiment(
        panel_signal(fac.rank(axis=1), long_short=False),
        {"close": ch},
        family=fam,
        lookback=21,
        holding=21,
        n_trials=3,
        ledger_root=Path(tmp),
        market=MARKET,
        construct=lambda w, b: hedge_book(base(w, b)),
        hedge_cols=(MARKET_HEDGE_COL,),
        use_ledger_trials=False,
    )
    return res.detail["oos_returns"]


def main():
    print("building...", flush=True)
    bundle = OHLCVProvider(start="2010-01-01", cn_universe="hs300+zz500").panels(MARKET)
    close, volume = bundle["close"], bundle["volume"]
    ind = _industry_panel(close)
    ev = _events()
    raw_p = _event_panel(ev, "s")
    mom21 = (close.shift(1) / close.shift(21) - 1).rank(axis=1)
    ret = close.pct_change(fill_method=None)

    legs = {
        "pead": raw_p.rank(axis=1) + mom21,
        "loturn_n": _neutralize(-volume.rolling(5).mean(), ind),
        "lowvol_n": _neutralize(-ret.rolling(20).std(), ind),
    }
    with tempfile.TemporaryDirectory() as tmp:
        oos = {}
        for name, fac in legs.items():
            oos[name] = _hedged_oos(fac, close, tmp, f"book_{name}")
            print(f"  done: {name}", flush=True)

    R = pd.concat([v.rename(k) for k, v in oos.items()], axis=1).dropna()
    print("\n=== 单腿 Sharpe (IF8888 对冲) ===", flush=True)
    for k in R.columns:
        print(f"  {k:10s} {_sharpe(R[k]):.3f}", flush=True)
    print("\n=== 两两相关 ===", flush=True)
    print(R.corr().round(3).to_string(), flush=True)

    w = 1.0 / R.std()
    w = w / w.sum()  # risk parity
    rp = (R * w).sum(axis=1)
    eq = R.mean(axis=1)
    print(
        f"\n等权组合   Sharpe={_sharpe(eq):.3f}  MaxDD={_max_dd(eq):.3f}  半场={_halves(eq)}",
        flush=True,
    )
    print(
        f"风险平价   Sharpe={_sharpe(rp):.3f}  MaxDD={_max_dd(rp):.3f}  半场={_halves(rp)}",
        flush=True,
    )
    # best pair
    best = max(combinations(R.columns, 2), key=lambda p: _sharpe(R[list(p)].mean(axis=1)))
    bp = R[list(best)].mean(axis=1)
    print(f"最佳双腿   {best} Sharpe={_sharpe(bp):.3f}", flush=True)
    lift = _sharpe(rp) - max(_sharpe(R[k]) for k in R.columns)
    print(
        f"\nread: 三腿风险平价 vs 最佳单腿 lift={lift:+.3f} => "
        f"{'分散兑现' if lift > 0.05 else '分散未兑现'}",
        flush=True,
    )


if __name__ == "__main__":
    main()
