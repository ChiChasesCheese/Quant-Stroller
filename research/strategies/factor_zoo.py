"""factor_zoo — 声明式横截面因子注册表(producer 的内容层)。

每条 FactorDef = 一个可增量跑的策略定义:稳定 id(→ ledger exp_id `mf_<market>_<id>`)、market、
family、compute(OHLCV 宽面板 dict → 宽因子 DataFrame)、闸 horizon。方向不预设——screen_pool 按
样本内 IC 符号搜(direction 是搜索的一部分,DSR 已 x2 计费)。

compute 是纯函数:只读 panels(close/open/high/low/volume,都是 datesxnames 宽表),因果(t 时刻的
值只用 ≤t 的数据),返回同形宽因子。跨票量纲由 screen_pool 的 rank(pct) 归一,所以量纲不敏感。

增量协议:新策略只管 append(id 唯一)。改了已跑策略的 compute?换个 id(旧 ledger 行按旧 id 保留,
可追溯),别原地改语义。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import final

import numpy as np
import pandas as pd


@final
@dataclass(frozen=True)
class FactorDef:
    """一条策略定义(横截面因子)。consumer 把它转成 quant.experiment.screen.FactorRecipe。"""

    id: str  # 稳定唯一 → exp_id mf_<market>_<id>
    market: str  # "us.stock" | "cn.stock" | ...
    family: str  # momentum / reversal / lowvol / liquidity / lottery / trend / ...
    compute: Callable[[dict[str, pd.DataFrame]], pd.DataFrame] = field(repr=False)
    fwd: int = 5  # IC 预筛 + 闸的前向 horizon(天)
    holding: int = 21  # 闸的持有期(天)


# ------------------------------------------------------------------ 因子计算原语(纯函数)


def _ret(panels: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return panels["close"].pct_change(fill_method=None)


def momentum(lookback: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """过去 lookback 天累计收益(经典 winner-minus-loser 横截面动量)。"""
    return lambda p: p["close"].pct_change(lookback, fill_method=None)


def momentum_skip(lookback: int, skip: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """12-1 式:过去 lookback 天动量但跳过最近 skip 天(避开短期反转污染)。"""
    return lambda p: p["close"].shift(skip) / p["close"].shift(lookback) - 1.0


def reversal(lookback: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """短期反转:过去 lookback 天收益取负(赢家近期跑输)。"""
    return lambda p: -p["close"].pct_change(lookback, fill_method=None)


def realized_vol(lookback: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """已实现波动率(low-vol 异象:低波跑赢,方向由 IC 搜)。"""
    return lambda p: _ret(p).rolling(lookback).std()


def downside_vol(lookback: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """下行波动率(只算负收益的 std)。"""

    def f(p: dict[str, pd.DataFrame]) -> pd.DataFrame:
        r = _ret(p)
        return r.where(r < 0).rolling(lookback, min_periods=lookback // 2).std()

    return f


def vol_of_vol(lookback: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """波动的波动(不确定性代理)。"""
    return lambda p: _ret(p).rolling(lookback).std().rolling(lookback).std()


def max_lottery(lookback: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """MAX 彩票效应:过去 lookback 天最大单日收益(高 = 彩票票,通常跑输)。"""
    return lambda p: _ret(p).rolling(lookback).max()


def ret_skew(lookback: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """收益偏度(正偏 = 彩票,通常跑输)。"""
    return lambda p: _ret(p).rolling(lookback).skew()


def amihud_illiq(lookback: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """Amihud 非流动性:|ret| / 美元成交额 的均值(流动性溢价代理)。"""

    def f(p: dict[str, pd.DataFrame]) -> pd.DataFrame:
        dollar = (p["close"] * p["volume"]).replace(0, np.nan)
        return (_ret(p).abs() / dollar).rolling(lookback).mean()

    return f


def dollar_vol_trend(lookback: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """美元成交额均值(规模/关注度代理)。"""
    return lambda p: (p["close"] * p["volume"]).rolling(lookback).mean()


def volume_trend(lookback: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """成交量趋势:近期均量 / 更长期均量(放量 = 关注度)。"""
    return lambda p: p["volume"].rolling(lookback).mean() / p["volume"].rolling(lookback * 4).mean()


def hl_range(lookback: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """日内高低幅均值 / close(波动/注意力代理)。"""
    return lambda p: ((p["high"] - p["low"]) / p["close"]).rolling(lookback).mean()


def ma_distance(lookback: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """价格相对 lookback 日均线的偏离(趋势强度)。"""
    return lambda p: p["close"] / p["close"].rolling(lookback).mean() - 1.0


def high_proximity(lookback: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """距 lookback 日最高价的接近度(George-Hwang 52 周高动量)。"""
    return lambda p: p["close"] / p["close"].rolling(lookback).max()


def trend_r2(lookback: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """趋势质量:log 价格对时间的滚动 R²(平滑趋势 vs 噪声)。"""

    def f(p: dict[str, pd.DataFrame]) -> pd.DataFrame:
        logp = np.log(p["close"])
        x = pd.Series(np.arange(len(logp)), index=logp.index, dtype=float)
        # 滚动相关系数平方 ≈ 趋势对时间的解释度(便宜的 R² 代理)
        corr = logp.rolling(lookback).corr(x)
        return corr**2

    return f


# ------------------------------------------------------------------ 注册表(增量 append)


def _us(defs: list[FactorDef]) -> list[FactorDef]:
    return defs


_FACTORS: list[FactorDef] = [
    # momentum
    FactorDef("mom_21", "us.stock", "momentum", momentum(21)),
    FactorDef("mom_63", "us.stock", "momentum", momentum(63)),
    FactorDef("mom_126", "us.stock", "momentum", momentum(126)),
    FactorDef("mom_252", "us.stock", "momentum", momentum(252)),
    FactorDef("mom_252skip21", "us.stock", "momentum", momentum_skip(252, 21)),
    FactorDef("mom_126skip21", "us.stock", "momentum", momentum_skip(126, 21)),
    # reversal
    FactorDef("rev_1", "us.stock", "reversal", reversal(1), fwd=1),
    FactorDef("rev_5", "us.stock", "reversal", reversal(5), fwd=5),
    FactorDef("rev_10", "us.stock", "reversal", reversal(10), fwd=5),
    FactorDef("rev_21", "us.stock", "reversal", reversal(21), fwd=5),
    # low vol / risk
    FactorDef("vol_21", "us.stock", "lowvol", realized_vol(21)),
    FactorDef("vol_63", "us.stock", "lowvol", realized_vol(63)),
    FactorDef("vol_126", "us.stock", "lowvol", realized_vol(126)),
    FactorDef("downvol_63", "us.stock", "lowvol", downside_vol(63)),
    FactorDef("volofvol_63", "us.stock", "lowvol", vol_of_vol(63)),
    # lottery / skew
    FactorDef("maxret_21", "us.stock", "lottery", max_lottery(21)),
    FactorDef("skew_63", "us.stock", "lottery", ret_skew(63)),
    FactorDef("skew_126", "us.stock", "lottery", ret_skew(126)),
    # liquidity / volume
    FactorDef("amihud_21", "us.stock", "liquidity", amihud_illiq(21)),
    FactorDef("amihud_63", "us.stock", "liquidity", amihud_illiq(63)),
    FactorDef("dollarvol_21", "us.stock", "liquidity", dollar_vol_trend(21)),
    FactorDef("voltrend_21", "us.stock", "liquidity", volume_trend(21)),
    FactorDef("hlrange_21", "us.stock", "liquidity", hl_range(21)),
    # trend
    FactorDef("ma_dist_50", "us.stock", "trend", ma_distance(50)),
    FactorDef("ma_dist_200", "us.stock", "trend", ma_distance(200)),
    FactorDef("high_252", "us.stock", "trend", high_proximity(252)),
    FactorDef("trendr2_126", "us.stock", "trend", trend_r2(126)),
]

REGISTRY: list[FactorDef] = _us(_FACTORS)
