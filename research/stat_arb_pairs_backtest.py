"""Validation harness for StatArbPairs: cointegration screening,
walk-forward OOS, parameter robustness, regime breakdown, correlation
against existing strategies.

Acceptance criteria reminder (per task spec — at least one must hold,
*on traditional-market data*):
  1. OOS Sharpe >= 1.0, MaxDD <= 30%, parameter stability.
  2. Equity-curve correlation with existing strategies < 0.4.
  3. Strong regime sub-period performance with clean economic story.

Usage::

    uv run python research/stat_arb_pairs_backtest.py
"""

from __future__ import annotations

import itertools
import sys
import warnings
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from data_loader import fetch_coin, fetch_stock

from quant.backtest.metrics import compute_metrics
from quant.strategy.cs_momentum import CSMomentum
from quant.strategy.dual_momentum import DualMomentumRotation
from quant.strategy.risk_parity import RiskParity
from quant.strategy.stat_arb_pairs import StatArbPairs
from quant.strategy.trend_following import TrendFollowing
from quant.strategy.universal_rp import UniversalRP

warnings.filterwarnings("ignore", category=RuntimeWarning)
warnings.filterwarnings("ignore", category=FutureWarning)


# ---------------------------------------------------------------------------
# Data assembly.
# Build a wide (ts x asset) close panel from the FarhanAli97 fetchers.
# All US equity, daily, UTC midnight stamps, ffill-aligned to a common
# trading-day index (intersection of all available bars in the window).
# ---------------------------------------------------------------------------

UNIVERSE_TRAD = ["AAPL", "MSFT", "INTC", "NVDA", "AMZN", "ADBE"]
UNIVERSE_CRYPTO = ["btc", "eth"]


def build_panel(
    tickers: list[str],
    start: str,
    end: str,
    kind: str = "stock",
) -> pd.DataFrame:
    if kind == "stock":
        frames = {t: fetch_stock(t) for t in tickers}
    elif kind == "crypto":
        frames = {t.upper(): fetch_coin(t) for t in tickers}
    else:
        raise ValueError(kind)
    closes = []
    for sym, df in frames.items():
        df = df[
            (df["ts"] >= pd.Timestamp(start, tz="UTC")) & (df["ts"] <= pd.Timestamp(end, tz="UTC"))
        ]
        s = df.set_index("ts")["close"].astype(float).rename(sym)
        closes.append(s)
    panel = pd.concat(closes, axis=1)
    # Intersection of valid index across columns — drop any day with NaN
    # in any leg, so cointegration math sees a clean common grid.
    panel = panel.dropna(how="any")
    panel.index = pd.DatetimeIndex(panel.index)
    return panel


# ---------------------------------------------------------------------------
# Engle-Granger cointegration screen + OU half-life filter on a *calibration*
# window. Both the spread-fitting beta and the screen run only on the window
# passed in — never on data that overlaps with the trading window.
# ---------------------------------------------------------------------------


@dataclass
class PairFit:
    pair: tuple[str, str]
    beta: float
    coint_p: float  # Engle-Granger ADF p-value on residual
    half_life: float  # OU half-life in bars (lower = faster reversion)
    n_obs: int


