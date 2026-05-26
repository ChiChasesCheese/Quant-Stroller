"""Validation harness for the cointegration pairs-trading strategy.

Primary market is **traditional FX** (Fed H.10 daily rates, USD-per-unit):
two cointegrated pairs anchor the accept/reject decision —

    AUD/USD vs NZD/USD   (commodity-linked Pacific economies)
    EUR/USD vs GBP/USD   (European majors)

plus a robustness pair (CAD vs NOK, oil-linked) and a crypto cross-check
(BTC vs ETH, appendix only — never an accept anchor).

Everything is close-to-close on daily bars. Costs are charged per position
change at the per-side rate (FX 2 bps, crypto 10 bps); a full round trip
therefore pays ~2x that, which is conservative for FX majors.

Run:  uv run python research/pairs_trading_backtest.py
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from data_loader import fetch_coin, fetch_fx, slice_window

from quant.backtest.metrics import compute_metrics
from quant.backtest.vbt_engine import VBTEngine
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.pairs_trading import (
    PairsTrading,
    build_spread,
    rolling_hedge_ratio,
)
from quant.strategy.sma_crossover import SmaCrossover

START, END = "2015-01-01", "2026-05-15"


@dataclass(frozen=True)
class Params:
    beta_window: int = 120
    z_window: int = 60
    entry_z: float = 2.0
    exit_z: float = 0.5
    stop_z: float = 4.0
    max_hold: int = 120


DEFAULT = Params()


# --------------------------------------------------------------------------
# data
# --------------------------------------------------------------------------
def leg(country: str) -> pd.Series:
    df = slice_window(fetch_fx(country), START, END)
    return pd.Series(df["close"].to_numpy(), index=pd.DatetimeIndex(df["ts"]), name=country)


def coin_leg(sym: str) -> pd.Series:
    df = slice_window(fetch_coin(sym), START, END)
    return pd.Series(df["close"].to_numpy(), index=pd.DatetimeIndex(df["ts"]), name=sym)


# --------------------------------------------------------------------------
# cointegration diagnostics (numpy only — statsmodels not in the sandbox)
# --------------------------------------------------------------------------
def _ols(y: np.ndarray, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """OLS with intercept. Returns (coefs, t-stats). x is (n,k) w/o constant."""
    xmat = np.column_stack([np.ones(len(x)), x])
    beta, *_ = np.linalg.lstsq(xmat, y, rcond=None)
    resid = y - xmat @ beta
    dof = len(y) - xmat.shape[1]
    sigma2 = resid @ resid / dof
    xtx_inv = np.linalg.inv(xmat.T @ xmat)
    se = np.sqrt(np.diag(sigma2 * xtx_inv))
    return beta, beta / se


def adf_tstat(s: pd.Series, lags: int = 1) -> float:
    """Augmented Dickey-Fuller t-stat (constant, `lags` augmentations).

    More negative ⇒ stronger evidence of stationarity. Engle-Granger residual
    critical value ≈ -3.34 (5%); plain ADF ≈ -2.86 (5%)."""
    y = s.dropna().to_numpy()
    dy = np.diff(y)
    lvl = y[:-1]
    cols = [lvl]
    for k in range(1, lags + 1):
        cols.append(np.concatenate([np.full(k, np.nan), dy[:-k]]))
    xmat = np.column_stack(cols)
    rhs = xmat[lags:]
    lhs = dy[lags:]
    _, t = _ols(lhs, rhs)
    return float(t[1])  # t-stat on the lagged-level coefficient


def half_life(s: pd.Series) -> float:
    """OU mean-reversion half-life (bars) from an AR(1) on the spread."""
    y = s.dropna()
    lag = y.shift(1).dropna()
    y = y.loc[lag.index]
    coef, _ = _ols(y.to_numpy(), lag.to_numpy().reshape(-1, 1))
    phi = coef[1]
    if phi <= 0 or phi >= 1:
        return float("inf")
    return float(-np.log(2) / np.log(phi))


# --------------------------------------------------------------------------
# backtest
# --------------------------------------------------------------------------
def backtest(
    a: pd.Series, b: pd.Series, p: Params, fees_bps: float
) -> tuple[pd.Series, pd.Series, pd.Series]:
    """Return (equity, daily_returns, position) for a pairs trade on (a, b)."""
    a, b = a.align(b, join="inner")
    a, b = a.dropna(), b.dropna()
    a, b = a.align(b, join="inner")
    spread_bars = build_spread(a, b, beta_window=p.beta_window, use_log=True)
    strat = PairsTrading(
        z_window=p.z_window,
        entry_z=p.entry_z,
        exit_z=p.exit_z,
        stop_z=p.stop_z,
        max_hold=p.max_hold,
    )
    pos = strat.position(spread_bars).to_numpy()
    beta = spread_bars["beta"].to_numpy()

    rla = np.log(a.to_numpy())
    rlb = np.log(b.to_numpy())
    rla = np.concatenate([[np.nan], np.diff(rla)])
    rlb = np.concatenate([[np.nan], np.diff(rlb)])

    pos_prev = np.concatenate([[0.0], pos[:-1]])
    beta_prev = np.concatenate([[np.nan], beta[:-1]])
    gross = 1.0 + np.abs(beta_prev)
    sret = (rla - beta_prev * rlb) / gross  # return per $1 capital, gross-neutral
    gross_ret = pos_prev * sret
    turnover = np.abs(pos - pos_prev)
    cost = (fees_bps / 1e4) * turnover
    net = np.nan_to_num(gross_ret) - cost

    idx = a.index
    ret = pd.Series(net, index=idx)
    equity = (1.0 + ret).cumprod()
    return equity, ret, pd.Series(pos, index=idx)


def sharpe(ret: pd.Series) -> float:
    r = ret.dropna()
    if r.std() == 0 or len(r) < 30:
        return 0.0
    return float(r.mean() / r.std() * np.sqrt(252))


def metrics_row(name: str, equity: pd.Series) -> dict[str, float | str]:
    m = compute_metrics(equity.dropna())
    return {
        "name": name,
        "sharpe": round(m.sharpe, 2),
        "cagr%": round(m.cagr * 100, 1),
        "maxdd%": round(m.max_drawdown * 100, 1),
        "calmar": round(m.calmar, 2),
        "totret%": round(m.total_return * 100, 1),
    }


# --------------------------------------------------------------------------
# walk-forward / OOS
# --------------------------------------------------------------------------
GRID = [
    Params(beta_window=bw, z_window=zw, entry_z=ez, exit_z=0.5, stop_z=4.0, max_hold=120)
    for bw in (90, 120, 180)
    for zw in (40, 60, 90)
    for ez in (1.5, 2.0, 2.5)
]


def split_70_30(a: pd.Series, b: pd.Series, fees: float) -> dict[str, float]:
    a, b = a.align(b, join="inner")
    n = len(a)
    cut = int(n * 0.7)
    a_is, b_is = a.iloc[:cut], b.iloc[:cut]
    a_oos, b_oos = a.iloc[cut:], b.iloc[cut:]
    best, best_sh = DEFAULT, -np.inf
    for p in GRID:
        _, r, _ = backtest(a_is, b_is, p, fees)
        sh = sharpe(r)
        if sh > best_sh:
            best, best_sh = p, sh
    _, r_oos, _ = backtest(a_oos, b_oos, best, fees)
    _, r_def, _ = backtest(a_oos, b_oos, DEFAULT, fees)
    return {
        "is_sharpe": round(best_sh, 2),
        "oos_sharpe_tuned": round(sharpe(r_oos), 2),
        "oos_sharpe_default": round(sharpe(r_def), 2),
        "best": best,  # type: ignore[dict-item]
    }


def expanding_folds(a: pd.Series, b: pd.Series, fees: float, n_folds: int = 5) -> list[float]:
    a, b = a.align(b, join="inner")
    n = len(a)
    out: list[float] = []
    edges = np.linspace(int(n * 0.4), n, n_folds + 1).astype(int)
    for k in range(n_folds):
        lo, hi = edges[k], edges[k + 1]
        _, r, _ = backtest(a.iloc[:hi], b.iloc[:hi], DEFAULT, fees)
        out.append(round(sharpe(r.iloc[lo:hi]), 2))  # OOS = newest block only
    return out


# --------------------------------------------------------------------------
# report
# --------------------------------------------------------------------------
def existing_strategy_returns(price: pd.Series) -> dict[str, pd.Series]:
    bars = pd.DataFrame(
        {
            "ts": price.index,
            "open": price.to_numpy(),
            "high": price.to_numpy(),
            "low": price.to_numpy(),
            "close": price.to_numpy(),
            "volume": 0.0,
        }
    ).reset_index(drop=True)
    eng = VBTEngine(init_cash=100_000.0, fees_bps=2.0)
    out: dict[str, pd.Series] = {}
    for nm, strat in [
        (f"bb_reversion[{price.name}]", BBReversion(bb_window=20, trend_window=200, max_hold=10)),
        (f"sma_crossover[{price.name}]", SmaCrossover(fast=20, slow=50)),
    ]:
        res = eng.run(bars, strat)
        r = res.returns.copy()
        r.index = price.index[-len(r) :] if len(r) <= len(price) else price.index
        out[nm] = r
    return out


def regime_table(ret: pd.Series) -> pd.DataFrame:
    regimes = {
        "2020-2021 (COVID/bull)": ("2020-01-01", "2021-12-31"),
        "2022 (Fed hikes/bear)": ("2022-01-01", "2022-12-31"),
        "2023-2025 (recovery)": ("2023-01-01", "2026-05-15"),
        "full": (START, END),
    }
    rows = []
    for nm, (s, e) in regimes.items():
        sl = ret.loc[(ret.index >= s) & (ret.index <= e)]
        eq = (1 + sl).cumprod()
        m = compute_metrics(eq)
        rows.append(
            {
                "regime": nm,
                "sharpe": round(sharpe(sl), 2),
                "cagr%": round(m.cagr * 100, 1),
                "maxdd%": round(m.max_drawdown * 100, 1),
            }
        )
    return pd.DataFrame(rows)


PAIRS = {
    "AUD/NZD": ("Australia", "New Zealand", 2.0),
    "EUR/GBP": ("Euro", "United Kingdom", 2.0),
    "CAD/NOK": ("Canada", "Norway", 2.0),
}
CRYPTO_PAIR = ("BTC", "ETH", 10.0)


def main() -> None:
    pd.set_option("display.width", 140)
    legs: dict[str, pd.Series] = {}
    main_rets: dict[str, pd.Series] = {}

    print("=" * 78)
    print("COINTEGRATION DIAGNOSTICS & FULL-SAMPLE BACKTEST (default params)")
    print(f"params: {DEFAULT}")
    print("=" * 78)
    diag_rows, perf_rows = [], []
    for label, (ca, cb, fees) in PAIRS.items():
        a, b = leg(ca), leg(cb)
        legs[ca], legs[cb] = a, b
        a2, b2 = a.align(b, join="inner")
        # full-sample static hedge ratio + cointegration on the static spread
        beta = float(rolling_hedge_ratio(np.log(a2), np.log(b2), len(a2)).iloc[-1])
        static_spread = np.log(a2) - beta * np.log(b2)
        diag_rows.append(
            {
                "pair": label,
                "beta": round(beta, 3),
                "corr_logret": round(np.log(a2).diff().corr(np.log(b2).diff()), 3),
                "adf_t": round(adf_tstat(static_spread), 2),
                "half_life_d": round(half_life(static_spread), 1),
            }
        )
        eq, r, pos = backtest(a, b, DEFAULT, fees)
        main_rets[label] = r
        row = metrics_row(label, eq)
        row["trades"] = int((pos.diff().abs() > 0).sum())
        perf_rows.append(row)

    print("\n-- cointegration (full-sample static spread) --")
    print(pd.DataFrame(diag_rows).to_string(index=False))
    print("\n-- full-sample net-of-cost performance (FX 2bps/side) --")
    print(pd.DataFrame(perf_rows).to_string(index=False))

    print("\n" + "=" * 78)
    print("WALK-FORWARD OOS  (70% in-sample tune → 30% out-of-sample)")
    print("=" * 78)
    wf_rows = []
    for label, (ca, cb, fees) in PAIRS.items():
        wf = split_70_30(legs[ca], legs[cb], fees)
        folds = expanding_folds(legs[ca], legs[cb], fees)
        wf_rows.append(
            {
                "pair": label,
                "is_sharpe": wf["is_sharpe"],
                "oos_sharpe_tuned": wf["oos_sharpe_tuned"],
                "oos_sharpe_default": wf["oos_sharpe_default"],
                "expanding_folds": folds,
                "fold_mean": round(float(np.mean(folds)), 2),
            }
        )
    print(pd.DataFrame(wf_rows).to_string(index=False))

    print("\n" + "=" * 78)
    print("PARAMETER STABILITY  (full-sample Sharpe across neighbouring params)")
    print("=" * 78)
    for label, (ca, cb, fees) in PAIRS.items():
        cells = {}
        for ez in (1.5, 2.0, 2.5):
            for zw in (40, 60, 90):
                _, r, _ = backtest(legs[ca], legs[cb], Params(z_window=zw, entry_z=ez), fees)
                cells[(ez, zw)] = round(sharpe(r), 2)
        grid = pd.DataFrame(
            [[cells[(ez, zw)] for zw in (40, 60, 90)] for ez in (1.5, 2.0, 2.5)],
            index=[f"entry_z={e}" for e in (1.5, 2.0, 2.5)],
            columns=[f"z_w={z}" for z in (40, 60, 90)],
        )
        print(f"\n{label}:")
        print(grid.to_string())

    print("\n" + "=" * 78)
    print("REGIME DECOMPOSITION  (default params, net of cost)")
    print("=" * 78)
    for label in PAIRS:
        print(f"\n{label}:")
        print(regime_table(main_rets[label]).to_string(index=False))

    print("\n" + "=" * 78)
    print("CORRELATION WITH EXISTING STRATEGIES (daily returns, FX markets)")
    print("=" * 78)
    corr_cols: dict[str, pd.Series] = {f"pairs[{k}]": v for k, v in main_rets.items()}
    for ca in ("Australia", "Euro", "Canada"):
        corr_cols.update(existing_strategy_returns(legs[ca]))
    cdf = pd.DataFrame(corr_cols).dropna()
    corr = cdf.corr()
    pair_names = [f"pairs[{k}]" for k in main_rets]
    print(corr.loc[pair_names].round(2).to_string())
    others = [c for c in corr.columns if c not in pair_names]
    mx = corr.loc[pair_names, others].abs().max().max()
    print(f"\nmax |corr| of any pairs strategy vs any existing strategy: {mx:.2f}")

    print("\n" + "=" * 78)
    print("CRYPTO CROSS-CHECK (appendix only — NOT an accept anchor)")
    print("=" * 78)
    bc, ec, cf = CRYPTO_PAIR
    a, b = coin_leg(bc), coin_leg(ec)
    a2, b2 = a.align(b, join="inner")
    beta = float(rolling_hedge_ratio(np.log(a2), np.log(b2), len(a2)).iloc[-1])
    ss = np.log(a2) - beta * np.log(b2)
    eq, r, pos = backtest(a, b, DEFAULT, cf)
    print(f"BTC/ETH  beta={beta:.3f}  adf_t={adf_tstat(ss):.2f}  half_life={half_life(ss):.1f}d")
    print(pd.DataFrame([metrics_row("BTC/ETH (10bps/side)", eq)]).to_string(index=False))


if __name__ == "__main__":
    main()
