"""G10 FX value — pre-registered FORWARD out-of-sample confirmation (not a new search).

The project's strongest lead is borderline: full-sample (2003-2025) G10 FX value clears all
four gates at an honest n_trials=2 (P=0.98) but flips REJECT at n_trials=3. Before trusting
it we owe it a *time-out-of-design* test — does it still clear the gates on data AFTER the
factor was published (Asness-Moskowitz-Pedersen 2013)? If the post-2013 era alone still
passes, the edge isn't a pre-publication artifact.

PRE-REGISTERED — params are LOCKED to the original design, nothing is tuned here, and this is
run at **n_trials=1**: it is a confirmation of one existing hypothesis, NOT a new search, so
it does not add to the multiple-testing count of the FX family.

    lookback = 756 (3y log-price anchor)   frac = top/bottom 3 of 9   holding = 21
    forward window = 2013-01-01 .. 2025-12-31   cost = 3 bps   n_trials = 1

    uv run python research/fx_value_forward_oos_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd

from quant.core.symbols import Symbol
from quant.data.sources.yahoo_chart_src import YahooChartSource
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

# LOCKED design (do not tune)
LOOKBACK, FRAC_N, HOLDING = 756, 3, 21
FORWARD_START = datetime(2013, 1, 1, tzinfo=UTC)
END = datetime(2025, 12, 31, tzinfo=UTC)
FETCH_START = datetime(2009, 1, 1, tzinfo=UTC)  # 4y lead-in so the 756d anchor is warm at 2013
DIRECT = ["EURUSD=X", "GBPUSD=X", "AUDUSD=X", "NZDUSD=X"]
INVERT = ["USDJPY=X", "USDCAD=X", "USDCHF=X", "USDSEK=X", "USDNOK=X"]
LEDGER = LedgerRoot.canonical()


def fx_value_signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Cheap/rich vs a 3y log-price anchor; long the 3 cheapest, short the 3 richest."""
    lp = np.log(bundle["close"])
    score = -(lp - lp.rolling(LOOKBACK, min_periods=252).mean())  # undervalued = high score
    top = (score.rank(axis=1, ascending=False) <= FRAC_N).astype(float)
    bot = (score.rank(axis=1, ascending=True) <= FRAC_N).astype(float)
    return top / FRAC_N - bot / FRAC_N


def _usd_base_panel() -> pd.DataFrame:
    src = YahooChartSource()
    cols: dict[str, pd.Series] = {}
    for c in DIRECT + INVERT:
        s = src.fetch_bars(Symbol(market="fx", kind="spot", code=c), FETCH_START, END).set_index(
            "ts"
        )["close"]
        cols[c] = (1.0 / s) if c in INVERT else s
    return pd.DataFrame(cols).sort_index()


def _sharpe(r: pd.Series) -> float:
    r = r.dropna()
    return float(r.mean() / r.std() * np.sqrt(252)) if len(r) > 20 and r.std() > 0 else float("nan")


def main() -> None:
    px = _usd_base_panel()
    if len(px) < 500:
        print(f"only {len(px)} FX rows — need network/Yahoo. Aborting.")
        return
    print(f"G10 FX panel: {px.shape}  {px.index.min().date()} -> {px.index.max().date()}")

    # gross Sharpe per era (context for the decay question)
    ret = (fx_value_signal({"close": px}).shift(1) * px.pct_change(fill_method=None)).sum(axis=1)
    print("\nGross Sharpe by era (locked params):")
    for lo, hi in [(2004, 2012), (2013, 2019), (2020, 2025)]:
        seg = ret[(ret.index.year >= lo) & (ret.index.year <= hi)]
        print(f"  {lo}-{hi}   {_sharpe(seg):+.2f}")

    # the pre-registered gated forward test: post-publication window, real cost, n_trials=1
    fwd = px[px.index >= FORWARD_START]
    res = run_experiment(
        fx_value_signal,
        {"close": fwd},
        family="fx_value_forward_oos",
        lookback=LOOKBACK,
        holding=HOLDING,
        n_trials=1,
        ledger_root=LEDGER,
        fee_bps=3.0,
        exp_id="fx_value_forward_oos_2013_2025",
    )
    print(f"\nFORWARD OOS (2013-2025, cost 3bps, n_trials=1): {res.verdict}")
    print(f"  Sharpe {res.sharpe:+.2f}   MaxDD {res.detail.get('max_dd', float('nan')):+.1%}")
    for g in res.gates:
        print(f"  gate {g.name:24s} {g.severity.value}")
    print(
        "\nRead: a PASS on the post-publication window is forward confirmation the edge isn't "
        "a pre-2013 artifact; a REJECT means it decayed after the factor became known."
    )


if __name__ == "__main__":
    main()