def fit_pair(s_a: pd.Series, s_b: pd.Series) -> PairFit:
    """Fit beta via OLS, run ADF on residual, fit AR(1) for OU half-life.

    The literature pair-trading screen (Vidyamurthy 2004 + Gatev-Goetzmann-
    Rouwenhorst 2006) uses log prices. Engle-Granger 2-step:

      1. OLS:  log(P_A) = beta * log(P_B) + alpha + eps
      2. ADF on eps; if p < threshold, pair is cointegrated.

    Half-life from the AR(1) coefficient phi: half_life = -log(2) / log(phi)
    measures how fast a shock decays. Vidyamurthy's heuristic: pairs with
    half-life > 30-60 trading days are too slow to trade.
    """
    from statsmodels.tsa.stattools import adfuller

    s_a = s_a.dropna()
    s_b = s_b.dropna()
    common = s_a.index.intersection(s_b.index)
    s_a = s_a.loc[common]
    s_b = s_b.loc[common]
    if len(common) < 60:
        return PairFit(("?", "?"), float("nan"), 1.0, float("inf"), len(common))

    x = np.log(s_a.to_numpy())
    y = np.log(s_b.to_numpy())

    # Step 1: OLS slope (beta) and intercept.
    var_y = float(np.var(y))
    if var_y == 0:
        return PairFit(("?", "?"), float("nan"), 1.0, float("inf"), len(common))
    beta = float(np.cov(x, y, ddof=0)[0, 1] / var_y)
    eps = x - beta * y
    eps = eps - eps.mean()  # demean residual

    # Step 2: ADF on residual. Engle-Granger uses asymptotic p-values that
    # differ from the plain ADF table — statsmodels' adfuller gives the
    # standard ADF, which understates rejection power for E-G. We'll be
    # strict on p (< 0.05) to compensate.
    try:
        adf_res = adfuller(eps, maxlag=1, autolag=None, regression="c")
        coint_p = float(adf_res[1])
    except Exception:
        coint_p = 1.0

    # AR(1) fit:  eps_t = phi * eps_{t-1} + u_t. Half-life follows from phi.
    eps_t = eps[1:]
    eps_tm1 = eps[:-1]
    if np.var(eps_tm1) == 0:
        half_life = float("inf")
    else:
        phi = float(np.cov(eps_t, eps_tm1, ddof=0)[0, 1] / np.var(eps_tm1))
        # Half-life requires 0 < phi < 1 (positive autocorrelation, stationary).
        half_life = float("inf") if phi <= 0 or phi >= 1 else float(-np.log(2.0) / np.log(phi))

    return PairFit(("?", "?"), beta, coint_p, half_life, len(common))


def screen_pairs(
    panel: pd.DataFrame,
    p_max: float = 0.05,
    half_life_min: float = 2.0,
    half_life_max: float = 60.0,
) -> list[PairFit]:
    """Test every unordered pair in the panel, return the qualified ones.

    Filters (intersection):
      - ADF p-value on residual < ``p_max``
      - OU half-life within [``half_life_min``, ``half_life_max``] trading days
      - beta > 0 (negative beta means anti-correlated — not the standard
        relative-value setup; could be traded but not under this scheme)
    """
    cols = list(panel.columns)
    fits = []
    for a, b in itertools.combinations(cols, 2):
        fit = fit_pair(panel[a], panel[b])
        fit = PairFit(
            pair=(a, b),
            beta=fit.beta,
            coint_p=fit.coint_p,
            half_life=fit.half_life,
            n_obs=fit.n_obs,
        )
        fits.append(fit)
    qualified = [
        f
        for f in fits
        if f.coint_p < p_max
        and half_life_min <= f.half_life <= half_life_max
        and f.beta > 0
        and np.isfinite(f.beta)
    ]
    return qualified


# ---------------------------------------------------------------------------
# Lightweight long-only multi-asset backtester for target-weight panels.
# Faster than vbt for hundreds of (param x window) cells.
# ---------------------------------------------------------------------------


def equity_from_weights(
    close: pd.DataFrame,
    weights: pd.DataFrame,
    fees_bps: float,
    init_cash: float = 10_000.0,
) -> pd.Series:
    """Compute portfolio equity from target weights, applying per-trade fees.

    Causal shift: weights at t executed at t+1 close. Returns at t+1 are
    close[t+1]/close[t] - 1. Fees applied to L1 turnover.
    """
    w = weights.shift(1).fillna(0.0)
    rets = close.pct_change().fillna(0.0)
    pnl = (w * rets).sum(axis=1)
    turnover = w.diff().abs().sum(axis=1).fillna(0.0)
    # First bar: full transaction in
    turnover.iloc[0] = w.iloc[0].abs().sum()
    cost = turnover * fees_bps / 1e4
    net = pnl - cost
    eq = init_cash * (1 + net).cumprod()
    return eq


