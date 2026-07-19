"""Multi-asset book + PEAD-CN sleeve —— 把可部署市场中性 PEAD 作第 6 条正交腿装进跨市场 book。

CN 广探定案(2026-07-08):PEAD 是 CN 唯一市场中性真 alpha(~0.53),CN 内部找不到能与之分散的
第二腿。正确路径=把 PEAD-中性(多头业绩预告篮 + 空头 IF)作独立 sleeve 加进框架已有的多资产 book
(美股低波/动量 + 商品动量 + CTA 趋势 + 弱 CN 动量)。PEAD 是基本面惊喜、和这些价量/趋势腿正交。
问:加 PEAD 腿后 book 的 DSR 能否被推过 0.95?复用 `multi_asset_book_e2e` 的 loader/sleeve/组合。

fornax: CN_DATASET=~/dataset/cn_stock PYTHONPATH=src conda run -n zc python research/multi_asset_book_pead_e2e.py
"""

from __future__ import annotations

import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # research/ on path
import multi_asset_book_e2e as mab

from quant.alpha.cross_section import monthly_long
from quant.backtest.metrics import compute_metrics
from quant.core.market_structure import MarketStructure
from quant.data.cn_ashare import cn_fin_forecast, cn_panel
from quant.experiment.gates import deflated_sharpe_gate
from quant.portfolio.construction import risk_parity

WINDOW = 60


def _events():
    df = cn_fin_forecast(None)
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


def _event_panel(ev, close):
    wide = ev.pivot_table(index="pub", columns="code", values="s", aggfunc="last")
    grid = pd.date_range(
        wide.index.min(), wide.index.max() + pd.tseries.offsets.BDay(WINDOW), freq="B", tz="UTC"
    )
    p = wide.reindex(grid).ffill(limit=WINDOW).shift(1)
    return p.reindex(index=close.index, columns=close.columns)


def _if_ret(close_index):
    fp = os.path.expanduser("~/dataset/cn_futures/continuous/IF8888.CCFX.parquet")
    s = pd.read_parquet(fp).set_index("date")["close"]
    s = s[s > 0]
    idx = pd.to_datetime(s.index)
    s.index = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
    return s.reindex(close_index).ffill().pct_change(fill_method=None)


def sleeve_cn_pead() -> pd.Series:
    """PEAD-中性(多头业绩预告惊喜×动量 top 20% − 空头 IF 期货)月度收益,@cn 成本。"""
    close = cn_panel("hs300+zz500").close
    if getattr(close.index, "tz", None) is None:
        close.index = pd.DatetimeIndex(close.index).tz_localize("UTC")
    ev = _events()
    raw_p = _event_panel(ev, close)
    mom = (close.shift(1) / close.shift(21) - 1).rank(axis=1)
    factor = raw_p.rank(axis=1) + mom
    w = MarketStructure.from_market("cn.stock").enforce(
        monthly_long(factor, frac=0.2, ascending=False), close
    )
    long_ret = mab._ret(w, close, fee_bps=10.0)  # daily long-only net
    hedged = long_ret - _if_ret(close.index).reindex(long_ret.index).fillna(
        0.0
    )  # dollar-neutral short IF
    return mab._to_month(mab._monthly(hedged))


def main() -> None:
    us, commod = mab._us_close(), mab._commodity_close()
    builders = {
        "us_lowvol": lambda: mab.sleeve_us_lowvol(us),
        "us_momentum": lambda: mab.sleeve_us_momentum(us),
        "cn_momentum": mab.sleeve_cn_momentum,
        "cn_pead": sleeve_cn_pead,  # <-- NEW 6th sleeve
        "commodity_mom": lambda: mab.sleeve_commodity_momentum(commod),
        "tsmom_trend": lambda: mab.sleeve_tsmom(us, commod),
    }
    series = {}
    for name, fn in builders.items():
        try:
            s = fn().dropna()
            series[name] = s
            sm = compute_metrics((1 + s).cumprod(), periods_per_year=12)
            print(
                f"sleeve {name:<16} {len(s):>4} months  standalone Sharpe {sm.sharpe:5.2f}",
                flush=True,
            )
        except Exception as e:
            print(f"sleeve {name:<16} FAILED: {type(e).__name__}: {e}", flush=True)

    rmat = pd.DataFrame(series)
    print("\n=== correlation matrix (PEAD 应与价量/趋势腿低相关) ===", flush=True)
    print(rmat.corr().round(2).to_string(), flush=True)
    sub = rmat.dropna()

    def _rolling_rp(min_obs=36):
        w = pd.DataFrame(0.0, index=sub.index, columns=sub.columns)
        for i in range(min_obs, len(sub)):
            w.iloc[i] = risk_parity(sub.iloc[:i].cov()).reindex(sub.columns).fillna(0.0).to_numpy()
        return (sub * w).sum(axis=1).iloc[min_obs:]

    n = len(sub.columns)
    roll = _rolling_rp()
    best_single = max(
        compute_metrics((1 + sub[c]).cumprod(), periods_per_year=12).sharpe for c in sub.columns
    )
    variants = {
        "equal-weight": (sub.mean(axis=1), n),
        "risk-parity (full-sample)": ((sub * risk_parity(sub.cov())).sum(axis=1), n),
        "risk-parity (ROLLING OOS)": (roll, n),
    }
    print(
        f"\n=== BOOK+PEAD — {sub.index.min()} -> {sub.index.max()} ({len(sub)} mo), best single {best_single:.2f} ===",
        flush=True,
    )
    for label, (raw, nt) in variants.items():
        book = mab._vol_target(raw.dropna(), 0.10).dropna()
        m = compute_metrics((1 + book).cumprod(), periods_per_year=12)
        g1 = deflated_sharpe_gate(book, n_trials=1, periods_per_year=12)
        g5 = deflated_sharpe_gate(book, n_trials=nt, periods_per_year=12)
        print(f"\n  [{label}] (10% vol-target)", flush=True)
        print(
            f"    Sharpe {m.sharpe:.2f} | MaxDD {100 * m.max_drawdown:.1f}% | skew {book.skew():+.2f} | "
            f"DSR@1 {g1.severity}({g1.message.split('=')[-1]}) @{nt} {g5.severity}",
            flush=True,
        )


if __name__ == "__main__":
    main()
