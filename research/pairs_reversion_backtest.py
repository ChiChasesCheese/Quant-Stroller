"""Validation harness for PairsReversion on cointegrated FX pairs.

Acceptance criteria (at least one must hold on traditional-market pairs):
  1. OOS Sharpe >= 1.0, MaxDD <= 30%, params stable.
  2. |corr| with existing strategies < 0.4 (diversification).
  3. Strong regime sub-period story with clean economic explanation.

Primary pair: AUD/USD vs NZD/USD. Both are commodity-block / risk-on FX,
share macro drivers, deeply cointegrated through 30+ years of data
(Caldeira-Moura 2013).

Secondary pair: EUR/USD vs CHF/USD. Both Eurozone-area; CHF is the
classic safe-haven counterpart to EUR. SNB intervention overlays add
discontinuities (2011 floor, 2015 floor removal) which is a useful
stress-test for the strategy's robustness.

Tertiary pair: NOK/USD vs SEK/USD (Scandinavian block, NOK oil-driven).

Usage::

    uv run python research/pairs_reversion_backtest.py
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

from data_loader import fetch_fx_panel, slice_panel

from quant.alpha.pairs import build_spread_bars
from quant.backtest.metrics import compute_metrics
from quant.strategy.base import Signal, Strategy
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.pairs_reversion import PairsReversion
from quant.strategy.sma_crossover import SmaCrossover

# ---------------------------------------------------------------------------
# Long-short single-asset engine. Walk-once O(n) over close-to-close returns.
# Position state from Signal: -1 short, 0 flat, +1 long. Causal execution:
# decision at bar t executes at bar t+1.
# ---------------------------------------------------------------------------


@dataclass
class LSOut:
    equity: pd.Series
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float
    sortino: float


def long_short_equity(
    bars: pd.DataFrame,
    sig: Signal,
    fees_bps: float,
    init_cash: float = 100_000.0,
) -> pd.Series:
    """Long-short PnL on a spread-bars frame using a Signal with all four
    fields populated. State is mutually exclusive (+1 / 0 / -1).

    If the bars frame carries ``close_a``, ``close_b`` and ``beta`` columns
    (the cointegration-pair case), PnL per bar is

        r_pair[t] = r_a[t] - beta_used[t-1] * r_b[t]

    paying ``2 * fees_bps`` per opening or closing (one leg each side).
    Otherwise we fall back to ``pct_change(close)`` on the single series —
    useful for unit tests against synthetic spreads.
    """
    n = len(bars)
    le = sig.long_entries.reset_index(drop=True).astype(bool).to_numpy()
    lx = sig.long_exits.reset_index(drop=True).astype(bool).to_numpy()
    se = (
        sig.short_entries.reset_index(drop=True).astype(bool).to_numpy()
        if sig.short_entries is not None
        else np.zeros(n, dtype=bool)
    )
    sx = (
        sig.short_exits.reset_index(drop=True).astype(bool).to_numpy()
        if sig.short_exits is not None
        else np.zeros(n, dtype=bool)
    )

    state = np.zeros(n, dtype=float)
    cur = 0.0
    for t in range(n):
        if le[t] and cur == 0.0:
            cur = 1.0
        elif se[t] and cur == 0.0:
            cur = -1.0
        elif (lx[t] and cur == 1.0) or (sx[t] and cur == -1.0):
            cur = 0.0
        state[t] = cur

    # Causal execution shift.
    weight = np.empty(n, dtype=float)
    weight[0] = 0.0
    weight[1:] = state[:-1]

    if "close_a" in bars.columns and "close_b" in bars.columns:
        a = bars["close_a"].astype(float).reset_index(drop=True)
        b = bars["close_b"].astype(float).reset_index(drop=True)
        beta_arr = bars["beta"].astype(float).reset_index(drop=True).to_numpy()
        ra = a.pct_change().fillna(0.0).to_numpy()
        rb = b.pct_change().fillna(0.0).to_numpy()
        # Pair return: long A, short beta*B. NaN beta (pre-warmup) → 0.
        beta_safe = np.nan_to_num(beta_arr, nan=0.0)
        r_pair = ra - beta_safe * rb
        pnl = weight * r_pair
        # Two legs → double the per-trade fee on each state change.
        fee = 2.0 * fees_bps / 1e4
    else:
        close = bars["close"].astype(float).reset_index(drop=True)
        rets = close.pct_change().fillna(0.0).to_numpy()
        pnl = weight * rets
        fee = fees_bps / 1e4

    turnover = np.zeros(n)
    turnover[0] = abs(weight[0])
    turnover[1:] = np.abs(np.diff(weight))
    cost = turnover * fee
    net = pnl - cost
    eq = init_cash * np.cumprod(1.0 + net)
    return pd.Series(eq, index=bars["ts"].reset_index(drop=True))


def run_ls(
    bars: pd.DataFrame,
    strat: Strategy,
    fees_bps: float,
    ppy: int,
) -> LSOut:
    sig = strat.signals(bars)
    eq = long_short_equity(bars, sig, fees_bps=fees_bps)
    m = compute_metrics(eq, periods_per_year=ppy)
    return LSOut(
        equity=eq,
        sharpe=m.sharpe,
        cagr=m.cagr,
        max_dd=m.max_drawdown,
        total_return=m.total_return,
        sortino=m.sortino,
    )


# ---------------------------------------------------------------------------
# Walk-forward
# ---------------------------------------------------------------------------


def walk_forward_oos(
    bars: pd.DataFrame,
    make_strat: Callable[[], Strategy],
    train_frac: float,
    fees_bps: float,
    ppy: int,
) -> tuple[LSOut, LSOut]:
    cut = int(len(bars) * train_frac)
    train = bars.iloc[:cut].reset_index(drop=True)
    test = bars.iloc[cut:].reset_index(drop=True)
    return (
        run_ls(train, make_strat(), fees_bps, ppy),
        run_ls(test, make_strat(), fees_bps, ppy),
    )


def expanding_walk_forward(
    bars: pd.DataFrame,
    make_strat: Callable[[], Strategy],
    fees_bps: float,
    ppy: int,
    n_folds: int = 5,
    min_train: int = 365,
) -> pd.DataFrame:
    n = len(bars)
    if n < min_train + n_folds * 30:
        raise ValueError(f"need at least {min_train + n_folds * 30} bars")
    edges = np.linspace(min_train, n, n_folds + 1).astype(int)
    rows = []
    for i in range(n_folds):
        a, b = edges[i], edges[i + 1]
        sub = bars.iloc[a:b].reset_index(drop=True)
        if len(sub) < 30:
            continue
        r = run_ls(sub, make_strat(), fees_bps, ppy)
        rows.append(
            {
                "fold": i + 1,
                "start": str(sub.ts.iloc[0].date()),
                "end": str(sub.ts.iloc[-1].date()),
                "n": len(sub),
                "sharpe": r.sharpe,
                "cagr": r.cagr,
                "max_dd": r.max_dd,
            }
        )
    return pd.DataFrame(rows).set_index("fold")


# ---------------------------------------------------------------------------
# Parameter grid
# ---------------------------------------------------------------------------


def param_grid_sharpe(bars: pd.DataFrame, fees_bps: float, ppy: int) -> pd.DataFrame:
    z_grid = [30, 60, 90]
    entry_grid = [1.5, 2.0, 2.5]
    out = []
    for zw in z_grid:
        row: dict[str, float] = {"z_window": float(zw)}
        for ez in entry_grid:
            strat = PairsReversion(z_window=zw, entry_z=ez, exit_z=0.5, max_hold=40)
            r = run_ls(bars, strat, fees_bps, ppy)
            row[f"e_{ez}"] = r.sharpe
        out.append(row)
    return pd.DataFrame(out).set_index("z_window")


# ---------------------------------------------------------------------------
# Regimes
# ---------------------------------------------------------------------------

REGIMES = {
    "2010-13 EZ crisis & QE2-3": ("2010-01-01", "2013-12-31"),
    "2014-15 USD surge (taper)": ("2014-01-01", "2015-12-31"),
    "2016-19 Trump trade / NIRP": ("2016-01-01", "2019-12-31"),
    "2020 COVID & rebound": ("2020-01-01", "2020-12-31"),
    "2021 reflation": ("2021-01-01", "2021-12-31"),
    "2022 hiking cycle": ("2022-01-01", "2022-12-31"),
    "2023 disinflation": ("2023-01-01", "2023-12-31"),
    "2024 plateau": ("2024-01-01", "2024-12-31"),
    "2025 cuts/repricing": ("2025-01-01", "2025-12-31"),
    "2026 YTD": ("2026-01-01", "2026-12-31"),
}


def regime_breakdown(eq: pd.Series, ppy: int) -> pd.DataFrame:
    eq = eq.dropna()
    if not isinstance(eq.index, pd.DatetimeIndex):
        eq = eq.copy()
        eq.index = pd.to_datetime(eq.index, utc=True)
    rows = []
    for name, (s, e) in REGIMES.items():
        ss = pd.Timestamp(s, tz="UTC")
        ee = pd.Timestamp(e, tz="UTC")
        sub = eq[(eq.index >= ss) & (eq.index <= ee)]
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
# Correlation against existing strategies. The baseline strategies are
# single-asset; we run them on leg-A (the numerator currency) since that
# is the strongest comparison — pair trading should be uncorrelated with
# any directional bet on the leg-A currency.
# ---------------------------------------------------------------------------


def returns_corr_matrix(curves: dict[str, pd.Series]) -> pd.DataFrame:
    rets = pd.DataFrame({k: v.pct_change() for k, v in curves.items()})
    return rets.corr()


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------


def header(t: str) -> None:
    print(f"\n{'=' * 78}\n{t}\n{'=' * 78}")


def evaluate_pair(
    label: str,
    a_name: str,
    b_name: str,
    fx_panel: pd.DataFrame,
    *,
    start: str = "2005-01-01",
    end: str = "2026-05-08",
    fees_bps: float = 2.0,
    ppy: int = 252,
    beta_window: int = 252,
) -> dict[str, object]:
    print(
        f"\n[{label}: long {a_name} / short {b_name}]  "
        f"window={start} -> {end}  fees={fees_bps}bps  ppy={ppy}  beta_w={beta_window}"
    )

    panel = slice_panel(fx_panel, start, end)[[a_name, b_name]].dropna(how="any")
    a = panel[a_name]
    b = panel[b_name]
    bars = build_spread_bars(a, b, beta_window=beta_window).dropna(subset=["close"])
    bars = bars.reset_index(drop=True)
    print(
        f"  spread bars: {len(bars)}, "
        f"avg beta = {bars['beta'].mean():.3f}, "
        f"std beta = {bars['beta'].std():.3f}"
    )

    base = PairsReversion(z_window=60, entry_z=2.0, exit_z=0.5, max_hold=40)
    full = run_ls(bars, base, fees_bps, ppy)
    print(
        f"  full sample {base.name}:  "
        f"Sharpe={full.sharpe:5.2f}  CAGR={full.cagr:6.2%}  "
        f"MaxDD={full.max_dd:6.2%}  TotRet={full.total_return:6.2%}"
    )

    train, test = walk_forward_oos(
        bars,
        lambda: PairsReversion(z_window=60, entry_z=2.0, exit_z=0.5, max_hold=40),
        train_frac=0.7,
        fees_bps=fees_bps,
        ppy=ppy,
    )
    print(
        f"  walk-forward 70/30:  IS Sharpe={train.sharpe:5.2f}, "
        f"OOS Sharpe={test.sharpe:5.2f},  "
        f"OOS CAGR={test.cagr:6.2%}, OOS MaxDD={test.max_dd:6.2%}"
    )

    folds = expanding_walk_forward(
        bars,
        lambda: PairsReversion(z_window=60, entry_z=2.0, exit_z=0.5, max_hold=40),
        fees_bps=fees_bps,
        ppy=ppy,
        n_folds=5,
        min_train=500,
    )
    pos = int((folds["sharpe"] > 0).sum())
    print(
        f"  expanding walk-forward {len(folds)} folds — "
        f"{pos}/{len(folds)} positive, "
        f"mean Sharpe={folds['sharpe'].mean():+.2f}, "
        f"median={folds['sharpe'].median():+.2f}"
    )
    print(folds.round(3).to_string())

    grid = param_grid_sharpe(bars, fees_bps, ppy)
    g_min, g_max = grid.values.min(), grid.values.max()
    g_mean = grid.values.mean()
    spread_pct = (g_max - g_min) / abs(g_mean) * 100 if g_mean != 0 else float("inf")
    print(
        f"  param-grid Sharpe (3x3):  min={g_min:5.2f}  mean={g_mean:5.2f}  "
        f"max={g_max:5.2f}  spread={spread_pct:5.0f}% of mean"
    )
    print(grid.round(2).to_string())

    regimes = regime_breakdown(full.equity, ppy)
    print("  regime breakdown (full sample):")
    print(regimes.round(3).to_string())

    # ---- Baseline strats on the leg-A currency, single-asset --------------
    a_bars = pd.DataFrame(
        {
            "ts": a.index,
            "open": a.values,
            "high": a.values,
            "low": a.values,
            "close": a.values,
            "volume": 0.0,
        }
    ).reset_index(drop=True)
    sma_res = run_ls(a_bars, SmaCrossover(fast=20, slow=50), fees_bps, ppy)
    bb_res = run_ls(a_bars, BBReversion(bb_window=20, trend_window=200, max_hold=10), fees_bps, ppy)
    # Buy-and-hold of the leg-A currency
    bh = pd.Series(a.values, index=a.index)
    bh_eq = bh / bh.iloc[0] * 100_000.0

    corr = returns_corr_matrix(
        {
            "PairsReversion": full.equity,
            "SmaCrossover": sma_res.equity,
            "BBReversion": bb_res.equity,
            "BuyHoldA": bh_eq,
        }
    )
    print("  daily-return correlation:")
    print(corr.round(3).to_string())
    bh_metrics = compute_metrics(bh_eq, periods_per_year=ppy)
    print(
        f"  baselines on leg A:  SMA Sharpe={sma_res.sharpe:+.2f}, "
        f"BBReversion Sharpe={bb_res.sharpe:+.2f}, "
        f"BuyHold Sharpe={bh_metrics.sharpe:+.2f}"
    )

    return {
        "label": label,
        "full": full,
        "train": train,
        "test": test,
        "folds": folds,
        "grid": grid,
        "regimes": regimes,
        "corr": corr,
    }


def main() -> None:
    fx = fetch_fx_panel()
    fx.index = pd.to_datetime(fx.index, utc=True)

    # ------------------- Primary: AUD vs NZD (commodity block) ----------------
    header("AUD vs NZD  —  primary, commodity-currency block")
    aud_nzd = evaluate_pair("AUD-NZD", "Australia", "New Zealand", fx, start="2000-01-01")

    # ------------------- Secondary: EUR vs CHF (Eurozone block) ---------------
    # Note: EUR only starts from 1999; CHF has continuous data since 1971.
    # 2011-2015 had an SNB-imposed 1.20 floor for EURCHF, removed Jan 15 2015.
    # The floor period mechanically caps spread variance; the removal is a
    # genuine cointegration breakdown stress-test.
    header("EUR vs CHF  —  secondary, Eurozone block (SNB regime stress-test)")
    eur_chf = evaluate_pair("EUR-CHF", "Euro", "Switzerland", fx, start="2003-01-01")

    # ------------------- Tertiary: NOK vs SEK (Scandinavian block) ------------
    header("NOK vs SEK  —  tertiary, Scandinavian block")
    nok_sek = evaluate_pair("NOK-SEK", "Norway", "Sweden", fx, start="2000-01-01")

    # ------------------- Crypto cross-check: BTC vs ETH -----------------------
    # Crypto is reported as supplementary evidence only — acceptance is
    # decided by the FX numbers above. BTC/ETH are positively correlated
    # but cointegration is weaker than for G10 FX (ETH was launched 2015,
    # alt-cycle creates regime breaks). We expect modest performance and
    # use this as a robustness check on the strategy's generalization.
    try:
        from data_loader import fetch_coin

        btc = fetch_coin("btc").set_index("ts")["close"].rename("BTC")
        eth = fetch_coin("eth").set_index("ts")["close"].rename("ETH")
        crypto_panel = pd.concat([btc, eth], axis=1).dropna(how="any")
        crypto_panel.index = pd.to_datetime(crypto_panel.index, utc=True)
        # Slice to where both have data (ETH starts Aug 2015).
        header("CROSS-CHECK: BTC vs ETH  —  not part of acceptance")
        btc_eth_bars = (
            build_spread_bars(crypto_panel["BTC"], crypto_panel["ETH"], beta_window=180)
            .dropna(subset=["close"])
            .reset_index(drop=True)
        )
        bb = run_ls(
            btc_eth_bars,
            PairsReversion(z_window=60, entry_z=2.0, exit_z=0.5, max_hold=40),
            fees_bps=10.0,
            ppy=365,
        )
        print(
            f"  full sample on BTC/ETH (2015-2026, 10bps, 365ppy):  "
            f"Sharpe={bb.sharpe:+.2f}  CAGR={bb.cagr:+.2%}  "
            f"MaxDD={bb.max_dd:+.2%}  TotRet={bb.total_return:+.2%}"
        )
    except Exception as exc:
        print(f"crypto cross-check skipped: {exc}")

    # ---- Acceptance summary ----
    header("ACCEPTANCE CRITERIA SUMMARY (TRADITIONAL MARKETS ONLY)")
    for r in (aud_nzd, eur_chf, nok_sek):
        avg_corr = (
            r["corr"]  # type: ignore[index]
            .loc["PairsReversion", ["SmaCrossover", "BBReversion", "BuyHoldA"]]
            .abs()
            .mean()
        )
        oos_sharpe = r["test"].sharpe  # type: ignore[attr-defined]
        oos_dd = r["test"].max_dd  # type: ignore[attr-defined]
        print(
            f"  {r['label']:10s}: OOS Sharpe={oos_sharpe:+.2f}  "
            f"OOS MaxDD={oos_dd:+.2%}  |corr| avg={avg_corr:.2f}"
        )


if __name__ == "__main__":
    main()
