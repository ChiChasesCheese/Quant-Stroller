"""The TRADABLE trend book with turnover fixed — does 0.139 survive true monthly rebalancing?

    scripts/fornax 'PYTHONPATH=src python research/tradable_tsmom_true_monthly_e2e.py'

Why this is the experiment that matters
--------------------------------------
The campaign's two-stage design for trend is: **deep history establishes that the premium exists**
(`deep_macro_trend_e2e.py`: 53-year OOS, net Sharpe 0.42 vs a 0.342 bar — PASS), and **the tradable
window establishes whether we can harvest it**. Stage two is the ledger's original
`multiasset_tsmom` row: 12 ETFs, Sharpe **0.139**, REJECT. That number is what keeps trend out of
dry-run, so it is the one number worth re-measuring rather than re-arguing.

And it needs re-measuring, because it was produced by the same construction bug §6f found in the
breadth study: `research/multiasset_tsmom_e2e.py`'s signal recomputes its inverse-vol weights
**every bar** while passing `holding=21` to the engine — a book that *declares* monthly rebalancing
and *runs* daily. On the index panel that cost **0.19 of Sharpe** (gross 0.296 -> net 0.105 at 3bps,
23.9x annual turnover). If the same drag is present here, the tradable trend book's honest number is
not 0.139.

This is a bug fix re-run, not a new hypothesis: same universe, same published signal, same costs —
only the rebalancing is now what it always claimed to be. Charged cumulatively all the same.

The pre-registration
--------------------
**Universe** — the **same twelve ETFs the prior run used**, verbatim, no re-selection:
SPY QQQ EFA EEM TLT IEF LQD GLD SLV DBC USO VNQ. Read from the raw US zone rather than Yahoo (same
instruments, better provenance, and the same reader the rest of the campaign used).

**Signal** — Moskowitz-Ooi-Pedersen 12-1 time-series momentum, inverse-vol scaled, gross
normalized: identical to the prior run except **the weights are held for 21 bars**. Implemented by
sampling the target book every 21st bar and holding it — so "monthly" is a property of the weights,
not a hint to the engine.

**Both arms are run**: the daily-drifting original and the true-monthly fix, so the turnover
difference is measured rather than asserted. The original is registered as
``arm="control"`` — it is the thing being improved on, not a second candidate.

**Costs** — 3 bps per unit turnover, unchanged from the prior run so the comparison is clean.

What would make this a dry-run candidate
----------------------------------------
Nothing here changes the bar: at ~19-22 years of ETF history and this family's cumulative trial
count, the gate wants roughly 0.5-0.7. A true-monthly Sharpe that lands there would make the
tradable proxy a genuine candidate and unblock the papertrack step trend has been waiting on. A
Sharpe that merely improves from 0.139 to, say, 0.3 would say the turnover bug was real and the
signal still is not enough — which is a REJECT with a much clearer cause than the one on record.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.data.panel import cross_market_close_panel
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot, family_history
from quant.experiment.stats import breakeven_sharpe

FAMILY = "multiasset_tsmom"
LEDGER = LedgerRoot.canonical()
OUT_JSON = Path("research/tradable_tsmom_true_monthly_results.json")

#: The prior run's twelve ETFs, verbatim — re-selecting would be a hidden search dimension.
ETFS = ["SPY", "QQQ", "EFA", "EEM", "TLT", "IEF", "LQD", "GLD", "SLV", "DBC", "USO", "VNQ"]
LOOKBACK, VOL_WINDOW, HOLD_BARS = 252, 63, 21
FEE_BPS = 3.0


def _target_book(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """MOP-2012 target weights, recomputed every bar (the shape both arms start from)."""
    c = bundle["close"]
    traded = bundle["traded"].astype(bool)
    trend = np.sign(c.shift(1) / c.shift(1 + LOOKBACK) - 1.0)
    vol = (
        c.pct_change(fill_method=None)
        .where(traded)
        .rolling(VOL_WINDOW, min_periods=VOL_WINDOW // 2)
        .std()
        .shift(1)
    )
    w = trend / vol.replace(0.0, np.nan)
    w = w.where(np.isfinite(w))
    return w.div(w.abs().sum(axis=1).replace(0.0, np.nan), axis=0).fillna(0.0)


def tsmom_daily_drift(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """The control: weights recomputed every bar. `holding=21` never pinned them."""
    return _target_book(bundle)


def tsmom_true_monthly(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """The fix: sample the target book every 21st bar and HOLD it.

    Monthly becomes a property of the weights instead of a hint to the engine. Causal by
    construction — each held block is the book that was computable at its own start.
    """
    target = _target_book(bundle)
    keep = np.zeros(len(target), dtype=bool)
    keep[::HOLD_BARS] = True
    return target.where(pd.Series(keep, index=target.index), other=np.nan).ffill().fillna(0.0)


def main() -> None:
    close, traded, audit = cross_market_close_panel(ETFS, exchange="US", min_years=5.0)
    if close.empty:
        raise SystemExit(
            "the US raw zone is not archived on this host — run on fornax "
            "(scripts/fornax 'PYTHONPATH=src python research/tradable_tsmom_true_monthly_e2e.py')"
        )
    print("=== tradable universe (the prior run's twelve ETFs, verbatim) ===")
    for code, info in audit.items():
        state = f"{info['years']:5.1f}y  {info['start']}" if info.get("kept") else "DROPPED"
        print(f"  {code:6} {state}  {info.get('reason', info.get('audit', ''))}")
    print(
        f"\npanel {close.shape}  {close.index[0].date()} -> {close.index[-1].date()}  "
        f"({len(close) / 252:.1f}y)"
    )

    prior, sr_std = family_history(LEDGER, FAMILY)
    print(f"\nfamily {FAMILY!r} prior charge: {prior} trials (realized SR std {sr_std})")

    bundle = {"close": close, "traded": traded.astype(float)}
    results: dict[str, object] = {}
    for tag, fn, arm in (
        ("daily_drift", tsmom_daily_drift, "control"),
        ("true_monthly", tsmom_true_monthly, "strategy"),
    ):
        res = run_experiment(
            fn,
            bundle,
            family=FAMILY,
            arm=arm,
            lookback=LOOKBACK + VOL_WINDOW,
            holding=HOLD_BARS,
            n_trials=1,
            fee_bps=FEE_BPS,
            periods_per_year=252,
            ledger_root=LEDGER,
            exp_id=f"tradable_tsmom_{tag}",
            use_ledger_trials=True,
        )
        oos = res.detail["oos_returns"]
        row = {
            "verdict": res.verdict,
            "sharpe": float(res.sharpe),
            "turnover_ann": float(res.detail.get("turnover_ann", float("nan"))),
            "max_dd": float(res.detail["max_dd"]),
            "oos_years": len(oos) / 252.0,
            "bar": float(breakeven_sharpe(prior + 1, len(oos))),
        }
        results[tag] = row
        print(
            f"\n{tag:13} [{arm}] {res.verdict}  Sharpe {row['sharpe']:+.3f}  "
            f"turnover {row['turnover_ann']:.1f}x  MaxDD {row['max_dd']:+.1%}  "
            f"(OOS {row['oos_years']:.1f}y, bar {row['bar']:.3f})"
        )
        for g in res.gates:
            print(f"    {g.name:24} {g.severity.value:5} {g.message}")

    d, m = results["daily_drift"], results["true_monthly"]
    assert isinstance(d, dict) and isinstance(m, dict)
    print(
        f"\n--- turnover fix, measured ---\n"
        f"  Sharpe  {d['sharpe']:+.3f} -> {m['sharpe']:+.3f}  (Δ {m['sharpe'] - d['sharpe']:+.3f})\n"
        f"  turnover {d['turnover_ann']:.1f}x -> {m['turnover_ann']:.1f}x\n"
        f"  ledger's original tradable number was +0.139 (Yahoo, 2007-2025, same daily-drift bug)"
    )
    OUT_JSON.write_text(
        json.dumps(
            {"generated": datetime.now(tz=UTC).isoformat(), "audit": audit, "arms": results},
            indent=2,
            default=str,
        )
    )
    print(f"\nwrote {OUT_JSON}")


if __name__ == "__main__":
    main()
