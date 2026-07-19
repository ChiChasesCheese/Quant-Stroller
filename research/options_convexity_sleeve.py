"""CN 期权凸性 sleeve(正规版)—— 月度持有 50ETF ATM 跨式,P&L 按标的名义额归一,进 7 腿 book。

首探(options_convexity_probe.py)确认凸性形状(崩盘为正/负相关)但裸价格 pct_change 是 artifact。
正规做法:每月初买入 front(dte~30)ATM 跨式(delta≈0=纯波动),持有 ~20 交易日,
月收益 =(V_exit − V_entry)/ K(K≈入场现货,self-contained;用 settle_price)。这是干净的 long-vol
收益(小负 carry + 崩盘大正 = 正偏)。加进 PEAD 7 腿 book,看能否修掉负偏 skew(book 卡 0.95 的根因)。

fornax: CN_DATASET=~/dataset/cn_stock PYTHONPATH=src conda run -n zc python research/options_convexity_sleeve.py
"""

from __future__ import annotations

import glob
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import multi_asset_book_e2e as mab
import multi_asset_book_pead_e2e as mabp

from quant.backtest.metrics import compute_metrics
from quant.experiment.gates import deflated_sharpe_gate
from quant.portfolio.construction import risk_parity

OPT = os.path.expanduser("~/dataset/cn_options")
UND = "510050.XSHG"


def sleeve_cn_longvol() -> pd.Series:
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
    dl = dl.merge(ci, on="code", how="left")
    dl = dl[dl["settle_price"] > 0]
    dl["dte"] = (dl["expire_date"] - dl["date"]).dt.days

    # robust CODE+DATE lookup (avoid float-strike / dtype .loc mismatch)
    sc = dl.set_index(["code", "date"])["settle_price"]
    sc = sc[~sc.index.duplicated()]
    # (expire, strike, type) -> code
    keycode = ci.set_index(["expire_date", "exercise_price", "contract_type"])["code"]
    keycode = keycode[~keycode.index.duplicated()]

    def settle(code, dt):
        try:
            return float(sc.loc[(code, pd.Timestamp(dt))])
        except KeyError:
            return np.nan

    dates = pd.DatetimeIndex(np.sort(dl["date"].unique()))
    dser = pd.Series(dates)
    entries = dser.groupby(dser.dt.to_period("M")).min()

    rows = []
    for entry in entries:
        entry = pd.Timestamp(entry)
        cand = dl[(dl["date"] == entry) & (dl["dte"].between(35, 65))]
        if cand.empty or not {"CO", "PO"}.issubset(set(cand["contract_type"])):
            continue
        exp = cand.loc[
            (cand["dte"] - 45).abs().idxmin(), "expire_date"
        ]  # ~45d entry -> after 20 trade days dte~17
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
        k = (piv["CO"] - piv["PO"]).abs().idxmin()  # ATM strike
        try:
            cc, pc = keycode.loc[(exp, k, "CO")], keycode.loc[(exp, k, "PO")]
        except KeyError:
            continue
        v0 = float(piv.loc[k, "CO"] + piv.loc[k, "PO"])
        future = dser[dser > entry].reset_index(drop=True)
        if future.empty:
            continue
        exit_dt = future.iloc[min(19, len(future) - 1)]
        if (exp - exit_dt).days < 7:
            continue
        c1, p1 = settle(cc, exit_dt), settle(pc, exit_dt)
        if np.isnan(c1) or np.isnan(p1):
            continue
        rows.append({"month": pd.Period(entry, "M"), "ret": (c1 + p1 - v0) / float(k)})

    s = pd.DataFrame(rows).set_index("month")["ret"].sort_index()
    return s


def main():
    us, commod = mab._us_close(), mab._commodity_close()
    builders = {
        "us_lowvol": lambda: mab.sleeve_us_lowvol(us),
        "us_momentum": lambda: mab.sleeve_us_momentum(us),
        "cn_momentum": mab.sleeve_cn_momentum,
        "cn_pead": mabp.sleeve_cn_pead,
        "commodity_mom": lambda: mab.sleeve_commodity_momentum(commod),
        "tsmom_trend": lambda: mab.sleeve_tsmom(us, commod),
        "cn_longvol": sleeve_cn_longvol,  # <-- NEW convexity sleeve
    }
    series = {}
    for name, fn in builders.items():
        try:
            s = fn().dropna()
            series[name] = s
            sm = compute_metrics((1 + s).cumprod(), periods_per_year=12)
            print(
                f"sleeve {name:<14} {len(s):>4} mo  Sharpe {sm.sharpe:+.2f}  skew {s.skew():+.2f}",
                flush=True,
            )
        except Exception as e:
            print(f"sleeve {name:<14} FAILED: {type(e).__name__}: {e}", flush=True)

    rmat = pd.DataFrame(series)
    print("\n=== cn_longvol 相关性(应负相关股票腿=凸性)===", flush=True)
    print(rmat.corr()["cn_longvol"].round(2).to_string(), flush=True)
    sub = rmat.dropna()
    print(f"\n共同月份 {len(sub)}  ({sub.index.min()}..{sub.index.max()})", flush=True)

    def rp_roll(min_obs=36):
        w = pd.DataFrame(0.0, index=sub.index, columns=sub.columns)
        for i in range(min_obs, len(sub)):
            w.iloc[i] = risk_parity(sub.iloc[:i].cov()).reindex(sub.columns).fillna(0.0).to_numpy()
        return (sub * w).sum(axis=1).iloc[min_obs:]

    n = len(sub.columns)
    variants = {
        "risk-parity (full)": (sub * risk_parity(sub.cov())).sum(axis=1),
        "risk-parity (ROLLING OOS)": rp_roll(),
    }
    print(f"\n=== BOOK+PEAD+LONGVOL ({n} sleeves, 10% vol-target) ===", flush=True)
    for label, raw in variants.items():
        book = mab._vol_target(raw.dropna(), 0.10).dropna()
        m = compute_metrics((1 + book).cumprod(), periods_per_year=12)
        g1 = deflated_sharpe_gate(book, n_trials=1, periods_per_year=12)
        g5 = deflated_sharpe_gate(book, n_trials=n, periods_per_year=12)
        print(
            f"  [{label}] Sharpe {m.sharpe:.2f} | MaxDD {100 * m.max_drawdown:.1f}% | skew {book.skew():+.2f} | "
            f"DSR@1 {g1.severity}({g1.message.split('=')[-1]}) @{n} {g5.severity}",
            flush=True,
        )


if __name__ == "__main__":
    main()
