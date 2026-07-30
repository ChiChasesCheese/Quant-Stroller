"""qs-z2m8 — overnight_etf dual-gate re-adjudication under true ``cost_profile``.

The ledger's sole prior PASS (``overnight_anom_ts_etf_w40_c0``) cleared research at
**zero** cost. Paper-track after qs-6b3 (live path charges measured cost) showed
Sharpe 0.76→0.40. This script re-runs both gates with yaml/cost_profiles costs:

1. **Research** — ``run_experiment`` on the champion w=40 overnight-momentum gate,
   baking round-trip ``2 * cost_bps(us.stock, scenario)`` into the synthetic overnight
   close (same causal accounting as ``overnight_anomaly_e2e.py``). Scenarios =
   book ``aggressive`` + yaml default ``central``. Academic 5bps is NOT the primary
   arm (already REJECT in ledger as ``*_c5``).
2. **Execution** — ``run_track(overnight_etf_book())`` on basis-consistent marks from
   the fornax raw store (adjusted open/close already aligned in raw US EOD).

Family stays ``overnight_anom_ts_etf``; ``use_ledger_trials=True`` so DSR charges the
prior 12-arm sweep (honest cum_trials).

Run on fornax (needs raw US EOD):

    scripts/fornax 'python research/overnight_etf_truecost_e2e.py'
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.core.cost_model import cost_bps, cost_profile, default_cost_scenario
from quant.data.raw import raw_ohlcv_panels
from quant.execution.protections import default_live_protections
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot, family_history, load_ledger
from quant.papertrack import run_track
from quant.papertrack.books import OVERNIGHT_ETF_SYMS, overnight_etf_book

FAMILY = "overnight_anom_ts_etf"
WINDOW = 40  # champion lookback (sole prior PASS at c0)
MARKET = "us.stock"
# Primary arms = measured cost_profile scenarios (not academic 5bps).
SCENARIOS = ("aggressive", "central")
START = datetime(2004, 1, 1, tzinfo=UTC)
END = datetime(2026, 7, 13, tzinfo=UTC)
LEDGER = LedgerRoot.canonical()
OUT_JSON = Path("research/overnight_etf_truecost_results.json")
NOTE_PATH = Path("research/paper_track/overnight_etf/truecost_adjudication.txt")


def _load_ohlc() -> tuple[pd.DataFrame, pd.DataFrame]:
    panels = raw_ohlcv_panels("US", list(OVERNIGHT_ETF_SYMS), start=START, end=END)
    o = panels["open"][list(OVERNIGHT_ETF_SYMS)].sort_index().dropna(how="any")
    c = panels["close"][list(OVERNIGHT_ETF_SYMS)].sort_index().dropna(how="any")
    common = o.index.intersection(c.index)
    return o.loc[common], c.loc[common]


def _overnight(o: pd.DataFrame, c: pd.DataFrame) -> pd.DataFrame:
    return (o / c.shift(1) - 1.0).replace([np.inf, -np.inf], np.nan)


def _signal_fn(window: int):
    def signal_fn(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        overnight = bundle["overnight"]
        close = bundle["close"]
        mom = overnight.rolling(window, min_periods=window).sum()
        w = (mom > 0.0).astype(float)
        return w.reindex(index=close.index, columns=close.columns).fillna(0.0)

    return signal_fn


def research_gate(
    overnight_panel: pd.DataFrame,
    *,
    scenario: str,
    fee_per_side_bps: float,
    n_trials: int,
) -> dict[str, float | str | int]:
    """Bake overnight round-trip cost into synth close; harness fee_bps=0 (no double-count)."""
    fee_frac = 2.0 * fee_per_side_bps / 10_000.0
    net = overnight_panel.fillna(0.0) - fee_frac
    synth_close = (1.0 + net).cumprod()
    bundle = {"close": synth_close, "overnight": overnight_panel.fillna(0.0)}
    exp_id = f"overnight_anom_ts_etf_w{WINDOW}_{scenario}"
    res = run_experiment(
        _signal_fn(WINDOW),
        bundle,
        family=FAMILY,
        stack="alpha",
        market=MARKET,
        lookback=WINDOW,
        holding=1,
        n_trials=n_trials,
        ledger_root=LEDGER,
        periods_per_year=252,
        fee_bps=0.0,  # cost baked into overnight synth (2 sides / held day)
        exp_id=exp_id,
        use_ledger_trials=True,
    )
    dsr = next((g for g in res.gates if g.name == "deflated_sharpe"), None)
    # harness writes n_trials_effective to the ledger row (not ExperimentResult.detail)
    led = load_ledger(LEDGER)
    row = led.loc[led["exp_id"] == exp_id].iloc[-1] if not led.empty else None
    n_eff = int(row["n_trials_effective"]) if row is not None else int(n_trials)
    return {
        "exp_id": exp_id,
        "scenario": scenario,
        "fee_per_side_bps": fee_per_side_bps,
        "verdict": res.verdict,
        "sharpe": float(res.sharpe),
        "max_dd": float(res.detail.get("max_dd", float("nan"))),
        "dsr_prob": float(dsr.detail.get("prob", float("nan"))) if dsr else float("nan"),
        "n_trials": int(n_trials),
        "n_trials_effective": n_eff,
        "gates_failed": ",".join(g.name for g in res.gates if g.severity.value == "fail"),
    }


def _marks_from_raw(o: pd.DataFrame, c: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Raw US EOD on fornax is already split/div adjusted on both open and close."""
    return {"open": o.copy(), "close": c.copy()}


