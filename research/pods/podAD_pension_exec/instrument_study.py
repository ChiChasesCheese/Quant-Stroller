"""Pod AD step 1 -- instrument study: which tradable listing implements each of podAC's 8 legs.

Runs BEFORE the pre-registration is written and before any book is run. It reads only the
research legs (podAC ``breadth.load_market``) and the candidate listings' prices. It never
builds a weight, a signal or a P&L, so the instrument choice cannot be tuned on the strategy.

Selection rule (fixed in ``instruments.CANDIDATES``' docstring before this ran): per leg, among
candidates with a first print on or before the scored-window start (2011-05-10) and >= 95%
coverage of the research market's sessions in the window, pick the lowest annualised WEEKLY
tracking error to the research leg, both in local currency. Weekly, because the book holds
five sessions and a one-session close asynchrony (EODHD stale prints) is noise at that horizon.

    # fornax (raw SOT + EODHD archive), writes results_instrument_study.json
    PYTHONPATH=src ~/miniconda3/envs/zc/bin/python research/pods/podAD_pension_exec/instrument_study.py
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from instruments import (  # noqa: E402
    CANDIDATES,
    VENUE_CCY,
    Listing,
    abdi_ranaldo_spread_bps,
    fx_local_per_usd,
    load_listing,
    pence_divisor,
)

OOS_START, OOS_END = "2011-05-10", "2026-07-02"  # podAC's scored window
MIN_COVERAGE = 0.95
HEADLINE_CAPITAL = 500_000.0
LEG_WEIGHT = 0.25  # |w| of every leg while the book is on (podAC: 1/4 per market)


def _breadth() -> Any:
    path = HERE.parent / "podAC_pension_breadth" / "breadth.py"
    spec = importlib.util.spec_from_file_location("podac_breadth", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _naive_close(b: pd.DataFrame) -> pd.Series:
    s = b.set_index("ts")["close"].astype(float)
    s.index = pd.DatetimeIndex(s.index).tz_convert(None).normalize()
    return s[~s.index.duplicated(keep="last")]


def study_leg(research: pd.Series, lst: Listing, fx: dict[str, pd.Series]) -> dict[str, Any]:
    lo, hi = pd.Timestamp(OOS_START), pd.Timestamp(OOS_END)
    b = load_listing(lst)
    px = _naive_close(b)
    res = research[(research.index >= lo) & (research.index <= hi)]
    win = px[(px.index >= lo) & (px.index <= hi)]
    both = pd.concat({"res": res, "etf": win}, axis=1, join="inner").dropna()
    wk = both.resample("W-FRI").last().pct_change(fill_method=None).dropna()
    dl = both.pct_change(fill_method=None).dropna()
    diff = wk["etf"] - wk["res"]
    bw = b[(pd.DatetimeIndex(b["ts"]).tz_convert(None) >= lo)]
    bw = bw[pd.DatetimeIndex(bw["ts"]).tz_convert(None) <= hi]
    ccy, series = VENUE_CCY[lst.exchange]
    usd_px = bw["close"].to_numpy() / pence_divisor(b, lst.exchange)
    if series is not None:
        f = fx[series]
        d = pd.DatetimeIndex(bw["ts"]).tz_convert(None).normalize()
        usd_px = usd_px / f.reindex(f.index.union(d)).ffill().reindex(d).to_numpy()
    notional = pd.Series(usd_px * bw["volume"].to_numpy())
    med = float(notional.median())
    r_all = px.pct_change(fill_method=None).dropna()
    r_all = r_all[(r_all.index >= lo) & (r_all.index <= hi)]
    return {
        "listing": lst.name,
        "ccy": ccy,
        "first_print": str(px.index.min().date()),
        "last_print": str(px.index.max().date()),
        "coverage_of_research_sessions": round(len(both) / max(len(res), 1), 4),
        "weekly_te_ann": round(float(diff.std() * np.sqrt(52)), 5),
        "weekly_corr": round(float(wk["etf"].corr(wk["res"])), 4),
        "weekly_beta_to_research": round(
            float(np.cov(wk["etf"], wk["res"])[0, 1] / wk["res"].var()), 3
        ),
        "vol_ratio_weekly": round(float(wk["etf"].std() / wk["res"].std()), 3),
        "daily_corr": round(float(dl["etf"].corr(dl["res"])), 4),
        "median_daily_notional_usd_m": round(med / 1e6, 3),
        "zero_volume_day_share": round(float((bw["volume"] == 0).mean()), 4),
        "headline_leg_usd_vs_median_daily_notional": round(HEADLINE_CAPITAL * LEG_WEIGHT / med, 3)
        if med > 0
        else None,
        "abdi_ranaldo_spread_bps": round(abdi_ranaldo_spread_bps(bw), 1),
        "max_abs_daily_ret": round(float(r_all.abs().max()), 4),
        "days_abs_ret_gt_10pct": [str(t.date()) for t in r_all.index[r_all.abs() > 0.10]],
        "eligible": bool(px.index.min() <= lo and len(both) / max(len(res), 1) >= MIN_COVERAGE),
    }


def main() -> int:
    br = _breadth()
    fx = {s: fx_local_per_usd(s) for _, s in VENUE_CCY.values() if s is not None}
    frames = {m: br.load_market(m, "2009-01-01")[0] for m in br.PRIMARY}
    out: dict[str, Any] = {
        "pod": "podAD_pension_exec",
        "ticket": "qs-2ytu.15",
        "window": [OOS_START, OOS_END],
        "rule": "min weekly TE (local ccy) among eligible (first print <= window start, "
        f"coverage >= {MIN_COVERAGE}); same-venue for both legs of a sleeve",
        "legs": {},
        "chosen": {},
    }
    for leg, cands in CANDIDATES.items():
        m = leg.split("_")[0]
        research = frames[m][leg]
        rows = []
        for ex, code in cands:
            try:
                rows.append(study_leg(research, Listing(ex, code), fx))
            except (FileNotFoundError, ValueError, KeyError) as exc:
                rows.append({"listing": f"{ex}/{code}", "eligible": False, "error": str(exc)})
        out["legs"][leg] = rows
        ok = [r for r in rows if r.get("eligible")]
        best = min(ok, key=lambda r: r["weekly_te_ann"]) if ok else None
        out["chosen"][leg] = best["listing"] if best else None
        for r in rows:
            print(leg, json.dumps(r), flush=True)
        print(f"== {leg}: chosen {out['chosen'][leg]}", flush=True)
    (HERE / "results_instrument_study.json").write_text(json.dumps(out, indent=2, default=str))
    print("wrote results_instrument_study.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
