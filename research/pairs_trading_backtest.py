"""Validation harness for the PairsTrading (cointegration stat-arb) strategy.

Market-selection discipline (per task):
  * PRIMARY / acceptance is decided on TRADITIONAL markets only:
      - US equities: S&P 500 constituents, 2013-02 .. 2018-02 (plotly panel).
      - FX: Federal Reserve H.10 daily USD rates, 2018 .. 2025.
  * Crypto appears only as a robustness appendix and never drives accept/reject.

Protocol:
  1. Define economically-linked candidate pairs (domain knowledge).
  2. Confirm cointegration with Engle-Granger ADF on the TRAIN window only.
  3. 70/30 train/test: tune (entry_z, exit_z, window) on TRAIN by Sharpe;
     report the untouched TEST (OOS).
  4. 5-fold expanding walk-forward: re-tune per fold, collect OOS Sharpes.
  5. Parameter stability (neighbours of the chosen grid point).
  6. Regime decomposition.
  7. Correlation of the pairs book's daily P&L vs existing strategies on the
     same equity universe.

Run:  uv run python research/pairs_trading_backtest.py
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from itertools import product
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from data_loader import fetch_coin, fetch_fx_daily, fetch_sp500_5yr

from quant.backtest.metrics import compute_metrics
from quant.backtest.portfolio_engine import PortfolioEngine
from quant.strategy.pairs_trading import PairsTrading

PPY = 252  # daily, traditional markets

# Candidate pairs (leg A, leg B). Linked by sector (equity) or bloc (FX).
EQUITY_PAIRS = [
    ("KO", "PEP"),  # soft drinks
    ("MA", "V"),  # card networks
    ("HD", "LOW"),  # home improvement
    ("XOM", "CVX"),  # oil majors
    ("GS", "MS"),  # bulge-bracket banks
    ("DUK", "SO"),  # regulated utilities
    ("WMT", "TGT"),  # big-box retail
    ("CAT", "DE"),  # heavy machinery
]
FX_PAIRS = [
    ("Australia", "New Zealand"),  # Antipodean commodity bloc
    ("Norway", "Sweden"),  # Scandinavian bloc
    ("Euro", "Switzerland"),  # SNB-managed EUR/CHF
    ("Euro", "Denmark"),  # DKK pegged to EUR (ERM II)
    ("Euro", "Sweden"),
    ("Australia", "Canada"),  # commodity currencies
]


# --------------------------------------------------------------------------
# Engle-Granger cointegration: ADF t-stat on the OLS residual
# --------------------------------------------------------------------------
def _adf_tstat(series: np.ndarray, lags: int = 1) -> float:
    """Augmented Dickey-Fuller t-stat on the unit-root coefficient.

    More negative ⇒ stronger evidence of stationarity (mean reversion).
    """
    y = np.asarray(series, dtype=float)
    y = y[~np.isnan(y)]
    dy = np.diff(y)
    t = len(dy)
    if t <= lags + 10:
        return np.nan
    target = dy[lags:]
    ylag = y[lags:-1]
    cols = [ylag, np.ones(len(target))]
    for i in range(1, lags + 1):
        cols.append(dy[lags - i : t - i])
    x = np.column_stack(cols)
    beta, *_ = np.linalg.lstsq(x, target, rcond=None)
    resid = target - x @ beta
    dof = len(target) - x.shape[1]
    if dof <= 0:
        return np.nan
    s2 = float(resid @ resid) / dof
    xtx_inv = np.linalg.inv(x.T @ x)
    se = float(np.sqrt(s2 * xtx_inv[0, 0]))
    return float(beta[0] / se) if se > 0 else np.nan


def engle_granger_tstat(log_a: pd.Series, log_b: pd.Series) -> float:
    """Static OLS of log_a on log_b, then ADF on the residual spread."""
    df = pd.concat([log_a, log_b], axis=1).dropna()
    if len(df) < 60:
        return np.nan
    a = df.iloc[:, 0].to_numpy()
    b = df.iloc[:, 1].to_numpy()
    x = np.column_stack([b, np.ones(len(b))])
    coef, *_ = np.linalg.lstsq(x, a, rcond=None)
    resid = a - x @ coef
    return _adf_tstat(resid, lags=1)


# --------------------------------------------------------------------------
# Backtest helpers
# --------------------------------------------------------------------------
@dataclass
class PairResult:
    pair: str
    params: dict
    eg_tstat: float
    is_sharpe: float
    oos_sharpe: float
    oos_maxdd: float
    oos_total_return: float
    oos_returns: pd.Series


GRID = {
    "beta_window": [40, 60],
    "z_window": [40, 60],
    "entry_z": [1.5, 2.0, 2.5],
    "exit_z": [0.25, 0.5],
    "stop_z": [4.0],
}


def _grid_points() -> list[dict]:
    keys = list(GRID)
    return [dict(zip(keys, vals, strict=True)) for vals in product(*GRID.values())]


def _causal_returns(close: pd.DataFrame, params: dict, fees_bps: float) -> pd.Series:
    """Full causal daily P&L stream for a pair (parameters fixed)."""
    strat = PairsTrading(**params)
    w = strat.target_weights(close)
    res = PortfolioEngine(init_cash=10_000.0, fees_bps=fees_bps, periods_per_year=PPY).run(close, w)
    return res.returns


def _sharpe(returns: pd.Series) -> float:
    r = returns.dropna()
    if len(r) < 5 or r.std() == 0:
        return 0.0
    return float(r.mean() / r.std() * np.sqrt(PPY))


def _metrics_from_returns(returns: pd.Series) -> tuple[float, float, float]:
    r = returns.fillna(0.0)
    equity = (1.0 + r).cumprod()
    m = compute_metrics(equity, periods_per_year=PPY)
    return m.sharpe, m.max_drawdown, m.total_return


def tune_on_train(close_train: pd.DataFrame, fees_bps: float) -> tuple[dict, float]:
    """Pick the grid point with the best in-sample Sharpe on the train slice."""
    best_p, best_s = None, -np.inf
    for p in _grid_points():
        try:
            r = _causal_returns(close_train, p, fees_bps)
        except Exception:
            continue
        s = _sharpe(r)
        if s > best_s:
            best_s, best_p = s, p
    assert best_p is not None
    return best_p, best_s


def evaluate_pair(
    close: pd.DataFrame, label: str, fees_bps: float, train_ratio: float = 0.70
) -> PairResult | None:
    """70/30 OOS: cointegration-gate on train, tune on train, report test."""
    close = close.dropna()
    if len(close) < 300:
        return None
    n = len(close)
    split = int(n * train_ratio)
    train, test = close.iloc[:split], close.iloc[split:]

    log_a, log_b = np.log(train.iloc[:, 0]), np.log(train.iloc[:, 1])
    tstat = engle_granger_tstat(log_a, log_b)
    if not np.isfinite(tstat) or tstat > -2.0:
        # Not even weakly cointegrated on train → skip (selection on train only).
        return None

    params, is_sharpe = tune_on_train(train, fees_bps)

    # OOS: run causally on the FULL panel (test bars legitimately use train as
    # warm-up history), then score only the test window with fixed params.
    full_r = _causal_returns(close, params, fees_bps)
    oos_r = full_r.loc[test.index]
    sharpe, maxdd, tot = _metrics_from_returns(oos_r)
    return PairResult(
        pair=label,
        params=params,
        eg_tstat=tstat,
        is_sharpe=is_sharpe,
        oos_sharpe=sharpe,
        oos_maxdd=maxdd,
        oos_total_return=tot,
        oos_returns=oos_r,
    )


def walk_forward_oos(close: pd.DataFrame, fees_bps: float, n_folds: int = 5) -> list[float]:
    """Expanding-window walk-forward: re-tune each fold's train, score its test."""
    close = close.dropna()
    n = len(close)
    if n < 400:
        return []
    fold = n // (n_folds + 1)
    out: list[float] = []
    for k in range(1, n_folds + 1):
        train_end = fold * k
        test_end = fold * (k + 1)
        train = close.iloc[:train_end]
        if len(train) < 150:
            continue
        try:
            params, _ = tune_on_train(train, fees_bps)
            full_r = _causal_returns(close.iloc[:test_end], params, fees_bps)
            test_r = full_r.iloc[train_end:test_end]
            out.append(_sharpe(test_r))
        except Exception:
            continue
    return out


