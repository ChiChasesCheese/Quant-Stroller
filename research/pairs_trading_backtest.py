"""Validation harness for PairsTrading on cointegrated FX pairs.

Acceptance criteria (at least one must hold, on traditional-market data
which here is FX vs USD):

  1. OOS Sharpe >= 1.0, MaxDD <= 30%, parameter stability.
  2. Equity-curve correlation with existing strategies < 0.4 (diversification).
  3. Strong regime sub-period performance with clean economic story.

Markets (all FX vs USD, daily, 2019-2026):
  - AUD vs NZD       (antipodean commodity currencies)
  - EUR vs GBP       (European bloc)
  - CAD vs NOK       (oil-linked)

We additionally cross-check on a crypto pair (BTC vs ETH) at the end —
crypto results are reported but DO NOT enter the acceptance scoring per
the task brief.

Usage::

    uv run python research/pairs_trading_backtest.py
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

from data_loader import fetch_coin, fetch_fx, slice_window

from quant.backtest.metrics import compute_metrics
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.pairs_trading import PairsTrading
from quant.strategy.sma_crossover import SmaCrossover

# ---------------------------------------------------------------------------
# Pairs-trade equity curve, single dollar-neutral pair.
#
# Mechanics:
#   - At bar t the strategy emits weights_a[t], weights_b[t] from data through t.
#   - Execution is causal: today's signal is filled at tomorrow's close. We
#     shift the weight panel by 1 before applying.
#   - PnL per bar:  w_a_exec * ret_a + w_b_exec * ret_b
#   - Turnover per bar: |w_a_exec - prev_w_a_exec| + |w_b_exec - prev_w_b_exec|
#   - Fees: turnover * fees_bps / 1e4 (each rebalance pays the bps spread on
#     the L1 weight change — symmetric on long + short legs).
#
# We do NOT use the existing PortfolioEngine because that engine forbids
# negative weights (long-only contract). Pairs trading is intrinsically
# dollar-neutral, so we use a dedicated 30-line backtester.
# ---------------------------------------------------------------------------


@dataclass
class PairsBTOut:
    equity: pd.Series
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float
    sortino: float
    n_trades: int
    avg_hold_bars: float


def pairs_equity(
    bars_a: pd.DataFrame,
    bars_b: pd.DataFrame,
    strat: PairsTrading,
    fees_bps: float,
    init_cash: float = 10_000.0,
) -> tuple[pd.Series, PairsTrading, pd.Series]:
    """Run PairsTrading on a 2-asset bar panel; return equity + position series.

    Args:
        bars_a, bars_b: OHLC frames with a shared ``ts`` column. Must be
            aligned. (Caller pre-merges on ts.)
        strat: configured PairsTrading instance.
        fees_bps: per-trade fee in bp, applied to the L1 weight change.
        init_cash: starting equity.

    Returns:
        (equity, strat, position) where:
          equity is a pd.Series indexed by ts.
          position is the per-bar +1/-1/0 spread position (for diagnostics).
    """
    if len(bars_a) != len(bars_b):
        raise ValueError("bars_a and bars_b must be aligned")
    n = len(bars_a)
    a_close = bars_a["close"].astype(float).reset_index(drop=True)
    b_close = bars_b["close"].astype(float).reset_index(drop=True)

    # Re-index to a clean RangeIndex so the strategy's pd ops behave.
    a_close.index = pd.RangeIndex(n)
    b_close.index = pd.RangeIndex(n)
    sig = strat.signals(a_close, b_close)
    w_a = sig.weights_a.to_numpy(dtype=float)
    w_b = sig.weights_b.to_numpy(dtype=float)
    # Causal execution shift: decision at t fills at t+1.
    w_a_exec = np.concatenate(([0.0], w_a[:-1]))
    w_b_exec = np.concatenate(([0.0], w_b[:-1]))

    ret_a = a_close.pct_change().fillna(0.0).to_numpy()
    ret_b = b_close.pct_change().fillna(0.0).to_numpy()
    pnl = w_a_exec * ret_a + w_b_exec * ret_b

    # Per-bar L1 turnover across both legs.
    turn = np.zeros(n)
    turn[0] = abs(w_a_exec[0]) + abs(w_b_exec[0])
    turn[1:] = np.abs(np.diff(w_a_exec)) + np.abs(np.diff(w_b_exec))
    cost = turn * (fees_bps / 1e4)
    net = pnl - cost
    eq = init_cash * np.cumprod(1.0 + net)
    eq_series = pd.Series(eq, index=bars_a["ts"].reset_index(drop=True))
    pos_series = sig.position.copy()
    pos_series.index = bars_a["ts"].reset_index(drop=True)
    return eq_series, strat, pos_series


def metrics_from_eq_pos(
    eq: pd.Series,
    pos: pd.Series,
    ppy: int,
) -> PairsBTOut:
    m = compute_metrics(eq, periods_per_year=ppy)
    pos_arr = pos.to_numpy()
    # Count transitions out of 0 → that's a new trade.
    entries = np.sum((pos_arr[1:] != 0) & (pos_arr[:-1] == 0))
    held = np.sum(np.abs(pos_arr) > 0)
    avg_hold = float(held / entries) if entries > 0 else 0.0
    return PairsBTOut(
        equity=eq,
        sharpe=m.sharpe,
        cagr=m.cagr,
        max_dd=m.max_drawdown,
        total_return=m.total_return,
        sortino=m.sortino,
        n_trades=int(entries),
        avg_hold_bars=avg_hold,
    )


def run_pair(
    bars_a: pd.DataFrame,
    bars_b: pd.DataFrame,
    strat: PairsTrading,
    fees_bps: float,
    ppy: int,
) -> PairsBTOut:
    eq, _, pos = pairs_equity(bars_a, bars_b, strat, fees_bps)
    return metrics_from_eq_pos(eq, pos, ppy)


# ---------------------------------------------------------------------------
# Walk-forward OOS evaluation.
# ---------------------------------------------------------------------------


def walk_forward_oos(
    bars_a: pd.DataFrame,
    bars_b: pd.DataFrame,
    make_strat: Callable[[], PairsTrading],
    train_frac: float,
    fees_bps: float,
    ppy: int,
) -> tuple[PairsBTOut, PairsBTOut]:
    """Train fraction is contiguous prefix; OOS is the suffix. We do NOT
    tune parameters between in-sample and OOS — PairsTrading runs with
    its literature defaults. The cut exists to verify that the strategy
    isn't a regime fluke."""
    n = len(bars_a)
    cut = int(n * train_frac)
    train_a, train_b = (
        bars_a.iloc[:cut].reset_index(drop=True),
        bars_b.iloc[:cut].reset_index(drop=True),
    )
    test_a, test_b = (
        bars_a.iloc[cut:].reset_index(drop=True),
        bars_b.iloc[cut:].reset_index(drop=True),
    )
    return (
        run_pair(train_a, train_b, make_strat(), fees_bps, ppy),
        run_pair(test_a, test_b, make_strat(), fees_bps, ppy),
    )