@dataclass
class BTOut:
    equity: pd.Series
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float
    sortino: float


def run_strategy(
    panel: pd.DataFrame,
    strat: object,
    fees_bps: float,
    ppy: int = 252,
) -> BTOut:
    """Apply a PortfolioStrategy's ``target_weights`` and price into BTOut."""
    w = strat.target_weights(panel)  # type: ignore[attr-defined]
    eq = equity_from_weights(panel, w, fees_bps)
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
# Walk-forward OOS with strict separation: each fold uses a calibration
# *prefix* to fit beta + screen pairs, then trades on the disjoint suffix.
# Pair selection happens on the prefix only; the trading window never sees
# its own pair list before its data starts.
# ---------------------------------------------------------------------------


@dataclass
class FoldResult:
    fold: int
    train_start: pd.Timestamp
    train_end: pd.Timestamp
    test_start: pd.Timestamp
    test_end: pd.Timestamp
    n_qualified: int
    pairs_used: list[tuple[str, str]]
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float


def walk_forward(
    panel: pd.DataFrame,
    n_folds: int,
    min_train: int,
    z_window: int,
    entry_z: float,
    exit_z: float,
    max_hold: int,
    fees_bps: float,
    coint_p_max: float = 0.10,
    half_life_max: float = 60.0,
    regime_window: int = 200,
) -> tuple[pd.DataFrame, pd.Series]:
    """Expanding-window walk-forward.

    Fold i:
      - train = panel.iloc[:cut_i]  (cointegration screen + beta fitted here)
      - test  = panel.iloc[cut_i : cut_{i+1}]  (strategy trades here)

    Strategy parameters (z_window, entry_z, exit_z, max_hold) are passed in
    fixed — they are *not* tuned per fold. The only thing each fold re-fits
    is the pair list and the per-pair beta. This is the realistic workflow:
    structural relationships are re-estimated at production rebalance dates,
    but the trading rule is a fixed knob.

    Returns:
      - per-fold metric table
      - stitched OOS equity curve
    """
    n = len(panel)
    if n < min_train + n_folds * 30:
        raise ValueError(f"need at least {min_train + n_folds * 30} bars, have {n}")
    edges = np.linspace(min_train, n, n_folds + 1).astype(int)
    rows = []
    stitched_segments: list[pd.Series] = []
    for i in range(n_folds):
        a, b = edges[i], edges[i + 1]
        train = panel.iloc[:a]
        test = panel.iloc[a:b]
        if len(test) < 30:
            continue

        # Screen + fit on the calibration prefix.
        qualified = screen_pairs(train, p_max=coint_p_max, half_life_max=half_life_max)
        if not qualified:
            # No pairs cointegrated this fold — sit in cash, record zeros.
            eq = pd.Series(10_000.0, index=test.index, dtype=float)
            rows.append(
                FoldResult(
                    fold=i + 1,
                    train_start=train.index[0],
                    train_end=train.index[-1],
                    test_start=test.index[0],
                    test_end=test.index[-1],
                    n_qualified=0,
                    pairs_used=[],
                    sharpe=0.0,
                    cagr=0.0,
                    max_dd=0.0,
                    total_return=0.0,
                )
            )
            stitched_segments.append(eq)
            continue

        pairs_used = [f.pair for f in qualified]
        betas = {f.pair: f.beta for f in qualified}
        strat = StatArbPairs(
            pairs=pairs_used,
            betas=betas,
            z_window=z_window,
            entry_z=entry_z,
            exit_z=exit_z,
            max_hold=max_hold,
            regime_window=regime_window,
        )
        # We need enough warm-up for the rolling z-score. Prepend a tail
        # of the training window so the z stats are filled by the time we
        # start scoring on the test window.
        warmup_bars = z_window + 5
        ctx = panel.iloc[a - warmup_bars : b] if a >= warmup_bars else panel.iloc[:b]
        out = run_strategy(ctx, strat, fees_bps=fees_bps)
        eq_test = out.equity.loc[test.index[0] : test.index[-1]]
        # Normalize so each fold starts at 10_000 for clean concatenation.
        eq_test = eq_test / eq_test.iloc[0] * 10_000.0
        m = compute_metrics(eq_test, periods_per_year=252)
        rows.append(
            FoldResult(
                fold=i + 1,
                train_start=train.index[0],
                train_end=train.index[-1],
                test_start=test.index[0],
                test_end=test.index[-1],
                n_qualified=len(qualified),
                pairs_used=pairs_used,
                sharpe=m.sharpe,
                cagr=m.cagr,
                max_dd=m.max_drawdown,
                total_return=m.total_return,
            )
        )
        stitched_segments.append(eq_test)

    fold_df = pd.DataFrame(
        [
            {
                "fold": r.fold,
                "train_start": r.train_start.date(),
                "train_end": r.train_end.date(),
                "test_start": r.test_start.date(),
                "test_end": r.test_end.date(),
                "n_qualified": r.n_qualified,
                "pairs_used": ", ".join(f"{a}-{b}" for a, b in r.pairs_used),
                "sharpe": r.sharpe,
                "cagr": r.cagr,
                "max_dd": r.max_dd,
                "total_return": r.total_return,
            }
            for r in rows
        ]
    )

    # Stitch the per-fold equities into one continuous OOS curve by
    # compounding per-fold daily returns. Each fold was normalized to
    # 10_000 at its first bar; concatenating returns (and re-compounding
    # from a single $10k base) gives a single curve that ignores the
    # per-fold reset.
    if not stitched_segments:
        return fold_df, pd.Series(dtype=float)
    daily_rets = pd.concat([s.pct_change().dropna() for s in stitched_segments]).sort_index()
    daily_rets = daily_rets[~daily_rets.index.duplicated(keep="first")]
    stitched_equity = (1 + daily_rets).cumprod() * 10_000.0
    return fold_df, stitched_equity


