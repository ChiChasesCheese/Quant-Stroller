"""行业中性化 vs 裸因子 —— 广度横扫(框架 P1「行业中性化惠及所有因子」的首次实测)。

A股行业/风格轮动剧烈,裸横截面因子常隐含行业赌注(BACKLOG:换手率 DD 从 −62%→−39% 靠行业中性)。
用 fornax industry_pit(PIT 申万 sw_l1)给一批因子做行业内去均值,裸 vs 中性同一诚实闸门比较:
lift>0 说明中性化救活/增强,lift≤0 说明该因子的 edge 不在行业里。覆盖 5 个因子 × 2 版本 = 10 实验。

因子(全 higher=long, cn.stock long-only, hs300+zz500):
  rev5    5日反转   mom21   21日动量   lowvol  20日低波(负号)
  loturn  低换手(负号,volume 代理)   pead   业绩预告惊喜+动量(已定案 lead,做对照)

fornax: CN_DATASET=~/dataset/cn_stock PYTHONPATH=src conda run -n zc python research/industry_neutral_sweep.py
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pandas as pd

from quant.alpha.providers import OHLCVProvider
from quant.core.market_structure import MarketStructure
from quant.data.cn_ashare import cn_fin_forecast
from quant.experiment.harness import run_experiment
from quant.experiment.vault_gate import panel_signal

MARKET = "cn.stock"
WINDOW = 60
N_TRIALS = 10  # 5 因子 × 2 版本,诚实批量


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


def _industry_panel(close: pd.DataFrame) -> pd.DataFrame:
    """(date x code) sw_l1 行业标签,PIT 月照 ffill 到日、对齐 close。"""
    fp = os.path.expanduser("~/dataset/cn_stock/industry_pit/industry_pit.parquet")
    ind = pd.read_parquet(fp)[["date", "code", "sw_l1"]].dropna(subset=["sw_l1"])
    ind["date"] = pd.to_datetime(ind["date"], utc=True)
    wide = ind.pivot_table(index="date", columns="code", values="sw_l1", aggfunc="last")
    return wide.reindex(index=close.index, columns=close.columns).ffill()


def _neutralize(factor: pd.DataFrame, ind: pd.DataFrame) -> pd.DataFrame:
    """行业内横截面去均值:factor - 同 sw_l1 行业当日均值。"""
    out = factor.copy()
    ind_a = ind.reindex(index=factor.index, columns=factor.columns)
    # group-demean per date via stacking
    f = factor.stack(dropna=False).rename("f")
    g = ind_a.stack(dropna=False).rename("g")
    d = pd.concat([f, g], axis=1)
    d["date"] = d.index.get_level_values(0)
    grp_mean = d.groupby(["date", "g"])["f"].transform("mean")
    res = (d["f"] - grp_mean).unstack()
    return res.reindex(index=factor.index, columns=factor.columns).fillna(out.where(ind_a.isna()))


def main():
    print("building bundle + industry + events...", flush=True)
    bundle = OHLCVProvider(start="2010-01-01", cn_universe="hs300+zz500").panels(MARKET)
    close, volume = bundle["close"], bundle["volume"]
    ind = _industry_panel(close)
    ev = _events()
    raw_p = _event_panel(ev, "s")
    mom21 = (close.shift(1) / close.shift(21) - 1).rank(axis=1)
    ret = close.pct_change(fill_method=None)

    factors = {
        "rev5": -(close.shift(1) / close.shift(6) - 1),
        "mom21": close.shift(1) / close.shift(21) - 1,
        "lowvol": -ret.rolling(20).std(),
        "loturn": -volume.rolling(5).mean(),
        "pead": raw_p.rank(axis=1) + mom21,
    }

    base = MarketStructure.from_market(MARKET).as_construct()
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for name, fac in factors.items():
            for mode in ("raw", "neutral"):
                f = _neutralize(fac, ind) if mode == "neutral" else fac
                sig = panel_signal(f.rank(axis=1), long_short=False)
                res = run_experiment(
                    sig,
                    {"close": close},
                    family=f"indneut_{name}_{mode}",
                    lookback=21,
                    holding=21,
                    n_trials=N_TRIALS,
                    ledger_root=Path(tmp),
                    market=MARKET,
                    construct=base,
                    use_ledger_trials=False,
                )
                dsr = next(
                    (
                        g.detail.get("prob", float("nan"))
                        for g in res.gates
                        if g.name == "deflated_sharpe"
                    ),
                    float("nan"),
                )
                rows.append(
                    {
                        "factor": name,
                        "mode": mode,
                        "sharpe": round(res.sharpe, 3),
                        "dsr": round(float(dsr), 3),
                        "max_dd": round(res.detail["max_dd"], 3),
                    }
                )
            print(f"  done: {name}", flush=True)

    df = pd.DataFrame(rows)
    piv = df.pivot(index="factor", columns="mode", values="sharpe")
    piv["lift"] = (piv["neutral"] - piv["raw"]).round(3)
    dd = df.pivot(index="factor", columns="mode", values="max_dd")
    dd.columns = ["dd_neutral", "dd_raw"]
    print("\n=== 行业中性化 vs 裸(hs300+zz500,@实测成本,Sharpe)===", flush=True)
    print(pd.concat([piv, dd], axis=1).to_string(), flush=True)
    print("\n明细:\n" + df.to_string(index=False), flush=True)
    print(
        f"\nread: 中性化平均 lift = {piv['lift'].mean():+.3f}  "
        f"({'普遍救活' if piv['lift'].mean() > 0.05 else '普遍无益/edge不在行业'})",
        flush=True,
    )


if __name__ == "__main__":
    main()
