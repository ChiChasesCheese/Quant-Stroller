"""Idiosyncratic-alpha study engine — strip beta with the F1 risk layer, gate what's left.

The universe-agnostic body of the BACKLOG P0 study (Blitz-Huij-Martens 2011 residual momentum;
Blitz 2013 residual reversal): raw cross-sectional momentum / short-term reversal are PARTLY
time-varying factor bets — the crowded, arbitraged part. Form the same signal on the
FACTOR-RESIDUAL (specific) returns instead and you keep the idiosyncratic edge while shedding
the factor exposure everyone else also trades. Whether any specific edge survives is a breadth
question (``IR = IC x sqrt(Breadth)``), so the same engine has to run on a thin mega-cap panel
and on a 1000-name cross-section unchanged — the research drivers just swap the panel loader.

Two book conventions, because the market decides which is tradeable:

* ``long_only=False`` — dollar-neutral L/S (long top ``frac``, short bottom). US single-stock
  shorts are allowed, so this is the faithful residual-momentum book.
* ``long_only=True`` — long the top ``frac`` only. A-share can't short single names, and the
  ``trade_mode`` gate FAILs a single-stock-short L/S on ``cn.stock``; the long tilt is what
  actually trades there. Pair it with ``construct=MarketStructure.from_market("cn.stock")
  .as_construct()`` so T+1 / price-limits / no-short are enforced causally in the gate.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import pandas as pd

from quant.alpha.cross_section import monthly_long
from quant.core.market_structure import ConstructFn
from quant.experiment.harness import run_experiment
from quant.risk import FactorModel, neutralize_panel, style_exposures

__all__ = [
    "MARKET_HEDGE_COL",
    "factor_risk_share",
    "hedge_book",
    "idiosyncratic_books",
    "idiosyncratic_study",
    "market_index_close",
    "print_study_table",
]

# Synthetic instrument standing in for the market-hedge leg (short the equal-weight universe
# index as a proxy for an index-futures short). Declared a hedge_col so the cn.stock no-short
# gate exempts it — a real IF/IC leg trades in a different, shortable market.
MARKET_HEDGE_COL = "__MKT__"


def print_study_table(table: pd.DataFrame) -> None:
    """Render an :func:`idiosyncratic_study` result as the aligned research console table."""
    hdr = f"{'signal':26s}{'OOS Sharpe':>11}{'verdict':>9}{'DSR P':>8}{'factor-risk %':>15}"
    print(hdr)
    print("-" * len(hdr))
    for _, r in table.iterrows():
        share = r["factor_risk_share"]
        share_s = f"{share:>14.0%}" if pd.notna(share) else f"{'n/a':>14}"
        print(
            f"{r['signal']:26s}{r['sharpe']:>11.2f}{r['verdict']:>9}{r['dsr_prob']:>8.2f}{share_s}"
        )


def _book(score: pd.DataFrame, *, frac: float, long_only: bool) -> pd.DataFrame:
    """One book from a cross-sectional score: dollar-neutral L/S, or long-only top ``frac``."""
    longs = monthly_long(score, frac=frac)
    if long_only:
        return longs
    shorts = monthly_long(score, frac=frac, ascending=True)
    return (longs - shorts) / 2.0


def idiosyncratic_books(
    close: pd.DataFrame,
    resid: pd.DataFrame,
    *,
    frac: float = 0.2,
    form: int = 252,
    gap: int = 21,
    rev: int = 21,
    long_only: bool = False,
) -> dict[str, pd.DataFrame]:
    """The four monthly-rebalanced books: raw vs residual momentum (12-1) and reversal (1M).

    ``resid`` is the factor-residual (specific) return panel on the same grid as ``close``;
    residual signals are formed on it so the factor exposure is stripped before ranking. All
    windows are causal (momentum skips the most recent ``gap`` days).
    """

    def bk(score: pd.DataFrame) -> pd.DataFrame:
        return _book(score, frac=frac, long_only=long_only)

    return {
        "raw momentum 12-1": bk(close.shift(gap) / close.shift(form) - 1.0),
        "residual momentum 12-1": bk(resid.shift(gap).rolling(form - gap).sum()),
        "raw reversal 1M": bk(-(close / close.shift(rev) - 1.0)),
        "residual reversal 1M": bk(-(resid.rolling(rev).sum())),
    }


def market_index_close(returns: pd.DataFrame) -> pd.Series:
    """Synthetic equal-weight universe-index price — the thing the hedge leg shorts.

    Its return is the cross-sectional mean return (the equal-weight index), compounded into a
    price series so the backtest engine can mark the short-index leg to market. A real hedge
    would short IF/IC futures; this is the data-free proxy (no futures panel needed), so it
    omits basis / roll cost — a first look, not the final word.
    """
    idx = (1.0 + returns.mean(axis=1).fillna(0.0)).cumprod()
    return idx.rename(MARKET_HEDGE_COL)


def hedge_book(long_book: pd.DataFrame) -> pd.DataFrame:
    """Add a dollar-neutralizing short-index column to a long-only book.

    The :data:`MARKET_HEDGE_COL` weight is minus the book's total long weight each date, so the
    hedged book is dollar-neutral (long specific names, short the market). Every real-name column
    stays long-only, so the cn.stock no-short gate passes once the index column is a hedge_col.
    """
    hedged = long_book.copy()
    hedged[MARKET_HEDGE_COL] = -long_book.clip(lower=0.0).sum(axis=1)
    return hedged


def factor_risk_share(book: pd.DataFrame, fm: FactorModel) -> float:
    """Mean ex-ante factor-risk fraction ``factor_var / total_var`` over the book's live dates.

    Bounded [0, 1] and stable — unlike a realized factor/total PnL RATIO, which explodes when a
    near-dead book's total PnL is ~0. The honest "how much of the book's risk is a FACTOR bet"
    number (lower = purer idiosyncratic).
    """
    shares: list[float] = []
    live = book.index[(book.abs().sum(axis=1) > 0)]
    for date in live[::21]:  # sample monthly to keep it cheap
        d = fm.decompose(book.loc[date], date=date)
        total = float(d["total_var"])  # type: ignore[arg-type]
        if total > 0:
            shares.append(float(d["factor_var"]) / total)  # type: ignore[arg-type]
    return float(pd.Series(shares).mean()) if shares else float("nan")


def idiosyncratic_study(
    close: pd.DataFrame,
    volume: pd.DataFrame,
    *,
    market: str,
    fee_bps: float,
    ledger_root: Path,
    frac: float = 0.2,
    form: int = 252,
    gap: int = 21,
    rev: int = 21,
    long_only: bool = False,
    market_hedge: bool = False,
    n_trials: int = 4,
    construct: ConstructFn | None = None,
    use_ledger_trials: bool = False,
) -> pd.DataFrame:
    """Fit the F1 factor model on ``(close, volume)``, residualize, gate the four books.

    Returns one row per signal: ``[signal, sharpe, verdict, dsr_prob, factor_risk_share]``.
    ``use_ledger_trials=False`` isolates this study's multiple-testing count from any shared
    ledger; pass ``construct`` (from ``MarketStructure.as_construct()``) so a constrained market
    (A-share T+1 / no-short / price-limits) is enforced inside the gate.

    ``market_hedge=True`` recovers the short leg a long-only tilt gives up where single-name
    shorts are impossible (A-share): each long-only book is dollar-neutralized by shorting the
    synthetic equal-weight index (:data:`MARKET_HEDGE_COL`), which is passed as a ``hedge_cols``
    exemption so the no-short gate still holds. ``factor_risk_share`` is always measured on the
    stock (long) leg, which the factor model knows.
    """
    returns = close.pct_change(fill_method=None)
    exposures = style_exposures(close, volume=volume)
    fm = FactorModel.fit(returns, exposures)
    resid = neutralize_panel(returns, exposures, add_intercept=False)
    # market_hedge builds a long-specific leg, so force the long-only construction for it.
    books = idiosyncratic_books(
        close, resid, frac=frac, form=form, gap=gap, rev=rev, long_only=long_only or market_hedge
    )

    if market_hedge:
        # The long-only book is executed; the hedge is appended INSIDE the construct, AFTER the
        # market's constraints — otherwise the cn.stock no-short construct clips the short-index
        # leg to zero and the book silently collapses back to long-only. Hedging the *constrained*
        # long book also keeps it dollar-neutral to what is actually held.
        bundle_close = close.copy()
        bundle_close[MARKET_HEDGE_COL] = market_index_close(returns)
        hedges: Sequence[str] = [MARKET_HEDGE_COL]
        base = construct

        def run_construct(w: pd.DataFrame, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
            constrained = base(w, bundle) if base is not None else w
            return hedge_book(constrained)

    else:
        bundle_close = close
        hedges = ()
        run_construct = construct  # type: ignore[assignment]

    rows: list[dict[str, object]] = []
    for name, book in books.items():

        def signal_fn(b: dict[str, pd.DataFrame], bk: pd.DataFrame = book) -> pd.DataFrame:
            return bk.reindex(b["close"].index)

        res = run_experiment(
            signal_fn,
            {"close": bundle_close},
            family=f"idio_{name.split()[0]}_{name.split()[1]}",
            lookback=form,
            holding=gap,
            n_trials=n_trials,
            ledger_root=ledger_root,
            fee_bps=fee_bps,
            market=market,
            construct=run_construct,
            hedge_cols=hedges,
            use_ledger_trials=use_ledger_trials,
        )
        dsr = next(
            (g.detail.get("prob", float("nan")) for g in res.gates if g.name == "deflated_sharpe"),
            float("nan"),
        )
        rows.append(
            {
                "signal": name,
                "sharpe": float(res.sharpe),
                "verdict": str(res.verdict),
                "dsr_prob": float(dsr),
                "factor_risk_share": factor_risk_share(book, fm),
            }
        )
    return pd.DataFrame(
        rows, columns=["signal", "sharpe", "verdict", "dsr_prob", "factor_risk_share"]
    )
