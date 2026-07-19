"""PEAD-中性 × 正交价量-中性 组合 —— 能否靠分散把 Sharpe 抬向部署闸?

可部署市场中性 PEAD(2026-07-08 定案)Sharpe ~0.53、真 alpha,唯一缺口=强度中等不过 0.95。
框架组合定论:过闸需"够强 × 低相关 × 真广度"。PEAD 是慢信息/基本面惊喜,和价量正交——
把两条都做成 IF8888 对冲的市场中性 book,return-level 等权组合,看:
  ① corr(PEAD, 反转) 是否真低(正交假设);
  ② 组合 Sharpe 是否 > 单腿(分散兑现);
  ③ 组合是否够格进一步过 DSR(下一步做多腿 book / 加期权 VRP)。

两腿(都 cn.stock long-only + IF8888 对冲):
  A pead     = 业绩预告惊喜 rank + 21d 动量(V1,已定案的 lead)
  B reversal = 5d 反转(−过去5日收益 rank;CN 散户驱动短反主导,最强价量族之一)

fornax: CN_DATASET=~/dataset/cn_stock PYTHONPATH=src conda run -n zc python research/ensemble_pead_probe.py
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

from quant.alpha.providers import OHLCVProvider
from quant.core.market_structure import MarketStructure
from quant.data.cn_ashare import cn_fin_forecast
from quant.experiment.harness import run_experiment
from quant.experiment.idiosyncratic import MARKET_HEDGE_COL, hedge_book
from quant.experiment.vault_gate import panel_signal

MARKET = "cn.stock"
WINDOW = 60
PPY = 243.0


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


def _sharpe(r):
    sd = float(r.std())
    return float(r.mean()) / sd * np.sqrt(PPY) if sd > 0 else float("nan")


def _halves(r):
    m = len(r) // 2
    return round(_sharpe(r.iloc[:m]), 2), round(_sharpe(r.iloc[m:]), 2)


def _max_dd(r):
    eq = (1 + r).cumprod()
    return float((eq / eq.cummax() - 1).min())


def _hedged_oos(sig, close, tmp, family):
    base = MarketStructure.from_market(MARKET).as_construct()
    close_h = close.copy()
    close_h[MARKET_HEDGE_COL] = _if_price(close.index)

    def construct(w, b):
        return hedge_book(base(w, b))

    res = run_experiment(
        sig,
        {"close": close_h},
        family=family,
        lookback=21,
        holding=21,
        n_trials=3,
        ledger_root=Path(tmp),
        market=MARKET,
        construct=construct,
        hedge_cols=(MARKET_HEDGE_COL,),
        use_ledger_trials=False,
    )
    return res.detail["oos_returns"]


def main():
    print("building bundle (hs300+zz500) + events...", flush=True)
    bundle = OHLCVProvider(start="2010-01-01", cn_universe="hs300+zz500").panels(MARKET)
    close = bundle["close"]
    ev = _events()
    raw_p = _event_panel(ev, "s")
    mom = (close.shift(1) / close.shift(21) - 1).rank(axis=1)

    pead_factor = raw_p.rank(axis=1) + mom
    rev_factor = (-(close.shift(1) / close.shift(6) - 1)).rank(axis=1)  # 5d reversal (higher=long)

    with tempfile.TemporaryDirectory() as tmp:
        a = _hedged_oos(panel_signal(pead_factor, long_short=False), close, tmp, "ens_pead")
        print("  done: pead-neutral", flush=True)
        b = _hedged_oos(panel_signal(rev_factor, long_short=False), close, tmp, "ens_rev")
        print("  done: reversal-neutral", flush=True)

    df = pd.concat([a.rename("pead"), b.rename("rev")], axis=1).dropna()
    corr = float(df["pead"].corr(df["rev"]))
    eq = 0.5 * df["pead"] + 0.5 * df["rev"]
    # inverse-vol weight (simple risk parity of 2 legs)
    wa = 1 / df["pead"].std()
    wb = 1 / df["rev"].std()
    rp = (wa * df["pead"] + wb * df["rev"]) / (wa + wb)

    print("\n=== PEAD-中性 × 反转-中性 组合(IF8888 对冲,hs300+zz500)===", flush=True)
    print(
        f"  单腿 Sharpe: pead={_sharpe(df['pead']):.3f}  reversal={_sharpe(df['rev']):.3f}",
        flush=True,
    )
    print(f"  相关性 corr(pead,rev) = {corr:.3f}   (低=正交,分散有效)", flush=True)
    print(
        f"  等权组合   Sharpe={_sharpe(eq):.3f}  MaxDD={_max_dd(eq):.3f}  半场={_halves(eq)}",
        flush=True,
    )
    print(
        f"  逆波动组合 Sharpe={_sharpe(rp):.3f}  MaxDD={_max_dd(rp):.3f}  半场={_halves(rp)}",
        flush=True,
    )
    lift = _sharpe(rp) - max(_sharpe(df["pead"]), _sharpe(df["rev"]))
    print(
        f"\nread: 组合 vs 最佳单腿 lift = {lift:+.3f}  => {'分散兑现' if lift > 0.05 else '分散未兑现'}",
        flush=True,
    )


if __name__ == "__main__":
    main()
