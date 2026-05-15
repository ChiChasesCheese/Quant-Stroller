"""End-to-end validation harness for CSReversal on G10 FX.

The agent network sandbox can only reach ``raw.githubusercontent.com`` so we
use the US-Fed-H.10-style daily FX panel from ``datasets/exchange-rates``
(see ``data_loader.fetch_fx_g10``). The panel is 9 currencies vs USD,
daily, 1971-2026, inverted to "USD per foreign currency" so the strategy's
"long the column" semantics give "long that currency vs USD".

What this script computes
-------------------------

1. Headline metrics over the full traditional-market sample
   (1999-2026, 9 G10 FX vs USD).
2. 70/30 in-sample / out-of-sample split. The strategy is parameter-light
   and we do **NOT** tune on the IS — we run a default-parameter pass and
   a small literature-grounded grid and report both. OOS metrics are the
   ones that count for acceptance.
3. 5-fold expanding walk-forward Sharpe. Tests if the strategy is reliable
   across regimes.
4. Parameter sensitivity grid (3 lookbacks x 3 holding periods x 3 bottom_k
   = 27 combinations). Stability check.
5. Regime breakdown: 2020-COVID, 2021 USD-weakness, 2022 (Fed hiking,
   USD-strong / EM-stress), 2023-2025.
6. Correlation matrix of CSReversal daily returns vs every existing
   PortfolioStrategy in ``src/quant/strategy`` evaluated on the same FX
   panel.
7. Optional crypto cross-validation (acceptance is determined by FX
   numbers per task brief; crypto is corroboration only).

Costs: 2 bps per side on FX (task spec).
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

# Ensure ``research.data_loader`` is importable when this is run from repo root
# OR from inside ``research/`` directly.
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from cs_reversal_strategy import CSReversal  # noqa: E402
from data_loader import fetch_coin, fetch_fx_g10  # noqa: E402

from quant.backtest.metrics import compute_metrics  # noqa: E402
from quant.backtest.portfolio_engine import PortfolioEngine  # noqa: E402
from quant.strategy.cs_momentum import CSMomentum  # noqa: E402
from quant.strategy.dual_momentum import DualMomentumRotation  # noqa: E402
from quant.strategy.portfolio_base import PortfolioStrategy  # noqa: E402
from quant.strategy.risk_parity import RiskParity  # noqa: E402
from quant.strategy.trend_following import TrendFollowing  # noqa: E402

PERIODS_PER_YEAR_FX = 252
FX_FEES_BPS = 2.0
CRYPTO_FEES_BPS = 10.0


# -----------------------------------------------------------------------------
# Universe builders
# -----------------------------------------------------------------------------


def fx_panel(start: str = "1999-01-04", end: str | None = None) -> pd.DataFrame:
    """Daily G10 FX close panel, weekday-only, holes ffilled."""
    raw = fetch_fx_g10()
    df = raw.loc[start:end] if end is not None else raw.loc[start:]
    # Restrict to weekdays. The Fed doesn't publish on weekends; restricting
    # to Mon-Fri removes long ffilled gaps that would inflate "trading days".
    df = df[df.index.weekday < 5]
    # Holiday gaps inside the week (one currency missing a day): ffill.
    df = df.ffill()
    df = df.dropna(how="any")  # drop the early days where EUR < 1999 etc.
    return df


def crypto_panel(start: str = "2019-01-01") -> pd.DataFrame:
    """Multi-coin daily close. Crypto trades 7 days a week."""
    coins = ["btc", "eth", "ltc", "xrp", "ada", "bnb", "doge"]
    cols = {}
    for c in coins:
        df = fetch_coin(c).set_index("ts")["close"]
        cols[c.upper()] = df
    wide = pd.concat(cols, axis=1).sort_index()
    wide = wide.loc[start:]
    wide = wide.ffill()
    wide = wide.dropna(how="any")
    return wide


# -----------------------------------------------------------------------------
# Backtest helpers
# -----------------------------------------------------------------------------


def run_strategy(
    strat: PortfolioStrategy,
    close: pd.DataFrame,
    fees_bps: float,
    periods_per_year: int,
) -> pd.Series:
    """Return the equity curve for ``strat`` on ``close``."""
    w = strat.target_weights(close)
    engine = PortfolioEngine(
        init_cash=10_000.0,
        fees_bps=fees_bps,
        periods_per_year=periods_per_year,
    )
    res = engine.run(close, w)
    return res.equity


def summarise(equity: pd.Series, periods_per_year: int, label: str = "") -> dict[str, float]:
    res = compute_metrics(equity.dropna(), periods_per_year=periods_per_year)
    out = res.summary()
    if label:
        out["label"] = label  # type: ignore[assignment]
    return out


# -----------------------------------------------------------------------------
# Walk-forward
# -----------------------------------------------------------------------------


@dataclass
class FoldResult:
    fold: int
    start: pd.Timestamp
    end: pd.Timestamp
    sharpe: float
    cagr: float
    max_dd: float


def expanding_walk_forward(
    close: pd.DataFrame,
    make_strategy: Callable[[], PortfolioStrategy],
    n_folds: int,
    min_train: int,
    fees_bps: float,
    periods_per_year: int,
) -> list[FoldResult]:
    """Expanding-window walk-forward: contiguous OOS folds after the warmup."""
    n = len(close)
    if min_train >= n:
        return []
    fold_size = (n - min_train) // n_folds
    if fold_size < 30:
        return []  # not enough data for meaningful folds
    out: list[FoldResult] = []
    strat = make_strategy()
    full_eq = run_strategy(strat, close, fees_bps=fees_bps, periods_per_year=periods_per_year)
    # The full equity curve is constructed once on the full panel; each fold
    # picks a contiguous OOS slice. Because the strategy is parameter-light
    # (no IS tuning), this matches Antonacci/AQR-style WF: same params, slice
    # the equity into windows and report Sharpe per slice.
    for f in range(n_folds):
        a = min_train + f * fold_size
        b = min(min_train + (f + 1) * fold_size, n)
        eq_slice = full_eq.iloc[a:b]
        m = compute_metrics(eq_slice, periods_per_year=periods_per_year)
        out.append(
            FoldResult(
                fold=f + 1,
                start=eq_slice.index[0],
                end=eq_slice.index[-1],
                sharpe=m.sharpe,
                cagr=m.cagr,
                max_dd=m.max_drawdown,
            )
        )
    return out


# -----------------------------------------------------------------------------
# Existing-strategy benchmarks for the correlation matrix
# -----------------------------------------------------------------------------


def existing_strategy_equity_on(
    close: pd.DataFrame, fees_bps: float, periods_per_year: int
) -> dict[str, pd.Series]:
    """Run every existing repository strategy on the same close panel.

    The strategies that need a ``safe_asset`` column are skipped when no such
    column exists in the panel.
    """
    out: dict[str, pd.Series] = {}

    out["CSMomentum_lb10_k3_h5"] = run_strategy(
        CSMomentum(lookback=10, top_k=3, holding_period=5, min_valid_history=20),
        close,
        fees_bps=fees_bps,
        periods_per_year=periods_per_year,
    )
    out["CSMomentum_lb60_k3_h21"] = run_strategy(
        CSMomentum(lookback=60, top_k=3, holding_period=21, min_valid_history=70),
        close,
        fees_bps=fees_bps,
        periods_per_year=periods_per_year,
    )
    out["TrendFollowing_d20_d10"] = run_strategy(
        TrendFollowing(entry_lookback=20, exit_lookback=10),
        close,
        fees_bps=fees_bps,
        periods_per_year=periods_per_year,
    )
    out["RiskParity_60d"] = run_strategy(
        RiskParity(vol_window=60, rebalance_days=21),
        close,
        fees_bps=fees_bps,
        periods_per_year=periods_per_year,
    )
    # Dual momentum needs a "safe_asset". On FX, use JPY (the traditional
    # risk-off currency); on crypto we skip it (no risk-free asset).
    if "JPY" in close.columns:
        out["DualMomentum_JPY"] = run_strategy(
            DualMomentumRotation(safe_asset="JPY", lookback_days=126, rebalance_days=21),
            close,
            fees_bps=fees_bps,
            periods_per_year=periods_per_year,
        )
    # Buy-and-hold equal-weight as a baseline.
    bh_weights = pd.DataFrame(1.0 / close.shape[1], index=close.index, columns=close.columns)
    eng = PortfolioEngine(init_cash=10_000.0, fees_bps=fees_bps, periods_per_year=periods_per_year)
    out["BuyHoldEqualWeight"] = eng.run(close, bh_weights).equity
    return out


def correlation_matrix(curves: dict[str, pd.Series]) -> pd.DataFrame:
    rets = pd.DataFrame({k: v.pct_change() for k, v in curves.items()}).dropna(how="all")
    return rets.corr()


# -----------------------------------------------------------------------------
# Regime breakdown
# -----------------------------------------------------------------------------


REGIMES = {
    "2020 COVID": ("2020-01-01", "2020-12-31"),
    "2021 USD-weak": ("2021-01-01", "2021-12-31"),
    "2022 Fed-hike / USD-strong": ("2022-01-01", "2022-12-31"),
    "2023 recovery": ("2023-01-01", "2023-12-31"),
    "2024 carry-on": ("2024-01-01", "2024-12-31"),
    "2025-2026 latest": ("2025-01-01", None),
}


def regime_table(equity: pd.Series, periods_per_year: int) -> pd.DataFrame:
    rows = []
    for label, (a, b) in REGIMES.items():
        seg = equity.loc[a:b] if b is not None else equity.loc[a:]
        if len(seg) < 20:
            continue
        m = compute_metrics(seg, periods_per_year=periods_per_year)
        rows.append(
            {
                "regime": label,
                "n_days": len(seg),
                "tot_ret": m.total_return,
                "sharpe": m.sharpe,
                "max_dd": m.max_drawdown,
            }
        )
    return pd.DataFrame(rows)


# -----------------------------------------------------------------------------
# Parameter grid
# -----------------------------------------------------------------------------


def param_grid_table(
    close: pd.DataFrame,
    fees_bps: float,
    periods_per_year: int,
    oos_start: str | None = None,
) -> pd.DataFrame:
    """Cross product of (lookback x bottom_k x holding_period).

    If ``oos_start`` is given, report Sharpe only over the OOS slice; otherwise
    over the full sample. We report the full-sample variant *first*, then the
    OOS variant in a second pass, in the main script.
    """
    grid_lookback = [5, 10, 21]
    grid_bottom_k = [2, 3, 4]
    grid_hold = [3, 5, 10]
    rows = []
    for lb in grid_lookback:
        for k in grid_bottom_k:
            for h in grid_hold:
                strat = CSReversal(
                    lookback=lb,
                    bottom_k=k,
                    holding_period=h,
                    min_valid_history=max(30, lb + 5),
                    trend_window=200,
                )
                eq = run_strategy(
                    strat, close, fees_bps=fees_bps, periods_per_year=periods_per_year
                )
                if oos_start is not None:
                    eq = eq.loc[oos_start:]
                m = compute_metrics(eq, periods_per_year=periods_per_year)
                rows.append(
                    {
                        "lookback": lb,
                        "bottom_k": k,
                        "holding": h,
                        "sharpe": m.sharpe,
                        "cagr": m.cagr,
                        "max_dd": m.max_drawdown,
                    }
                )
    return pd.DataFrame(rows)


# -----------------------------------------------------------------------------
# Main
# -----------------------------------------------------------------------------


def banner(s: str) -> None:
    print()
    print("=" * 78)
    print(s)
    print("=" * 78)


def main() -> None:
    pd.set_option("display.float_format", "{:,.4f}".format)
    pd.set_option("display.width", 130)
    pd.set_option("display.max_columns", 20)

    banner("Loading G10 FX panel")
    fx = fx_panel(start="1999-01-04")
    print(f"FX panel:  {fx.shape}  ({fx.index.min().date()} → {fx.index.max().date()})")
    print("Cols:", list(fx.columns))

    # ----- Headline default-parameter run -----
    # All literature defaults: lookback=10, bottom_k=3, holding_period=5,
    # trend_window=200 (Connors-Alvarez / BBReversion default).
    banner("CSReversal headline run — FX, default params (lb=10, k=3, h=5, t=200)")
    default = CSReversal(
        lookback=10,
        bottom_k=3,
        holding_period=5,
        min_valid_history=30,
        trend_window=200,
    )
    eq_full = run_strategy(default, fx, fees_bps=FX_FEES_BPS, periods_per_year=PERIODS_PER_YEAR_FX)
    full_metrics = compute_metrics(eq_full, periods_per_year=PERIODS_PER_YEAR_FX)
    print(
        f"Full sample {fx.index.min().date()} → {fx.index.max().date()}: "
        f"Sharpe {full_metrics.sharpe:.3f}  CAGR {full_metrics.cagr:+.3%}  "
        f"MaxDD {full_metrics.max_drawdown:.3%}  TotRet {full_metrics.total_return:+.3%}"
    )

    # 70/30 train/test
    n = len(eq_full)
    split_idx = int(n * 0.70)
    eq_is = eq_full.iloc[:split_idx]
    eq_oos = eq_full.iloc[split_idx:]
    m_is = compute_metrics(eq_is, periods_per_year=PERIODS_PER_YEAR_FX)
    m_oos = compute_metrics(eq_oos, periods_per_year=PERIODS_PER_YEAR_FX)
    print(
        f"IS  ({eq_is.index.min().date()} → {eq_is.index.max().date()}): "
        f"Sharpe {m_is.sharpe:.3f}  CAGR {m_is.cagr:+.3%}  MaxDD {m_is.max_drawdown:.3%}"
    )
    print(
        f"OOS ({eq_oos.index.min().date()} → {eq_oos.index.max().date()}): "
        f"Sharpe {m_oos.sharpe:.3f}  CAGR {m_oos.cagr:+.3%}  MaxDD {m_oos.max_drawdown:.3%}"
    )

    # ----- Ablation: same strategy without the trend filter -----
    banner("Ablation: trend_window=0 (naive cross-sectional reversal, no regime gate)")
    nofilter = CSReversal(
        lookback=10,
        bottom_k=3,
        holding_period=5,
        min_valid_history=30,
        trend_window=0,
    )
    eq_nofilter = run_strategy(
        nofilter, fx, fees_bps=FX_FEES_BPS, periods_per_year=PERIODS_PER_YEAR_FX
    )
    m_nofilter_full = compute_metrics(eq_nofilter, periods_per_year=PERIODS_PER_YEAR_FX)
    m_nofilter_oos = compute_metrics(
        eq_nofilter.iloc[split_idx:], periods_per_year=PERIODS_PER_YEAR_FX
    )
    print(
        f"NO FILTER full: Sharpe {m_nofilter_full.sharpe:+.3f}  CAGR {m_nofilter_full.cagr:+.3%}  MaxDD {m_nofilter_full.max_drawdown:.3%}"
    )
    print(
        f"NO FILTER OOS:  Sharpe {m_nofilter_oos.sharpe:+.3f}  CAGR {m_nofilter_oos.cagr:+.3%}  MaxDD {m_nofilter_oos.max_drawdown:.3%}"
    )

    # ----- Expanding walk-forward, 5 folds over the OOS years -----
    banner("Expanding walk-forward — 5 folds (default params, trend filter ON)")
    folds = expanding_walk_forward(
        fx,
        make_strategy=lambda: CSReversal(
            lookback=10,
            bottom_k=3,
            holding_period=5,
            min_valid_history=30,
            trend_window=200,
        ),
        n_folds=5,
        min_train=int(0.50 * len(fx)),
        fees_bps=FX_FEES_BPS,
        periods_per_year=PERIODS_PER_YEAR_FX,
    )
    for f in folds:
        print(
            f"  Fold {f.fold}  {f.start.date()} → {f.end.date()}  "
            f"Sharpe {f.sharpe:+.3f}  CAGR {f.cagr:+.3%}  MaxDD {f.max_dd:.3%}"
        )
    fold_sharpes = [f.sharpe for f in folds]
    if fold_sharpes:
        print(
            f"  mean Sharpe {np.mean(fold_sharpes):+.3f}  median {np.median(fold_sharpes):+.3f}  "
            f"positive folds {sum(1 for s in fold_sharpes if s > 0)}/{len(fold_sharpes)}"
        )

    # ----- Parameter grid -----
    banner("Parameter grid — FX full sample")
    grid_full = param_grid_table(fx, fees_bps=FX_FEES_BPS, periods_per_year=PERIODS_PER_YEAR_FX)
    print(grid_full.sort_values("sharpe", ascending=False).to_string(index=False))

    banner(f"Parameter grid — FX OOS only (post {eq_oos.index.min().date()})")
    grid_oos = param_grid_table(
        fx,
        fees_bps=FX_FEES_BPS,
        periods_per_year=PERIODS_PER_YEAR_FX,
        oos_start=str(eq_oos.index.min().date()),
    )
    print(grid_oos.sort_values("sharpe", ascending=False).to_string(index=False))

    grid_oos_sharpe = grid_oos["sharpe"].to_numpy()
    print(
        f"\nGrid stability (OOS): "
        f"max {grid_oos_sharpe.max():+.3f}  min {grid_oos_sharpe.min():+.3f}  "
        f"mean {grid_oos_sharpe.mean():+.3f}  "
        f"std {grid_oos_sharpe.std():+.3f}  "
        f"positive {sum(grid_oos_sharpe > 0)}/{len(grid_oos_sharpe)}"
    )
    # Stability per task spec: "最优 vs 邻近 ≤30%"
    top = grid_oos.sort_values("sharpe", ascending=False).head(5)
    print("\nTop-5 OOS configurations:")
    print(top.to_string(index=False))

    # ----- Regime breakdown -----
    banner("Regime breakdown — default params (full sample equity)")
    reg = regime_table(eq_full, periods_per_year=PERIODS_PER_YEAR_FX)
    print(reg.to_string(index=False))

    # ----- Correlation against existing strategies on the same FX panel -----
    banner("Daily-return correlation vs existing strategies (FX panel)")
    others = existing_strategy_equity_on(
        fx, fees_bps=FX_FEES_BPS, periods_per_year=PERIODS_PER_YEAR_FX
    )
    curves = {"CSReversal_default": eq_full, **others}
    corr = correlation_matrix(curves)
    print(corr.round(3).to_string())

    # The acceptance check explicitly asks for "<0.4 vs existing strategies".
    rev_corrs = corr["CSReversal_default"].drop("CSReversal_default")
    print(
        f"\nCSReversal correlation summary: "
        f"max |corr| {rev_corrs.abs().max():.3f}, "
        f"mean |corr| {rev_corrs.abs().mean():.3f}, "
        f"min {rev_corrs.min():+.3f}  max {rev_corrs.max():+.3f}"
    )

    # ----- Per-currency: which currency carries the strategy? -----
    banner("Per-currency contribution (default params, full sample)")
    w_default = default.target_weights(fx)
    rets_assets = fx.pct_change().fillna(0.0)
    contrib = (w_default.shift(1).fillna(0.0) * rets_assets).sum(axis=0)
    print(contrib.sort_values(ascending=False).to_string())

    # ----- Crypto cross-validation (per task brief: corroborate only) -----
    banner("Crypto cross-validation (corroboration only — not acceptance-bearing)")
    try:
        crypto = crypto_panel(start="2019-01-01")
        print(f"Crypto panel: {crypto.shape}  cols: {list(crypto.columns)}")
        crypto_eq = run_strategy(
            CSReversal(
                lookback=10,
                bottom_k=2,
                holding_period=5,
                min_valid_history=30,
                trend_window=200,
            ),
            crypto,
            fees_bps=CRYPTO_FEES_BPS,
            periods_per_year=365,
        )
        m_c_full = compute_metrics(crypto_eq, periods_per_year=365)
        c_split = int(len(crypto_eq) * 0.70)
        m_c_oos = compute_metrics(crypto_eq.iloc[c_split:], periods_per_year=365)
        print(
            f"Crypto full: Sharpe {m_c_full.sharpe:+.3f}  "
            f"CAGR {m_c_full.cagr:+.3%}  MaxDD {m_c_full.max_drawdown:.3%}"
        )
        print(
            f"Crypto OOS:  Sharpe {m_c_oos.sharpe:+.3f}  "
            f"CAGR {m_c_oos.cagr:+.3%}  MaxDD {m_c_oos.max_drawdown:.3%}"
        )
    except Exception as exc:
        print(f"  skipped: {exc}")


if __name__ == "__main__":
    main()
