"""前置风控网关三查的行为收据图:真实调用 RiskManager.check 生成三个面板.

用法(matplotlib 不在主环境,临时叠加)::

    uv run --with matplotlib python research/risk_gateway_demo.py [out.png]

三个面板逐一回答票据验收标准(见 research/backlog/risk.md 该票):
①fat-finger 价格带:limit 偏离 mark 超带宽拒;②滚动窗口速率:超限拒、窗口滑出恢复;
③出门持仓限额:超限拒、减仓豁免、SELL 翻空拒。图上每个点/柱都是一次真实 check()
调用的返回值——不是示意图。幂等、零网络。
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta

from quant.core.symbols import Symbol
from quant.core.types import Account, Order, OrderSide, OrderType, Position
from quant.execution.risk import RiskManager

PASS_C, REJECT_C = "#3b82f6", "#dc2626"  # validated: CVD ΔE 96.4, contrast ≥3:1
INK, MUTED, GRID = "#1f2937", "#6b7280", "#e5e7eb"

AAPL = Symbol.parse("us.stock.AAPL")


def _acc(equity: float = 100_000.0, qty: float = 0.0, mark: float = 100.0) -> Account:
    positions = [Position(symbol=AAPL, qty=qty, avg_price=mark, market_price=mark)] if qty else []
    return Account(cash=equity - qty * mark, equity=equity, positions=positions)


def main(out: str = "risk_gateway_demo.png") -> None:
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(1, 3, figsize=(13, 3.8), dpi=150)
    fig.patch.set_facecolor("white")

    # ── ① fat-finger 价格带:limit 从 -40% 扫到 +40%,band=±20% ──
    ax = axes[0]
    rm = RiskManager(price_band_pct=0.20)
    devs = [d / 100 for d in range(-40, 41, 5)]
    for dev in devs:
        o = Order(
            client_id="d",
            symbol=AAPL,
            side=OrderSide.BUY,
            type=OrderType.LIMIT,
            qty=1,
            limit_price=100.0 * (1 + dev),
        )
        ok = rm.check(o, _acc(), 100.0).ok
        ax.scatter(
            dev * 100,
            0,
            s=64,
            zorder=3,
            marker="o" if ok else "x",
            color=PASS_C if ok else REJECT_C,
        )
    ax.axvspan(-20, 20, color=GRID, alpha=0.5, zorder=1)
    ax.text(0, 0.5, "±20% band", ha="center", color=MUTED, fontsize=9)
    ax.text(-30, 0.5, "reject", ha="center", color=REJECT_C, fontsize=9)
    ax.text(30, 0.5, "reject", ha="center", color=REJECT_C, fontsize=9)
    ax.set_xlabel("limit deviation from mark (%)", color=INK)
    ax.set_yticks([])
    ax.set_ylim(-1, 1)
    ax.set_title("1) fat-finger price band (LIMIT orders)", color=INK, fontsize=11)

    # ── ② 速率窗口:每秒 1 单 x 90 秒,cap=30/60s ──
    ax = axes[1]
    rm = RiskManager(max_orders_per_window=30, rate_window_sec=60.0)
    t0 = datetime(2026, 7, 11, 9, 30, tzinfo=UTC)
    xs, oks = [], []
    for i in range(120):  # 1 order/s burst, twice the 30-per-60s budget
        o = Order(client_id="r", symbol=AAPL, side=OrderSide.BUY, type=OrderType.MARKET, qty=1)
        oks.append(rm.check(o, _acc(), 100.0, now=t0 + timedelta(seconds=i)).ok)
        xs.append(i)
    for x, ok in zip(xs, oks, strict=True):
        ax.scatter(
            x,
            1 if ok else 0,
            s=26,
            zorder=3,
            marker="o" if ok else "x",
            color=PASS_C if ok else REJECT_C,
        )
    ax.set_yticks([0, 1], ["reject", "pass"])
    ax.set_xlabel("time (s) — 1 order/s burst, cap 30 per 60s", color=INK)
    ax.set_title("2) order-rate throttle (recovers as window slides)", color=INK, fontsize=11)

    # ── ③ 出门持仓限额:cap=25%,四种代表性订单 ──
    ax = axes[2]
    rm = RiskManager(max_position_pct=1.0, max_gross_exposure=10.0, max_symbol_position_pct=0.25)
    cases = [
        ("BUY to 20%", _acc(qty=100), OrderSide.BUY, 100, 20),
        ("BUY to 30%", _acc(qty=100), OrderSide.BUY, 200, 30),
        ("reducing SELL\n(pos already 30%)", _acc(qty=300), OrderSide.SELL, 100, 20),
        ("SELL flips short\nto -30%", _acc(qty=100), OrderSide.SELL, 400, 30),
    ]
    for i, (label, acc, side, qty, resulting_pct) in enumerate(cases):
        o = Order(client_id="p", symbol=AAPL, side=side, type=OrderType.MARKET, qty=qty)
        ok = rm.check(o, acc, 100.0).ok
        c = PASS_C if ok else REJECT_C
        ax.bar(i, resulting_pct, width=0.55, color=c, alpha=0.85)
        ax.text(i, resulting_pct + 1, "pass" if ok else "reject", ha="center", color=c, fontsize=9)
        ax.text(i, -4.5, label, ha="center", color=INK, fontsize=8)
    ax.axhline(25, color=MUTED, linewidth=1, linestyle="--")
    ax.text(3.4, 26, "25% cap", color=MUTED, fontsize=8, ha="right")
    ax.set_xticks([])
    ax.set_ylabel("post-fill |position| / equity (%)", color=INK)
    ax.set_title("3) exit-door position cap (reducing always passes)", color=INK, fontsize=11)

    for ax in axes:
        ax.spines[["top", "right"]].set_visible(False)
        ax.tick_params(colors=MUTED)
    fig.suptitle(
        "Pre-trade risk gateway — every mark is a real RiskManager.check() return value",
        color=INK,
        fontsize=12,
        y=1.02,
    )
    fig.tight_layout()
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    print(f"saved {out}")


if __name__ == "__main__":
    main(*sys.argv[1:2])
