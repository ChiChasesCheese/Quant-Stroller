"""事件(终端结算)策略的评估原语 — 博彩数学,不是资产定价数学。

价格=隐含概率的市场里,评估单位是"事件"而非"资产时序":校准曲线/Brier 衡量市场
定价质量(与我们模型的分歧=edge 候选),event_pnl 是持有到结算的费后单事件收益,
kelly_fraction 给二元 payoff 下的仓位。概率路径类策略照走 run_experiment,不进这里。
Spec: docs/superpowers/specs/2026-07-09-polymarket-event-market-design.md D5。"""

from __future__ import annotations

import numpy as np
import pandas as pd


def brier_score(price: pd.Series, outcome: pd.Series) -> float:
    """均方概率误差;完美预报=0,50/50 盲猜=0.25。"""
    return float(((price - outcome) ** 2).mean())


def calibration_table(price: pd.Series, outcome: pd.Series, bins: int = 10) -> pd.DataFrame:
    """按价格分桶的 隐含概率 vs 实际发生率;favorite-longshot bias 直接读表。"""
    edges = np.linspace(0.0, 1.0, bins + 1)
    cut = pd.cut(price, edges, include_lowest=True, right=False)
    grouped = pd.DataFrame({"price": price, "outcome": outcome, "bin": cut}).groupby(
        "bin", observed=True
    )
    tab = grouped.agg(
        n=("outcome", "size"),
        implied_mean=("price", "mean"),
        realized_rate=("outcome", "mean"),
    ).reset_index()
    tab["bin_left"] = tab["bin"].map(lambda iv: float(iv.left)).astype(float)
    tab["bin_right"] = tab["bin"].map(lambda iv: float(iv.right)).astype(float)
    return tab[["bin_left", "bin_right", "n", "implied_mean", "realized_rate"]]


def event_pnl(
    entry_price: pd.Series, outcome: pd.Series, fee_bps: float | pd.Series = 0.0
) -> pd.Series:
    """每 $1 本金买 YES 持有到结算:赢 (1-c)/c,输 -1;taker 费按本金一次性近似扣除。

    Polymarket 真实费率是 shares*价格的对称公式(50¢ 处峰值);bps-on-stake 是保守
    近似,品类费率经 quant.data.polymarket.fees 查表传入。买 NO 视角 = 对 (1-价格,
    1-结果) 调用本函数。"""
    gross = np.where(outcome > 0.5, (1.0 - entry_price) / entry_price, -1.0)
    fee = pd.Series(fee_bps, index=entry_price.index, dtype=float).fillna(0.0) / 1e4
    return pd.Series(gross, index=entry_price.index) - fee


def kelly_fraction(prob: float, price: float) -> float:
    """买 YES @price、自信概率 prob 的 Kelly 仓位 (prob-price)/(1-price);无/负 edge → 0。"""
    if not 0.0 < price < 1.0:
        raise ValueError(f"price must be in (0,1), got {price}")
    return max(0.0, (prob - price) / (1.0 - price))
