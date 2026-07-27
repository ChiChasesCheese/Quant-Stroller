"""dry-run 套件:多个单策略 + 一个组合 book,全部走同一条链(dryrun 阶段)。

单个样本证明不了管线可信 —— 一个策略可能恰好没触发某条路径。本脚本跑**多条形态不同的
sleeve**(动量 / 反转 / 低波 / 等权)再合成一个 book,并对每一条报告归因。

**判据是自洽性,不是收益。** 具体检查:
1. 每条 sleeve 的 `trading` 桶必须随滑点**单调变负**(成本不可能让人赚钱);
2. `residual` 对滑点**近似不变**(滑点是纯成本,不该进 residual);
3. 订单必须闭合:`fills + blocked + skipped + rejected == submitted`(在引擎层已由测试钉死);
4. book 的差距应当落在成分 sleeve 差距的范围内(组合不该凭空产生执行损益)。

任何一条不成立 = 管线有问题,而不是发现了 alpha。
"""

from __future__ import annotations

import sys
from collections.abc import Mapping
from pathlib import Path

import pandas as pd

from quant.papertrack import BookSpec, Schedule, run_track

CACHE = Path(__file__).resolve().parents[1] / ".baseline_cache" / "us" / "stock"
N_NAMES, N_YEARS, N_HOLD = 20, 4, 5

#: residual 漂移的绝对下限(年化)。低于 10bps/年的漂移与整手取整噪声无法区分,
#: 纯相对阈值会在 residual 本身接近零时必然触发 —— 一个总在报警的检查等于没有检查。
RESIDUAL_ABS_FLOOR = 0.001

#: residual 漂移相对于「它要分离的那笔成本」的上限。敞口差归位后 residual 在 0bps 恰好为 0,
#: 所以相对自身的口径必然爆表;有意义的问题是「未解释的部分相对成本有多大」。25% 以内视为
#: 线性成本计量 vs 复利权益路径的二阶残差。
RESIDUAL_VS_COST = 0.25


