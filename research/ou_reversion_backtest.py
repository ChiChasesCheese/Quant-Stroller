"""OUReversion validated as an FX cointegration pairs / stat-arb book.

Discipline (per the research mandate): traditional markets only as the
acceptance anchor. FX majors are the universe here; no crypto rocketship.
Everything is causal — rolling hedge ratios and z-score statistics use only
trailing data, so slicing the causal return stream to a test window is a
faithful "trade-live-over-this-period" view.

Run:  uv run python research/ou_reversion_backtest.py
"""

from __future__ import annotations

import itertools
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fx_data_loader import aligned_close, load_panel

from quant.backtest.metrics import compute_metrics
from quant.strategy.ou_reversion import OUReversion

# MacKinnon (1991) Engle-Granger residual-ADF critical values, N=2, constant.
EG_CRIT = {"1%": -3.90, "5%": -3.34, "10%": -3.04}

# A-priori parameters — standard pairs-trading priors, chosen WITHOUT looking
# at the test period. The sweep below probes their neighbourhood for stability.
BETA_WINDOW = 250  # ~1y trailing hedge-ratio regression
Z_WINDOW = 60
ENTRY_Z = 2.0
EXIT_Z = 0.5
STOP_Z = 4.0
MAX_HOLD = 60
FX_FEES_BPS = 2.0  # per-leg, per unit turnover (round-trip handled by turnover)


# ----------------------------- cointegration -----------------------------


def _ols(y: np.ndarray, x: np.ndarray) -> tuple[float, float, np.ndarray]:
    """y = a + b x + e. Returns (a, b, resid)."""
    xm = np.column_stack([np.ones_like(x), x])
    coef, *_ = np.linalg.lstsq(xm, y, rcond=None)
    resid = y - xm @ coef
    return float(coef[0]), float(coef[1]), resid


def _adf_tstat(series: np.ndarray, maxlag: int = 1) -> float:
    """Augmented Dickey-Fuller t-statistic on the lagged-level coefficient
    (constant, no trend). Negative and large-magnitude => stationary."""
    y = np.asarray(series, dtype=float)
    dy = np.diff(y)
    n = len(dy)
    if n <= maxlag + 3:
        return 0.0
    rows = n - maxlag
    ylag = y[maxlag:-1]
    cols = [np.ones(rows), ylag]
    for lag in range(1, maxlag + 1):
        cols.append(dy[maxlag - lag : n - lag])
    xm = np.column_stack(cols)
    target = dy[maxlag:]
    coef, *_ = np.linalg.lstsq(xm, target, rcond=None)
    resid = target - xm @ coef
    dof = rows - xm.shape[1]
    if dof <= 0:
        return 0.0
    sigma2 = float(resid @ resid) / dof
    xtx_inv = np.linalg.inv(xm.T @ xm)
    se_gamma = float(np.sqrt(sigma2 * xtx_inv[1, 1]))
    if se_gamma == 0:
        return 0.0
    return float(coef[1] / se_gamma)


def engle_granger(log_a: pd.Series, log_b: pd.Series) -> tuple[float, float, float]:
    """Static EG test. Returns (beta, alpha, adf_t) for log_a ~ a + b*log_b."""
    a, b, resid = _ols(log_a.to_numpy(), log_b.to_numpy())
    return b, a, _adf_tstat(resid, maxlag=1)


def screen_pairs(close: pd.DataFrame) -> pd.DataFrame:
    """Rank every pair by static EG ADF t-stat on the given (train) window."""
    rows = []
    logc = np.log(close)
    for a, b in itertools.combinations(close.columns, 2):
        beta, _, adf_t = engle_granger(logc[a], logc[b])
        rows.append({"a": a, "b": b, "beta": beta, "adf_t": adf_t})
    out = pd.DataFrame(rows).sort_values("adf_t").reset_index(drop=True)
    return out


# ------------------------------- backtest ---------------------------------


