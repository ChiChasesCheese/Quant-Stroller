"""Macro regime overlay on a real book — does macro de-risking pay?

The consistency study found the macro state is a *cross-market volatility* law,
not an equity-return timing signal. So the honest expectation here is: a macro
de-risk overlay should cut drawdown (it shrinks the book precisely when forward
vol is high) but it must be *measured* in 2008/2020/2022 — naive vol-timing
(BACKLOG #28/#45) failed exactly that test.

We take the committed cross-sectional 12-1 momentum book (long-only top-quartile)
and run it raw, then with ``MacroRegimeOverlay`` as a ``construct=`` hook at two
de-risk strengths. The overlay's risk state is the US macro pulse; causality is
validated for free by the truncation gate (the overlay composes with the signal).

    uv run python research/macro_regime_overlay_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd

from quant.backtest.regime import regime_breakdown
from quant.data.macro.ingest import macro_panel
from quant.data.macro.store import MacroStore
from quant.data.provision import baseline_close_panel, resolve_baseline_root
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot
from quant.macro.indicators import credit_spread_proxy, macro_risk_state, term_spread
from quant.macro.overlay import MacroRegimeOverlay

START = datetime(2004, 1, 1, tzinfo=UTC)
LEDGER = LedgerRoot.canonical()
BARS = CsvBarStore(root=resolve_baseline_root())


def _equity_panel() -> pd.DataFrame:
    # qs-basepanel: was a hand-copied read of `market_data/us/stock`, the committed baseline
    # retired 2026-07-11 — this script had been dying with FileNotFoundError ever since.
    return baseline_close_panel()


def _risk_on(index: pd.DatetimeIndex) -> pd.Series:
    store = MacroStore(root="market_data/macro")
    m = macro_panel(
        ["UST10Y", "UST3M", "VIX", "HYG", "LQD"], START, datetime.now(tz=UTC), store=store
    ).ffill()
    spread = term_spread(m["UST10Y"], m["UST3M"])
    credit = credit_spread_proxy(m["HYG"], m["LQD"])
    return macro_risk_state(spread, m["VIX"], credit).reindex(index).ffill()


def momentum(bundle: dict[str, pd.DataFrame], *, frac: float = 0.25) -> pd.DataFrame:
    c = bundle["close"]
    score = c.shift(21) / c.shift(252) - 1.0  # causal 12-1
    k = max(2, int(score.notna().any().sum() * frac))
    top = (score.rank(axis=1, ascending=False) <= k).astype(float)
    return (top / k).where(score.notna().any(axis=1), 0.0).fillna(0.0)


def main() -> None:
    close = _equity_panel()
    bundle = {"close": close}
    risk_on = _risk_on(close.index)
    print(f"equity panel {close.shape}  {close.index[0].date()} -> {close.index[-1].date()}")
    print(f"macro risk-off coverage: {int((risk_on == False).sum())} days\n")  # noqa: E712

    overlays = {
        "raw": None,
        "macro de-risk 0.5": MacroRegimeOverlay(risk_on, risk_off_scale=0.5),
        "macro de-risk 0.0": MacroRegimeOverlay(risk_on, risk_off_scale=0.0),
    }
    results = {}
    for tag, ov in overlays.items():
        # qs-9fp2: `raw` is the naked momentum leg = the family's control arm; the two de-risk
        # overlays must declare it as their benchmark, so the verdict is ΔSharpe-vs-raw rather
        # than DSR-vs-zero (which the momentum book's own edge clears regardless of the overlay).
        is_control = ov is None
        res = run_experiment(
            momentum,
            bundle,
            family="macro_overlay",
            arm="control" if is_control else "strategy",
            benchmark=None if is_control else momentum,
            lookback=252,
            holding=21,
            n_trials=3,
            ledger_root=LEDGER,
            exp_id=f"e2e_mov_{tag.split()[0]}_{tag.split()[-1]}",
            construct=ov,
        )
        results[tag] = res
        trunc = next(g.severity.value for g in res.gates if g.name == "truncation_invariance")
        print(
            f"{tag:18} {res.verdict:7} Sharpe {res.sharpe:+.2f}  "
            f"MaxDD {res.detail['max_dd']:+.1%}  truncation:{trunc}"
        )

    print("\n--- crisis decomposition (OOS returns) ---")
    print(f"{'regime':12} " + "  ".join(f"{t:>16}" for t in overlays))
    bds = {t: regime_breakdown(r.detail["oos_returns"]) for t, r in results.items()}
    for rg in ("covid_2020", "hike_2022"):
        cells = []
        for t in overlays:
            bd = bds[t]
            val = bd.loc[rg, "total_return"] if rg in bd.index else np.nan
            cells.append(f"{val:>+15.1%}" if not np.isnan(val) else f"{'n/a':>16}")
        print(f"{rg:12} " + "  ".join(cells))

    print(
        "\n(Expected per the consistency study: de-risk trims MaxDD and the 2022 "
        "loss; if it also guts full-sample Sharpe, the macro pulse is a sizing tool, "
        "not a timing tool — which is the honest takeaway.)"
    )


if __name__ == "__main__":
    main()