def expanding_walk_forward(
    bars_a: pd.DataFrame,
    bars_b: pd.DataFrame,
    make_strat: Callable[[], PairsTrading],
    fees_bps: float,
    ppy: int,
    n_folds: int = 5,
    min_train: int = 250,
) -> pd.DataFrame:
    """Expanding-window OOS. Fold i = bars[cut_i .. cut_{i+1}]."""
    n = len(bars_a)
    if n < min_train + n_folds * 30:
        raise ValueError(f"need at least {min_train + n_folds * 30} bars")
    edges = np.linspace(min_train, n, n_folds + 1).astype(int)
    rows = []
    for i in range(n_folds):
        a, b = edges[i], edges[i + 1]
        sub_a = bars_a.iloc[a:b].reset_index(drop=True)
        sub_b = bars_b.iloc[a:b].reset_index(drop=True)
        if len(sub_a) < 30:
            continue
        r = run_pair(sub_a, sub_b, make_strat(), fees_bps, ppy)
        rows.append(
            {
                "fold": i + 1,
                "start": sub_a.ts.iloc[0].date(),
                "end": sub_a.ts.iloc[-1].date(),
                "n": len(sub_a),
                "sharpe": r.sharpe,
                "cagr": r.cagr,
                "max_dd": r.max_dd,
                "trades": r.n_trades,
            }
        )
    return pd.DataFrame(rows).set_index("fold")


