"""Validation backtest for the cointegration pairs-trading strategy.

Primary market: US equities (S&P 500 constituents), real daily OHLCV from
the ``plotly/datasets/all_stocks_5yr.csv`` mirror (2013-02-08 → 2018-02-07,
1259 trading days, 505 names). This is the only multi-name US-equity OHLC
source reachable inside the sandbox allowlist (yfinance / ccxt / Yahoo /
Alpaca / Stooq are all 403-blocked — see research/meta/).

Everything below is dollar-neutral, market-neutral pairs trading:
  - select cointegrated pairs *in-sample only* (Engle-Granger ADF on train),
  - trade the rolling z-score of the causal spread with the shipped
    ``PairsTrading`` strategy,
  - book a dollar-neutral two-leg P&L with 5 bps/side US equity costs,
  - report **out-of-sample** numbers only (70/30 split + 5-fold expanding
    walk-forward), parameter stability, regime breakdown, and correlation
    against the existing long-only book.

Run:  uv run python research/pairs_trading_backtest.py
"""

from __future__ import annotations

import io
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

from quant.strategy.bb_reversion import BBReversion
from quant.strategy.pairs_trading import (
    PairsTrading,
    build_spread,
    engle_granger,
)
from quant.strategy.sma_crossover import SmaCrossover

DATA = Path(__file__).resolve().parent / "data" / "all_stocks_5yr.csv"
URL = "https://raw.githubusercontent.com/plotly/datasets/master/all_stocks_5yr.csv"

# Economically-motivated, same-sector candidate pairs (all in the dataset).
CANDIDATE_PAIRS: list[tuple[str, str]] = [
    ("KO", "PEP"),
    ("XOM", "CVX"),
    ("JPM", "BAC"),
    ("GS", "MS"),
    ("V", "MA"),
    ("HD", "LOW"),
    ("WMT", "TGT"),
    ("UPS", "FDX"),
    ("DUK", "SO"),
    ("MCD", "YUM"),
    ("AXP", "COF"),
    ("CAT", "DE"),
    ("T", "VZ"),
    ("CVS", "WBA"),
    ("AMGN", "GILD"),
    ("LMT", "NOC"),
    ("MSFT", "ORCL"),
    ("WFC", "USB"),
    ("PNC", "USB"),
    ("MET", "PRU"),
    ("COP", "EOG"),
    ("SLB", "HAL"),
    ("AAPL", "MSFT"),
    ("ADBE", "CRM"),
    ("NEE", "D"),
    ("SPG", "O"),
    ("EMR", "ETN"),
    ("ITW", "PH"),
    ("TRV", "ALL"),
    ("BK", "STT"),
]

COST_PER_SIDE = 0.0005  # US equity: 5 bps per side, both legs.
COINT_TSTAT = -3.0  # residual-based Dickey-Fuller cutoff for "cointegrated".
PPY = 252


# ----------------------------- data -----------------------------


def load_panel() -> pd.DataFrame:
    """Wide close panel (date index x ticker)."""
    if DATA.exists():
        raw = DATA.read_bytes()
    else:
        req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0"})
        raw = urllib.request.urlopen(req, timeout=90).read()
        DATA.parent.mkdir(parents=True, exist_ok=True)
        DATA.write_bytes(raw)
    df = pd.read_csv(io.BytesIO(raw))
    df["date"] = pd.to_datetime(df["date"], utc=True)
    wide = df.pivot(index="date", columns="Name", values="close").sort_index()
    return wide


# ----------------------------- metrics -----------------------------


def metrics(returns: pd.Series) -> dict[str, float]:
    r = returns.dropna()
    if len(r) < 5 or r.std() == 0:
        return {"sharpe": 0.0, "ann_ret": 0.0, "ann_vol": 0.0, "maxdd": 0.0, "calmar": 0.0}
    sharpe = float(r.mean() / r.std() * np.sqrt(PPY))
    ann_ret = float(r.mean() * PPY)
    ann_vol = float(r.std() * np.sqrt(PPY))
    equity = (1.0 + r).cumprod()
    dd = float((equity / equity.cummax() - 1.0).min())
    calmar = float(ann_ret / abs(dd)) if dd < 0 else 0.0
    return {"sharpe": sharpe, "ann_ret": ann_ret, "ann_vol": ann_vol, "maxdd": dd, "calmar": calmar}


