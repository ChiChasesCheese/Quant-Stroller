"""Pipeline risk-wire smoke — proves `run_experiment(risk_report=True)` end-to-end on real data.

This is a PLUMBING smoke, not a new alpha claim (n_trials=1, family=pipeline_riskwire_smoke):
run the classic 12-1 momentum L/S from ``quant.reports.momentum_ls_book`` on the committed
US baseline (offline, ~90 names 2004->present) with ``market="us.stock", risk_report=True``,
and print the F1-fit + F3-attribution summary that now rides in
``ExperimentResult.detail["risk"]`` (and the ``risk_factor_share`` / ``risk_top_factor``
ledger columns). The interesting output is the REAL factor_share / top_factor / exante_vol
of a book everyone knows is factor-riding — momentum PnL should be mostly factor, by design.

    uv run python research/risk_pipeline_smoke_e2e.py
"""

from __future__ import annotations

import pandas as pd

from quant.data.baseline import load_us_stock_panels
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot
from quant.reports import momentum_ls_book

LEDGER = LedgerRoot.canonical()


def main() -> None:
    panels = load_us_stock_panels()  # committed baseline only — no network
    close, volume = panels["close"], panels["volume"]
    print(
        f"panel: {close.shape[1]} names x {len(close)} dates ({close.index[0].date()} -> {close.index[-1].date()})"
    )

    res = run_experiment(
        lambda b: momentum_ls_book(b["close"], lookback=252),
        {"close": close, "volume": volume},
        family="pipeline_riskwire_smoke",
        lookback=252,
        holding=21,
        n_trials=1,  # honest: one config, zero sweep — this tests plumbing, not alpha
        ledger_root=LEDGER,
        market="us.stock",  # -> us_stock.yaml risk: block drives the F1 windows
        risk_report=True,
    )

    print(f"\nexp_id={res.exp_id}  verdict={res.verdict}  sharpe={res.sharpe:.2f}")
    for g in res.gates:
        print(f"  gate {g.name:>25}: {g.severity.value}")

    risk = res.detail["risk"]
    print("\ndetail['risk'] (F1 fit + F3 attribution, us.stock-configured exposures):")
    for key, val in risk.items():
        print(f"  {key:>18}: {val:.4f}" if isinstance(val, float) else f"  {key:>18}: {val}")

    row = pd.read_parquet(LEDGER / f"{res.exp_id}.parquet").iloc[0]
    print("\nledger columns (schema-tolerant):")
    print(
        f"  risk_factor_share={row['risk_factor_share']:.4f}  risk_top_factor={row['risk_top_factor']}"
    )


if __name__ == "__main__":
    main()