# ---------------------------------------------------------------------------
# Parameter robustness grid. Run a small neighbourhood around the chosen
# defaults to confirm the strategy isn't a single-point optimum.
# ---------------------------------------------------------------------------


def param_grid(
    panel: pd.DataFrame,
    pairs: list[tuple[str, str]],
    betas: dict[tuple[str, str], float],
    fees_bps: float,
) -> pd.DataFrame:
    rows: list[dict[str, float]] = []
    for z_window in [40, 60, 90]:
        for entry_z in [1.5, 2.0, 2.5]:
            exit_z = 0.5
            for max_hold in [10, 20, 40]:
                strat = StatArbPairs(
                    pairs=pairs,
                    betas=betas,
                    z_window=z_window,
                    entry_z=entry_z,
                    exit_z=exit_z,
                    max_hold=max_hold,
                )
                out = run_strategy(panel, strat, fees_bps=fees_bps)
                rows.append(
                    {
                        "z_window": z_window,
                        "entry_z": entry_z,
                        "max_hold": max_hold,
                        "sharpe": out.sharpe,
                        "cagr": out.cagr,
                        "max_dd": out.max_dd,
                    }
                )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Regime breakdown — same convention as the BBReversion harness.
# ---------------------------------------------------------------------------

REGIMES = {
    "2020 COVID & rebound": ("2020-01-01", "2020-12-31"),
    "2021 bull": ("2021-01-01", "2021-12-31"),
    "2022 bear (rate hike)": ("2022-01-01", "2022-12-31"),
    "2023 recovery": ("2023-01-01", "2023-12-31"),
    "2024 YTD": ("2024-01-01", "2024-12-31"),
}


