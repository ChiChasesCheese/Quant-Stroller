"""PIT 对齐与研究面板(轨 A ΔSI / days-to-cover,轨 B short-volume-ratio)。

面板约定:index 是交易日(naive date),"日期 d 上有值" = **d 收盘前已公开可知**。
半月频 short interest 在发布日 16:00 ET 公示 → 值从发布日(含)起可见;发布日前可见
即违规(:func:`pit_align` 的硬性语义,有测试钉死)。信号到成交的再一次滞后由回测
引擎负责(VectorEngine 内部 ``signal.shift(1)``)。
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def pit_align(
    events: pd.DataFrame,
    index: pd.DatetimeIndex,
    *,
    value_col: str,
    date_col: str = "publication_date",
    symbol_col: str = "symbol",
) -> pd.DataFrame:
    """事件表 -> (index x symbol) 面板:每个值从 ``date_col`` 后首个 index 日(含当日)起
    可见并 ffill,直到同 symbol 的下一次发布覆盖。发布日前一律 NaN(no lookahead)。"""
    idx = pd.DatetimeIndex(index).sort_values()
    wide = events.pivot_table(
        index=date_col, columns=symbol_col, values=value_col, aggfunc="last"
    ).sort_index()
    # 每个发布日 -> 首个 >= 它的 index 槽位;落在最后一个 index 日之后的发布丢弃
    pos = idx.searchsorted(wide.index.to_numpy(), side="left")
    keep = pos < len(idx)
    out = pd.DataFrame(np.nan, index=idx, columns=wide.columns)
    # 同一槽位多次发布(index 稀疏时)取最后一次 —— 按顺序赋值天然实现
    for p, (_, row) in zip(pos[keep], wide.loc[keep].iterrows(), strict=True):
        out.iloc[p] = row.combine_first(out.iloc[p])
    return out.ffill()


def short_volume_ratio_panel(short_volume: pd.DataFrame) -> pd.DataFrame:
    """Reg SHO 长表 -> (date x symbol) 的 short-volume-ratio 面板(流量占比,0~1)。

    注意:日度 short volume 是**流量**(当日空头卖出成交量),≠ 存量 short interest;
    且含做市商卖空,水平值机械性偏高(~40-50%),横截面用相对值/z-score 而非绝对水平。
    """
    sv = short_volume.pivot_table(index="date", columns="symbol", values="short_volume")
    tv = short_volume.pivot_table(index="date", columns="symbol", values="total_volume")
    return (sv / tv).where(tv > 0)
