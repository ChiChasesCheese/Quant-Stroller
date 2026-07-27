"""Sell-vol pod research gate (qs-y1na.5 / spec phase qs-cob4): does the crypto variance risk
premium survive the cost of actually selling it?

`research/crypto_vrp_harvest_e2e.py` established the premium EXISTS and is fat (~2.6 naked
Sharpe on BTC) but said so as an explicit **upper bound**: no bid/ask, no margin, no
delta-hedge slippage. That number cannot justify building an execution stack. This script
asks the only question that can:

    charge the seller's real frictions, and see what is left.

An option bid/ask is quoted in VOL POINTS, so the cost lands on the implied level you sell
at (`quant.macro.indicators.net_variance_carry`) — and because premium is quadratic in vol,
the haircut bites harder than it looks. Deribit BTC majors run ~1-3 points on liquid strikes
and WIDEN in exactly the stressed tape where a short-vol book is already bleeding, so the
answer is reported as a sweep, never one blessed number.

Gate shape (why not `run_experiment`): a variance-carry position is not a cross-sectional
weight book, and forcing it through the weights harness would be a costume, not a gate. The
honest gates for a RETURN STREAM are:

* :func:`quant.experiment.stats.honesty_report` — Lo-corrected Sharpe / PSR / MinTRL /
  Harvey-Liu haircut, charged with an honest ``n_trials`` (this sweep IS the search);
* :func:`quant.experiment.tearsheet.strategy_tearsheet` — benchmark-relative by construction,
  so "is this just short-BTC-beta?" is answered on the record, not assumed away.

**Read the beta with your eyes open.** It comes out ~0.00 here, and that is NOT evidence of
harmlessness: the carry contains ``ret²``, a QUADRATIC function of the benchmark, and linear
beta is structurally blind to it. A short-variance book is short *gamma* — it loses on a
large move of EITHER sign — so a near-zero linear beta is exactly what a short-gamma exposure
looks like through a linear lens. The tail columns (``maxdd``, ``cvar95``) and the shape of
the loss days, not beta, are where that risk shows.

Run:  uv run python research/crypto_sellvol_gate_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd

from quant.data.macro.ingest import macro_panel
from quant.experiment.stats import honesty_report
from quant.experiment.tearsheet import report_gate, strategy_tearsheet
from quant.macro.indicators import net_variance_carry

START = datetime(2021, 1, 1, tzinfo=UTC)  # BTC DVOL history starts 2021-03
PPY = 365  # crypto trades 24x7
#: TOTAL vol-point haircut on the level actually sold. Two costs stack here, and the second
#: is the one the naked diagnostic hides:
#:   * bid/ask half-spread: ~1-3 points on liquid Deribit BTC strikes;
#:   * TERM-STRUCTURE mismatch: DVOL is a **30-day** index, but the carry sells **1-day**
#:     variance. Measured on the accumulated chain snapshots (2026-07-23..25, ATM):
#:     ~1-3d IV median 31.0 vs ~30d 35.6 — the short end sits **4.5 points LOWER**, so
#:     pricing 1-day variance at DVOL overstates what a seller actually collects, by MORE
#:     than the spread does. (16 snapshots, one regime — indicative, not a robust estimate.)
#: So the realistic operating point is ~5.5-7.5, not 1-3; 0 is the naked upper bound.
SPREADS = (0.0, 2.0, 4.5, 6.0, 7.5, 10.0)
TARGET_VOL = 0.10  # the pod is reported at a 10% annualized vol target (drawdown scales)


def _panel() -> pd.DataFrame:
    return macro_panel(["BTC", "DVOL_BTC"], START, datetime.now(tz=UTC)).ffill().dropna()


def _to_returns(carry: pd.Series, target_vol: float) -> pd.Series:
    """Variance-unit PnL → a return stream at a stated annualized vol target.

    Sharpe/PSR are scale-invariant so the gate verdict does not depend on this, but drawdown
    does — hence a stated target rather than an arbitrary notional."""
    c = carry.dropna()
    realized = float(c.std()) * np.sqrt(PPY)
    if realized <= 0:
        return c
    return c * (target_vol / realized)


def main() -> None:
    px = _panel()
    rets = px["BTC"].pct_change(fill_method=None).dropna()
    dvol = px["DVOL_BTC"]
    print(f"BTC + DVOL: {len(px)} days {px.index.min().date()} → {px.index.max().date()}\n")

    # the sweep IS the search — every variant pays for it (honest multiple testing)
    n_trials = len(SPREADS)
    rows = []
    for spread in SPREADS:
        carry = net_variance_carry(
            rets, dvol, vol_spread_points=spread, periods_per_year=PPY
        ).dropna()
        pod = _to_returns(carry, TARGET_VOL)
        bench = rets.reindex(pod.index).fillna(0.0)  # BTC buy-and-hold

        ts = strategy_tearsheet(
            pod,
            benchmark=bench,
            family="crypto_sellvol",
            benchmark_name="BTC",
            periods_per_year=PPY,
            n_trials=n_trials,
        )
        hr = honesty_report(pod, n_trials=n_trials, periods_per_year=PPY)
        gate = report_gate(ts)
        rows.append(
            {
                "spread_pts": spread,
                "sharpe": round(ts.sharpe, 2),
                "alpha_sharpe": round(ts.alpha_sharpe, 2),
                "beta": round(ts.beta, 3),
                "maxdd": round(ts.max_drawdown, 3),
                "cvar95": round(ts.cvar_95, 5),
                "psr": round(float(getattr(hr, "psr", float("nan"))), 3),
                "significant": bool(getattr(hr, "significant", False)),
                "beta_dominated": ts.beta_dominated,
                "gate": gate.severity.value,
            }
        )

    out = pd.DataFrame(rows)
    print("=== sell-vol pod vs BTC, by seller's half-spread (vol points) ===")
    print(out.to_string(index=False))
    print(
        f"\nreported at {TARGET_VOL:.0%} annualized vol target · n_trials={n_trials} "
        f"(the sweep is the search) · PSR/MinTRL from honesty_report"
    )
    print(
        "beta ~0 is NOT orthogonality: the carry is quadratic in the benchmark (short gamma),\n"
        "which linear beta cannot see. Judge the tail on maxdd/cvar95, not on beta."
    )
    survivors = out[out["significant"] & ~out["beta_dominated"]]
    if survivors.empty:
        print("\nVERDICT: no configuration survives the honesty battery — no pod to build.")
    else:
        worst = survivors["spread_pts"].max()
        print(
            f"\nVERDICT: survives up to a {worst:g}-point half-spread. "
            "Next question is whether real Deribit spreads stay inside that, measured on the "
            "chain snapshots (qs-y1na.2), not assumed."
        )


if __name__ == "__main__":
    main()
