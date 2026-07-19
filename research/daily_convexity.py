"""CN 期权凸性 · 日频版 —— 把凸性 sleeve 从 77 月提到 ~1500 日,给 DSR 足够样本。

月频版(options_convexity_sleeve.py)证实凸性修 book 负偏 skew,但 77 个月 DSR 样本不足。
日频重做:固定 ATM 跨式(同 2 合约代码)月度滚动,**日 P&L = Δ跨式价 / K**(除以 K~3 非近零跨式价,
避开首探 artifact);连续日覆盖。两变体:
  always   一直 long vol(负 carry + 正 skew)
  timed    只在已实现波动低(便宜、易均值回升)时持有 —— 砍 carry、保凸性
在 ~1500 日样本上过 DSR(243 ppy),量 skew / 崩盘赔付 / 与股票相关。

fornax: CN_DATASET=~/dataset/cn_stock PYTHONPATH=src conda run -n zc python research/daily_convexity.py
"""

from __future__ import annotations

import glob
import os

import numpy as np
import pandas as pd

from quant.experiment.gates import deflated_sharpe_gate

OPT = os.path.expanduser("~/dataset/cn_options")
UND = "510050.XSHG"
IDX = os.path.expanduser("~/dataset/cn_stock/index_daily/000016.XSHG.parquet")
PPY = 243.0


def build_daily_longvol():
    ci = pd.read_parquet(os.path.join(OPT, "contract_info.parquet"))
    ci = ci[ci["underlying_symbol"] == UND][
        ["code", "contract_type", "exercise_price", "expire_date"]
    ].copy()
    ci["expire_date"] = pd.to_datetime(ci["expire_date"])
    codes = set(ci["code"])
    frames = []
    for fp in sorted(glob.glob(os.path.join(OPT, "daily", "opt_daily_*.parquet"))):
        if int(fp.split("_")[-1].split(".")[0]) < 2020:
            continue
        d = pd.read_parquet(fp, columns=["code", "date", "settle_price"])
        frames.append(d[d["code"].isin(codes)])
    dl = pd.concat(frames, ignore_index=True)
    dl["date"] = pd.to_datetime(dl["date"])
    dl = dl[dl["settle_price"] > 0].merge(ci, on="code", how="left")
    dl["dte"] = (dl["expire_date"] - dl["date"]).dt.days

    sc = dl.set_index(["code", "date"])["settle_price"]
    sc = sc[~sc.index.duplicated()]
    keycode = ci.set_index(["expire_date", "exercise_price", "contract_type"])["code"]
    keycode = keycode[~keycode.index.duplicated()]
    dates = pd.DatetimeIndex(np.sort(dl["date"].unique()))
    entries = pd.Series(dates).groupby(pd.Series(dates).dt.to_period("M")).min().tolist()

    out = {}  # date -> daily return
    for i, entry in enumerate(entries):
        entry = pd.Timestamp(entry)
        cand = dl[(dl["date"] == entry) & dl["dte"].between(35, 65)]
        if cand.empty or not {"CO", "PO"}.issubset(set(cand["contract_type"])):
            continue
        exp = cand.loc[(cand["dte"] - 45).abs().idxmin(), "expire_date"]
        piv = (
            cand[cand["expire_date"] == exp]
            .pivot_table(
                index="exercise_price",
                columns="contract_type",
                values="settle_price",
                aggfunc="last",
            )
            .dropna(subset=["CO", "PO"])
        )
        if piv.empty:
            continue
        k = (piv["CO"] - piv["PO"]).abs().idxmin()
        try:
            cc, pc = keycode.loc[(exp, k, "CO")], keycode.loc[(exp, k, "PO")]
        except KeyError:
            continue
        nxt = (
            pd.Timestamp(entries[i + 1])
            if i + 1 < len(entries)
            else dates[-1] + pd.Timedelta(days=1)
        )
        window = dates[(dates >= entry) & (dates < nxt)]
        prev = None
        for t in window:
            try:
                v = float(sc.loc[(cc, t)]) + float(sc.loc[(pc, t)])
            except KeyError:
                prev = None
                continue
            if prev is not None:
                out[t] = (v - prev) / float(k)  # daily P&L per unit notional
            prev = v
    return pd.Series(out).sort_index()


def stats(r, label):
    sd = float(r.std())
    sh = float(r.mean()) / sd * np.sqrt(PPY) if sd > 0 else float("nan")
    g = deflated_sharpe_gate(r, n_trials=1, periods_per_year=PPY)
    return f"{label:8s} n={len(r):4d} Sharpe {sh:+.2f} skew {r.skew():+.2f} DSR@1 {g.severity}({g.message.split('=')[-1]})"


def main():
    lv = build_daily_longvol()
    idx = pd.read_parquet(IDX).set_index("date")["close"]
    idx.index = pd.to_datetime(idx.index)
    idx_ret = idx.pct_change()
    rv = idx_ret.rolling(20).std().shift(1)  # trailing realized vol (causal)
    common = lv.index.intersection(rv.dropna().index)
    lv = lv.reindex(common)
    rv = rv.reindex(common)
    eq = idx_ret.reindex(common)

    cheap = rv < rv.median()  # vol cheap (low) -> hold
    timed = lv.where(cheap, 0.0)

    print("=== CN 日频凸性(50ETF ATM 跨式,Δ/K,2020-2026)===", flush=True)
    print(stats(lv, "always"), flush=True)
    print(stats(timed[timed != 0].dropna() if False else timed.dropna(), "timed"), flush=True)
    print(f"\n与上证50日收益相关: always {lv.corr(eq):+.3f}", flush=True)
    worst = eq.nsmallest(30).index
    print(
        f"股票最差30日 always 平均日收益 {lv.reindex(worst).mean() * 100:+.2f}% (正=崩盘赔付=凸性)",
        flush=True,
    )
    print(
        f"timed 持有占比 {float(cheap.mean()):.0%}  年化: always {lv.mean() * PPY * 100:+.0f}%  timed {timed.mean() * PPY * 100:+.0f}%",
        flush=True,
    )


if __name__ == "__main__":
    main()
