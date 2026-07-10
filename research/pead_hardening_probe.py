"""guidance PEAD 硬化探针 — 真 SUE 标准化 + event-time 持仓 + 子样本衰减,一次判清。

全 session 唯一真 lead(业绩预告惊喜 x 动量 0.52/dsr 0.82,BACKLOG 2026-07-07)的下一步:
BACKLOG 开出的四步验证里可离线做的三步,一个脚本、同一诚实闸门(purged-CV/DSR/CN 实测
成本/A股结构),n_trials 显式记 7(本探针 5 变体 + 原 guidance 族 2 个 alpha——同一研究
方向共享一个战役预算,不装失忆)。

变体(全部 cn.stock long-only,hs300+zz500):
  V0 raw_rank           裸惊喜 rank,月频(复现 0.16 基线)
  V1 raw_x_mom          裸惊喜 + 21d 动量复合,月频(复现 0.52 lead)
  V2 sue_rank           真 SUE(该股历史惊喜 expanding 均值/方差标准化)rank,月频
  V3 sue_x_mom          真 SUE + 动量复合,月频
  V4 sue_event_time     真 SUE,event-time:pub+1 起最长 60 交易日、每日在活跃事件集内
                        取 top 分位等权(日频再平衡,信号阶梯状所以换手温和)

每变体额外报上下半场 Sharpe(样本中点切分)——DSR 测不出"还活着吗",衰减是最后一道闸。

fornax:
    CN_DATASET=~/dataset/cn_stock PYTHONPATH=src python research/pead_hardening_probe.py
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

from quant.alpha.providers import OHLCVProvider
from quant.data.cn_ashare import cn_fin_forecast
from quant.experiment.harness import run_experiment
from quant.experiment.vault_gate import panel_signal

MARKET = "cn.stock"
WINDOW = 60  # event-time 持仓上限(交易日),同 GuidanceProvider 的 PEAD 漂移窗口
N_TRIALS = 7  # 5 变体 + 原 guidance 族 2 个 alpha(同方向共享战役预算)


def _events(root: str | None = None) -> pd.DataFrame:
    """业绩预告事件表 -> [pub, code, s(裸惊喜), sue(历史标准化)],按 pub 升序、严格因果。

    SUE = (s - 该股此前惊喜的 expanding 均值) / 此前惊喜的 expanding 标准差,均 shift(1)
    ——首两次预告没有历史分布,SUE 为 NaN(如实丢弃,不用未来信息补)。"""
    df = cn_fin_forecast(root)
    s = (
        pd.to_numeric(df["profit_ratio_min"], errors="coerce")
        + pd.to_numeric(df["profit_ratio_max"], errors="coerce")
    ) / 2.0
    ev = (
        pd.DataFrame({"pub": pd.to_datetime(df["pub_date"], utc=True), "code": df["code"], "s": s})
        .dropna(subset=["pub", "s"])
        .sort_values("pub")
        .reset_index(drop=True)
    )
    g = ev.groupby("code")["s"]
    mean_prev = g.transform(lambda x: x.expanding().mean().shift(1))
    std_prev = g.transform(lambda x: x.expanding().std().shift(1))
    ev["sue"] = (ev["s"] - mean_prev) / std_prev.replace(0.0, np.nan)
    return ev


def _event_panel(ev: pd.DataFrame, value: str) -> pd.DataFrame:
    """事件 -> (bday x code) 面板:pub 日落值、ffill 最长 WINDOW 日,再 shift(1) 保次日可交易。"""
    wide = ev.dropna(subset=[value]).pivot_table(
        index="pub", columns="code", values=value, aggfunc="last"
    )
    end = wide.index.max() + pd.tseries.offsets.BDay(WINDOW)
    grid = pd.date_range(wide.index.min(), end, freq="B", tz="UTC")
    return wide.reindex(grid).ffill(limit=WINDOW).shift(1)


def _mom_rank(close: pd.DataFrame) -> pd.DataFrame:
    return (close.shift(1) / close.shift(21) - 1).rank(axis=1)


def _daily_top_frac(panel: pd.DataFrame, frac: float = 0.2):  # type: ignore[no-untyped-def]
    """event-time 信号:每日在当日活跃事件集(panel 非 NaN)内取 top 分位等权,long-only。"""

    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        close = bundle["close"]
        score = panel.reindex(index=close.index, columns=close.columns).where(close.notna())
        ranks = score.rank(axis=1, ascending=False)
        n = score.notna().sum(axis=1)
        k = (n * frac).clip(lower=1).where(n >= 3)  # <3 个活跃事件的日子空仓
        w = (ranks.le(k, axis=0)).astype(float)
        return w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)

    return signal


def _halves(oos: pd.Series, ppy: float = 243.0) -> tuple[float, float]:
    mid = len(oos) // 2
    out = []
    for part in (oos.iloc[:mid], oos.iloc[mid:]):
        sd = float(part.std())
        out.append(float(part.mean()) / sd * float(np.sqrt(ppy)) if sd > 0 else float("nan"))
    return out[0], out[1]


def main() -> None:
    print("building bundle (ohlcv hs300+zz500) + guidance events...", flush=True)
    bundle = OHLCVProvider(start="2010-01-01").panels(MARKET)
    close = bundle["close"]
    ev = _events()
    n_sue = int(ev["sue"].notna().sum())
    print(f"close {close.shape}; events {len(ev)} (SUE 可定义 {n_sue})", flush=True)

    raw_p = _event_panel(ev, "s")
    sue_p = _event_panel(ev, "sue")
    mom = _mom_rank(close)

    variants = [
        ("V0 raw_rank", panel_signal(raw_p.rank(axis=1), long_short=False), 21),
        ("V1 raw_x_mom", panel_signal(raw_p.rank(axis=1) + mom, long_short=False), 21),
        ("V2 sue_rank", panel_signal(sue_p.rank(axis=1), long_short=False), 21),
        ("V3 sue_x_mom", panel_signal(sue_p.rank(axis=1) + mom, long_short=False), 21),
        ("V4 sue_event_time", _daily_top_frac(sue_p), WINDOW),
    ]

    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for name, sig, holding in variants:
            res = run_experiment(
                sig,
                bundle,
                family=f"pead_hard_{name.split()[0]}",
                lookback=21,
                holding=holding,
                n_trials=N_TRIALS,
                ledger_root=Path(tmp),
                market=MARKET,
                use_ledger_trials=False,
            )
            oos: pd.Series = res.detail["oos_returns"]
            h1, h2 = _halves(oos)
            rows.append(
                {
                    "variant": name,
                    "sharpe": round(res.sharpe, 3),
                    "dsr_prob": round(float(res.gates[-2].detail.get("prob", float("nan"))), 3),
                    "max_dd": round(res.detail["max_dd"], 3),
                    "half1": round(h1, 2),
                    "half2": round(h2, 2),
                    "verdict": res.verdict,
                }
            )
            print(f"  done: {name}", flush=True)

    df = pd.DataFrame(rows)
    print("\n=== guidance PEAD 硬化(CN hs300+zz500,@实测成本,n_trials=7)===")
    print(df.to_string(index=False))
    best = df.sort_values("dsr_prob", ascending=False).iloc[0]
    print(
        f"\nread: best={best['variant']} sharpe={best['sharpe']} dsr={best['dsr_prob']} "
        f"halves=({best['half1']},{best['half2']}) verdict={best['verdict']}"
    )


if __name__ == "__main__":
    main()
