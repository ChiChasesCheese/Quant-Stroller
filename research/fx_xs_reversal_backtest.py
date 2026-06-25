"""Validation harness for FXXSReversal.

Strict acceptance gates (per the 2026-06 brief — gate (I) one-of, with gate (II) all):
  (I.1) basket 5-fold OOS Sharpe >= 1.0, worst fold >= 0, MaxDD <= 30%.
  (I.2) basket OOS Sharpe >= 0.5 (net of cost) AND corr < 0.4 with existing book.
  (II)  not single-ticker pick, survives 2x cost, 2022 positive if claimed defensive,
        no blacklisted tickers as primary anchor, worst fold not catastrophic.

This file produces the numbers; verdict happens in the research note.

Usage::

    uv run python research/fx_xs_reversal_backtest.py
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from data_loader import (  # type: ignore[import-not-found]
    SNB_PEG_END,
    SNB_PEG_START,
    fetch_coin,
    fetch_fx_panel,
)

from quant.strategy.bb_reversion import BBReversion
from quant.strategy.fx_xs_reversal import FXXSReversal
from quant.strategy.sma_crossover import SmaCrossover

# Brief: forex 2bps double-sided -> the per-bar cost we apply to *turnover*
# is 2 bps per unit of |Δweight| swung. Doubling for the robustness check.
FX_COST_BPS = 2.0
TRADING_DAYS = 252.0


# ---------------------------------------------------------------------------
# Long-short PnL accumulation for an FX panel
# ---------------------------------------------------------------------------


def long_foreign_returns(panel: pd.DataFrame) -> pd.DataFrame:
    """Simple-return of a long-foreign position vs USD.

    panel.close = foreign per USD (H.10 convention). Long-foreign appreciates
    when ``close`` falls, so r_long_foreign = close_{t-1}/close_t - 1.
    """
    # pct_change of (1/close) is mechanically equivalent. fill_method=None
    # avoids the pad-NaN default that pandas warns about and keeps gaps as gaps.
    return -panel.pct_change(fill_method=None)


def apply_snb_blackout(panel: pd.DataFrame) -> pd.DataFrame:
    """Blank Switzerland inside the SNB 1.20 floor band — the zero-vol band
    fakes a perfect mean-revert signal and the Jan 2015 break is a single
    impulse that drives any reversal strategy's whole sample if not excised."""
    if "Switzerland" not in panel.columns:
        return panel
    out = panel.copy()
    band = (out.index >= SNB_PEG_START) & (out.index <= SNB_PEG_END)
    out.loc[band, "Switzerland"] = np.nan
    return out


def backtest_ls(
    panel: pd.DataFrame,
    weights: pd.DataFrame,
    cost_bps: float = FX_COST_BPS,
) -> dict[str, pd.Series]:
    """Run a dollar-neutral PnL accumulation on (panel, weights).

    Causality:
      - weights[t] are *computed* from panel[: t] (factor inside).
      - We execute at end of t, so the realized return on bar t is the
        forward return r[t+1] times w[t]. Equivalently: traded weights are
        ``weights.shift(1)`` and PnL_t = traded_w_t · r_t.
      - Costs: per-bar turnover = sum(|traded_w_t - traded_w_{t-1}|), and
        the cost in returns is turnover * cost_bps / 1e4.

    Returns a dict with: ``equity`` (level), ``ret_gross``, ``ret_net``,
    ``turnover``, ``gross_exposure``.
    """
    if not panel.index.equals(weights.index):
        raise ValueError("panel and weights must share the same index")
    if list(panel.columns) != list(weights.columns):
        raise ValueError("panel and weights must share the same columns")

    r = long_foreign_returns(panel)
    traded_w = weights.shift(1).fillna(0.0)
    # On days a currency is NaN-returned (missing close), zero out that leg —
    # we couldn't have traded it. Other legs still contribute.
    r_filled = r.fillna(0.0)
    gross = (traded_w * r_filled).sum(axis=1)

    turnover = traded_w.diff().abs().sum(axis=1).fillna(traded_w.abs().sum(axis=1))
    cost = turnover * cost_bps / 1e4
    net = gross - cost

    equity = (1.0 + net).cumprod()
    return {
        "equity": equity,
        "ret_gross": gross,
        "ret_net": net,
        "turnover": turnover,
        "gross_exposure": traded_w.abs().sum(axis=1),
    }


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------


@dataclass
class Stats:
    sharpe: float
    sortino: float
    max_dd: float
    cagr: float
    total_return: float
    n_obs: int
    avg_gross: float
    avg_turnover: float

    def as_row(self) -> dict[str, float | int]:
        return {
            "Sharpe": self.sharpe,
            "Sortino": self.sortino,
            "MaxDD": self.max_dd,
            "CAGR": self.cagr,
            "TotalRet": self.total_return,
            "N": self.n_obs,
            "AvgGross": self.avg_gross,
            "AvgTurnover": self.avg_turnover,
        }


