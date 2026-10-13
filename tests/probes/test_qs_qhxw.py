"""执行闸的整本书引擎不收 A 股每单 5 元最低佣金(qs-qhxw,podS / qs-2ytu.9 的第一步)。

`config/markets/cn_stock.yaml` 写着 ``fees.min_fee: 5``(每单最低佣金 5 元),
`quant.core.cost_model.cost_profile("cn.stock")` 也把它盖到了每个场景上
(``CostScenario.min_fee`` / ``effective_fee_bps(notional)``)。但 **两个引擎都不收它**:

* VectorEngine(研究闸)只吃一个比例 bps —— 它不知道资金量,也就不知道单票金额,
  只能靠调用方手动 ``resolve_fee_bps(..., notional=<单票预算>)`` 把地板摊成一个常数;
  ``run_experiment(market="cn.stock", cost_scenario=...)`` 默认 **不传 notional**,
  所以凡是没手动摊地板的宽书,研究闸收的就是纯比例费。这是「不知道资金量」的结构限制,不是本探针的主张。
* `quant.backtest.book_engine.BookNautilusEngine`(执行闸 ``book_e2e`` 的那一侧)**知道**资金量、
  知道每一笔真实成交的金额、知道 ``market="cn.stock"`` —— 却在 ``reconstruct_book_equity`` 与
  ``on_order_filled`` 里只按 ``commission_bps`` 比例扣费。一笔 1,000 元的成交按 2.5 bps 只扣
  0.25 元,券商实收 5 元。podI2(qs-2ytu.1)实测 99.6% 的成交都在地板以下(中位 686 元),
  这部分残差 ≈ 88 bps/年 NAV —— 执行闸本该看见它,结果是 pod 脚本事后逐笔补算的。

**主张**:``BookNautilusEngine.run(..., market="cn.stock")`` 对每一笔成交至少扣
``market_min_fee("cn.stock")`` 元。

(原为 xfail strict;podAA / qs-2ytu.10 的 PR 修好 —— ``BookNautilusEngine`` 现在按
``fill_commission`` 对每个订单收 ``max(min_fee, rate x notional)``,``on_order_filled`` 与
``reconstruct_book_equity`` 共用同一条规则 —— 现转为永久回归守卫。)

**阳性对照**:同一套测量(价格走平、只有一笔建仓成交、看现金/净值少了多少)在比例费足够高
(100 bps → 1,000 元成交扣 10 元 ≥ 5 元)时必须读出 ≥ 5 元 —— 证明这个测量真能读到佣金,
红灯不是测量本身读不出东西。
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.backtest.book_engine import BookNautilusEngine
from quant.core.cost_model import market_min_fee

_CODE = "600000.XSHG"
_PX = 10.0  # 一手 100 股 = 1,000 元 —— 远低于 5 元地板的 2.5bps 盈亏平衡点 20,000 元


def _flat_bars(n: int = 10) -> dict[str, pd.DataFrame]:
    idx = pd.date_range("2024-01-02", periods=n, freq="B", tz="UTC")
    px = np.full(n, _PX)
    return {
        _CODE: pd.DataFrame(
            {
                "ts": idx,
                "open": px,
                "high": px + 1e-3,
                "low": px - 1e-3,
                "close": px,
                "volume": 1e7,
            }
        )
    }


def _commission_paid(commission_bps: float | None) -> tuple[float, float]:
    """(建仓那一笔成交的金额, 净值因它少掉的钱)。价格全程走平,净值的减少只能是佣金。"""
    bars = _flat_bars()
    idx = pd.DatetimeIndex(bars[_CODE]["ts"]).tz_localize(None)
    starting = 100_000.0
    # 1% 仓位 = 1,000 元 = 恰好一手
    w = pd.DataFrame({_CODE: [0.01] * len(idx)}, index=idx)
    res = BookNautilusEngine(starting_balance=starting, commission_bps=commission_bps).run(
        w, bars, market="cn.stock"
    )
    assert len(res.fills) == 1, "探针前提:只有一笔建仓成交"
    notional = float((res.fills["qty"].abs() * res.fills["px"]).sum())
    return notional, starting - float(res.equity.iloc[-1])


def test_book_engine_charges_cn_min_fee_per_fill() -> None:
    notional, paid = _commission_paid(None)  # None -> market yaml fee (2.5 bps)
    assert notional == pytest.approx(1_000.0, rel=0.01)
    assert paid >= market_min_fee("cn.stock") - 1e-6


def test_commission_measurement_reads_a_fee_positive_control() -> None:
    notional, paid = _commission_paid(100.0)  # 100 bps on 1,000 CNY = 10 CNY >= 5 CNY
    assert notional == pytest.approx(1_000.0, rel=0.01)
    assert paid == pytest.approx(notional * 100.0 / 1e4, rel=0.01)
    assert paid >= market_min_fee("cn.stock")
    assert market_min_fee("cn.stock") == 5.0  # the floor the claim is about really is in the yaml
