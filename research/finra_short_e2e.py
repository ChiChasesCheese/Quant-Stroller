"""FINRA 空头双轨的策略验证 — 预注册三条路径,四闸判决,REJECT 也是合格产出。

预注册(2026-07-13,先于任何回测跑动写下;文献锚点定方向,不做方向搜索):
  1. family=finra_short_si  exp=finra_short_si_dsi  — ΔSI 横截面反着做:半月 short interest
     增幅大的做空、降幅大的做多(空头知情性,Rapach-Ringgenberg-Zhou 2016 /
     Boehmer et al.)。signal = L/S(-ΔSI%),holding=10,lookback=21,n_trials=1。
  2. family=finra_short_si  exp=finra_short_si_dtc — days-to-cover 拥挤度:DTC 高(拥挤空头)
     做空、DTC 低做多。signal = L/S(-DTC),holding=10,lookback=21,n_trials=1。
     (同 family,ledger 自动把第 1 条的 trial 计入累计 DSR —— 家族诚实计数。)
  3. family=finra_short_svr exp=finra_short_svr_0 — 日度 short-volume-ratio 尖峰反转
     (Boehmer-Jones-Zhang 2008 空头流知情):SVR 相对自身 63d 的 z-score 高者做空、
     低者做多。holding=5,lookback=63,n_trials=1。
  任何超出以上三条的变体都必须提高 n_trials 再跑 —— 本脚本只含预注册路径。

PIT 纪律:轨 A 只经 publication_date(settlement+8 个工作日)对齐(shortdata.panels.pit_align,
发布日前可见即违规有测试钉死);轨 B 当日盘后公示,引擎内 signal.shift(1) 保证 t 值 t+1 成交。

数据:FINRA 归档(scripts/finra_archive.py,gitignored data/)x baseline cache 90 大盘股
(QUANT_DATA_CACHE;大盘股是 SI 异象文献里最弱的一段 —— 判决诚实,REJECT 合格)。

跑法:
  FINRA_ROOT=data QUANT_DATA_CACHE=/path/to/.baseline_cache \
      uv run python research/finra_short_e2e.py
"""

from __future__ import annotations

import os
from pathlib import Path

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.artifacts import clean_panel
from quant.data.shortdata import finra, panels
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

LED = LedgerRoot.canonical()
START, END = "2018-01-01", "2026-07-10"


def _ls(score: pd.DataFrame, frac: float = 0.3) -> pd.DataFrame:
    """横截面 L/S:score 最高 30% 等权做多、最低 30% 等权做空(逐日按可得名数)。"""
    valid = score.notna()
    n = valid.sum(axis=1)
    k = (n * frac).clip(lower=1).astype(int)
    hi = score.rank(axis=1, ascending=False)
    lo = score.rank(axis=1, ascending=True)
    long_leg = hi.le(k, axis=0).astype(float)
    short_leg = lo.le(k, axis=0).astype(float)
    w = long_leg.div(k, axis=0) - short_leg.div(k, axis=0)
    return w.where(n.gt(2 * 1 / frac), 0.0).fillna(0.0)  # 名数太少的日子空仓


def close_panel(store: CsvBarStore) -> pd.DataFrame:
    names = sorted(p.name for p in (Path(store.root) / "us" / "stock").iterdir() if p.is_dir())
    cols = {}
    for t in names:
        df = store.read_bars(Symbol(market="us", kind="stock", code=t), "1d")
        if df.empty:
            continue
        s = df.set_index(df["ts"].dt.tz_localize(None).dt.normalize())["close"]
        cols[t] = s[~s.index.duplicated(keep="last")]
    px = pd.DataFrame(cols).sort_index().loc[START:END]
    px = px.dropna(axis=1, thresh=int(len(px) * 0.5))
    # canonical 清洗(ohlcv_panels 同款 clean_panel):整票垃圾 feed(退市壳的次分钱报价、
    # ticker 复用错配)整列剔除,孤立坏 tick / 尖峰反转 NaN 掉。首跑不清洗时 29 根
    # |ret|>100% 的坏 bar 直接 FAIL data_quality 闸 —— 修数据,不动信号。
    # 注意副作用:GME 两根真实轧空 bar 也触发 ≥2 规则被整票剔除(canonical 规则一视同仁,
    # 对空头侧策略略偏善意,判决解读时记着这点)。
    cleaned, _n, dropped = clean_panel(px)
    cleaned = cleaned[[c for c in cleaned.columns if c not in set(dropped)]]
    return cleaned.dropna(how="all", axis=1).dropna(how="all", axis=0)


def main() -> None:
    root = Path(os.environ.get("FINRA_ROOT", "data"))
    px = close_panel(CsvBarStore())
    universe = list(px.columns)
    print(f"universe: {len(universe)} names, {px.index[0].date()} → {px.index[-1].date()}")

    si = finra.load_short_interest(root, symbols=universe)
    dsi = panels.pit_align(si, px.index, value_col="change_pct")
    dtc = panels.pit_align(si, px.index, value_col="days_to_cover")
    sv = finra.load_short_volume(root, symbols=universe)
    svr = panels.short_volume_ratio_panel(sv).reindex(px.index)
    print(
        f"SI: {si['settlement_date'].nunique()} settlements x {si['symbol'].nunique()} syms; "
        f"SVR: {svr.notna().any(axis=1).sum()} days covered"
    )

    runs = [
        (
            "finra_short_si",
            "finra_short_si_dsi",
            {"close": px, "dsi": dsi},
            lambda b: _ls(-b["dsi"].reindex(b["close"].index)),
            10,
            21,
        ),
        (
            "finra_short_si",
            "finra_short_si_dtc",
            {"close": px, "dtc": dtc},
            lambda b: _ls(-b["dtc"].reindex(b["close"].index)),
            10,
            21,
        ),
        (
            "finra_short_svr",
            "finra_short_svr_0",
            {"close": px, "svr": svr},
            lambda b: _ls(
                -((r := b["svr"].reindex(b["close"].index)) - r.rolling(63, min_periods=40).mean())
                / r.rolling(63, min_periods=40).std()
            ),
            5,
            63,
        ),
    ]
    for family, exp_id, bundle, signal, holding, lookback in runs:
        res = run_experiment(
            signal,
            bundle,
            family=family,
            lookback=lookback,
            holding=holding,
            n_trials=1,
            ledger_root=LED,
            exp_id=exp_id,
            market="us.stock",
        )
        blocked = [g.name for g in res.gates if g.severity.value == "fail"]
        print(f"\n[{exp_id}] verdict={res.verdict} sharpe={res.sharpe:+.2f}")
        for g in res.gates:
            print(f"  {g.severity.value:5} {g.name}: {g.message}")
        if blocked:
            print(f"  blocked_by: {', '.join(blocked)}")


if __name__ == "__main__":
    main()
