"""Research-level backtest harness for OUReversion as a *pairs* trader.

Why a separate harness (instead of VBTEngine)
--------------------------------------------
The repo's VBTEngine is single-asset long-only. OU pair trading needs:
  - two underlyings traded simultaneously (long A + short B for "long
    spread"; vice versa for "short spread")
  - a dollar-neutral hedge ratio (rolling OLS β)
  - explicit short-leg P&L accounting

Adding these to the engine would be premature scope. The harness here
computes pair returns by hand from the strategy's signal stream, then
hands the equity curve to ``compute_metrics`` for the standard metric
panel.

What it measures
----------------
For each pair (A, B) we evaluate:

  1. Full-period equity curve and risk-adjusted metrics
  2. Regime decomposition: 2020-21 / 2022 / 2023-25
  3. Walk-forward OOS by chronological 3-fold split
  4. Parameter stability across a small grid of (fit_window, z_entry,
     max_hold)
  5. Correlation of daily returns vs already-shipped strategies
     (bb_reversion, trend_following) on the same pair legs

The standard pair universe in this study:
  - AAPL / MSFT   — US equity, the canonical tech-megacap pair
  - SPY / AAPL    — market-vs-stock, more idiosyncratic risk
  - EUR / CHF     — FX, classic European safe-haven pair (carry-bias)
  - BTC / ETH     — crypto, robustness check only (not gating)
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from data_loader import (
    fetch_coin,
    fetch_equity,
    fetch_fx_wide,
    fx_to_bars,
    slice_window,
)

from quant.backtest.metrics import compute_metrics
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.ou_reversion import OUReversion


@dataclass
class PairConfig:
    name: str
    leg_a: str
    leg_b: str
    fetch_a: object
    fetch_b: object
    fees_bps_per_leg: float
    periods_per_year: int = 252
    market: str = "equity"


@dataclass
class PairResult:
    name: str
    equity: pd.Series
    returns: pd.Series
    position: pd.Series
    spread: pd.Series
    beta: pd.Series
    z: pd.Series
    n_trades: int


# ----------------------------- Spread & pair P&L --------------------------


def rolling_hedge_ratio(log_a: pd.Series, log_b: pd.Series, window: int = 252) -> pd.Series:
    """Rolling OLS beta of log_a on log_b (constant included via demeaning).

    Use a long-ish window (default 1 trading year) so the hedge ratio is
    stable; the OU fit on the spread handles short-run mean reversion.
    """
    mean_a = log_a.rolling(window).mean()
    mean_b = log_b.rolling(window).mean()
    cov = (log_a * log_b).rolling(window).mean() - mean_a * mean_b
    var_b = log_b.rolling(window).var(ddof=0)
    beta = cov / var_b.replace(0, np.nan)
    return beta.shift(1)  # causal


def pair_spread(
    close_a: pd.Series, close_b: pd.Series, hedge_window: int = 252
) -> tuple[pd.Series, pd.Series]:
    """Return (spread, beta). spread = log(A) - beta * log(B), beta shifted.

    NaNs in either leg propagate. Caller may dropna() before fitting OU.
    """
    log_a = np.log(close_a)
    log_b = np.log(close_b)
    beta = rolling_hedge_ratio(log_a, log_b, hedge_window)
    spread = log_a - beta * log_b
    return spread, beta


def pair_pnl(
    close_a: pd.Series,
    close_b: pd.Series,
    position: pd.Series,
    beta: pd.Series,
    fees_bps_per_leg: float,
) -> tuple[pd.Series, pd.Series, int]:
    """Compute dollar-neutral pair returns and equity curve.

    ``position`` is in {-1, 0, +1} -- the desired direction of the spread.
    The pair leg sizing is:
        long spread  (pos = +1): +1 unit of A,  -beta units of B
        short spread (pos = -1): -1 unit of A,  +beta units of B
    P&L at bar t (using position established at t-1):
        ret_t = position[t-1] * (logret_A[t] - beta[t-1] * logret_B[t])

    Trading cost on each rebalance: 2 * fees_bps per leg (one buy + one
    sell across A and B). When position changes value, we pay cost on
    both legs.
    """
    logret_a = np.log(close_a).diff()
    logret_b = np.log(close_b).diff()
    pos_lag = position.shift(1).fillna(0.0)
    beta_lag = beta.shift(1)

    gross_ret = pos_lag * (logret_a - beta_lag * logret_b)

    # Costs: each time position changes, both legs trade.
    # Cost per change = fees_bps_per_leg/1e4 * (|delta_A| + |delta_B| * |beta|)
    # For simplicity, treat |beta| ~ 1 (typical for equity pairs); FX pairs
    # also have beta near 1 for spot. We'll be slightly conservative by using
    # max(|beta|, 1).
    pos_diff = position.diff().abs().fillna(position.abs())
    leg_cost = (fees_bps_per_leg / 1e4) * pos_diff * (1.0 + beta_lag.abs().clip(lower=1.0))
    ret = gross_ret - leg_cost
    ret = ret.fillna(0.0)

    equity = (1.0 + ret).cumprod() * 100_000.0  # arbitrary base
    n_trades = int((pos_diff > 0).sum())
    return equity, ret, n_trades


def position_from_signals(sig: object, n: int) -> pd.Series:
    """Convert a Signal (long_entries/exits + short_entries/exits) into a
    persistent {-1, 0, +1} position series of length n."""
    le = sig.long_entries.to_numpy()
    lx = sig.long_exits.to_numpy()
    se = sig.short_entries.to_numpy() if sig.short_entries is not None else np.zeros(n, dtype=bool)
    sx = sig.short_exits.to_numpy() if sig.short_exits is not None else np.zeros(n, dtype=bool)

    pos = np.zeros(n, dtype=np.int8)
    st = 0
    for t in range(n):
        if (st == 1 and lx[t]) or (st == -1 and sx[t]):
            st = 0
        if st == 0:
            if le[t]:
                st = 1
            elif se[t]:
                st = -1
        pos[t] = st
    return pd.Series(pos, index=range(n), dtype=float)


# --------------------------- Pair backtest --------------------------------


def backtest_pair(
    bars_a: pd.DataFrame,
    bars_b: pd.DataFrame,
    pair_name: str,
    fees_bps_per_leg: float = 5.0,
    fit_window: int = 60,
    z_entry: float = 2.0,
    z_exit: float = 0.5,
    min_halflife: float = 5.0,
    max_halflife: float = 60.0,
    max_hold: int = 20,
    hedge_window: int = 252,
) -> PairResult:
    """Run OUReversion on the spread of (A, B) and compute pair P&L."""
    # Align both legs on shared timestamps
    a = bars_a.set_index("ts")["close"]
    b = bars_b.set_index("ts")["close"]
    common = a.index.intersection(b.index)
    a = a.reindex(common).sort_index()
    b = b.reindex(common).sort_index()

    spread, beta = pair_spread(a, b, hedge_window)
    valid_idx = spread.dropna().index
    spread = spread.reindex(common)

    # Build a synthetic bars frame on the spread for the strategy to consume.
    spread_bars = pd.DataFrame(
        {
            "ts": common,
            "open": spread.values,
            "high": spread.values,
            "low": spread.values,
            "close": spread.values,
            "volume": 0.0,
        }
    ).reset_index(drop=True)

    strat = OUReversion(
        fit_window=fit_window,
        z_entry=z_entry,
        z_exit=z_exit,
        min_halflife=min_halflife,
        max_halflife=max_halflife,
        max_hold=max_hold,
        use_log=False,
    )
    sig = strat.signals(spread_bars)
    n = len(spread_bars)
    pos = position_from_signals(sig, n)
    pos.index = common  # type: ignore[assignment]

    # z-score series for reporting (re-derive)
    s = spread.astype(float).reset_index(drop=True)
    _beta_z, mu_eq, sigma_eq, _ = OUReversion.rolling_ou_fit(s, fit_window)
    z = (s - mu_eq.shift(1)) / sigma_eq.shift(1)
    z.index = common

    equity, ret, n_trades = pair_pnl(a, b, pos, beta, fees_bps_per_leg)

    # Restrict reported metrics to where the spread fit is valid (no warm-up)
    first_valid = valid_idx.min() if len(valid_idx) else common[0]
    mask = equity.index >= first_valid
    equity = equity[mask]
    ret = ret[mask]
    pos = pos[mask]
    z = z[mask]
    beta_out = beta[mask]
    spread_out = spread[mask]

    return PairResult(
        name=pair_name,
        equity=equity,
        returns=ret,
        position=pos,
        spread=spread_out,
        beta=beta_out,
        z=z,
        n_trades=n_trades,
    )


# ----------------------------- Reporting helpers --------------------------


def summarise(res: PairResult, periods_per_year: int = 252) -> dict[str, float]:
    """Standard metric panel keyed by the repo's compute_metrics."""
    m = compute_metrics(res.equity, periods_per_year=periods_per_year)
    return {
        "total_return": m.total_return,
        "cagr": m.cagr,
        "sharpe": m.sharpe,
        "sortino": m.sortino,
        "max_drawdown": m.max_drawdown,
        "calmar": m.calmar,
        "n_trades": res.n_trades,
    }


