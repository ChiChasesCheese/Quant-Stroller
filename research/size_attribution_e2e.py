"""Size 归因体检(防自欺)—— 一个微盘 sleeve 的超额里,有多少其实是 size 因子?

F1 暴露扩充(PR #202)把 `size` 接进了风险模型的设计矩阵。本收据用它回答一个**防自欺**问题:
一个「买最小市值那一头」的 sleeve 赚的钱,到底是**选股技能**(specific)还是**收割 size 溢价**
(factor)?若 `size` 因子占 PnL 大头 → 定性坐实「AQR 式 size 溢价收割」,衰减监控对象应是
**size 溢价本身**而非选股 alpha(与 2026-07-04「regime 依赖方向性微盘多头」窗口诊断互补)。

方法(纯复用已测原语,零新 src API):
1. `style_exposures(size=True, shares_outstanding=, market_intercept=True)` 建含 size 的风险模型 B;
2. `FactorModel.fit(returns, B)` 估因子收益;
3. 构造**微盘 sleeve**:每月在当日有效成员里取市值最小的一档(默认底 decile),等权做多、月度调仓
   (严格因果:t 日成分/权重只用 t 日可见的市值,earn t+1 收益);
4. `attribute_pnl(weights, returns, model)` 把 sleeve 的已实现 PnL 拆成 factor / specific,
   报告 **size 因子占总 PnL 的份额**。

**数据边界(诚实,两条都硬)**:
1. **US analog 的 sleeve 选股有幸存者偏差**:sleeve 按市值(= price * shares)排序,而 shares 静态表
   来自 Yahoo(今天)——已退市/被并购/破产的老票 Yahoo 多已清除。实测 shares 覆盖 **survivors ≈97%
   vs leavers ≈33%**(`_survivorship_coverage`):~⅔ 离开指数的名字(尤其死掉的)选不进 sleeve,水平
   数(总/ specific PnL)被**向上偏**。价格/universe 一侧是干净的(`sp500_close_panel` PIT/幸存者无偏、
   EODHD 有退市价史、逐日 PIT 遮罩)——偏差**只从 sleeve 选股这一环进**(需 shares 而死票没 shares)。
2. **SP500 底档是小/中盘,非真微盘**(最小成员仍 ~$3-10B)——size 暴露真实可测,但 size 溢价的
   符号/量级是 universe*era 特定的。
   ⇒ 本 US analog 的用途是**证明体检方法端到端成立**(harness 正确、可复用),其**水平/归因数字仅作
   方法演示,不作 size 溢价的干净结论**。真身 = **CN zz1000 微盘 sleeve**(A股微盘是本 propshop 主力
   book),其数据 jqdata `cn_panel` 在 fornax 且**有幸存者无偏 PIT 市值**(`.valuation('market_cap')`),
   是干净结论的正确出处。`size_attribution(...)` 核心 market-agnostic——喂 `cn_panel` 的
   `(close, market_cap)` 即得 zz1000 版(fornax follow-up)。

用法::

    uv run python research/size_attribution_e2e.py                        # 美股 analog 数值
    uv run python research/size_attribution_e2e.py --start 2012-01-01 --decile 0.2
    uv run --with matplotlib python research/size_attribution_e2e.py --out sa.png   # + 出图
    # 真身(须在 fornax 上跑,jqdata 幸存者无偏 PIT 市值):
    scripts/fornax 'uv run python research/size_attribution_e2e.py --cn zz1000'
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from datetime import datetime

import pandas as pd

from quant.risk.attribution import attribute_pnl
from quant.risk.exposures import style_exposures
from quant.risk.factor_model import FactorModel


@dataclass(frozen=True)
class SizeAttributionResult:
    """一次 size 归因体检的结论(market-agnostic)。"""

    total: float  # sleeve 累计已实现 PnL
    factor: float  # 因子部分累计
    specific: float  # 特异(选股)部分累计
    size_pnl: float  # size 因子单列累计
    size_share: float  # size_pnl / total —— 核心防自欺指标
    factor_share: float  # factor / total
    by_factor: pd.Series  # 每因子累计 PnL
    n_rebalances: int
    n_names_held_median: float
    attribution: object  # 原始 PnlAttribution(留作画图/深挖)


def micro_cap_sleeve(
    close: pd.DataFrame,
    shares: pd.Series,
    *,
    decile: float = 0.1,
    rebalance: str = "ME",
) -> pd.DataFrame:
    """构造微盘 sleeve 权重面板:每个调仓日取当日有效成员中市值最小的一档,等权做多。

    严格因果:调仓日 ``t`` 的成分和权重只用 ``t`` 日可见的市值(``close_t * shares``),权重前向
    填充到下一个调仓日之间。返回 ``(dates x names)`` 权重面板(未持有为 0),每个调仓日权重和 = 1。

    Args:
        close: ``(dates x names)`` 复权收盘(PIT-masked,非成员 NaN)。
        shares: 每名静态流通股数(index = ``close`` 列;缺失名不参与)。
        decile: 取市值最小的这个分位(0.1 = 底 10%)。
        rebalance: pandas resample 频率标签(``"ME"`` = 月末)。
    """
    mcap = close.mul(shares.reindex(close.columns), axis=1)  # NaN where close NaN or shares missing
    weights = pd.DataFrame(0.0, index=close.index, columns=close.columns)
    rebal_dates = mcap.resample(rebalance).last().index
    for rt in rebal_dates:
        as_of = mcap.index[mcap.index <= rt]
        if len(as_of) == 0:
            continue
        row = mcap.loc[as_of[-1]].dropna()
        if len(row) < 10:  # 太窄的横截面不构 sleeve
            continue
        cutoff = row.quantile(decile)
        picks = row[row <= cutoff].index
        if len(picks) == 0:
            continue
        weights.loc[as_of[-1] :, :] = 0.0  # 新调仓日起清旧仓
        weights.loc[as_of[-1] :, picks] = 1.0 / len(picks)
    return weights


def size_attribution(
    close: pd.DataFrame,
    shares: pd.Series,
    *,
    volume: pd.DataFrame | None = None,
    sector_map: dict[str, str] | None = None,
    decile: float = 0.1,
    rebalance: str = "ME",
) -> SizeAttributionResult:
    """微盘 sleeve 的 size 归因体检(market-agnostic 核心)。

    喂美股 `sp500_close_panel` 或 CN `cn_panel` 的 ``(close, shares)`` 都行——per-market 脏活留在
    面板构造器里,本函数只跑 F1 风险模型 + F3 归因。"""
    returns = close.pct_change(fill_method=None)
    exposures = style_exposures(
        close,
        volume=volume,
        market_intercept=True,
        size=True,
        shares_outstanding=shares,
        sector=sector_map is not None,
        sector_map=sector_map,
    )
    model = FactorModel.fit(returns, exposures)
    weights = micro_cap_sleeve(close, shares, decile=decile, rebalance=rebalance)
    attr = attribute_pnl(weights, returns, model)
    summary = attr.summary()
    total = float(summary["total"])
    by_factor = summary["by_factor"]
    assert isinstance(by_factor, pd.Series)
    size_pnl = float(by_factor.get("size", 0.0))
    n_held = (weights > 0).sum(axis=1)
    return SizeAttributionResult(
        total=total,
        factor=float(summary["factor"]),
        specific=float(summary["specific"]),
        size_pnl=size_pnl,
        size_share=(size_pnl / total) if total != 0 else float("nan"),
        factor_share=float(summary["factor_share"]),
        by_factor=by_factor,
        n_rebalances=int((weights.diff().abs().sum(axis=1) > 0).sum()),
        n_names_held_median=float(n_held[n_held > 0].median()),
        attribution=attr,
    )


def _us_panels(start: str, end: str, *, limit: int | None = None):
    """美股 analog 数据:SP500 PIT close(EODHD 全复权,cache-first)+ 真实 shares/GICS。"""
    from quant.config import PROJECT_ROOT
    from quant.core.symbols import Symbol
    from quant.data.ingest import load_bars
    from quant.data.sources.eodhd_eod_src import EODHDEODSource
    from quant.data.storage.csv_store import CsvBarStore
    from quant.data.universe import SP500Universe, _yahoo_code

    uni = SP500Universe()
    s = pd.Timestamp(start, tz="UTC")
    e = pd.Timestamp(end, tz="UTC")
    tickers = uni.tickers_in_range(s, e)
    if limit is not None:
        tickers = tickers[:limit]
    source = EODHDEODSource(adjusted=True)
    store = CsvBarStore()
    closes: dict[str, pd.Series] = {}
    vols: dict[str, pd.Series] = {}
    for i, t in enumerate(tickers, 1):
        df = load_bars(
            Symbol(market="us", kind="stock", code=_yahoo_code(t)), s, e, source=source, store=store
        )
        if df.empty:
            continue
        df = df.set_index("ts")
        closes[t] = df["close"]
        vols[t] = df["volume"]
        if i % 200 == 0:
            print(f"  … {i}/{len(tickers)} loaded", file=sys.stderr)
    close = pd.concat(closes, axis=1).sort_index()
    volume = pd.concat(vols, axis=1).sort_index()
    members = uni.membership_matrix(close.index).reindex(columns=close.columns, fill_value=False)
    close = close.where(members)
    volume = volume.where(members)

    ref = pd.read_csv(
        PROJECT_ROOT / "market_data" / "reference" / "us_static_shares_gics.csv"
    ).set_index("ticker")
    shares = ref["shares_outstanding"].reindex(close.columns).astype(float)
    sector_map = {
        str(t): str(ref.loc[t, "sector"])
        for t in close.columns
        if t in ref.index and isinstance(ref.loc[t, "sector"], str)
    }
    return close, volume, shares, sector_map


def _survivorship_coverage(
    start: str, end: str, shares: pd.Series
) -> tuple[int, float, int, float]:
    """量化 sleeve 选股的幸存者偏差:仍在册(survivors) vs 已离开指数(leavers)的 shares 覆盖率。

    sleeve 按市值(= price * shares)排序选股,而 shares 静态表来自 Yahoo(今天)——已退市/被并购
    /破产的老票 Yahoo 多已清除,故 leavers 的 shares 覆盖远低于 survivors。覆盖缺口 = sleeve 系统性
    排除了死掉的名字(选不到 loser)= 向上偏。返回 ``(n_stay, cov_stay, n_leave, cov_leave)``。"""
    from quant.data.universe import SP500Universe

    uni = SP500Universe()
    e = pd.Timestamp(end, tz="UTC")
    tickers = uni.tickers_in_range(pd.Timestamp(start, tz="UTC"), e)
    df = uni._df
    stay, leave = [], []
    for t in tickers:
        rows = df[df.ticker == t]
        left = rows["end_date"].notna().all() and (rows["end_date"].max() < e)
        (leave if left else stay).append(t)
    has = {t: (t in shares.index and pd.notna(shares.get(t))) for t in tickers}
    cov = lambda names: (sum(has[t] for t in names) / len(names)) if names else 0.0  # noqa: E731
    return len(stay), cov(stay), len(leave), cov(leave)


def _print_core(res: SizeAttributionResult, decile: float) -> None:
    """The market-agnostic body of the report (sleeve size + PnL decomposition)."""
    print(f"  sleeve                 : 底 {decile:.0%} 市值等权做多,月度调仓")
    print(
        f"  names held (median)    : {res.n_names_held_median:.0f}   rebalances: {res.n_rebalances}"
    )
    print(f"  sleeve 累计 PnL(total): {res.total * 100:+7.2f}%")
    print(
        f"  ├─ factor 部分         : {res.factor * 100:+7.2f}%   (factor_share {res.factor_share:+.2%})"
    )
    print(
        f"  │   └─ 其中 size 单列   : {res.size_pnl * 100:+7.2f}%   ★ size_share {res.size_share:+.2%}"
    )
    print(f"  └─ specific(选股)部分 : {res.specific * 100:+7.2f}%")
    print("  各因子累计 PnL(降序 |贡献|):")
    for name, val in res.by_factor.reindex(
        res.by_factor.abs().sort_values(ascending=False).index
    ).items():
        print(f"      {name!s:16s} {val * 100:+7.2f}%")


def run_us(start: str, end: str, *, decile: float, limit: int | None, out: str | None) -> None:
    close, volume, shares, sector_map = _us_panels(start, end, limit=limit)
    res = size_attribution(close, shares, volume=volume, sector_map=sector_map, decile=decile)
    print(
        "Size 归因体检 —— 美股 SP500 PIT 微盘 analog(zz1000 的同构,真实 EODHD bars + 真实 shares)"
    )
    print(f"  window                 : {start} → {end}")
    n_stay, cov_stay, n_leave, cov_leave = _survivorship_coverage(start, end, shares)
    print(
        f"  ⚠ 幸存者偏差(sleeve 选股): shares 覆盖 survivors {cov_stay:.0%}({n_stay})"
        f" vs leavers {cov_leave:.0%}({n_leave}) —— 缺 shares 的死票选不进 sleeve,水平数被向上偏"
    )
    _print_core(res, decile)
    lead = "size 因子主导" if abs(res.size_share) >= 0.5 else "size 非主导(见各因子/specific)"
    print(
        f"  结论(方法验真):{lead}。⚠ 但 US analog 的 sleeve 选股有幸存者偏差(见上)+ SP500 底档"
        f"是小/中盘非真微盘 → 水平/归因数仅作方法演示,不作 size 溢价的干净结论;真身在 fornax zz1000"
        f"(jqdata 有幸存者无偏 PIT 市值)。"
    )
    if out is not None:
        _plot(res, out, start, end, decile)


def run_cn(index: str, *, decile: float, out: str | None) -> None:
    """真身:CN A股微盘 sleeve(zz1000/zz500...)的 size 归因 —— **需在 fornax 上跑**(jqdata 数据)。

    与美股 analog 的关键区别:CN 用 jqdata **幸存者无偏 PIT 市值**(`cn_panel.valuation('market_cap')`,
    含被剔除的名字、逐日 PIT 遮罩),不是美股那个偏向幸存者的静态 shares 表——所以 CN 这条**没有那个
    幸存者偏差**,是干净 verdict 的正确出处。size 暴露复用同一套 `size_attribution` 核心:从真实市值
    反推每名静态股数(`shares = median(market_cap/close)`,静态 rank 与设计一致),喂进 style_exposures。
    """
    from quant.data.cn_ashare import cn_daily_available, cn_panel

    if not cn_daily_available():
        raise SystemExit(
            "CN jqdata daily zone 不在本机(cn_daily_available() = False)。这条须在 fornax 上跑:\n"
            f"  scripts/fornax 'uv run python research/size_attribution_e2e.py --cn {index}'"
        )
    panel = cn_panel(index)
    close = panel.close
    market_cap = panel.valuation("market_cap")  # 真实、幸存者无偏、PIT-masked
    shares = (market_cap / close).median()  # 从真实市值反推的静态每名股数
    res = size_attribution(close, shares, decile=decile)
    print(f"Size 归因体检 —— CN {index} 微盘 sleeve(jqdata 幸存者无偏 PIT 市值,真身)")
    print(
        f"  universe               : {close.shape[1]} 名,{close.index[0].date()} → {close.index[-1].date()}"
    )
    print("  幸存者偏差             : 无(cn_panel 幸存者无偏,含被剔除名 + PIT 遮罩)")
    _print_core(res, decile)
    lead = "size 因子主导 → 坐实 size 溢价收割" if abs(res.size_share) >= 0.5 else "size 非主导"
    print(f"  结论:{lead}(size_share {res.size_share:+.2%})")
    if out is not None:
        _plot(res, out, str(close.index[0].date()), str(close.index[-1].date()), decile)


def _plot(res: SizeAttributionResult, out: str, start: str, end: str, decile: float) -> None:
    import matplotlib.pyplot as plt

    attr = res.attribution
    cum_total = attr.total.cumsum() * 100
    cum_size = (
        attr.by_factor["size"].cumsum() * 100
        if "size" in attr.by_factor
        else attr.total.cumsum() * 0
    )
    cum_spec = attr.specific.cumsum() * 100
    ink, muted = "#1f2937", "#6b7280"
    tot_c, size_c, spec_c = "#111827", "#dc2626", "#3b82f6"

    fig, (ax0, ax1) = plt.subplots(1, 2, figsize=(11, 4.2), dpi=150)
    fig.patch.set_facecolor("white")
    ax0.plot(cum_total.index, cum_total, color=tot_c, lw=2, label="sleeve total PnL")
    ax0.plot(cum_size.index, cum_size, color=size_c, lw=2, ls="--", label="size factor")
    ax0.plot(
        cum_spec.index, cum_spec, color=spec_c, lw=1.6, ls=":", label="specific (stock-picking)"
    )
    ax0.axhline(0, color=muted, lw=0.8)
    ax0.set_ylabel("cumulative PnL (%)", color=ink)
    ax0.set_title("Micro-cap sleeve PnL: size factor vs stock-picking", color=ink, fontsize=11)
    ax0.legend(frameon=False, fontsize=8)

    contribs = res.by_factor.reindex(res.by_factor.abs().sort_values().index) * 100
    colors = [size_c if n == "size" else muted for n in contribs.index]
    ax1.barh(range(len(contribs)), contribs.to_numpy(), color=colors, alpha=0.85)
    ax1.set_yticks(range(len(contribs)))
    ax1.set_yticklabels([str(n) for n in contribs.index], fontsize=8)
    ax1.axvline(0, color=ink, lw=0.8)
    ax1.set_xlabel("cumulative PnL contribution (%)", color=ink)
    ax1.set_title(f"Per-factor PnL (size_share {res.size_share:+.0%})", color=ink, fontsize=11)

    for ax in (ax0, ax1):
        ax.spines[["top", "right"]].set_visible(False)
        ax.tick_params(colors=muted)
    fig.suptitle(
        f"Size attribution — US SP500 PIT micro-cap analog (bottom {decile:.0%}, {start}→{end})\n"
        "method demo only — sleeve selection is survivor-tilted (shares: survivors ~97% vs leavers ~33%);"
        " clean verdict → fornax zz1000",
        color=ink,
        fontsize=9.5,
        y=1.07,
    )
    fig.tight_layout()
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    print(f"\nsaved {out}")


def _parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Size 归因体检(美股 analog / CN zz1000 真身)")
    p.add_argument(
        "--cn",
        nargs="?",
        const="zz1000",
        default=None,
        metavar="INDEX",
        help="CN A股真身(zz1000/zz500/...),需在 fornax 上跑(jqdata 幸存者无偏 PIT 市值)",
    )
    p.add_argument("--start", default="2010-01-01")
    p.add_argument("--end", default=datetime.now().strftime("%Y-%m-%d"))  # display window only
    p.add_argument("--decile", type=float, default=0.1, help="取市值最小的这个分位(0.1=底10%)")
    p.add_argument("--limit", type=int, default=None, help="cap universe (冒烟)")
    p.add_argument("--out", default=None, help="save chart PNG")
    return p.parse_args(argv)


if __name__ == "__main__":
    args = _parse_args(sys.argv[1:])
    if args.cn is not None:
        run_cn(args.cn, decile=args.decile, out=args.out)
    else:
        run_us(args.start, args.end, decile=args.decile, limit=args.limit, out=args.out)