def rolling_hedge(log_a: pd.Series, log_b: pd.Series, window: int) -> tuple[pd.Series, pd.Series]:
    """Causal trailing-window hedge: beta_t and alpha_t over the window ending
    at t (inclusive). Both use only data up to t."""
    cov = log_a.rolling(window).cov(log_b)
    var = log_b.rolling(window).var()
    beta = cov / var
    alpha = log_a.rolling(window).mean() - beta * log_b.rolling(window).mean()
    return beta, alpha


def build_spread_bars(close_a: pd.Series, close_b: pd.Series, window: int) -> pd.DataFrame:
    """Bars whose ``close`` is the causal log-spread s_t = logA - beta_t*logB - alpha_t.
    Carries beta_t and the leg returns for the PnL accounting."""
    idx = close_a.index
    la, lb = np.log(close_a), np.log(close_b)
    beta, alpha = rolling_hedge(la, lb, window)
    spread = la - beta * lb - alpha
    return pd.DataFrame(
        {
            "ts": idx,
            "open": spread,
            "high": spread,
            "low": spread,
            "close": spread,
            "volume": 0.0,
            "beta": beta,
            "ret_a": close_a.pct_change(),
            "ret_b": close_b.pct_change(),
        }
    ).reset_index(drop=True)


def pair_returns(
    spread_bars: pd.DataFrame, strat: OUReversion, fees_bps: float = FX_FEES_BPS
) -> pd.Series:
    """Daily net return of a dollar-neutral long/short book on the two legs,
    sized from the strategy's target state and the trailing hedge ratio.

    A long-spread (state +1) holds +1/(1+|b|) of A and -b/(1+|b|) of B; short
    flips the signs. Gross exposure is normalised to 1. Turnover (including
    hedge-ratio drift) is charged ``fees_bps`` per leg.
    """
    state = strat.target_state(spread_bars).to_numpy()
    beta = spread_bars["beta"].to_numpy()
    inv = 1.0 / (1.0 + np.abs(beta))
    w_a = state * inv
    w_b = -state * beta * inv
    w_a = np.nan_to_num(w_a)
    w_b = np.nan_to_num(w_b)

    ret_a = spread_bars["ret_a"].fillna(0.0).to_numpy()
    ret_b = spread_bars["ret_b"].fillna(0.0).to_numpy()

    w_a_prev = np.concatenate([[0.0], w_a[:-1]])
    w_b_prev = np.concatenate([[0.0], w_b[:-1]])
    gross = w_a_prev * ret_a + w_b_prev * ret_b

    # Turnover charged when the held position is changed (at the prior close).
    turn = np.abs(np.diff(w_a, prepend=0.0)) + np.abs(np.diff(w_b, prepend=0.0))
    cost = (fees_bps / 1e4) * np.concatenate([[0.0], turn[:-1]])

    net = gross - cost
    return pd.Series(net, index=spread_bars["ts"]).fillna(0.0)


def metrics_from_returns(returns: pd.Series, periods: int = 252) -> dict[str, float]:
    equity = (1.0 + returns).cumprod()
    return compute_metrics(equity, periods_per_year=periods).summary()


# ------------------------------ evaluation --------------------------------


@dataclass
class PairResult:
    a: str
    b: str
    full: dict[str, float]
    train: dict[str, float]
    test: dict[str, float]
    returns: pd.Series


def evaluate_pair(
    close: pd.DataFrame,
    a: str,
    b: str,
    *,
    z_window: int = Z_WINDOW,
    entry_z: float = ENTRY_Z,
    exit_z: float = EXIT_Z,
    stop_z: float = STOP_Z,
    max_hold: int = MAX_HOLD,
    beta_window: int = BETA_WINDOW,
    train_ratio: float = 0.70,
) -> PairResult:
    bars = build_spread_bars(close[a], close[b], beta_window)
    strat = OUReversion(
        z_window=z_window, entry_z=entry_z, exit_z=exit_z, stop_z=stop_z, max_hold=max_hold
    )
    rets = pair_returns(bars, strat)
    split = int(len(rets) * train_ratio)
    return PairResult(
        a=a,
        b=b,
        full=metrics_from_returns(rets),
        train=metrics_from_returns(rets.iloc[:split]),
        test=metrics_from_returns(rets.iloc[split:]),
        returns=rets,
    )


