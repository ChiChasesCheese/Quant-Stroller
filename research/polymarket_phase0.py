"""Polymarket Phase 0 — 三个预注册问题的离线判决(spec §4),raw-first。

输入 = `scripts/polymarket_archive.py` 归档的 raw($QUANT_RAW_ROOT):
markets.parquet(元数据+结果)+ prices/<token>.parquet(12h YES 概率)。
零额外网络;fornax 全量 raw 与本地子集 raw 跑的是同一份代码。

预注册(判决规则先于数据,spec §4):
  Q1 favorite/longshot 费后边际 —— n_trials=2(favorite 侧/longshot 侧);
     判决:某侧/某品类 净期望>0 且 bootstrap CI95 下界>0 → 该品类进策略线。
  Q2 概率路径 12h 结构(诊断) —— pooled lag-k 自相关 |t|≥3 → 细数据升优先级。
  Q3 尾部保险篮子(overlay 核算,非 alpha 断言) —— 报保费/赔付分布,不设闸。

费率纪律:样本主要是零费时代(2024-25),Q1 按 2026-03 V2 费率表问"今天还活着吗"。
用法: QUANT_RAW_ROOT=... uv run python research/polymarket_phase0.py [--min-volume 50000]
输出: stdout 报告 + <raw>/probes/phase0_summary.json(供 dataviz/回写 backlog)。
"""

from __future__ import annotations

import argparse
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
from events import brier_score, calibration_table, event_pnl  # type: ignore[import-not-found]

ENTRY_DAYS = 30  # 结算前 30 天的价格作 entry(避开已收敛的结算尾段)

# slug/question 启发式品类(fee_type 只在 2026-03 后的市场有;历史市场靠词面)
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


def resolved_events(min_volume: float) -> pd.DataFrame:
    """每个 resolved 市场一行:entry(T-30d 的 YES 价)、outcome、品类、路径。"""
    mkts = raw_markets()
    mkts = mkts[
        mkts["closed"]
        & mkts["outcome_yes"].isin([0.0, 1.0])
        & (mkts["volume"].fillna(0) >= min_volume)
        & mkts["end_date"].notna()
    ]
    rows: list[dict[str, object]] = []
    for _, m in mkts.iterrows():
        px = raw_prices(str(m["token_id_yes"]))
        if px.empty:
            continue
        cutoff = m["end_date"] - pd.Timedelta(days=ENTRY_DAYS)
        before = px[px["ts"] <= cutoff]
        if before.empty:
            continue
        rows.append(
            {
                "slug": m["slug"],
                "category": categorize(str(m["slug"]), str(m["question"])),
                "entry": float(before["price"].iloc[-1]),
                "outcome": float(m["outcome_yes"]),
                "volume": float(m["volume"]),
                "end_date": m["end_date"],
                "n_points": len(px),
            }
        )
    return pd.DataFrame(rows)


def _harvest(ev: pd.DataFrame, mask: pd.Series, fee_bps: pd.Series) -> dict[str, float]:
    sub, fee = ev[mask], fee_bps[mask]
    if len(sub) < 30:
        return {"n": len(sub), "mean": float("nan"), "ci_lo": float("nan"), "ci_hi": float("nan")}
    net = event_pnl(sub["entry"], sub["outcome"], fee_bps=fee)
    rng = np.random.default_rng(0)
    boots = [float(net.iloc[rng.integers(0, len(net), len(net))].mean()) for _ in range(2000)]
    lo, hi = np.percentile(boots, [2.5, 97.5])
    return {"n": len(sub), "mean": float(net.mean()), "ci_lo": float(lo), "ci_hi": float(hi)}


def q1_calibration_and_harvest(ev: pd.DataFrame) -> dict[str, object]:
    fee_bps = pd.Series(
        [taker_fee_bps(_CATEGORY_FEE_TYPE[c]) for c in ev["category"]], index=ev.index
    )
    out: dict[str, object] = {
        "brier": round(brier_score(ev["entry"], ev["outcome"]), 4),
        "calibration": calibration_table(ev["entry"], ev["outcome"], bins=10).to_dict("records"),
    }
    sides = {
        "favorite(>=0.7)": ev["entry"] >= 0.7,
        "longshot(<=0.3)": ev["entry"] <= 0.3,
    }
    verdicts: dict[str, object] = {}
    for side, mask in sides.items():
        verdicts[side] = {"all": _harvest(ev, mask, fee_bps)}
        for cat in sorted(ev["category"].unique()):
            verdicts[side][cat] = _harvest(ev, mask & (ev["category"] == cat), fee_bps)  # type: ignore[index]
    out["harvest"] = verdicts
    return out