def regime_breakdown(res: PairResult, periods_per_year: int = 252) -> pd.DataFrame:
    """Per-regime Sharpe / max-DD / CAGR. Regimes are hard-coded chronological
    windows; documented in the research note."""
    regimes = [
        ("2020-2021 (COVID + bull)", "2020-01-01", "2021-12-31"),
        ("2022 (rate hikes / bear)", "2022-01-01", "2022-12-31"),
        ("2023-2025 (recovery)", "2023-01-01", "2025-12-31"),
    ]
    rows = []
    for label, s, e in regimes:
        eq = res.equity[(res.equity.index >= s) & (res.equity.index <= e)]
        if len(eq) < 30:
            rows.append(
                {
                    "regime": label,
                    "n_days": len(eq),
                    "sharpe": np.nan,
                    "cagr": np.nan,
                    "max_drawdown": np.nan,
                }
            )
            continue
        # Rebase the equity curve so the metric isn't dominated by carry-over.
        eq = eq / eq.iloc[0]
        m = compute_metrics(eq, periods_per_year=periods_per_year)
        rows.append(
            {
                "regime": label,
                "n_days": len(eq),
                "sharpe": m.sharpe,
                "cagr": m.cagr,
                "max_drawdown": m.max_drawdown,
            }
        )
    return pd.DataFrame(rows)