def execution_gate(o: pd.DataFrame, c: pd.DataFrame) -> dict[str, float | str]:
    """LiveEngine paper-track — same book spec as production (aggressive cost_scenario)."""
    spec = overnight_etf_book()
    assert spec.cost_scenario == "aggressive"
    res = run_track(
        spec,
        panel=_marks_from_raw(o, c),
        manager=default_live_protections(),
        out_root=Path("research/paper_track"),
    )
    m, rc = res.metrics, res.reconcile
    return {
        "book": spec.name,
        "cost_scenario": spec.cost_scenario,
        "expected_one_way_bps": float(cost_bps(MARKET, spec.cost_scenario)),
        "live_sharpe": float(m.sharpe),
        "live_cagr": float(m.cagr),
        "live_max_dd": float(m.max_drawdown),
        "paper_sharpe": float(rc.paper_sharpe),
        "reconcile_live_sharpe": float(rc.live_sharpe),
        "mean_drift": float(rc.mean_drift),
        "sharpe_decay": float(rc.sharpe_decay),
        "correlation": float(rc.correlation),
        "tracking_error": float(rc.tracking_error),
        "execution_passed": bool(m.sharpe >= 0.0 and np.isfinite(m.sharpe)),
    }


def adjudicate(
    research_rows: list[dict[str, float | str | int]],
    execution: dict[str, float | str],
) -> dict[str, object]:
    """Confirmed = research PASS on the book scenario (aggressive) AND execution ok.

    Central is a stress arm (yaml default); it does not soften the book-scenario gate.
    """
    by_sc = {str(r["scenario"]): r for r in research_rows}
    aggr = by_sc["aggressive"]
    research_ok = aggr["verdict"] == "PASS"
    exec_ok = bool(execution.get("execution_passed"))
    confirmed = bool(research_ok and exec_ok)
    # Keep promoted identity only if confirmed under true cost.
    dsr = float(aggr["dsr_prob"])
    dsr_txt = f"{dsr:.3f}" if dsr >= 1e-3 else "~0"
    return {
        "verdict": "PASS" if confirmed else "REJECT",
        "confirmed": confirmed,
        "research_aggressive": aggr["verdict"],
        "research_central": by_sc.get("central", {}).get("verdict"),
        "execution_passed": exec_ok,
        "reason": (
            "dual-gate cleared under cost_profile"
            if confirmed
            else (
                f"research@{aggr['verdict']} (Sharpe {float(aggr['sharpe']):+.2f}, "
                f"DSR {dsr_txt}, "
                f"n_eff={aggr['n_trials_effective']}); "
                f"execution live_sharpe={float(execution['live_sharpe']):+.2f}, "
                f"mean_drift={float(execution['mean_drift']):+.2%}/yr — "
                "prior c0 PASS does not survive measured cost"
            )
        ),
    }


