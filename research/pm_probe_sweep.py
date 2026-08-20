"""Polymarket 收敛扫尾(cash sweep)策略探针 — raw-first,零网络。

假设:临近结算买高确定性 YES(0.90+),吃最后几分钱的收敛;赌的是"市场基本对
但还没到 1.00"。年化收益视角可观,但尾部是 oracle 翻案/黑天鹅(单笔 -100%)。

网格(全表输出,不挑格子):
  D(距结算天数)∈ {2, 5, 10}
  x entry 价格档 ∈ {[0.90,0.95), [0.95,0.98), [0.98,1.00)}
  x 品类 ∈ {all, sports, politics, crypto, geopolitics, economics, other}

无前视:entry = end_date 减 D 天之前的最后一个 12h 网格价;entry 点距 cutoff
超过 2 天的死序列剔除(防 end_date 远期但早已 resolved 的市场把最终价当 entry)。

费率纪律:样本主要是零费时代(2024-25),按 2026-03 V2 费率表问"今天还活着吗";
高价档 gross 只有几分钱,fee 占 gross 的比例是致命变量,逐格单独输出。

用法: QUANT_RAW_ROOT=... uv run python research/pm_probe_sweep.py [--min-volume 50000]
输出: stdout 全表 + <raw>/probes/sweep.json。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from quant.data.polymarket.fees import taker_fee_bps
from quant.data.polymarket.raw import raw_markets, raw_prices
from quant.data.raw import raw_root

sys.path.insert(0, str(Path(__file__).resolve().parent))
from events import event_pnl  # type: ignore[import-not-found]

DAYS_GRID = (2, 5, 10)
PRICE_BANDS = ((0.90, 0.95), (0.95, 0.98), (0.98, 1.00))
MAX_ENTRY_STALENESS = pd.Timedelta(days=2)  # entry 点距 cutoff 的最大间隔,超过=序列已死

# slug/question 启发式品类 —— 与 research/polymarket_phase0.py 保持一致
_CATEGORY_PATTERNS: dict[str, str] = {
    "sports": (
        r"nba|nfl|mlb|nhl|ufc|mma|epl|premier-league|la-?liga|serie-a|bundesliga|"
        r"champions-league|world-cup|fifa|super-?bowl|f1|grand-prix|tennis|wimbledon|"
        r"masters|olympic|boxing|wins?-the|vs-|beat-|stanley-cup|world-series|playoffs"
    ),
    "crypto": r"btc|bitcoin|eth(?:ereum)?|solana|\bsol\b|xrp|doge|crypto|updown|airdrop",
    "politics": (
        r"election|president|senate|governor|mayor|nominee|primary|electoral|congress|"
        r"trump|biden|harris|parliament|prime-minister|impeach"
    ),
    "economics": r"fed-|rate-(?:cut|hike)|cpi|inflation|gdp|jobs-report|unemployment|recession|tariff",
    "geopolitics": (
        r"taiwan|invade|invasion|war|ceasefire|nuclear|missile|nato|ukraine|russia|"
        r"israel|iran|gaza|strike[s]?-|military"
    ),
}
_CATEGORY_FEE_TYPE = {
    "sports": "sports_fees_v2",
    "crypto": "crypto_fees_v2",
    "politics": "politics_fees_v2",
    "economics": "economics_fees_v2",
    "geopolitics": "geopolitics_fees_v2",
    "other": None,
}
CATEGORIES = ("all", "sports", "politics", "crypto", "geopolitics", "economics", "other")


def categorize(slug: str, question: str) -> str:
    text = f"{slug} {question}".lower()
    for cat, pat in _CATEGORY_PATTERNS.items():
        if re.search(pat, text):
            return cat
    return "other"


def build_trades(min_volume: float) -> pd.DataFrame:
    """每 (resolved 市场, D) 一行,entry ∈ [0.90, 1.00) 才算触发。"""
    mkts = raw_markets()
    mkts = mkts[
        mkts["closed"]
        & mkts["outcome_yes"].isin([0.0, 1.0])
        & (mkts["volume"].fillna(0) >= min_volume)
        & mkts["end_date"].notna()
    ]
    rows: list[dict[str, object]] = []
    t0 = time.time()
    for i, (_, m) in enumerate(mkts.iterrows()):
        if i % 20_000 == 0:
            print(
                f"... {i}/{len(mkts)} markets scanned, {len(rows)} trades, {time.time() - t0:.0f}s",
                flush=True,
            )
        px = raw_prices(str(m["token_id_yes"]))
        if px.empty:
            continue
        px = px.sort_values("ts")
        end = m["end_date"]
        cat = categorize(str(m["slug"]), str(m["question"]))
        for d in DAYS_GRID:
            cutoff = end - pd.Timedelta(days=d)
            before = px[px["ts"] <= cutoff]
            if before.empty:
                continue
            entry_ts = before["ts"].iloc[-1]
            if cutoff - entry_ts > MAX_ENTRY_STALENESS:
                continue  # 序列在 cutoff 前早已断流(多半已提前 resolved)→ 前视风险,跳过
            entry = float(before["price"].iloc[-1])
            if not PRICE_BANDS[0][0] <= entry < PRICE_BANDS[-1][1]:
                continue
            rows.append(
                {
                    "slug": m["slug"],
                    "category": cat,
                    "days": d,
                    "entry": entry,
                    "outcome": float(m["outcome_yes"]),
                    "end_date": end,
                }
            )
    trades = pd.DataFrame(rows)
    if trades.empty:
        return trades
    trades["fee_bps"] = [taker_fee_bps(_CATEGORY_FEE_TYPE[c]) for c in trades["category"]]
    trades["gross"] = np.where(
        trades["outcome"] > 0.5, (1.0 - trades["entry"]) / trades["entry"], -1.0
    )
    trades["fee"] = trades["fee_bps"] / 1e4
    trades["net"] = event_pnl(trades["entry"], trades["outcome"], fee_bps=trades["fee_bps"])
    return trades


def grid_report(trades: pd.DataFrame) -> list[dict[str, object]]:
    """全表 3x3x7 = 63 格,不挑格子;空格照样进 JSON。"""
    grid: list[dict[str, object]] = []
    for d in DAYS_GRID:
        for lo, hi in PRICE_BANDS:
            in_band = (trades["days"] == d) & (trades["entry"] >= lo) & (trades["entry"] < hi)
            for cat in CATEGORIES:
                mask = in_band if cat == "all" else in_band & (trades["category"] == cat)
                sub = trades[mask]
                cell: dict[str, object] = {
                    "days": d,
                    "price_band": f"[{lo:.2f},{hi:.2f})",
                    "category": cat,
                    "n": len(sub),
                }
                if len(sub) == 0:
                    cell.update(
                        {"mean_net": None, "hit_rate": None, "ann_upper": None, "fee_share": None}
                    )
                else:
                    mean_net = float(sub["net"].mean())
                    gross_mean = float(sub["gross"].mean())
                    fee_mean = float(sub["fee"].mean())
                    cell.update(
                        {
                            "mean_net": round(mean_net, 5),
                            "hit_rate": round(float((sub["outcome"] > 0.5).mean()), 4),
                            "ann_upper": round(mean_net / d * 365, 4),
                            "fee_share": round(fee_mean / gross_mean, 4)
                            if gross_mean > 0
                            else None,
                        }
                    )
                grid.append(cell)
    return grid


def monthly_view(trades: pd.DataFrame) -> dict[str, object]:
    """按结算月等权 pooled 所有触发事件(同一市场 3 个 D 各计一次)→ 月序列 Sharpe。"""
    month = trades["end_date"].dt.strftime("%Y-%m")
    monthly = trades.groupby(month)["net"].agg(["mean", "count"])
    mu, sd = float(monthly["mean"].mean()), float(monthly["mean"].std(ddof=1))
    return {
        "sharpe_ann": round(mu / sd * np.sqrt(12.0), 3) if sd > 0 else None,
        "n_months": len(monthly),
        "mean_monthly_net": round(mu, 5),
        "avg_trades_per_month": round(float(monthly["count"].mean()), 1),
    }


def worst_losses(trades: pd.DataFrame, k: int = 5) -> list[dict[str, object]]:
    """净收益最差 k 笔(按 slug 去重,同一市场只报一次)——尾部案例给人看。"""
    worst = trades.sort_values("net").drop_duplicates("slug").head(k)
    return [
        {
            "slug": str(r["slug"]),
            "days": int(r["days"]),
            "category": str(r["category"]),
            "entry": round(float(r["entry"]), 4),
            "outcome": float(r["outcome"]),
            "net": round(float(r["net"]), 4),
            "end_date": str(r["end_date"].date()),
        }
        for _, r in worst.iterrows()
    ]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-volume", type=float, default=50_000.0)
    args = ap.parse_args()

    trades = build_trades(args.min_volume)
    print(f"\ntriggered trades: {len(trades)} (marketxD 计数, volume>={args.min_volume:,.0f})")
    if trades.empty:
        raise SystemExit("no trades triggered — raw 覆盖不足")
    print(trades.drop_duplicates("slug")["category"].value_counts().to_string())

    grid = grid_report(trades)
    monthly = monthly_view(trades)
    losses = worst_losses(trades)

    summary: dict[str, object] = {
        "strategy": "convergence_sweep",
        "min_volume": args.min_volume,
        "n_trials": len(grid),
        "n_trades": len(trades),
        "n_markets": int(trades["slug"].nunique()),
        "grid": grid,
        "monthly": monthly,
        "worst_losses": losses,
        "caveats": [
            "12h 价格网格无点差/订单簿深度:entry 取网格价,真实 taker 成交更差;"
            "高价档 gross 只有几分钱,对点差极其敏感",
            "ann_upper = mean_net/Dx365 是资金无缝滚动上界:假设结算资金立即再部署且容量无限",
            "oracle 翻案/黑天鹅风险集中在 worst_losses:单笔 -100%,格子 mean 被长尾主导",
            "月度组合把 3 个 D 的触发 pooled(同一市场最多计 3 次),月序列有重复计数",
            "entry 距 cutoff 超过 2 天的死序列已剔除(防提前 resolved 市场的前视污染)",
            "费率按 2026-03 V2 追溯至主要为零费时代的样本;fee=bps-on-stake 保守近似",
            f"raw 预过滤 volume>={args.min_volume:,.0f}",
        ],
    }

    print("\n=== 收敛扫尾全表(2026 费率, ★=mean_net>0) ===")
    print(
        f"{'D':>3} {'band':<12} {'category':<12} {'n':>6} {'mean_net':>9} {'hit':>7} {'ann_up':>8} {'fee/gross':>9}"
    )
    for c in grid:
        if c["n"] == 0:
            print(f"{c['days']:>3} {c['price_band']:<12} {c['category']:<12} {0:>6}")
            continue
        flag = "★" if float(c["mean_net"]) > 0 else " "  # type: ignore[arg-type]
        fs = f"{c['fee_share']:.2f}" if c["fee_share"] is not None else "  n/a"
        print(
            f"{c['days']:>3} {c['price_band']:<12} {c['category']:<12} {c['n']:>6} "
            f"{c['mean_net']:>+9.4f} {c['hit_rate']:>7.4f} {c['ann_upper']:>+8.3f} {fs:>9} {flag}"
        )
    print("\n=== 月度组合(pooled) ===")
    print(json.dumps(monthly, ensure_ascii=False))
    print("\n=== 最差 5 笔(oracle 翻案/黑天鹅陈列柜) ===")
    for r in losses:
        print(
            f"  {r['slug'][:60]:<60} D={r['days']} {r['category']:<11} "
            f"entry={r['entry']:.3f} outcome={r['outcome']:.0f} net={r['net']:+.3f} {r['end_date']}"
        )

    out = raw_root(None) / "probes"
    out.mkdir(parents=True, exist_ok=True)
    (out / "sweep.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"\nsummary -> {out / 'sweep.json'}")


if __name__ == "__main__":
    main()