def q2_path_structure(min_volume: float) -> dict[str, object]:
    mkts = raw_markets()
    mkts = mkts[mkts["closed"] & (mkts["volume"].fillna(0) >= min_volume)]
    acs: dict[int, list[float]] = {1: [], 2: [], 4: [], 14: []}
    for _, m in mkts.iterrows():
        px = raw_prices(str(m["token_id_yes"]))
        if len(px) < 80:
            continue
        d = px.set_index("ts")["price"].diff().dropna()
        for k in acs:
            ac = d.autocorr(lag=k)
            if pd.notna(ac):
                acs[k].append(float(ac))
    out: dict[str, object] = {}
    for k, vals in acs.items():
        arr = pd.Series(vals)
        t = float(arr.mean() / (arr.std() / np.sqrt(len(arr)))) if len(arr) > 10 else float("nan")
        out[f"lag{k}"] = {"mean_ac": round(float(arr.mean()), 4), "t": round(t, 2), "n": len(arr)}
    return out


def q3_insurance_costing(ev: pd.DataFrame) -> dict[str, object]:
    tail = ev[ev["category"] == "geopolitics"]
    lot = tail[tail["entry"] <= 0.3]  # 低价尾部事件=保险腿形态
    if len(lot) < 10:
        return {"n": len(lot), "note": "样本不足,保费核算待 fornax 全量 raw"}
    net = event_pnl(lot["entry"], lot["outcome"], fee_bps=0.0)  # geopolitics 免 taker 费
    hit = float((lot["outcome"] > 0.5).mean())
    return {
        "n": len(lot),
        "mean_net_per_$1": round(float(net.mean()), 4),
        "hit_rate": round(hit, 4),
        "implied_mean": round(float(lot["entry"].mean()), 4),
        "note": "买 1$ 尾部 YES 的期望损耗(=年化保费的单事件视角);负值=付保费,与 longshot 溢价同向",
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-volume", type=float, default=50_000.0)
    args = ap.parse_args()

    ev = resolved_events(args.min_volume)
    print(f"resolved events with usable entry: {len(ev)} (volume>={args.min_volume:,.0f})")
    print(ev["category"].value_counts().to_string())

    summary: dict[str, object] = {
        "min_volume": args.min_volume,
        "n_events": len(ev),
        "by_category": ev["category"].value_counts().to_dict(),
        "q1": q1_calibration_and_harvest(ev),
        "q2": q2_path_structure(args.min_volume),
        "q3": q3_insurance_costing(ev),
    }

    print("\n=== Q1 校准(全体) ===")
    print(pd.DataFrame(summary["q1"]["calibration"]).to_string(index=False))  # type: ignore[index,call-overload]
    print("Brier:", summary["q1"]["brier"])  # type: ignore[index]
    print("\n=== Q1 费后 harvest(2026 费率) ===")
    for side, cats in summary["q1"]["harvest"].items():  # type: ignore[union-attr,index]
        for cat, r in cats.items():
            if r["n"] >= 30:
                flag = "★" if r["ci_lo"] > 0 else " "
                print(
                    f"{flag} {side:18s} {cat:12s} n={r['n']:5d} mean={r['mean']:+.4f} "
                    f"CI95=[{r['ci_lo']:+.4f},{r['ci_hi']:+.4f}]"
                )
    print("\n=== Q2 12h 路径自相关(pooled) ===")
    for k, r in summary["q2"].items():  # type: ignore[union-attr]
        print(f"{k}: mean_ac={r['mean_ac']:+.4f} t={r['t']:+.2f} n={r['n']}")
    print("\n=== Q3 尾部保险(geopolitics 免费档) ===")
    print(json.dumps(summary["q3"], ensure_ascii=False, indent=2, default=str))

    out = raw_root(None) / "probes"
    out.mkdir(parents=True, exist_ok=True)
    (out / "phase0_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, default=str)
    )
    print(f"\nsummary -> {out / 'phase0_summary.json'}")


if __name__ == "__main__":
    main()