# ---------------------------------------------------------------------------
# Parameter robustness sweep.
# Grid over (hedge_window, z_window, entry_z) keeping exit_z and stop_z
# fixed at defaults. Sharpe should be flat across the central neighbourhood.
# ---------------------------------------------------------------------------


def param_grid_sharpe(
    bars_a: pd.DataFrame,
    bars_b: pd.DataFrame,
    fees_bps: float,
    ppy: int,
) -> pd.DataFrame:
    hedge_grid = [60, 90, 120]
    z_grid = [30, 60, 90]
    entry_grid = [1.5, 2.0, 2.5]
    rows = []
    for hw in hedge_grid:
        for zw in z_grid:
            row: dict[str, float | int | str] = {"hedge": hw, "z": zw}
            for ez in entry_grid:
                strat = PairsTrading(
                    hedge_window=hw,
                    z_window=zw,
                    entry_z=ez,
                    exit_z=0.5,
                    stop_z=4.0,
                    max_hold=60,
                )
                r = run_pair(bars_a, bars_b, strat, fees_bps, ppy)
                row[f"e{ez}"] = round(r.sharpe, 2)
            rows.append(row)
    return pd.DataFrame(rows).set_index(["hedge", "z"])


# ---------------------------------------------------------------------------
# Regime breakdown.
# ---------------------------------------------------------------------------

REGIMES = {
    "2019 normalization": ("2019-01-01", "2019-12-31"),
    "2020 COVID": ("2020-01-01", "2020-12-31"),
    "2021 reflation": ("2021-01-01", "2021-12-31"),
    "2022 hiking": ("2022-01-01", "2022-12-31"),
    "2023 stabilize": ("2023-01-01", "2023-12-31"),
    "2024 easing-onset": ("2024-01-01", "2024-12-31"),
    "2025-2026 cycle": ("2025-01-01", "2026-12-31"),
}


def regime_breakdown(eq: pd.Series, ppy: int) -> pd.DataFrame:
    rows = []
    for name, (s, e) in REGIMES.items():
        ss = pd.Timestamp(s, tz="UTC")
        ee = pd.Timestamp(e, tz="UTC")
        sub = eq[(eq.index >= ss) & (eq.index <= ee)]
        if len(sub) < 20:
            rows.append({"regime": name, "sharpe": np.nan, "tot_ret": np.nan, "max_dd": np.nan})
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
# Correlation against existing directional strategies.
# We compute equity curves of SmaCrossover, BBReversion, Donchian, and
# buy-and-hold on the *leg-A* bars (the lower-USD-yield leg is arbitrary —
# we only need a single-asset reference to compare against). Daily returns
# correlation is what matters.
# ---------------------------------------------------------------------------

from quant.strategy.base import Signal, Strategy  # noqa: E402


class SingleAssetTrendFollow(Strategy):
    def __init__(self, entry_lookback: int = 20, exit_lookback: int = 10) -> None:
        self.entry_lookback = entry_lookback
        self.exit_lookback = exit_lookback
        self.name = f"donchian_{entry_lookback}_{exit_lookback}"

    def signals(self, bars: pd.DataFrame) -> Signal:
        close = bars["close"].astype(float).reset_index(drop=True)
        roll_hi = close.rolling(self.entry_lookback).max().shift(1)
        roll_lo = close.rolling(self.exit_lookback).min().shift(1)
        entry = (close > roll_hi).fillna(False)
        exit_ = (close < roll_lo).fillna(False)
        return Signal(
            long_entries=entry.reset_index(drop=True),
            long_exits=exit_.reset_index(drop=True),
        )