def compute_stats(ret: pd.Series, gross_exposure: pd.Series, turnover: pd.Series) -> Stats:
    r = ret.dropna()
    if len(r) < 30 or r.std(ddof=0) == 0:
        return Stats(
            sharpe=float("nan"),
            sortino=float("nan"),
            max_dd=float("nan"),
            cagr=float("nan"),
            total_return=float("nan"),
            n_obs=len(r),
            avg_gross=float(gross_exposure.mean()),
            avg_turnover=float(turnover.mean()),
        )
    ann = TRADING_DAYS
    mu = r.mean() * ann
    sd = r.std(ddof=0) * np.sqrt(ann)
    sharpe = float(mu / sd)
    downside = r[r < 0].std(ddof=0) * np.sqrt(ann)
    sortino = float(mu / downside) if downside > 0 else float("nan")
    eq = (1.0 + r).cumprod()
    peak = eq.cummax()
    max_dd = float((eq / peak - 1.0).min())
    n_years = len(r) / ann
    cagr = float(eq.iloc[-1] ** (1.0 / n_years) - 1.0) if n_years > 0 else float("nan")
    total_return = float(eq.iloc[-1] - 1.0)
    return Stats(
        sharpe=sharpe,
        sortino=sortino,
        max_dd=max_dd,
        cagr=cagr,
        total_return=total_return,
        n_obs=len(r),
        avg_gross=float(gross_exposure.loc[r.index].mean()),
        avg_turnover=float(turnover.loc[r.index].mean()),
    )


# ---------------------------------------------------------------------------
# Walk-forward / fold splits
# ---------------------------------------------------------------------------


def split_70_30(index: pd.DatetimeIndex) -> tuple[slice, slice]:
    n = len(index)
    cut = int(n * 0.70)
    return slice(0, cut), slice(cut, n)


def expanding_5_fold(index: pd.DatetimeIndex) -> list[tuple[slice, slice]]:
    """Expanding-window 5-fold: fold k's *test* slice is the k-th 20% chunk
    and the *train* slice is everything before it. With no tuning train is
    informational only. Returns (train, test) per fold; we report test Sharpe."""
    n = len(index)
    bounds = [int(n * f / 5) for f in range(6)]  # 0, 20%, 40%, 60%, 80%, 100%
    out: list[tuple[slice, slice]] = []
    for k in range(1, 6):
        train = slice(0, bounds[k - 1])
        test = slice(bounds[k - 1], bounds[k])
        out.append((train, test))
    return out


# ---------------------------------------------------------------------------
# Cross-asset correlation matrix vs existing strategies
# ---------------------------------------------------------------------------


def _equity_from_long_only_signal(
    close: pd.Series,
    long_entries: pd.Series,
    long_exits: pd.Series,
    cost_bps: float,
) -> pd.Series:
    """Simple long-only PnL with causal exec shift (same convention as bb_reversion_backtest)."""
    n = len(close)
    le = long_entries.to_numpy()
    lx = long_exits.to_numpy()
    state = np.zeros(n, dtype=float)
    cur = 0.0
    for t in range(n):
        if le[t]:
            cur = 1.0
        elif lx[t]:
            cur = 0.0
        state[t] = cur
    w = np.empty(n, dtype=float)
    w[0] = 0.0
    w[1:] = state[:-1]
    rets = close.pct_change().fillna(0.0).to_numpy()
    pnl = w * rets
    fee = cost_bps / 1e4
    turn = np.zeros(n)
    turn[0] = abs(w[0])
    turn[1:] = np.abs(np.diff(w))
    cost = turn * fee
    net = pnl - cost
    return pd.Series(net, index=close.index, name="ret")


def existing_strategy_returns(start: str, end: str) -> dict[str, pd.Series]:
    """Run BBReversion (on BTC) and SmaCrossover (on BTC, ETH) over the
    requested window, return daily *net* returns indexed by ts.

    The objective is a correlation snapshot, not a fresh validation of those
    strategies, so we pick the most accessible reference universe (BTC + ETH)
    and the literature-default parameters used in their tests.
    """
    out: dict[str, pd.Series] = {}
    for coin, label in [("btc", "BTC"), ("eth", "ETH")]:
        bars = fetch_coin(coin)
        mask = (bars["ts"] >= pd.Timestamp(start, tz="UTC")) & (
            bars["ts"] <= pd.Timestamp(end, tz="UTC")
        )
        bars = bars.loc[mask].reset_index(drop=True)
        if len(bars) < 250:
            continue
        close = bars["close"].astype(float).reset_index(drop=True)
        close.index = bars["ts"]

        sma = SmaCrossover(fast=20, slow=50)
        sig = sma.signals(bars)
        out[f"sma_crossover_{label}"] = _equity_from_long_only_signal(
            close, sig.long_entries, sig.long_exits, cost_bps=10.0
        )

        bb = BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10)
        sig = bb.signals(bars)
        out[f"bb_reversion_{label}"] = _equity_from_long_only_signal(
            close, sig.long_entries, sig.long_exits, cost_bps=10.0
        )
    return out