def book_walk_forward(
    panel: pd.DataFrame,
    pairs: list[tuple[str, str]],
    fees_bps: float,
    n_folds: int = 5,
) -> pd.Series:
    """Rigorous OOS for the *deployable* strategy: an equal-weight book of
    cointegrated pairs, rebuilt out-of-sample on an expanding window.

    For each fold: select cointegrated pairs and tune parameters on the
    train slice only, then trade the test slice. Averaging across pairs gives
    that fold's book P&L; concatenating folds yields one long OOS stream that
    spans almost the whole sample (unlike the single 70/30 cut).
    """
    n = len(panel)
    fold = n // (n_folds + 1)
    streams: list[pd.Series] = []
    for k in range(1, n_folds + 1):
        train_end, test_end = fold * k, fold * (k + 1)
        train_idx = panel.index[:train_end]
        test_idx = panel.index[train_end:test_end]
        per_pair: list[pd.Series] = []
        for a, b in pairs:
            if a not in panel.columns or b not in panel.columns:
                continue
            close = panel[[a, b]].dropna()
            tr = close.loc[close.index.intersection(train_idx)]
            if len(tr) < 150:
                continue
            tstat = engle_granger_tstat(np.log(tr.iloc[:, 0]), np.log(tr.iloc[:, 1]))
            if not np.isfinite(tstat) or tstat > -2.0:
                continue
            try:
                params, _ = tune_on_train(tr, fees_bps)
                full_r = _causal_returns(close.loc[close.index <= test_idx[-1]], params, fees_bps)
                per_pair.append(full_r.loc[full_r.index.intersection(test_idx)])
            except Exception:
                continue
        if per_pair:
            streams.append(pd.concat(per_pair, axis=1).mean(axis=1))
    if not streams:
        return pd.Series(dtype=float)
    return pd.concat(streams).sort_index().fillna(0.0)


