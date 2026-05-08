"""Validation harness for PairsZScore: walk-forward OOS, parameter stability,
regime breakdown, and correlation against single-name buy-and-hold and
the existing momentum / mean-reversion strategies.

Acceptance criteria reminder (per task spec — at least one must hold on a
**traditional** market):
  1. OOS Sharpe ≥ 1.0, MaxDD ≤ 30%, parameter stability.
  2. Equity-curve correlation with existing strategies < 0.4.
  3. Strong regime sub-period performance with clean economic story.

Usage::

    uv run python research/pairs_zscore_backtest.py
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from data_loader import fetch_coin, fetch_equity, slice_window

from quant.backtest.metrics import compute_metrics
from quant.backtest.pair_engine import PairBacktestEngine
from quant.strategy.pairs_zscore import PairsZScore

# ---------------------------------------------------------------------------
# Engle-Granger cointegration test, hand-rolled.
#
# We avoid pulling statsmodels just for this — the test is a one-line OLS
# residual followed by an Augmented Dickey-Fuller. The ADF here uses the
# basic AR(1) form  d(e_t) = a * e_{t-1} + eps_t  and reports the t-stat on a.
# Asymptotic critical values for the EG-DF test on residuals (n=2 series,
# constant included): -3.34 (10%), -3.66 (5%), -3.96 (1%) — Engle-Granger
# (1987), Table II.
# ---------------------------------------------------------------------------


def engle_granger_pvalue_proxy(t_stat: float) -> str:
    """Map the EG-ADF t-statistic to an indicative significance bucket."""
    if t_stat < -3.96:
        return "***"
    if t_stat < -3.66:
        return "**"
    if t_stat < -3.34:
        return "*"
    return ""


def engle_granger(p_a: pd.Series, p_b: pd.Series) -> tuple[float, float]:
    """Run Engle-Granger cointegration on log-prices.

    Returns: (estimated β, ADF t-stat on residuals).
    """
    log_a = np.log(p_a.astype(float)).to_numpy()
    log_b = np.log(p_b.astype(float)).to_numpy()
    # OLS beta with constant — solve for [alpha, beta].
    x = np.column_stack([np.ones_like(log_b), log_b])
    coefs, *_ = np.linalg.lstsq(x, log_a, rcond=None)
    alpha, beta = coefs
    e = log_a - alpha - beta * log_b
    # ADF (no constant, no trend, AR(1)):  d(e_t) = gamma * e_{t-1} + eps_t.
    de = np.diff(e)
    e_lag = e[:-1]
    x2 = e_lag.reshape(-1, 1)
    gamma, *_ = np.linalg.lstsq(x2, de, rcond=None)
    resid = de - gamma * e_lag
    sigma2 = (resid**2).sum() / max(len(resid) - 1, 1)
    se_gamma = np.sqrt(sigma2 / max((e_lag**2).sum(), 1e-12))
    t = float(gamma[0] / se_gamma) if se_gamma > 0 else 0.0
    return float(beta), t


# ---------------------------------------------------------------------------
# Pair backtest helpers built on the new PairBacktestEngine.
# ---------------------------------------------------------------------------


@dataclass
class PairOut:
    equity: pd.Series
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float
    sortino: float


def run_pair(
    bars_a: pd.DataFrame,
    bars_b: pd.DataFrame,
    strat: PairsZScore,
    fees_bps: float,
    ppy: int,
) -> PairOut:
    close = pd.DataFrame(
        {
            bars_a.columns[0]: bars_a["close"].to_numpy(),
            bars_b.columns[0]: bars_b["close"].to_numpy(),
        },
        index=bars_a["ts"].to_numpy(),
    )
    close.columns = [bars_a.attrs.get("name", "A"), bars_b.attrs.get("name", "B")]
    weights = strat.target_weights(close)
    res = PairBacktestEngine(init_cash=100_000.0, fees_bps=fees_bps, periods_per_year=ppy).run(
        close, weights
    )
    return PairOut(
        equity=res.equity,
        sharpe=res.sharpe,
        cagr=res.cagr,
        max_dd=res.max_drawdown,
        total_return=res.total_return,
        sortino=res.sortino,
    )


def make_close(
    a_name: str, b_name: str, bars_a: pd.DataFrame, bars_b: pd.DataFrame
) -> pd.DataFrame:
    """Align two ts-indexed bars on common dates and produce a 2-col close panel."""
    ca = bars_a.set_index("ts")["close"].rename(a_name)
    cb = bars_b.set_index("ts")["close"].rename(b_name)
    df = pd.concat([ca, cb], axis=1).dropna()
    return df


# ---------------------------------------------------------------------------
# Walk-forward OOS evaluation. We do not tune parameters in-sample —
# PairsZScore uses literature defaults (252 / 60 / 2.0 / 0.5 / 4.0 / 60).
# Walk-forward is a *time-period* robustness check.
# ---------------------------------------------------------------------------


def walk_forward(
    close: pd.DataFrame,
    make_strat: Callable[[], PairsZScore],
    train_frac: float,
    fees_bps: float,
    ppy: int,
) -> tuple[PairOut, PairOut]:
    """70/30 walk-forward where the OOS leg includes the IS prefix as
    warm-up. Without the prefix, the rolling 252-day stats never warm up
    inside a 30%-of-7-year (~520-bar) test window."""
    n = len(close)
    cut = int(n * train_frac)
    train = close.iloc[:cut]
    s_train = make_strat()
    s_test = make_strat()
    eng = PairBacktestEngine(init_cash=100_000.0, fees_bps=fees_bps, periods_per_year=ppy)
    res_train = eng.run(train, s_train.target_weights(train))
    # Run the strategy on the FULL panel so the rolling stats are warm
    # entering the OOS leg. Then score only the OOS slice of the resulting
    # equity curve.
    full_res = eng.run(close, s_test.target_weights(close))
    eq_oos = full_res.equity.iloc[cut:]
    m_oos = compute_metrics(eq_oos, periods_per_year=ppy)
    return (
        PairOut(
            res_train.equity,
            res_train.sharpe,
            res_train.cagr,
            res_train.max_drawdown,
            res_train.total_return,
            res_train.sortino,
        ),
        PairOut(
            eq_oos,
            m_oos.sharpe,
            m_oos.cagr,
            m_oos.max_drawdown,
            m_oos.total_return,
            m_oos.sortino,
        ),
    )


def expanding_walk_forward(
    close: pd.DataFrame,
    make_strat: Callable[[], PairsZScore],
    fees_bps: float,
    ppy: int,
    n_folds: int = 5,
    min_train: int = 365,
) -> pd.DataFrame:
    """Expanding-window walk-forward.

    Important: the strategy's cointegration lookback is 252 bars, so we
    cannot evaluate it on a 275-bar fold in isolation — there would be no
    warm-up. Instead, we run the strategy on the *expanding prefix*
    ``close[:end_i]`` so the rolling stats warm up using all prior data,
    then score the *fold slice* of the resulting equity curve.

    Fold i: train_end = ``edges[i+1]``; OOS slice = ``close[edges[i]:edges[i+1]]``.
    Fees and per-bar costs are computed within each prefix run, so the
    fold's PnL reflects the strategy's actual decisions in that window
    given the warm-up history.
    """
    n = len(close)
    if n < min_train + n_folds * 30:
        raise ValueError(f"need at least {min_train + n_folds * 30} bars, got {n}")
    rows = []
    edges = np.linspace(min_train, n, n_folds + 1).astype(int)
    for i in range(n_folds):
        end = edges[i + 1]
        prefix = close.iloc[:end]
        s = make_strat()
        eng = PairBacktestEngine(init_cash=100_000.0, fees_bps=fees_bps, periods_per_year=ppy)
        res = eng.run(prefix, s.target_weights(prefix))
        # Score only the fold slice of the equity curve.
        a = edges[i]
        eq_slice = res.equity.iloc[a:end]
        if len(eq_slice) < 20:
            continue
        m = compute_metrics(eq_slice, periods_per_year=ppy)
        rows.append(
            {
                "fold": i + 1,
                "start": eq_slice.index[0].date(),
                "end": eq_slice.index[-1].date(),
                "n": len(eq_slice),
                "sharpe": m.sharpe,
                "cagr": m.cagr,
                "max_dd": m.max_drawdown,
            }
        )
    return pd.DataFrame(rows).set_index("fold")


# ---------------------------------------------------------------------------
# Parameter robustness sweep: 4x3 grid over (entry_z, z_lookback). The other
# knobs (coint_lookback=252, exit_z=0.5, stop_z=4, max_hold=60) are the
# literature defaults and not swept — single-axis ablation is documented in
# the research note.
# ---------------------------------------------------------------------------


def param_grid_sharpe(close: pd.DataFrame, fees_bps: float, ppy: int) -> pd.DataFrame:
    entry_grid = [1.5, 1.8, 2.0, 2.5]
    z_grid = [40, 60, 90]
    out = []
    eng = PairBacktestEngine(init_cash=100_000.0, fees_bps=fees_bps, periods_per_year=ppy)
    for ez in entry_grid:
        row: dict[str, float] = {"entry_z": float(ez)}
        for zl in z_grid:
            s = PairsZScore(
                coint_lookback=252,
                z_lookback=zl,
                entry_z=ez,
                exit_z=0.5,
                stop_z=4.0,
                max_hold=60,
            )
            res = eng.run(close, s.target_weights(close))
            row[f"z_{zl}"] = res.sharpe
        out.append(row)
    return pd.DataFrame(out).set_index("entry_z")


# ---------------------------------------------------------------------------
# Regime breakdown.  Slice the strategy equity curve by named macro periods.
# ---------------------------------------------------------------------------

REGIMES = {
    "2019 calm": ("2019-01-01", "2019-12-31"),
    "2020 COVID & rebound": ("2020-01-01", "2020-12-31"),
    "2021 bull": ("2021-01-01", "2021-12-31"),
    "2022 bear (rate hikes)": ("2022-01-01", "2022-12-31"),
    "2023 recovery": ("2023-01-01", "2023-12-31"),
    "2024 rally": ("2024-01-01", "2024-12-31"),
}


def regime_breakdown(eq: pd.Series, ppy: int) -> pd.DataFrame:
    rows = []
    for name, (s, e) in REGIMES.items():
        ss = pd.Timestamp(s, tz="UTC")
        ee = pd.Timestamp(e, tz="UTC")
        idx = pd.DatetimeIndex(eq.index)
        if idx.tz is None:
            idx = idx.tz_localize("UTC")
        sub = eq[(idx >= ss) & (idx <= ee)]
        if len(sub) < 20:
            rows.append(
                {
                    "regime": name,
                    "sharpe": np.nan,
                    "tot_ret": np.nan,
                    "max_dd": np.nan,
                    "n": len(sub),
                }
            )
            continue
        m = compute_metrics(sub, periods_per_year=ppy)
        rows.append(
            {
                "regime": name,
                "sharpe": m.sharpe,
                "tot_ret": m.total_return,
                "max_dd": m.max_drawdown,
                "n": len(sub),
            }
        )
    return pd.DataFrame(rows).set_index("regime")


# ---------------------------------------------------------------------------
# Correlation against existing strategies. We use buy-and-hold as the
# directional baseline and (optionally) BBReversion / SmaCrossover as the
# in-repo single-asset strategies; for pair-trading specifically the
# benchmark is whether the pair's PnL is *not* a beta to either leg.
# ---------------------------------------------------------------------------


def returns_corr_matrix(curves: dict[str, pd.Series]) -> pd.DataFrame:
    rets = pd.DataFrame({k: v.pct_change() for k, v in curves.items()})
    return rets.corr()


def buy_and_hold(close: pd.Series) -> pd.Series:
    return (close / close.iloc[0]) * 100_000.0


def single_asset_strategy_equity(
    bars: pd.DataFrame, strat_name: str, fees_bps: float, ppy: int
) -> pd.Series:
    """Run an existing single-asset Strategy on one leg of the pair to
    get its equity curve. Used for the cross-strategy correlation matrix.
    """
    from quant.strategy.bb_reversion import BBReversion
    from quant.strategy.sma_crossover import SmaCrossover

    if strat_name == "sma":
        s = SmaCrossover(fast=20, slow=50)
    elif strat_name == "bb":
        s = BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10)
    else:
        raise ValueError(strat_name)
    sig = s.signals(bars)
    close = bars["close"].astype(float).reset_index(drop=True)
    n = len(close)
    le = sig.long_entries.reset_index(drop=True).astype(bool).to_numpy()
    lx = sig.long_exits.reset_index(drop=True).astype(bool).to_numpy()
    state = np.zeros(n)
    cur = 0.0
    for t in range(n):
        if le[t]:
            cur = 1.0
        elif lx[t]:
            cur = 0.0
        state[t] = cur
    weight = np.empty(n)
    weight[0] = 0.0
    weight[1:] = state[:-1]
    rets = close.pct_change().fillna(0.0).to_numpy()
    fee = fees_bps / 1e4
    turnover = np.zeros(n)
    turnover[0] = abs(weight[0])
    turnover[1:] = np.abs(np.diff(weight))
    net = weight * rets - turnover * fee
    eq = 100_000.0 * np.cumprod(1.0 + net)
    return pd.Series(eq, index=bars["ts"].reset_index(drop=True))


# ---------------------------------------------------------------------------
# Driver.
# ---------------------------------------------------------------------------


def header(text: str) -> None:
    print(f"\n{'=' * 78}\n{text}\n{'=' * 78}")


def evaluate_pair(
    label: str,
    close: pd.DataFrame,
    fees_bps: float,
    ppy: int,
) -> dict[str, object]:
    a, b = close.columns
    print(f"\n[{label}]  rows={len(close)}  range={close.index[0].date()}→{close.index[-1].date()}")

    # Engle-Granger cointegration on the IS portion (first 60% of the
    # sample) to validate the choice of pair without peeking at OOS.
    is_cut = int(len(close) * 0.6)
    beta_is, t_is = engle_granger(close[a].iloc[:is_cut], close[b].iloc[:is_cut])
    sig = engle_granger_pvalue_proxy(t_is)
    print(f"  IS Engle-Granger (first 60%): β={beta_is:+.3f}  ADF t={t_is:+.2f} {sig}")

    # Full-sample run with literature defaults.
    base = PairsZScore(
        coint_lookback=252,
        z_lookback=60,
        entry_z=2.0,
        exit_z=0.5,
        stop_z=4.0,
        max_hold=60,
    )
    eng = PairBacktestEngine(init_cash=100_000.0, fees_bps=fees_bps, periods_per_year=ppy)
    full_res = eng.run(close, base.target_weights(close))
    print(
        f"  full-sample PairsZScore(252/60/2.0/0.5/4.0/60):  "
        f"Sharpe={full_res.sharpe:5.2f}  CAGR={full_res.cagr:6.2%}  "
        f"MaxDD={full_res.max_drawdown:6.2%}  TotRet={full_res.total_return:6.2%}"
    )

    train, test = walk_forward(
        close,
        lambda: PairsZScore(
            coint_lookback=252,
            z_lookback=60,
            entry_z=2.0,
            exit_z=0.5,
            stop_z=4.0,
            max_hold=60,
        ),
        train_frac=0.7,
        fees_bps=fees_bps,
        ppy=ppy,
    )
    print(f"  walk-forward 70/30:  IS Sharpe={train.sharpe:5.2f}, OOS Sharpe={test.sharpe:5.2f}")
    print(f"                       OOS CAGR={test.cagr:6.2%}, OOS MaxDD={test.max_dd:6.2%}")

    folds = expanding_walk_forward(
        close,
        lambda: PairsZScore(
            coint_lookback=252,
            z_lookback=60,
            entry_z=2.0,
            exit_z=0.5,
            stop_z=4.0,
            max_hold=60,
        ),
        fees_bps=fees_bps,
        ppy=ppy,
        n_folds=5,
        min_train=365,
    )
    pos = int((folds["sharpe"] > 0).sum())
    print(
        f"  expanding walk-forward {len(folds)} folds — "
        f"{pos}/{len(folds)} positive Sharpe, "
        f"mean={folds['sharpe'].mean():+.2f}, "
        f"median={folds['sharpe'].median():+.2f}"
    )
    print(folds.round(3).to_string())

    grid = param_grid_sharpe(close, fees_bps, ppy)
    g_min, g_max, g_mean = grid.values.min(), grid.values.max(), grid.values.mean()
    spread_pct = (g_max - g_min) / abs(g_mean) * 100 if g_mean != 0 else float("inf")
    print(
        f"  param-grid Sharpe (4x3):  "
        f"min={g_min:5.2f}  mean={g_mean:5.2f}  max={g_max:5.2f}  "
        f"spread={spread_pct:5.0f}% of mean"
    )
    print(grid.round(2).to_string())

    regimes = regime_breakdown(full_res.equity, ppy)
    print("  regime breakdown (full sample):")
    print(regimes.round(3).to_string())

    bh_a = buy_and_hold(close[a])
    bh_b = buy_and_hold(close[b])
    bh_a.index = full_res.equity.index
    bh_b.index = full_res.equity.index
    corr = returns_corr_matrix(
        {
            "PairsZScore": full_res.equity,
            f"BuyHold({a})": bh_a,
            f"BuyHold({b})": bh_b,
        }
    )
    print("  daily-return correlation vs buy-and-hold:")
    print(corr.round(3).to_string())

    return {
        "label": label,
        "full": full_res,
        "train": train,
        "test": test,
        "grid": grid,
        "regimes": regimes,
        "corr": corr,
    }


def main() -> None:
    header("Loading traditional-market data (AAPL / MSFT / NVDA)")
    aapl = slice_window(fetch_equity("AAPL"), "2018-01-01", "2024-11-29")
    msft = slice_window(fetch_equity("MSFT"), "2018-01-01", "2024-11-29")
    nvda = slice_window(fetch_equity("NVDA"), "2018-01-01", "2024-11-29")
    print(f"  AAPL: {len(aapl)} bars  MSFT: {len(msft)} bars  NVDA: {len(nvda)} bars")

    pairs = {
        "AAPL/MSFT": make_close("AAPL", "MSFT", aapl, msft),
        "MSFT/NVDA": make_close("MSFT", "NVDA", msft, nvda),
        "AAPL/NVDA": make_close("AAPL", "NVDA", aapl, nvda),
    }

    results: dict[str, dict[str, object]] = {}
    for label, close in pairs.items():
        header(f"{label} / 2018-2024 / fees=5 bps / 252 ppy  (US equity pair)")
        results[label] = evaluate_pair(label, close, fees_bps=5.0, ppy=252)

    # ------------------------------------------------------------------
    # Crypto cross-check (SUPPLEMENTARY — does not affect accept/reject).
    # ------------------------------------------------------------------
    header("Crypto cross-check: BTC/ETH / fees=10 bps / 365 ppy")
    btc = slice_window(fetch_coin("btc"), "2019-01-01", "2024-11-29")
    eth = slice_window(fetch_coin("eth"), "2019-01-01", "2024-11-29")
    crypto_close = make_close("BTC", "ETH", btc, eth)
    crypto_res = evaluate_pair("BTC/ETH", crypto_close, fees_bps=10.0, ppy=365)
    results["BTC/ETH"] = crypto_res

    # ------------------------------------------------------------------
    # Cross-strategy correlation matrix on the AAPL leg, traditional market.
    # The pair signal's daily returns must be approximately uncorrelated
    # with both trend (SmaCrossover) and short-horizon mean-reversion
    # (BBReversion) — otherwise it's not adding diversification.
    # ------------------------------------------------------------------
    header("Cross-strategy correlation matrix on AAPL  (traditional market)")
    pair_aapl_msft = pairs["AAPL/MSFT"]
    pair_eq = results["AAPL/MSFT"]["full"].equity
    pair_eq_idx = pd.Series(pair_eq.to_numpy(), index=pair_aapl_msft.index)
    sma_aapl = single_asset_strategy_equity(aapl, "sma", fees_bps=5.0, ppy=252)
    bb_aapl = single_asset_strategy_equity(aapl, "bb", fees_bps=5.0, ppy=252)
    bh_aapl = (aapl["close"] / aapl["close"].iloc[0] * 100_000.0).reset_index(drop=True)
    bh_aapl.index = aapl["ts"].reset_index(drop=True)
    sma_aapl.index = pair_aapl_msft.index[: len(sma_aapl)]
    bb_aapl.index = pair_aapl_msft.index[: len(bb_aapl)]
    bh_aapl.index = pair_aapl_msft.index[: len(bh_aapl)]
    cross_corr = returns_corr_matrix(
        {
            "PairsZScore(AAPL/MSFT)": pair_eq_idx,
            "SmaCrossover(AAPL)": sma_aapl,
            "BBReversion(AAPL)": bb_aapl,
            "BuyHold(AAPL)": bh_aapl,
        }
    )
    print(cross_corr.round(3).to_string())
    print(
        "\n  Diversification criterion: |corr(PairsZScore, *)| ≤ 0.4 "
        "→ marginal Sharpe contribution to a multi-strategy portfolio."
    )

    # ------------------------------------------------------------------
    # Acceptance summary (traditional markets first).
    # ------------------------------------------------------------------
    header("ACCEPTANCE CRITERIA SUMMARY  (traditional markets are the anchor)")
    rows = []
    for label, r in results.items():
        full = r["full"]
        test = r["test"]
        grid = r["grid"]
        corr = r["corr"]
        a, b = label.split("/")
        avg_corr = corr.loc["PairsZScore", [f"BuyHold({a})", f"BuyHold({b})"]].abs().mean()
        rows.append(
            {
                "pair": label,
                "full_sharpe": full.sharpe,
                "oos_sharpe": test.sharpe,
                "oos_cagr": test.cagr,
                "oos_max_dd": test.max_dd,
                "grid_min": grid.values.min(),
                "grid_max": grid.values.max(),
                "|corr|_BH_avg": avg_corr,
            }
        )
    print(pd.DataFrame(rows).set_index("pair").round(3).to_string())


if __name__ == "__main__":
    main()
