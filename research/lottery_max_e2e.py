"""End-to-end backtest of the MAX lottery-aversion cross-sectional factor.

Mechanism (Bali, Cakici, Whitelaw 2011, JFE): stocks with high maximum daily
return over the past N=21 days ("lottery-like") are demanded by investors who
overpay for right-tail upside — they subsequently underperform. Long the low-MAX
quintile, short the high-MAX quintile, monthly rebalance, dollar-neutral.

This script runs the mandatory ``run_experiment`` chokepoint on the committed
90-symbol US baseline (2004-01→2026-06, ~22 years), filtered to individual
stocks (ETFs excluded to avoid diluting the lottery mechanism). Reports:

  * five-fold OOS Sharpe with per-fold breakdown (worst-fold isolated)
  * standalone Sharpe at 1x cost (5 bps) and 2x cost (10 bps)
  * regime decomposition (GFC 2008, COVID 2020, hike 2022, plus recent segments)
  * correlation vs an existing-book proxy (SPY buy-hold, cs_momentum ETF book,
    trend-following ETF book)
  * a long-only variant (long-only low-MAX quintile tilt) for pod deployment
  * a robustness variant using realized skewness at 63d, and 5-day MAX sensitivity

Run:  uv run python research/lottery_max_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.alpha.lottery import max_lottery_score, realized_skew_score
from quant.backtest.regime import regime_breakdown
from quant.core.symbols import Symbol
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.splits import purged_embargo_split
from quant.experiment.vault_gate import panel_signal

LEDGER = Path("research/ledger")
BASELINE_ROOT = Path("market_data")
START = datetime(2004, 1, 1, tzinfo=UTC)
END = datetime(2026, 6, 26, tzinfo=UTC)

# Sector ETFs, broad-market ETFs, commodity/bond ETFs, index proxies — excluded
# because a diversified basket has a materially different MAX distribution than
# a single stock (a diversified fund can't spike +15% on a Tuesday).
_ETF_EXCLUDE = {
    "SPY",
    "QQQ",
    "IWM",
    "DIA",
    "TLT",
    "GLD",
    "DBC",
    "XLB",
    "XLE",
    "XLF",
    "XLI",
    "XLK",
    "XLP",
    "XLU",
    "XLV",
    "XLY",
}

FEE_BPS = 5.0
FEE_BPS_2X = 10.0


def _load_us_baseline_close() -> pd.DataFrame:
    """Read every 1d CSV under ``market_data/us/stock/*/1d/bars.csv`` into a wide close panel."""
    store = CsvBarStore(root=BASELINE_ROOT)
    root = BASELINE_ROOT / "us" / "stock"
    tickers = sorted(p.name for p in root.iterdir() if p.is_dir())
    series: dict[str, pd.Series] = {}
    for t in tickers:
        sym = Symbol(market="us", kind="stock", code=t)
        df = store.read_bars(sym, "1d", start=START, end=END)
        if df.empty:
            continue
        series[t] = df.set_index("ts")["close"].astype(float)
    return pd.concat(series, axis=1).sort_index()


def _stock_universe(close: pd.DataFrame) -> pd.DataFrame:
    keep = [c for c in close.columns if c not in _ETF_EXCLUDE]
    return close[keep]


def _fold_sharpes(
    oos: pd.Series, folds: list[tuple[pd.DatetimeIndex, pd.DatetimeIndex]]
) -> list[float]:
    """Per-fold annualized Sharpe from the concatenated OOS series."""
    out = []
    for _, test in folds:
        seg = oos.reindex(test).dropna()
        if len(seg) < 2 or seg.std(ddof=0) == 0:
            out.append(float("nan"))
        else:
            out.append(float(seg.mean() / seg.std(ddof=0) * np.sqrt(252)))
    return out


def _existing_book_returns(close: pd.DataFrame) -> pd.DataFrame:
    """Proxy return series for the existing book, to correlation-check the new L/S signal.

    Uses only the committed baseline so this runs offline:

      * ``SPY`` — pure long US equity (represents any long-biased sleeve).
      * ``cs_mom_sectors`` — a monthly-rebalanced top-3 sector ETF momentum book
        (rough proxy for CSMomentum applied to sectors).
      * ``trend_spy`` — SPY with a 200-day MA overlay (in-market when close>MA200).
    """
    spy = (
        close["SPY"].pct_change(fill_method=None)
        if "SPY" in close.columns
        else pd.Series(dtype=float)
    )

    sector_cols = [
        c
        for c in ["XLK", "XLE", "XLF", "XLI", "XLB", "XLV", "XLP", "XLU", "XLY"]
        if c in close.columns
    ]
    if sector_cols:
        sec = close[sector_cols].pct_change(fill_method=None)
        mom = close[sector_cols].pct_change(63)
        month_reb = mom.resample("ME").last().rank(axis=1, ascending=False)
        top3 = (month_reb <= 3).astype(float)
        w = top3.div(top3.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
        w = w.reindex(index=sec.index, method="ffill").fillna(0.0).shift(1)
        cs_mom_sectors = (w * sec).sum(axis=1)
    else:
        cs_mom_sectors = pd.Series(dtype=float)

    if "SPY" in close.columns:
        ma200 = close["SPY"].rolling(200).mean()
        in_mkt = (close["SPY"] > ma200).astype(float).shift(1)
        trend_spy = spy * in_mkt
    else:
        trend_spy = pd.Series(dtype=float)

    return pd.DataFrame(
        {"SPY_buy_hold": spy, "cs_mom_sectors": cs_mom_sectors, "trend_spy": trend_spy}
    )


def _annualized_sharpe(series: pd.Series) -> float:
    x = series.dropna()
    if len(x) < 2 or x.std(ddof=0) == 0:
        return float("nan")
    return float(x.mean() / x.std(ddof=0) * np.sqrt(252))


def _max_drawdown(series: pd.Series) -> float:
    eq = (1 + series.dropna()).cumprod()
    if eq.empty:
        return float("nan")
    return float((eq / eq.cummax() - 1).min())


def _run_family(
    close: pd.DataFrame,
    score_fn,
    *,
    family: str,
    long_short: bool,
    n_trials: int,
    fee_bps: float,
    ascending: bool = True,
) -> dict:
    """Run one variant through ``run_experiment`` and collect summary metrics."""
    score = score_fn(close)
    bundle = {"close": close}
    signal = panel_signal(score, frac=0.2, long_short=long_short, ascending=ascending)
    res = run_experiment(
        signal,
        bundle,
        family=family,
        lookback=63,  # trailing window needed by score
        holding=21,  # monthly rebalance
        n_trials=n_trials,
        ledger_root=LEDGER,
        fee_bps=fee_bps,
        market="us.stock",
        stack="alpha",
        n_folds=5,
        use_ledger_trials=False,  # keep this run's DSR self-contained; historical ledger noise stays out
    )
    oos = res.detail["oos_returns"]
    # rebuild the same fold boundaries so we can slice for per-fold Sharpe
    folds = purged_embargo_split(close.index, n_folds=5, embargo=63)
    fold_sr = _fold_sharpes(oos, folds)
    return {
        "family": family,
        "verdict": res.verdict,
        "sharpe_gross_gates": float(res.sharpe),
        "dsr_prob": float(res.detail.get("metrics", {}).get("sharpe", 0)),
        "gates": [(g.name, g.severity.value) for g in res.gates],
        "fold_sr": fold_sr,
        "fold_mean": float(np.nanmean(fold_sr)),
        "fold_worst": float(np.nanmin(fold_sr)),
        "max_dd": float(res.detail["max_dd"]),
        "oos_returns": oos,
    }


def main() -> None:
    print("== MAX Lottery-Aversion cross-sectional (Bali-Cakici-Whitelaw 2011) ==\n")

    print("Loading US baseline...")
    close = _load_us_baseline_close()
    close_stocks = _stock_universe(close)
    print(f"  full baseline: {close.shape}   stock-only universe: {close_stocks.shape}")
    print(f"  span: {close_stocks.index.min().date()} -> {close_stocks.index.max().date()}\n")

    print("Variants (3 trials): MAX21 (headline), MAX5 (sensitivity), realized_skew63 (cousin)\n")

    variants = [
        ("max_lottery_21", lambda c: max_lottery_score(c, window=21), True, True),
        ("max_lottery_5", lambda c: max_lottery_score(c, window=5), True, True),
        ("realized_skew_63", lambda c: realized_skew_score(c, window=63), True, True),
    ]
    ls_results = []
    for family, score_fn, long_short, ascending in variants:
        r = _run_family(
            close_stocks,
            score_fn,
            family=family,
            long_short=long_short,
            ascending=ascending,
            n_trials=3,
            fee_bps=FEE_BPS,
        )
        ls_results.append(r)
        print(
            f"  {family:22} verdict={r['verdict']:8} gate_sharpe={r['sharpe_gross_gates']:+.3f}"
            f" mean_fold={r['fold_mean']:+.2f} worst={r['fold_worst']:+.2f} max_dd={r['max_dd']:+.2%}"
        )
        print(f"    per-fold Sharpe: {[f'{s:+.2f}' for s in r['fold_sr']]}")
        print(f"    gates: {r['gates']}\n")

    print("== 2x cost robustness (fee=10 bps) ==")
    for family, score_fn, long_short, ascending in variants:
        r2x = _run_family(
            close_stocks,
            score_fn,
            family=f"{family}_2x",
            long_short=long_short,
            ascending=ascending,
            n_trials=3,
            fee_bps=FEE_BPS_2X,
        )
        print(
            f"  {family:22} 2x_verdict={r2x['verdict']:8}"
            f" gate_sharpe={r2x['sharpe_gross_gates']:+.3f}"
            f" mean_fold={r2x['fold_mean']:+.2f} worst={r2x['fold_worst']:+.2f}"
        )
    print()

    print("== Long-only tilt (low-MAX quintile, no shorts — deployable in propshop) ==")
    long_only = _run_family(
        close_stocks,
        lambda c: max_lottery_score(c, window=21),
        family="max_lottery_21_LO",
        long_short=False,
        ascending=True,
        n_trials=3,
        fee_bps=FEE_BPS,
    )
    print(
        f"  max_lottery_21_LO      verdict={long_only['verdict']:8}"
        f" gate_sharpe={long_only['sharpe_gross_gates']:+.3f}"
        f" mean_fold={long_only['fold_mean']:+.2f} worst={long_only['fold_worst']:+.2f}"
        f" max_dd={long_only['max_dd']:+.2%}\n"
    )

    # ---- correlation vs the existing book (I.2 diversifier check) ----
    print("== Correlation vs existing-book proxies (daily OOS returns) ==")
    existing = _existing_book_returns(close)
    headline = ls_results[0]["oos_returns"].rename("max_lottery_21_LS")
    aligned = pd.concat([headline] + [existing[c] for c in existing.columns], axis=1).dropna()
    corr = aligned.corr().iloc[0]
    print(corr.to_string())
    print()

    # ---- regime decomposition ----
    print("== Regime decomposition (headline max_lottery_21 L/S, 1x cost) ==")
    regimes = {
        "gfc_2008": ("2007-10-01", "2009-03-31"),
        "covid_2020": ("2020-02-01", "2020-04-30"),
        "hike_2022": ("2022-01-01", "2022-12-31"),
        "bull_2020_2021": ("2020-05-01", "2021-12-31"),
        "recent_2023_2025": ("2023-01-01", "2025-12-31"),
    }
    rb = regime_breakdown(headline, regimes=regimes)
    print(rb.to_string())
    print()

    # ---- headline standalone metrics ----
    print("== Headline (max_lottery_21 L/S, 1x cost) ==")
    hh = headline.dropna()
    print(f"  Sharpe (OOS full):       {_annualized_sharpe(hh):+.3f}")
    print(f"  Max drawdown (OOS full): {_max_drawdown(hh):+.2%}")
    print(f"  N days OOS:              {len(hh)}")
    print(f"  Per-fold Sharpe:         {[f'{s:+.2f}' for s in ls_results[0]['fold_sr']]}")
    print(f"  Worst fold Sharpe:       {ls_results[0]['fold_worst']:+.2f}")
    print()


if __name__ == "__main__":
    main()
