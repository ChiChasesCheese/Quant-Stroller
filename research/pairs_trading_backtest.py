"""Validation harness for CointegrationPairs — Engle-Granger market-neutral
stat-arb on traditional-market pairs.

PRIMARY validation is on US equities/ETFs (data: Huge Stock Market mirror,
history → 2017-11-10; recent yfinance is blocked in the sandbox). Crypto
(BTC/ETH) is reported only as a robustness cross-check, NOT as an acceptance
anchor — per the market-selection discipline in the task.

Acceptance criteria (at least one must hold on a TRADITIONAL-market result):
  1. OOS Sharpe ≥ 1.0, MaxDD ≤ 30%, parameter stable.
  2. Equity-curve correlation with existing strategies < 0.4 (diversification).
  3. Strong regime sub-period performance with a clean economic story.

Usage::

    uv run python research/pairs_trading_backtest.py
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from data_loader import close_panel, fetch_coin

from quant.backtest.metrics import compute_metrics
from quant.backtest.portfolio_engine import PortfolioEngine
from quant.strategy.cs_momentum import CSMomentum
from quant.strategy.pairs_trading import CointegrationPairs
from quant.strategy.portfolio_base import PortfolioStrategy
from quant.strategy.risk_parity import RiskParity
from quant.strategy.trend_following import TrendFollowing

# Economically-motivated pairs (a-priori, not Sharpe-selected):
#   KO/PEP   — beverage duopoly, near-identical demand drivers
#   XLF/JPM  — financial-sector ETF vs its single largest constituent
#   MSFT/AAPL — the two largest mega-cap tech peers
PRIMARY_PAIRS = [("KO", "PEP"), ("XLF", "JPM"), ("MSFT", "AAPL")]
# Two structurally weaker pairs added to prove the result is NOT cherry-picked:
#   SPY/QQQ  — broad vs tech-tilted (diverge as tech outperforms)
#   XLK/MSFT — overlapping, but MSFT carries idiosyncratic risk
WEAK_PAIRS = [("SPY", "QQQ"), ("XLK", "MSFT")]

KIND = {
    "KO": "Stocks",
    "PEP": "Stocks",
    "JPM": "Stocks",
    "MSFT": "Stocks",
    "AAPL": "Stocks",
    "XLF": "ETFs",
    "XLK": "ETFs",
    "SPY": "ETFs",
    "QQQ": "ETFs",
}
FEES_BPS = 5.0  # US equity, per-side per-leg
PPY = 252

ENGINE = PortfolioEngine(init_cash=10_000.0, fees_bps=FEES_BPS, periods_per_year=PPY)


# ---------------------------------------------------------------------------
# Engle-Granger cointegration evidence (statsmodels unavailable → hand-rolled).
# ---------------------------------------------------------------------------


def _ols(y: np.ndarray, xmat: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """OLS coefficients and their standard errors (xmat already has any const)."""
    beta, _res, _rank, _sv = np.linalg.lstsq(xmat, y, rcond=None)
    resid = y - xmat @ beta
    dof = max(len(y) - xmat.shape[1], 1)
    sigma2 = float(resid @ resid) / dof
    xtx_inv = np.linalg.inv(xmat.T @ xmat)
    se = np.sqrt(np.diag(sigma2 * xtx_inv))
    return beta, se


def adf_tstat(series: np.ndarray, nlags: int = 1) -> float:
    """Augmented Dickey-Fuller t-statistic on the lagged-level coefficient in
    d e_t = c + rho * e_{t-1} + sum_i gamma_i d e_{t-i}. More negative => more
    stationary (stronger mean reversion)."""
    e = np.asarray(series, dtype=float)
    de = np.diff(e)
    n = len(de)
    lvl = e[:-1]
    cols = [lvl[nlags:], np.ones(n - nlags)]
    for i in range(1, nlags + 1):
        cols.append(de[nlags - i : n - i])
    xmat = np.column_stack(cols)
    y = de[nlags:]
    beta, se = _ols(y, xmat)
    return float(beta[0] / se[0])


def engle_granger(x: pd.Series, y: pd.Series) -> dict[str, float]:
    """Static EG: regress x on y (log levels), ADF on residuals, OU half-life."""
    xv, yv = x.to_numpy(), y.to_numpy()
    xmat = np.column_stack([yv, np.ones(len(yv))])
    beta, _se = _ols(xv, xmat)
    resid = xv - xmat @ beta
    adf = adf_tstat(resid, nlags=1)
    # OU half-life from AR(1) on residuals: Δe = λ e_{t-1} + c
    de = np.diff(resid)
    lag = resid[:-1]
    lam, _ = _ols(de, np.column_stack([lag, np.ones(len(lag))]))
    half_life = -np.log(2) / np.log(1 + lam[0]) if lam[0] < 0 else np.inf
    return {"beta": float(beta[0]), "adf_t": adf, "half_life": float(half_life)}


# ---------------------------------------------------------------------------
# Backtest helpers.
# ---------------------------------------------------------------------------


def run_strat(close: pd.DataFrame, strat: PortfolioStrategy) -> object:
    return ENGINE.run(close, strat.target_weights(close))


def make_pairs(pairs: list[tuple[str, str]], **kw: object) -> Callable[[], CointegrationPairs]:
    return lambda: CointegrationPairs(pairs, **kw)  # type: ignore[arg-type]


def oos_split(close: pd.DataFrame, make: Callable[[], CointegrationPairs], frac: float = 0.7):
    cut = int(len(close) * frac)
    tr, te = close.iloc[:cut], close.iloc[cut:]
    return run_strat(tr, make()), run_strat(te, make())


def expanding_folds(
    close: pd.DataFrame, make: Callable[[], CointegrationPairs], n_folds: int = 5
) -> pd.DataFrame:
    n = len(close)
    edges = np.linspace(int(n * 0.3), n, n_folds + 1).astype(int)
    rows = []
    for i in range(n_folds):
        a, b = edges[i], edges[i + 1]
        sub = close.iloc[a:b]
        r = run_strat(sub, make())
        rows.append(
            {
                "fold": i + 1,
                "start": sub.index[0].date(),
                "end": sub.index[-1].date(),
                "sharpe": r.sharpe,
                "cagr": r.cagr,
                "max_dd": r.max_drawdown,
            }
        )
    return pd.DataFrame(rows).set_index("fold")


def param_grid(close: pd.DataFrame, pairs: list[tuple[str, str]]) -> pd.DataFrame:
    lbs = [60, 90, 120]
    zws = [20, 30, 45]
    out = []
    for lb in lbs:
        row: dict[str, float] = {"lookback": float(lb)}
        for zw in zws:
            r = run_strat(close, CointegrationPairs(pairs, lookback=lb, z_window=zw))
            row[f"z{zw}"] = r.sharpe
        out.append(row)
    return pd.DataFrame(out).set_index("lookback")


EQUITY_REGIMES = {
    "2005-07 pre-GFC bull": ("2005-01-01", "2007-06-30"),
    "2007-09 GFC crash": ("2007-07-01", "2009-06-30"),
    "2009-14 QE recovery": ("2009-07-01", "2014-12-31"),
    "2015-16 selloff/vol": ("2015-01-01", "2016-06-30"),
    "2016-17 low-vol bull": ("2016-07-01", "2017-11-10"),
}


def regime_table(eq: pd.Series, regimes: dict[str, tuple[str, str]]) -> pd.DataFrame:
    rows = []
    for name, (s, e) in regimes.items():
        ss, ee = pd.Timestamp(s, tz="UTC"), pd.Timestamp(e, tz="UTC")
        sub = eq[(eq.index >= ss) & (eq.index <= ee)]
        if len(sub) < 20:
            continue
        m = compute_metrics(sub, periods_per_year=PPY)
        rows.append(
            {
                "regime": name,
                "sharpe": m.sharpe,
                "tot_ret": m.total_return,
                "max_dd": m.max_drawdown,
            }
        )
    return pd.DataFrame(rows).set_index("regime")


def header(t: str) -> None:
    print(f"\n{'=' * 78}\n{t}\n{'=' * 78}")


# ---------------------------------------------------------------------------
# Driver.
# ---------------------------------------------------------------------------


def evaluate_equities() -> dict[str, object]:
    syms = {s: KIND[s] for p in (PRIMARY_PAIRS + WEAK_PAIRS) for s in p}
    close = close_panel(syms, "2005-03-01")
    print(
        f"panel {close.index[0].date()}→{close.index[-1].date()}  n={len(close)}  cols={list(close.columns)}"
    )

    header("Engle-Granger cointegration evidence (full sample, log levels)")
    print(f"  {'pair':10s} {'beta':>7s} {'ADF_t':>8s} {'half-life(d)':>13s}   (EG 5% crit ≈ -3.34)")
    for a, b in PRIMARY_PAIRS + WEAK_PAIRS:
        eg = engle_granger(np.log(close[a]), np.log(close[b]))
        tag = "PRIMARY" if (a, b) in PRIMARY_PAIRS else "weak"
        print(
            f"  {a + '/' + b:10s} {eg['beta']:7.2f} {eg['adf_t']:8.2f} {eg['half_life']:13.1f}   [{tag}]"
        )

    results = {}
    for label, pairs in [
        ("PRIMARY 3-pair", PRIMARY_PAIRS),
        ("ALL 5-pair", PRIMARY_PAIRS + WEAK_PAIRS),
    ]:
        header(f"{label} portfolio — full / OOS / expanding-WF")
        full = run_strat(close, CointegrationPairs(pairs))
        print(
            f"  full-sample: Sharpe={full.sharpe:5.2f}  CAGR={full.cagr:6.2%}  "
            f"MaxDD={full.max_drawdown:6.2%}  TotRet={full.total_return:7.2%}"
        )
        tr, te = oos_split(close, make_pairs(pairs))
        print(
            f"  walk-forward 70/30:  IS Sharpe={tr.sharpe:5.2f}  OOS Sharpe={te.sharpe:5.2f}  OOS MaxDD={te.max_drawdown:6.2%}"
        )
        folds = expanding_folds(close, make_pairs(pairs))
        pos = int((folds["sharpe"] > 0).sum())
        print(
            f"  expanding {len(folds)}-fold: {pos}/{len(folds)} positive, mean Sharpe={folds['sharpe'].mean():+.2f}"
        )
        print(folds.round(3).to_string())
        results[label] = full

    header("Parameter stability — PRIMARY 3-pair Sharpe (lookback x z_window)")
    grid = param_grid(close, PRIMARY_PAIRS)
    gmin, gmax, gmean = grid.values.min(), grid.values.max(), grid.values.mean()
    print(grid.round(3).to_string())
    print(
        f"  min={gmin:.2f}  mean={gmean:.2f}  max={gmax:.2f}  spread={(gmax - gmin) / abs(gmean) * 100:.0f}% of mean"
    )

    header("Regime breakdown — PRIMARY 3-pair (full sample)")
    primary_full = results["PRIMARY 3-pair"]
    print(regime_table(primary_full.equity, EQUITY_REGIMES).round(3).to_string())  # type: ignore[attr-defined]

    header("Correlation vs existing strategies (daily returns, same panel)")
    csm = run_strat(close, CSMomentum(lookback=28, top_k=3, holding_period=7))
    tf = run_strat(close, TrendFollowing(entry_lookback=20, exit_lookback=10))
    rp = run_strat(close, RiskParity(vol_window=60, rebalance_days=30))
    bh = close.mean(axis=1)
    curves = {
        "CointPairs": primary_full.equity,  # type: ignore[attr-defined]
        "CSMomentum": csm.equity,
        "TrendFollow": tf.equity,
        "RiskParity": rp.equity,
        "EW_BuyHold": bh,
    }
    rets = pd.DataFrame({k: v.pct_change() for k, v in curves.items()}).dropna()
    corr = rets.corr()
    print(corr.round(3).to_string())
    print("  standalone Sharpe on this panel:")
    for k, v in curves.items():
        print(f"    {k:12s}: {compute_metrics(v, periods_per_year=PPY).sharpe:5.2f}")
    return {"full": primary_full, "corr": corr, "te": te}


def evaluate_crypto_crosscheck() -> None:
    header("CRYPTO CROSS-CHECK (robustness only — NOT an acceptance anchor)")
    btc = fetch_coin("btc").set_index("ts")["close"]
    eth = fetch_coin("eth").set_index("ts")["close"]
    close = pd.DataFrame({"BTC": btc, "ETH": eth})
    close = close[close.index >= pd.Timestamp("2018-01-01", tz="UTC")].dropna()
    eng = PortfolioEngine(init_cash=10_000.0, fees_bps=10.0, periods_per_year=365)
    eg = engle_granger(np.log(close["BTC"]), np.log(close["ETH"]))
    print(
        f"  BTC/ETH {close.index[0].date()}→{close.index[-1].date()} n={len(close)}  beta={eg['beta']:.2f} ADF_t={eg['adf_t']:.2f} half-life={eg['half_life']:.0f}d"
    )
    strat = CointegrationPairs([("BTC", "ETH")])
    res = eng.run(close, strat.target_weights(close))
    cut = int(len(close) * 0.7)
    res_te = eng.run(close.iloc[cut:], strat.target_weights(close.iloc[cut:]))
    print(
        f"  full Sharpe={res.sharpe:.2f} CAGR={res.cagr:.2%} MaxDD={res.max_drawdown:.2%}  |  OOS Sharpe={res_te.sharpe:.2f}"
    )


def main() -> None:
    evaluate_equities()
    evaluate_crypto_crosscheck()


if __name__ == "__main__":
    main()