def single_asset_equity(
    bars: pd.DataFrame,
    strat: Strategy,
    fees_bps: float,
    init_cash: float = 10_000.0,
) -> pd.Series:
    sig = strat.signals(bars)
    close = bars["close"].astype(float).reset_index(drop=True)
    n = len(close)
    long_entries = sig.long_entries.reset_index(drop=True).astype(bool).to_numpy()
    long_exits = sig.long_exits.reset_index(drop=True).astype(bool).to_numpy()
    state = np.zeros(n)
    cur = 0.0
    for t in range(n):
        if long_entries[t]:
            cur = 1.0
        elif long_exits[t]:
            cur = 0.0
        state[t] = cur
    weight = np.empty(n)
    weight[0] = 0.0
    weight[1:] = state[:-1]
    rets = close.pct_change().fillna(0.0).to_numpy()
    pnl = weight * rets
    turn = np.zeros(n)
    turn[0] = abs(weight[0])
    turn[1:] = np.abs(np.diff(weight))
    cost = turn * (fees_bps / 1e4)
    net = pnl - cost
    eq = init_cash * np.cumprod(1.0 + net)
    return pd.Series(eq, index=bars["ts"].reset_index(drop=True))


def correlation_against_baselines(
    pair_equity: pd.Series,
    bars_a: pd.DataFrame,
    fees_bps: float,
) -> pd.DataFrame:
    """Daily-return correlation against SMA, Donchian, BBReversion, BuyHold,
    each run on leg-A's bars. Pairs-trading equity is the focal series."""
    sma_eq = single_asset_equity(bars_a, SmaCrossover(fast=20, slow=50), fees_bps)
    don_eq = single_asset_equity(
        bars_a, SingleAssetTrendFollow(entry_lookback=20, exit_lookback=10), fees_bps
    )
    bbr_eq = single_asset_equity(
        bars_a,
        BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10),
        fees_bps,
    )
    bh_eq = bars_a.set_index("ts")["close"]
    bh_eq = bh_eq / bh_eq.iloc[0] * 10_000.0
    curves = {
        "PairsTrade": pair_equity,
        "SmaCrossover": sma_eq,
        "Donchian": don_eq,
        "BBReversion": bbr_eq,
        "BuyHold": bh_eq,
    }
    rets = pd.DataFrame({k: v.pct_change() for k, v in curves.items()})
    return rets.corr()


# ---------------------------------------------------------------------------
# Driver.
# ---------------------------------------------------------------------------


def header(text: str) -> None:
    print(f"\n{'=' * 78}\n{text}\n{'=' * 78}")


