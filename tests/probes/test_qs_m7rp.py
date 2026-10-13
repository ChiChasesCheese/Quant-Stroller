"""执行闸的整本书引擎每根 bar 只放行 100 笔订单,其余被 Nautilus 静默拒单(qs-m7rp,podAA 发现)。

`quant.backtest.book_engine.BookNautilusEngine` 用 Nautilus 默认的 ``RiskEngine`` 配置
(``BacktestEngineConfig`` 未传 ``risk_engine``),其 ``max_order_submit_rate`` 默认
``100/00:00:01``。一本书在某个再平衡日的**全部**订单都在同一根 bar 的时间戳上提交,于是第 101 笔
起一律 ``Exceeded MAX_ORDER_SUBMIT_RATE`` 被拒,只在 ``skipped`` 里记一行 ``reason="denied"``。

实测(fornax,podAA / qs-2ytu.10):cheap500(500 名、CNY 3.6M)在 2022-04..2026-07 OOS 窗内
B0 被拒 28,389 单、成交 38,529 单 —— 引擎测的是一本「表达不了自己目标」的书。所有宽于 100 名的
``book_e2e`` 结论(podI2 #729、podS #732、podAA #745)都受影响。

**主张**:一本 300 名等权、价格走平的 cn.stock 书在同一根 bar 上建仓,300 名都成交、无一被拒。

**阳性对照**:同一套测量在 50 名(低于 100 的速率上限)时读出 50 名全部成交 —— 证明「数成交名数」
这件事本身读得准,红灯不是测量读不出东西。
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.backtest.book_engine import BookNautilusEngine


def _deploy(n_names: int) -> tuple[int, int]:
    """(成交的名数, 被 denied 的单数):n_names 只股票同一根 bar 等权建仓。"""
    idx = pd.date_range("2024-01-02", periods=5, freq="B", tz="UTC")
    px = np.full(len(idx), 10.0)
    bars = {
        f"{600000 + k}.XSHG": pd.DataFrame(
            {"ts": idx, "open": px, "high": px, "low": px, "close": px, "volume": 1e8}
        )
        for k in range(n_names)
    }
    w = pd.DataFrame(1.0 / n_names, index=idx.tz_localize(None), columns=list(bars))
    res = BookNautilusEngine(
        starting_balance=n_names * 10_000.0, commission_bps=0.0, min_fee=0.0
    ).run(w, bars, market="cn.stock")
    denied = int((res.skipped["reason"] == "denied").sum()) if len(res.skipped) else 0
    return int(res.fills["code"].nunique()), denied


@pytest.mark.xfail(
    strict=True,
    reason="qs-m7rp: BookNautilusEngine runs Nautilus's default RiskEngine "
    "(max_order_submit_rate 100/s), so orders past the 100th on one bar are denied",
)
def test_book_engine_trades_every_name_of_a_wide_book_on_one_bar() -> None:
    filled, denied = _deploy(300)
    assert denied == 0
    assert filled == 300


def test_deployment_count_reads_a_narrow_book_positive_control() -> None:
    filled, denied = _deploy(50)
    assert denied == 0
    assert filled == 50
