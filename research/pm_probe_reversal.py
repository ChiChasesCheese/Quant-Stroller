"""Polymarket 概率路径横截面反转探针(path_reversal_12h)。

Phase 0 pooled 诊断发现 12h 概率增量 lag-1 自相关 = -0.094(t=-37.5)——极强的
短期均值回复。本探针把它变成"可交易性"判断:横截面 decile 反转组合(做多上一步
Δp 最负、做空最正),线性概率 MTM,三档单边成本(0/50/150 bps),外加两项
bounce 检验:① 隔步信号(t-2→t-1 预测 t→t+1)重跑;② 按 volume 三档分层看
lag-1 反转强度(bid-ask bounce 假象应在低流动性更强)。

运行:QUANT_LAKE_ROOT=<lake> uv run python research/pm_probe_reversal.py
输出:$QUANT_LAKE_ROOT/probes/reversal.json
"""

from __future__ import annotations

import json
from typing import Any

import numpy as np
import pandas as pd

from quant.data.lake import lake_root
from quant.data.polymarket.lake import lake_markets, lake_prices

TOP_N = 3000  # 按 volume 降序取的市场数(控制计算量)
MIN_POINTS = 60  # 每市场最少 12h 价格点
MIN_ABS_DP = 0.01  # 信号门槛 |Δp| ≥ 0.01
ALIVE_BUFFER = pd.Timedelta(days=3)  # 距 end_date > 3 天,避开结算收敛段
COST_BPS = (0.0, 50.0, 150.0)  # 单边成本三档;每步双边换手 ≈ 2x单边
STEPS_PER_YEAR = 730.0  # 一年 730 个 12h 步
MIN_UNIVERSE = 20  # 当步可交易市场数下限(decile ≥ 2 个名字)


def load_panel() -> tuple[pd.DataFrame, pd.Series, pd.Series]:
    """按 volume 降序装载 top-N resolved 市场的 12h YES 概率面板。

    返回 (panel, end_dates, volumes);panel 列 = token_id_yes,行 = 12h 网格
    (ts floor 到 12h,去掉采集时刻的秒级偏移),不做前向填充——缺格的 Δp 为 NaN。
    """
    m = lake_markets()
    resolved = m[m["closed"] & m["outcome_yes"].notna() & m["volume"].notna()]
    resolved = resolved.sort_values("volume", ascending=False)

    series: dict[str, pd.Series] = {}
    end_dates: dict[str, pd.Timestamp] = {}
    volumes: dict[str, float] = {}
    for row in resolved.itertuples():
        if len(series) >= TOP_N:
            break
        tid = str(row.token_id_yes)
        px = lake_prices(tid)
        if len(px) < MIN_POINTS:
            continue
        s = (
            px.assign(ts=px["ts"].dt.floor("12h"))
            .drop_duplicates("ts", keep="last")
            .set_index("ts")["price"]
            .sort_index()
        )
        if len(s) < MIN_POINTS:
            continue
        series[tid] = s
        end_dates[tid] = row.end_date
        volumes[tid] = float(row.volume)

    panel = pd.DataFrame(series)
    grid = pd.date_range(panel.index.min(), panel.index.max(), freq="12h", tz="UTC")
    panel = panel.reindex(grid)
    return panel, pd.Series(end_dates), pd.Series(volumes)


def alive_mask(panel: pd.DataFrame, end_dates: pd.Series) -> np.ndarray:
    """行 x 列布尔阵:该 12h 步距市场 end_date 还有 > 3 天。"""
    cutoff = (end_dates.reindex(panel.columns) - ALIVE_BUFFER).to_numpy()
    ts = panel.index.to_numpy()[:, None]
    return ts < cutoff[None, :]


