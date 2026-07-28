"""IBKR paper 真实执行环冒烟:Nautilus TradingNode 连 DUR308300,90 秒后停。

跨过的那一步是「能取数」→「能下单」。本脚本**不下单**,但它证明执行侧真的接上了:
数据客户端与执行客户端都 Connected,且 Nautilus **自己**把账户对了出来
(``is_reported=True`` —— 是 IB 报的,不是我们填的)。

2026-07-28 实测::

    InteractiveBrokersClient: Connected to Interactive Brokers (v187), client id 1
    DataClient-INTERACTIVE_BROKERS: Connected
    ExecClient-INTERACTIVE_BROKERS: Connected
    AccountState(INTERACTIVE_BROKERS-DUR308300, MARGIN, 250,000.00 USD free)
    accounts=1 · instruments cached: 1

前置:``scripts/ib_gateway.sh up paper``(IBKR 一个用户名只允许一个会话)。
``orders_enabled=True`` 开的是**能力**;真下单要一个 Nautilus Strategy,那是下一步。
"""

import os
import threading
import time

from nautilus_trader.adapters.interactive_brokers.common import IB
from nautilus_trader.adapters.interactive_brokers.factories import (
    InteractiveBrokersLiveDataClientFactory,
    InteractiveBrokersLiveExecClientFactory,
)
from nautilus_trader.live.node import TradingNode

from quant.execution.ib_node import build_ib_node_config

cfg = build_ib_node_config(
    account_id=os.getenv("IB_ACCOUNT_ID"), orders_enabled=True, load_ids=frozenset({"SPY.ARCA"})
)
node = TradingNode(config=cfg)
node.add_data_client_factory(IB, InteractiveBrokersLiveDataClientFactory)
node.add_exec_client_factory(IB, InteractiveBrokersLiveExecClientFactory)
node.build()


def stop_later():
    time.sleep(90)
    node.stop()


threading.Thread(target=stop_later, daemon=True).start()
try:
    node.run()
finally:
    cache = node.kernel.cache
    accts = cache.accounts()
    print(f"\nRESULT accounts={len(accts)}")
    for a in accts:
        print(f"  {a.id}  balances={[str(b) for b in a.balances_total().values()][:3]}")
    print(f"  instruments cached: {len(cache.instrument_ids())}")
    node.dispose()