def walk_forward(
    bars_a: pd.DataFrame,
    bars_b: pd.DataFrame,
    pair_name: str,
    fees_bps_per_leg: float,
    n_folds: int = 3,
    periods_per_year: int = 252,
    hedge_window: int = 120,
    **strategy_kwargs: float,
) -> pd.DataFrame:
    """Chronological-fold OOS Sharpe. Since the strategy has no tunable
    parameters (we use literature defaults), this is purely a robustness
    check on whether performance is stable across non-overlapping
    chronological windows. We use a shorter ``hedge_window`` here (default
    120 vs the full backtest's 252) so each fold has enough non-warmup
    bars to actually trade."""
    a = bars_a.set_index("ts")["close"]
    b = bars_b.set_index("ts")["close"]
    common = a.index.intersection(b.index).sort_values()
    if len(common) == 0:
        return pd.DataFrame()

    bounds = np.linspace(0, len(common), n_folds + 1).astype(int)
    rows = []
    for i in range(n_folds):
        lo, hi = bounds[i], bounds[i + 1]
        idx_slice = common[lo:hi]
        if len(idx_slice) < 200:
            continue
        ba = bars_a[bars_a["ts"].isin(idx_slice)].reset_index(drop=True)
        bb = bars_b[bars_b["ts"].isin(idx_slice)].reset_index(drop=True)
        res = backtest_pair(
            ba,
            bb,
            pair_name,
            fees_bps_per_leg=fees_bps_per_leg,
            hedge_window=hedge_window,
            **strategy_kwargs,
        )
        m = compute_metrics(res.equity, periods_per_year=periods_per_year)
        rows.append(
            {
                "fold": i + 1,
                "start": idx_slice[0].date().isoformat(),
                "end": idx_slice[-1].date().isoformat(),
                "n_days": len(idx_slice),
                "sharpe": m.sharpe,
                "cagr": m.cagr,
                "max_drawdown": m.max_drawdown,
                "n_trades": res.n_trades,
            }
        )
    return pd.DataFrame(rows)