def param_stability(close: pd.DataFrame, base: dict, fees_bps: float) -> pd.DataFrame:
    """Full-sample Sharpe at the chosen point and its entry_z neighbours."""
    rows = []
    for ez in sorted({base["entry_z"] - 0.5, base["entry_z"], base["entry_z"] + 0.5}):
        if ez <= base["exit_z"]:
            continue
        p = {**base, "entry_z": ez}
        try:
            r = _causal_returns(close, p, fees_bps)
            rows.append({"entry_z": ez, "sharpe": round(_sharpe(r), 3)})
        except Exception:
            continue
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------
# Driver
# --------------------------------------------------------------------------
def run_universe(
    panel: pd.DataFrame, pairs: list[tuple[str, str]], fees_bps: float, title: str
) -> list[PairResult]:
    print(
        f"\n{'=' * 78}\n{title}  (fees {fees_bps}bps, {len(panel)} bars "
        f"{panel.index.min().date()}..{panel.index.max().date()})\n{'=' * 78}"
    )
    results: list[PairResult] = []
    for a, b in pairs:
        if a not in panel.columns or b not in panel.columns:
            print(f"  {a}-{b}: missing column, skip")
            continue
        close = panel[[a, b]]
        res = evaluate_pair(close, f"{a}-{b}", fees_bps)
        if res is None:
            tstat = engle_granger_tstat(np.log(close[a].dropna()), np.log(close[b].dropna()))
            print(f"  {a}-{b}: skipped (EG t-stat={tstat:.2f}, not cointegrated on train)")
            continue
        wf = walk_forward_oos(close, fees_bps)
        wf_med = float(np.median(wf)) if wf else float("nan")
        print(
            f"  {a}-{b:>12}: EG t={res.eg_tstat:6.2f} | IS Sh={res.is_sharpe:5.2f} | "
            f"OOS Sh={res.oos_sharpe:5.2f} maxDD={res.oos_maxdd:6.2%} "
            f"ret={res.oos_total_return:6.2%} | WF med Sh={wf_med:5.2f} "
            f"({len(wf)} folds) | {res.params['entry_z']}/{res.params['exit_z']}"
        )
        results.append(res)
    return results