def expanding_folds(returns: pd.Series, n_folds: int = 5, min_train: float = 0.4) -> list[float]:
    """OOS Sharpe per expanding-window test fold (params fixed a priori)."""
    n = len(returns)
    start = int(n * min_train)
    bounds = np.linspace(start, n, n_folds + 1).astype(int)
    out = []
    for i in range(n_folds):
        seg = returns.iloc[bounds[i] : bounds[i + 1]]
        out.append(metrics_from_returns(seg)["sharpe"])
    return out


REGIMES = {
    "2013-2019 pre": ("2012-01-01", "2019-12-31"),
    "2020-2021 covid/bull": ("2020-01-01", "2021-12-31"),
    "2022 hiking (partial)": ("2022-01-01", "2022-12-31"),
}


def regime_breakdown(returns: pd.Series) -> dict[str, dict[str, float]]:
    out = {}
    for label, (lo, hi) in REGIMES.items():
        seg = returns[(returns.index >= lo) & (returns.index <= hi)]
        out[label] = metrics_from_returns(seg) if len(seg) > 20 else {"sharpe": float("nan")}
    return out


def existing_strategy_returns(close: pd.DataFrame, symbol: str) -> dict[str, pd.Series]:
    """Daily returns of representative existing single-asset strategies on an
    FX series, for the diversification correlation check."""
    from quant.backtest.vbt_engine import VBTEngine
    from quant.strategy.bb_reversion import BBReversion
    from quant.strategy.sma_crossover import SmaCrossover

    px = close[symbol]
    bars = pd.DataFrame(
        {
            "ts": px.index,
            "open": px.to_numpy(),
            "high": px.to_numpy(),
            "low": px.to_numpy(),
            "close": px.to_numpy(),
            "volume": 0.0,
        }
    ).reset_index(drop=True)
    eng = VBTEngine(init_cash=100_000.0, fees_bps=FX_FEES_BPS)
    out = {}
    for name, strat in {
        f"sma_{symbol}": SmaCrossover(fast=20, slow=50),
        f"bbrev_{symbol}": BBReversion(bb_window=20, trend_window=200, max_hold=10),
    }.items():
        eq = eng.run(bars, strat).equity
        out[name] = eq.pct_change().fillna(0.0)
    return out


def _fmt(d: dict[str, float]) -> str:
    return (
        f"sharpe={d.get('sharpe', float('nan')):6.2f}  "
        f"sortino={d.get('sortino', float('nan')):6.2f}  "
        f"maxDD={d.get('max_drawdown', float('nan')):6.2%}  "
        f"cagr={d.get('cagr', float('nan')):6.2%}  "
        f"tot={d.get('total_return', float('nan')):7.2%}"
    )


