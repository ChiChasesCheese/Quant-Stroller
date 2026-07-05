"""Idiosyncratic alpha on us.stock: strip beta with the F1 risk layer, then gate what's left.

The first REAL research use of the Citadel risk layer, not a capability demo. Thesis (Blitz-
Huij-Martens 2011 residual momentum; Blitz 2013 residual reversal): raw cross-sectional
momentum / short-term reversal are PARTLY time-varying factor bets — the crowded, arbitraged
part. Form the same signal on the FACTOR-RESIDUAL (specific) returns instead and you keep the
idiosyncratic edge while shedding the factor exposure everyone else is also trading.

This driver runs the universe-agnostic engine (:mod:`quant.experiment.idiosyncratic`) on the
committed us.stock baseline, zero-network. Honest expectation going in: ~89 mega-caps is the
most-arbitraged, breadth-starved corner — raw momentum is ~dead here. The deliverable is the
honest raw-vs-residual comparison plus the factor-vs-specific split, and — via
``IR = IC x sqrt(Breadth)`` — a pointer to where this axis has room: the wide cross-section
(``research/idiosyncratic_alpha_cn_e2e.py`` on the fornax A-share panel; the SP500 PIT panel).

Run:
    uv run python research/idiosyncratic_alpha_e2e.py
"""

from __future__ import annotations

import tempfile
import warnings
from pathlib import Path

from quant.data.baseline import load_us_stock_panels
from quant.experiment.idiosyncratic import idiosyncratic_study, print_study_table


def main() -> None:
    warnings.filterwarnings("ignore")
    panels = load_us_stock_panels()
    close, volume = panels["close"], panels["volume"]
    print(f"universe {close.shape[1]} names, {close.index[0].date()} -> {close.index[-1].date()}\n")
    with tempfile.TemporaryDirectory() as d:
        table = idiosyncratic_study(
            close,
            volume,
            market="us.stock",
            fee_bps=3.0,  # us.stock taker
            ledger_root=Path(d),
            long_only=False,  # US allows single-stock shorts: faithful dollar-neutral L/S
            n_trials=4,  # 2 signal families x 2 (raw/residual) tried
        )
    print_study_table(table)
    print(
        "\nreading it: 'factor-risk %' is the ex-ante fraction of the book's RISK that is a"
        " factor bet (bounded, unlike a PnL ratio). Residualizing should cut it toward 0 —"
        " if the raw signal's edge was really a factor bet, stripping it leaves ~nothing."
    )
    print(
        "breadth caveat (IR = IC x sqrt(Breadth)): ~89 mega-caps is thin — a real verdict on this"
        " axis needs the fornax A-share cross-section (idiosyncratic_alpha_cn_e2e.py, 1000+ names)."
    )


if __name__ == "__main__":
    main()
