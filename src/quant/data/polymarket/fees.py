"""feeType(vendor 费率表 id,Gamma market payload 自带)→ 单边 taker bps。

费率是数据不是代码:2026 年内已两改,全部进 polymarket_binary.yaml 的
fees.category_taker_bps 表;未知 id 落到 fees.taker_bps 缺省档。"""

from __future__ import annotations

from quant.config import market_config


def taker_fee_bps(fee_type: str | None) -> float:
    fees = market_config("polymarket.binary").get("fees", {})
    table: dict[str, float] = fees.get("category_taker_bps") or {}
    if fee_type and fee_type in table:
        return float(table[fee_type])
    return float(fees.get("taker_bps", 100.0))
