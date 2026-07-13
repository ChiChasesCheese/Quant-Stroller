"""ALFRED vintage audit — is the macro overlay's verdict polluted by data revisions?

``macro_risk_state`` (the overlay's decision input) reads three things: the
term spread (UST10Y - UST3M), VIX, and the HYG/LQD credit proxy. All are
*market-observed*; the lookahead risk is that FRED-style sources restate
history, so "today's series" ≠ "what was knowable". This audit measures that
directly on the 2008 crisis window:

1. For each ``macro_risk_state`` input with a FRED id (DGS10, DTB3, VIXCLS):
   value published as of **2008-09-05** (pre-Lehman vintage) vs the latest
   vintage — max/mean absolute revision over the overlapping history, and how
   many *inverted-curve flags* (term_spread < 0, the overlay's sub-signal)
   flip between the two.
2. Counterfactual: **UNRATE** (a heavily revised aggregate the backlog's
   growth-regime axis would use) under the same comparison + a simple
   threshold rule (unemployment above its trailing-12m min + 0.3, Sahm-style)
   to count signal-flip months.

Vintage access: keyless ``alfredgraph.csv`` via ``load_macro(...,
vintage=...)``; latest = vintage dated today (no FRED_API_KEY in .env — the
key would only be needed to *enumerate* all vintage dates).

Usage:  uv run python research/macro_vintage_audit.py     (network: ALFRED)
Findings: research/macro_vintage_audit.md
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.data.macro.ingest import load_macro
from quant.data.macro.store import MacroStore

VINTAGE = "2008-09-05"  # pre-Lehman Friday: what a 2008 strategy actually saw
START = datetime(1990, 1, 1, tzinfo=UTC)
END = datetime(2008, 9, 5, tzinfo=UTC)
CACHE = Path(__file__).parent / "data_cache" / "vintage_audit"


def _series(sid: str, vintage: str) -> pd.Series:
    df = load_macro([sid], START, END, store=MacroStore(root=CACHE), vintage=vintage)
    return df.set_index("date")["value"].sort_index()


def revision_stats(sid: str, latest_vintage: str) -> dict[str, object]:
    old = _series(sid, VINTAGE)
    new = _series(sid, latest_vintage)
    joined = pd.concat([old.rename("old"), new.rename("new")], axis=1).dropna()
    if joined.empty:  # e.g. VIXCLS: no ALFRED vintage that early (endpoint 404)
        return {"n_overlap": 0, "note": "no vintage available at that date"}
    diff = (joined["new"] - joined["old"]).abs()
    return {
        "n_overlap": len(joined),
        "mean_abs_revision": round(float(diff.mean()), 6),
        "max_abs_revision": round(float(diff.max()), 6),
        "pct_revised": round(float((diff > 1e-9).mean()), 4),
    }


def main() -> None:
    today = str(pd.Timestamp.now(tz=UTC).date())
    out: dict[str, object] = {"vintage": VINTAGE, "latest_vintage": today}

    # 1. the actual macro_risk_state inputs (term-spread legs + VIX)
    for sid in ("UST10Y", "UST3M", "VIX"):
        out[sid] = revision_stats(sid, today)

    # inverted-curve flag flips: the overlay sub-signal, vintage vs revised
    spread_old = _series("UST10Y", VINTAGE) - _series("UST3M", VINTAGE)
    ust10_new, ust3_new = _series("UST10Y", today), _series("UST3M", today)
    spread_new = (ust10_new - ust3_new).dropna()
    both = pd.concat(
        [(spread_old < 0).rename("old"), (spread_new < 0).rename("new")], axis=1
    ).dropna()
    out["inverted_curve_flag"] = {
        "n_days": len(both),
        "n_flag_flips": int((both["old"] != both["new"]).sum()),
    }

    # 2. counterfactual: UNRATE (revised aggregate) + threshold-rule flips
    out["UNRATE"] = revision_stats("UNRATE", today)
    un_old, un_new = _series("UNRATE", VINTAGE), _series("UNRATE", today)

    def rising(u: pd.Series) -> pd.Series:
        return u > u.rolling(12, min_periods=12).min() + 0.3

    flags = pd.concat([rising(un_old).rename("old"), rising(un_new).rename("new")], axis=1)
    flags = flags.loc["2000":].dropna()
    out["unrate_rising_rule"] = {
        "window": "2000-01 .. 2008-08 (monthly)",
        "n_months": len(flags),
        "n_flips": int((flags["old"] != flags["new"]).sum()),
        "pct_flips": round(float((flags["old"] != flags["new"]).mean()), 4),
    }

    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