def correlation_matrix(fx_ret: pd.Series, others: dict[str, pd.Series]) -> pd.DataFrame:
    rows = []
    for name, r in others.items():
        merged = pd.concat([fx_ret.rename("fx"), r.rename("other")], axis=1).dropna()
        if len(merged) < 100:
            rows.append({"strategy": name, "n": len(merged), "corr": float("nan")})
            continue
        corr = float(merged["fx"].corr(merged["other"]))
        rows.append({"strategy": name, "n": len(merged), "corr": corr})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Main driver
# ---------------------------------------------------------------------------


def print_header(s: str) -> None:
    print()
    print("=" * len(s))
    print(s)
    print("=" * len(s))


def run(
    panel_start: str = "1973-01-01",
    panel_end: str = "2026-06-18",
) -> None:
    print_header("FXXSReversal validation harness")
    panel_full = fetch_fx_panel()
    panel = panel_full.loc[
        (panel_full.index >= pd.Timestamp(panel_start, tz="UTC"))
        & (panel_full.index <= pd.Timestamp(panel_end, tz="UTC"))
    ].copy()
    panel = apply_snb_blackout(panel)
    print(f"\nFX universe: {list(panel.columns)}")
    print(f"Date range: {panel.index[0].date()} -> {panel.index[-1].date()}")
    print(f"Panel shape: {panel.shape}")

    # --- Baseline run with default params ---
    print_header("Full-sample baseline (lookback=5, hp=5, q=0.30)")
    strat = FXXSReversal(lookback=5, holding_period=5, quantile=0.30)
    w = strat.target_weights(panel)
    res = backtest_ls(panel, w, cost_bps=FX_COST_BPS)
    s = compute_stats(res["ret_net"], res["gross_exposure"], res["turnover"])
    print(pd.Series(s.as_row()).round(4).to_string())

    # --- 70/30 split ---
    print_header("70/30 split (no tuning -> train/test both informational)")
    train, test = split_70_30(panel.index)
    rows = []
    for label, sl in [("Train70", train), ("Test30", test)]:
        s = compute_stats(
            res["ret_net"].iloc[sl],
            res["gross_exposure"].iloc[sl],
            res["turnover"].iloc[sl],
        )
        rows.append({"split": label, **s.as_row()})
    print(pd.DataFrame(rows).round(4).to_string(index=False))

    # --- 5-fold expanding-window OOS ---
    print_header("5-fold expanding-window (test slices reported)")
    fold_rows = []
    for k, (_tr, te) in enumerate(expanding_5_fold(panel.index), start=1):
        s = compute_stats(
            res["ret_net"].iloc[te],
            res["gross_exposure"].iloc[te],
            res["turnover"].iloc[te],
        )
        start_dt = panel.index[te.start].date()
        end_dt = panel.index[te.stop - 1].date()
        fold_rows.append({"fold": k, "start": start_dt, "end": end_dt, **s.as_row()})
    fold_df = pd.DataFrame(fold_rows)
    print(fold_df.round(4).to_string(index=False))
    worst = fold_df["Sharpe"].min()
    mean_fold = fold_df["Sharpe"].mean()
    print(f"\nFold-Sharpe summary: mean={mean_fold:.3f}, worst={worst:.3f}")

    # --- Regime decomposition ---
    print_header("Regime sub-period breakdown")
    regimes: list[tuple[str, str, str]] = [
        ("2008_GFC", "2007-07-01", "2009-06-30"),
        ("2020_2021_COVID", "2020-01-01", "2021-12-31"),
        ("2022_rate_bear", "2022-01-01", "2022-12-31"),
        ("2023_2025", "2023-01-01", "2025-12-31"),
        ("1980s_Volcker", "1980-01-01", "1989-12-31"),
        ("1990s_StrongUSD", "1995-01-01", "1999-12-31"),
    ]
    reg_rows = []
    for label, start, end in regimes:
        mask = (panel.index >= pd.Timestamp(start, tz="UTC")) & (
            panel.index <= pd.Timestamp(end, tz="UTC")
        )
        if mask.sum() < 50:
            continue
        s = compute_stats(
            res["ret_net"].loc[mask],
            res["gross_exposure"].loc[mask],
            res["turnover"].loc[mask],
        )
        reg_rows.append({"regime": label, "start": start, "end": end, **s.as_row()})
    print(pd.DataFrame(reg_rows).round(4).to_string(index=False))

    # --- Cost robustness: 2x cost ---
    print_header("Cost robustness (2x = 4bps per unit turnover)")
    res_2x = backtest_ls(panel, w, cost_bps=2 * FX_COST_BPS)
    rows = []
    for label, ret in [
        ("Gross (no cost)", res["ret_gross"]),
        ("1x cost (2bps)", res["ret_net"]),
        ("2x cost (4bps)", res_2x["ret_net"]),
    ]:
        s = compute_stats(ret, res["gross_exposure"], res["turnover"])
        rows.append({"variant": label, **s.as_row()})
    print(pd.DataFrame(rows).round(4).to_string(index=False))

    # --- Parameter stability ---
    print_header("Parameter stability sweep (full-sample net Sharpe)")
    grid_rows = []
    for lookback in (3, 5, 7, 10):
        for hp in (3, 5, 10):
            for q in (0.20, 0.30, 0.40):
                strat_g = FXXSReversal(lookback=lookback, holding_period=hp, quantile=q)
                w_g = strat_g.target_weights(panel)
                r_g = backtest_ls(panel, w_g, cost_bps=FX_COST_BPS)
                s = compute_stats(r_g["ret_net"], r_g["gross_exposure"], r_g["turnover"])
                grid_rows.append(
                    {"lookback": lookback, "hp": hp, "q": q, "Sharpe": s.sharpe, "MaxDD": s.max_dd}
                )
    grid_df = pd.DataFrame(grid_rows)
    print(grid_df.round(3).to_string(index=False))
    best = grid_df.loc[grid_df["Sharpe"].idxmax()]
    print(f"\nBest cell: {best.to_dict()}")
    near_best = grid_df[
        (grid_df["lookback"].between(best["lookback"] - 2, best["lookback"] + 2))
        & (grid_df["hp"].between(best["hp"] - 2, best["hp"] + 2))
    ]
    print(
        f"Neighbour-cell Sharpe range: {near_best['Sharpe'].min():.3f} .. {near_best['Sharpe'].max():.3f}"
        f"  (best={best['Sharpe']:.3f}, dispersion={1 - near_best['Sharpe'].min() / best['Sharpe']:.0%})"
    )

    # --- Correlation vs existing book ---
    print_header("Daily-return correlation vs existing strategies (overlap window)")
    # Overlap window with crypto reference: 2018-01-01 -> 2026-06-18
    ret_for_corr = res["ret_net"].copy()
    ret_for_corr.index = panel.index
    others = existing_strategy_returns("2018-01-01", "2026-06-18")
    if others:
        # align indices: the existing strategies are daily, FX is daily — both UTC
        corr_df = correlation_matrix(ret_for_corr, others)
        print(corr_df.round(4).to_string(index=False))
    else:
        print("(no overlap reference strategies could be computed)")

    # --- Per-currency contribution (audit headline isn't single-ticker pick) ---
    print_header("Per-currency contribution to basket PnL (full-sample, net)")
    r_panel = long_foreign_returns(panel)
    contrib = (w.shift(1).fillna(0.0)) * r_panel.fillna(0.0)
    contrib_total = contrib.sum(axis=0)
    contrib_sharpe = (
        contrib.mean(axis=0) / contrib.std(axis=0, ddof=0).replace(0, np.nan)
    ) * np.sqrt(TRADING_DAYS)
    print(
        pd.DataFrame(
            {
                "TotalRetContrib": contrib_total,
                "PerLegSharpe": contrib_sharpe,
            }
        )
        .sort_values("TotalRetContrib", ascending=False)
        .round(4)
        .to_string()
    )
    # If any single currency drives > 50% of total return, headline is single-pick.
    headline_pick_share = contrib_total.abs() / contrib_total.abs().sum()
    print(
        f"\nMax single-currency share of |contribution|: {headline_pick_share.max():.1%}"
        f"  (top currency: {headline_pick_share.idxmax()})"
    )

    # --- Multiple-testing self-check ---
    print_header("Multiple-testing self-check (per brief)")
    n_grid = len(grid_df)
    print(f"Grid cells searched: {n_grid} (lookback x hp x quantile).")
    print(
        "Headline is the DEFAULT cell (lookback=5, hp=5, q=0.30) chosen on prior"
        " grounds, not the in-sample optimum."
    )
    default_row = grid_df[
        (grid_df["lookback"] == 5) & (grid_df["hp"] == 5) & (grid_df["q"] == 0.30)
    ].iloc[0]
    print(f"Default-cell Sharpe: {default_row['Sharpe']:.3f}")
    print(f"Best-cell Sharpe:    {best['Sharpe']:.3f}")
    print(
        f"Optimism premium of best-over-default: {best['Sharpe'] - default_row['Sharpe']:+.3f}"
        " (this is the haircut to apply when interpreting the in-sample optimum)."
    )


if __name__ == "__main__":
    run()