# ----------------------------- one pair P&L -----------------------------


def position_from_signal(sig: object) -> pd.Series:
    """Reconstruct the {-1,0,+1} spread position from the Signal events."""
    longs = sig.long_entries.astype(int).cumsum() - sig.long_exits.astype(int).cumsum()  # type: ignore[attr-defined]
    shorts = sig.short_entries.astype(int).cumsum() - sig.short_exits.astype(int).cumsum()  # type: ignore[attr-defined]
    return (longs - shorts).astype(float)


def pair_returns(
    a: pd.Series,
    b: pd.Series,
    alpha: float,
    beta: float,
    strat: PairsTrading,
    cost: float = COST_PER_SIDE,
) -> pd.Series:
    """Dollar-neutral, cost-charged daily return stream for one pair.

    ``alpha`` / ``beta`` are the *frozen* Engle-Granger coefficients (fit on a
    training window only). Long the spread = long $1/(1+beta) of A, short
    $beta/(1+beta) of B (gross notional 1). Holding P&L uses *lagged* weights
    (decided at t-1, earned over t-1→t); turnover cost is charged at the bar
    weights change. No look-ahead anywhere.
    """
    a = a.astype(float).reset_index(drop=True)
    b = b.astype(float).reset_index(drop=True)
    spread = build_spread(a, b, beta=beta, alpha=alpha)
    sig = strat.signals(spread)
    pos = position_from_signal(sig).reset_index(drop=True)

    g = 1.0 + abs(beta)
    w_a = (pos / g).fillna(0.0)
    w_b = (-pos * beta / g).fillna(0.0)

    r_a = a.pct_change().fillna(0.0)
    r_b = b.pct_change().fillna(0.0)
    hold = w_a.shift(1).fillna(0.0) * r_a + w_b.shift(1).fillna(0.0) * r_b
    turnover = w_a.diff().abs().fillna(w_a.abs()) + w_b.diff().abs().fillna(w_b.abs())
    return hold - cost * turnover


# ----------------------------- portfolio over pairs -----------------------------


Fitted = dict[tuple[str, str], tuple[float, float]]  # (x,y) -> (alpha, beta)


def fit_pairs(panel: pd.DataFrame, pairs: list[tuple[str, str]]) -> Fitted:
    """Fit Engle-Granger coefficients on the supplied (train) window and keep
    only the pairs that pass the cointegration screen."""
    out: Fitted = {}
    for x, y in pairs:
        if x not in panel.columns or y not in panel.columns:
            continue
        s = panel[[x, y]].dropna()
        if len(s) < 120:
            continue
        alpha, beta, tstat = engle_granger(s[x], s[y])
        if np.isfinite(tstat) and tstat < COINT_TSTAT and 0.1 < beta < 10.0:
            out[(x, y)] = (alpha, beta)
    return out


def portfolio_returns(
    panel: pd.DataFrame,
    fitted: Fitted,
    strat: PairsTrading,
) -> pd.Series:
    """Equal-weight sleeve across the fitted pairs, using frozen coefficients."""
    streams = []
    for (x, y), (alpha, beta) in fitted.items():
        s = panel[[x, y]].dropna()
        if len(s) < strat.lookback + 5:
            continue
        r = pair_returns(s[x], s[y], alpha, beta, strat)
        r.index = s.index
        streams.append(r)
    if not streams:
        return pd.Series(dtype=float)
    mat = pd.concat(streams, axis=1)
    return mat.mean(axis=1)  # equal capital per selected pair


# ----------------------------- evaluation protocols -----------------------------


