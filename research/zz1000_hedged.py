"""zz1000 microcap sleeve + a CSI1000 index-futures short hedge — is the pure edge harvestable?

paper_track_zz1000 showed the sleeve's EXCESS-vs-equal-weight Sharpe ~0.86, but the long-only book
is 0.59 / -34% DD — most of that is microcap beta. To harvest the pure edge you short the index.
The TRADEABLE hedge is CSI1000 index futures (IM), so the right benchmark to short is the
CAP-WEIGHTED CSI1000, not the equal-weight average. This synthesizes that index from constituents
x market cap, beta-hedges the book against it (causal rolling beta), and reports the hedged edge.

THE decisive A-share caveat: IM futures trade at a persistent DISCOUNT to spot (贴水). Shorting IM
means paying that basis as it converges — historically several %/yr, and it is what kills most
A-share small-cap market-neutral books. fornax has no IM futures price (only index constituents),
so we cannot measure the real basis; instead we SWEEP an annual basis drag (0/3/6/9%/yr) to find
where the hedged edge dies. That sensitivity is the honest deployability verdict.

    scripts/fornax 'python research/zz1000_hedged.py'
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.core.cost_model import cost_bps
from quant.core.market_structure import MarketStructure
from quant.data.cn_ashare import cn_panel
from quant.experiment.gates import deflated_sharpe_gate

HOLD, FRAC, GROSS = 21, 0.1, 0.95
PPY = 243  # A-share trading days/yr
CENTRAL = cost_bps("cn.stock", "central")
BETA_LB = 120  # causal rolling hedge-beta window


def sleeve_and_index() -> tuple[pd.Series, pd.Series, pd.Series]:
    """Return (long-only book net return @central, cap-weighted CSI1000 return, equal-weight return)."""
    from pathlib import Path

    p = cn_panel("zz1000")
    mcap = p.valuation(
        "market_cap"
    )  # BEFORE mutating any index — valuation aligns on p's tz-aware grid
    close = p.close.copy()
    mcap = mcap.copy()
    close.index = pd.DatetimeIndex(close.index).tz_localize(None)
    mcap.index = pd.DatetimeIndex(mcap.index).tz_localize(None)
    ret = close.pct_change(fill_method=None)
    score = pd.read_parquet(Path("research/data_cache") / "cn_zoo_score_zz1000.parquet")
    score.index = pd.DatetimeIndex(score.index).tz_localize(None)
    score = score.reindex(index=close.index, columns=close.columns).where(close.notna())

    ms = MarketStructure.from_market("cn.stock")
    keep = pd.Series(np.arange(len(score)) % HOLD == 0, index=score.index)
    n = score.notna().sum(axis=1)
    k = (n * FRAC).clip(lower=1).astype(int)
    w = score.rank(axis=1, ascending=False).le(k, axis=0).astype(float)
    w = w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0) * GROSS
    w = ms.enforce(w.where(keep, np.nan).ffill().fillna(0.0), close)
    turn = w.diff().abs().sum(axis=1)
    book = ((w.shift(1) * ret).sum(axis=1) - turn * CENTRAL / 1e4).dropna()

    # cap-weighted CSI1000 (what IM tracks): member returns weighted by lagged market cap
    mcap = mcap.reindex(index=close.index, columns=close.columns).where(close.notna())
    cw = mcap.div(mcap.sum(axis=1), axis=0)
    capidx = (cw.shift(1) * ret).sum(axis=1)
    eqidx = ret.mean(axis=1)
    idx = pd.concat({"cap": capidx, "eq": eqidx}, axis=1).reindex(book.index)
    return book, idx["cap"].fillna(0.0), idx["eq"].fillna(0.0)


def rolling_beta(book: pd.Series, index: pd.Series, lb: int) -> pd.Series:
    """Causal rolling hedge beta of book on index (shifted so day-t hedge uses <= t-1 data)."""
    cov = book.rolling(lb).cov(index)
    var = index.rolling(lb).var()
    return (cov / var).shift(1).clip(0.0, 2.5)


def report(label: str, r: pd.Series) -> None:
    m = compute_metrics((1 + r).cumprod(), periods_per_year=PPY)
    g = deflated_sharpe_gate(r, n_trials=50, periods_per_year=PPY)
    print(
        f"  {label:<34} Sharpe {m.sharpe:+.2f}  CAGR {100 * m.cagr:+.1f}%  "
        f"MaxDD {100 * m.max_drawdown:+.1f}%  DSR {'PASS' if g.severity.value == 'ok' else g.severity.value}"
    )


def main() -> None:
    book, capidx, eqidx = sleeve_and_index()
    beta = rolling_beta(book, capidx, BETA_LB)
    common = book.index[BETA_LB:]
    book, capidx, eqidx, beta = book[common], capidx[common], eqidx[common], beta[common]

    gross_hedged = (book - beta * capidx).dropna()
    excess_eqwt = (book - eqidx).dropna()  # the idealized (untradeable) equal-weight excess

    print(
        f"period {book.index[0].date()} -> {book.index[-1].date()}  "
        f"median hedge beta {beta.median():.2f}  central cost {CENTRAL:.0f}bps"
    )
    print("\n=== baselines ===")
    report("long-only microcap (@central)", book)
    report("excess vs EQUAL-weight (ideal)", excess_eqwt)
    print("\n=== CAP-weighted CSI1000 beta-hedged, by annual futures BASIS drag (贴水) ===")
    for basis in (0.0, 3.0, 6.0, 9.0):
        net = gross_hedged - basis / 100.0 / PPY
        report(f"hedged, basis -{basis:.0f}%/yr", net)

    # IM era only (CSI1000 futures exist from 2022-07-22) — where the hedge is actually tradeable
    im = gross_hedged[gross_hedged.index >= pd.Timestamp("2022-07-22")]
    if len(im) > 60:
        print("\n=== IM era only (2022-07-22+, futures actually tradeable), basis sweep ===")
        for basis in (0.0, 6.0):
            report(f"IM-era hedged, basis -{basis:.0f}%/yr", (im - basis / 100.0 / PPY).dropna())


if __name__ == "__main__":
    main()