def book_equity(results: list[PairResult]) -> pd.Series:
    """Equal-risk book: average the OOS daily returns across pairs."""
    if not results:
        return pd.Series(dtype=float)
    mat = pd.concat([r.oos_returns.rename(r.pair) for r in results], axis=1)
    return mat.mean(axis=1).fillna(0.0)


def regime_breakdown(returns: pd.Series, regimes: dict[str, tuple[str, str]]) -> None:
    print("  regime breakdown (annualised Sharpe / total return):")
    for name, (s, e) in regimes.items():
        seg = returns.loc[
            (returns.index >= pd.Timestamp(s, tz="UTC"))
            & (returns.index <= pd.Timestamp(e, tz="UTC"))
        ]
        if len(seg) < 10:
            print(f"    {name:14}: (insufficient data)")
            continue
        sh, _, tot = _metrics_from_returns(seg)
        print(f"    {name:14}: Sharpe={sh:5.2f}  ret={tot:7.2%}  ({len(seg)} days)")


def correlation_vs_existing(book_r: pd.Series, eq_panel: pd.DataFrame) -> None:
    """Daily-return correlation of the pairs book vs existing long-biased
    strategies, all run on the same 2013-2018 equity universe."""
    from quant.strategy.cs_momentum import CSMomentum
    from quant.strategy.risk_parity import RiskParity
    from quant.strategy.universal_rp import UniversalRP

    # Use a liquid mega-cap subset so the long-biased books are well-defined.
    universe = [
        c
        for c in ["AAPL", "MSFT", "JPM", "XOM", "KO", "PEP", "WMT", "HD", "CVX", "GS"]
        if c in eq_panel.columns
    ]
    close = eq_panel[universe].dropna()
    eng = PortfolioEngine(init_cash=10_000.0, fees_bps=5.0, periods_per_year=PPY)
    others = {}
    for name, strat in [
        ("cs_momentum", CSMomentum(lookback=60, top_k=3, holding_period=7)),
        ("risk_parity", RiskParity(vol_window=60)),
        ("universal_rp", UniversalRP(vol_window=60)),
    ]:
        try:
            w = strat.target_weights(close)
            others[name] = eng.run(close, w).returns
        except Exception as exc:  # pragma: no cover
            print(f"    ({name} failed: {exc})")
    print("  correlation of pairs-book daily P&L vs existing strategies:")
    for name, r in others.items():
        joined = pd.concat([book_r.rename("pairs"), r.rename(name)], axis=1).dropna()
        if len(joined) > 20:
            corr = float(joined["pairs"].corr(joined[name]))
            print(f"    corr(pairs, {name:14}) = {corr:+.3f}")


