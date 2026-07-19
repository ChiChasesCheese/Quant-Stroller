"""FINRA 空头双轨数据线 — 半月频 short interest(存量)+ 日度 Reg SHO short volume(流量)。

轨 A(存量):``consolidatedShortInterest``(FINRA Query API,交易所挂牌 + OTC 全覆盖,
半月频,settlementDate ~T+8 个工作日后才发布 — PIT 对齐必须用发布日,见
:func:`~quant.data.shortdata.finra.normalize_short_interest`)。
轨 B(流量):Reg SHO 日度 CNMS short volume 文本(保留窗有限,须前向归档)。

License(FINRA 数据使用条款):内部研究可用,**禁止再分发** — 归档目录保持 gitignored。
"""

from quant.data.shortdata import finra, panels

__all__ = ["finra", "panels"]
