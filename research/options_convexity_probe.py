"""CN 期权凸性首探 —— 50ETF 前月 ATM 跨式(long straddle)是不是 book 缺的正偏凸性源?

广探定案:PEAD 把 book 抬到 1.09,但仍卡结构性负偏 skew(−0.73,多头股票腿左尾)。下一前沿=
正偏凸性(long vol 在崩盘里赚钱)。CN 有 50ETF 期权(4994 张 CO/PO,greeks+daily)——本探针造
前月 ATM 跨式日收益(不需标的现货:ATM=put-call 价格最接近的行权价),量它的 skew 与对股票的
相关性:若 skew>0 且崩盘里为正=CN long-vol 是可用凸性源,值得做成 book sleeve。首探,非可部署回测
(未扣真实点差/滚动成本;跨式收益以近月 ATM 价 day-over-day,同 expiry 才计,换月置 NaN)。

fornax: CN_DATASET=~/dataset/cn_stock PYTHONPATH=src conda run -n zc python research/options_convexity_probe.py
"""

from __future__ import annotations

import glob
import os

import numpy as np
import pandas as pd

OPT = os.path.expanduser("~/dataset/cn_options")
UNDERLYING = "510050.XSHG"


def main():
    ci = pd.read_parquet(os.path.join(OPT, "contract_info.parquet"))
    ci = ci[ci["underlying_symbol"] == UNDERLYING][
        ["code", "contract_type", "exercise_price", "expire_date"]
    ].copy()
    ci["expire_date"] = pd.to_datetime(ci["expire_date"])
    codes = set(ci["code"])
    print(f"50ETF option contracts: {len(ci)}", flush=True)

    # daily prices (recent years for tractability)
    frames = []
    for fp in sorted(glob.glob(os.path.join(OPT, "daily", "opt_daily_*.parquet"))):
        yr = int(fp.split("_")[-1].split(".")[0])
        if yr < 2020:
            continue
        d = pd.read_parquet(fp, columns=["code", "date", "close"])
        frames.append(d[d["code"].isin(codes)])
    dl = pd.concat(frames, ignore_index=True)
    dl["date"] = pd.to_datetime(dl["date"])
    dl = dl.merge(ci, on="code", how="left")
    dl["dte"] = (dl["expire_date"] - dl["date"]).dt.days
    dl = dl[
        (dl["dte"] >= 20) & (dl["dte"] <= 60) & (dl["close"] > 0)
    ]  # avoid front-week theta cliff
    print(
        f"daily option rows (dte 7-60): {len(dl):,}  dates {dl['date'].min().date()}..{dl['date'].max().date()}",
        flush=True,
    )

    # per (date): front expiry = smallest expire_date; ATM strike = min |call_close - put_close|
    rows = []
    for date, g in dl.groupby("date"):
        exp = g["expire_date"].min()
        gg = g[g["expire_date"] == exp]
        piv = gg.pivot_table(
            index="exercise_price", columns="contract_type", values="close", aggfunc="last"
        )
        if "CO" not in piv or "PO" not in piv:
            continue
        piv = piv.dropna(subset=["CO", "PO"])
        if piv.empty:
            continue
        atm_k = (piv["CO"] - piv["PO"]).abs().idxmin()
        straddle = float(piv.loc[atm_k, "CO"] + piv.loc[atm_k, "PO"])
        rows.append({"date": date, "exp": exp, "k": atm_k, "straddle": straddle})

    s = pd.DataFrame(rows).sort_values("date").set_index("date")
    # daily long-straddle return, only when (exp,strike) unchanged day-over-day (else roll -> NaN)
    same = (s["exp"] == s["exp"].shift(1)) & (s["k"] == s["k"].shift(1))
    ret = (s["straddle"] / s["straddle"].shift(1) - 1).where(same)
    ret = ret.dropna()
    ppy = 243.0

    def sharpe(r):
        return float(r.mean()) / float(r.std()) * np.sqrt(ppy) if r.std() > 0 else float("nan")

    # equity comparison: 50ETF straddle vs SPX/CN equity crash — use IF9999 (沪深300 index) return
    ifp = pd.read_parquet(
        os.path.expanduser("~/dataset/cn_futures/continuous/IF9999.CCFX.parquet")
    ).set_index("date")["close"]
    ifp.index = pd.to_datetime(ifp.index)
    eq = ifp.pct_change().reindex(ret.index)
    corr = float(ret.corr(eq))
    worst = eq.nsmallest(20).index  # 20 worst equity days
    straddle_on_crash = float(ret.reindex(worst).mean())

    print("\n=== CN 50ETF 前月 ATM 跨式(long vol)首探 ===", flush=True)
    print(f"  样本 {ret.index.min().date()}..{ret.index.max().date()}  {len(ret)} 日", flush=True)
    print(
        f"  年化收益 {ret.mean() * ppy * 100:+.1f}%  Sharpe {sharpe(ret):+.2f}  日 skew {ret.skew():+.2f}  日 kurt {ret.kurtosis():+.1f}",
        flush=True,
    )
    print(f"  与沪深300日收益相关 {corr:+.3f}  (负=对冲股票)", flush=True)
    print(
        f"  股票最差20日的跨式平均日收益 {straddle_on_crash * 100:+.2f}%  (正=崩盘里赚钱=凸性)",
        flush=True,
    )
    verdict = (
        "凸性源成立(负carry但正skew+崩盘为正)"
        if ret.skew() > 0.5 and straddle_on_crash > 0
        else "凸性不明显"
    )
    print(f"\nread: {verdict}", flush=True)


if __name__ == "__main__":
    main()
