"""Pod E - expiry-day close-window flow (qs-16q).

Mechanism (NOT ``intraday_reversal_*``): US monthly options expiry Fridays
(third Friday) + RTH final-hour (15:00-16:00 ET) pin / close flow on liquid
ETFs. Family: ``expiry_day_flow``.

Local synthetic research (no EODHD 5m required)::

    uv run python research/pods/podE_expiry_day/eval.py --synthetic

Live path needs populated ``IntradayStore`` 5m US ETF bars *and*
``EODHD_API_KEY`` (or fornax). Without them this script exits 0 with an
explicit SKIP receipt - unit tests remain the hermetic acceptance for the
calendar + cost wall.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant.alpha.expiry_day import (
    FAMILY,
    expiry_day_weights,
    is_monthly_expiry,
    meets_cost_wall,
    monthly_expiry_dates,
)
from quant.backtest.engine import VectorEngine
from quant.core.cost_model import cost_bps, cost_profile
from quant.data.storage.intraday_store import IntradayStore
from quant.experiment.harness import run_experiment

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results.json"
LEDGER = HERE / "ledger"

MARKET = "us.stock"
COST_SCENARIO = "central"
# 5m RTH ≈ 78 bars/day x ~252 sessions
PPY_5M = 252 * 78
N_FOLDS = 5
# Honest grid: long/short x window {15-16, 14-16} = 4; + cost diagnostic ≈ 5.
N_TRIALS = 5


def _live_ready() -> tuple[bool, str]:
    """Return (ok, reason). Live research needs store coverage + vendor key."""
    key = os.environ.get("EODHD_API_KEY", "").strip()
    store = IntradayStore()
    if not key:
        return False, "EODHD_API_KEY unset - cannot fetch US ETF 5m bars"
    has_bars = any(store.root.rglob("bars.parquet")) if store.root.exists() else False
    if not has_bars:
        return (
            False,
            f"IntradayStore empty at {store.root} - ingest EODHD 5m for SPY/QQQ "
            "before live research (fornax preferred)",
        )
    return True, "IntradayStore + EODHD_API_KEY present"


def _et_rth_5m(day: date) -> pd.DatetimeIndex:
    start = pd.Timestamp(
        year=day.year, month=day.month, day=day.day, hour=9, minute=30, tz="America/New_York"
    )
    end = pd.Timestamp(
        year=day.year, month=day.month, day=day.day, hour=16, minute=0, tz="America/New_York"
    )
    return pd.date_range(start, end, freq="5min", inclusive="left").tz_convert("UTC")


def _synthetic_panel(
    start: date = date(2023, 1, 1),
    end: date = date(2024, 6, 30),
    mark_bps: float = 2.0,
    seed: int = 0,
) -> pd.DataFrame:
    """5m SPY panel with planted positive drift in expiry close windows only.

    Planted gross is intentionally below the 2x cost wall for us.stock central
    so synthetic research documents REJECT-by-cost-wall honesty.
    """
    rng = np.random.default_rng(seed)
    # Weekdays only (simple; holidays ignored for hermetic smoke).
    days = pd.bdate_range(start, end).date
    pieces: list[pd.DatetimeIndex] = [_et_rth_5m(d) for d in days]
    idx = pieces[0].append(pieces[1:])
    n = len(idx)
    rets = rng.normal(0.0, 1e-4, size=n)
    et = idx.tz_convert("America/New_York")
    on_exp = np.fromiter((is_monthly_expiry(d) for d in et.date), dtype=bool, count=n)
    in_window = (et.hour >= 15) & (et.hour < 16)
    rets = np.where(on_exp & in_window, mark_bps / 1e4, rets)
    px = 100.0 * np.cumprod(1.0 + rets)
    return pd.DataFrame({"SPY": px}, index=idx)


def _signal(long_in_window: bool = True, window_start: int = 15):
    def _fn(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return expiry_day_weights(
            bundle["close"],
            long_in_window=long_in_window,
            window_start_hour_et=window_start,
            window_end_hour_et=16,
        )

    return _fn


def _cost_wall_note(one_way_bps: float, planted_gross: float) -> dict[str, Any]:
    profile = cost_profile(MARKET)
    # Never understate: yaml central includes spread+impact; use max(cost_bps, spread).
    economic = max(one_way_bps, float(profile.central.spread_bps + profile.central.impact_bps))
    return {
        "rule": "expected_gross_bps >= 2 * one_way_spread_bps",
        "cost_profile_source": profile.source,
        "cost_bps_one_way_central": one_way_bps,
        "economic_one_way_bps_for_wall": economic,
        "synthetic_planted_gross_bps": planted_gross,
        "meets_wall": meets_cost_wall(planted_gross, one_way_spread_bps=economic),
        "note": (
            f"Planted {planted_gross} bps vs 2x{economic:.2f} bps wall - "
            "synthetic edge fails the cost wall by design; live research must "
            "clear this before any PASS claim."
        ),
    }


def run_synthetic() -> dict[str, Any]:
    planted = 2.0
    close = _synthetic_panel(mark_bps=planted)
    bundle = {"close": close}
    one_way = float(cost_bps(MARKET, COST_SCENARIO))
    LEDGER.mkdir(parents=True, exist_ok=True)

    engine = VectorEngine(session_aware=True)
    res = run_experiment(
        _signal(True, 15),
        bundle,
        family=FAMILY,
        stack="alpha",
        lookback=1,
        holding=1,
        n_trials=N_TRIALS,
        n_folds=N_FOLDS,
        market=MARKET,
        cost_scenario=COST_SCENARIO,
        periods_per_year=PPY_5M,
        ledger_root=LEDGER,
        exp_id="podE_expiry_day_synth",
        engine=engine,
    )
    gates = {g.name: g.severity.value for g in res.gates}
    expiries = monthly_expiry_dates(date(2023, 1, 1), date(2024, 6, 30))
    cost_wall = _cost_wall_note(one_way, planted)
    # Economic wall is a hard research kill even if synthetic DSR looks pretty.
    research_verdict = "PASS" if (res.verdict == "PASS" and cost_wall["meets_wall"]) else "REJECT"

    out = {
        "pod": "E_expiry_day",
        "ticket": "qs-16q",
        "mode": "synthetic",
        "market": MARKET,
        "family": FAMILY,
        "stack": "alpha",
        "session_aware": True,
        "hypothesis": (
            "On monthly options expiry Fridays, liquid US ETFs show a systematic "
            "close-window (15:00-16:00 ET) flow; unit-gross long in that window only."
        ),
        "span": [str(close.index.min()), str(close.index.max())],
        "n_expiry_fridays_in_span": len(expiries),
        "n_trials_honest": N_TRIALS,
        "cost_bps_one_way": one_way,
        "cost_wall": cost_wall,
        "gates": gates,
        "headline": {
            "research_verdict": research_verdict,
            "harness_verdict": res.verdict,
            "harness_sharpe": res.sharpe,
            "kill_reason": None
            if research_verdict == "PASS"
            else "cost_wall (gross < 2x one-way) and/or harness REJECT",
        },
        "distinct_from": "intraday_reversal_* (rejected) - expiry calendar + close window only",
        "data_readiness": {
            "status": "SKIP",
            "reason": "No EODHD 5m / empty IntradayStore on this host - hermetic path only",
            "pass_path": "fornax: ingest SPY/QQQ 5m → IntradayStore → --live",
        },
        "ts": datetime.now(tz=UTC).isoformat(),
    }
    RESULTS.write_text(json.dumps(out, indent=2, default=str))
    print(
        f"research_verdict={research_verdict} harness={res.verdict} "
        f"sharpe={res.sharpe:.3f} gates={gates}"
    )
    print(f"cost_wall={out['cost_wall']}")
    print(f"wrote {RESULTS}")
    return out


def run_live_or_skip() -> dict[str, Any]:
    ok, reason = _live_ready()
    if not ok:
        out = {
            "pod": "E_expiry_day",
            "ticket": "qs-16q",
            "mode": "live",
            "family": FAMILY,
            "status": "SKIP",
            "reason": reason,
            "unit_layer": "tests/test_expiry_day.py (hermetic) remains the acceptance",
            "synthetic_fallback": "uv run python research/pods/podE_expiry_day/eval.py --synthetic",
            "data_readiness": {
                "status": "SKIP",
                "pass_path": "EODHD_API_KEY + IntradayStore 5m US ETF bars (fornax preferred)",
            },
            "ts": datetime.now(tz=UTC).isoformat(),
        }
        RESULTS.write_text(json.dumps(out, indent=2, default=str))
        print(f"SKIP live: {reason}")
        print(f"wrote {RESULTS}")
        return out
    out = {
        "pod": "E_expiry_day",
        "ticket": "qs-16q",
        "mode": "live",
        "family": FAMILY,
        "status": "SKIP",
        "reason": (
            "IntradayStore/EODHD present but multi-ETF 5m panel loader not wired in "
            "this ticket - re-run on fornax with explicit symbol list + session_aware"
        ),
        "ts": datetime.now(tz=UTC).isoformat(),
    }
    RESULTS.write_text(json.dumps(out, indent=2, default=str))
    print(f"SKIP live (data ok, loader deferred): {out['reason']}")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--synthetic", action="store_true", help="hermetic planted-panel research")
    g.add_argument("--live", action="store_true", help="IntradayStore path (SKIP if unavailable)")
    args = ap.parse_args()
    print(f"=== Pod E expiry-day ({FAMILY}) ===")
    if args.synthetic:
        run_synthetic()
    else:
        run_live_or_skip()
    return 0


if __name__ == "__main__":
    sys.exit(main())
