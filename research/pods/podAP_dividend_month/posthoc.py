"""Pod AP post-hoc diagnostic — REPORT-ONLY, 0 trials (no book change, no run_experiment).

Run 2's monthly event table (``eval.monthly_events``) priced each name's month as
``close[month-end M] / close[month-end M-1] - 1``. That ratio spans any NaN cell inside the month
(``clean_panel`` NaNs impossible ticks), so an adjustment artifact the daily engine never books
(``pct_change(fill_method=None)`` -> NaN -> 0 contribution) can enter the monthly table whole.
The pre-2013 / low-yield-tercile spreads (-285 bp, -430 bp per month) were not plausible next to
the engine's own +0.41%/yr gross full path, so this script:

1. recomputes the SAME table with each month's return compounded from the engine's daily returns
   (identical NaN handling to ``VectorEngine``), and re-reports the spread / regime / dose-response
   stats on it;
2. lists the largest gaps between the two monthly prices (the artifacts), for the record.

The pod verdict is read from ``results_us_sp500.json`` (run 2) and is not changed by this file.

    PYTHONPATH=src ~/miniconda3/envs/zc/bin/python research/pods/podAP_dividend_month/posthoc.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "podI_lockup_supply"))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # this pod's eval.py must win

from eval import REGIME_SPLIT, _spread_stats, dose_response, load_real, monthly_events

HERE = Path(__file__).resolve().parent
OOS_START = "2013-04"  # run 2's scored OOS start (results_us_sp500.json oos_span)


def engine_monthly(bundle: dict[str, pd.DataFrame], ev: pd.DataFrame) -> pd.DataFrame:
    """Replace ``ret`` by the month's return compounded from daily engine returns."""
    close = bundle["close"]
    idx = pd.DatetimeIndex(close.index)
    daily = close.pct_change(fill_method=None).fillna(0.0)
    month = idx.tz_convert(None).to_period("M")
    mret = (1.0 + daily).groupby(month).prod() - 1.0  # (month x code)
    out = ev.rename(columns={"ret": "ret_me2me"}).copy()
    out["ret"] = [
        float(mret.at[m, c]) if m in mret.index else np.nan
        for m, c in zip(out["month"], out["code"], strict=True)
    ]
    return out


def _block(ev: pd.DataFrame) -> dict[str, Any]:
    split = pd.Period(REGIME_SPLIT[:7], freq="M")
    oos = pd.Period(OOS_START, freq="M")
    return {
        "full": _spread_stats(ev),
        "pre_2013": _spread_stats(ev[ev["month"] < split]),
        "post_2013": _spread_stats(ev[ev["month"] >= split]),
        "oos_window": _spread_stats(ev[ev["month"] >= oos]),
        "dose_response_full": dose_response(ev),
        "dose_response_oos": dose_response(ev[ev["month"] >= oos]),
    }


def main() -> int:
    bundle, evy, diag = load_real()
    ev = monthly_events(bundle, evy)
    ev2 = engine_monthly(bundle, ev)
    gap = (ev2["ret_me2me"] - ev2["ret"]).abs()
    worst = ev2.assign(gap=gap).sort_values("gap", ascending=False).head(15)
    result = {
        "pod": "podAP_dividend_month",
        "kind": "post-hoc report-only diagnostic (0 trials; verdict unchanged)",
        "diagnostics": diag,
        "n_events": len(ev2),
        "events_where_me2me_differs_from_engine_by_gt_1pct": int((gap > 0.01).sum()),
        "engine_consistent": _block(ev2),
        "largest_me2me_vs_engine_gaps": [
            {
                "month": str(r.month),
                "code": r.code,
                "pred": bool(r.pred),
                "tercile": int(r.tercile),
                "ret_me2me": round(float(r.ret_me2me), 4),
                "ret_engine": round(float(r.ret), 4),
            }
            for r in worst.itertuples()
        ],
    }
    out = HERE / "results_posthoc.json"
    out.write_text(json.dumps(result, indent=2, default=str))
    print(json.dumps({k: result[k] for k in ("n_events", "engine_consistent")}, default=str))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
