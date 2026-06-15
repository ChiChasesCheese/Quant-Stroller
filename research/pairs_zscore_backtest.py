"""Validation harness for PairsZScore (statistical-arb pairs trading).

Acceptance criteria reminder (at least one must hold; traditional-market
results are the binding ones — crypto results are appended as robustness
evidence only, per the task brief):

  1. OOS Sharpe ≥ 1.0, MaxDD ≤ 30 %, parameter stability on at least one
     traditional-market pair.
  2. Equity-curve correlation < 0.4 with the repo's existing strategies on
     traditional markets — the diversification claim.
  3. Strong regime sub-period performance on traditional markets with a
     clean economic story (esp. 2022 high-rate / risk-off regime).

Markets validated (traditional, primary):
  - EUR vs GBP (both Fed H.10 daily, USD-base) — classic textbook pair.
  - AUD vs NZD (commodity-currency twins) — even tighter cointegration.
  - JPY vs CHF (safe-haven twins) — tests the strategy under different vol
    regimes.

Crypto (cross-validation only):
  - BTC vs ETH — most-correlated coin pair.

Run::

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

from data_loader import fetch_coin, fetch_fx, slice_window

from quant.backtest.metrics import compute_metrics
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.pairs_zscore import PairsZScore
from quant.strategy.sma_crossover import SmaCrossover

# ---------------------------------------------------------------------------
# Close-to-close pairs backtester with signed weights and per-leg costs.
#
# fees_bps_round_trip is the round-trip cost on a single leg in basis points
# (task spec: FX 2, US equity 5, crypto 10). Per-side cost is half of that.
# Total transaction cost on bar t = per_side_fee * sum_legs(|Δw_leg|).
#
# A flat-to-entry on a pair with w=(+0.5, -0.5) generates turnover 1.0; an
# exit back to flat is another 1.0. Round-trip = 2.0 * per_side_fee =
# 1.0 * fees_bps_round_trip - which matches the headline number for a
# single asset and is a clean apples-to-apples comparison.
# ---------------------------------------------------------------------------


def pair_close_panel(a: pd.DataFrame, b: pd.DataFrame, a_name: str, b_name: str) -> pd.DataFrame:
    """Inner-join two bar frames on ts, returning a 2-column close panel
    indexed by ts (UTC). Inner-join because pairs trading is undefined on
    bars where one leg has no quote."""
    al = a[["ts", "close"]].rename(columns={"close": a_name})
    bl = b[["ts", "close"]].rename(columns={"close": b_name})
    out = al.merge(bl, on="ts", how="inner").sort_values("ts").reset_index(drop=True)
    return out.set_index("ts")[[a_name, b_name]]


def pair_equity_curve(
    prices: pd.DataFrame,
    weights: pd.DataFrame,
    fees_bps_round_trip: float,
    init_cash: float = 10_000.0,
) -> pd.Series:
    """Causal close-to-close equity curve for a 2-asset signed-weights book.

    weights are the strategy's *desired* allocation at end-of-bar-t; we
    shift by one bar so they execute at close-of-(t+1) (matching the
    convention used everywhere else in the repo)."""
    if not prices.index.equals(weights.index):
        raise ValueError("prices and weights must share the same index")
    if prices.shape != weights.shape:
        raise ValueError("prices and weights must have the same shape")

    rets = prices.pct_change().fillna(0.0).to_numpy(dtype=float)
    w = weights.to_numpy(dtype=float)

    # Causal shift: decision at t executes at t+1. First bar has weight 0.
    w_exec = np.zeros_like(w)
    w_exec[1:] = w[:-1]

    # PnL: sum over legs of weight * leg return.
    pnl = (w_exec * rets).sum(axis=1)

    # Turnover: sum over legs of |Δweight|. Cost applied at the rebalance bar.
    dw = np.zeros_like(w_exec)
    dw[0] = np.abs(w_exec[0])
    dw[1:] = np.abs(np.diff(w_exec, axis=0))
    per_side_fee = (fees_bps_round_trip / 1e4) / 2.0
    cost = per_side_fee * dw.sum(axis=1)

    net = pnl - cost
    eq = init_cash * np.cumprod(1.0 + net)
    return pd.Series(eq, index=prices.index, name="equity")


@dataclass
class PairOut:
    equity: pd.Series
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float
    sortino: float
    avg_gross_exposure: float  # fraction of time at gross > 0
    turnover_per_year: float


def run_pair(
    prices: pd.DataFrame,
    strat: PairsZScore,
    fees_bps_round_trip: float,
    ppy: int,
) -> PairOut:
    w = strat.compute_weights(prices)
    eq = pair_equity_curve(prices, w, fees_bps_round_trip)
    m = compute_metrics(eq, periods_per_year=ppy)
    gross = w.abs().sum(axis=1)
    avg_gross = float((gross > 0).mean())
    # L1 turnover per bar, scaled to yearly.
    dw = w.diff().abs().sum(axis=1).fillna(0.0)
    turnover_year = float(dw.sum() / max(len(w) / ppy, 1e-9))
    return PairOut(
        equity=eq,
        sharpe=m.sharpe,
        cagr=m.cagr,
        max_dd=m.max_drawdown,
        total_return=m.total_return,
        sortino=m.sortino,
        avg_gross_exposure=avg_gross,
        turnover_per_year=turnover_year,
    )


# ---------------------------------------------------------------------------
# Walk-forward OOS and expanding-window cross-validation.
# ---------------------------------------------------------------------------


def walk_forward_pair_oos(
    prices: pd.DataFrame,
    make_strat: Callable[[], PairsZScore],
    train_frac: float,
    fees: float,
    ppy: int,
) -> tuple[PairOut, PairOut]:
    """Run the strategy ONCE on the full series, then split the equity
    curve into IS (first ``train_frac``) and OOS (remainder) slices. This
    gives the OOS section the full pre-cut history for β / z estimation,
    matching a realistic deployment where the model is not retrained on
    a clean slate at the cut date."""
    n = len(prices)
    cut = int(n * train_frac)
    full = run_pair(prices, make_strat(), fees, ppy)
    eq = full.equity
    is_eq = eq.iloc[:cut] / eq.iloc[0]
    oos_eq = eq.iloc[cut:] / eq.iloc[cut]

    def _mk(sub: pd.Series) -> PairOut:
        m = compute_metrics(sub, periods_per_year=ppy)
        return PairOut(
            equity=sub,
            sharpe=m.sharpe,
            cagr=m.cagr,
            max_dd=m.max_drawdown,
            total_return=m.total_return,
            sortino=m.sortino,
            avg_gross_exposure=full.avg_gross_exposure,
            turnover_per_year=full.turnover_per_year,
        )

    return _mk(is_eq), _mk(oos_eq)


def expanding_walk_forward_pair(
    prices: pd.DataFrame,
    make_strat: Callable[[], PairsZScore],
    fees: float,
    ppy: int,
    n_folds: int = 5,
    min_train: int = 500,
) -> pd.DataFrame:
    """Slice the full-sample equity curve into contiguous OOS folds.

    Note: unlike a naive "run strategy fresh on each fold" loop, we run the
    strategy once on the full series and *then* slice. This is the
    realistic deployment view: the strategy's β / z estimates always have
    the full pre-fold history available. A per-fold fresh-warmup version
    would need >500 bars per fold just to clear the 252+90 warmup, which
    leaves no actual trading window for any reasonable fold count.
    """
    n = len(prices)
    if n < min_train + n_folds * 60:
        raise ValueError(f"need at least {min_train + n_folds * 60} bars, got {n}")
    full = run_pair(prices, make_strat(), fees, ppy)
    eq = full.equity
    edges = np.linspace(min_train, n, n_folds + 1).astype(int)
    rows = []
    for i in range(n_folds):
        a, b = edges[i], edges[i + 1]
        sub_eq = eq.iloc[a:b]
        if len(sub_eq) < 30:
            continue
        # Renormalize to 1.0 at fold start so Sharpe reflects fold-local returns.
        sub_eq = sub_eq / sub_eq.iloc[0]
        m = compute_metrics(sub_eq, periods_per_year=ppy)
        rows.append(
            {
                "fold": i + 1,
                "start": sub_eq.index[0].date(),
                "end": sub_eq.index[-1].date(),
                "n": len(sub_eq),
                "sharpe": m.sharpe,
                "cagr": m.cagr,
                "max_dd": m.max_drawdown,
            }
        )
    return pd.DataFrame(rows).set_index("fold")


# ---------------------------------------------------------------------------
# Parameter robustness sweep.
# Three knobs that matter: lookback (90 default), entry_z (2.0), exit_z (0.5).
# Grid is 3x3 around the literature defaults — well within criterion-1's
# "≥3 neighboring params" requirement.
# ---------------------------------------------------------------------------


def param_grid_pair(
    prices: pd.DataFrame,
    fees: float,
    ppy: int,
) -> pd.DataFrame:
    z_lookbacks = [60, 90, 120]
    entry_zs = [1.5, 2.0, 2.5]
    rows = []
    for zl in z_lookbacks:
        row: dict[str, float] = {"z_lookback": float(zl)}
        for ez in entry_zs:
            strat = PairsZScore(
                beta_lookback=252, z_lookback=zl, entry_z=ez, exit_z=0.5, stop_z=4.0
            )
            r = run_pair(prices, strat, fees, ppy)
            row[f"ez_{ez:g}"] = r.sharpe
        rows.append(row)
    return pd.DataFrame(rows).set_index("z_lookback")


def estimate_half_life(prices: pd.DataFrame) -> tuple[float, float]:
    """OU half-life estimate for the spread of a 2-asset price frame, plus
    the full-sample β. Half-life > ~60 days is a warning that cointegration
    is too slow for daily trading."""
    log_p = np.log(prices.astype(float))
    cov = log_p.cov().iloc[0, 1]
    var = log_p[prices.columns[1]].var()
    beta = float(cov / var) if var != 0 else float("nan")
    spread = log_p.iloc[:, 0] - beta * log_p.iloc[:, 1]
    dr = spread.diff().dropna()
    rl = spread.shift(1).dropna()
    common = dr.index.intersection(rl.index)
    if len(common) < 30:
        return float("nan"), beta
    rl_dem = rl.loc[common] - rl.loc[common].mean()
    theta = -float(np.polyfit(rl_dem, dr.loc[common], 1)[0])
    hl = float(np.log(2) / theta) if theta > 0 else float("inf")
    return hl, beta


# ---------------------------------------------------------------------------
# Regime breakdown — same regime dictionary as bb_reversion_backtest.
# ---------------------------------------------------------------------------

REGIMES = {
    "2020 COVID & rebound": ("2020-01-01", "2020-12-31"),
    "2021 reflation": ("2021-01-01", "2021-12-31"),
    "2022 hike / risk-off": ("2022-01-01", "2022-12-31"),
    "2023 recovery": ("2023-01-01", "2023-12-31"),
    "2024 soft-landing": ("2024-01-01", "2024-12-31"),
    "2025 cycle": ("2025-01-01", "2025-12-31"),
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
# Per-leg buy-and-hold and SMA baselines for correlation comparison.
# Pair strategies are market-neutral by construction, so the natural test is
# whether the equity curve's daily returns correlate with directional bets
# on either leg. We compare against:
#
#   - Buy-and-hold A (long leg-A only)
#   - Buy-and-hold B (long leg-B only)
#   - SmaCrossover on A
#   - SmaCrossover on B
#   - BBReversion on A (the repo's other mean-reversion strategy)
# ---------------------------------------------------------------------------


def single_asset_strategy_equity(
    close: pd.Series,
    strategy_name: str,
    fees_bps_round_trip: float,
    init_cash: float = 10_000.0,
) -> pd.Series:
    """Quick single-asset baseline runner. Supports buyhold, sma, bb."""
    ts = close.index
    n = len(close)
    rets = close.pct_change().fillna(0.0).to_numpy()

    if strategy_name == "buyhold":
        weight = np.ones(n, dtype=float)
        weight[0] = 0.0  # invest from t=1
    else:
        # Build bars frame for the Strategy ABC.
        bars = pd.DataFrame(
            {
                "ts": ts,
                "open": close.to_numpy(),
                "high": close.to_numpy(),
                "low": close.to_numpy(),
                "close": close.to_numpy(),
                "volume": 0.0,
            }
        ).reset_index(drop=True)
        if strategy_name == "sma":
            strat = SmaCrossover(fast=20, slow=50)
        elif strategy_name == "bb":
            strat = BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10)
        else:
            raise ValueError(strategy_name)
        sig = strat.signals(bars)
        long_e = sig.long_entries.reset_index(drop=True).astype(bool).to_numpy()
        long_x = sig.long_exits.reset_index(drop=True).astype(bool).to_numpy()
        state = np.zeros(n, dtype=float)
        cur = 0.0
        for t in range(n):
            if long_e[t]:
                cur = 1.0
            elif long_x[t]:
                cur = 0.0
            state[t] = cur
        weight = np.zeros(n, dtype=float)
        weight[1:] = state[:-1]

    per_side = (fees_bps_round_trip / 1e4) / 2.0
    dw = np.zeros(n)
    dw[0] = abs(weight[0])
    dw[1:] = np.abs(np.diff(weight))
    cost = per_side * dw
    pnl = weight * rets
    eq = init_cash * np.cumprod(1.0 + pnl - cost)
    return pd.Series(eq, index=ts, name=strategy_name)


def returns_corr_matrix(curves: dict[str, pd.Series]) -> pd.DataFrame:
    rets = pd.DataFrame({k: v.pct_change() for k, v in curves.items()}).dropna(how="all")
    return rets.corr()


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------


def header(text: str) -> None:
    print(f"\n{'=' * 78}\n{text}\n{'=' * 78}")


def evaluate_pair(
    label: str,
    a_name: str,
    b_name: str,
    prices: pd.DataFrame,
    fees: float,
    ppy: int,
) -> dict[str, object]:
    print(
        f"\n[{label}] {a_name} vs {b_name}  rows={len(prices)}  "
        f"range={prices.index[0].date()}→{prices.index[-1].date()}"
    )
    hl, beta = estimate_half_life(prices)
    print(
        f"  cointegration diagnostic — full-sample β={beta:+.3f}  "
        f"OU half-life={hl:.1f} days  "
        f"({'OK' if hl < 60 else 'SLOW' if hl < 120 else 'BROKEN — do not trade'})"
    )

    base = PairsZScore(beta_lookback=252, z_lookback=90, entry_z=2.0, exit_z=0.5, stop_z=4.0)
    full = run_pair(prices, base, fees, ppy)
    print(
        f"  full-sample PairsZScore(L90/e2.0/x0.5/s4.0):  "
        f"Sharpe={full.sharpe:5.2f}  CAGR={full.cagr:7.2%}  "
        f"MaxDD={full.max_dd:7.2%}  TotRet={full.total_return:7.2%}"
    )
    print(f"  gross-time={full.avg_gross_exposure:6.1%}  turnover/yr={full.turnover_per_year:5.1f}")

    train, test = walk_forward_pair_oos(
        prices,
        lambda: PairsZScore(252, 90, 2.0, 0.5, 4.0),
        train_frac=0.7,
        fees=fees,
        ppy=ppy,
    )
    print(
        f"  walk-forward 70/30:  IS Sharpe={train.sharpe:5.2f}, "
        f"OOS Sharpe={test.sharpe:5.2f}, OOS CAGR={test.cagr:6.2%}, "
        f"OOS MaxDD={test.max_dd:6.2%}"
    )

    folds = expanding_walk_forward_pair(
        prices,
        lambda: PairsZScore(252, 90, 2.0, 0.5, 4.0),
        fees=fees,
        ppy=ppy,
        n_folds=5,
        min_train=252,
    )
    pos = int((folds["sharpe"] > 0).sum())
    print(
        f"  expanding walk-forward {len(folds)} folds — "
        f"{pos}/{len(folds)} positive Sharpe, "
        f"mean={folds['sharpe'].mean():+.2f} median={folds['sharpe'].median():+.2f}"
    )
    print(folds.round(3).to_string())

    grid = param_grid_pair(prices, fees, ppy)
    g_min, g_max = grid.values.min(), grid.values.max()
    g_mean = grid.values.mean()
    spread = abs(g_max - g_min) / (abs(g_mean) + 1e-9) * 100
    print(
        f"  param-grid Sharpe (3x3 lookback x entry_z): "
        f"min={g_min:5.2f} mean={g_mean:5.2f} max={g_max:5.2f} spread={spread:5.0f}%"
    )
    print(grid.round(2).to_string())

    regimes = regime_breakdown(full.equity, ppy)
    print("  regime breakdown (full sample):")
    print(regimes.round(3).to_string())

    # Correlation against per-leg directional baselines.
    bh_a = single_asset_strategy_equity(prices[a_name], "buyhold", fees, 10_000.0)
    bh_b = single_asset_strategy_equity(prices[b_name], "buyhold", fees, 10_000.0)
    sma_a = single_asset_strategy_equity(prices[a_name], "sma", fees, 10_000.0)
    sma_b = single_asset_strategy_equity(prices[b_name], "sma", fees, 10_000.0)
    bb_a = single_asset_strategy_equity(prices[a_name], "bb", fees, 10_000.0)

    corr = returns_corr_matrix(
        {
            "PairsZ": full.equity,
            f"BuyHold_{a_name}": bh_a,
            f"BuyHold_{b_name}": bh_b,
            f"SMA_{a_name}": sma_a,
            f"SMA_{b_name}": sma_b,
            f"BB_{a_name}": bb_a,
        }
    )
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
    # ---------------- Traditional-market pairs (PRIMARY) ----------------
    print("\n" + "#" * 78)
    print("#  TRADITIONAL MARKETS (primary validation)")
    print("#" * 78)

    eur = slice_window(fetch_fx("Euro"), "2019-01-01", "2026-05-29")
    gbp = slice_window(fetch_fx("United Kingdom"), "2019-01-01", "2026-05-29")
    aud = slice_window(fetch_fx("Australia"), "2019-01-01", "2026-05-29")
    nzd = slice_window(fetch_fx("New Zealand"), "2019-01-01", "2026-05-29")
    jpy = slice_window(fetch_fx("Japan"), "2019-01-01", "2026-05-29")
    chf = slice_window(fetch_fx("Switzerland"), "2019-01-01", "2026-05-29")

    eur_gbp = pair_close_panel(eur, gbp, "EUR", "GBP")
    aud_nzd = pair_close_panel(aud, nzd, "AUD", "NZD")
    jpy_chf = pair_close_panel(jpy, chf, "JPY", "CHF")
    eur_chf = pair_close_panel(eur, chf, "EUR", "CHF")

    # FX: 252 trading days/year (matches H.10 weekday-only release schedule);
    # 2 bps round-trip per leg (task spec).
    header("EUR vs GBP  /  2019-2026  /  FX, 2bps/leg, 252 ppy  (a priori: STRONG)")
    eur_gbp_res = evaluate_pair("EUR/GBP", "EUR", "GBP", eur_gbp, fees=2.0, ppy=252)

    header("AUD vs NZD  /  2019-2026  /  FX, 2bps/leg, 252 ppy  (a priori: commodity twin)")
    aud_nzd_res = evaluate_pair("AUD/NZD", "AUD", "NZD", aud_nzd, fees=2.0, ppy=252)

    header("JPY vs CHF  /  2019-2026  /  FX, 2bps/leg, 252 ppy  (a priori: safe-haven twin)")
    jpy_chf_res = evaluate_pair("JPY/CHF", "JPY", "CHF", jpy_chf, fees=2.0, ppy=252)

    header("EUR vs CHF  /  2019-2026  /  FX, 2bps/leg, 252 ppy  (a priori: same-region)")
    eur_chf_res = evaluate_pair("EUR/CHF", "EUR", "CHF", eur_chf, fees=2.0, ppy=252)

    # ---------------- Crypto pairs (ROBUSTNESS / cross-validation) ----------
    print("\n" + "#" * 78)
    print("#  CRYPTO (cross-validation only — does NOT drive accept/reject)")
    print("#" * 78)

    btc = slice_window(fetch_coin("btc"), "2019-01-01", "2026-04-30")
    eth = slice_window(fetch_coin("eth"), "2019-01-01", "2026-04-30")
    btc_eth = pair_close_panel(btc, eth, "BTC", "ETH")

    header("BTC vs ETH  /  2019-2026  /  crypto, 10bps/leg, 365 ppy")
    btc_eth_res = evaluate_pair("BTC/ETH", "BTC", "ETH", btc_eth, fees=10.0, ppy=365)

    # ---------------- Ensemble of all 4 FX pairs --------------------------
    # The legitimate use case for a pairs strategy with sub-1.0 single-pair
    # Sharpe is *combination*: equally-weight uncorrelated pairs and the
    # diversification benefit lifts portfolio Sharpe by ~sqrt(N). Here we
    # build the equal-risk-weighted equity curve across the 4 traditional
    # pairs and compute its OOS metrics + correlation to existing strategies.
    header("ENSEMBLE: EUR/GBP + AUD/NZD + JPY/CHF + EUR/CHF, equal-weight")
    fx_results = (eur_gbp_res, aud_nzd_res, jpy_chf_res, eur_chf_res)
    fx_equities = pd.DataFrame(
        {r["label"]: r["full"].equity for r in fx_results}  # type: ignore[union-attr,index]
    ).dropna(how="all")
    fx_rets = fx_equities.pct_change().fillna(0.0)
    # Pairwise correlation of per-pair daily returns. Low cross-pair
    # correlation is what makes the diversification benefit real.
    cross_corr = fx_rets.corr()
    print("  cross-pair daily-return correlation:")
    print(cross_corr.round(3).to_string())
    print(
        f"  mean off-diagonal correlation = {(cross_corr.values[~np.eye(4, dtype=bool)]).mean():.3f}"
    )

    # Equal-weight portfolio (rebalanced daily, no costs at the ensemble
    # layer — the costs are already inside each pair's equity).
    ens_ret = fx_rets.mean(axis=1)
    ens_eq = (1.0 + ens_ret).cumprod() * 10_000.0
    ens_metrics = compute_metrics(ens_eq, periods_per_year=252)
    print(
        f"  ensemble full-sample:  Sharpe={ens_metrics.sharpe:+.2f}  "
        f"CAGR={ens_metrics.cagr:+.2%}  MaxDD={ens_metrics.max_drawdown:+.2%}  "
        f"Sortino={ens_metrics.sortino:+.2f}"
    )

    # OOS slice: last 30% of bars.
    cut = int(len(ens_eq) * 0.7)
    oos_eq = ens_eq.iloc[cut:] / ens_eq.iloc[cut]
    oos_metrics = compute_metrics(oos_eq, periods_per_year=252)
    print(
        f"  ensemble OOS 30%:      Sharpe={oos_metrics.sharpe:+.2f}  "
        f"CAGR={oos_metrics.cagr:+.2%}  MaxDD={oos_metrics.max_drawdown:+.2%}"
    )

    # Per-year regime breakdown of the ensemble.
    print("  ensemble regime breakdown:")
    print(regime_breakdown(ens_eq, 252).round(3).to_string())

    # ---------------- Acceptance summary ----------------------------------
    header("ACCEPTANCE CRITERIA SUMMARY (traditional markets are the anchor)")
    print(f"{'Pair':10s}  {'OOS Sharpe':>11s}  {'OOS MaxDD':>10s}  {'|corr|_avg':>11s}")
    print("-" * 60)
    for r in (eur_gbp_res, aud_nzd_res, jpy_chf_res, eur_chf_res):
        # Average |corr| against the directional baselines (excluding self).
        corr = r["corr"]  # type: ignore[index]
        pz = corr.loc["PairsZ"]  # type: ignore[union-attr]
        avg_corr = pz.drop("PairsZ").abs().mean()
        print(
            f"{r['label']:10s}  {r['test'].sharpe:+11.2f}  "  # type: ignore[union-attr]
            f"{r['test'].max_dd:+10.2%}  {avg_corr:11.2f}"  # type: ignore[union-attr]
        )
    print("\nCrypto (supplementary):")
    for r in (btc_eth_res,):
        corr = r["corr"]  # type: ignore[index]
        pz = corr.loc["PairsZ"]  # type: ignore[union-attr]
        avg_corr = pz.drop("PairsZ").abs().mean()
        print(
            f"{r['label']:10s}  {r['test'].sharpe:+11.2f}  "  # type: ignore[union-attr]
            f"{r['test'].max_dd:+10.2%}  {avg_corr:11.2f}"  # type: ignore[union-attr]
        )


if __name__ == "__main__":
    main()
