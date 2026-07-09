"""End-to-end residual-momentum backtest (Blitz-Huij-Martens 2011) on US mega-caps.

Runs the Blitz-Huij-Martens (2011) residual (idiosyncratic) 12-1 momentum on
the committed US mega-cap baseline (~74 individual stocks + SPY as the market),
2005-2026 daily.  Reports the acceptance-criteria table asked for by the routine
(headline basket 5-fold OOS Sharpe with per-fold detail, 2x-cost stress, param
stability, regime breakdown, correlation with SPY, DSR harness verdict).

The point of the exercise is: does stripping the market beta out of the momentum
score (residual momentum) survive net-of-cost on modern data, or has it decayed
into the same nothing that raw 12-1 momentum has?

    uv run python research/residual_momentum_e2e.py
"""

from __future__ import annotations

import tempfile
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.engine import VectorEngine
from quant.backtest.metrics import compute_metrics
from quant.core.symbols import Symbol
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.strategy.residual_momentum import (
    residual_momentum_long_weights,
    residual_momentum_ls_weights,
)

# --- Universe ------------------------------------------------------------
# The committed US baseline (market_data/us/stock/) has 90 tickers — 74 single
# names plus a handful of ETFs. We use SPY as the market benchmark and all
# single-name stocks as the residual-momentum universe.
ETFS = {
    "SPY",
    "QQQ",
    "IWM",
    "DIA",
    "GLD",
    "TLT",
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

# 22 years covers 2008 GFC, 2011 EU crisis, 2015 rate scare, 2018 vol shock,
# 2020 COVID crash+rebound, 2022 tightening bear, and post-2023 recovery.
START = datetime(2005, 1, 1, tzinfo=UTC)
END = datetime(2026, 1, 1, tzinfo=UTC)

FEE_BPS = 5.0  # US single-stock, per side (round-trip 10bps)


# --- Data ----------------------------------------------------------------


def _close_series(store: CsvBarStore, code: str) -> pd.Series | None:
    bars = store.read_bars(Symbol("us", "stock", code), "1d", start=START, end=END)
    if bars.empty:
        return None
    return bars.set_index("ts")["close"].astype(float)


def load_universe(store: CsvBarStore) -> tuple[pd.DataFrame, pd.Series]:
    """Return (close_panel, spy_returns), aligned on common trading days.

    ``close_panel`` covers all committed single-name US stocks (74 tickers).
    ``spy_returns`` is SPY's daily pct_change on the same index.
    """
    committed = sorted(
        p.name for p in (Path("market_data") / "us" / "stock").iterdir() if p.is_dir()
    )
    universe = [c for c in committed if c not in ETFS]
    series: dict[str, pd.Series] = {}
    for code in universe:
        s = _close_series(store, code)
        if s is not None:
            series[code] = s
    close = pd.DataFrame(series).sort_index()
    # Enforce a shared calendar so weights across names line up
    close = close.dropna(how="all", axis=0)
    spy = _close_series(store, "SPY")
    if spy is None:
        raise RuntimeError("SPY missing from committed baseline")
    spy = spy.reindex(close.index)
    return close, spy.pct_change(fill_method=None)


# --- Backtest primitives -------------------------------------------------


def _signal_from_weights(w: pd.DataFrame):
    def _fn(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return w.reindex(index=bundle["close"].index, columns=bundle["close"].columns).fillna(0.0)

    return _fn


def per_fold_sharpe(
    close: pd.DataFrame, weights: pd.DataFrame, *, n_folds: int, embargo: int, fee_bps: float
) -> list[float]:
    """Return per-fold OOS Sharpe (annualised, 252 periods/yr)."""
    engine = VectorEngine()
    from quant.experiment.splits import purged_embargo_split

    fee = fee_bps / 10_000.0
    rets = close.pct_change(fill_method=None)
    out: list[float] = []
    for _train, test in purged_embargo_split(close.index, n_folds=n_folds, embargo=embargo):
        w = weights.shift(1).reindex(close.loc[: test.max()].index).fillna(0.0)
        w_test = w.loc[test]
        dw = w_test.diff().abs().fillna(0.0)
        cost = dw.sum(axis=1) * fee
        port = (w_test * rets.loc[test]).sum(axis=1) - cost
        sh = float(port.mean() / port.std() * np.sqrt(252)) if port.std() > 0 else 0.0
        out.append(sh)
    _ = engine
    return out


def train_test_sharpe(
    close: pd.DataFrame, weights: pd.DataFrame, *, split: float, fee_bps: float
) -> tuple[float, float]:
    """70/30 walk-forward: train on first ``split`` of the sample, test on the rest."""
    fee = fee_bps / 10_000.0
    idx = close.index
    cut = int(len(idx) * split)
    rets = close.pct_change(fill_method=None)
    w = weights.shift(1).reindex(idx).fillna(0.0)
    train_idx = idx[:cut]
    test_idx = idx[cut:]

    def _sh(sub_idx: pd.DatetimeIndex) -> float:
        w_sub = w.loc[sub_idx]
        dw = w_sub.diff().abs().fillna(0.0)
        cost = dw.sum(axis=1) * fee
        port = (w_sub * rets.loc[sub_idx]).sum(axis=1) - cost
        if port.std() == 0.0:
            return 0.0
        return float(port.mean() / port.std() * np.sqrt(252))

    return _sh(train_idx), _sh(test_idx)


def full_sample_returns(close: pd.DataFrame, weights: pd.DataFrame, *, fee_bps: float) -> pd.Series:
    """Full-sample daily returns (net of turnover x cost)."""
    fee = fee_bps / 10_000.0
    rets = close.pct_change(fill_method=None)
    w = weights.shift(1).reindex(close.index).fillna(0.0)
    dw = w.diff().abs().fillna(0.0)
    cost = dw.sum(axis=1) * fee
    return (w * rets).sum(axis=1) - cost


def raw_momentum_ls_weights(
    close: pd.DataFrame, *, form: int = 252, gap: int = 21, frac: float = 0.2
) -> pd.DataFrame:
    """Control: classical (raw, non-residualised) 12-1 momentum L/S basket."""
    score = close.shift(gap) / close.shift(form) - 1.0
    idx = score.index
    assert isinstance(idx, pd.DatetimeIndex)
    per = pd.PeriodIndex(idx, freq="M")
    is_reb = np.empty(len(idx), dtype=bool)
    is_reb[0] = True
    is_reb[1:] = per[1:].to_numpy() != per[:-1].to_numpy()

    long_w = pd.DataFrame(np.nan, index=idx, columns=close.columns)
    short_w = pd.DataFrame(np.nan, index=idx, columns=close.columns)
    for i in np.flatnonzero(is_reb):
        s = score.iloc[i].dropna()
        if len(s) < 2:
            continue
        k = max(1, int(len(s) * frac))
        long_pick = s.nlargest(k).index
        short_pick = s.nsmallest(k).index
        lrow = pd.Series(0.0, index=close.columns)
        srow = pd.Series(0.0, index=close.columns)
        lrow[long_pick] = 1.0 / k
        srow[short_pick] = 1.0 / k
        long_w.iloc[i] = lrow.to_numpy()
        short_w.iloc[i] = srow.to_numpy()
    long_w = long_w.ffill().fillna(0.0)
    short_w = short_w.ffill().fillna(0.0)
    return 0.5 * long_w - 0.5 * short_w


# --- Reporting -----------------------------------------------------------


def _pick(oos: pd.Series, lo: str | None, hi: str | None) -> pd.Series:
    if lo is not None:
        oos = oos.loc[oos.index >= lo]
    if hi is not None:
        oos = oos.loc[oos.index <= hi]
    return oos


def regime_sharpe(oos: pd.Series) -> dict[str, tuple[float, int]]:
    """Sharpe by named regime slice."""
    slices = {
        "2005-2007 pre-GFC": ("2005-01-01", "2007-12-31"),
        "2008 GFC": ("2008-01-01", "2009-03-31"),
        "2009-2019 QE": ("2009-04-01", "2019-12-31"),
        "2020-2021 COVID": ("2020-01-01", "2021-12-31"),
        "2022 hike bear": ("2022-01-01", "2022-12-31"),
        "2023-2025 recovery": ("2023-01-01", "2025-12-31"),
    }
    out: dict[str, tuple[float, int]] = {}
    for name, (lo, hi) in slices.items():
        s = _pick(oos, lo, hi).dropna()
        if len(s) < 60:
            out[name] = (float("nan"), len(s))
            continue
        sd = s.std()
        sh = float(s.mean() / sd * np.sqrt(252)) if sd > 0 else 0.0
        out[name] = (sh, len(s))
    return out


def deflated_sharpe_via_harness(
    close: pd.DataFrame,
    weights: pd.DataFrame,
    *,
    family: str,
    fee_bps: float,
    n_trials: int,
) -> tuple[str, float, float]:
    """Run the strategy through `run_experiment` for the DSR/gates verdict."""
    with tempfile.TemporaryDirectory() as d:
        res = run_experiment(
            _signal_from_weights(weights),
            {"close": close},
            family=family,
            lookback=252,
            holding=21,
            n_trials=n_trials,
            ledger_root=Path(d),
            fee_bps=fee_bps,
            use_ledger_trials=False,
            exp_id=family,
        )
        dsr_p = next(
            (g.detail.get("prob", float("nan")) for g in res.gates if g.name == "deflated_sharpe"),
            float("nan"),
        )
        return res.verdict, res.sharpe, float(dsr_p)


# --- Main ----------------------------------------------------------------


def main() -> None:
    store = CsvBarStore(root="market_data")
    close, spy_rets = load_universe(store)
    print(
        f"universe: {close.shape[1]} single-name stocks, "
        f"{close.index[0].date()} .. {close.index[-1].date()} ({close.shape[0]} bars)\n"
    )

    # --- 1. Headline L/S residual-momentum book (default params) -----------
    print("=" * 78)
    print("1. HEADLINE — residual momentum L/S basket, form=252, gap=21, quintile, 5bps/side")
    print("=" * 78)
    ls = residual_momentum_ls_weights(
        close, spy_rets, form=252, gap=21, beta_lookback=252, frac=0.2
    )
    oos = full_sample_returns(close, ls, fee_bps=FEE_BPS).dropna()
    m = compute_metrics((1 + oos).cumprod(), periods_per_year=252)
    print(f"  full-sample Sharpe          {m.sharpe:+.3f}")
    print(f"  full-sample CAGR            {m.cagr:+.2%}")
    print(f"  full-sample MaxDD           {m.max_drawdown:.2%}")
    print(f"  full-sample Sortino         {m.sortino:+.3f}")
    print(f"  full-sample Calmar          {m.calmar:+.3f}")
    n_reb_days = int((ls.diff().abs().sum(axis=1) > 1e-9).sum())
    print(f"  rebalance days              {n_reb_days}\n")

    # --- 2. 5-fold OOS with per-fold detail -------------------------------
    print("=" * 78)
    print("2. 5-FOLD PURGED/EMBARGO OOS (basket, per-fold)")
    print("=" * 78)
    folds = per_fold_sharpe(close, ls, n_folds=5, embargo=252, fee_bps=FEE_BPS)
    for i, s in enumerate(folds, 1):
        print(f"  fold {i}                      {s:+.3f}")
    print(f"  mean                        {np.mean(folds):+.3f}")
    print(f"  WORST fold                  {min(folds):+.3f}   <-- criterion I.1 / I.2")
    print(f"  std                         {np.std(folds):.3f}\n")

    # --- 3. 70/30 train/test ----------------------------------------------
    print("=" * 78)
    print("3. 70/30 TRAIN/TEST (walk-forward)")
    print("=" * 78)
    tr, te = train_test_sharpe(close, ls, split=0.7, fee_bps=FEE_BPS)
    print(f"  train (first 70%)           {tr:+.3f}")
    print(f"  test  (last 30%)            {te:+.3f}\n")

    # --- 4. Cost robustness -----------------------------------------------
    print("=" * 78)
    print("4. COST ROBUSTNESS")
    print("=" * 78)
    for bps in [0.0, 2.5, 5.0, 10.0, 20.0]:
        s = full_sample_returns(close, ls, fee_bps=bps).dropna()
        sh = s.mean() / s.std() * np.sqrt(252) if s.std() > 0 else 0.0
        cagr = (1 + s.mean()) ** 252 - 1
        print(f"  fee_bps={bps:>5.1f}/side       Sharpe {sh:+.3f}   CAGR {cagr:+.2%}")
    print()

    # --- 5. Parameter stability -------------------------------------------
    print("=" * 78)
    print("5. PARAMETER STABILITY (5-fold worst / mean, 5bps/side)")
    print("=" * 78)
    grid = [
        ("form=200,gap=21", dict(form=200, gap=21, beta_lookback=252, frac=0.2)),
        ("form=252,gap=21 (default)", dict(form=252, gap=21, beta_lookback=252, frac=0.2)),
        ("form=252,gap=42", dict(form=252, gap=42, beta_lookback=252, frac=0.2)),
        ("form=300,gap=21", dict(form=300, gap=21, beta_lookback=252, frac=0.2)),
        ("form=252,gap=21,frac=0.15", dict(form=252, gap=21, beta_lookback=252, frac=0.15)),
        ("form=252,gap=21,frac=0.25", dict(form=252, gap=21, beta_lookback=252, frac=0.25)),
    ]
    param_scores: list[float] = []
    for name, kw in grid:
        w = residual_momentum_ls_weights(close, spy_rets, **kw)
        fs = per_fold_sharpe(close, w, n_folds=5, embargo=252, fee_bps=FEE_BPS)
        full = full_sample_returns(close, w, fee_bps=FEE_BPS).dropna()
        full_sh = full.mean() / full.std() * np.sqrt(252) if full.std() > 0 else 0.0
        param_scores.append(np.mean(fs))
        print(f"  {name:32s}  mean {np.mean(fs):+.3f}   worst {min(fs):+.3f}   full {full_sh:+.3f}")
    default_score = param_scores[1]
    max_score = max(param_scores)
    if max_score > 0:
        drift = (max_score - default_score) / max(abs(max_score), 1e-6)
        print(f"  best-vs-default drift        {drift:+.1%}   (want <= 30%)\n")
    else:
        print()

    # --- 6. Regime breakdown ----------------------------------------------
    print("=" * 78)
    print("6. REGIME BREAKDOWN (full-sample net-of-5bps)")
    print("=" * 78)
    reg = regime_sharpe(oos)
    for name, (sh, n) in reg.items():
        print(f"  {name:24s}  Sharpe {sh:+.3f}   n={n}")
    print()

    # --- 7. Correlation vs SPY buy-and-hold + raw momentum control --------
    print("=" * 78)
    print("7. CORRELATION VS EXISTING BOOK")
    print("=" * 78)
    spy_aligned = spy_rets.reindex(oos.index).fillna(0.0)
    corr_spy = float(np.corrcoef(oos.values, spy_aligned.values)[0, 1])
    raw_ls = raw_momentum_ls_weights(close, form=252, gap=21, frac=0.2)
    raw_oos = full_sample_returns(close, raw_ls, fee_bps=FEE_BPS).dropna()
    aligned = pd.concat([oos.rename("resid"), raw_oos.rename("raw")], axis=1).dropna()
    corr_raw = float(aligned.corr().iloc[0, 1])
    print(f"  corr(residual-mom, SPY)     {corr_spy:+.3f}")
    print(f"  corr(residual-mom, raw 12-1)  {corr_raw:+.3f}\n")

    raw_metrics = compute_metrics((1 + raw_oos).cumprod(), periods_per_year=252)
    print(
        f"  raw 12-1 control Sharpe     {raw_metrics.sharpe:+.3f}   MaxDD {raw_metrics.max_drawdown:.2%}"
    )
    print(f"  residual-momentum Sharpe    {m.sharpe:+.3f}   MaxDD {m.max_drawdown:.2%}\n")

    # --- 8. run_experiment / DSR gate -------------------------------------
    print("=" * 78)
    print("8. HARNESS DSR GATE (residual-mom, n_trials counts the param search above)")
    print("=" * 78)
    n_trials_used = len(grid)  # honest multiple-testing haircut for the 6-cell param search
    verdict, sharpe_h, dsr_p = deflated_sharpe_via_harness(
        close,
        ls,
        family="resid_mom_ls",
        fee_bps=FEE_BPS,
        n_trials=n_trials_used,
    )
    print(f"  verdict     {verdict}")
    print(f"  OOS Sharpe  {sharpe_h:+.3f}   (5-fold harness OOS)")
    print(f"  DSR prob    {dsr_p:.3f}     (>= 0.95 = statistically distinguishable from 0)")
    print(f"  n_trials    {n_trials_used}\n")

    # --- 9. Long-only variant (deployable on no-short markets) ------------
    print("=" * 78)
    print("9. LONG-ONLY VARIANT (top quintile only; deployable on no-short markets)")
    print("=" * 78)
    long_w = residual_momentum_long_weights(
        close, spy_rets, form=252, gap=21, beta_lookback=252, frac=0.2
    )
    long_oos = full_sample_returns(close, long_w, fee_bps=FEE_BPS).dropna()
    long_m = compute_metrics((1 + long_oos).cumprod(), periods_per_year=252)
    print(f"  full-sample Sharpe          {long_m.sharpe:+.3f}")
    print(f"  full-sample CAGR            {long_m.cagr:+.2%}")
    print(f"  full-sample MaxDD           {long_m.max_drawdown:.2%}")
    long_corr_spy = float(
        np.corrcoef(long_oos.values, spy_rets.reindex(long_oos.index).fillna(0.0).values)[0, 1]
    )
    print(f"  corr vs SPY                 {long_corr_spy:+.3f}\n")
    long_folds = per_fold_sharpe(close, long_w, n_folds=5, embargo=252, fee_bps=FEE_BPS)
    print(f"  5-fold  mean {np.mean(long_folds):+.3f}   worst {min(long_folds):+.3f}")
    print(f"  regime 2008 GFC     Sharpe {regime_sharpe(long_oos)['2008 GFC'][0]:+.3f}")
    print(f"  regime 2022 bear    Sharpe {regime_sharpe(long_oos)['2022 hike bear'][0]:+.3f}\n")


if __name__ == "__main__":
    main()
