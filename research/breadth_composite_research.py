"""Does the Grinold-Kahn / WorldQuant BREADTH thesis hold on the committed US baseline?

The fundamental law ``IR = IC · √Breadth`` is the math case for combining several weak,
low-correlation signals: four IC=0.03 signals, if independent, should beat the best one.
This script tests that empirically and *honestly* on the committed ``market_data/`` baseline
(no network), using the framework's own breadth + orthogonalization front doors.

Method (strictly causal — every signal is ``.shift(1)`` before it earns a return):
  1. Build 4 cross-sectional z-scored signals: 12-1 momentum, low-vol (-63d vol),
     short reversal (-5d return), 52w-high proximity.
  2. Standalone IC (``alpha.breadth.information_coefficient``) + standalone L/S Sharpe.
  3. Combine two ways: (a) raw average of the 4 z-scores, (b) decorrelate the 4 signals'
     time series per name with ``alpha.orthogonalize.symmetric_orthogonalize`` first, then
     average. Compare both combined Sharpes to the best single signal.
  4. ``alpha.breadth.fundamental_law(mean_ic, breadth=4)`` predicted IR vs realized IR.
  5. ``experiment.stats.honesty_report`` (n_trials=10) on the composite book.

    uv run python -m research.breadth_composite_research
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.breadth import fundamental_law, information_coefficient
from quant.alpha.orthogonalize import symmetric_orthogonalize
from quant.core.symbols import Symbol
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.stats import honesty_report

START = pd.Timestamp("2008-01-01", tz="UTC")
END = pd.Timestamp("2022-12-31", tz="UTC")
PPY = 252  # US equity trading days/yr
UNIVERSE = [
    "MSFT", "IBM", "CSCO", "QCOM", "TXN", "ORCL", "ACN", "NVDA", "AMD", "JNJ",
    "LLY", "MDT", "PG", "MCD", "SBUX", "HD", "UPS", "GS", "BAC", "AXP",
    "BLK", "SPGI", "CVX", "COP", "SLB", "DE", "RTX",
]


def _close_panel(symbols: list[str]) -> pd.DataFrame:
    store = CsvBarStore()
    cols: dict[str, pd.Series] = {}
    for s in symbols:
        df = store.read_bars(Symbol.parse(f"us.stock.{s}"), "1d", START, END)
        if not df.empty:
            cols[s] = df.set_index("ts")["close"]
    return pd.DataFrame(cols).sort_index().dropna(how="all")


def _zscore(panel: pd.DataFrame) -> pd.DataFrame:
    """Cross-sectional z-score: per date, demean and scale by the row std."""
    mu = panel.mean(axis=1)
    sd = panel.std(axis=1)
    return panel.sub(mu, axis=0).div(sd.replace(0.0, np.nan), axis=0)


# ---- the four causal cross-sectional signals (raw scores, higher = more attractive) ----
def _momentum(rets: pd.DataFrame) -> pd.DataFrame:
    cum = (1.0 + rets).rolling(231, min_periods=231).apply(lambda x: x.prod() - 1.0, raw=True)
    return cum.shift(21)  # 12-1: skip the most recent month


def _low_vol(rets: pd.DataFrame) -> pd.DataFrame:
    return -rets.rolling(63, min_periods=63).std()  # low vol = attractive -> negate


def _reversal(rets: pd.DataFrame) -> pd.DataFrame:
    cum5 = (1.0 + rets).rolling(5, min_periods=5).apply(lambda x: x.prod() - 1.0, raw=True)
    return -cum5  # short reversal: recent losers attractive -> negate


def _high_prox(close: pd.DataFrame) -> pd.DataFrame:
    high252 = close.rolling(252, min_periods=252).max()
    return close / high252  # near the 252d high = attractive


def _ls_book(signal_z: pd.DataFrame, rets: pd.DataFrame) -> pd.Series:
    """Dollar-neutral long/short book: weights = demeaned z-score (formed at t-1) earn return t."""
    w = signal_z.sub(signal_z.mean(axis=1), axis=0)
    w = w.div(w.abs().sum(axis=1).replace(0.0, np.nan), axis=0).fillna(0.0)
    return (w.shift(1) * rets).sum(axis=1, min_count=1)


def _sharpe(r: pd.Series) -> float:
    r = r.dropna()
    sd = r.std(ddof=1)
    return float(r.mean() / sd * np.sqrt(PPY)) if sd > 0 else float("nan")


def main() -> None:
    close = _close_panel(UNIVERSE)
    print(
        f"loaded {close.shape[1]} symbols, {close.shape[0]} days "
        f"({close.index[0].date()} -> {close.index[-1].date()})\n"
    )
    rets = close.pct_change(fill_method=None)
    fwd = rets.shift(-1)  # forward 1d return realized after the signal date (for IC)

    raw = {
        "momentum_12_1": _momentum(rets),
        "low_vol_63d": _low_vol(rets),
        "reversal_5d": _reversal(rets),
        "high_prox_252": _high_prox(close),
    }
    z = {k: _zscore(v) for k, v in raw.items()}

    # ---- standalone IC + standalone L/S Sharpe per signal ----
    print("=== standalone signals ===")
    ics: dict[str, float] = {}
    sharpes: dict[str, float] = {}
    standalone_books: dict[str, pd.Series] = {}
    for name, sz in z.items():
        ic = information_coefficient(sz.shift(1), fwd)  # signal at t-1 vs return realized at t
        book = _ls_book(sz, rets)
        ics[name] = ic
        sharpes[name] = _sharpe(book)
        standalone_books[name] = book
        print(f"  {name:15s}: IC {ic:+.4f}   standalone L/S Sharpe {sharpes[name]:+.2f}")
    mean_ic = float(np.mean(list(ics.values())))
    best_name = max(sharpes, key=lambda k: sharpes[k])
    best_sharpe = sharpes[best_name]
    print(f"\n  mean |IC|-signed across 4 signals: {mean_ic:+.4f}")
    print(f"  best single signal: {best_name}  (Sharpe {best_sharpe:+.2f})")

    # ---- signal correlations (breadth only pays if signals are low-correlation) ----
    book_df = pd.DataFrame(standalone_books).dropna()
    corr = book_df.corr()
    off = corr.to_numpy()[np.triu_indices(4, k=1)]
    print(f"\n  mean pairwise correlation of standalone books: {off.mean():+.3f} "
          f"(range {off.min():+.3f}..{off.max():+.3f})")

    # ---- COMBINE (a): raw average of the 4 z-scores ----
    raw_avg = sum(z.values()) / len(z)
    raw_book = _ls_book(raw_avg, rets)
    raw_sharpe = _sharpe(raw_book)

    # ---- COMBINE (b): decorrelate the 4 signal time series per name, then average ----
    # For each asset, take its 4 signal series over time, Löwdin-whiten them so the 4 columns
    # are mutually uncorrelated, then z-score cross-sectionally and average.
    orth_scores: dict[str, pd.DataFrame] = {k: pd.DataFrame(index=close.index) for k in z}
    sig_names = list(z.keys())
    for name in UNIVERSE:
        per_name = pd.DataFrame({k: z[k][name] for k in sig_names}).dropna()
        if per_name.shape[0] < 10:
            continue
        wh = symmetric_orthogonalize(per_name)
        for k in sig_names:
            orth_scores[k][name] = wh[k]
    orth_z = {k: _zscore(v) for k, v in orth_scores.items()}
    orth_avg = sum(orth_z.values()) / len(orth_z)
    orth_book = _ls_book(orth_avg, rets)
    orth_sharpe = _sharpe(orth_book)

    print("\n=== combined books ===")
    print(f"  raw-average composite        : Sharpe {raw_sharpe:+.2f}")
    print(f"  orthogonalized composite     : Sharpe {orth_sharpe:+.2f}")
    print(f"  best single signal           : Sharpe {best_sharpe:+.2f}  ({best_name})")
    beat_raw = raw_sharpe > best_sharpe
    beat_orth = orth_sharpe > best_sharpe
    print(f"  raw-avg beats best single?   : {beat_raw}")
    print(f"  orth   beats best single?    : {beat_orth}")

    # ---- fundamental law: predicted IR vs realized IR of the composite ----
    # IC of the composite forecast itself, vs forward returns
    comp_ic_raw = information_coefficient(raw_avg.shift(1), fwd)
    comp_ic_orth = information_coefficient(orth_avg.shift(1), fwd)
    pred_ir = fundamental_law(mean_ic, breadth=4)  # IR ≈ IC·√4 = 2·IC per bet
    # realized "IR" of the daily composite book = its annualized Sharpe (long/short, ~benchmark 0)
    print("\n=== fundamental law (IR = IC · √breadth) ===")
    print(f"  mean per-signal IC           : {mean_ic:+.4f}")
    print(f"  predicted IR (IC·√4, per-bet): {pred_ir:+.4f}")
    print(f"  composite IC (raw avg)       : {comp_ic_raw:+.4f}")
    print(f"  composite IC (orth)          : {comp_ic_orth:+.4f}")
    print(f"  realized composite Sharpe    : raw {raw_sharpe:+.2f} / orth {orth_sharpe:+.2f}")
    print("  NOTE: the per-bet law predicts IR per *independent annual bet*, not the daily")
    print("        book Sharpe; the empirical test is composite-IC vs single-IC and Sharpe lift.")
    ic_lift = comp_ic_orth > max(ics.values())
    print(f"  composite IC beats best single IC?: {ic_lift} "
          f"(best single IC {max(ics.values()):+.4f})")

    # ---- honest validation on the composite book ----
    best_combined = orth_book if orth_sharpe >= raw_sharpe else raw_book
    rep = honesty_report(best_combined.dropna(), n_trials=10, periods_per_year=PPY)
    print("\n=== honesty_report on the best composite book (n_trials=10) ===")
    print(f"  n_obs {rep.n_obs} ({rep.observed_years:.1f}y)  naive Sharpe {rep.naive_sharpe:+.2f}  "
          f"Lo Sharpe {rep.lo_sharpe:+.2f}")
    print(f"  PSR {rep.psr:.3f}  required_years {rep.required_years:.1f}  "
          f"surviving Sharpe {rep.surviving_sharpe:+.2f}")
    print(f"  SIGNIFICANT (clears PSR + survives Harvey-Liu haircut): {rep.significant}")

    # ---- verdict ----
    print("\n=== VERDICT ===")
    helped = beat_raw or beat_orth
    if helped:
        print("  Combining the 4 signals BEAT the best single signal on Sharpe.")
        print(f"  best single {best_sharpe:+.2f} -> composite "
              f"{max(raw_sharpe, orth_sharpe):+.2f}. Breadth thesis SUPPORTED on this slice.")
    else:
        print("  Combining did NOT beat the best single signal on Sharpe.")
        print(f"  best single {best_sharpe:+.2f} vs composite "
              f"{max(raw_sharpe, orth_sharpe):+.2f}. Breadth thesis NOT supported on this slice")
        print("  (signals too correlated / too few names for √breadth to pay).")
    print(f"  Orthogonalization vs raw average: "
          f"{'helped' if orth_sharpe > raw_sharpe else 'did not help'} "
          f"(orth {orth_sharpe:+.2f} vs raw {raw_sharpe:+.2f}).")


if __name__ == "__main__":
    main()
