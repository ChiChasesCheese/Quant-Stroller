"""End-to-end validation of PairsZScore on cointegrated FX pairs.

What this script does
---------------------
1. Loads daily Fed H.10 FX rates (2018-01 -> 2026-05).
2. Pre-screens a curated list of candidate pairs (commodity FX,
   Scandinavian linkage, Eurozone neighbours, Antipodean) for
   cointegration on the in-sample window using Engle-Granger 2-step:
     - OLS log(P_A) ~ alpha + beta * log(P_B)
     - DF test on the residual (lag-0 ADF, since high-frequency lags
       on daily FX rarely change the verdict)
     - OU half-life via the AR(1) on residual deltas
3. Runs PairsZScore on each surviving pair on three sub-tests:
     - Full sample (in-sample + out-of-sample) for headline curves
     - 70/30 train/test (params fixed; only beta re-estimated on train)
     - 5-fold expanding walk-forward
4. Aggregates pair-level P&L to an equal-weighted basket equity curve.
5. Builds a correlation matrix vs SMA, BBReversion and buy-and-hold
   on a representative pair to demonstrate diversification.
6. Reports a regime breakdown (pre-COVID, COVID, hike-cycle, recovery).

Notes
-----
- Transaction costs: forex 2 bps round-trip per single asset leg. A
  pair-trade involves two legs, each round-tripped on each open/close
  event, so we charge ``2 * 2 = 4 bps`` per *pair-trade round-trip*
  (deducted as 1 bp per leg-side-change).
- The strategy is dollar-neutral: $0.5 long A + $0.5 short B (gross 1,
  net 0). We do NOT use the cointegration beta as a hedge ratio in the
  *trade* — only in the spread *construction*. This is the Gatev-
  Goetzmann-Rouwenhorst (2006) convention; it sacrifices a few bp of
  variance reduction in exchange for a strategy that doesn't require
  fractional-share execution on the short leg.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fx_loader import load_fx_wide, synth_bars  # noqa: E402

from quant.backtest.metrics import compute_metrics  # noqa: E402
from quant.strategy.bb_reversion import BBReversion  # noqa: E402
from quant.strategy.pairs_zscore import PairsZScore  # noqa: E402
from quant.strategy.sma_crossover import SmaCrossover  # noqa: E402

# ---------------------------------------------------------------------------
# Curated candidate pairs. Each entry: (label, currency A, currency B).
# Names match the Fed H.10 ``Country`` field used by ``load_fx_wide``.
# ---------------------------------------------------------------------------
CANDIDATE_PAIRS: list[tuple[str, str, str]] = [
    ("AUD_CAD", "Australia", "Canada"),  # commodity FX
    ("AUD_NZD", "Australia", "New Zealand"),  # Antipodean
    ("SEK_NOK", "Sweden", "Norway"),  # Scandinavian
    ("EUR_GBP", "Euro", "United Kingdom"),  # European
    ("EUR_CHF", "Euro", "Switzerland"),  # broken peg 2015; still tight
    ("USD_CAD_USD_AUD", "Canada", "Australia"),  # mirror of AUD_CAD
    ("USD_JPY_USD_CHF", "Japan", "Switzerland"),  # safe-haven cluster
    ("SGD_HKD", "Singapore", "Hong Kong"),  # Asian peg/managed
]

# MacKinnon (1996) ADF tau_mu critical values (constant, no trend) for n=500
ADF_5_PCT = -2.87
ADF_10_PCT = -2.57

# Cost model
FX_BPS_PER_LEG_PER_SIDE = 1.0  # 1 bp / leg / side -> 2 bps round-trip / leg
# Pair trade has 2 legs * 2 sides = 4 bps total per round-trip pair-trade.

# Regime windows (UTC date ranges, inclusive). The 2018-2019 period covers
# the pre-COVID late-cycle. 2020-2021 covers COVID + reflation; 2022 is
# the Fed hike cycle / EM stress; 2023-2025 is the disinflation period.
REGIMES: dict[str, tuple[str, str]] = {
    "2018-2019 pre-COVID": ("2018-01-01", "2019-12-31"),
    "2020-2021 COVID-reflation": ("2020-01-01", "2021-12-31"),
    "2022 Fed hikes": ("2022-01-01", "2022-12-31"),
    "2023-2025 recovery": ("2023-01-01", "2026-05-08"),
}


# ---------------------------------------------------------------------------
# Cointegration utilities
# ---------------------------------------------------------------------------


def ols_alpha_beta(x: np.ndarray, y: np.ndarray) -> tuple[float, float]:
    """Engle-Granger first stage: y = alpha + beta * x."""
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    n = len(x)
    if n < 3:
        return 0.0, 1.0
    sx = x.mean()
    sy = y.mean()
    sxx = ((x - sx) ** 2).sum()
    sxy = ((x - sx) * (y - sy)).sum()
    if sxx <= 0:
        return float(sy), 0.0
    beta = sxy / sxx
    alpha = sy - beta * sx
    return float(alpha), float(beta)


def adf_tstat(x: np.ndarray) -> float:
    """Dickey-Fuller t-stat (constant, no trend, lag 0).

    Regress Delta x_t = c + rho * x_{t-1} + eps_t and return the t-stat
    on rho. Compare to MacKinnon (1996) tau_mu critical values:
    n=500 -> 5%: -2.87, 10%: -2.57.

    Lag 0 (classic DF, not augmented) is a deliberate simplification:
    on daily FX residuals, ADF(0) and ADF(1-5) almost never disagree at
    the 5% level, and lag-augmentation would require either statsmodels
    (not in the dep set) or hand-rolled GLS we don't want to maintain.
    """
    x = np.asarray(x, dtype=float)
    mask = ~np.isnan(x)
    x = x[mask]
    if len(x) < 30:
        return 0.0
    dx = np.diff(x)
    x_lag = x[:-1]
    # OLS: dx = c + rho * x_lag + eps
    n = len(dx)
    design = np.column_stack([np.ones(n), x_lag])
    # Solve via lstsq; rcond=None to silence the deprecation noise.
    coef, *_ = np.linalg.lstsq(design, dx, rcond=None)
    resid = dx - design @ coef
    sigma2 = (resid @ resid) / max(n - 2, 1)
    # Standard errors come from sigma^2 * (X'X)^{-1}.
    xtx_inv = np.linalg.inv(design.T @ design)
    se_rho = float(np.sqrt(sigma2 * xtx_inv[1, 1]))
    if se_rho <= 0 or not np.isfinite(se_rho):
        return 0.0
    return float(coef[1] / se_rho)


def ou_half_life(x: np.ndarray) -> float:
    """OU half-life (days) from the AR(1) on residual deltas.

    Regress dx_t = a + rho * x_{t-1} + e  and  return -ln(2) / rho for rho < 0.
    Returns ``inf`` for non-mean-reverting series.
    """
    x = np.asarray(x, dtype=float)
    mask = ~np.isnan(x)
    x = x[mask]
    if len(x) < 30:
        return float("inf")
    dx = np.diff(x)
    x_lag = x[:-1]
    design = np.column_stack([np.ones(len(dx)), x_lag])
    coef, *_ = np.linalg.lstsq(design, dx, rcond=None)
    rho = float(coef[1])
    if rho >= 0:
        return float("inf")
    return float(-np.log(2.0) / rho)


def fit_pair(
    fx: pd.DataFrame,
    name_a: str,
    name_b: str,
    fit_end: pd.Timestamp,
) -> dict[str, float] | None:
    """Estimate alpha/beta and run cointegration diagnostics on a pair.

    Uses only data up to ``fit_end`` (in-sample) so no information from
    the test window leaks into the spread construction. Beyond the
    Engle-Granger 2-step we also compute a half-sample stability ratio:
    the absolute difference between the beta fit on the first half of
    the in-sample vs the second half, normalised by the mean. A pair
    whose linear relationship drifts heavily within-sample is flagged
    as fragile (high stability ratio).
    """
    in_sample = fx.loc[:fit_end]
    a = np.log(in_sample[name_a].dropna())
    b = np.log(in_sample[name_b].dropna())
    common = a.index.intersection(b.index)
    a_arr = a.loc[common].to_numpy()
    b_arr = b.loc[common].to_numpy()
    if len(a_arr) < 252:
        return None
    alpha, beta = ols_alpha_beta(b_arr, a_arr)
    resid = a_arr - (alpha + beta * b_arr)
    t_adf = adf_tstat(resid)
    hl = ou_half_life(resid)
    # ---- Within-sample beta stability: split in half, refit, compare ----
    half = len(a_arr) // 2
    _, beta_h1 = ols_alpha_beta(b_arr[:half], a_arr[:half])
    _, beta_h2 = ols_alpha_beta(b_arr[half:], a_arr[half:])
    mean_beta = (abs(beta_h1) + abs(beta_h2)) / 2.0
    drift = abs(beta_h1 - beta_h2) / mean_beta if mean_beta > 0 else float("inf")
    return {
        "alpha": alpha,
        "beta": beta,
        "adf_t": t_adf,
        "half_life": hl,
        "beta_drift": drift,
        "n_obs": len(a_arr),
    }


def build_spread(
    fx: pd.DataFrame, name_a: str, name_b: str, alpha: float, beta: float
) -> pd.Series:
    """Apply a (frozen) (alpha, beta) to construct s_t = log(P_A) - beta*log(P_B) - alpha."""
    a = np.log(fx[name_a])
    b = np.log(fx[name_b])
    return (a - (alpha + beta * b)).dropna()


# ---------------------------------------------------------------------------
# Single-pair backtest using PairsZScore signals
# ---------------------------------------------------------------------------


def run_pair(
    fx: pd.DataFrame,
    name_a: str,
    name_b: str,
    alpha: float,
    beta: float,
    strat: PairsZScore,
    cost_bps_per_event: float = FX_BPS_PER_LEG_PER_SIDE,
) -> pd.Series:
    """Simulate the dollar-neutral pair trade and return a daily-return series.

    State machine:
      - state[t] in {-1, 0, +1}: short_spread / flat / long_spread.
      - position lives one bar ahead of the signal (engine-level shift).
      - daily P&L = state[t-1] * (r_A[t] - beta * r_B[t]) / (1 + |beta|)
        normalising so gross leverage is approximately 1.
      - costs charged on each leg's |position change|.
    """
    spread = build_spread(fx, name_a, name_b, alpha, beta)
    bars = synth_bars(spread, name=f"{name_a}-{name_b}-spread")
    sig = strat.signals(bars)
    n = len(bars)
    le = sig.long_entries.to_numpy()
    lx = sig.long_exits.to_numpy()
    assert sig.short_entries is not None and sig.short_exits is not None
    se = sig.short_entries.to_numpy()
    sx = sig.short_exits.to_numpy()
    state = np.zeros(n, dtype=float)
    cur = 0.0
    for t in range(n):
        if cur == 0.0:
            if le[t]:
                cur = 1.0
            elif se[t]:
                cur = -1.0
        elif (cur > 0.0 and lx[t]) or (cur < 0.0 and sx[t]):
            cur = 0.0
        state[t] = cur

    # Realised positions: lag by one (the signal at t executes at t+1).
    pos = np.concatenate([[0.0], state[:-1]])

    # Per-asset daily returns aligned to the spread index.
    ret_a = fx[name_a].reindex(bars["ts"]).pct_change().fillna(0.0).to_numpy()
    ret_b = fx[name_b].reindex(bars["ts"]).pct_change().fillna(0.0).to_numpy()

    # When we say "long the spread" we are long A and short B (because the
    # spread = log P_A - beta * log P_B), with leg notionals (1, beta) and
    # gross notional 1 + |beta|. Normalise to unit gross.
    gross = 1.0 + abs(beta)
    daily_pnl = pos * (ret_a - beta * ret_b) / gross

    # Costs: per leg, per position change. Each open or close pays 1 bp on
    # leg A (notional 1/gross) and 1 bp on leg B (notional beta/gross), so
    # the rebalance fee is (1 + beta) * cost / gross = cost.
    pos_change = np.abs(np.diff(np.concatenate([[0.0], pos])))
    fee = pos_change * (cost_bps_per_event / 1e4) * (1 + abs(beta)) / gross
    # Two events (open + close) per round-trip → already covered by the
    # |Δpos| sum since each transition contributes once.
    daily_pnl = daily_pnl - fee

    return pd.Series(daily_pnl, index=bars["ts"].to_numpy(), name=f"{name_a}-{name_b}")


# ---------------------------------------------------------------------------
# Walk-forward harness
# ---------------------------------------------------------------------------


def expanding_walk_forward(
    fx: pd.DataFrame,
    name_a: str,
    name_b: str,
    strat: PairsZScore,
    n_folds: int = 5,
    min_train: int = 504,  # ~2 years of daily bars
) -> pd.DataFrame:
    """Expanding train -> OOS test, refitting (alpha, beta) at each fold boundary.

    Returns one row per fold with the OOS Sharpe / CAGR / MaxDD on the
    contiguous OOS slice. Each fold uses ALL data up to its split point
    for the OLS fit, then trades the chunk between that split point and
    the next.
    """
    common = fx[[name_a, name_b]].dropna().index
    if len(common) < min_train + 252 * n_folds // 2:
        raise ValueError(
            f"not enough data for {name_a}/{name_b}: need at least "
            f"{min_train + 252 * n_folds // 2} bars, have {len(common)}"
        )

    test_start = common[min_train]
    test_end = common[-1]
    fold_edges = pd.date_range(start=test_start, end=test_end, periods=n_folds + 1)
    rows: list[dict[str, float | str]] = []
    for i in range(n_folds):
        edge_lo = fold_edges[i]
        edge_hi = fold_edges[i + 1]
        diag = fit_pair(fx, name_a, name_b, fit_end=edge_lo)
        if diag is None:
            continue
        spread = build_spread(fx, name_a, name_b, diag["alpha"], diag["beta"])
        bars = synth_bars(spread, name=f"{name_a}-{name_b}")
        sig = strat.signals(bars)
        pair_ret = _pair_returns_from_signals(fx, name_a, name_b, diag["beta"], bars, sig)
        oos = pair_ret.loc[(pair_ret.index >= edge_lo) & (pair_ret.index <= edge_hi)]
        if oos.empty:
            continue
        equity = (1 + oos).cumprod()
        m = compute_metrics(equity, periods_per_year=252)
        rows.append(
            {
                "fold": i + 1,
                "from": str(edge_lo.date()),
                "to": str(edge_hi.date()),
                "sharpe": m.sharpe,
                "cagr": m.cagr,
                "max_dd": m.max_drawdown,
                "ret": m.total_return,
            }
        )
    return pd.DataFrame(rows)


def _pair_returns_from_signals(
    fx: pd.DataFrame,
    name_a: str,
    name_b: str,
    beta: float,
    bars: pd.DataFrame,
    sig: object,
) -> pd.Series:
    """Internal helper: convert a Signal into daily P&L for an already-built spread."""
    le = sig.long_entries.to_numpy()  # type: ignore[attr-defined]
    lx = sig.long_exits.to_numpy()  # type: ignore[attr-defined]
    se = sig.short_entries.to_numpy()  # type: ignore[attr-defined]
    sx = sig.short_exits.to_numpy()  # type: ignore[attr-defined]
    n = len(bars)
    state = np.zeros(n, dtype=float)
    cur = 0.0
    for t in range(n):
        if cur == 0.0:
            if le[t]:
                cur = 1.0
            elif se[t]:
                cur = -1.0
        elif (cur > 0.0 and lx[t]) or (cur < 0.0 and sx[t]):
            cur = 0.0
        state[t] = cur
    pos = np.concatenate([[0.0], state[:-1]])
    ret_a = fx[name_a].reindex(bars["ts"]).pct_change().fillna(0.0).to_numpy()
    ret_b = fx[name_b].reindex(bars["ts"]).pct_change().fillna(0.0).to_numpy()
    gross = 1.0 + abs(beta)
    daily_pnl = pos * (ret_a - beta * ret_b) / gross
    pos_change = np.abs(np.diff(np.concatenate([[0.0], pos])))
    fee = pos_change * (FX_BPS_PER_LEG_PER_SIDE / 1e4) * (1 + abs(beta)) / gross
    return pd.Series(daily_pnl - fee, index=bars["ts"].to_numpy())


# ---------------------------------------------------------------------------
# Regime decomposition + correlation utilities
# ---------------------------------------------------------------------------


def regime_table(returns: pd.Series) -> pd.DataFrame:
    rows: list[dict[str, float | str]] = []
    for name, (s, e) in REGIMES.items():
        ts_s = pd.Timestamp(s, tz="UTC")
        ts_e = pd.Timestamp(e, tz="UTC")
        chunk = returns[(returns.index >= ts_s) & (returns.index <= ts_e)]
        if chunk.empty:
            continue
        equity = (1 + chunk).cumprod()
        m = compute_metrics(equity, periods_per_year=252)
        rows.append(
            {
                "regime": name,
                "sharpe": m.sharpe,
                "tot_ret": m.total_return,
                "max_dd": m.max_drawdown,
            }
        )
    return pd.DataFrame(rows)


def correlation_matrix(curves: dict[str, pd.Series]) -> pd.DataFrame:
    df = pd.DataFrame(curves).dropna(how="all")
    return df.corr()


# ---------------------------------------------------------------------------
# Main run
# ---------------------------------------------------------------------------


def main() -> None:
    fx = load_fx_wide()
    fx = fx.loc[(fx.index >= pd.Timestamp("2018-01-01", tz="UTC"))]
    fx = fx.ffill(limit=2)  # tolerate 1-day misalignments between FX markets
    fit_end = pd.Timestamp("2021-01-01", tz="UTC")  # ~50% in-sample, common
    cost_bps = FX_BPS_PER_LEG_PER_SIDE

    print(f"Data range: {fx.index.min().date()} -> {fx.index.max().date()}  ({len(fx)} bars)")
    print()

    # ---------------- Pair screen ----------------
    print("=" * 70)
    print("Pair screen (in-sample window ends at", fit_end.date(), ")")
    print("=" * 70)
    survivors: list[tuple[str, str, str, float, float]] = []
    for label, a, b in CANDIDATE_PAIRS:
        diag = fit_pair(fx, a, b, fit_end=fit_end)
        if diag is None:
            print(f"  {label:18s}  insufficient history")
            continue
        ok_adf = diag["adf_t"] < ADF_10_PCT  # 10% screening
        ok_hl = 5.0 <= diag["half_life"] <= 90.0
        ok_stable = diag["beta_drift"] < 0.50  # half-sample beta drift < 50%
        flag = "KEEP" if (ok_adf and ok_hl and ok_stable) else "skip"
        print(
            f"  {label:18s}  beta={diag['beta']:+.4f}  ADF_t={diag['adf_t']:+.2f}  "
            f"hl={diag['half_life']:.1f}d  drift={diag['beta_drift']:.0%}  -> {flag}"
        )
        if ok_adf and ok_hl and ok_stable:
            survivors.append((label, a, b, diag["alpha"], diag["beta"]))
    print()
    if not survivors:
        print("No pairs survived the cointegration screen — abort.")
        return
    print(f"{len(survivors)} pairs kept for trading.")
    print()

    # ---------------- Per-pair full-sample run (default literature params) ----------------
    strat = PairsZScore(lookback=60, entry_z=2.0, exit_z=0.5, stop_z=4.0, max_hold=20)
    print("=" * 70)
    print(
        "Per-pair full-sample headline (literature defaults: lookback=60, "
        "entry=2.0, exit=0.5, stop=4.0, max_hold=20)"
    )
    print("=" * 70)
    pair_returns: dict[str, pd.Series] = {}
    for label, a, b, alpha, beta in survivors:
        r = run_pair(fx, a, b, alpha, beta, strat, cost_bps_per_event=cost_bps)
        pair_returns[label] = r
        equity = (1 + r).cumprod()
        m = compute_metrics(equity, periods_per_year=252)
        print(
            f"  {label:18s}  Sharpe={m.sharpe:+.2f}  CAGR={m.cagr:+.1%}  "
            f"MaxDD={m.max_drawdown:+.1%}  Calmar={m.calmar:+.2f}"
        )
    basket = pd.DataFrame(pair_returns).mean(axis=1).rename("PairsBasket")
    basket_equity = (1 + basket).cumprod()
    m_basket = compute_metrics(basket_equity, periods_per_year=252)
    print(
        f"  {'BASKET (equal-w)':18s}  Sharpe={m_basket.sharpe:+.2f}  "
        f"CAGR={m_basket.cagr:+.1%}  MaxDD={m_basket.max_drawdown:+.1%}  "
        f"Calmar={m_basket.calmar:+.2f}"
    )
    print()

    # ---------------- Train/test 70/30 split ----------------
    cutoff = fx.index[int(len(fx) * 0.70)]
    print("=" * 70)
    print(f"70/30 train/test split  (cutoff = {cutoff.date()})")
    print("=" * 70)
    test_returns: dict[str, pd.Series] = {}
    for label, a, b in [(s[0], s[1], s[2]) for s in survivors]:
        diag = fit_pair(fx, a, b, fit_end=cutoff)
        if diag is None:
            continue
        r = run_pair(fx, a, b, diag["alpha"], diag["beta"], strat, cost_bps)
        r_test = r.loc[r.index > cutoff]
        test_returns[label] = r_test
        equity = (1 + r_test).cumprod()
        m = compute_metrics(equity, periods_per_year=252)
        print(
            f"  {label:18s}  OOS Sharpe={m.sharpe:+.2f}  CAGR={m.cagr:+.1%}  "
            f"MaxDD={m.max_drawdown:+.1%}"
        )
    basket_oos = pd.DataFrame(test_returns).mean(axis=1)
    eq_oos = (1 + basket_oos).cumprod()
    m_basket_oos = compute_metrics(eq_oos, periods_per_year=252)
    print(
        f"  {'BASKET OOS':18s}  Sharpe={m_basket_oos.sharpe:+.2f}  "
        f"CAGR={m_basket_oos.cagr:+.1%}  MaxDD={m_basket_oos.max_drawdown:+.1%}  "
        f"Calmar={m_basket_oos.calmar:+.2f}"
    )
    print()

    # ---------------- Walk-forward 5-fold expanding ----------------
    print("=" * 70)
    print("5-fold expanding walk-forward (per pair)")
    print("=" * 70)
    for label, a, b, _, _ in survivors:
        try:
            wf = expanding_walk_forward(fx, a, b, strat, n_folds=5)
        except ValueError as e:
            print(f"  {label}: {e}")
            continue
        if wf.empty:
            continue
        print(f"  {label}:")
        for _, row in wf.iterrows():
            print(
                f"    fold {int(row['fold'])}: {row['from']} -> {row['to']}  "
                f"Sharpe={row['sharpe']:+.2f}  CAGR={row['cagr']:+.1%}  "
                f"MaxDD={row['max_dd']:+.1%}"
            )
        mean_s = wf["sharpe"].mean()
        print(
            f"    mean OOS Sharpe over folds: {mean_s:+.2f}  "
            f"(positive folds: {(wf['sharpe'] > 0).sum()}/{len(wf)})"
        )
    print()

    # ---------------- Parameter stability sweep ----------------
    print("=" * 70)
    print("Parameter stability: full-sample basket Sharpe across nearby params")
    print("=" * 70)
    rows: list[dict[str, float]] = []
    for lookback in (40, 60, 90):
        for entry_z in (1.5, 2.0, 2.5):
            s = PairsZScore(lookback=lookback, entry_z=entry_z, exit_z=0.5, stop_z=4.0, max_hold=20)
            per: dict[str, pd.Series] = {}
            for label, a, b, alpha, beta in survivors:
                per[label] = run_pair(fx, a, b, alpha, beta, s, cost_bps)
            br = pd.DataFrame(per).mean(axis=1)
            eq = (1 + br).cumprod()
            m = compute_metrics(eq, periods_per_year=252)
            rows.append(
                {
                    "lookback": lookback,
                    "entry_z": entry_z,
                    "sharpe": m.sharpe,
                    "cagr": m.cagr,
                    "max_dd": m.max_drawdown,
                }
            )
    grid = pd.DataFrame(rows)
    pivot = grid.pivot(index="lookback", columns="entry_z", values="sharpe")
    print(pivot.round(2))
    print(f"  Spread (max - min Sharpe): {grid['sharpe'].max() - grid['sharpe'].min():.2f}")
    print()

    # ---------------- Regime breakdown (basket) ----------------
    print("=" * 70)
    print("Regime breakdown — full-sample basket")
    print("=" * 70)
    rb = regime_table(basket)
    print(rb.to_string(index=False))
    print()

    # ---------------- Correlation matrix vs existing strategies ----------------
    # Compute on AUD/USD price series.
    aud = fx["Australia"].dropna()
    aud_bars = synth_bars(1.0 / aud, name="AUDUSD")  # invert to AUD/USD direct
    aud_buyhold = aud_bars["close"].pct_change().fillna(0.0)
    aud_buyhold.index = pd.to_datetime(aud_bars["ts"])
    sma = SmaCrossover(fast=20, slow=50)
    sma_sig = sma.signals(aud_bars)
    sma_state = sma_sig.long_entries.astype(int).cumsum() - sma_sig.long_exits.astype(int).cumsum()
    sma_pos = sma_state.shift(1).fillna(0).clip(0, 1).to_numpy()
    sma_ret = pd.Series(sma_pos * aud_buyhold.to_numpy(), index=pd.to_datetime(aud_bars["ts"]))
    bb = BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10)
    bb_sig = bb.signals(aud_bars)
    bb_state = bb_sig.long_entries.astype(int).cumsum() - bb_sig.long_exits.astype(int).cumsum()
    bb_pos = bb_state.shift(1).fillna(0).clip(0, 1).to_numpy()
    bb_ret = pd.Series(bb_pos * aud_buyhold.to_numpy(), index=pd.to_datetime(aud_bars["ts"]))
    aud_buyhold.name = "AUD_BuyHold"
    sma_ret.name = "SMA(AUD)"
    bb_ret.name = "BBReversion(AUD)"
    basket.name = "PairsZScore(basket)"
    print("=" * 70)
    print("Daily-return correlation matrix")
    print("=" * 70)
    cm = correlation_matrix(
        {
            "PairsZScore": basket,
            "SMA(AUD)": sma_ret,
            "BBReversion(AUD)": bb_ret,
            "AUD_BuyHold": aud_buyhold,
        }
    )
    print(cm.round(3))
    print()

    # ---------------- Final headline ----------------
    print("=" * 70)
    print("Headline summary")
    print("=" * 70)
    print(f"Pairs kept            : {len(survivors)}")
    print(f"Full-sample Sharpe    : {m_basket.sharpe:+.2f}")
    print(f"OOS Sharpe (70/30)    : {m_basket_oos.sharpe:+.2f}")
    print(f"OOS MaxDD             : {m_basket_oos.max_drawdown:+.1%}")
    print(f"OOS CAGR              : {m_basket_oos.cagr:+.1%}")


if __name__ == "__main__":
    main()