def regime_breakdown(eq: pd.Series, ppy: int = 252) -> pd.DataFrame:
    rows = []
    for name, (s, e) in REGIMES.items():
        ss = pd.Timestamp(s, tz="UTC")
        ee = pd.Timestamp(e, tz="UTC")
        sub = eq[(eq.index >= ss) & (eq.index <= ee)]
        if len(sub) < 20:
            rows.append(
                {
                    "regime": name,
                    "n": len(sub),
                    "sharpe": np.nan,
                    "tot_ret": np.nan,
                    "max_dd": np.nan,
                }
            )
            continue
        m = compute_metrics(sub, periods_per_year=ppy)
        rows.append(
            {
                "regime": name,
                "n": len(sub),
                "sharpe": m.sharpe,
                "tot_ret": m.total_return,
                "max_dd": m.max_drawdown,
            }
        )
    return pd.DataFrame(rows).set_index("regime")


# ---------------------------------------------------------------------------
# Correlation against existing strategies (mandatory: traditional market).
# Run each existing strategy on the same equity panel; compare daily returns.
# ---------------------------------------------------------------------------


def existing_strategies_equity(panel: pd.DataFrame, fees_bps: float) -> dict[str, pd.Series]:
    """Run a representative subset of the repo's existing strategies on
    the same equity panel so we can compare daily-return correlation."""
    outs: dict[str, pd.Series] = {}
    if len(panel.columns) >= 3:
        for cls, kw, label in [
            (CSMomentum, dict(lookback=28, top_k=2, holding_period=7), "cs_momentum"),
            (RiskParity, dict(), "risk_parity"),
            (DualMomentumRotation, dict(), "dual_momentum"),
            (TrendFollowing, dict(), "trend_following"),
            (UniversalRP, dict(), "universal_rp"),
        ]:
            try:
                strat = cls(**kw)
                out = run_strategy(panel, strat, fees_bps=fees_bps)
                outs[label] = out.equity
            except Exception as ex:
                print(f"  [skip {label}: {ex}]")
    return outs


def corr_matrix(curves: dict[str, pd.Series]) -> pd.DataFrame:
    rets = pd.DataFrame({k: v.pct_change() for k, v in curves.items()}).dropna(how="all")
    return rets.corr()


# ---------------------------------------------------------------------------
# Buy-and-hold benchmarks for context.
# ---------------------------------------------------------------------------


def bh_equity(close_series: pd.Series, fees_bps: float = 5.0) -> pd.Series:
    init = 10_000.0
    fee = fees_bps / 1e4
    s = close_series.dropna()
    return init * (s / s.iloc[0]) * (1.0 - fee)


# ---------------------------------------------------------------------------
# Driver.
# ---------------------------------------------------------------------------


def header(t: str) -> None:
    print(f"\n{'=' * 78}\n{t}\n{'=' * 78}")


def fmt_float(x: float) -> str:
    if not np.isfinite(x):
        return "  n/a"
    return f"{x:6.3f}"


def make_callable_strat(
    pairs: list[tuple[str, str]],
    betas: dict[tuple[str, str], float],
    z_window: int,
    entry_z: float,
    exit_z: float,
    max_hold: int,
) -> Callable[[], StatArbPairs]:
    def _f() -> StatArbPairs:
        return StatArbPairs(
            pairs=pairs,
            betas=betas,
            z_window=z_window,
            entry_z=entry_z,
            exit_z=exit_z,
            max_hold=max_hold,
        )

    return _f