def align_pair(bars_a: pd.DataFrame, bars_b: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Inner-join on ``ts`` so both legs share an index. Both legs are then
    re-indexed by row position to avoid surprises with timezone-aware indexes
    inside pandas rolling ops."""
    merged = bars_a.merge(bars_b, on="ts", how="inner", suffixes=("_a", "_b"))
    out_a = pd.DataFrame(
        {
            "ts": merged["ts"],
            "open": merged["open_a"],
            "high": merged["high_a"],
            "low": merged["low_a"],
            "close": merged["close_a"],
            "volume": merged["volume_a"],
        }
    ).reset_index(drop=True)
    out_b = pd.DataFrame(
        {
            "ts": merged["ts"],
            "open": merged["open_b"],
            "high": merged["high_b"],
            "low": merged["low_b"],
            "close": merged["close_b"],
            "volume": merged["volume_b"],
        }
    ).reset_index(drop=True)
    return out_a, out_b


def evaluate(
    label: str,
    bars_a: pd.DataFrame,
    bars_b: pd.DataFrame,
    fees_bps: float,
    ppy: int,
) -> dict[str, object]:
    n = len(bars_a)
    print(f"\n[{label}]  rows={n}  range={bars_a.ts.iloc[0].date()} -> {bars_a.ts.iloc[-1].date()}")

    # ---- Full-sample baseline ----
    base = PairsTrading(
        hedge_window=90, z_window=60, entry_z=2.0, exit_z=0.5, stop_z=4.0, max_hold=60
    )
    eq_full, _, pos_full = pairs_equity(bars_a, bars_b, base, fees_bps)
    full = metrics_from_eq_pos(eq_full, pos_full, ppy)
    print(
        f"  full-sample PairsTrading(90/60/2.0/0.5/4.0/h60): "
        f"Sharpe={full.sharpe:5.2f}  CAGR={full.cagr:6.2%}  "
        f"MaxDD={full.max_dd:6.2%}  TotRet={full.total_return:6.2%}  "
        f"trades={full.n_trades}  avgHold={full.avg_hold_bars:.1f}d"
    )

    # ---- 70/30 walk-forward ----
    train, test = walk_forward_oos(
        bars_a,
        bars_b,
        lambda: PairsTrading(
            hedge_window=90, z_window=60, entry_z=2.0, exit_z=0.5, stop_z=4.0, max_hold=60
        ),
        train_frac=0.7,
        fees_bps=fees_bps,
        ppy=ppy,
    )
    print(
        f"  walk-forward 70/30:  IS Sharpe={train.sharpe:5.2f}  "
        f"OOS Sharpe={test.sharpe:5.2f}  "
        f"OOS CAGR={test.cagr:6.2%}  OOS MaxDD={test.max_dd:6.2%}"
    )

    # ---- Expanding folds ----
    folds = expanding_walk_forward(
        bars_a,
        bars_b,
        lambda: PairsTrading(
            hedge_window=90, z_window=60, entry_z=2.0, exit_z=0.5, stop_z=4.0, max_hold=60
        ),
        fees_bps=fees_bps,
        ppy=ppy,
        n_folds=5,
        min_train=250,
    )
    pos_folds = int((folds["sharpe"] > 0).sum())
    print(
        f"  expanding walk-forward {len(folds)} folds: "
        f"{pos_folds}/{len(folds)} positive Sharpe, "
        f"mean Sharpe={folds['sharpe'].mean():+.2f}, median={folds['sharpe'].median():+.2f}"
    )
    print(folds.round(3).to_string())

    # ---- Parameter grid ----
    grid = param_grid_sharpe(bars_a, bars_b, fees_bps, ppy)
    g_vals = grid.values.astype(float)
    g_min, g_max, g_mean = g_vals.min(), g_vals.max(), g_vals.mean()
    spread_pct = (g_max - g_min) / abs(g_mean) * 100 if g_mean != 0 else float("inf")
    print(
        f"  param-grid Sharpe (3x3x3 over hedge/z/entry):  "
        f"min={g_min:5.2f}  mean={g_mean:5.2f}  max={g_max:5.2f}  "
        f"spread={spread_pct:5.0f}% of mean"
    )
    print(grid.to_string())

    # ---- Regimes ----
    regimes = regime_breakdown(eq_full, ppy)
    print("  regime breakdown (full sample):")
    print(regimes.round(3).to_string())

    # ---- Correlation against baselines (run on leg-A only as a reference) ----
    corr = correlation_against_baselines(eq_full, bars_a, fees_bps)
    print("  daily-return correlation:")
    print(corr.round(3).to_string())

    return {
        "label": label,
        "full": full,
        "train": train,
        "test": test,
        "grid": grid,
        "regimes": regimes,
        "corr": corr,
    }


def main() -> None:
    # --- Build the four FX pairs ---
    aud = slice_window(fetch_fx("Australia"), "2019-01-01", "2026-05-15")
    nzd = slice_window(fetch_fx("New Zealand"), "2019-01-01", "2026-05-15")
    eur = slice_window(fetch_fx("Euro"), "2019-01-01", "2026-05-15")
    gbp = slice_window(fetch_fx("United Kingdom"), "2019-01-01", "2026-05-15")
    cad = slice_window(fetch_fx("Canada"), "2019-01-01", "2026-05-15")
    nok = slice_window(fetch_fx("Norway"), "2019-01-01", "2026-05-15")

    aud_nzd = align_pair(aud, nzd)
    eur_gbp = align_pair(eur, gbp)
    cad_nok = align_pair(cad, nok)

    # FX: ~252 trading days/year (US holidays), fees 2 bps each side.
    header("AUD vs NZD / 2019-2026 / fees=2 bps / 252 ppy  (antipodean commodity)")
    aud_res = evaluate("AUD/NZD", aud_nzd[0], aud_nzd[1], fees_bps=2.0, ppy=252)

    header("EUR vs GBP / 2019-2026 / fees=2 bps / 252 ppy  (European bloc)")
    eur_res = evaluate("EUR/GBP", eur_gbp[0], eur_gbp[1], fees_bps=2.0, ppy=252)

    header("CAD vs NOK / 2019-2026 / fees=2 bps / 252 ppy  (oil-linked)")
    cad_res = evaluate("CAD/NOK", cad_nok[0], cad_nok[1], fees_bps=2.0, ppy=252)

    # --- Crypto cross-check (NOT counted for acceptance) ---
    btc = slice_window(fetch_coin("btc"), "2019-01-01", "2026-04-30")
    eth = slice_window(fetch_coin("eth"), "2019-01-01", "2026-04-30")
    btc_eth = align_pair(btc, eth)
    header("BTC vs ETH / 2019-2026 / fees=10 bps / 365 ppy  (CRYPTO — robustness only)")
    btc_res = evaluate("BTC/ETH", btc_eth[0], btc_eth[1], fees_bps=10.0, ppy=365)

    header("ACCEPTANCE CRITERIA SUMMARY")
    print("Traditional-market FX pairs (these decide acceptance):")
    for r in (aud_res, eur_res, cad_res):
        avg_corr = (
            r["corr"]  # type: ignore[index]
            .loc["PairsTrade", ["SmaCrossover", "Donchian", "BBReversion", "BuyHold"]]
            .abs()
            .mean()
        )
        full_dd = r["full"].max_dd  # type: ignore[attr-defined]
        oos_sharpe = r["test"].sharpe  # type: ignore[attr-defined]
        oos_dd = r["test"].max_dd  # type: ignore[attr-defined]
        full_sh = r["full"].sharpe  # type: ignore[attr-defined]
        print(
            f"  {r['label']:8s}: full-Sharpe={full_sh:+5.2f}  full-MaxDD={full_dd:+6.2%}  "
            f"OOS Sharpe={oos_sharpe:+.2f}  OOS MaxDD={oos_dd:+.2%}  "
            f"|corr|_avg={avg_corr:.2f}"
        )
    print("\nCrypto cross-check (robustness only — does NOT affect acceptance):")
    avg_corr_c = (
        btc_res["corr"]  # type: ignore[index]
        .loc["PairsTrade", ["SmaCrossover", "Donchian", "BBReversion", "BuyHold"]]
        .abs()
        .mean()
    )
    print(
        f"  {btc_res['label']:8s}: "
        f"full-Sharpe={btc_res['full'].sharpe:+5.2f}  "  # type: ignore[attr-defined]
        f"full-MaxDD={btc_res['full'].max_dd:+6.2%}  "  # type: ignore[attr-defined]
        f"OOS Sharpe={btc_res['test'].sharpe:+.2f}  "  # type: ignore[attr-defined]
        f"OOS MaxDD={btc_res['test'].max_dd:+.2%}  "  # type: ignore[attr-defined]
        f"|corr|_avg={avg_corr_c:.2f}"
    )


if __name__ == "__main__":
    main()
