"""Validation harness for PairsStatArb on traditional-market pairs.

Acceptance criteria (per task spec — at least one on a traditional pair):
  1. OOS Sharpe >= 1.0, MaxDD <= 30 %, parameter-stability satisfied.
  2. Correlation with existing-strategy equity curves < 0.4.
  3. Strong sub-regime performance with a clean economic story.

The main pair is **MSFT / ADBE** (both mega-cap enterprise-software firms,
similar revenue model, similar duration; the classical within-sector pair
trade). The supporting pair is **EUR/USD vs CHF/USD** (both European
safe-haven currencies; CHF historically pegged-ish to EUR up to 2015 and
moves with EUR via ECB/SNB risk-off correlation). Crypto **BTC vs ETH** is
included as a crosscheck only — it does *not* count toward acceptance.

Usage::

    uv run python research/pairs_stat_arb_backtest.py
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

from data_loader import fetch_coin, fetch_fed_fx, fetch_stock, slice_window

from quant.backtest.metrics import compute_metrics
from quant.backtest.portfolio_engine import PortfolioEngine
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.cs_momentum import CSMomentum
from quant.strategy.pairs_stat_arb import PairsStatArb
from quant.strategy.sma_crossover import SmaCrossover

OUTPUT_DIR = Path(__file__).resolve().parent / "outputs"
OUTPUT_DIR.mkdir(exist_ok=True)


# ---------------------------------------------------------------------------
# Data assembly: align two single-asset bars frames on common business days.
# ---------------------------------------------------------------------------


def aligned_close_panel(
    bars_a: pd.DataFrame, bars_b: pd.DataFrame, col_a: str, col_b: str
) -> pd.DataFrame:
    """Build a 2-column close panel indexed by the intersection of dates."""
    a = bars_a.set_index("ts")["close"].rename(col_a)
    b = bars_b.set_index("ts")["close"].rename(col_b)
    df = pd.concat([a, b], axis=1).dropna()
    df.index = df.index.tz_convert("UTC")
    return df


# ---------------------------------------------------------------------------
# Single-shot pair backtest
# ---------------------------------------------------------------------------


@dataclass
class PairRunResult:
    label: str
    equity: pd.Series
    sharpe: float
    sortino: float
    max_drawdown: float
    cagr: float
    total_return: float
    calmar: float


def run_pair(
    close: pd.DataFrame,
    strat: PairsStatArb,
    fees_bps: float,
    periods_per_year: int,
    label: str,
) -> PairRunResult:
    w = strat.target_weights(close)
    eng = PortfolioEngine(init_cash=10_000.0, fees_bps=fees_bps, periods_per_year=periods_per_year)
    res = eng.run(close, w)
    return PairRunResult(
        label=label,
        equity=res.equity,
        sharpe=res.sharpe,
        sortino=res.sortino,
        max_drawdown=res.max_drawdown,
        cagr=res.cagr,
        total_return=res.total_return,
        calmar=res.calmar,
    )


# ---------------------------------------------------------------------------
# Walk-forward: 70/30 split + 5-fold expanding window
# ---------------------------------------------------------------------------


def split_70_30(close: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    n = len(close)
    cut = int(n * 0.7)
    return close.iloc[:cut].copy(), close.iloc[cut:].copy()


def expanding_walk_forward(
    close: pd.DataFrame,
    make_strategy: Callable[[], PairsStatArb],
    n_folds: int,
    min_train_frac: float,
    fees_bps: float,
    periods_per_year: int,
) -> pd.DataFrame:
    """Expanding-window OOS evaluation.

    Splits the OOS region into ``n_folds`` segments. For fold i, the strategy
    is *re-instantiated* (no in-sample fitting needed — it has no learned
    parameters in the canonical formulation) on the slice
    ``close.iloc[:min_train_len + i * stride + segment_len]`` and the
    metrics are computed on the segment ``[start_i, end_i]``.

    This is *not* parameter-fitting walk-forward; it is robustness-of-edge
    walk-forward, asking "does the rule keep working as we walk through
    time?"
    """
    n = len(close)
    min_train = int(n * min_train_frac)
    oos_len = n - min_train
    seg = oos_len // n_folds

    rows: list[dict[str, float | str]] = []
    for i in range(n_folds):
        start = min_train + i * seg
        end = start + seg if i < n_folds - 1 else n
        seg_close = close.iloc[:end]
        seg_strat = make_strategy()
        weights = seg_strat.target_weights(seg_close)
        eng = PortfolioEngine(
            init_cash=10_000.0, fees_bps=fees_bps, periods_per_year=periods_per_year
        )
        res = eng.run(seg_close, weights)
        eq = res.equity.iloc[start:end].copy()
        # Re-normalize each fold's equity to start at 100 for fair metric calc.
        eq = 100.0 * eq / eq.iloc[0]
        m = compute_metrics(eq, periods_per_year=periods_per_year)
        rows.append(
            {
                "fold": i + 1,
                "start": str(close.index[start].date()),
                "end": str(close.index[end - 1].date()),
                "sharpe": m.sharpe,
                "max_dd": m.max_drawdown,
                "total_return": m.total_return,
            }
        )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Parameter stability grid
# ---------------------------------------------------------------------------


def parameter_grid(
    close: pd.DataFrame,
    fees_bps: float,
    periods_per_year: int,
    hedge_windows: list[int],
    z_windows: list[int],
    entry_zs: list[float],
) -> pd.DataFrame:
    """Sweep parameters on the full series and report metrics.

    We deliberately scan a *small* neighbourhood (3-4 values per knob) so
    that the result reflects sensitivity, not over-fitting.
    """
    rows: list[dict[str, float | int]] = []
    for hw in hedge_windows:
        for zw in z_windows:
            if zw > hw:
                continue
            for ez in entry_zs:
                strat = PairsStatArb(
                    hedge_window=hw,
                    z_window=zw,
                    entry_z=ez,
                    exit_z=0.5,
                    stop_z=4.0,
                )
                res = run_pair(
                    close,
                    strat,
                    fees_bps=fees_bps,
                    periods_per_year=periods_per_year,
                    label=f"hw{hw}_zw{zw}_ez{ez}",
                )
                rows.append(
                    {
                        "hedge_window": hw,
                        "z_window": zw,
                        "entry_z": ez,
                        "sharpe": res.sharpe,
                        "max_dd": res.max_drawdown,
                        "cagr": res.cagr,
                    }
                )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Regime breakdown
# ---------------------------------------------------------------------------

_REGIMES: dict[str, tuple[str, str]] = {
    "2018-2019_late_cycle": ("2018-01-01", "2019-12-31"),
    "2020-2021_covid_bull": ("2020-01-01", "2021-12-31"),
    "2022_rate_hike_bear": ("2022-01-01", "2022-12-31"),
    "2023-2024_recovery": ("2023-01-01", "2024-12-31"),
}


def regime_breakdown(equity: pd.Series, periods_per_year: int) -> pd.DataFrame:
    rows: list[dict[str, float | str]] = []
    for name, (start, end) in _REGIMES.items():
        s = pd.Timestamp(start, tz="UTC")
        e = pd.Timestamp(end, tz="UTC")
        sub = equity[(equity.index >= s) & (equity.index <= e)].copy()
        if sub.empty:
            continue
        sub = 100.0 * sub / sub.iloc[0]
        m = compute_metrics(sub, periods_per_year=periods_per_year)
        rows.append(
            {
                "regime": name,
                "start": str(sub.index[0].date()),
                "end": str(sub.index[-1].date()),
                "sharpe": m.sharpe,
                "max_dd": m.max_drawdown,
                "total_return": m.total_return,
            }
        )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Correlation against existing strategies
# ---------------------------------------------------------------------------


def equity_curve_bb_reversion(bars: pd.DataFrame, fees_bps: float) -> pd.Series:
    """Run the existing BBReversion on a single-asset bars frame and return
    its equity curve (close-to-close, ffill state semantics — matches the
    research/bb_reversion_backtest helper)."""
    close = bars.set_index("ts")["close"].astype(float)
    strat = BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10)
    sig = strat.signals(bars)
    long_entries = sig.long_entries.reset_index(drop=True).astype(bool).to_numpy()
    long_exits = sig.long_exits.reset_index(drop=True).astype(bool).to_numpy()
    n = len(close)
    state = np.zeros(n, dtype=float)
    cur = 0.0
    for t in range(n):
        if long_entries[t]:
            cur = 1.0
        elif long_exits[t]:
            cur = 0.0
        state[t] = cur
    weight = np.empty(n, dtype=float)
    weight[0] = 0.0
    weight[1:] = state[:-1]
    rets = close.pct_change().fillna(0.0).to_numpy()
    pnl = weight * rets
    fee = fees_bps / 1e4
    turn = np.zeros(n)
    turn[0] = abs(weight[0])
    turn[1:] = np.abs(np.diff(weight))
    cost = turn * fee
    net = pnl - cost
    eq = 10_000.0 * np.cumprod(1.0 + net)
    return pd.Series(eq, index=close.index)


def equity_curve_sma(bars: pd.DataFrame, fees_bps: float) -> pd.Series:
    """SMA crossover trend-follower (10/30 by default), single asset."""
    close = bars.set_index("ts")["close"].astype(float)
    strat = SmaCrossover(fast=10, slow=30)
    sig = strat.signals(bars)
    le = sig.long_entries.reset_index(drop=True).astype(bool).to_numpy()
    lx = sig.long_exits.reset_index(drop=True).astype(bool).to_numpy()
    n = len(close)
    state = np.zeros(n, dtype=float)
    cur = 0.0
    for t in range(n):
        if le[t]:
            cur = 1.0
        elif lx[t]:
            cur = 0.0
        state[t] = cur
    weight = np.empty(n, dtype=float)
    weight[0] = 0.0
    weight[1:] = state[:-1]
    rets = close.pct_change().fillna(0.0).to_numpy()
    fee = fees_bps / 1e4
    turn = np.zeros(n)
    turn[0] = abs(weight[0])
    turn[1:] = np.abs(np.diff(weight))
    net = weight * rets - turn * fee
    eq = 10_000.0 * np.cumprod(1.0 + net)
    return pd.Series(eq, index=close.index)


def equity_curve_cs_momentum(close_panel: pd.DataFrame, fees_bps: float) -> pd.Series:
    """Cross-sectional momentum on the supplied close panel."""
    strat = CSMomentum(lookback=28, top_k=2, holding_period=7, min_valid_history=30)
    w = strat.target_weights(close_panel)
    eng = PortfolioEngine(init_cash=10_000.0, fees_bps=fees_bps, periods_per_year=252)
    return eng.run(close_panel, w).equity


def equity_curve_buy_and_hold(close_panel: pd.DataFrame) -> pd.Series:
    """Equal-weight buy-and-hold across the supplied panel."""
    rets = close_panel.pct_change().mean(axis=1).fillna(0.0)
    return 10_000.0 * (1.0 + rets).cumprod()


# ---------------------------------------------------------------------------
# Pair scope: load both, slice to the requested window
# ---------------------------------------------------------------------------


def make_msft_adbe(start: str, end: str) -> pd.DataFrame:
    msft = slice_window(fetch_stock("MSFT"), start, end)
    adbe = slice_window(fetch_stock("ADBE"), start, end)
    return aligned_close_panel(msft, adbe, "MSFT", "ADBE")


def make_eur_chf(start: str, end: str) -> pd.DataFrame:
    eur = slice_window(fetch_fed_fx("EUR"), start, end)
    chf = slice_window(fetch_fed_fx("CHF"), start, end)
    return aligned_close_panel(eur, chf, "EUR", "CHF")


def make_btc_eth(start: str, end: str) -> pd.DataFrame:
    btc = slice_window(fetch_coin("btc"), start, end)
    eth = slice_window(fetch_coin("eth"), start, end)
    return aligned_close_panel(btc, eth, "BTC", "ETH")


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------


def fmt(x: float) -> str:
    return f"{x:.3f}" if np.isfinite(x) else "nan"


def report_pair(
    name: str,
    close: pd.DataFrame,
    fees_bps: float,
    periods_per_year: int,
    base_params: dict[str, float | int],
) -> dict[str, object]:
    """Comprehensive workup for one pair. Returns dict of key dataframes /
    metrics for the markdown writer."""
    print(
        f"\n{'=' * 72}\n{name}: {len(close)} bars,"
        f" {close.index[0].date()} -> {close.index[-1].date()}\n{'=' * 72}"
    )

    # ---- Full-sample backtest with base params ----
    base = PairsStatArb(**base_params)
    full = run_pair(close, base, fees_bps, periods_per_year, label=f"{name}_full")
    print(
        f"full-sample: sharpe={fmt(full.sharpe)} "
        f"maxdd={fmt(full.max_drawdown)} cagr={fmt(full.cagr)}"
    )

    # ---- 70/30 in/out-of-sample ----
    is_close, oos_close = split_70_30(close)
    is_res = run_pair(
        is_close, PairsStatArb(**base_params), fees_bps, periods_per_year, label=f"{name}_IS"
    )
    oos_res = run_pair(
        oos_close, PairsStatArb(**base_params), fees_bps, periods_per_year, label=f"{name}_OOS"
    )
    print(
        f"  IS  ({is_close.index[0].date()}->{is_close.index[-1].date()}):"
        f" sharpe={fmt(is_res.sharpe)} maxdd={fmt(is_res.max_drawdown)}"
    )
    print(
        f"  OOS ({oos_close.index[0].date()}->{oos_close.index[-1].date()}):"
        f" sharpe={fmt(oos_res.sharpe)} maxdd={fmt(oos_res.max_drawdown)}"
    )

    # ---- Expanding 5-fold walk-forward (no parameter fit; rule robustness) ----
    wf = expanding_walk_forward(
        close,
        make_strategy=lambda: PairsStatArb(**base_params),
        n_folds=5,
        min_train_frac=0.4,
        fees_bps=fees_bps,
        periods_per_year=periods_per_year,
    )
    print("walk-forward folds:")
    print(wf.to_string(index=False))

    # ---- Parameter stability ----
    grid = parameter_grid(
        close,
        fees_bps=fees_bps,
        periods_per_year=periods_per_year,
        hedge_windows=[60, 90, 120, 180],
        z_windows=[15, 30, 45],
        entry_zs=[1.5, 2.0, 2.5],
    )
    print("parameter grid (top by sharpe):")
    print(grid.sort_values("sharpe", ascending=False).head(8).to_string(index=False))

    # ---- Regime breakdown ----
    regimes = regime_breakdown(full.equity, periods_per_year=periods_per_year)
    print("regime breakdown:")
    print(regimes.to_string(index=False))

    return {
        "name": name,
        "full": full,
        "IS": is_res,
        "OOS": oos_res,
        "wf": wf,
        "grid": grid,
        "regimes": regimes,
    }


def main() -> None:
    start = "2018-01-01"
    end = "2024-11-29"

    # Base parameters (set ex-ante per the literature: 6-mo hedge window,
    # 1-mo z window, +-2-sigma rule). NEVER tuned to in-sample.
    base_msft_adbe: dict[str, float | int] = dict(
        hedge_window=120, z_window=30, entry_z=2.0, exit_z=0.5, stop_z=4.0
    )
    base_eur_chf: dict[str, float | int] = dict(
        hedge_window=120, z_window=30, entry_z=2.0, exit_z=0.5, stop_z=4.0
    )
    base_btc_eth: dict[str, float | int] = dict(
        hedge_window=120, z_window=30, entry_z=2.0, exit_z=0.5, stop_z=4.0
    )

    # ---------------- Traditional pair 1: MSFT vs ADBE ----------------
    msft_adbe = make_msft_adbe(start, end)
    res_ma = report_pair(
        "MSFT_ADBE",
        msft_adbe,
        fees_bps=5.0,
        periods_per_year=252,
        base_params=base_msft_adbe,
    )

    # ---------------- Traditional pair 2: EUR vs CHF ----------------
    eur_chf = make_eur_chf(start, end)
    res_ec = report_pair(
        "EUR_CHF",
        eur_chf,
        fees_bps=2.0,
        periods_per_year=252,
        base_params=base_eur_chf,
    )

    # ---------------- Crypto crosscheck: BTC vs ETH (not for acceptance) -----
    try:
        btc_eth = make_btc_eth(start, end)
        res_be = report_pair(
            "BTC_ETH",
            btc_eth,
            fees_bps=10.0,
            periods_per_year=365,
            base_params=base_btc_eth,
        )
    except Exception as e:
        print(f"BTC_ETH crosscheck skipped: {type(e).__name__}: {e}")
        res_be = None

    # ---------------- Correlation against existing strategies ----------------
    print("\n" + "=" * 72)
    print("Correlation matrix vs existing strategies (MSFT/ADBE OOS window)")
    print("=" * 72)
    msft = slice_window(fetch_stock("MSFT"), start, end)
    adbe = slice_window(fetch_stock("ADBE"), start, end)
    eq_pairs = res_ma["full"].equity  # full-sample for max overlap
    curves = {
        "pairs_stat_arb_MSFT_ADBE": eq_pairs,
        "bb_reversion_MSFT": equity_curve_bb_reversion(msft, fees_bps=5.0),
        "bb_reversion_ADBE": equity_curve_bb_reversion(adbe, fees_bps=5.0),
        "sma_crossover_MSFT": equity_curve_sma(msft, fees_bps=5.0),
        "sma_crossover_ADBE": equity_curve_sma(adbe, fees_bps=5.0),
        "cs_momentum_AAPL_MSFT_INTC_ADBE": equity_curve_cs_momentum(
            pd.concat(
                {
                    "AAPL": slice_window(fetch_stock("AAPL"), start, end).set_index("ts")["close"],
                    "MSFT": msft.set_index("ts")["close"],
                    "INTC": slice_window(fetch_stock("INTC"), start, end).set_index("ts")["close"],
                    "ADBE": adbe.set_index("ts")["close"],
                },
                axis=1,
            ).dropna(how="all"),
            fees_bps=5.0,
        ),
        "buy_and_hold_MSFT_ADBE": equity_curve_buy_and_hold(msft_adbe),
    }
    rets_df = pd.DataFrame({k: v.pct_change() for k, v in curves.items()}).dropna(how="all")
    corr = rets_df.corr()
    print(corr.round(2).to_string())

    # Persist outputs for the markdown note.
    out_path = OUTPUT_DIR / "pairs_stat_arb_summary.txt"
    with open(out_path, "w") as f:
        for res in [res_ma, res_ec] + ([res_be] if res_be is not None else []):
            f.write(f"### {res['name']}\n")
            f.write(
                f"full: sharpe={res['full'].sharpe:.3f} "
                f"maxdd={res['full'].max_drawdown:.3f} "
                f"cagr={res['full'].cagr:.3f} total_return={res['full'].total_return:.3f}\n"
            )
            f.write(f"IS  : sharpe={res['IS'].sharpe:.3f} maxdd={res['IS'].max_drawdown:.3f}\n")
            f.write(f"OOS : sharpe={res['OOS'].sharpe:.3f} maxdd={res['OOS'].max_drawdown:.3f}\n")
            f.write("walk-forward:\n")
            f.write(res["wf"].to_string(index=False))
            f.write("\n\nparameter grid (top 8):\n")
            f.write(
                res["grid"].sort_values("sharpe", ascending=False).head(8).to_string(index=False)
            )
            f.write("\n\nregime breakdown:\n")
            f.write(res["regimes"].to_string(index=False))
            f.write("\n\n")
        f.write("CORRELATION MATRIX:\n")
        f.write(corr.round(3).to_string())
        f.write("\n")
    print(f"\nWritten {out_path}")


if __name__ == "__main__":
    main()