def main() -> None:
    panel = load_panel()
    close = aligned_close(panel)
    n = len(close)
    split = int(n * 0.70)
    train_close = close.iloc[:split]
    print(f"# panel: {n} bars  {close.index[0].date()} -> {close.index[-1].date()}")
    print(
        f"# train (cointegration screen): {close.index[0].date()} -> {close.index[split].date()}\n"
    )

    print("== Engle-Granger screen on TRAIN (top 8 by ADF t) ==")
    screen = screen_pairs(train_close)
    for _, r in screen.head(8).iterrows():
        flag = (
            "coint@5%"
            if r["adf_t"] < EG_CRIT["5%"]
            else ("coint@10%" if r["adf_t"] < EG_CRIT["10%"] else "-")
        )
        print(f"  {r['a']}/{r['b']:8s} beta={r['beta']:6.2f}  adf_t={r['adf_t']:6.2f}  {flag}")

    # Select pairs cointegrated on TRAIN at 10% — purely a train-side decision.
    selected = [(r["a"], r["b"]) for _, r in screen.iterrows() if r["adf_t"] < EG_CRIT["10%"]][:5]
    if not selected:
        selected = [(screen.iloc[0]["a"], screen.iloc[0]["b"])]
    print(f"\n# selected (train-cointegrated @10%): {selected}\n")

    print("== Per-pair full / train / TEST(OOS) ==")
    results: list[PairResult] = []
    for a, b in selected:
        res = evaluate_pair(close, a, b)
        results.append(res)
        print(f"  {a}/{b}")
        print(f"    full : {_fmt(res.full)}")
        print(f"    train: {_fmt(res.train)}")
        print(f"    TEST : {_fmt(res.test)}")

    # Equal-weight portfolio of selected pairs.
    port = pd.concat([r.returns for r in results], axis=1).fillna(0.0).mean(axis=1)
    print("\n== Equal-weight PORTFOLIO of selected pairs ==")
    print(f"    full : {_fmt(metrics_from_returns(port))}")
    psplit = int(len(port) * 0.70)
    print(f"    train: {_fmt(metrics_from_returns(port.iloc[:psplit]))}")
    print(f"    TEST : {_fmt(metrics_from_returns(port.iloc[psplit:]))}")

    print("\n== Expanding-window OOS Sharpe per fold (portfolio) ==")
    print("   ", [round(s, 2) for s in expanding_folds(port)])

    print("\n== Regime breakdown (portfolio) ==")
    for label, m in regime_breakdown(port).items():
        print(f"  {label:24s}: {_fmt(m)}")

    print("\n== Parameter stability (portfolio full-sample sharpe) ==")
    base_sharpe = metrics_from_returns(port)["sharpe"]
    print(f"  base (entry={ENTRY_Z}, zw={Z_WINDOW}, bw={BETA_WINDOW}): sharpe={base_sharpe:.2f}")
    for ez in (1.5, 2.0, 2.5):
        for zw in (40, 60, 80):
            rets = []
            for a, b in selected:
                r = evaluate_pair(close, a, b, entry_z=ez, z_window=zw)
                rets.append(r.returns)
            p = pd.concat(rets, axis=1).fillna(0.0).mean(axis=1)
            print(
                f"    entry_z={ez}  z_window={zw}: sharpe={metrics_from_returns(p)['sharpe']:.2f}"
            )

    print("\n== Correlation vs existing strategies (daily returns, full sample) ==")
    others: dict[str, pd.Series] = {}
    for sym in ("EURUSD", "GBPUSD"):
        others.update(existing_strategy_returns(close, sym))
    others["OU_pairs_portfolio"] = port
    corr = pd.DataFrame(others).corr()
    print(corr.round(2).to_string())

    # ---- crypto cross-check (robustness only; NOT an acceptance anchor) ----
    print("\n== Crypto cross-check (robustness only, not acceptance) ==")
    try:
        from data_loader import fetch_coin, slice_window

        btc = fetch_coin("btc")
        eth = fetch_coin("eth")
        cc = pd.DataFrame(
            {
                "BTC": slice_window(btc, "2018-01-01").set_index("ts")["close"],
                "ETH": slice_window(eth, "2018-01-01").set_index("ts")["close"],
            }
        ).dropna()
        res = evaluate_pair(cc, "BTC", "ETH")
        print(f"  BTC/ETH full : {_fmt(res.full)}")
        print(f"  BTC/ETH TEST : {_fmt(res.test)}")
    except Exception as exc:  # pragma: no cover - network/data optional
        print(f"  (crypto cross-check skipped: {exc})")


if __name__ == "__main__":
    main()
