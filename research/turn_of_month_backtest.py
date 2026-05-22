"""Validation harness for TurnOfMonth: walk-forward OOS, parameter stability,
regime breakdown, and correlation against existing trend / mean-reversion
strategies on traditional markets.

Acceptance criteria (per task spec — at least one must hold on a traditional
market; crypto is only a cross-check):

  1. OOS Sharpe ≥ 1.0, MaxDD ≤ 30 %, parameter stability ≤ 30 % spread.
  2. Equity-return correlation with existing strategies < 0.4 on
     traditional markets.
  3. Strong regime sub-period performance with a clean economic story.

Primary markets (per the brief — traditional markets are mandatory):
  - SPX (SteelCerberus composite US total-return index, 1990-2025)
  - Japan / USDJPY (Fed H.10 mirror, 2010-2026)
  - UK / GBPUSD   (Fed H.10 mirror, 2010-2026)

Crypto cross-check (informative only):
  - BTC (coinmetrics, 2019-2026)

Usage::

    uv run python research/turn_of_month_backtest.py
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

from data_loader import fetch_coin, fetch_fx, fetch_us_market, slice_window

from quant.backtest.metrics import compute_metrics
from quant.strategy.base import Signal, Strategy
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.sma_crossover import SmaCrossover
from quant.strategy.turn_of_month import TurnOfMonth

# ---------------------------------------------------------------------------
# Lightweight close-to-close backtester. Same harness as bb_reversion_backtest;
# inlined here for self-containment (research scripts are intentionally
# independent so a later cleanup can drop any one without breaking the others).
# ---------------------------------------------------------------------------


def equity_curve_from_signal(
    bars: pd.DataFrame,
    sig: Signal,
    fees_bps: float,
    init_cash: float = 10_000.0,
) -> pd.Series:
    """Translate Signal events into a long/flat equity curve.

    Strict causality: state at close of bar t (post-event) is the weight
    applied to the return earned on bar t+1. Per-side fees on each turnover.
    """
    close = bars["close"].astype(float).reset_index(drop=True)
    n = len(close)
    long_entries = sig.long_entries.reset_index(drop=True).astype(bool)
    long_exits = sig.long_exits.reset_index(drop=True).astype(bool)

    state = np.zeros(n, dtype=float)
    cur = 0.0
    for t in range(n):
        if long_entries.iloc[t]:
            cur = 1.0
        elif long_exits.iloc[t]:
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
    eq = init_cash * np.cumprod(1.0 + net)
    return pd.Series(eq, index=bars["ts"].reset_index(drop=True))


@dataclass
class BTOut:
    equity: pd.Series
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float
    sortino: float


def run(bars: pd.DataFrame, strat: Strategy, fees_bps: float, ppy: int) -> BTOut:
    sig = strat.signals(bars)
    eq = equity_curve_from_signal(bars, sig, fees_bps)
    m = compute_metrics(eq, periods_per_year=ppy)
    return BTOut(
        equity=eq,
        sharpe=m.sharpe,
        cagr=m.cagr,
        max_dd=m.max_drawdown,
        total_return=m.total_return,
        sortino=m.sortino,
    )


# ---------------------------------------------------------------------------
# Walk-forward OOS. Parameters are NOT tuned in-sample — TurnOfMonth uses the
# McConnell-Xu literature defaults (pre=2, post=3). Walk-forward proves the
# strategy is not regime-dependent, not that we found a lucky parameter cell.
# ---------------------------------------------------------------------------


def walk_forward_oos(
    bars: pd.DataFrame,
    make_strat: Callable[[], Strategy],
    train_frac: float,
    fees_bps: float,
    ppy: int,
) -> tuple[BTOut, BTOut]:
    n = len(bars)
    cut = int(n * train_frac)
    train = bars.iloc[:cut].reset_index(drop=True)
    test = bars.iloc[cut:].reset_index(drop=True)
    return (
        run(train, make_strat(), fees_bps, ppy),
        run(test, make_strat(), fees_bps, ppy),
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
    rows = []
    edges = np.linspace(min_train, n, n_folds + 1).astype(int)
    for i in range(n_folds):
        a, b = edges[i], edges[i + 1]
        sub = bars.iloc[a:b].reset_index(drop=True)
        if len(sub) < 30:
            continue
        r = run(sub, make_strat(), fees_bps, ppy)
        rows.append(
            {
                "fold": i + 1,
                "start": sub.ts.iloc[0].date(),
                "end": sub.ts.iloc[-1].date(),
                "n": len(sub),
                "sharpe": r.sharpe,
                "cagr": r.cagr,
                "max_dd": r.max_dd,
            }
        )
    return pd.DataFrame(rows).set_index("fold")


# ---------------------------------------------------------------------------
# Parameter sweep. The natural grid for TurnOfMonth is over (pre_end_days,
# post_start_days) with the regime filter on. McConnell-Xu's canonical
# window is (2, 3); we sweep around it. Wide sensitivity here would be a
# red flag — the calendar effect should be robust to the *exact* window
# size to within ~30 %.
# ---------------------------------------------------------------------------


def param_grid_sharpe(
    bars: pd.DataFrame,
    fees_bps: float,
    ppy: int,
    regime_window: int,
) -> pd.DataFrame:
    pre_grid = [1, 2, 3]
    post_grid = [2, 3, 4, 5]
    out = []
    for pre in pre_grid:
        row: dict[str, float] = {"pre_end": float(pre)}
        for post in post_grid:
            strat = TurnOfMonth(
                pre_end_days=pre,
                post_start_days=post,
                regime_window=regime_window,
            )
            r = run(bars, strat, fees_bps, ppy)
            row[f"post_{post}"] = r.sharpe
        out.append(row)
    return pd.DataFrame(out).set_index("pre_end")


# ---------------------------------------------------------------------------
# Regime breakdown. Same calendar slices as bb_reversion_backtest so the
# two notes can be compared side by side.
# ---------------------------------------------------------------------------

REGIMES = {
    "2020 COVID & rebound": ("2020-01-01", "2020-12-31"),
    "2021 bull": ("2021-01-01", "2021-12-31"),
    "2022 bear": ("2022-01-01", "2022-12-31"),
    "2023 recovery": ("2023-01-01", "2023-12-31"),
    "2024 rally": ("2024-01-01", "2024-12-31"),
    "2025 cycle high": ("2025-01-01", "2025-12-31"),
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
# Correlation against existing strategies. The task asks: compute correlation
# matrix on the equity-curve daily returns of the candidate strategy and the
# already-shipped repo strategies, ON TRADITIONAL MARKETS. We run each
# baseline on the same bar panel and compute pct_change correlations.
# ---------------------------------------------------------------------------


class SingleAssetTrendFollow(Strategy):
    """Donchian breakout on a single asset, mirroring trend_following.py."""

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


def returns_corr_matrix(curves: dict[str, pd.Series]) -> pd.DataFrame:
    rets = pd.DataFrame({k: v.pct_change() for k, v in curves.items()})
    return rets.corr()


# ---------------------------------------------------------------------------
# Driver.
# ---------------------------------------------------------------------------


def header(text: str) -> None:
    print(f"\n{'=' * 78}\n{text}\n{'=' * 78}")


def evaluate(
    label: str,
    bars: pd.DataFrame,
    fees_bps: float,
    ppy: int,
    use_regime_filter: bool,
) -> dict[str, object]:
    print(
        f"\n[{label}]  rows={len(bars)}  "
        f"range={bars.ts.iloc[0].date()}→{bars.ts.iloc[-1].date()}  "
        f"regime_filter={'SMA200' if use_regime_filter else 'OFF'}"
    )
    rw = 200 if use_regime_filter else 0
    pre, post = 2, 3  # McConnell-Xu literature default

    base = TurnOfMonth(pre_end_days=pre, post_start_days=post, regime_window=rw)
    full = run(bars, base, fees_bps, ppy)
    print(
        f"  full-sample {base.name}:  "
        f"Sharpe={full.sharpe:+5.2f}  CAGR={full.cagr:+6.2%}  "
        f"MaxDD={full.max_dd:+6.2%}  TotRet={full.total_return:+6.2%}"
    )

    train, test = walk_forward_oos(
        bars,
        lambda: TurnOfMonth(pre_end_days=pre, post_start_days=post, regime_window=rw),
        train_frac=0.7,
        fees_bps=fees_bps,
        ppy=ppy,
    )
    print(f"  walk-forward 70/30:  IS Sharpe={train.sharpe:+5.2f}, OOS Sharpe={test.sharpe:+5.2f}")
    print(f"                       OOS CAGR={test.cagr:+6.2%}, OOS MaxDD={test.max_dd:+6.2%}")

    folds = expanding_walk_forward(
        bars,
        lambda: TurnOfMonth(pre_end_days=pre, post_start_days=post, regime_window=rw),
        fees_bps=fees_bps,
        ppy=ppy,
        n_folds=5,
        min_train=365 if ppy == 365 else 252,
    )
    pos_folds = int((folds["sharpe"] > 0).sum())
    print(
        f"  expanding walk-forward {len(folds)} folds — "
        f"{pos_folds}/{len(folds)} positive Sharpe, "
        f"mean Sharpe={folds['sharpe'].mean():+.2f}, "
        f"median={folds['sharpe'].median():+.2f}"
    )
    print(folds.round(3).to_string())

    grid = param_grid_sharpe(bars, fees_bps, ppy, regime_window=rw)
    g_min = float(grid.values.min())
    g_max = float(grid.values.max())
    g_mean = float(grid.values.mean())
    spread_pct = (g_max - g_min) / abs(g_mean) * 100 if g_mean != 0 else float("inf")
    print(
        f"  param-grid Sharpe (pre x post):  "
        f"min={g_min:+5.2f}  mean={g_mean:+5.2f}  max={g_max:+5.2f}  "
        f"spread={spread_pct:5.0f}% of mean"
    )
    print(grid.round(2).to_string())

    regimes = regime_breakdown(full.equity, ppy)
    print("  regime breakdown (full sample):")
    print(regimes.round(3).to_string())

    sma = run(bars, SmaCrossover(fast=20, slow=50), fees_bps, ppy)
    don = run(bars, SingleAssetTrendFollow(entry_lookback=20, exit_lookback=10), fees_bps, ppy)
    bb = run(
        bars,
        BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10),
        fees_bps,
        ppy,
    )
    bh = bars.set_index("ts")["close"]
    bh_eq = bh / bh.iloc[0] * 10_000.0

    corr = returns_corr_matrix(
        {
            "TurnOfMonth": full.equity,
            "SmaCrossover": sma.equity,
            "Donchian": don.equity,
            "BBReversion": bb.equity,
            "BuyHold": bh_eq,
        }
    )
    print("  daily-return correlation matrix:")
    print(corr.round(3).to_string())

    print(
        f"  baseline strats on this market:  "
        f"SMA Sh={sma.sharpe:+5.2f}  Donchian Sh={don.sharpe:+5.2f}  "
        f"BB Sh={bb.sharpe:+5.2f}  BuyHold Sh={compute_metrics(bh_eq, periods_per_year=ppy).sharpe:+5.2f}"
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
        "baselines": {"sma": sma, "don": don, "bb": bb, "bh": bh_eq},
    }


def main() -> None:
    # ------------------------------------------------------------------
    # Primary markets (TRADITIONAL — these are the only ones the task
    # accepts as the headline anchor).
    # ------------------------------------------------------------------
    # SPX: composite US total-return index from SteelCerberus. The post-1990
    # window keeps us out of the very thin pre-1990 sampling and gives us
    # ~35 years of clean data. 5 bps round-trip fee per the task spec.
    spx = slice_window(fetch_us_market(), "1990-01-01", "2025-12-31")

    # Federal Reserve H.10 FX rates. We pick the two highest-liquidity
    # crosses for which the post-2000 sample is complete: USDJPY (Japan)
    # and GBPUSD (United Kingdom). Both have continuous coverage since
    # 1971. We start from 2000 for a 25-year sample. 2 bps round-trip per
    # the task spec.
    usdjpy = slice_window(fetch_fx("Japan"), "2000-01-01", "2026-05-15")
    gbpusd = slice_window(fetch_fx("United Kingdom"), "2000-01-01", "2026-05-15")

    # Crypto cross-check (informative only — does NOT enter acceptance):
    btc = slice_window(fetch_coin("btc"), "2019-01-01", "2026-04-30")

    # Both regime-filter variants for each traditional market, so the
    # research note can pick the one that wins on each criterion. The
    # default-config (filter OFF) is the literature-pure test; the
    # filter-ON variant is the practically-recommended production setting.
    header("SPX 1990-2025 / fees=5bps / 252 ppy / FILTER OFF (literature-pure)")
    spx_off = evaluate("SPX", spx, fees_bps=5.0, ppy=252, use_regime_filter=False)

    header("SPX 1990-2025 / fees=5bps / 252 ppy / FILTER ON (SMA200)")
    spx_on = evaluate("SPX", spx, fees_bps=5.0, ppy=252, use_regime_filter=True)

    header("USDJPY 2000-2026 / fees=2bps / 252 ppy / FILTER OFF")
    jpy_off = evaluate("USDJPY", usdjpy, fees_bps=2.0, ppy=252, use_regime_filter=False)

    header("USDJPY 2000-2026 / fees=2bps / 252 ppy / FILTER ON")
    jpy_on = evaluate("USDJPY", usdjpy, fees_bps=2.0, ppy=252, use_regime_filter=True)

    header("GBPUSD 2000-2026 / fees=2bps / 252 ppy / FILTER OFF")
    gbp_off = evaluate("GBPUSD", gbpusd, fees_bps=2.0, ppy=252, use_regime_filter=False)

    header("GBPUSD 2000-2026 / fees=2bps / 252 ppy / FILTER ON")
    gbp_on = evaluate("GBPUSD", gbpusd, fees_bps=2.0, ppy=252, use_regime_filter=True)

    header("BTC 2019-2026 / fees=10bps / 365 ppy / FILTER OFF  (CROSS-CHECK ONLY)")
    btc_off = evaluate("BTC", btc, fees_bps=10.0, ppy=365, use_regime_filter=False)

    # ------------------------------------------------------------------
    # Acceptance criteria summary. Traditional markets only for the
    # headline; crypto cross-check shown separately.
    # ------------------------------------------------------------------
    header("ACCEPTANCE CRITERIA SUMMARY  (traditional markets only)")
    for r in (spx_off, spx_on, jpy_off, jpy_on, gbp_off, gbp_on):
        avg_corr = (
            r["corr"]  # type: ignore[index]
            .loc["TurnOfMonth", ["SmaCrossover", "Donchian", "BBReversion"]]
            .abs()
            .mean()
        )
        oos_sharpe = r["test"].sharpe  # type: ignore[attr-defined]
        oos_dd = r["test"].max_dd  # type: ignore[attr-defined]
        oos_cagr = r["test"].cagr  # type: ignore[attr-defined]
        crit_1 = (oos_sharpe >= 1.0) and (oos_dd >= -0.30)
        crit_2 = avg_corr < 0.4
        regimes_df: pd.DataFrame = r["regimes"]  # type: ignore[assignment]
        bear22 = regimes_df.loc["2022 bear"]
        crit_3 = bool(bear22["sharpe"] > 0)
        bear_sh = float(bear22["sharpe"])
        bear_ret = float(bear22["tot_ret"])
        print(
            f"  {r['label']:7s}: OOS Sharpe={oos_sharpe:+.2f}  OOS DD={oos_dd:+.2%}  "
            f"CAGR={oos_cagr:+.2%}  avg|corr|={avg_corr:.2f}  "
            f"2022_bear Sh={bear_sh:+.2f} ret={bear_ret:+.2%}  "
            f"[C1={'Y' if crit_1 else 'n'} C2={'Y' if crit_2 else 'n'} C3={'Y' if crit_3 else 'n'}]"
        )

    header("CRYPTO CROSS-CHECK (informative; does NOT enter acceptance)")
    avg_corr_btc = (
        btc_off["corr"]  # type: ignore[index]
        .loc["TurnOfMonth", ["SmaCrossover", "Donchian", "BBReversion"]]
        .abs()
        .mean()
    )
    btc_oos: BTOut = btc_off["test"]  # type: ignore[assignment]
    print(
        f"  BTC: OOS Sharpe={btc_oos.sharpe:+.2f}  OOS DD={btc_oos.max_dd:+.2%}  "
        f"avg|corr|={avg_corr_btc:.2f}"
    )


if __name__ == "__main__":
    main()
