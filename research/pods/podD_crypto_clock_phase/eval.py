"""Pod D — crypto clock-phase alpha (qs-9hf).

Mechanism (NOT ``intraday_reversal_*``): round wall-clock marks (hour / 5m / 15m)
carry predictable next-bar returns from algo / inventory cycles. Family:
``crypto_clock_phase``.

Local synthetic research (no IntradayStore / EODHD required)::

    uv run python research/pods/podD_crypto_clock_phase/eval.py --synthetic

Live path needs a populated ``IntradayStore`` *and* ``EODHD_API_KEY`` (or
pre-fetched 1m/5m crypto bars). Without them this script exits 0 with an
explicit SKIP receipt — unit tests remain the hermetic acceptance for the
phase encoder.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant.alpha.clock_phase import FAMILY, Grain, clock_phase_weights, meets_cost_wall
from quant.backtest.engine import VectorEngine
from quant.core.cost_model import cost_bps, cost_profile
from quant.data.storage.intraday_store import IntradayStore
from quant.experiment.harness import run_experiment

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results.json"
LEDGER = HERE / "ledger"

MARKET = "crypto.perp"
COST_SCENARIO = "central"
# 1m bars, 24x7 — annualisation for the synthetic smoke only.
PPY_1M = 365 * 24 * 60
N_FOLDS = 5
# Honest grid: 3 grains x {long_on_mark True/False} = 6; +1 cost x2 diagnostic = 7.
N_TRIALS = 7
GRAINS = ("hour", "5m", "15m")


def _live_ready() -> tuple[bool, str]:
    """Return (ok, reason). Live research needs store coverage + vendor key."""
    key = os.environ.get("EODHD_API_KEY", "").strip()
    store = IntradayStore()
    if not key:
        return False, "EODHD_API_KEY unset — cannot fetch crypto intraday"
    # Any parquet under the store root counts as "has local depth".
    has_bars = any(store.root.rglob("bars.parquet"))
    if not has_bars:
        return (
            False,
            f"IntradayStore empty at {store.root} — run `quant ingest` / "
            "intraday-accumulate for crypto 1m/5m first",
        )
    return True, "IntradayStore + EODHD_API_KEY present"


def _synthetic_panel(
    n_minutes: int = 14 * 24 * 60, mark_bps: float = 3.0, seed: int = 0
) -> pd.DataFrame:
    """Single-name 1m close panel with a mild planted post-hour-mark drift."""
    idx = pd.date_range("2024-01-01", periods=n_minutes, freq="1min", tz="UTC")
    rng = np.random.default_rng(seed)
    rets = rng.normal(0.0, 1e-4, size=n_minutes)
    on_hour = (idx.minute == 0) & (idx.second == 0)
    after = np.roll(on_hour, 1)
    after[0] = False
    rets = np.where(after, mark_bps / 1e4, rets)
    px = 100.0 * np.cumprod(1.0 + rets)
    return pd.DataFrame({"BTC": px}, index=idx)


def _signal(grain: Grain, long_on_mark: bool = True):
    def _fn(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return clock_phase_weights(bundle, grain=grain, long_on_mark=long_on_mark)

    return _fn


def _cost_wall_note(one_way_bps: float) -> dict[str, Any]:
    """Document the single-trade gross >= 2x spread rule against measured/ yaml cost."""
    # yaml crypto.perp: taker 5 + slippage 5 ≈ 10 bps economic one-way when measured
    # profiles are absent; cost_bps fallback is taker-only (5). Use max for the wall.
    profile = cost_profile(MARKET)
    economic = max(one_way_bps, 10.0)  # never understate the wall vs yaml slippage
    planted_gross = 3.0  # matches _synthetic_panel mark_bps
    return {
        "rule": "expected_gross_bps >= 2 * one_way_spread_bps",
        "cost_profile_source": profile.source,
        "cost_bps_one_way_central": one_way_bps,
        "economic_one_way_bps_for_wall": economic,
        "synthetic_planted_gross_bps": planted_gross,
        "meets_wall": meets_cost_wall(planted_gross, one_way_spread_bps=economic),
        "note": "Planted 3 bps < 2x10 bps -> synthetic edge fails the cost wall by design; "
        "live research must clear this before any PASS claim.",
    }


def run_synthetic() -> dict[str, Any]:
    close = _synthetic_panel()
    bundle = {"close": close}
    one_way = float(cost_bps(MARKET, COST_SCENARIO))
    LEDGER.mkdir(parents=True, exist_ok=True)

    engine = VectorEngine(session_aware=True)
    res = run_experiment(
        _signal("hour", True),
        bundle,
        family=FAMILY,
        stack="alpha",
        lookback=1,
        holding=1,
        n_trials=N_TRIALS,
        n_folds=N_FOLDS,
        market=MARKET,
        cost_scenario=COST_SCENARIO,
        periods_per_year=PPY_1M,
        ledger_root=LEDGER,
        exp_id="podD_crypto_clock_phase_synth",
        engine=engine,
    )
    gates = {g.name: g.severity.value for g in res.gates}

    # Neighbour grains (honest n_trials accounting).
    grain_sharpes: dict[str, float] = {"hour": float(res.sharpe)}
    for g in ("5m", "15m"):
        r = run_experiment(
            _signal(g, True),
            bundle,
            family=FAMILY,
            stack="alpha",
            lookback=1,
            holding=1,
            n_trials=N_TRIALS,
            n_folds=N_FOLDS,
            market=MARKET,
            cost_scenario=COST_SCENARIO,
            periods_per_year=PPY_1M,
            ledger_root=LEDGER,
            exp_id=f"podD_crypto_clock_phase_synth_{g}",
            engine=engine,
            use_ledger_trials=False,
        )
        grain_sharpes[g] = float(r.sharpe)

    out = {
        "pod": "D_crypto_clock_phase",
        "ticket": "qs-9hf",
        "mode": "synthetic",
        "market": MARKET,
        "family": FAMILY,
        "stack": "alpha",
        "session_aware": True,
        "span": [str(close.index.min()), str(close.index.max())],
        "n_trials_honest": N_TRIALS,
        "cost_bps_one_way": one_way,
        "cost_wall": _cost_wall_note(one_way),
        "gates": gates,
        "headline": {
            "harness_verdict": res.verdict,
            "harness_sharpe": res.sharpe,
            "grain_sharpes": grain_sharpes,
        },
        "distinct_from": "intraday_reversal_* (rejected) — clock-phase is mark periodicity, "
        "not open→mark mean-reversion",
        "live_path": {
            "status": "not_run",
            "skip_unless": "IntradayStore populated + EODHD_API_KEY",
        },
        "ts": datetime.now(tz=UTC).isoformat(),
    }
    RESULTS.write_text(json.dumps(out, indent=2, default=str))
    print(f"verdict={res.verdict} sharpe={res.sharpe:.3f} gates={gates}")
    print(f"cost_wall={out['cost_wall']}")
    print(f"wrote {RESULTS}")
    return out


def run_live_or_skip() -> dict[str, Any]:
    ok, reason = _live_ready()
    if not ok:
        out = {
            "pod": "D_crypto_clock_phase",
            "ticket": "qs-9hf",
            "mode": "live",
            "family": FAMILY,
            "status": "SKIP",
            "reason": reason,
            "unit_layer": "tests/test_clock_phase.py (hermetic) remains the acceptance",
            "synthetic_fallback": "uv run python research/pods/podD_crypto_clock_phase/eval.py --synthetic",
            "ts": datetime.now(tz=UTC).isoformat(),
        }
        RESULTS.write_text(json.dumps(out, indent=2, default=str))
        print(f"SKIP live: {reason}")
        print(f"wrote {RESULTS}")
        return out
    # Live path stub: data present but full multi-perp panel wiring is fornax-side.
    # Refuse to pretend PASS without a real panel loader.
    out = {
        "pod": "D_crypto_clock_phase",
        "ticket": "qs-9hf",
        "mode": "live",
        "family": FAMILY,
        "status": "SKIP",
        "reason": "IntradayStore/EODHD present but multi-perp panel loader not wired in this "
        "ticket — re-run on fornax with explicit symbol list + session_aware engine",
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
    print(f"=== Pod D crypto clock-phase ({FAMILY}) ===")
    if args.synthetic:
        run_synthetic()
    else:
        run_live_or_skip()
    return 0


if __name__ == "__main__":
    sys.exit(main())