def parameter_grid(
    bars_a: pd.DataFrame,
    bars_b: pd.DataFrame,
    pair_name: str,
    fees_bps_per_leg: float,
    periods_per_year: int = 252,
) -> pd.DataFrame:
    """Sweep a small grid around the default parameters. Used purely to
    report stability -- never to pick a best-in-sample combination."""
    grid = [
        # (fit_window, z_entry, z_exit, max_hold)
        (45, 2.0, 0.5, 20),
        (60, 2.0, 0.5, 20),  # default
        (90, 2.0, 0.5, 20),
        (60, 1.5, 0.5, 20),
        (60, 2.5, 0.5, 20),
        (60, 2.0, 0.0, 20),
        (60, 2.0, 0.5, 15),
        (60, 2.0, 0.5, 30),
    ]
    rows = []
    for fw, ze, zx, mh in grid:
        res = backtest_pair(
            bars_a,
            bars_b,
            pair_name,
            fees_bps_per_leg=fees_bps_per_leg,
            fit_window=fw,
            z_entry=ze,
            z_exit=zx,
            max_hold=mh,
        )
        m = compute_metrics(res.equity, periods_per_year=periods_per_year)
        rows.append(
            {
                "fit_window": fw,
                "z_entry": ze,
                "z_exit": zx,
                "max_hold": mh,
                "sharpe": m.sharpe,
                "cagr": m.cagr,
                "max_drawdown": m.max_drawdown,
                "n_trades": res.n_trades,
            }
        )
    return pd.DataFrame(rows)


def existing_strategy_corrs(
    res: PairResult,
    bars_a: pd.DataFrame,
    bars_b: pd.DataFrame,
    fees_bps_per_leg: float,
) -> dict[str, float]:
    """Correlate OU pair daily returns vs already-shipped strategies run on
    the same pair legs. We use single-asset bb_reversion and a buy-and-hold
    spread as comparators."""
    from quant.backtest.vbt_engine import VBTEngine

    eng = VBTEngine(init_cash=100_000.0, fees_bps=fees_bps_per_leg)

    out: dict[str, float] = {}
    # BBReversion on leg A
    bb = BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10)
    r_bba = eng.run(bars_a, bb).returns
    # BBReversion on leg B
    r_bbb = eng.run(bars_b, bb).returns
    # Buy-and-hold spread proxy: long A short B, no signal
    a = bars_a.set_index("ts")["close"]
    b = bars_b.set_index("ts")["close"]
    common = a.index.intersection(b.index)
    a = a.reindex(common).sort_index()
    b = b.reindex(common).sort_index()
    _, beta = pair_spread(a, b)
    bh_pos = pd.Series(1.0, index=common)
    _, bh_ret, _ = pair_pnl(a, b, bh_pos, beta, fees_bps_per_leg)

    # Align everything to res.returns index
    for label, other in [
        ("bb_rev_legA", r_bba),
        ("bb_rev_legB", r_bbb),
        ("buyhold_spread", bh_ret),
    ]:
        # Re-anchor index for ret series from VBTEngine (it's pd.Series with ts index)
        other = (
            pd.Series(other.values, index=pd.DatetimeIndex(other.index, tz="UTC"))
            if not isinstance(other.index, pd.DatetimeIndex)
            else other
        )
        aligned = res.returns.align(other, join="inner")
        if len(aligned[0]) < 30:
            out[label] = float("nan")
            continue
        c = float(aligned[0].corr(aligned[1]))
        out[label] = c
    return out


# ----------------------------- Orchestration ------------------------------