def backtest(dp: np.ndarray, alive: np.ndarray, skip_step: bool) -> np.ndarray:
    """横截面 decile 反转:多 Δp 最负 decile、空最正 decile,持有 1 步。

    每 $1 总名义(两腿各 $0.5),线性概率 MTM:多腿 +Δp_next、空腿 -Δp_next。
    skip_step=True 时用 t-2→t-1 的 Δp 当信号(跳过毗邻步,bounce 检验①)。
    返回逐步 gross 收益序列(只含成交步)。
    """
    n_rows = dp.shape[0]
    sig_lag = 1 if skip_step else 0  # 信号相对当前行再往回移几行
    rets: list[float] = []
    for t in range(sig_lag + 1, n_rows - 1):
        sig = dp[t - sig_lag]
        fwd = dp[t + 1]
        ok = alive[t] & np.isfinite(sig) & np.isfinite(fwd) & (np.abs(sig) >= MIN_ABS_DP)
        n = int(ok.sum())
        if n < MIN_UNIVERSE:
            continue
        idx = np.flatnonzero(ok)
        order = idx[np.argsort(sig[idx])]
        n_dec = max(1, n // 10)
        long_leg = order[:n_dec]  # Δp 最负 → 买 YES
        short_leg = order[-n_dec:]  # Δp 最正 → 买 NO(收益 = -Δp_next)
        rets.append(0.5 * float(fwd[long_leg].mean()) - 0.5 * float(fwd[short_leg].mean()))
    return np.asarray(rets)


def perf(rets: np.ndarray, cost_bps: float) -> dict[str, float]:
    """扣每步双边成本(2x单边)后的年化 Sharpe(x sqrt(730))与累计收益。"""
    net = rets - 2.0 * cost_bps * 1e-4
    sd = float(net.std(ddof=1))
    sharpe = float(net.mean() / sd * np.sqrt(STEPS_PER_YEAR)) if sd > 0 else float("nan")
    total = float(np.prod(1.0 + net) - 1.0)
    return {"sharpe": round(sharpe, 3), "total_return": round(total, 4)}


def pooled_ac1(dp: np.ndarray, alive: np.ndarray, cols: np.ndarray) -> float:
    """一组市场的 pooled lag-1 自相关:毗邻两步 Δp 皆有效且皆存活的配对合并求相关。"""
    a = dp[:-1][:, cols]
    b = dp[1:][:, cols]
    ok = np.isfinite(a) & np.isfinite(b) & alive[:-1][:, cols] & alive[1:][:, cols]
    x, y = a[ok], b[ok]
    if len(x) < 100:
        return float("nan")
    return float(np.corrcoef(x, y)[0, 1])


def main() -> None:
    panel, end_dates, volumes = load_panel()
    alive = alive_mask(panel, end_dates)
    dp = panel.diff().to_numpy()

    gross = backtest(dp, alive, skip_step=False)
    skip = backtest(dp, alive, skip_step=True)

    # 流动性三档(top-N 内按 volume 排名切三等份)的 pooled lag-1 反转强度
    order = np.argsort(-volumes.reindex(panel.columns).to_numpy())
    tiers = np.array_split(order, 3)
    by_liq = {
        name: round(pooled_ac1(dp, alive, cols), 4)
        for name, cols in zip(("high", "mid", "low"), tiers, strict=True)
    }

    result: dict[str, Any] = {
        "strategy": "path_reversal_12h",
        "n_markets": int(panel.shape[1]),
        "n_steps": len(gross),
        "gross": perf(gross, 0.0),
        "net_50bps": perf(gross, 50.0),
        "net_150bps": perf(gross, 150.0),
        "skip_step": {
            "sharpe_gross": perf(skip, 0.0)["sharpe"],
            "total_return_gross": perf(skip, 0.0)["total_return"],
            "n_steps": len(skip),
        },
        "by_liquidity": by_liq,
        "caveats": [
            "线性概率 MTM(概率点 = 美元/每$1名义),两腿各 $0.5,不加杠杆、不复利建仓;空腿=买 NO,资金占用与多腿同阶未细算",
            "组合成形要求 t+1 网格价存在(缺格市场剔除)——相对'按最后价平仓'有轻微前视,但存活过滤(距 end_date>3天)下缺格主要是采集缝隙",
            "成本为平坦 bps 代理;真实 Polymarket 点差以概率点计,在 p 接近 0/1 时按比例远高于 bps 档,150bps 档仍可能低估尾部市场成本",
            "universe = resolved 且按 volume 取 top 3000——对小市场的反转强度(低流动性档 AC1 更负)不代表可成交",
            "结算收敛段已用 3 天 buffer 剔除,但事件跳变(新闻冲击)仍在样本内,decile 极端腿天然聚集事件市场",
        ],
    }

    out = lake_root(None) / "probes" / "reversal.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False))
    print(json.dumps(result, indent=2, ensure_ascii=False))
    print(f"\nwritten -> {out}")


if __name__ == "__main__":
    main()