def split_70_30(panel: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    n = len(panel)
    cut = int(n * 0.7)
    return panel.iloc[:cut], panel.iloc[cut:]


def expanding_walk_forward(
    panel: pd.DataFrame, strat: PairsTrading, n_folds: int = 5, min_train_frac: float = 0.4
) -> tuple[pd.Series, pd.DataFrame]:
    """Re-select cointegrated pairs on an expanding train, trade the next
    block OOS, concatenate the OOS streams. Returns (oos_returns, per_fold)."""
    n = len(panel)
    min_train = int(n * min_train_frac)
    test_len = (n - min_train) // n_folds
    oos_parts = []
    rows = []
    for k in range(n_folds):
        tr_end = min_train + k * test_len
        te_end = tr_end + test_len if k < n_folds - 1 else n
        train = panel.iloc[:tr_end]
        test = panel.iloc[max(0, tr_end - strat.lookback) : te_end]
        fitted = fit_pairs(train, CANDIDATE_PAIRS)
        if not fitted:
            continue
        r_full = portfolio_returns(test, fitted, strat)
        # Drop the warm-up rows that overlap the train tail.
        r_oos = r_full.loc[r_full.index >= panel.index[tr_end]]
        oos_parts.append(r_oos)
        m = metrics(r_oos)
        rows.append({"fold": k + 1, "n_pairs": len(fitted), "test_days": len(r_oos), **m})
    oos = pd.concat(oos_parts).sort_index() if oos_parts else pd.Series(dtype=float)
    return oos, pd.DataFrame(rows)


# ----------------------------- existing-book correlation -----------------------------


def existing_book_returns(panel: pd.DataFrame) -> pd.DataFrame:
    """Daily returns of representative long-biased strategies on this universe,
    for the diversification-correlation check."""
    liquid = ["AAPL", "MSFT", "JPM", "XOM", "KO", "HD", "WMT", "CVX", "PEP", "MCD"]
    liquid = [t for t in liquid if t in panel.columns]
    proxy = panel[liquid].dropna()
    mkt = proxy.pct_change().mean(axis=1)  # equal-weight market proxy

    def _bars(close: pd.Series) -> pd.DataFrame:
        return pd.DataFrame(
            {
                "ts": close.index,
                "open": close.to_numpy(),
                "high": close.to_numpy(),
                "low": close.to_numpy(),
                "close": close.to_numpy(),
                "volume": 0.0,
            }
        ).reset_index(drop=True)

    ew = proxy.mean(axis=1)
    from quant.backtest.vbt_engine import VBTEngine

    eng = VBTEngine(fees_bps=5.0)
    sma = eng.run(_bars(ew), SmaCrossover(20, 50))
    bb = eng.run(_bars(ew), BBReversion(bb_window=20, trend_window=200, max_hold=10))
    out = pd.DataFrame(
        {
            "buy_hold_mkt": mkt,
            "sma_xover": sma.equity.pct_change().reindex(ew.index).to_numpy()
            if len(sma.equity)
            else np.nan,
            "bb_reversion": bb.equity.pct_change().reindex(ew.index).to_numpy()
            if len(bb.equity)
            else np.nan,
        }
    )
    return out


# ----------------------------- regimes -----------------------------

REGIMES: dict[str, tuple[str, str]] = {
    "2013-2014 low-vol bull": ("2013-02-08", "2014-12-31"),
    "2015H2-2016Q1 China/oil stress": ("2015-07-01", "2016-02-29"),
    "2016-2017 melt-up": ("2016-03-01", "2017-12-31"),
    "2018 vol spike (tail)": ("2018-01-01", "2018-02-07"),
}


def fmt(m: dict[str, float]) -> str:
    return (
        f"Sharpe {m['sharpe']:+.2f} | ann_ret {m['ann_ret']:+.1%} | "
        f"ann_vol {m['ann_vol']:.1%} | maxDD {m['maxdd']:+.1%} | Calmar {m['calmar']:+.2f}"
    )


def crypto_appendix() -> None:
    """SUPPLEMENTARY robustness only — never part of acceptance. BTC/ETH is the
    canonical crypto pair; coinmetrics daily reference rates are the only
    crypto source reachable in-sandbox. Crypto costs are 10 bps/side. The
    value of this table is the recent 2020-2025 regimes the 2013-2018 equity
    sample cannot reach, NOT the (rocket-ship-inflated) absolute level."""
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        from data_loader import fetch_coin, slice_window
    except Exception as exc:  # pragma: no cover
        print(f"  (crypto appendix skipped: {exc})")
        return
    try:
        btc = fetch_coin("btc")
        eth = fetch_coin("eth")
    except Exception as exc:  # pragma: no cover
        print(f"  (crypto appendix skipped — data unreachable: {exc})")
        return

    btc = slice_window(btc, "2018-01-01")
    eth = slice_window(eth, "2018-01-01")
    merged = pd.merge(
        btc[["ts", "close"]].rename(columns={"close": "BTC"}),
        eth[["ts", "close"]].rename(columns={"close": "ETH"}),
        on="ts",
    ).set_index("ts")
    n = len(merged)
    cut = int(n * 0.7)
    train, test = merged.iloc[:cut], merged.iloc[cut:]
    alpha, beta, tstat = engle_granger(train["BTC"], train["ETH"])
    base = PairsTrading(lookback=60, entry_z=2.0, exit_z=0.5, stop_z=4.0)
    print(f"  BTC/ETH 2018→2026: {n} days, train DF t-stat {tstat:.2f}, β {beta:.2f}")
    fitted = {("BTC", "ETH"): (alpha, beta)}
    is_r = portfolio_returns(train, fitted, base)
    te_ext = merged.iloc[max(0, cut - base.lookback) :]
    oos_r = portfolio_returns(te_ext, fitted, base)
    oos_r = oos_r.loc[oos_r.index >= test.index[0]]
    # crypto cost = 10 bps/side: recompute the pair stream with that cost.
    oos_r10 = pair_returns(te_ext["BTC"], te_ext["ETH"], alpha, beta, base, cost=0.0010)
    oos_r10.index = te_ext.index
    oos_r10 = oos_r10.loc[oos_r10.index >= test.index[0]]
    print(f"  IN-SAMPLE (5bps) : {fmt(metrics(is_r))}")
    print(f"  OUT-SAMPLE (10bps): {fmt(metrics(oos_r10))}")
    full = pair_returns(merged["BTC"], merged["ETH"], alpha, beta, base, cost=0.0010)
    full.index = merged.index
    cregimes = {
        "2020-2021 bull": ("2020-01-01", "2021-12-31"),
        "2022 bear (rate hikes)": ("2022-01-01", "2022-12-31"),
        "2023-2025 recovery": ("2023-01-01", "2026-12-31"),
    }
    for label, (s0, s1) in cregimes.items():
        seg = full.loc[
            (full.index >= pd.Timestamp(s0, tz="UTC")) & (full.index <= pd.Timestamp(s1, tz="UTC"))
        ]
        print(f"  {label:24s}: {fmt(metrics(seg))}")


def main() -> None:
    panel = load_panel()
    print(
        f"Panel: {panel.shape[0]} days x {panel.shape[1]} tickers, "
        f"{panel.index[0].date()} -> {panel.index[-1].date()}\n"
    )

    base = PairsTrading(lookback=60, entry_z=2.0, exit_z=0.5, stop_z=4.0)

    # ---- full-sample cointegration screen (descriptive) ----
    fit_full = fit_pairs(panel, CANDIDATE_PAIRS)
    print(
        f"Cointegrated pairs (full-sample screen, DF t < {COINT_TSTAT}): "
        f"{len(fit_full)}/{len(CANDIDATE_PAIRS)}"
    )
    print("  " + ", ".join(f"{x}/{y}(β{b:.2f})" for (x, y), (_, b) in fit_full.items()) + "\n")

    # ---- 70/30 OOS: fit coefficients + select on train, report on test ----
    train, test = split_70_30(panel)
    fit_train = fit_pairs(train, CANDIDATE_PAIRS)
    is_ret = portfolio_returns(train, fit_train, base)
    test_ext = panel.iloc[max(0, len(train) - base.lookback) :]
    oos_ret = portfolio_returns(test_ext, fit_train, base)
    oos_ret = oos_ret.loc[oos_ret.index >= test.index[0]]
    print("=== 70/30 split (coefficients + pair selection on TRAIN only) ===")
    print(f"  selected pairs (train): {len(fit_train)}")
    print(f"  IN-SAMPLE  : {fmt(metrics(is_ret))}")
    print(f"  OUT-SAMPLE : {fmt(metrics(oos_ret))}\n")

    # ---- 5-fold expanding walk-forward ----
    oos_wf, per_fold = expanding_walk_forward(panel, base, n_folds=5)
    print("=== 5-fold expanding walk-forward (OOS only) ===")
    if not per_fold.empty:
        for _, row in per_fold.iterrows():
            print(
                f"  fold {int(row['fold'])}: {int(row['n_pairs'])} pairs, "
                f"{int(row['test_days'])}d  Sharpe {row['sharpe']:+.2f}  "
                f"ret {row['ann_ret']:+.1%}  maxDD {row['maxdd']:+.1%}"
            )
    print(f"  AGGREGATE OOS: {fmt(metrics(oos_wf))}\n")

    # ---- parameter stability (each evaluated on the same 70/30 OOS) ----
    print("=== parameter stability (70/30 OOS Sharpe) ===")
    grid = [(lb, ez) for lb in (40, 60, 90) for ez in (1.5, 2.0, 2.5)]
    for lb, ez in grid:
        s = PairsTrading(lookback=lb, entry_z=ez, exit_z=0.5, stop_z=4.0)
        te = panel.iloc[max(0, len(train) - s.lookback) :]
        r = portfolio_returns(te, fit_train, s)
        r = r.loc[r.index >= test.index[0]]
        m = metrics(r)
        tag = " <- base" if (lb, ez) == (60, 2.0) else ""
        print(
            f"  lookback={lb:>2} entry_z={ez:<3}: Sharpe {m['sharpe']:+.2f} "
            f"ret {m['ann_ret']:+.1%} maxDD {m['maxdd']:+.1%}{tag}"
        )
    print()

    # ---- regime breakdown (full-sample selection, descriptive) ----
    print("=== regime breakdown (pairs = full-sample cointegrated set) ===")
    full_ret = portfolio_returns(panel, fit_full, base)
    full_ret.index = pd.to_datetime(full_ret.index, utc=True)
    print(f"  FULL 2013-2018: {fmt(metrics(full_ret))}")
    for label, (s0, s1) in REGIMES.items():
        seg = full_ret.loc[
            (full_ret.index >= pd.Timestamp(s0, tz="UTC"))
            & (full_ret.index <= pd.Timestamp(s1, tz="UTC"))
        ]
        print(f"  {label:32s}: {fmt(metrics(seg))}")
    print()

    # ---- correlation with the existing long-only book ----
    print("=== correlation vs existing long-biased book (daily returns) ===")
    book = existing_book_returns(panel)
    aligned = pd.concat([full_ret.rename("pairs_trading"), book], axis=1).dropna()
    corr = aligned.corr()["pairs_trading"].drop("pairs_trading")
    for k, v in corr.items():
        print(f"  corr(pairs_trading, {k:14s}) = {v:+.3f}")
    print()

    # ---- SUPPLEMENTARY crypto cross-check (NOT part of acceptance) ----
    print("=== SUPPLEMENTARY crypto robustness: BTC/ETH (NOT in acceptance) ===")
    crypto_appendix()


if __name__ == "__main__":
    main()
