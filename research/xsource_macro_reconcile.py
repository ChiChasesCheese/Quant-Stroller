"""Macro cross-source reconciliation — EODHD sovereign yields / indices vs FRED (qs-m74.3).

Runs on fornax (EODHD raw + FRED REST). Domain = macro; canonical = **EODHD** (archived
``.GBOND`` yields / ``.INDX`` indices); corroborator = the independent **FRED** (ALFRED).

**Levels, not returns**: macro series are levels (a 4.20→4.21 yield move is a 0.24% "return", so
returns over-flag tiny vendor timing/rounding noise — the first run of this driver via the
returns engine wrongly FAILed every yield while the levels agreed). So this reconciles on the
**level**: Pearson corr of aligned levels, the scale ratio (catches the ^TNX x10 class), and the
share of days beyond a relative threshold. Emits the domain-report dict the warehouse monitor
renders (section 5) — dump to ``--out`` and feed ``warehouse-report --cross-validation``.

Run on fornax:  QUANT_RAW_ROOT=~/workspace/zc/data_lake PYTHONPATH=src \
    ~/miniconda3/envs/zc/bin/python research/xsource_macro_reconcile.py --out ~/workspace/zc/xval_macro.json
"""

from __future__ import annotations

import argparse
import json
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from quant.data.raw import raw_bars

# EODHD (exchange, code) ↔ FRED series id — same economic quantity, independent vendors.
PAIRS: dict[str, tuple[str, str, str]] = {
    "US10Y": ("GBOND", "US10Y", "DGS10"),
    "US2Y": ("GBOND", "US2Y", "DGS2"),
    "US30Y": ("GBOND", "US30Y", "DGS30"),
    "VIX": ("INDX", "VIX", "VIXCLS"),
}
REL_THRESHOLD = 0.02  # a day is divergent when |a-b|/|b| exceeds this (scale-free)


def _fred_series(series_id: str) -> pd.DataFrame:
    cfg = json.loads(Path("~/.openbb_platform/user_settings.json").expanduser().read_text())
    key = str(cfg.get("credentials", {}).get("fred_api_key", ""))
    url = (
        f"https://api.stlouisfed.org/fred/series/observations?series_id={series_id}"
        f"&api_key={key}&file_type=json&observation_start=2005-01-01"
    )
    with urllib.request.urlopen(url, timeout=40) as r:
        obs = json.loads(r.read()).get("observations", [])
    rows = [(o["date"], float(o["value"])) for o in obs if o.get("value") not in (".", "", None)]
    if not rows:
        return pd.Series(dtype="float64")
    dates, vals = zip(*rows, strict=True)
    return pd.Series(list(vals), index=pd.to_datetime(list(dates)).date)


def _eodhd_level(exchange: str, code: str) -> pd.Series:
    bars = raw_bars(exchange, code, basis="raw")
    if bars.empty:
        return pd.Series(dtype="float64")
    return pd.Series(bars["close"].to_numpy(), index=bars["ts"].dt.date)


def _level_reconcile(name: str, a: pd.Series, b: pd.Series) -> dict[str, Any]:
    idx = a.index.intersection(b.index)
    a2, b2 = a.loc[idx].astype(float), b.loc[idx].astype(float)
    n = len(idx)
    corr = float(a2.corr(b2)) if n >= 20 else float("nan")
    # divergent = |a-b| beyond BOTH a relative and an absolute floor (5bp), so the near-zero
    # 2Y-yield era (2020-21) doesn't over-flag tiny absolute gaps as huge relative ones.
    absdiff = (a2 - b2).abs()
    threshold = (b2.abs() * REL_THRESHOLD).clip(lower=0.05)
    divergent = absdiff[absdiff > threshold]
    scale = float(a2.tail(60).mean() / (b2.tail(60).mean() or 1.0)) if n else float("nan")
    verdict = "ok"
    if n < 20 or corr < 0.98 or not (0.9 < scale < 1.1) or len(divergent) > n * 0.02:
        verdict = "fail"
    return {
        "symbol": name,
        "corroborator": "fred",
        "verdict": verdict,
        "correlation": round(corr, 5),
        "max_abs_diff": round(float((a2 - b2).abs().max()), 4) if n else None,
        "scale_ratio": round(scale, 3),
        "n_overlap": n,
        "n_divergent": len(divergent),
        "divergent_dates": [str(d) for d in list(divergent.index)[:3]],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    pairs = []
    for name, (ex, code, fid) in PAIRS.items():
        a, b = _eodhd_level(ex, code), _fred_series(fid)
        if a.empty or b.empty:
            print(f"  {name}: SKIP (empty)")
            continue
        pairs.append(_level_reconcile(name, a, b))
    flagged = sorted(p["symbol"] for p in pairs if p["verdict"] == "fail")
    report = {
        "domain": "macro",
        "canonical": "eodhd",
        "corroborators": ["fred"],
        "n_pairs": len(pairs),
        "n_flagged": len(flagged),
        "flagged_symbols": flagged,
        "canonical_suspects": [],
        "pairs": pairs,
        "note": "level-based (yields/indices); scale_ratio catches ^TNX x10 class",
        "as_of": datetime.now(tz=UTC).isoformat(timespec="seconds"),
    }
    for p in pairs:
        print(
            f"  {p['symbol']:6} {p['verdict']:4} level-corr={p['correlation']} "
            f"scale={p['scale_ratio']} n={p['n_overlap']} div={p['n_divergent']}"
        )
    print(f"macro: {len(flagged)}/{len(pairs)} flagged: {flagged}")
    if args.out:
        args.out.write_text(json.dumps([report], ensure_ascii=False, indent=1))
        print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
