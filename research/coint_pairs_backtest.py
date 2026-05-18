"""Validation harness for CointegrationPairs: walk-forward OOS, parameter
stability, regime breakdown, and correlation against the existing
strategies on ``main``.

Acceptance criteria reminder (at least one must hold, on traditional-
market instruments):
  1. OOS Sharpe >= 1.0, MaxDD <= 30%, parameter stability.
  2. Equity-curve correlation with existing strategies < 0.4.
  3. Strong regime sub-period performance with clean economic story.

Usage:

    uv run python research/coint_pairs_backtest.py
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

from data_loader import fetch_coin, slice_window
from fx_loader import align_pair, fetch_fx

from quant.backtest.metrics import compute_metrics
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.coint_pairs import CointegrationPairs
from quant.strategy.sma_crossover import SmaCrossover

# ---------------------------------------------------------------------------
# Dollar-neutral pair backtester. The existing PortfolioEngine assumes
# long-only weights; pairs trading needs signed weights so we write a
# focused engine inline.
#
# PnL model:
#   - At each bar t we hold target weights w_A[t], w_B[t] (signed).
#   - Causal execution: weights at t reflect info through t-1, so today's
#     PnL uses weights from t-1 applied to today's return.
#   - Per-bar return:  r[t] = w_A[t-1] * pct_change_A[t] + w_B[t-1] * pct_change_B[t]
#   - Cost: fees_bps * abs(delta_weight) per leg on each rebalance (turnover).
#   - Equity:  E[t] = E[t-1] * (1 + r[t] - cost[t])
#
# Gross exposure of the strategy is at most 1.0 by the normalisation in
# CointegrationPairs.target_weights, so we don't need a leverage cap.
# ---------------------------------------------------------------------------


def pairs_equity_curve(
    close: pd.DataFrame,
    weights: pd.DataFrame,
    fees_bps: float,
    init_cash: float = 10_000.0,
) -> pd.Series:
    """Run a dollar-neutral, two-leg backtest given a close panel + weights.

    Both panels must share the same (ts) index and the same two columns.
    """
    if not close.index.equals(weights.index):
        raise ValueError("close and weights must share the same index")
    if not list(close.columns) == list(weights.columns):
        raise ValueError("close and weights must have matching columns")

    # Causal exec shift: decision at t executes at t+1. We do this once
    # here rather than inside the strategy so the strategy is engine-agnostic.
    w_exec = weights.shift(1).fillna(0.0)
    rets = close.pct_change().fillna(0.0)

    # Per-bar portfolio return.
    bar_ret = (w_exec * rets).sum(axis=1)

    # Turnover: |delta w| summed over the two legs.
    turnover = w_exec.diff().abs().sum(axis=1).fillna(w_exec.abs().sum(axis=1))
    cost = turnover * (fees_bps / 1e4)

    net = bar_ret - cost
    equity = init_cash * (1.0 + net).cumprod()
    equity.index = close.index
    return equity


@dataclass
class PairResult:
    equity: pd.Series
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float
    sortino: float
    n_trades: int


def run_pair(
    close: pd.DataFrame,
    strat: CointegrationPairs,
    fees_bps: float,
    ppy: int,
) -> PairResult:
    weights = strat.target_weights(close)
    eq = pairs_equity_curve(close, weights, fees_bps=fees_bps)
    m = compute_metrics(eq, periods_per_year=ppy)
    # Trade count: number of state transitions across the holding column.
    state = np.sign(weights.iloc[:, 1]).fillna(0.0)
    n_trades = int((state.diff().abs() > 0).sum())
    return PairResult(
        equity=eq,
        sharpe=m.sharpe,
        cagr=m.cagr,
        max_dd=m.max_drawdown,
        total_return=m.total_return,
        sortino=m.sortino,
        n_trades=n_trades,
    )


# ---------------------------------------------------------------------------
# Walk-forward OOS evaluation.
#
# CointegrationPairs has no in-sample tuning step --- the parameters are
# fixed (lookback=60, entry_z=2, exit_z=0.5, stop_z=4, max_hold=60) from
# the Gatev/Vidyamurthy literature. Walk-forward is therefore a *time-
# period robustness* check, not an overfit check.
# ---------------------------------------------------------------------------


def walk_forward_oos(
    close: pd.DataFrame,
    make_strat: Callable[[], CointegrationPairs],
    train_frac: float,
    fees_bps: float,
    ppy: int,
) -> tuple[PairResult, PairResult]:
    n = len(close)
    cut = int(n * train_frac)
    train = close.iloc[:cut]
    test = close.iloc[cut:]
    return (
        run_pair(train, make_strat(), fees_bps, ppy),
        run_pair(test, make_strat(), fees_bps, ppy),
    )


def expanding_walk_forward(
    close: pd.DataFrame,
    make_strat: Callable[[], CointegrationPairs],
    fees_bps: float,
    ppy: int,
    n_folds: int = 5,
    min_train: int = 365,
) -> pd.DataFrame:
    """Expanding-window walk-forward.

    Fold i:  test = close[edges[i] : edges[i+1]].
    No tuning across folds.  We're checking that OOS Sharpe is positive
    across multiple non-overlapping test windows; a strategy whose
    positive expectancy came from a single lucky window would fail here.
    """
    n = len(close)
    if n < min_train + n_folds * 30:
        raise ValueError(f"need at least {min_train + n_folds * 30} bars")
    rows = []
    edges = np.linspace(min_train, n, n_folds + 1).astype(int)
    for i in range(n_folds):
        a, b = edges[i], edges[i + 1]
        sub = close.iloc[a:b]
        if len(sub) < 30:
            continue
        r = run_pair(sub, make_strat(), fees_bps, ppy)
        rows.append(
            {
                "fold": i + 1,
                "start": sub.index[0].date(),
                "end": sub.index[-1].date(),
                "n": len(sub),
                "sharpe": r.sharpe,
                "cagr": r.cagr,
                "max_dd": r.max_dd,
                "n_trades": r.n_trades,
            }
        )
    return pd.DataFrame(rows).set_index("fold")


# ---------------------------------------------------------------------------
# Parameter robustness sweep.
# ---------------------------------------------------------------------------


def param_grid_sharpe(close: pd.DataFrame, fees_bps: float, ppy: int) -> pd.DataFrame:
    """Sharpe across a small lookback x entry_z grid around the centre."""
    lookbacks = [30, 45, 60, 90, 120]
    entries = [1.5, 2.0, 2.5]
    out = []
    for lb in lookbacks:
        row: dict[str, float] = {"lookback": float(lb)}
        for ez in entries:
            try:
                strat = CointegrationPairs(
                    lookback=lb, entry_z=ez, exit_z=0.5, stop_z=4.0, max_hold=60
                )
                r = run_pair(close, strat, fees_bps, ppy)
                row[f"z={ez}"] = r.sharpe
            except ValueError:
                row[f"z={ez}"] = np.nan
        out.append(row)
    return pd.DataFrame(out).set_index("lookback")


# ---------------------------------------------------------------------------
# Regime breakdown.
# ---------------------------------------------------------------------------

REGIMES = {
    "2020 COVID & rebound": ("2020-01-01", "2020-12-31"),
    "2021 bull": ("2021-01-01", "2021-12-31"),
    "2022 bear (rate-hike)": ("2022-01-01", "2022-12-31"),
    "2023 recovery": ("2023-01-01", "2023-12-31"),
    "2024 rally": ("2024-01-01", "2024-12-31"),
    "2025": ("2025-01-01", "2025-12-31"),
}


def regime_breakdown(eq: pd.Series, ppy: int) -> pd.DataFrame:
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
# Single-asset baselines (BBReversion, SmaCrossover) for the correlation
# matrix. Run each on one of the two legs --- correlation is computed on
# daily *return* series so the underlying instrument doesn't matter as
# long as both equity curves cover the same dates.
# ---------------------------------------------------------------------------


def single_asset_equity(
    bars: pd.DataFrame,
    strat: object,
    fees_bps: float,
) -> pd.Series:
    """Tiny engine: long/flat from a Signal-emitting strategy on one asset."""
    sig = strat.signals(bars)  # type: ignore[attr-defined]
    close = bars["close"].astype(float).reset_index(drop=True)
    n = len(close)
    le = sig.long_entries.reset_index(drop=True).astype(bool)
    lx = sig.long_exits.reset_index(drop=True).astype(bool)
    state = np.zeros(n, dtype=float)
    cur = 0.0
    for t in range(n):
        if le.iloc[t]:
            cur = 1.0
        elif lx.iloc[t]:
            cur = 0.0
        state[t] = cur
    weight = np.empty(n, dtype=float)
    weight[0] = 0.0
    weight[1:] = state[:-1]
    rets = close.pct_change().fillna(0.0).to_numpy()
    pnl = weight * rets
    fee = fees_bps / 1e4
    turnover = np.zeros(n)
    turnover[0] = abs(weight[0])
    turnover[1:] = np.abs(np.diff(weight))
    cost = turnover * fee
    net = pnl - cost
    eq = 10_000.0 * np.cumprod(1.0 + net)
    return pd.Series(eq, index=bars["ts"].reset_index(drop=True))


def returns_corr(curves: dict[str, pd.Series]) -> pd.DataFrame:
    rets = pd.DataFrame({k: v.pct_change() for k, v in curves.items()})
    return rets.corr()


# ---------------------------------------------------------------------------
# Driver.
# ---------------------------------------------------------------------------


def header(text: str) -> None:
    print(f"\n{'=' * 78}\n{text}\n{'=' * 78}")


def fmt(df: pd.DataFrame) -> str:
    return df.round(3).to_string()


def evaluate_pair(
    label: str,
    panel: pd.DataFrame,
    fees_bps: float,
    ppy: int,
) -> dict:
    """Full validation suite for one pair. Returns a dict keyed by section."""
    header(
        f"PAIR: {label}   ({len(panel)} bars   {panel.index[0].date()} -> {panel.index[-1].date()})"
    )

    def make() -> CointegrationPairs:
        return CointegrationPairs(lookback=60, entry_z=2.0, exit_z=0.5, stop_z=4.0, max_hold=60)

    # 1. Full-sample (for context, not for acceptance).
    full = run_pair(panel, make(), fees_bps=fees_bps, ppy=ppy)
    print(
        f"\nFull-sample:  Sharpe={full.sharpe:.2f}  CAGR={full.cagr:.2%}  "
        f"MaxDD={full.max_dd:.2%}  trades={full.n_trades}"
    )

    # 2. 70/30 walk-forward.
    tr, te = walk_forward_oos(panel, make, 0.70, fees_bps=fees_bps, ppy=ppy)
    print(
        f"70/30 split   In-sample:  Sharpe={tr.sharpe:.2f}  CAGR={tr.cagr:.2%}  MaxDD={tr.max_dd:.2%}"
    )
    print(
        f"              OOS (30%):  Sharpe={te.sharpe:.2f}  CAGR={te.cagr:.2%}  MaxDD={te.max_dd:.2%}  trades={te.n_trades}"
    )

    # 3. Expanding walk-forward.
    print("\n5-fold expanding walk-forward:")
    wf = expanding_walk_forward(panel, make, fees_bps=fees_bps, ppy=ppy, n_folds=5)
    print(fmt(wf))

    # 4. Parameter grid.
    print("\nParameter Sharpe grid (lookback x entry_z):")
    grid = param_grid_sharpe(panel, fees_bps=fees_bps, ppy=ppy)
    print(fmt(grid))

    # 5. Regime breakdown.
    print("\nRegime breakdown:")
    rb = regime_breakdown(full.equity, ppy=ppy)
    print(fmt(rb))

    return {
        "full": full,
        "train": tr,
        "oos": te,
        "wf": wf,
        "grid": grid,
        "regime": rb,
    }


def main() -> None:
    # Fees: FX OTC commission is ~1 bp/side, plus 1 bp spread. 2 bps total
    # per leg is the standard conservative assumption for institutional FX.
    # A pair trade hits *two legs* per turnover unit, so 2 bps per leg
    # already shows up as a 2 bp drag inside ``pairs_equity_curve`` (we
    # bill on the L1 sum of |delta w| across BOTH legs).
    fx_fee_bps = 2.0
    crypto_fee_bps = 10.0
    fx_ppy = 252
    crypto_ppy = 365

    # Primary validation: FX pairs (traditional market).
    eur = fetch_fx("EUR_USD")
    gbp = fetch_fx("GBP_USD")
    aud = fetch_fx("AUD_USD")
    nzd = fetch_fx("NZD_USD")
    cad = fetch_fx("CAD_USD")
    nok = fetch_fx("NOK_USD")
    chf = fetch_fx("CHF_USD")
    sek = fetch_fx("SEK_USD")
    dkk = fetch_fx("DKK_USD")

    # Anchor window: 2019-01-01 -> 2026-05-15 (~7 years).
    start, end = "2019-01-01", "2026-05-15"

    eur = slice_window(eur, start, end)
    gbp = slice_window(gbp, start, end)
    aud = slice_window(aud, start, end)
    nzd = slice_window(nzd, start, end)
    cad = slice_window(cad, start, end)
    nok = slice_window(nok, start, end)
    chf = slice_window(chf, start, end)
    sek = slice_window(sek, start, end)
    dkk = slice_window(dkk, start, end)

    # Three primary FX pairs spanning different economic clusters:
    #   1. EUR/GBP   --- European core, cointegrated via "USD index"
    #   2. AUD/NZD   --- Antipodean commodity dollars
    #   3. NOK/SEK   --- Scandinavian, both small-open economies
    pairs = {
        "EUR vs GBP (USD-anchored European)": align_pair(eur, gbp, "EUR", "GBP"),
        "AUD vs NZD (commodity dollars)": align_pair(aud, nzd, "AUD", "NZD"),
        "NOK vs SEK (Scandinavian)": align_pair(nok, sek, "NOK", "SEK"),
        "CAD vs NOK (oil-linked)": align_pair(cad, nok, "CAD", "NOK"),
        "CHF vs EUR (safe-haven Europe)": align_pair(chf, eur, "CHF", "EUR"),
        "AUD vs CAD (commodity-broad)": align_pair(aud, cad, "AUD", "CAD"),
        "DKK vs EUR (pegged sanity)": align_pair(dkk, eur, "DKK", "EUR"),
    }

    results = {}
    for label, panel in pairs.items():
        results[label] = evaluate_pair(label, panel, fees_bps=fx_fee_bps, ppy=fx_ppy)

    # ---- Crypto cross-validation (NOT for acceptance, only robustness).
    header("CRYPTO CROSS-VALIDATION (not part of acceptance criteria)")
    try:
        btc = slice_window(fetch_coin("btc"), start, end)
        eth = slice_window(fetch_coin("eth"), start, end)
        panel_c = align_pair(btc, eth, "BTC", "ETH")
        results["crypto_BTC_ETH"] = evaluate_pair(
            "BTC vs ETH (crypto majors)",
            panel_c,
            fees_bps=crypto_fee_bps,
            ppy=crypto_ppy,
        )
    except Exception as e:
        print(f"crypto skipped: {e}")

    # ---- Correlation against existing strategies. We pick the primary
    # FX pair's equity curve and the BB/SMA equity curves on the *same*
    # underlying bars (single-leg). All three series live on the FX bar
    # frame so the corr is meaningful.
    header("CORRELATION OF COINTEGRATION_PAIRS vs EXISTING STRATEGIES (EUR bars)")
    pair_label = "EUR vs GBP (USD-anchored European)"
    pair_eq = results[pair_label]["full"].equity

    # Run BBReversion and SmaCrossover on the EUR leg (long-only).
    eur_bars = eur.copy()
    bb_eq = single_asset_equity(eur_bars, BBReversion(), fees_bps=fx_fee_bps)
    sma_eq = single_asset_equity(eur_bars, SmaCrossover(fast=20, slow=50), fees_bps=fx_fee_bps)

    # Align indices.
    bb_eq.index = pd.to_datetime(eur_bars.ts).dt.tz_convert("UTC")
    sma_eq.index = pd.to_datetime(eur_bars.ts).dt.tz_convert("UTC")
    pair_eq_aligned = pair_eq.reindex(bb_eq.index, method="ffill")

    curves = {
        "coint_pairs": pair_eq_aligned,
        "bb_reversion": bb_eq,
        "sma_crossover": sma_eq,
    }
    corr = returns_corr(curves)
    print(fmt(corr))

    header("SUMMARY (traditional-market = FX pairs only)")
    summary_rows = []
    for label, res in results.items():
        if label.startswith("crypto_"):
            continue
        summary_rows.append(
            {
                "pair": label,
                "OOS_sharpe": res["oos"].sharpe,
                "OOS_cagr": res["oos"].cagr,
                "OOS_max_dd": res["oos"].max_dd,
                "full_sharpe": res["full"].sharpe,
                "full_cagr": res["full"].cagr,
                "full_max_dd": res["full"].max_dd,
                "full_trades": res["full"].n_trades,
            }
        )
    summary = pd.DataFrame(summary_rows).set_index("pair")
    print(fmt(summary))


if __name__ == "__main__":
    main()