def _slice_bars(bars: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    return slice_window(bars, start, end)


def run_all(start: str = "2019-01-01", end: str | None = None) -> dict[str, object]:
    """Execute the full validation set. Returns a dict keyed by pair name
    with sub-dicts {summary, regime, walk, grid, corr}.

    The crypto pair is run separately and reported as 'crypto-aux' so the
    accept/reject logic in the research note remains anchored on the
    traditional-market pairs."""
    # ---- load data ----
    spy = _slice_bars(fetch_equity("SPY"), start, end)
    aapl = _slice_bars(fetch_equity("AAPL"), start, end)
    msft = _slice_bars(fetch_equity("MSFT"), start, end)

    fx = fetch_fx_wide(start)
    eur_bars = _slice_bars(fx_to_bars(fx, "EUR"), start, end)
    chf_bars = _slice_bars(fx_to_bars(fx, "CHF"), start, end)
    jpy_bars = _slice_bars(fx_to_bars(fx, "JPY"), start, end)

    btc = _slice_bars(fetch_coin("btc"), start, end)
    eth = _slice_bars(fetch_coin("eth"), start, end)

    pairs: list[tuple[str, pd.DataFrame, pd.DataFrame, float, int, str]] = [
        # Traditional markets (PRIMARY)
        ("AAPL-MSFT", aapl, msft, 5.0, 252, "us_equity"),
        ("SPY-AAPL", spy, aapl, 5.0, 252, "us_equity"),
        ("EUR-CHF", eur_bars, chf_bars, 2.0, 252, "fx"),
        ("EUR-JPY", eur_bars, jpy_bars, 2.0, 252, "fx"),
        # Crypto cross-check (AUX)
        ("BTC-ETH", btc, eth, 10.0, 365, "crypto"),
    ]

    out: dict[str, object] = {}
    for name, a, b, fees, ppy, market in pairs:
        res = backtest_pair(a, b, name, fees_bps_per_leg=fees)
        summary = summarise(res, periods_per_year=ppy)
        regime = regime_breakdown(res, periods_per_year=ppy)
        walk = walk_forward(a, b, name, fees, n_folds=3, periods_per_year=ppy)
        grid = parameter_grid(a, b, name, fees, periods_per_year=ppy)
        corr = existing_strategy_corrs(res, a, b, fees)
        out[name] = {
            "market": market,
            "summary": summary,
            "regime": regime,
            "walk": walk,
            "grid": grid,
            "corr": corr,
            "result": res,
        }
    return out


def format_report(results: dict[str, object]) -> str:
    """Pretty markdown rollup so the research note can paste straight from
    the CLI output."""
    chunks: list[str] = []
    for name, payload in results.items():
        market = payload["market"]  # type: ignore[index]
        summary = payload["summary"]  # type: ignore[index]
        regime = payload["regime"]  # type: ignore[index]
        walk = payload["walk"]  # type: ignore[index]
        grid = payload["grid"]  # type: ignore[index]
        corr = payload["corr"]  # type: ignore[index]
        chunks.append(f"## {name}  ({market})")
        chunks.append("### Summary (full window)")
        chunks.append(
            "| total_ret | cagr | sharpe | sortino | max_dd | calmar | trades |\n"
            "|----------:|-----:|-------:|--------:|-------:|-------:|-------:|\n"
            f"| {summary['total_return']:.3f} | {summary['cagr']:.3f} | "
            f"{summary['sharpe']:.2f} | {summary['sortino']:.2f} | "
            f"{summary['max_drawdown']:.3f} | {summary['calmar']:.2f} | "
            f"{summary['n_trades']} |"
        )
        chunks.append("\n### Regime decomposition")
        chunks.append(regime.to_markdown(index=False, floatfmt=".3f"))
        chunks.append("\n### Walk-forward (3 chronological folds)")
        chunks.append(walk.to_markdown(index=False, floatfmt=".3f"))
        chunks.append("\n### Parameter grid")
        chunks.append(grid.to_markdown(index=False, floatfmt=".3f"))
        chunks.append("\n### Correlation vs already-shipped strategies")
        for k, v in corr.items():
            chunks.append(f"- {k}: **{v:+.3f}**")
        chunks.append("\n")
    return "\n".join(chunks)


if __name__ == "__main__":  # pragma: no cover -- research entrypoint
    res = run_all(start="2019-01-01", end="2025-12-31")
    print(format_report(res))