def crypto_appendix(fees_bps: float = 10.0) -> None:
    print(
        f"\n{'=' * 78}\nAPPENDIX (robustness only — NOT used for accept/reject): CRYPTO\n{'=' * 78}"
    )
    try:
        coins = {c: fetch_coin(c) for c in ["btc", "eth", "ltc", "bch"]}
    except Exception as exc:
        print(f"  crypto fetch failed: {exc}")
        return
    panel = pd.concat(
        {c.upper(): df.set_index("ts")["close"] for c, df in coins.items()}, axis=1
    ).dropna()
    panel = panel.loc[panel.index >= pd.Timestamp("2019-01-01", tz="UTC")]
    for a, b in [("ETH", "BTC"), ("LTC", "BTC"), ("BCH", "LTC")]:
        if a not in panel.columns or b not in panel.columns:
            continue
        res = evaluate_pair(panel[[a, b]], f"{a}-{b}", fees_bps)
        if res is None:
            print(f"  {a}-{b}: not cointegrated on train (skipped)")
            continue
        print(
            f"  {a}-{b}: EG t={res.eg_tstat:.2f} OOS Sharpe={res.oos_sharpe:.2f} "
            f"maxDD={res.oos_maxdd:.2%}"
        )


def main() -> None:
    eq = fetch_sp500_5yr()
    fx = fetch_fx_daily()
    fx = fx.loc[fx.index >= pd.Timestamp("2018-01-01", tz="UTC")]

    eq_results = run_universe(eq, EQUITY_PAIRS, fees_bps=5.0, title="US EQUITIES (2013-2018)")
    fx_results = run_universe(fx, FX_PAIRS, fees_bps=2.0, title="FX (2018-2025)")

    print(f"\n{'=' * 78}\nPAIRS BOOKS — single 70/30 OOS cut (equal-weight book)\n{'=' * 78}")
    eq_book = book_equity(eq_results)
    fx_book = book_equity(fx_results)
    for label, book in [("EQUITY book", eq_book), ("FX book", fx_book)]:
        if book.empty:
            print(f"  {label}: no cointegrated pairs")
            continue
        sh, dd, tot = _metrics_from_returns(book)
        print(
            f"  {label}: OOS Sharpe={sh:.2f}  maxDD={dd:.2%}  ret={tot:.2%}  "
            f"({len(book)} days, {book.index.min().date()}..{book.index.max().date()})"
        )

    print(
        f"\n{'=' * 78}\nPAIRS BOOKS — expanding walk-forward OOS stream (full sample)\n{'=' * 78}"
    )
    eq_wf = book_walk_forward(eq, EQUITY_PAIRS, fees_bps=5.0)
    fx_wf = book_walk_forward(fx, FX_PAIRS, fees_bps=2.0)
    for label, book in [("EQUITY book WF", eq_wf), ("FX book WF", fx_wf)]:
        if book.empty:
            print(f"  {label}: no cointegrated pairs")
            continue
        sh, dd, tot = _metrics_from_returns(book)
        print(
            f"  {label}: OOS Sharpe={sh:.2f}  maxDD={dd:.2%}  ret={tot:.2%}  "
            f"({len(book)} days, {book.index.min().date()}..{book.index.max().date()})"
        )

    if not eq_wf.empty:
        print("\n[EQUITY book — walk-forward OOS regimes]")
        regime_breakdown(
            eq_wf,
            {
                "2013-2014": ("2013-01-01", "2014-12-31"),
                "2015-2016": ("2015-01-01", "2016-12-31"),
                "2017-2018": ("2017-01-01", "2018-12-31"),
            },
        )
        print()
        correlation_vs_existing(eq_wf, eq)

    if not fx_wf.empty:
        print("\n[FX book — walk-forward OOS regimes]")
        regime_breakdown(
            fx_wf,
            {
                "2019-2021": ("2019-01-01", "2021-12-31"),
                "2022 (hikes)": ("2022-01-01", "2022-12-31"),
                "2023-2025": ("2023-01-01", "2025-12-31"),
            },
        )

    # Parameter stability on a representative cointegrated pair.
    if eq_results:
        rep = eq_results[0]
        a, b = rep.pair.split("-")
        print(f"\n[Param stability: {rep.pair}, full sample]")
        print(param_stability(eq[[a, b]].dropna(), rep.params, fees_bps=5.0).to_string(index=False))

    crypto_appendix()


if __name__ == "__main__":
    main()