def main() -> None:
    profile = cost_profile(MARKET)
    yaml_default = default_cost_scenario(MARKET)
    print(f"[qs-z2m8] market={MARKET} yaml.default_scenario={yaml_default}")
    print(
        "  cost_profile one-way bps: "
        + ", ".join(
            f"{s}={profile.one_way_bps(s):.2f}" for s in ("aggressive", "central", "conservative")
        )
    )
    prior, sr_std = family_history(LEDGER, FAMILY)
    print(f"  family={FAMILY} prior_trials={prior} sr_std={sr_std}")

    o, c = _load_ohlc()
    overnight = _overnight(o, c)
    print(f"[data] {len(c)} bars x {list(c.columns)}  {c.index[0].date()} -> {c.index[-1].date()}")

    n_trials = len(SCENARIOS)  # this session's new arms; ledger unions prior
    research_rows: list[dict[str, float | str | int]] = []
    print(f"\n[research] run_experiment w={WINDOW} n_trials={n_trials} (use_ledger_trials)")
    for scenario in SCENARIOS:
        fee = cost_bps(MARKET, scenario)
        row = research_gate(overnight, scenario=scenario, fee_per_side_bps=fee, n_trials=n_trials)
        research_rows.append(row)
        print(
            f"  {scenario:12s} fee/side={fee:5.2f}bps  verdict={row['verdict']:<6s} "
            f"Sharpe {float(row['sharpe']):+.2f}  DSR {float(row['dsr_prob']):.3f}  "
            f"n_eff={row['n_trials_effective']}  failed={row['gates_failed'] or '-'}"
        )

    print("\n[execution] paper-track overnight_etf_book (aggressive cost_scenario)")
    execution = execution_gate(o, c)
    print(
        f"  live Sharpe {float(execution['live_sharpe']):+.2f}  "
        f"CAGR {float(execution['live_cagr']):+.2%}  "
        f"MaxDD {float(execution['live_max_dd']):.2%}"
    )
    print(
        f"  reconcile: paper={float(execution['paper_sharpe']):.2f}  "
        f"live={float(execution['reconcile_live_sharpe']):.2f}  "
        f"decay={float(execution['sharpe_decay']):+.2f}  "
        f"mean_drift={float(execution['mean_drift']):+.2%}/yr  "
        f"corr={float(execution['correlation']):.3f}"
    )

    decision = adjudicate(research_rows, execution)
    print(f"\n[adjudication] {decision['verdict']}  confirmed={decision['confirmed']}")
    print(f"  {decision['reason']}")

    # Gross overnight basket (context only)
    basket = overnight.mean(axis=1).dropna()
    gross = compute_metrics((1.0 + basket.fillna(0.0)).cumprod())
    payload = {
        "ticket": "qs-z2m8",
        "as_of": str(END.date()),
        "market": MARKET,
        "yaml_default_scenario": yaml_default,
        "cost_profile_one_way_bps": {
            s: profile.one_way_bps(s) for s in ("aggressive", "central", "conservative")
        },
        "family": FAMILY,
        "prior_trials": prior,
        "window": WINDOW,
        "gross_overnight_basket": {"sharpe": gross.sharpe, "cagr": gross.cagr},
        "research": research_rows,
        "execution": execution,
        "adjudication": decision,
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2, default=str))
    NOTE_PATH.parent.mkdir(parents=True, exist_ok=True)
    NOTE_PATH.write_text(
        "\n".join(
            [
                f"as_of={END.date()}  book=overnight_etf  ticket=qs-z2m8",
                f"verdict={decision['verdict']}  confirmed={decision['confirmed']}",
                f"research_aggressive={decision['research_aggressive']}  "
                f"research_central={decision['research_central']}",
                f"live_sharpe={float(execution['live_sharpe']):.4f}  "
                f"mean_drift={float(execution['mean_drift']):.4f}  "
                f"paper_sharpe={float(execution['paper_sharpe']):.4f}",
                f"reason={decision['reason']}",
                "",
            ]
        )
    )
    print(f"\n[persisted] {OUT_JSON}  {NOTE_PATH}")


if __name__ == "__main__":
    main()