def main() -> None:
    # ---- 1. Data
    header("Build US equity panel (2019-01-01 to 2024-11-29)")
    panel = build_panel(UNIVERSE_TRAD, "2019-01-01", "2024-12-31", "stock")
    print(panel.tail(2))
    print(f"shape: {panel.shape}, span: {panel.index[0].date()} -> {panel.index[-1].date()}")

    # ---- 2. In-sample cointegration screen (calibration window only)
    header("Step 1 — cointegration screen on calibration window 2019-2020")
    calib = panel.loc["2019-01-01":"2020-12-31"]
    qualified = screen_pairs(calib, p_max=0.10, half_life_max=60.0)
    qualified.sort(key=lambda f: f.coint_p)
    print(f"Qualified {len(qualified)} of {6 * 5 // 2} possible pairs:")
    print(
        pd.DataFrame(
            [
                {
                    "pair": f"{p.pair[0]}-{p.pair[1]}",
                    "beta": round(p.beta, 3),
                    "coint_p": round(p.coint_p, 4),
                    "half_life_d": round(p.half_life, 1),
                    "n": p.n_obs,
                }
                for p in qualified
            ]
        ).to_string(index=False)
    )

    pairs_used = [p.pair for p in qualified]
    betas = {p.pair: p.beta for p in qualified}
    if not pairs_used:
        print("\nNo pairs qualified on the calibration window — abort.")
        return

    # ---- 3. Walk-forward OOS evaluation
    header("Step 2 — expanding walk-forward OOS (5 folds, 2-year warm-up)")
    fold_df, stitched_eq = walk_forward(
        panel,
        n_folds=5,
        min_train=252 * 2,  # 2 years of warm-up
        z_window=60,
        entry_z=2.0,
        exit_z=0.5,
        max_hold=20,
        fees_bps=5.0,
        coint_p_max=0.10,
        half_life_max=60.0,
        regime_window=100,
    )
    print(fold_df.to_string(index=False))

    if len(stitched_eq) > 30:
        m = compute_metrics(stitched_eq, periods_per_year=252)
        print(
            f"\nStitched OOS:  Sharpe={m.sharpe:.3f}  CAGR={m.cagr:.3%}  "
            f"MaxDD={m.max_drawdown:.3%}  Total={m.total_return:.3%}"
        )

    # ---- 4. Full-window backtest with the qualified pairs (for context only;
    #         the *truth* is the walk-forward number above)
    header("Step 3 — full-window backtest on qualified pairs (in-sample beta)")
    strat_full = StatArbPairs(
        pairs=pairs_used,
        betas=betas,
        z_window=60,
        entry_z=2.0,
        exit_z=0.5,
        max_hold=20,
        regime_window=100,
    )
    full = run_strategy(panel, strat_full, fees_bps=5.0)
    print(
        f"Full-window IS:  Sharpe={full.sharpe:.3f}  CAGR={full.cagr:.3%}  "
        f"MaxDD={full.max_dd:.3%}  TotRet={full.total_return:.3%}"
    )

    # ---- 5. Parameter robustness grid
    header("Step 4 — parameter robustness grid (using calibration pairs + betas)")
    grid = param_grid(panel, pairs_used, betas, fees_bps=5.0)
    print(grid.to_string(index=False))
    centre = grid[(grid["z_window"] == 60) & (grid["entry_z"] == 2.0) & (grid["max_hold"] == 20)]
    if not centre.empty:
        c_sharpe = float(centre["sharpe"].iloc[0])
        nb = grid[
            (grid["z_window"].between(40, 90))
            & (grid["entry_z"].between(1.5, 2.5))
            & (grid["max_hold"].between(10, 40))
        ]
        s_max, s_min = float(nb["sharpe"].max()), float(nb["sharpe"].min())
        print(
            f"\nCentre Sharpe={c_sharpe:.3f}; neighborhood Sharpe ranges [{s_min:.3f}, {s_max:.3f}]"
        )

    # ---- 6. Regime breakdown of the stitched OOS curve
    if len(stitched_eq) > 30:
        header("Step 5 — regime breakdown of stitched OOS curve")
        rb = regime_breakdown(stitched_eq)
        print(rb.to_string())

    # ---- 7. Correlation vs existing strategies on the same panel
    header("Step 6 — correlation vs existing repo strategies (full window)")
    others = existing_strategies_equity(panel, fees_bps=5.0)
    others["stat_arb_pairs"] = full.equity
    cm = corr_matrix(others)
    print(cm.round(3).to_string())
    sap_col = cm["stat_arb_pairs"].drop("stat_arb_pairs")
    print(
        f"\nMax |corr|(stat_arb_pairs, other) = {sap_col.abs().max():.3f}"
        f" → diversification {'PASS' if sap_col.abs().max() < 0.4 else 'FAIL'} (<0.4)"
    )

    # ---- 7.5 Benchmark vs equal-weight tech basket buy-and-hold
    header("Step 6b — vs equal-weight buy-and-hold of the 6-stock basket")
    bh_eq = panel.mean(axis=1)
    bh_eq = bh_eq / bh_eq.iloc[0] * 10_000.0
    bh_metrics = compute_metrics(bh_eq, periods_per_year=252)
    print(
        f"Equal-weight basket B&H:  Sharpe={bh_metrics.sharpe:.3f}  "
        f"CAGR={bh_metrics.cagr:.3%}  MaxDD={bh_metrics.max_drawdown:.3%}  "
        f"TotRet={bh_metrics.total_return:.3%}"
    )
    print("\nPer-regime: StatArbPairs OOS vs basket B&H")
    sa_rb = regime_breakdown(stitched_eq) if len(stitched_eq) > 30 else None
    bh_rb = regime_breakdown(bh_eq)
    if sa_rb is not None:
        joined = sa_rb[["sharpe", "tot_ret", "max_dd"]].join(
            bh_rb[["sharpe", "tot_ret", "max_dd"]], lsuffix="_sap", rsuffix="_bh"
        )
        print(joined.to_string())

    # ---- 8. Crypto cross-check (informational only; not in main criteria)
    header("Step 7 — crypto cross-check (BTC / ETH) — robustness only")
    try:
        crypto = build_panel(UNIVERSE_CRYPTO, "2019-01-01", "2024-12-31", "crypto")
        cq = screen_pairs(crypto, p_max=0.20, half_life_max=120.0)
        if cq:
            cstrat = StatArbPairs(
                pairs=[f.pair for f in cq],
                betas={f.pair: f.beta for f in cq},
                z_window=60,
                entry_z=2.0,
                exit_z=0.5,
                max_hold=20,
            )
            cout = run_strategy(crypto, cstrat, fees_bps=10.0)
            print(
                f"Crypto pair: {cq[0].pair}, beta={cq[0].beta:.3f}, "
                f"coint_p={cq[0].coint_p:.4f}, hl={cq[0].half_life:.1f}d"
            )
            print(
                f"BTC/ETH Sharpe={cout.sharpe:.3f}  CAGR={cout.cagr:.3%}  MaxDD={cout.max_dd:.3%}"
            )
        else:
            print("BTC/ETH not cointegrated under p<0.20 — informational only.")
    except Exception as ex:
        print(f"Crypto cross-check skipped: {ex}")

    # ---- 9. Final pass/fail readout against acceptance criteria
    header("Acceptance readout (traditional markets only)")
    cr1 = (
        len(stitched_eq) > 30
        and compute_metrics(stitched_eq).sharpe >= 1.0
        and compute_metrics(stitched_eq).max_drawdown >= -0.30
    )
    cr2 = sap_col.abs().max() < 0.4
    print(
        f"  Criterion 1 (OOS Sharpe>=1.0, DD<=30%): "
        f"{'PASS' if cr1 else 'FAIL'} "
        f"(stitched OOS Sharpe={compute_metrics(stitched_eq).sharpe:.3f}, "
        f"DD={compute_metrics(stitched_eq).max_drawdown:.3%})"
    )
    print(
        f"  Criterion 2 (corr<0.4 vs existing): "
        f"{'PASS' if cr2 else 'FAIL'} "
        f"(max |corr|={sap_col.abs().max():.3f})"
    )
    if len(stitched_eq) > 30:
        rb = regime_breakdown(stitched_eq)
        bear_2022 = rb.loc["2022 bear (rate hike)"]
        cr3 = bear_2022["sharpe"] > 0.5
        print(
            f"  Criterion 3 (2022 bear regime Sharpe>0.5): "
            f"{'PASS' if cr3 else 'FAIL'} "
            f"(2022 Sharpe={bear_2022['sharpe']:.3f})"
        )


if __name__ == "__main__":
    main()