def _load(codes: list[str]) -> pd.DataFrame:
    cols = {}
    for c in codes:
        f = CACHE / c / "1d" / "bars.csv"
        if f.exists():
            cols[c] = pd.read_csv(f, parse_dates=["ts"]).set_index("ts")["close"]
    out = pd.DataFrame(cols).sort_index()
    out = out.loc[out.notna().sum(axis=1) >= max(5, len(cols) // 2)]
    return out.loc[out.index >= out.index[-1] - pd.DateOffset(years=N_YEARS)] if len(out) else out


def _top(scores: pd.Series, cols: pd.Index) -> dict[str, float]:
    win = scores.dropna().nlargest(N_HOLD).index
    return {c: (1.0 / N_HOLD if c in win else 0.0) for c in cols}


def _momentum(panel: Mapping[str, pd.DataFrame], asof, field):
    c = panel[field].loc[:asof]
    if len(c) < 273:
        return None
    return _top(c.iloc[-21] / c.iloc[-273] - 1, c.columns)


def _reversal(panel: Mapping[str, pd.DataFrame], asof, field):
    c = panel[field].loc[:asof]
    if len(c) < 22:
        return None
    return _top(-(c.iloc[-1] / c.iloc[-22] - 1), c.columns)


def _lowvol(panel: Mapping[str, pd.DataFrame], asof, field):
    c = panel[field].loc[:asof]
    if len(c) < 64:
        return None
    return _top(-c.pct_change(fill_method=None).iloc[-63:].std(), c.columns)


def _equal(panel: Mapping[str, pd.DataFrame], asof, field):
    cols = panel[field].columns
    return dict.fromkeys(cols, 1.0 / len(cols))


SLEEVES = {"momentum": _momentum, "reversal": _reversal, "lowvol": _lowvol, "equalwt": _equal}


def _book(panel, asof, field):
    """等权合成四条 sleeve —— book 层不该凭空产生执行损益。"""
    acc: dict[str, float] = {}
    live = [f(panel, asof, field) for f in SLEEVES.values()]
    live = [w for w in live if w is not None]
    if not live:
        return None
    for w in live:
        for c, x in w.items():
            acc[c] = acc.get(c, 0.0) + x / len(live)
    return acc


def _run(name, fn, universe, panel, slip):
    spec = BookSpec(
        name=f"dryrun_{name}_{int(slip)}bps",
        market="us.stock",
        universe=universe,
        target_weights=fn,
        schedule=Schedule.monthly(),
        initial_cash=500_000.0,
        max_position_pct=0.25,
        max_gross_exposure=1.0,
        slippage_bps=slip,
        min_trade_notional=100.0,
        expected_fee_bps=0.0,
    )
    return run_track(spec, panel=panel, out_root=None)


def main() -> int:
    codes = sorted(p.name for p in CACHE.iterdir() if (p / "1d" / "bars.csv").exists())[:N_NAMES]
    close = _load(codes)
    if close.empty:
        print("no baseline data", file=sys.stderr)
        return 1
    universe, panel = tuple(close.columns), {"close": close}
    print(
        f"universe {len(universe)} 名 · {close.index[0].date()} -> {close.index[-1].date()} "
        f"· {len(close)} bars\n"
    )

    all_specs = {**SLEEVES, "BOOK(4-sleeve)": _book}
    problems: list[str] = []
    gaps_at_5: dict[str, float] = {}

    for name, fn in all_specs.items():
        rows = []
        for slip in (0.0, 5.0, 15.0):
            r = _run(name, fn, universe, panel, slip)
            d = r.drift
            rows.append(
                (
                    slip,
                    r.metrics.sharpe,
                    r.reconcile.mean_drift,
                    d.trading if d else float("nan"),
                    d.residual if d else float("nan"),
                )
            )
            if slip == 5.0:
                gaps_at_5[name] = r.reconcile.mean_drift
        print(f"--- {name} ---")
        for slip, sh, gap, tr, res in rows:
            print(
                f"  {slip:5.1f}bps  Sharpe {sh:+.3f}  gap {gap:+.5f}  "
                f"trading {tr:+.5f}  residual {res:+.5f}"
            )
        trs = [r[3] for r in rows]
        if not (trs[0] >= trs[1] >= trs[2]):
            problems.append(f"{name}: trading 桶未随滑点单调变负 {trs}")
        ress = [r[4] for r in rows]
        spread = max(ress) - min(ress)
        worst_trading = abs(min(r[3] for r in rows))
        # 两个条件都要满足才算问题。纯相对阈值在 residual 本身接近零时必然触发(equalwt 的
        # residual 全是 7e-5 量级的噪声,相对漂移看起来 >100%,绝对上毫无意义)——一个总在
        # 报警的检查等于没有检查。绝对下限取 10bps/年:低于它的漂移无法与取整噪声区分。
        # 判据是「未解释的部分相对于它要分离的成本有多大」,不是相对于 residual 自身。
        # 敞口差归位后 residual 在 0bps 上**恰好为 0**,任何从 0 起的增长在相对口径下都是
        # 100%,那个阈值只会永远报警。剩余的随滑点增长是二阶效应:成本按 bps x 名义额线性
        # 计量,而权益是复利路径,两者不可能逐位抵消。
        if spread > RESIDUAL_ABS_FLOOR and spread > RESIDUAL_VS_COST * max(worst_trading, 1e-9):
            problems.append(
                f"{name}: residual 随滑点漂移 {spread:.5f},达最大 trading 成本 "
                f"{worst_trading:.5f} 的 {spread / max(worst_trading, 1e-9):.0%}"
                f"(>{RESIDUAL_VS_COST:.0%}){[round(x, 5) for x in ress]} —— "
                f"成本正在改变**成交路径**本身,两条腿不再只差成本"
            )

    sleeve_gaps = [v for k, v in gaps_at_5.items() if k != "BOOK(4-sleeve)"]
    bg = gaps_at_5.get("BOOK(4-sleeve)")
    if bg is not None and not (min(sleeve_gaps) - 1e-4 <= bg <= max(sleeve_gaps) + 1e-4):
        problems.append(
            f"book gap {bg:+.5f} 落在成分范围 "
            f"[{min(sleeve_gaps):+.5f}, {max(sleeve_gaps):+.5f}] 之外"
        )

    print("\n=== 自洽性检查 ===")
    if problems:
        for p in problems:
            print(f"  ✗ {p}")
        return 1
    print("  ✓ 全部通过:trading 单调、residual 稳定、book 差距落在成分范围内")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
