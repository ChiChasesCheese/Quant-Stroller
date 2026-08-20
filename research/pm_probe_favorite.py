"""Polymarket favorite 收割策略探针 — favorite-longshot bias 的 favorite 侧。

买高概率 YES(entry >= 阈值)持有到结算,全部按 2026 费率表折算费后。
输入 = $QUANT_RAW_ROOT 的 Polymarket raw(markets.parquet + prices/<token>.parquet,
12h 网格 YES 概率全史);零额外网络。

预注册网格(诚实纪律:n_trials = 全部格数,JSON 给全表,不挑 headline):
  entry horizon ∈ {7, 30, 60} 天 x 阈值 ∈ {0.70, 0.80, 0.90} x 品类(all + 各品类)
无前视纪律:entry = end_date - horizon 之前的最后一个价格点;绝不用 cutoff 之后
的数据选样本或定价。附加因果卫生闸:entry 打印距 cutoff 超过 3 天(死簿/提前
结算的陈旧价)则跳过——只用 cutoff 前的信息,不破坏无前视。

组合视角(预注册基准格,非择优):horizon=30 / 阈值 0.80 / all,按 end_date
月度分桶等权,报月均值/月 std/年化 Sharpe(x sqrt(12))。

用法: QUANT_RAW_ROOT=... uv run python research/pm_probe_favorite.py
输出: stdout 报告 + <raw>/probes/favorite.json
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from quant.data.polymarket.fees import taker_fee_bps
from quant.data.polymarket.raw import raw_markets, raw_prices
from quant.data.raw import raw_root

sys.path.insert(0, str(Path(__file__).resolve().parent))
from events import event_pnl  # type: ignore[import-not-found]

HORIZONS = (7, 30, 60)  # entry = 结算前 N 天
THRESHOLDS = (0.70, 0.80, 0.90)
STALE_LIMIT = np.timedelta64(3, "D")  # entry 打印距 cutoff 的最大陈旧度(因果)
N_BOOT = 2000
MIN_N_CI = 10  # CI 需要的最小样本
MONTHLY_CONFIG = {"horizon": 30, "threshold": 0.80, "category": "all"}  # 预注册,非择优

# ---- 品类启发式(复制自 research/polymarket_phase0.py) --------------------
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


def categorize(slug: str, question: str) -> str:
    text = f"{slug} {question}".lower()
    for cat, pat in _CATEGORY_PATTERNS.items():
        if re.search(pat, text):
            return cat
    return "other"


# ---- 事件表:每个 resolved 市场一行,三个 horizon 的 entry ------------------


def build_events() -> pd.DataFrame:
    mkts = raw_markets()
    mkts = mkts[mkts["closed"] & mkts["outcome_yes"].isin([0.0, 1.0]) & mkts["end_date"].notna()]
    rows: list[dict[str, object]] = []
    for m in mkts.itertuples(index=False):
        px = raw_prices(str(m.token_id_yes))
        if px.empty:
            continue
        ts = px["ts"].dt.tz_localize(None).to_numpy()  # naive UTC,已排序
        pr = px["price"].to_numpy()
        end_utc = m.end_date.tz_convert("UTC").tz_localize(None)
        entries: dict[str, float] = {}
        for h in HORIZONS:
            cutoff = (end_utc - pd.Timedelta(days=h)).to_datetime64()
            i = int(np.searchsorted(ts, cutoff, side="right")) - 1
            # 无前视:只看 ts<=cutoff 的最后一个打印;陈旧(>3d)= 死簿,因果跳过
            entries[f"entry_{h}"] = (
                float(pr[i]) if i >= 0 and ts[i] >= cutoff - STALE_LIMIT else float("nan")
            )
        if all(np.isnan(v) for v in entries.values()):
            continue
        rows.append(
            {
                "slug": m.slug,
                "category": categorize(str(m.slug), str(m.question)),
                "outcome": float(m.outcome_yes),
                "end_date": m.end_date,
                **entries,
            }
        )
    return pd.DataFrame(rows)


# ---- 单格核算 ---------------------------------------------------------------


def _cell(entry: pd.Series, outcome: pd.Series, fee_bps: pd.Series) -> dict[str, object]:
    n = len(entry)
    out: dict[str, object] = {"n": n}
    if n == 0:
        out.update({"mean": None, "ci_lo": None, "ci_hi": None, "hit_rate": None})
        return out
    net = event_pnl(entry, outcome, fee_bps=fee_bps).to_numpy()
    out["mean"] = round(float(net.mean()), 4)
    out["hit_rate"] = round(float((outcome > 0.5).mean()), 4)
    if n >= MIN_N_CI:
        rng = np.random.default_rng(0)  # 固定 seed,每格独立可复现
        boots = np.array([net[rng.integers(0, n, n)].mean() for _ in range(N_BOOT)])
        lo, hi = np.percentile(boots, [2.5, 97.5])
        out["ci_lo"], out["ci_hi"] = round(float(lo), 4), round(float(hi), 4)
    else:
        out["ci_lo"] = out["ci_hi"] = None
    return out


def run_grid(ev: pd.DataFrame) -> list[dict[str, object]]:
    fee_bps = pd.Series(
        [taker_fee_bps(_CATEGORY_FEE_TYPE[c]) for c in ev["category"]], index=ev.index
    )
    cats = ["all", *sorted(ev["category"].unique())]
    grid: list[dict[str, object]] = []
    for h in HORIZONS:
        col = f"entry_{h}"
        for thr in THRESHOLDS:
            base = ev[col] >= thr  # NaN 自动为 False
            for cat in cats:
                mask = base if cat == "all" else base & (ev["category"] == cat)
                cell: dict[str, object] = {"horizon": h, "threshold": thr, "category": cat}
                cell.update(_cell(ev.loc[mask, col], ev.loc[mask, "outcome"], fee_bps[mask]))
                grid.append(cell)
    return grid


def monthly_portfolio(ev: pd.DataFrame) -> dict[str, object]:
    h, thr = MONTHLY_CONFIG["horizon"], MONTHLY_CONFIG["threshold"]
    col = f"entry_{h}"
    sub = ev[ev[col] >= thr]
    fee_bps = pd.Series(
        [taker_fee_bps(_CATEGORY_FEE_TYPE[c]) for c in sub["category"]], index=sub.index
    )
    net = event_pnl(sub[col], sub["outcome"], fee_bps=fee_bps)
    month = sub["end_date"].dt.tz_convert("UTC").dt.to_period("M").astype(str)
    m = net.groupby(month).mean()  # 等权所有当月结算事件
    mean, std = float(m.mean()), float(m.std(ddof=1))
    return {
        "config": MONTHLY_CONFIG,
        "mean": round(mean, 4),
        "std": round(std, 4),
        "sharpe_ann": round(mean / std * np.sqrt(12.0), 2) if std > 0 else None,
        "n_months": len(m),
        "n_events": len(sub),
        "series": {k: round(float(v), 4) for k, v in m.items()},
    }


def main() -> None:
    ev = build_events()
    print(f"resolved events with usable entry: {len(ev)}")
    print(ev["category"].value_counts().to_string())

    grid = run_grid(ev)
    monthly = monthly_portfolio(ev)
    summary: dict[str, object] = {
        "strategy": "favorite_harvest",
        "n_trials": len(grid),
        "grid": grid,
        "monthly": monthly,
        "caveats": [
            "样本是 2024-26 零费/低费时代的市场,收益按 2026 费率表(V2 品类档)折算——历史参与者面对的费率更低,样本内价格形成不含今日费用。",
            "12h 网格 entry 价是 mid/last 打印,未计点差/盘口深度;favorite 侧点差以概率计小但以收益率计不小(0.95 买一档 1c 点差 = 本金 1%)。",
            "因果卫生闸:entry 打印距 cutoff 超过 3 天的死簿/提前结算市场被跳过(只用 cutoff 前信息,无前视)。",
            "费用按本金 bps 一次性近似(quant.experiment.events.event_pnl),真实费率是 shares*价格的对称公式,50c 处峰值。",
            "monthly 组合视角用预注册基准格 horizon=30/threshold=0.80/all,非事后择优;月收益=当月结算事件等权 net per $1。",
            "同一市场在不同 horizon/阈值格间不独立;n_trials=63 的多重检验意味着单格 CI 下界>0 不足为凭,需跨格稳健性。",
        ],
    }

    print(f"\n=== favorite harvest 网格(n_trials={len(grid)},2026 费率,net per $1) ===")
    for c in grid:
        if c["n"] and c["mean"] is not None:
            ci = (
                f"[{c['ci_lo']:+.4f},{c['ci_hi']:+.4f}]"
                if c["ci_lo"] is not None
                else "[   n<10    ]"
            )
            flag = "★" if c["ci_lo"] is not None and c["ci_lo"] > 0 else " "
            print(
                f"{flag} h={c['horizon']:2d}d thr>={c['threshold']:.2f} {c['category']:12s} "
                f"n={c['n']:6d} mean={c['mean']:+.4f} CI95={ci} hit={c['hit_rate']:.3f}"
            )
    print("\n=== 组合视角(预注册格 h=30/thr=0.80/all,月度等权) ===")
    print(
        f"月均值={monthly['mean']:+.4f} 月std={monthly['std']:.4f} "
        f"年化Sharpe={monthly['sharpe_ann']} n_months={monthly['n_months']} "
        f"n_events={monthly['n_events']}"
    )

    out = raw_root(None) / "probes"
    out.mkdir(parents=True, exist_ok=True)
    (out / "favorite.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"\nsummary -> {out / 'favorite.json'}")


if __name__ == "__main__":
    main()
