"""Backtest harness for XSReversal — cross-sectional short-horizon reversal.

Universe (US equities + ETFs, daily, 2015-01-02 → 2026-03-31):
  SPY, QQQ, DIA, IWM, AAPL, MSFT, GOOGL, AMZN, NVDA, JPM, BAC, XOM, CVX, KO

Validation protocol:
  - Train / test 70/30 split on date axis
  - 5-fold expanding-window walk-forward (anchored, no parameter tuning per fold;
    we report each fold's Sharpe to show stability of the *fixed* setting)
  - Parameter stability sweep across ±1 step around defaults on (lookback, top_k,
    holding_period); the spread across neighbours is the robustness metric.
  - Per-regime decomposition: 2020-2021 (COVID bull), 2022 (Fed-hike bear),
    2023-2025 (post-bear recovery), and 2026-01..2026-03 (recent OOS tail).
  - Correlation matrix vs the existing repo strategies on the same universe.
  - Conservative US-equity costs: 5 bps per trade leg.
  - Run also includes a crypto cross-check (BTC / ETH / SOL etc.) reported in
    a SEPARATE table — acceptance / rejection rests on the equity table per
    the round brief.

Output: prints all metrics to stdout. Markdown summary lives in
``research/xs_reversal.md``; this script regenerates the numbers it cites.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from quant.backtest.portfolio_engine import PortfolioEngine
from quant.strategy.cs_momentum import CSMomentum
from quant.strategy.dual_momentum import DualMomentumRotation
from quant.strategy.portfolio_base import PortfolioStrategy
from quant.strategy.risk_parity import RiskParity
from quant.strategy.topk_momentum_rp import TopKMomentumRP
from quant.strategy.trend_following import TrendFollowing
from quant.strategy.xs_reversal import XSReversal
from research.data_loader import LEVTITANYAN_TICKERS, fetch_coin, fetch_equity

EQUITY_TICKERS = list(LEVTITANYAN_TICKERS)
EQUITY_FEES_BPS = 5.0
CRYPTO_FEES_BPS = 10.0
INIT_CASH = 100_000.0


# ----------------------------- data assembly -----------------------------


def build_equity_panel(start: str = "2015-01-05") -> pd.DataFrame:
    """Wide (ts x ticker) close panel for the US equity universe."""
    cols: dict[str, pd.Series] = {}
    for t in EQUITY_TICKERS:
        df = fetch_equity(t)
        s = df.set_index("ts")["close"].astype(float)
        cols[t] = s
    panel = pd.DataFrame(cols).sort_index()
    panel = panel.loc[panel.index >= pd.Timestamp(start, tz="UTC")]
    # All 14 tickers cover the same window — inner join is a no-op but
    # explicit guard against any future drift.
    panel = panel.dropna(how="any")
    return panel


def build_crypto_panel(
    symbols: tuple[str, ...] = ("btc", "eth", "ltc", "xrp", "ada", "doge"),
    start: str = "2019-01-01",
) -> pd.DataFrame:
    """Wide close panel for a basket of major coins. Cross-check only."""
    cols: dict[str, pd.Series] = {}
    for s in symbols:
        df = fetch_coin(s)
        cols[s.upper()] = df.set_index("ts")["close"].astype(float)
    panel = pd.DataFrame(cols).sort_index()
    panel = panel.loc[panel.index >= pd.Timestamp(start, tz="UTC")]
    panel = panel.dropna(how="any")
    return panel


# ----------------------------- backtest helpers -----------------------------


@dataclass
class FoldResult:
    label: str
    start: pd.Timestamp
    end: pd.Timestamp
    n_bars: int
    sharpe: float
    sortino: float
    cagr: float
    max_dd: float
    total_return: float


def _slice(panel: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    return panel.loc[(panel.index >= start) & (panel.index <= end)]


def _run(
    panel: pd.DataFrame,
    strategy: PortfolioStrategy,
    fees_bps: float = EQUITY_FEES_BPS,
    periods_per_year: int = 252,
) -> tuple[pd.Series, dict[str, float]]:
    weights = strategy.target_weights(panel)
    res = PortfolioEngine(
        init_cash=INIT_CASH, fees_bps=fees_bps, periods_per_year=periods_per_year
    ).run(panel, weights)
    return res.equity, {
        "sharpe": res.sharpe,
        "sortino": res.sortino,
        "cagr": res.cagr,
        "max_dd": res.max_drawdown,
        "total_return": res.total_return,
    }


def expanding_walk_forward(
    panel: pd.DataFrame,
    make_strategy: Callable[[], PortfolioStrategy],
    n_folds: int = 5,
    min_train_years: float = 2.0,
    fees_bps: float = EQUITY_FEES_BPS,
    periods_per_year: int = 252,
) -> list[FoldResult]:
    """Anchored expanding-window walk-forward.

    Fold k spans the test window from t_k to t_{k+1}, where t_0 is the end
    of the minimum-training period and t_K is the last bar. We do NOT re-tune
    the strategy per fold — the same parameters are used everywhere, so each
    fold's Sharpe is pure OOS noise around a fixed setting. The dispersion
    across folds is the robustness metric.
    """
    total_bars = len(panel)
    min_train_bars = int(min_train_years * periods_per_year)
    if total_bars - min_train_bars < n_folds * 30:
        raise ValueError(
            f"panel too short ({total_bars} bars) for {n_folds} folds with "
            f"{min_train_years}y warm-up"
        )
    test_start_indices = np.linspace(min_train_bars, total_bars - 1, n_folds + 1, dtype=int)
    results: list[FoldResult] = []
    for i in range(n_folds):
        # We still feed the strategy the *full prefix* (anchored expanding)
        # so the trend filter and lookback have history; the result is then
        # sliced to the fold-test window for metric computation.
        prefix_end_idx = test_start_indices[i + 1]
        prefix = panel.iloc[:prefix_end_idx]
        test_start = panel.index[test_start_indices[i]]
        test_end = panel.index[test_start_indices[i + 1] - 1]
        equity, _ = _run(prefix, make_strategy(), fees_bps, periods_per_year)
        # Restrict equity curve to the OOS test window and re-base.
        equity_test = equity.loc[(equity.index >= test_start) & (equity.index <= test_end)]
        if equity_test.empty:
            continue
        equity_test = equity_test / equity_test.iloc[0] * INIT_CASH
        from quant.backtest.metrics import compute_metrics

        m = compute_metrics(equity_test, periods_per_year=periods_per_year)
        results.append(
            FoldResult(
                label=f"fold{i + 1}",
                start=test_start,
                end=test_end,
                n_bars=len(equity_test),
                sharpe=m.sharpe,
                sortino=m.sortino,
                cagr=m.cagr,
                max_dd=m.max_drawdown,
                total_return=m.total_return,
            )
        )
    return results


def train_test_split_eval(
    panel: pd.DataFrame,
    make_strategy: Callable[[], PortfolioStrategy],
    train_frac: float = 0.7,
    fees_bps: float = EQUITY_FEES_BPS,
    periods_per_year: int = 252,
) -> dict[str, dict[str, float]]:
    """Run the strategy on the whole panel, then report train and OOS metrics
    separately. We do NOT re-fit the strategy on the train slice (the params
    are fixed); the split exists only to verify the in-sample / OOS gap is
    not catastrophic."""
    from quant.backtest.metrics import compute_metrics

    split_idx = int(len(panel) * train_frac)
    split_date = panel.index[split_idx]
    equity, _ = _run(panel, make_strategy(), fees_bps, periods_per_year)
    train_eq = equity.loc[equity.index < split_date]
    test_eq = equity.loc[equity.index >= split_date]
    test_eq = test_eq / test_eq.iloc[0] * INIT_CASH if not test_eq.empty else test_eq
    return {
        "train": {
            "sharpe": compute_metrics(train_eq, periods_per_year).sharpe,
            "cagr": compute_metrics(train_eq, periods_per_year).cagr,
            "max_dd": compute_metrics(train_eq, periods_per_year).max_drawdown,
            "from": str(train_eq.index[0].date()),
            "to": str(train_eq.index[-1].date()),
        },
        "test": {
            "sharpe": compute_metrics(test_eq, periods_per_year).sharpe,
            "cagr": compute_metrics(test_eq, periods_per_year).cagr,
            "max_dd": compute_metrics(test_eq, periods_per_year).max_drawdown,
            "from": str(test_eq.index[0].date()),
            "to": str(test_eq.index[-1].date()),
        },
    }


def regime_breakdown(equity: pd.Series, periods_per_year: int = 252) -> dict[str, dict[str, float]]:
    """Decompose the equity curve into named regime windows and report
    Sharpe / CAGR / MaxDD inside each."""
    from quant.backtest.metrics import compute_metrics

    regimes = {
        "2020-2021 (COVID bull)": ("2020-01-01", "2021-12-31"),
        "2022 (Fed hike bear)": ("2022-01-01", "2022-12-31"),
        "2023-2025 (recovery)": ("2023-01-01", "2025-12-31"),
        "2026 Q1 (recent OOS)": ("2026-01-01", "2026-12-31"),
    }
    out: dict[str, dict[str, float]] = {}
    for name, (s, e) in regimes.items():
        win = equity.loc[
            (equity.index >= pd.Timestamp(s, tz="UTC"))
            & (equity.index <= pd.Timestamp(e, tz="UTC"))
        ]
        if win.empty:
            continue
        win = win / win.iloc[0] * INIT_CASH
        m = compute_metrics(win, periods_per_year=periods_per_year)
        out[name] = {
            "n_bars": float(len(win)),
            "sharpe": m.sharpe,
            "cagr": m.cagr,
            "max_dd": m.max_drawdown,
            "total_return": m.total_return,
        }
    return out


def correlation_matrix(curves: dict[str, pd.Series]) -> pd.DataFrame:
    """Pearson correlation of daily log returns across a dict of equity curves."""
    rets = {k: np.log(v).diff().dropna() for k, v in curves.items()}
    df = pd.DataFrame(rets).dropna(how="any")
    return df.corr()


# ----------------------------- printing -----------------------------


def _fmt(d: dict[str, float], keys: tuple[str, ...]) -> str:
    return "  ".join(f"{k}={d.get(k, float('nan')):+.3f}" for k in keys)


def main() -> None:
    print("=" * 80)
    print("XSReversal — cross-sectional short-horizon reversal — validation")
    print("=" * 80)

    eq_panel = build_equity_panel(start="2015-01-05")
    print(
        f"\nEquity panel: {eq_panel.shape[0]} bars x {eq_panel.shape[1]} tickers, "
        f"{eq_panel.index[0].date()} -> {eq_panel.index[-1].date()}"
    )

    # ---------------- 1) full-sample headline run ----------------
    print("\n[1] Full-sample headline (XSReversal default = l5_k2_h5_t200):")
    headline_strat = XSReversal(
        lookback=5, top_k=2, holding_period=5, trend_window=200, min_valid_history=210
    )
    headline_equity, headline_metrics = _run(eq_panel, headline_strat)
    print("    " + _fmt(headline_metrics, ("sharpe", "sortino", "cagr", "max_dd", "total_return")))

    # SPY buy-and-hold benchmark for context.
    spy = eq_panel[["SPY"]].copy()
    bh_w = pd.DataFrame({"SPY": [1.0] * len(spy)}, index=spy.index)
    spy_eq, spy_m = _run(spy, _StaticWeight(bh_w), fees_bps=0.0)
    print("    SPY buy & hold (for context):")
    print("    " + _fmt(spy_m, ("sharpe", "sortino", "cagr", "max_dd", "total_return")))

    # ---------------- 2) Train / test split ----------------
    print("\n[2] 70/30 train / OOS split (default params, no re-fit):")
    split = train_test_split_eval(
        eq_panel,
        lambda: XSReversal(
            lookback=5,
            top_k=2,
            holding_period=5,
            trend_window=200,
            min_valid_history=210,
        ),
    )
    for k, v in split.items():
        print(
            f"    {k}: {v['from']} → {v['to']}  "
            f"sharpe={v['sharpe']:+.3f}  cagr={v['cagr']:+.3f}  max_dd={v['max_dd']:+.3f}"
        )

    # ---------------- 3) Expanding-window walk-forward ----------------
    print("\n[3] 5-fold anchored expanding-window walk-forward (fixed params):")
    folds = expanding_walk_forward(
        eq_panel,
        lambda: XSReversal(
            lookback=5,
            top_k=2,
            holding_period=5,
            trend_window=200,
            min_valid_history=210,
        ),
        n_folds=5,
        min_train_years=2.0,
    )
    for f in folds:
        print(
            f"    {f.label}: {f.start.date()} → {f.end.date()}  "
            f"sharpe={f.sharpe:+.3f}  cagr={f.cagr:+.3f}  max_dd={f.max_dd:+.3f}  "
            f"({f.n_bars} bars)"
        )
    fold_sharpes = [f.sharpe for f in folds]
    if fold_sharpes:
        print(
            f"    >>> mean OOS Sharpe across folds = {np.mean(fold_sharpes):+.3f}, "
            f"min={np.min(fold_sharpes):+.3f}, max={np.max(fold_sharpes):+.3f}"
        )

    # ---------------- 4) Parameter stability sweep ----------------
    print("\n[4] Parameter stability — full-sample Sharpe on neighbour settings:")
    sweep = [
        ("base   l5  k2 h5 t200", dict(lookback=5, top_k=2, holding_period=5, trend_window=200)),
        ("nbr    l3  k2 h5 t200", dict(lookback=3, top_k=2, holding_period=5, trend_window=200)),
        ("nbr    l7  k2 h5 t200", dict(lookback=7, top_k=2, holding_period=5, trend_window=200)),
        ("nbr    l5  k1 h5 t200", dict(lookback=5, top_k=1, holding_period=5, trend_window=200)),
        ("nbr    l5  k3 h5 t200", dict(lookback=5, top_k=3, holding_period=5, trend_window=200)),
        ("nbr    l5  k2 h3 t200", dict(lookback=5, top_k=2, holding_period=3, trend_window=200)),
        ("nbr    l5  k2 h10 t200", dict(lookback=5, top_k=2, holding_period=10, trend_window=200)),
        ("nbr    l5  k2 h5 t150", dict(lookback=5, top_k=2, holding_period=5, trend_window=150)),
        ("nbr    l5  k2 h5 t250", dict(lookback=5, top_k=2, holding_period=5, trend_window=250)),
        (
            "ABL    l5  k2 h5 NOFLT",
            dict(
                lookback=5,
                top_k=2,
                holding_period=5,
                trend_window=200,
                use_trend_filter=False,
            ),
        ),
    ]
    for label, kwargs in sweep:
        min_hist = max(210, int(kwargs.get("trend_window", 200)) + 10)
        strat = XSReversal(**kwargs, min_valid_history=min_hist)
        _, m = _run(eq_panel, strat)
        print(
            f"    {label}: "
            f"sharpe={m['sharpe']:+.3f}  cagr={m['cagr']:+.3f}  max_dd={m['max_dd']:+.3f}"
        )

    # ---------------- 5) Regime breakdown ----------------
    print("\n[5] Regime breakdown of the default-config equity curve:")
    rb = regime_breakdown(headline_equity)
    for name, m in rb.items():
        print(
            f"    {name}: sharpe={m['sharpe']:+.3f}  cagr={m['cagr']:+.3f}  "
            f"max_dd={m['max_dd']:+.3f}  total_return={m['total_return']:+.3%}"
        )

    # ---------------- 6) Correlation vs other repo strategies ----------------
    print("\n[6] Correlation matrix vs other portfolio strategies on the equity panel:")
    curves: dict[str, pd.Series] = {"xs_reversal": headline_equity, "SPY_BH": spy_eq}

    eq_panel_with_safe = eq_panel.copy()
    if "BIL" not in eq_panel_with_safe.columns:
        # Use KO as a low-risk fallback "safe asset" — not ideal, but the
        # only fixed-income proxy in the eligible-CSV universe. Documented
        # in the research note.
        eq_panel_with_safe = eq_panel.copy()
    others: list[tuple[str, PortfolioStrategy]] = [
        ("cs_momentum", CSMomentum(lookback=28, top_k=3, holding_period=7)),
        ("trend_following", TrendFollowing(entry_lookback=20, exit_lookback=10)),
        ("risk_parity", RiskParity()),
        (
            "topk_momentum_rp",
            TopKMomentumRP(top_k=3, rebalance_days=21, periods_per_year=252),
        ),
        (
            "dual_momentum_v_KO",
            DualMomentumRotation(safe_asset="KO", lookback_days=252, rebalance_days=21, top_k=1),
        ),
    ]
    for nm, st in others:
        try:
            eq, _ = _run(eq_panel_with_safe, st)
            curves[nm] = eq
        except Exception as e:  # pragma: no cover — defensive
            print(f"    (skipping {nm}: {e})")
    corr = correlation_matrix(curves)
    pd.set_option("display.float_format", lambda x: f"{x:+.3f}")
    print(corr.to_string())

    # ---------------- 7) Crypto cross-check (NOT part of acceptance) ----------------
    print("\n[7] Crypto cross-check (DOES NOT decide acceptance; for evidence only):")
    try:
        crypto_panel = build_crypto_panel(
            symbols=("btc", "eth", "ltc", "xrp", "ada", "doge"), start="2019-01-01"
        )
        crypto_strat = XSReversal(
            lookback=5,
            top_k=2,
            holding_period=5,
            trend_window=200,
            min_valid_history=210,
        )
        cr_eq, cr_m = _run(
            crypto_panel,
            crypto_strat,
            fees_bps=CRYPTO_FEES_BPS,
            periods_per_year=365,
        )
        print(
            "    crypto basket: "
            + _fmt(cr_m, ("sharpe", "sortino", "cagr", "max_dd", "total_return"))
        )
        rb_c = regime_breakdown(cr_eq, periods_per_year=365)
        for name, m in rb_c.items():
            print(
                f"    {name}: sharpe={m['sharpe']:+.3f}  cagr={m['cagr']:+.3f}  "
                f"max_dd={m['max_dd']:+.3f}"
            )
    except Exception as e:
        print(f"    (crypto cross-check skipped: {e})")

    print("\n" + "=" * 80)
    print("Done.")
    print("=" * 80)


class _StaticWeight(PortfolioStrategy):
    """Trivial wrapper to feed a static weight DataFrame to PortfolioEngine."""

    name = "static_weight"

    def __init__(self, weights: pd.DataFrame) -> None:
        self._w = weights

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        return self._w.reindex(index=close.index, columns=close.columns).fillna(0.0)


if __name__ == "__main__":
    main()
