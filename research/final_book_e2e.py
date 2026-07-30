"""Final multi-strategy book: the surviving zz1000 monthly zoo sleeve + the crisis-convex legs.

Combines the three validated-alive return sources through the Pod book (gate_book) +
honesty_report — the goal-#4 endgame: CN micro-cap breadth (zoo ensemble, monthly, 20bps)
+ multi-asset TSMOM trend + G10 FX value. Monthly frequency, decorrelated allocation.

    scripts/fornax 'python research/final_book_e2e.py'   (fast: sleeves precomputed/cheap)
"""

from __future__ import annotations

# reuse the multistrat5 sleeve builders (already validated causal; research/ is not a package)
import sys
from pathlib import Path

import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.experiment.book import gate_book
from quant.experiment.ledger import LedgerRoot
from quant.experiment.stats import honesty_report
from quant.portfolio.allocation import PodRiskLimits

sys.path.insert(0, str(Path(__file__).resolve().parent))
from multistrat5_book_e2e import (  # type: ignore[import-not-found]
    _monthly_px,
    _panel,
    _tsmom_basket,
    sleeve_fx_value,
    sleeve_tsmom,
)


def main() -> None:
    # 1) the surviving CN micro-cap sleeve (monthly zz1000 zoo ensemble, 20bps excess)
    books = pd.read_parquet(Path("research/data_cache") / "cn_zoo_books_zz1000.parquet")
    cn = books["lo_excess_20bps"].dropna()
    cn_m = (1 + cn).resample("ME").prod() - 1
    cn_m.index = cn_m.index.to_period("M")

    # 2) crisis-convex legs from the cached wide panels
    fx = _monthly_px(_panel("fx_g10_close"))
    commod = _monthly_px(_panel("commodities_close"))
    crypto = _monthly_px(_panel("crypto_liquid_close"))
    us = _monthly_px(_panel("us_close"))
    usr = us.where(us >= 5.0).pct_change(fill_method=None).clip(-0.6, 1.0)
    eq_index = (1 + usr.mean(axis=1)).cumprod()
    sleeves = {
        "cn_zoo_monthly": cn_m,
        "tsmom_trend": sleeve_tsmom(_tsmom_basket(commod, crypto, fx, eq_index)),
        "fx_value": sleeve_fx_value(fx),
    }
    rmat = pd.DataFrame(sleeves).dropna()
    print("correlations:")
    print(rmat.corr().round(2).to_string())
    for name, s in sleeves.items():
        m = compute_metrics((1 + s.dropna()).cumprod(), periods_per_year=12)
        print(f"  {name:<16} {len(s.dropna()):>4}m standalone Sharpe {m.sharpe:+.2f}")

    res = gate_book(
        sleeves,
        n_trials=50,
        window=24,
        # monthly sleeves swing >5%/mo — the daily-tuned 5%/7.5% latch kills the book (documented
        # limitation); monthly-appropriate budget + relock so killed pods re-enter after 12m
        limits=PodRiskLimits(derisk_drawdown=0.15, kill_drawdown=0.30, relock=12),
        decorrelate=True,
        max_weight=0.5,
        periods_per_year=12,
        family="final_book",
        ledger_root=LedgerRoot.canonical(),
        exp_id="final_book_cnzoo_tsmom_fxv",
    )
    book = res.allocation.firm_return.dropna()
    m = compute_metrics((1 + book).cumprod(), periods_per_year=12)
    hr = honesty_report(book, n_trials=50, periods_per_year=12)
    div = next(
        (g.detail.get("div_ratio") for g in res.gates if g.name == "diversification"), float("nan")
    )
    print(
        f"\nBOOK ({len(book)}m {book.index.min()}..{book.index.max()}): Sharpe {m.sharpe:+.2f} "
        f"| MaxDD {100 * m.max_drawdown:.1f}% | skew {book.skew():+.1f} | div {div:.2f} "
        f"| verdict {res.verdict} | PSR {hr.psr:.2f} | signif {hr.significant}"
    )
    yr = (1 + book).groupby(book.index.year).prod() - 1
    print("yearly:", "  ".join(f"{y}:{100 * v:+.0f}%" for y, v in yr.items()))


if __name__ == "__main__":
    main()
