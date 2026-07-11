"""每单最低费用(min_fee)对有效成本 bps 的影响 —— 行为收据.

用法::

    uv run python research/min_fee_cost_e2e.py            # 打印数值表
    uv run --with matplotlib python research/min_fee_cost_e2e.py out.png   # 出图

回答票据验收:单笔 notional 越小,`min_fee` 折算的有效成本 bps 越高(取 max);大额单
min_fee 不起作用,退回比例费。数字全部来自真实 `cost_profile(market).scenario(...)
.effective_total_bps(notional)` 调用与 `market_min_fee`,不是示意。幂等、零网络。

微盘 propshop(<$0.5M)的核心结论:A股 5 元/单最低佣金在千元级单票 = ~50bps/边,
把 conservative 档标称的比例成本翻几倍——系统性低估微盘换仓成本这一项就此显式化。
"""

from __future__ import annotations

import sys

from quant.core.cost_model import cost_profile, default_cost_scenario, market_min_fee

# 单笔 notional 扫描点(quote currency):从微盘千元级到大单百万级
NOTIONALS = [500, 1_000, 2_000, 5_000, 10_000, 50_000, 100_000, 1_000_000]
MARKETS = ["cn.stock", "us.stock"]

# dataviz palette (validated categorical pair + text/grid tokens)
EFF_C, PROP_C = "#dc2626", "#3b82f6"
INK_C, MUTED_C, GRID_C = "#1f2937", "#6b7280", "#e5e7eb"


def rows() -> list[tuple[str, str, float, float, float, float]]:
    """(market, scenario, notional, proportional_bps, effective_bps, floor_bps)."""
    out: list[tuple[str, str, float, float, float, float]] = []
    for market in MARKETS:
        prof = cost_profile(market)
        scen_name = default_cost_scenario(market)
        scen = prof.scenario(scen_name)
        for notional in NOTIONALS:
            prop = scen.total_bps  # 不含 floor 的比例全成本
            eff = scen.effective_total_bps(float(notional))  # 含 floor
            floor = eff - prop  # floor 额外加的 bps(0 表示 floor 不咬)
            out.append((market, scen_name, float(notional), prop, eff, floor))
    return out


def main(out: str | None = None) -> None:
    data = rows()
    for market in MARKETS:
        mf = market_min_fee(market)
        print(f"\n{market}  (min_fee={mf}, scenario={default_cost_scenario(market)})")
        print(f"  {'notional':>10} {'proportional':>13} {'effective':>10} {'floor+':>8}")
        for m, _s, n, prop, eff, floor in data:
            if m != market:
                continue
            print(f"  {n:>10,.0f} {prop:>12.2f}b {eff:>9.2f}b {floor:>7.2f}b")

    if out is None:
        return

    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2), dpi=150, sharey=True)
    fig.patch.set_facecolor("white")
    for ax, market in zip(axes, MARKETS, strict=True):
        rs = [r for r in data if r[0] == market]
        xs = [r[2] for r in rs]
        prop = [r[3] for r in rs]
        eff = [r[4] for r in rs]
        ax.plot(xs, eff, "-o", color=EFF_C, lw=2, ms=6, label="effective (floored)", zorder=3)
        ax.plot(xs, prop, "--", color=PROP_C, lw=2, label="proportional only", zorder=2)
        ax.axvspan(500, 5_000, color=GRID_C, alpha=0.5, zorder=1)
        ax.text(
            1_500,
            (ax.get_ylim()[1] or 40) * 0.5,
            "microcap\nsub-5k ticket",
            ha="center",
            color=MUTED_C,
            fontsize=8,
        )
        ax.set_xscale("log")
        ax.set_yscale("log")
        ax.set_xlabel("single-order notional (quote ccy)", color=INK_C)
        ax.set_title(f"{market}  (min_fee={market_min_fee(market):g})", color=INK_C, fontsize=11)
        ax.legend(frameon=False, fontsize=9)
        ax.spines[["top", "right"]].set_visible(False)
        ax.tick_params(colors=MUTED_C)
    axes[0].set_ylabel("one-way effective cost (bps)", color=INK_C)
    fig.suptitle(
        "Per-order minimum fee lifts microcap small-ticket cost — real cost_profile.effective_total_bps() calls",
        color=INK_C,
        fontsize=12,
        y=1.02,
    )
    fig.tight_layout()
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    print(f"\nsaved {out}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
