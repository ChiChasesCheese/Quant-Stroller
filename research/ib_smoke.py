"""qs-lve.19 IB 集成冒烟:真 gateway → 真合约 → 真账户。只读,不下任何单。

用法:scripts/ib_gateway.sh up paper && uv run python research/ib_smoke.py
"""

from __future__ import annotations

import asyncio
import os
import sys


async def main() -> int:
    from quant.execution.ib_node import build_ib_node_config, connect_ib_provider, ib_client_id

    want = frozenset({"SPY.ARCA", "AAPL.NASDAQ", "EUR/USD.IDEALPRO"})
    acct = os.getenv("IB_ACCOUNT_ID") or None
    cfg = build_ib_node_config(account_id=acct)
    print(f"client key : {ib_client_id()}")
    print(f"account_id : {acct or '(未设置 — 将由 gateway 发现)'}")
    print(f"port       : {cfg.data_clients[ib_client_id()].ibg_port}")

    client, provider = await connect_ib_provider(load_ids=want)
    try:
        got = provider.list_all()
        print(f"instruments: {len(got)}/{len(want)}")
        for i in sorted(got, key=lambda x: str(x.id)):
            print(
                f"  {i.id!s:22s} tick={i.price_increment} lot={i.size_increment} {i.quote_currency}"
            )
        return 0 if len(got) == len(want) else 1
    finally:
        await client._disconnect()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
