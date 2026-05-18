"""Pair-aware validation harness for ``PairsZReversion``.

The strategy file (``quant.strategy.pairs_zreversion``) is pair-agnostic
by design: it consumes a spread series and emits long/short events. The
job of this script is to:

  1. Pick concrete pairs (commodity-FX twins, US equity vs gold, BTC vs
     ETH cross-check).
  2. Construct the spread with a causally-fit rolling OLS hedge ratio.
  3. Translate the strategy's long/short events into dollar-neutral
     positions on the two underlying legs (with fees).
  4. Compute Sharpe / MaxDD / CAGR through ``quant.backtest.metrics``.
  5. Walk-forward OOS, parameter-sweep, regime breakdown, correlation
     against existing repo strategies (trend-following, dual-momentum).

Everything is offline after first run — data is cached under
``research/data/`` via the ``data_loader`` module.

Primary market: FX (Australia and New Zealand are both H.10 daily mid
rates back to 1971). Secondary: EUR vs CHF (regional integration test
that crosses the 2015-Jan SNB de-peg). Cross-asset: SPY-equivalent vs
Gold (SteelCerberus has SPY adj-close + risk-free; Gold daily was
unavailable so we use BTC-vs-ETH for the cross-asset robustness check).
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

# Make ``research/`` importable as the sibling module path.
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from data_loader import fetch_coin, fetch_fx, slice_window  # noqa: E402

sys.path.insert(0, str(HERE.parent / "src"))
from quant.backtest.metrics import compute_metrics  # noqa: E402
from quant.strategy.pairs_zreversion import (  # noqa: E402
    PairsZReversion,
    rolling_spread,
)
from quant.strategy.trend_following import TrendFollowing  # noqa: E402

# ============================================================================
# Pair construction helpers
# ============================================================================


def aligned_log_prices(
    bars_y: pd.DataFrame,
    bars_x: pd.DataFrame,
    start: str,
    end: str | None = None,
) -> tuple[pd.Series, pd.Series, pd.Series, pd.Series]:
    """Inner-join two daily bars frames on date, slice, return log close +
    raw close for each leg. Indices are reset to range(0..n) so the
    strategy sees a contiguous integer index."""
    y = slice_window(bars_y[["ts", "close"]], start, end).set_index("ts")
    x = slice_window(bars_x[["ts", "close"]], start, end).set_index("ts")
    df = pd.concat([y["close"].rename("y"), x["close"].rename("x")], axis=1)
    df = df.dropna()
    df = df.reset_index(drop=True)
    py = df["y"].astype(float)
    px = df["x"].astype(float)
    return np.log(py), np.log(px), py, px


def run_pair(
    log_y: pd.Series,
    log_x: pd.Series,
    py: pd.Series,
    px: pd.Series,
    strat: PairsZReversion,
    *,
    fit_window: int = 252,
    refit_every: int = 63,
    fees_bps: float = 2.0,
    init_cash: float = 100_000.0,
) -> dict[str, object]:
    """Run PairsZReversion on a spread built from (log_y, log_x).

    Returns a dict with equity / pnl series, metrics, signals.

    Dollar mechanics
    ----------------
    On a long-spread entry: we long one *spread unit* = +$N of y and
    -beta*$N of x. The dollar size N is chosen so the long leg equals
    ``init_cash`` — i.e. we run at 1x gross-of-long exposure. The short
    leg is then beta*N dollars short of x. Daily PnL is the dollar
    change of each leg. Fees are charged on each leg's *traded* notional
    at every position change.

    This is the canonical pairs PnL accounting (see Avellaneda-Lee
    Eq. 12). It is "dollar neutral" in the sense that, at entry, the
    long-leg dollar value equals the short-leg dollar value (after
    multiplying x by beta).
    """
    n = len(log_y)
    if n != len(log_x):
        raise ValueError("log_y and log_x must have the same length")

    # ---- Build the spread (log-space β). Rolling-OLS refit, no look-ahead.
    spread, beta = rolling_spread(log_y, log_x, fit_window=fit_window, refit_every=refit_every)

    # ---- Get strategy events on the spread series.
    bars = pd.DataFrame(
        {
            "ts": pd.RangeIndex(n),
            "open": spread.to_numpy(),
            "high": spread.to_numpy(),
            "low": spread.to_numpy(),
            "close": spread.to_numpy(),
            "volume": 0.0,
        }
    )
    sig = strat.signals(bars)

    # ---- Tri-state position from the four event series.
    # State = +1 long spread (long y, short β*x), -1 short spread, 0 flat.
    state = np.zeros(n, dtype=int)
    cur = 0
    long_e = sig.long_entries.to_numpy()
    long_x_ev = sig.long_exits.to_numpy()
    short_e = (
        sig.short_entries.to_numpy() if sig.short_entries is not None else np.zeros(n, dtype=bool)
    )
    short_x_ev = (
        sig.short_exits.to_numpy() if sig.short_exits is not None else np.zeros(n, dtype=bool)
    )
    for t in range(n):
        if cur == 0:
            if long_e[t]:
                cur = 1
            elif short_e[t]:
                cur = -1
        elif cur == 1:
            if long_x_ev[t]:
                cur = 0
        else:  # cur == -1
            if short_x_ev[t]:
                cur = 0
        state[t] = cur

    # ---- Execution causality: positions taken at end of bar t apply to
    # PnL from bar t -> bar t+1. We shift state by 1 to align with the
    # next-bar return.
    state_s = pd.Series(state, dtype=float)
    state_exec = state_s.shift(1, fill_value=0.0).to_numpy()

    # ---- Dollar PnL.
    # Spread-unit size: $N_y = init_cash on the y leg; the x leg is
    # beta_t * N_y dollars (sized at entry-time beta, held constant
    # through the trade — matches a real desk that doesn't re-hedge
    # intra-trade unless beta drifts materially).
    notional = float(init_cash)
    py_arr = py.to_numpy()
    px_arr = px.to_numpy()
    beta_arr = beta.to_numpy()

    # Position state change → which beta to use for the *trade* notionals.
    # Between trades, the position carries the entry-time beta; at every
    # state change we re-baseline. This is the conservative model.
    pos_beta = np.zeros(n)
    last_entry_beta = 0.0
    last_state = 0
    for t in range(n):
        if state[t] != last_state and state[t] != 0:
            # Just entered a new direction → fix β.
            last_entry_beta = float(beta_arr[t]) if np.isfinite(beta_arr[t]) else 0.0
        if state[t] == 0:
            last_entry_beta = 0.0
        pos_beta[t] = last_entry_beta
        last_state = state[t]
    pos_beta_exec = pd.Series(pos_beta).shift(1, fill_value=0.0).to_numpy()

    # Daily PnL ($): position_y * (py[t]/py[t-1] - 1) * N
    #              + position_x * (px[t]/px[t-1] - 1) * beta * N
    # where position_y = state_exec (±1) on the y leg and the x leg sign
    # is the opposite (long spread = long y, short x).
    py_ret = np.r_[0.0, py_arr[1:] / py_arr[:-1] - 1.0]
    px_ret = np.r_[0.0, px_arr[1:] / px_arr[:-1] - 1.0]
    pnl_y = state_exec * py_ret * notional
    pnl_x = -state_exec * px_ret * pos_beta_exec * notional

    # ---- Transaction costs.
    # On every state change we trade (close prior position + open new). The
    # notional traded is |dstate| * notional on the y leg and
    # |d(state * beta)| * notional on the x leg. We accept the
    # conservatism that an exit + immediate re-entry to the opposite side
    # costs 2x (the strategy forbids direct flips, so this is bounded).
    dstate = np.r_[0.0, np.diff(state_exec)]
    dstate_x = np.r_[0.0, np.diff(state_exec * pos_beta_exec)]
    fee = fees_bps / 10_000.0
    cost_y = np.abs(dstate) * notional * fee
    cost_x = np.abs(dstate_x) * notional * fee
    daily_pnl = pnl_y + pnl_x - cost_y - cost_x

    equity = init_cash + np.cumsum(daily_pnl)
    eq = pd.Series(equity, index=log_y.index, dtype=float)
    metrics = compute_metrics(eq, periods_per_year=252)

    n_trades = int((np.abs(dstate) > 1e-9).sum() // 2)  # entry+exit = 1 trade
    avg_beta = float(np.nanmean(beta_arr))
    pct_in_market = float(np.abs(state_exec).sum()) / n
    summary = {
        "sharpe": metrics.sharpe,
        "sortino": metrics.sortino,
        "max_drawdown": metrics.max_drawdown,
        "cagr": metrics.cagr,
        "total_return": metrics.total_return,
        "calmar": metrics.calmar,
        "n_trades": n_trades,
        "avg_beta": avg_beta,
        "pct_in_market": pct_in_market,
    }
    return {
        "equity": eq,
        "daily_pnl": pd.Series(daily_pnl, index=log_y.index, dtype=float),
        "state": pd.Series(state, index=log_y.index, dtype=int),
        "spread": spread,
        "beta": beta,
        "metrics": summary,
    }


# ============================================================================
# OOS / walk-forward / regime utilities
# ============================================================================


def train_test_split_70_30(
    log_y: pd.Series, log_x: pd.Series, py: pd.Series, px: pd.Series
) -> tuple[tuple, tuple]:
    """Single train/test split: first 70% train, last 30% test."""
    n = len(log_y)
    cut = int(n * 0.7)
    train = (
        log_y.iloc[:cut].reset_index(drop=True),
        log_x.iloc[:cut].reset_index(drop=True),
        py.iloc[:cut].reset_index(drop=True),
        px.iloc[:cut].reset_index(drop=True),
    )
    test = (
        log_y.iloc[cut:].reset_index(drop=True),
        log_x.iloc[cut:].reset_index(drop=True),
        py.iloc[cut:].reset_index(drop=True),
        px.iloc[cut:].reset_index(drop=True),
    )
    return train, test


def expanding_walk_forward(
    log_y: pd.Series,
    log_x: pd.Series,
    py: pd.Series,
    px: pd.Series,
    *,
    n_folds: int = 5,
    min_train: int = 500,
    strat: PairsZReversion,
    fees_bps: float = 2.0,
) -> pd.DataFrame:
    """5-fold expanding walk-forward. Each fold uses bars [0:train_end] for
    the spread fit and [train_end:test_end] as the OOS evaluation slice.

    No parameter tuning happens here — we deliberately reuse the same
    fixed strategy parameters across folds. The test is whether the
    *strategy*, not a tuner, is robust across regimes.
    """
    n = len(log_y)
    if min_train >= n:
        raise ValueError("min_train larger than series length")
    fold_end = np.linspace(min_train, n, n_folds + 1).astype(int)[1:]
    fold_start = np.r_[min_train, fold_end[:-1]]
    rows: list[dict[str, object]] = []
    for i, (s, e) in enumerate(zip(fold_start, fold_end, strict=True)):
        if e - s < 50:
            continue
        # Use ALL data up to e for the rolling spread fit (refits inside
        # rolling_spread are causal already); evaluate metrics on the
        # slice [s:e] only.
        full_y = log_y.iloc[:e].reset_index(drop=True)
        full_x = log_x.iloc[:e].reset_index(drop=True)
        full_py = py.iloc[:e].reset_index(drop=True)
        full_px = px.iloc[:e].reset_index(drop=True)
        res = run_pair(full_y, full_x, full_py, full_px, strat, fees_bps=fees_bps)
        eq_oos = res["equity"].iloc[s:e]  # type: ignore[index]
        m = compute_metrics(eq_oos, periods_per_year=252)
        rows.append(
            {
                "fold": i + 1,
                "start_idx": s,
                "end_idx": e,
                "sharpe": m.sharpe,
                "max_dd": m.max_drawdown,
                "cagr": m.cagr,
            }
        )
    return pd.DataFrame(rows)


def regime_breakdown(equity: pd.Series, daily_pnl: pd.Series, ts_index: pd.Series) -> pd.DataFrame:
    """Per-calendar-year regime decomposition."""
    df = pd.DataFrame(
        {
            "ts": ts_index.to_numpy(),
            "equity": equity.to_numpy(),
            "pnl": daily_pnl.to_numpy(),
        }
    )
    df["year"] = pd.to_datetime(df["ts"]).dt.year
    out = []
    for yr, g in df.groupby("year"):
        eq = g["equity"]
        if len(eq) < 5:
            continue
        ret = g["pnl"] / eq.shift(1).replace(0, np.nan)
        ret = ret.dropna()
        sh = float(ret.mean() / ret.std() * np.sqrt(252)) if ret.std() > 0 else 0.0
        peak = eq.cummax()
        dd = float(((eq / peak) - 1.0).min())
        tot = float(eq.iloc[-1] / eq.iloc[0] - 1.0)
        out.append({"year": int(yr), "sharpe": sh, "tot_ret": tot, "max_dd": dd})
    return pd.DataFrame(out)


# ============================================================================
# Existing-strategy correlation utility
# ============================================================================


def trend_following_equity_on_close(
    close: pd.Series, init_cash: float = 100_000.0, fees_bps: float = 2.0
) -> pd.Series:
    """Run TrendFollowing (single asset) on a close-only series. We feed
    a 1-col DataFrame to the existing PortfolioStrategy; the engine here is
    a barebones reproduction (we don't need vectorbt for a single-asset
    long/flat equity curve)."""
    cl = close.dropna().reset_index(drop=True)
    df = pd.DataFrame({"ASSET": cl})
    w = TrendFollowing().target_weights(df)  # shape (n, 1)
    w_exec = w.shift(1).fillna(0.0)["ASSET"].to_numpy()
    ret = cl.pct_change().fillna(0.0).to_numpy()
    fee = fees_bps / 10_000.0
    pnl = w_exec * ret * init_cash
    turnover = np.abs(np.diff(w_exec, prepend=0.0)) * init_cash * fee
    eq = init_cash + np.cumsum(pnl - turnover)
    return pd.Series(eq, dtype=float)


def buy_and_hold_equity_simple(close: pd.Series, init_cash: float = 100_000.0) -> pd.Series:
    cl = close.dropna().reset_index(drop=True)
    eq = init_cash * (cl / cl.iloc[0])
    return eq.astype(float)


# ============================================================================
# Main entry point
# ============================================================================


def fmt_metrics(m: dict[str, object]) -> str:
    return (
        f"Sharpe={float(m['sharpe']):+.2f}  "
        f"MaxDD={float(m['max_drawdown']) * 100:+.1f}%  "
        f"CAGR={float(m['cagr']) * 100:+.1f}%  "
        f"Trades={int(m['n_trades']):4d}  "
        f"InMkt={float(m['pct_in_market']) * 100:.0f}%"
    )


def _print_pair_summary(
    pair_name: str,
    bars_y: pd.DataFrame,
    bars_x: pd.DataFrame,
    start: str,
    strat: PairsZReversion,
    fees_bps: float,
    do_walkforward: bool = False,
    do_grid: bool = False,
    do_regime: bool = False,
    do_corr: bool = False,
) -> None:
    log_y, log_x, py, px = aligned_log_prices(bars_y, bars_x, start=start)
    print(f"\n[{pair_name}]  bars={len(log_y)}  fees_bps={fees_bps}")
    res = run_pair(log_y, log_x, py, px, strat, fees_bps=fees_bps)
    print(f"  Full-sample : {fmt_metrics(res['metrics'])}")
    train, test = train_test_split_70_30(log_y, log_x, py, px)
    res_train = run_pair(*train, strat, fees_bps=fees_bps)
    res_test = run_pair(*test, strat, fees_bps=fees_bps)
    print(f"  Train (70%) : {fmt_metrics(res_train['metrics'])}")
    print(f"  OOS   (30%) : {fmt_metrics(res_test['metrics'])}")

    if do_walkforward:
        wf = expanding_walk_forward(
            log_y,
            log_x,
            py,
            px,
            strat=strat,
            fees_bps=fees_bps,
            n_folds=5,
            min_train=1000,
        )
        print("  5-fold walk-forward (no parameter tuning):")
        print(wf.to_string(index=False))

    if do_grid:
        print("  Parameter grid (OOS Sharpe on the 30% test slice):")
        rows: list[dict[str, object]] = []
        for zw in (30, 45, 60, 90, 120):
            for ez in (1.5, 2.0, 2.5):
                for xz in (0.0, 0.5):
                    if xz >= ez:
                        continue
                    s = PairsZReversion(z_window=zw, entry_z=ez, exit_z=xz, max_hold=40)
                    r_oos = run_pair(*test, s, fees_bps=fees_bps)
                    rows.append(
                        {
                            "z_w": zw,
                            "ent": ez,
                            "ext": xz,
                            "oos_sharpe": float(r_oos["metrics"]["sharpe"]),
                        }
                    )
        g = pd.DataFrame(rows)
        pivot = g.pivot_table(index=["z_w", "ext"], columns="ent", values="oos_sharpe").round(2)
        print(pivot.to_string())

    if do_regime or do_corr:
        ts_anchor = pd.merge(
            bars_y[["ts", "close"]].rename(columns={"close": "y"}),
            bars_x[["ts", "close"]].rename(columns={"close": "x"}),
            on="ts",
            how="inner",
        )
        ts_anchor = ts_anchor[ts_anchor["ts"] >= pd.Timestamp(start, tz="UTC")]
        ts_anchor = ts_anchor.reset_index(drop=True)

        if do_regime:
            print("  Per-year regime breakdown:")
            reg = regime_breakdown(res["equity"], res["daily_pnl"], ts_anchor["ts"])
            print(reg.to_string(index=False))

        if do_corr:
            print("  Correlation vs existing strategies (daily returns, full sample):")
            from quant.backtest.vbt_engine import VBTEngine
            from quant.strategy.bb_reversion import BBReversion

            def bb_eq(close: pd.Series, fees_bps: float = 2.0) -> pd.Series:
                n = len(close)
                bars = pd.DataFrame(
                    {
                        "ts": pd.RangeIndex(n),
                        "open": close.values,
                        "high": close.values,
                        "low": close.values,
                        "close": close.values,
                        "volume": 0.0,
                    }
                )
                s = BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10)
                r = VBTEngine(init_cash=100_000.0, fees_bps=fees_bps).run(bars, s)
                return pd.Series(r.equity.to_numpy(), dtype=float)

            ret_pairs = pd.Series(res["daily_pnl"].to_numpy()) / 100_000.0
            eq_tf_y = trend_following_equity_on_close(py)
            eq_tf_x = trend_following_equity_on_close(px)
            eq_bb_y = bb_eq(py)
            eq_bb_x = bb_eq(px)
            eq_bh_y = buy_and_hold_equity_simple(py)
            eq_bh_x = buy_and_hold_equity_simple(px)
            n_min = min(len(ret_pairs), len(eq_tf_y), len(eq_bb_y), len(eq_bh_y))
            corr = (
                pd.DataFrame(
                    {
                        "PairsZRev": ret_pairs.iloc[:n_min].fillna(0.0).to_numpy(),
                        "TrendFollow_y": eq_tf_y.iloc[:n_min].pct_change().fillna(0.0).to_numpy(),
                        "TrendFollow_x": eq_tf_x.iloc[:n_min].pct_change().fillna(0.0).to_numpy(),
                        "BBReversion_y": eq_bb_y.iloc[:n_min].pct_change().fillna(0.0).to_numpy(),
                        "BBReversion_x": eq_bb_x.iloc[:n_min].pct_change().fillna(0.0).to_numpy(),
                        "BuyHold_y": eq_bh_y.iloc[:n_min].pct_change().fillna(0.0).to_numpy(),
                        "BuyHold_x": eq_bh_x.iloc[:n_min].pct_change().fillna(0.0).to_numpy(),
                    }
                )
                .corr()
                .round(3)
            )
            print(corr.to_string())
            avg_abs = abs(corr.iloc[0, 1:]).mean()
            print(f"  Average |corr(PairsZRev, others)| = {avg_abs:.3f}")


def main() -> None:
    print("=" * 80)
    print("PairsZReversion validation — primary anchor: EUR/GBP (FX)")
    print("Secondary: CHF/GBP, EUR/CHF. Crypto cross-check at the end.")
    print("=" * 80)

    eur = fetch_fx("Euro")
    gbp = fetch_fx("United Kingdom")
    chf = fetch_fx("Switzerland")
    strat = PairsZReversion(z_window=60, entry_z=2.0, exit_z=0.5, max_hold=40)

    # Headline pair: full diagnostics.
    _print_pair_summary(
        "EUR/GBP",
        eur,
        gbp,
        start="2005-01-01",
        strat=strat,
        fees_bps=2.0,
        do_walkforward=True,
        do_grid=True,
        do_regime=True,
        do_corr=True,
    )

    # Secondary pairs: lighter reporting.
    _print_pair_summary("CHF/GBP", chf, gbp, start="2005-01-01", strat=strat, fees_bps=2.0)
    _print_pair_summary("EUR/CHF", eur, chf, start="2005-01-01", strat=strat, fees_bps=2.0)

    # Crypto cross-check (NOT acceptance evidence — see brief).
    print("\n[CRYPTO appendix — not for acceptance, robustness only]")
    btc = fetch_coin("BTC")
    eth = fetch_coin("ETH")
    _print_pair_summary(
        "BTC/ETH",
        btc,
        eth,
        start="2018-01-01",
        strat=strat,
        fees_bps=10.0,
    )


if __name__ == "__main__":
    main()
