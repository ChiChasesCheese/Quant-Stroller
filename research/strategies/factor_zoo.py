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


# --- 正交尝试:驱动机制与截面价量 cluster 不同的因子(qs-kuuy,实测是否真低相关)---


def long_reversal(lookback: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """De Bondt-Thaler 长期反转:过去 lookback 天(~2-3 年)累计收益取负。驱动 = 长周期
    过度反应均值回归,与短期(1-21 天)反转是不同的行为效应。"""
    return lambda p: -p["close"].pct_change(lookback, fill_method=None)


def overnight_rev(lookback: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """隔夜反转:-(open/prev_close - 1) 的滚动均值。驱动 = 隔夜新闻/情绪过度反应,与
    close-close 的日频反转是不同的微观窗口(隔夜 vs 日内混合)。"""

    def f(p: dict[str, pd.DataFrame]) -> pd.DataFrame:
        overnight = p["open"] / p["close"].shift(1) - 1.0
        return -overnight.rolling(lookback).mean()

    return f


def intraday_rev(lookback: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """日内反转:-(close/open - 1) 的滚动均值。驱动 = 日内做市/流动性,与隔夜正交(两段
    收益常反号)。"""

    def f(p: dict[str, pd.DataFrame]) -> pd.DataFrame:
        intraday = p["close"] / p["open"] - 1.0
        return -intraday.rolling(lookback).mean()

    return f


def resid_reversal(lookback: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """特质反转:先去掉当日横截面均值收益(≈去市场 beta),对残差做短期反转。驱动 = 特质
    过度反应,理论上比 raw 反转更正交于市场共同波动。"""

    def f(p: dict[str, pd.DataFrame]) -> pd.DataFrame:
        r = p["close"].pct_change(fill_method=None)
        resid = r.sub(r.mean(axis=1), axis=0)  # 去横截面均值 = 去市场 beta
        return -resid.rolling(lookback).sum()

    return f


def acceleration(lookback: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """动量加速度:近 lookback 动量 - 上一段 lookback 动量(价格的二阶变化)。驱动 = 趋势
    的曲率,与动量水平(一阶)不同。"""

    def f(p: dict[str, pd.DataFrame]) -> pd.DataFrame:
        c = p["close"]
        recent = c.pct_change(lookback, fill_method=None)
        prior = c.shift(lookback).pct_change(lookback, fill_method=None)
        return recent - prior

    return f


def pv_divergence(lookback: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """量价背离:滚动 corr(收益, 量变)取负(Alpha101 #6 风格)。驱动 = 量价确认/背离,
    与纯价格因子正交。"""

    def f(p: dict[str, pd.DataFrame]) -> pd.DataFrame:
        r = p["close"].pct_change(fill_method=None)
        dv = p["volume"].pct_change(fill_method=None).replace([np.inf, -np.inf], np.nan)
        return -r.rolling(lookback).corr(dv)

    return f


def t1_gap_resid(lookback: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """T+1 特质隔夜跳空(小红书线索,qs-kuuy):A股 T+1 下,个股隔夜跳空 = 集合竞价+开盘定价里
    新增的**个股特质信息**,该与日内收益分开。因子 = (open/prev_close - 1) 减当日横截面均值隔夜
    (≈减大盘隔夜),即「逆市高开」的特质跳空。方向由 IC 搜(线索说高开是正 alpha=动量);
    lookback=1 是单日跳空信号,>1 取滚动均值。短 horizon(fwd=1)贴合 T+1 微观结构。"""

    def f(p: dict[str, pd.DataFrame]) -> pd.DataFrame:
        overnight = p["open"] / p["close"].shift(1) - 1.0  # 每股隔夜跳空(集合竞价定价)
        resid = overnight.sub(overnight.mean(axis=1), axis=0)  # 减大盘隔夜 = 特质跳空
        return resid if lookback <= 1 else resid.rolling(lookback).mean()

    return f


def t1_intraday_resid(lookback: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """T+1 特质日内收益(隔夜的对照):(close/open - 1) 减横截面均值。与隔夜跳空正交(T+1
    锁仓下日内买家不能当日卖出,两段收益动力不同)——测两段是否反号/互补。"""

    def f(p: dict[str, pd.DataFrame]) -> pd.DataFrame:
        intraday = p["close"] / p["open"] - 1.0
        resid = intraday.sub(intraday.mean(axis=1), axis=0)
        return resid if lookback <= 1 else resid.rolling(lookback).mean()

    return f


def ret_kurtosis(lookback: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """收益峰度(肥尾):高峰度 = 跳跃风险,通常要溢价补偿。"""
    return lambda p: _ret(p).rolling(lookback).kurt()


def volume_vol(lookback: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """成交量波动率:量变的滚动 std(关注度/不确定性代理)。"""
    return lambda p: (
        p["volume"]
        .pct_change(fill_method=None)
        .replace([np.inf, -np.inf], np.nan)
        .rolling(lookback)
        .std()
    )


def low_proximity(lookback: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """距 lookback 日最低价的接近度(close/min;52 周低反转/抄底)。"""
    return lambda p: p["close"] / p["close"].rolling(lookback).min()


def roll_spread(lookback: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """Roll(1984)有效价差估计:2·sqrt(-cov(Δp_t, Δp_{t-1}))(负自协方差 = 价差)。流动性代理。"""

    def f(p: dict[str, pd.DataFrame]) -> pd.DataFrame:
        dp = p["close"].diff()
        cov = dp.rolling(lookback).cov(dp.shift(1))
        return 2.0 * np.sqrt(cov.clip(upper=0.0).abs())

    return f


def coskewness(lookback: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """协偏度:滚动 corr(个股收益, 市场收益平方)(系统性偏度暴露,Harvey-Siddique)。"""

    def f(p: dict[str, pd.DataFrame]) -> pd.DataFrame:
        r = _ret(p)
        mkt2 = (r.mean(axis=1)) ** 2
        return r.rolling(lookback).corr(mkt2)

    return f


# --------------------------------------------------- 因子谱系(market-agnostic,跨市场展开)

# 一条 spec = (id, family, compute, fwd, holding);compute 是纯 panel 函数,市场无关,所以同一
# 谱系在 us.stock 和 cn.stock 都注册(A股散户驱动 = 这些价量因子的原生战场)。market-specific 的
# long_short / construct 由 consumer(run_manifest)按 market 处理,不进 spec。
_Spec = tuple[str, str, "Callable[[dict[str, pd.DataFrame]], pd.DataFrame]", int, int]

_SPECS: list[_Spec] = [
    # momentum
    ("mom_21", "momentum", momentum(21), 5, 21),
    ("mom_63", "momentum", momentum(63), 5, 21),
    ("mom_126", "momentum", momentum(126), 5, 21),
    ("mom_252", "momentum", momentum(252), 5, 21),
    ("mom_252skip21", "momentum", momentum_skip(252, 21), 5, 21),
    ("mom_126skip21", "momentum", momentum_skip(126, 21), 5, 21),
    # reversal
    ("rev_1", "reversal", reversal(1), 1, 21),
    ("rev_5", "reversal", reversal(5), 5, 21),
    ("rev_10", "reversal", reversal(10), 5, 21),
    ("rev_21", "reversal", reversal(21), 5, 21),
    # low vol / risk
    ("vol_21", "lowvol", realized_vol(21), 5, 21),
    ("vol_63", "lowvol", realized_vol(63), 5, 21),
    ("vol_126", "lowvol", realized_vol(126), 5, 21),
    ("downvol_63", "lowvol", downside_vol(63), 5, 21),
    ("volofvol_63", "lowvol", vol_of_vol(63), 5, 21),
    # lottery / skew
    ("maxret_21", "lottery", max_lottery(21), 5, 21),
    ("skew_63", "lottery", ret_skew(63), 5, 21),
    ("skew_126", "lottery", ret_skew(126), 5, 21),
    # liquidity / volume
    ("amihud_21", "liquidity", amihud_illiq(21), 5, 21),
    ("amihud_63", "liquidity", amihud_illiq(63), 5, 21),
    ("dollarvol_21", "liquidity", dollar_vol_trend(21), 5, 21),
    ("voltrend_21", "liquidity", volume_trend(21), 5, 21),
    ("hlrange_21", "liquidity", hl_range(21), 5, 21),
    # trend
    ("ma_dist_50", "trend", ma_distance(50), 5, 21),
    ("ma_dist_200", "trend", ma_distance(200), 5, 21),
    ("high_252", "trend", high_proximity(252), 5, 21),
    ("trendr2_126", "trend", trend_r2(126), 5, 21),
    # 正交尝试(不同 driver — 实测是否真低相关于上面的截面价量 cluster)
    ("longrev_756", "ortho", long_reversal(756), 5, 21),
    ("overnight_rev_21", "ortho", overnight_rev(21), 5, 21),
    ("intraday_rev_21", "ortho", intraday_rev(21), 5, 21),
    ("resid_rev_5", "ortho", resid_reversal(5), 5, 21),
    ("accel_63", "ortho", acceleration(63), 5, 21),
    ("pvdiv_21", "ortho", pv_divergence(21), 5, 21),
    # --- 扩展到 ~100:更多 horizon + 新族(2026-07-24 批量) ---
    # momentum grid
    ("mom_5", "momentum", momentum(5), 5, 21),
    ("mom_10", "momentum", momentum(10), 5, 21),
    ("mom_42", "momentum", momentum(42), 5, 21),
    ("mom_189", "momentum", momentum(189), 5, 21),
    ("mom_378", "momentum", momentum(378), 5, 21),
    ("mom_63skip21", "momentum", momentum_skip(63, 21), 5, 21),
    ("mom_189skip21", "momentum", momentum_skip(189, 21), 5, 21),
    ("mom_378skip21", "momentum", momentum_skip(378, 21), 5, 21),
    # reversal grid
    ("rev_3", "reversal", reversal(3), 3, 21),
    ("rev_42", "reversal", reversal(42), 5, 21),
    ("rev_63", "reversal", reversal(63), 5, 21),
    # lowvol grid
    ("vol_10", "lowvol", realized_vol(10), 5, 21),
    ("vol_42", "lowvol", realized_vol(42), 5, 21),
    ("vol_189", "lowvol", realized_vol(189), 5, 21),
    ("vol_252", "lowvol", realized_vol(252), 5, 21),
    ("downvol_21", "lowvol", downside_vol(21), 5, 21),
    ("downvol_126", "lowvol", downside_vol(126), 5, 21),
    ("volofvol_42", "lowvol", vol_of_vol(42), 5, 21),
    ("volofvol_126", "lowvol", vol_of_vol(126), 5, 21),
    # lottery / skew / kurtosis grid
    ("maxret_10", "lottery", max_lottery(10), 5, 21),
    ("maxret_42", "lottery", max_lottery(42), 5, 21),
    ("maxret_63", "lottery", max_lottery(63), 5, 21),
    ("skew_21", "lottery", ret_skew(21), 5, 21),
    ("skew_252", "lottery", ret_skew(252), 5, 21),
    ("kurt_63", "lottery", ret_kurtosis(63), 5, 21),
    ("kurt_126", "lottery", ret_kurtosis(126), 5, 21),
    ("kurt_252", "lottery", ret_kurtosis(252), 5, 21),
    # liquidity / volume grid
    ("amihud_10", "liquidity", amihud_illiq(10), 5, 21),
    ("amihud_42", "liquidity", amihud_illiq(42), 5, 21),
    ("amihud_126", "liquidity", amihud_illiq(126), 5, 21),
    ("dollarvol_10", "liquidity", dollar_vol_trend(10), 5, 21),
    ("dollarvol_63", "liquidity", dollar_vol_trend(63), 5, 21),
    ("dollarvol_126", "liquidity", dollar_vol_trend(126), 5, 21),
    ("voltrend_10", "liquidity", volume_trend(10), 5, 21),
    ("voltrend_63", "liquidity", volume_trend(63), 5, 21),
    ("volvol_21", "liquidity", volume_vol(21), 5, 21),
    ("volvol_63", "liquidity", volume_vol(63), 5, 21),
    ("hlrange_5", "liquidity", hl_range(5), 5, 21),
    ("hlrange_10", "liquidity", hl_range(10), 5, 21),
    ("hlrange_63", "liquidity", hl_range(63), 5, 21),
    ("roll_21", "liquidity", roll_spread(21), 5, 21),
    ("roll_63", "liquidity", roll_spread(63), 5, 21),
    # trend grid
    ("ma_dist_10", "trend", ma_distance(10), 5, 21),
    ("ma_dist_20", "trend", ma_distance(20), 5, 21),
    ("ma_dist_100", "trend", ma_distance(100), 5, 21),
    ("high_63", "trend", high_proximity(63), 5, 21),
    ("high_126", "trend", high_proximity(126), 5, 21),
    ("low_63", "trend", low_proximity(63), 5, 21),
    ("low_252", "trend", low_proximity(252), 5, 21),
    ("trendr2_63", "trend", trend_r2(63), 5, 21),
    ("trendr2_252", "trend", trend_r2(252), 5, 21),
    # ortho grid
    ("longrev_504", "ortho", long_reversal(504), 5, 21),
    ("longrev_1008", "ortho", long_reversal(1008), 5, 21),
    ("overnight_rev_10", "ortho", overnight_rev(10), 5, 21),
    ("overnight_rev_63", "ortho", overnight_rev(63), 5, 21),
    ("intraday_rev_10", "ortho", intraday_rev(10), 5, 21),
    ("intraday_rev_63", "ortho", intraday_rev(63), 5, 21),
    ("resid_rev_3", "ortho", resid_reversal(3), 3, 21),
    ("resid_rev_10", "ortho", resid_reversal(10), 5, 21),
    ("resid_rev_21", "ortho", resid_reversal(21), 5, 21),
    ("accel_21", "ortho", acceleration(21), 5, 21),
    ("accel_126", "ortho", acceleration(126), 5, 21),
    ("pvdiv_10", "ortho", pv_divergence(10), 5, 21),
    ("pvdiv_63", "ortho", pv_divergence(63), 5, 21),
    ("coskew_63", "ortho", coskewness(63), 5, 21),
    ("coskew_252", "ortho", coskewness(252), 5, 21),
    # --- T+1 特质跳空(小红书线索;短 horizon fwd=1 贴合 T+1 微观结构)---
    ("t1gap_resid_1", "t1", t1_gap_resid(1), 1, 5),
    ("t1gap_resid_3", "t1", t1_gap_resid(3), 1, 5),
    ("t1gap_resid_5", "t1", t1_gap_resid(5), 1, 5),
    ("t1intra_resid_1", "t1", t1_intraday_resid(1), 1, 5),
    ("t1intra_resid_5", "t1", t1_intraday_resid(5), 1, 5),
]

# 展开的市场(A股是散户驱动、价量因子原生场;US 大盘作上界读)。cn.stock 需 fornax jqdata 面板。
_MARKETS: tuple[str, ...] = ("us.stock", "cn.stock")

REGISTRY: list[FactorDef] = [
    FactorDef(fid, market, family, compute, fwd=fwd, holding=holding)
    for market in _MARKETS
    for (fid, family, compute, fwd, holding) in _SPECS
]
