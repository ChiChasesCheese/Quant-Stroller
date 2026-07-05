"""Idiosyncratic alpha: strip beta with the F1 risk layer, then gate what's left (BACKLOG P0 #1).

The first REAL research use of the Citadel risk layer, not a capability demo. Thesis (Blitz-
Huij-Martens 2011 residual momentum; Blitz 2013 residual reversal): raw cross-sectional
momentum / short-term reversal are PARTLY time-varying factor bets — the crowded, arbitraged
part. Form the same signal on the FACTOR-RESIDUAL (specific) returns instead and you keep the
idiosyncratic edge while shedding the factor exposure that everyone else is also trading.

This script tests that head-on, zero-network, on the committed us.stock baseline:

  raw momentum / reversal   vs   residual momentum / reversal
        |                              |
        +--- each through the gated run_experiment (purged-CV / DSR / truncation) ---+
        +--- each F3-attributed: how much of the (thin) PnL is FACTOR vs SPECIFIC? ---+

Honest expectation going in: 89 mega-caps is the most-arbitraged, breadth-starved corner —
raw momentum is ~dead here (prior work: gross Sharpe ~0.04). The deliverable is the honest
comparison + the factor-vs-specific split, and — via IR = IC x sqrt(Breadth) — a pointer to
where this axis actually has room (the SP500 PIT panel / fornax A-share breadth).

Run:
    uv run python research/idiosyncratic_alpha_e2e.py
"""

from __future__ import annotations

import tempfile
import warnings
from pathlib import Path

import pandas as pd

from quant.alpha.cross_section import monthly_long
from quant.data.baseline import load_us_stock_panels
from quant.experiment.harness import run_experiment
from quant.risk import FactorModel, neutralize_panel, style_exposures

FRAC = 0.2  # top/bottom quintile each leg
FORM, GAP, REV = 252, 21, 21  # 12-1 momentum formation, 1M reversal window
FEE_BPS = 3.0  # us.stock taker


def ls(score: pd.DataFrame) -> pd.DataFrame:
    """Dollar-neutral L/S: long top FRAC of score, short bottom, monthly rebalance."""
    return (monthly_long(score, frac=FRAC) - monthly_long(score, frac=FRAC, ascending=True)) / 2.0


def factor_risk_share(book: pd.DataFrame, fm: FactorModel) -> float:
    """Mean ex-ante factor-risk fraction ``factor_var / total_var`` over the book's live dates.

    Bounded [0, 1] and stable — unlike a realized factor/total PnL RATIO, which explodes when
    a near-dead book's total PnL is ~0. This is the honest "how much of the book's risk is a
    FACTOR bet" number (lower = purer idiosyncratic).
    """
    shares: list[float] = []
    live = book.index[(book.abs().sum(axis=1) > 0)]
    for date in live[::21]:  # sample monthly to keep it cheap
        d = fm.decompose(book.loc[date], date=date)
        total = float(d["total_var"])  # type: ignore[arg-type]
        if total > 0:
            shares.append(float(d["factor_var"]) / total)  # type: ignore[arg-type]
    return float(pd.Series(shares).mean()) if shares else float("nan")


def main() -> None:
    warnings.filterwarnings("ignore")
    panels = load_us_stock_panels()
    close, volume = panels["close"], panels["volume"]
    returns = close.pct_change(fill_method=None)
    exposures = style_exposures(close, volume=volume)
    fm = FactorModel.fit(returns, exposures)
    # specific (factor-residual) returns e = r - B f, per date (F1 neutralize, no intercept).
    resid = neutralize_panel(returns, exposures, add_intercept=False)
    print(
        f"universe {close.shape[1]} names, {close.index[0].date()} -> {close.index[-1].date()}"
        f" | factors {fm.factor_names}\n"
    )

    # --- signals: raw vs residual momentum / reversal ---
    raw_mom = ls(close.shift(GAP) / close.shift(FORM) - 1.0)
    raw_rev = ls(-(close / close.shift(REV) - 1.0))
    # residual momentum: 12-1 cumulative SPECIFIC return (causal: residuals through t-GAP)
    res_mom = ls(resid.shift(GAP).rolling(FORM - GAP).sum())
    # residual reversal: recent specific losers -> long
    res_rev = ls(-(resid.rolling(REV).sum()))

    books = {
        "raw momentum 12-1": raw_mom,
        "residual momentum 12-1": res_mom,
        "raw reversal 1M": raw_rev,
        "residual reversal 1M": res_rev,
    }

    hdr = f"{'signal':26s}{'OOS Sharpe':>11}{'verdict':>9}{'DSR P':>8}{'factor-risk %':>15}"
    print(hdr)
    print("-" * len(hdr))
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        for name, book in books.items():
            res = run_experiment(
                lambda b, bk=book: bk.reindex(b["close"].index),
                {"close": close},
                family=f"idio_{name.split()[0]}_{name.split()[1]}",
                lookback=FORM,
                holding=GAP,
                n_trials=4,  # 2 signal families x 2 (raw/residual) tried
                ledger_root=root,
                fee_bps=FEE_BPS,
                market="us.stock",
                use_ledger_trials=False,  # isolate this study's count from any shared ledger
            )
            dsr = next(
                (
                    g.detail.get("prob", float("nan"))
                    for g in res.gates
                    if g.name == "deflated_sharpe"
                ),
                float("nan"),
            )
            share = factor_risk_share(book, fm)
            print(f"{name:26s}{res.sharpe:>11.2f}{res.verdict:>9}{dsr:>8.2f}{share:>14.0%}")

    print(
        "\nreading it: 'factor-risk %' is the ex-ante fraction of the book's RISK that is a"
        " factor bet (bounded, unlike a PnL ratio). Residualizing should cut it toward 0 —"
        " if the raw signal's edge was really a factor bet, stripping it leaves ~nothing."
    )
    print(
        "breadth caveat (IR = IC x sqrt(Breadth)): 89 mega-caps is thin — a real verdict on this"
        " axis needs the SP500 PIT panel or the fornax A-share cross-section (1000+ names)."
    )


if __name__ == "__main__":
    main()
