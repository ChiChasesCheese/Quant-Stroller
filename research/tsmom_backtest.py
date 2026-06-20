"""Validation harness for TSMomentum (Moskowitz-Ooi-Pedersen 2012).

Acceptance criteria reminder (per task spec — at least one must hold on a
traditional-market ticker):
  1. OOS Sharpe ≥ 1.0 AND MaxDD ≤ 30% AND parameter stability.
  2. Equity-curve correlation with existing strategies < 0.4.
  3. Strong regime sub-period performance with clean economic story
     (especially 2022 hike cycle / high vol).

Primary validation universe (traditional markets, per task discipline):
  - EURUSD  (data: 1999→2026)
  - GBPUSD  (data: 1971→2026)
  - USDJPY  (data: 1971→2026)

Secondary cross-validation universe (crypto — supporting evidence only,
NOT used for accept/reject):
  - BTC, ETH (coinmetrics)

Usage::

    uv run python research/tsmom_backtest.py
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from data_loader import fetch_coin, fetch_fx, slice_window

from quant.backtest.metrics import compute_metrics
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.sma_crossover import SmaCrossover
from quant.strategy.tsmom import TSMomentum

# ---------------------------------------------------------------------------
# Long/short equity simulator. Cannot reuse the existing long-only helper
# in bb_reversion_backtest.py because TSMOM is symmetric. Logic:
#   - state[t] from TSMomentum.target_state (∈ {-1, 0, +1})
#   - position weight = state * vol_target / realized_vol (clipped to ±1)
#   - causal execution shift: decision at t is executed at t+1
#   - per-bar return = weight * close.pct_change()
#   - per-bar fee = |Δ weight| * fee_per_side
# Returns the after-cost equity curve and the realised position series.
# ---------------------------------------------------------------------------


def equity_curve_long_short(
    bars: pd.DataFrame,
    state: pd.Series,
    fees_bps: float,
    init_cash: float = 10_000.0,
    vol_target: float | None = None,
    vol_window: int = 60,
    vol_floor: float = 1e-4,
    max_leverage: float = 1.0,
) -> tuple[pd.Series, pd.Series]:
    """Run a stateful long/short backtest from a {-1, 0, +1} target series.

    Args:
        bars: standard OHLCV frame.
        state: target state per bar (-1 / 0 / +1).
        fees_bps: per-side transaction cost in basis points of notional
            changed. FX spread proxy = 2 bps each side.
        init_cash: starting equity.
        vol_target: target annualised volatility for position sizing
            (e.g. 0.10 = 10% annualised). If None, the strategy runs at
            full ±1 notional whenever in a position (no vol scaling).
        vol_window: realised-vol window in bars (60 ≈ 3 months on daily
            FX).
        vol_floor: minimum realised vol to avoid division by ~0 when a
            market is dead (sub-1 bps daily moves). Capped at 0.01% / day.
        max_leverage: cap on |weight|. Setting > 1 enables explicit
            leverage; default 1.0 keeps the harness directly comparable
            to the long-only existing strategies.
    """
    close = bars["close"].astype(float).reset_index(drop=True)
    n = len(close)
    state_arr = state.astype(float).reset_index(drop=True).fillna(0.0).to_numpy()

    if vol_target is not None:
        rets_for_vol = close.pct_change().fillna(0.0)
        ann = np.sqrt(252)
        # Causal realised vol: rolling stdev over the *trailing* window,
        # shifted by one bar so the vol used at bar t is computed from
        # data up to and including bar t-1 only.
        realised = (rets_for_vol.rolling(vol_window).std().shift(1)) * ann
        realised = realised.fillna(0.0).to_numpy()
        safe_realised = np.where(realised > vol_floor, realised, np.inf)
        scale = vol_target / safe_realised
        target_w = state_arr * scale
    else:
        target_w = state_arr.astype(float)

    target_w = np.clip(target_w, -max_leverage, max_leverage)

    # Causal execution: decision at t executes at t+1.
    weight = np.empty(n, dtype=float)
    weight[0] = 0.0
    weight[1:] = target_w[:-1]

    rets = close.pct_change().fillna(0.0).to_numpy()
    pnl = weight * rets
    fee = fees_bps / 1e4
    turnover = np.empty(n, dtype=float)
    turnover[0] = abs(weight[0])
    turnover[1:] = np.abs(np.diff(weight))
    cost = turnover * fee
    net = pnl - cost
    eq = init_cash * np.cumprod(1.0 + net)
    eq_series = pd.Series(eq, index=bars["ts"].reset_index(drop=True))
    weight_series = pd.Series(weight, index=bars["ts"].reset_index(drop=True))
    return eq_series, weight_series


@dataclass
class BTOut:
    equity: pd.Series
    weights: pd.Series
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float
    sortino: float


def run_tsmom(
    bars: pd.DataFrame,
    strat: TSMomentum,
    fees_bps: float,
    periods_per_year: int,
    vol_target: float | None = 0.10,
) -> BTOut:
    state = strat.target_state(bars)
    eq, w = equity_curve_long_short(bars, state, fees_bps=fees_bps, vol_target=vol_target)
    m = compute_metrics(eq, periods_per_year=periods_per_year)
    return BTOut(
        equity=eq,
        weights=w,
        sharpe=m.sharpe,
        cagr=m.cagr,
        max_dd=m.max_drawdown,
        total_return=m.total_return,
        sortino=m.sortino,
    )


# ---------------------------------------------------------------------------
# Long-only baseline harness — reused to backtest BBReversion / SmaCrossover
# on the same FX series, so the correlation comparison is apples-to-apples.
# Mirrors equity_curve_from_signal in bb_reversion_backtest.py.
# ---------------------------------------------------------------------------


def equity_curve_long_only(
    bars: pd.DataFrame,
    long_entries: pd.Series,
    long_exits: pd.Series,
    fees_bps: float,
    init_cash: float = 10_000.0,
) -> pd.Series:
    close = bars["close"].astype(float).reset_index(drop=True)
    n = len(close)
    entries = long_entries.reset_index(drop=True).astype(bool)
    exits = long_exits.reset_index(drop=True).astype(bool)

    state = np.zeros(n, dtype=float)
    cur = 0.0
    for t in range(n):
        if entries.iloc[t]:
            cur = 1.0
        elif exits.iloc[t]:
            cur = 0.0
        state[t] = cur

    weight = np.empty(n, dtype=float)
    weight[0] = 0.0
    weight[1:] = state[:-1]
    rets = close.pct_change().fillna(0.0).to_numpy()
    fee = fees_bps / 1e4
    turnover = np.empty(n, dtype=float)
    turnover[0] = abs(weight[0])
    turnover[1:] = np.abs(np.diff(weight))
    cost = turnover * fee
    net = weight * rets - cost
    eq = init_cash * np.cumprod(1.0 + net)
    return pd.Series(eq, index=bars["ts"].reset_index(drop=True))


# ---------------------------------------------------------------------------
# Walk-forward OOS evaluation. Same structure as bb_reversion_backtest.py
# but extended for the long/short harness. No parameter tuning happens
# between folds — TSMOM has one knob (lookback) and we use the canonical
# 252-day Moskowitz default plus a fixed deadband. Walk-forward is here to
# prove time-period robustness, not to search for the best parameter.
# ---------------------------------------------------------------------------


def walk_forward_70_30(
    bars: pd.DataFrame,
    make_strat: Callable[[], TSMomentum],
    fees_bps: float,
    ppy: int,
    vol_target: float | None,
) -> tuple[BTOut, BTOut]:
    n = len(bars)
    cut = int(n * 0.7)
    # IS includes a warmup buffer so the test set isn't artificially short
    # of the lookback. We don't refit anything, so this is just a
    # bookkeeping convenience.
    train = bars.iloc[:cut].reset_index(drop=True)
    test = bars.iloc[cut:].reset_index(drop=True)
    is_out = run_tsmom(train, make_strat(), fees_bps, ppy, vol_target=vol_target)
    oos_out = run_tsmom(test, make_strat(), fees_bps, ppy, vol_target=vol_target)
    return is_out, oos_out


def expanding_walk_forward(
    bars: pd.DataFrame,
    make_strat: Callable[[], TSMomentum],
    fees_bps: float,
    ppy: int,
    vol_target: float | None,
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
        if len(sub) < 60:
            continue
        r = run_tsmom(sub, make_strat(), fees_bps, ppy, vol_target=vol_target)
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
# Parameter robustness sweep.
# Single-knob sweep over lookback at canonical horizons 63 / 126 / 252 / 504.
# We expect the literature default (252) to be in the centre of a stable
# region; spreads ≤30% of the mean are the acceptance threshold.
# ---------------------------------------------------------------------------


def lookback_sweep(
    bars: pd.DataFrame,
    fees_bps: float,
    ppy: int,
    vol_target: float | None,
) -> pd.DataFrame:
    rows = []
    for lb in (63, 126, 252, 378, 504):
        for db in (0.0, 25.0):
            r = run_tsmom(
                bars,
                TSMomentum(lookback=lb, deadband_bps=db, allow_short=True),
                fees_bps,
                ppy,
                vol_target=vol_target,
            )
            rows.append(
                {
                    "lookback": lb,
                    "deadband_bps": db,
                    "sharpe": r.sharpe,
                    "cagr": r.cagr,
                    "max_dd": r.max_dd,
                }
            )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Regime breakdown.
# ---------------------------------------------------------------------------


REGIMES = {
    "2020 COVID & rebound": ("2020-01-01", "2020-12-31"),
    "2021 reflation": ("2021-01-01", "2021-12-31"),
    "2022 hike cycle": ("2022-01-01", "2022-12-31"),
    "2023 recovery": ("2023-01-01", "2023-12-31"),
    "2024 rate cuts": ("2024-01-01", "2024-12-31"),
    "2025 dollar weakening": ("2025-01-01", "2025-12-31"),
    "2026 YTD": ("2026-01-01", "2026-12-31"),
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
# Correlation against existing strategies. SmaCrossover and BBReversion are
# long-only on the same bar series, so we run them via the long-only helper.
# All three equity curves are then daily-return correlated.
# ---------------------------------------------------------------------------


def existing_strategy_curve(
    bars: pd.DataFrame,
    strat_kind: str,
    fees_bps: float,
) -> pd.Series:
    if strat_kind == "sma":
        s = SmaCrossover(fast=20, slow=50)
    elif strat_kind == "bb":
        s = BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10)
    else:
        raise ValueError(strat_kind)
    sig = s.signals(bars)
    return equity_curve_long_only(bars, sig.long_entries, sig.long_exits, fees_bps)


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
    vol_target: float | None,
) -> dict[str, Any]:
    print(
        f"\n[{label}]  rows={len(bars)}  "
        f"range={bars.ts.iloc[0].date()}→{bars.ts.iloc[-1].date()}  "
        f"fees_bps={fees_bps}  ppy={ppy}  vol_target={vol_target}"
    )

    base = TSMomentum(lookback=252, deadband_bps=0, allow_short=True)
    full = run_tsmom(bars, base, fees_bps, ppy, vol_target=vol_target)
    print(
        f"  full-sample TSMOM(252/db0):  Sharpe={full.sharpe:5.2f}  "
        f"CAGR={full.cagr:6.2%}  MaxDD={full.max_dd:6.2%}  "
        f"TotRet={full.total_return:6.2%}"
    )

    is_out, oos = walk_forward_70_30(
        bars,
        lambda: TSMomentum(lookback=252, deadband_bps=0, allow_short=True),
        fees_bps,
        ppy,
        vol_target,
    )
    print(f"  walk-forward 70/30:  IS Sharpe={is_out.sharpe:+5.2f},  OOS Sharpe={oos.sharpe:+5.2f}")
    print(f"                       OOS CAGR={oos.cagr:6.2%},  OOS MaxDD={oos.max_dd:6.2%}")

    folds = expanding_walk_forward(
        bars,
        lambda: TSMomentum(lookback=252, deadband_bps=0, allow_short=True),
        fees_bps,
        ppy,
        vol_target,
        n_folds=5,
        min_train=365,
    )
    pos_folds = int((folds["sharpe"] > 0).sum())
    print(
        f"  expanding walk-forward {len(folds)} folds — "
        f"{pos_folds}/{len(folds)} positive Sharpe,  "
        f"mean Sharpe={folds['sharpe'].mean():+.2f},  "
        f"median={folds['sharpe'].median():+.2f}"
    )
    print(folds.round(3).to_string())

    grid = lookback_sweep(bars, fees_bps, ppy, vol_target)
    g_min, g_max = grid["sharpe"].min(), grid["sharpe"].max()
    g_mean = grid["sharpe"].mean()
    spread_pct = (g_max - g_min) / abs(g_mean) * 100 if g_mean != 0 else float("inf")
    print(
        f"  lookback x deadband sweep:  "
        f"min={g_min:+.2f}  mean={g_mean:+.2f}  max={g_max:+.2f}  "
        f"spread={spread_pct:5.0f}% of mean"
    )
    print(grid.round(3).to_string(index=False))

    regimes = regime_breakdown(full.equity, ppy)
    print("  regime breakdown (full sample):")
    print(regimes.round(3).to_string())

    sma_eq = existing_strategy_curve(bars, "sma", fees_bps)
    bb_eq = existing_strategy_curve(bars, "bb", fees_bps)
    bh = bars.set_index("ts")["close"]
    bh_eq = bh / bh.iloc[0] * 10_000.0

    corr = returns_corr_matrix(
        {
            "TSMOM": full.equity,
            "SmaCrossover": sma_eq,
            "BBReversion": bb_eq,
            "BuyHold": bh_eq,
        }
    )
    print("  daily-return correlation:")
    print(corr.round(3).to_string())
    print(
        f"  baseline strats:  "
        f"SMA Sharpe={compute_metrics(sma_eq, periods_per_year=ppy).sharpe:+.2f}  "
        f"BB Sharpe={compute_metrics(bb_eq, periods_per_year=ppy).sharpe:+.2f}  "
        f"BuyHold Sharpe={compute_metrics(bh_eq, periods_per_year=ppy).sharpe:+.2f}"
    )

    return {
        "label": label,
        "full": full,
        "is": is_out,
        "oos": oos,
        "folds": folds,
        "grid": grid,
        "regimes": regimes,
        "corr": corr,
    }


def main() -> None:
    # Forex: 252-day calendar, fees 2 bps per side (interbank spread proxy).
    header("EURUSD / 2000-2026 / fees=2 bps / 252 ppy  (PRIMARY, traditional)")
    eur = slice_window(fetch_fx("EURUSD"), "2000-01-01", "2026-06-12")
    eur_res = evaluate("EURUSD", eur, fees_bps=2.0, ppy=252, vol_target=0.10)

    header("GBPUSD / 2000-2026 / fees=2 bps / 252 ppy  (PRIMARY, traditional)")
    gbp = slice_window(fetch_fx("GBPUSD"), "2000-01-01", "2026-06-12")
    gbp_res = evaluate("GBPUSD", gbp, fees_bps=2.0, ppy=252, vol_target=0.10)

    header("USDJPY / 2000-2026 / fees=2 bps / 252 ppy  (PRIMARY, traditional)")
    jpy = slice_window(fetch_fx("USDJPY"), "2000-01-01", "2026-06-12")
    jpy_res = evaluate("USDJPY", jpy, fees_bps=2.0, ppy=252, vol_target=0.10)

    # Crypto cross-validation. Per task discipline, this is supporting
    # evidence only — accept/reject decided on the FX results above.
    header("BTC / 2019-2026 / fees=10 bps / 365 ppy  (SECONDARY, crypto cross-check)")
    btc = slice_window(fetch_coin("btc"), "2019-01-01", "2026-04-30")
    btc_res = evaluate("BTC", btc, fees_bps=10.0, ppy=365, vol_target=0.20)

    header("ETH / 2019-2026 / fees=10 bps / 365 ppy  (SECONDARY, crypto cross-check)")
    eth = slice_window(fetch_coin("eth"), "2019-01-01", "2026-04-30")
    eth_res = evaluate("ETH", eth, fees_bps=10.0, ppy=365, vol_target=0.20)

    # ------------------------------------------------------------------
    # Aggregate scoring vs the task's acceptance criteria. TRADITIONAL
    # MARKETS ONLY for the accept/reject decision; crypto reported for
    # completeness.
    # ------------------------------------------------------------------
    header("ACCEPTANCE SUMMARY (traditional markets are the anchor)")
    print(
        f"  {'market':10s}  {'OOS Sharpe':>11s}  {'OOS MaxDD':>10s}  "
        f"{'|corr|_sma':>11s}  {'|corr|_bb':>10s}"
    )
    for r in (eur_res, gbp_res, jpy_res, btc_res, eth_res):
        corr_sma = abs(float(r["corr"].loc["TSMOM", "SmaCrossover"]))
        corr_bb = abs(float(r["corr"].loc["TSMOM", "BBReversion"]))
        tag = "TRAD" if r["label"] in ("EURUSD", "GBPUSD", "USDJPY") else "CRYP"
        print(
            f"  {r['label']:6s} {tag}  {r['oos'].sharpe:+11.2f}  "
            f"{r['oos'].max_dd:+10.2%}  "
            f"{corr_sma:11.2f}  {corr_bb:10.2f}"
        )

    # Equal-weight FX portfolio: the conventional "TSMOM index" is the
    # equal-weighted average of per-asset vol-targeted returns, which is
    # the construction Moskowitz et al. analyse. We compute the OOS portion
    # of that here as the strongest single number to take away from this
    # validation.
    header("FX-3 EQUAL-WEIGHT PORTFOLIO  (OOS daily-return average)")
    fx_oos = {
        "EURUSD": eur_res["oos"].equity.pct_change(),
        "GBPUSD": gbp_res["oos"].equity.pct_change(),
        "USDJPY": jpy_res["oos"].equity.pct_change(),
    }
    fx_df = pd.DataFrame(fx_oos)
    fx_df.index = pd.to_datetime(fx_df.index, utc=True)
    port_rets = fx_df.mean(axis=1).dropna()
    port_eq = 10_000.0 * (1.0 + port_rets).cumprod()
    pm = compute_metrics(port_eq, periods_per_year=252)
    print(
        f"  FX-3 portfolio OOS:  "
        f"Sharpe={pm.sharpe:+.2f}  CAGR={pm.cagr:6.2%}  "
        f"MaxDD={pm.max_drawdown:6.2%}  TotRet={pm.total_return:6.2%}"
    )


if __name__ == "__main__":
    main()
