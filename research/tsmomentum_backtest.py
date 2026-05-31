"""End-to-end validation harness for ``TSMomentum``.

Inside the agent sandbox the only allowlisted host is
``raw.githubusercontent.com``, so we fetch traditional-market daily series
via ``research/data_loader.py`` (FRED H.10 FX + EIA commodities, mirrored
by datahub.io) and crypto via coinmetrics. Equity OHLC (SPY / AAPL / QQQ)
is unavailable inside the allowlist — see
``research/meta/2026-05-07-bottlenecks.md``.

Output: prints headline tables to stdout. The validation note
``research/tsmomentum.md`` cites these numbers verbatim.

Reproduce:

    uv run python research/tsmomentum_backtest.py
"""

from __future__ import annotations

import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from quant.backtest.portfolio_engine import PortfolioEngine  # noqa: E402
from quant.strategy.cs_momentum import CSMomentum  # noqa: E402
from quant.strategy.risk_parity import RiskParity  # noqa: E402
from quant.strategy.trend_following import TrendFollowing  # noqa: E402
from quant.strategy.tsmomentum import TSMomentum  # noqa: E402
from research.data_loader import (  # noqa: E402
    fetch_coin,
    fetch_commodity,
    fetch_fx,
    slice_window,
)

warnings.filterwarnings("ignore")
pd.set_option("display.max_columns", None)
pd.set_option("display.width", 200)


# ---------------------------------------------------------------------------
# Data assembly
# ---------------------------------------------------------------------------

START = "2019-01-01"
END = "2026-05-22"

FX_COUNTRIES = ["Euro", "Japan", "United Kingdom", "Switzerland", "Canada", "Australia"]
FX_LABELS = {
    "Euro": "EUR",
    "Japan": "JPY",
    "United Kingdom": "GBP",
    "Switzerland": "CHF",
    "Canada": "CAD",
    "Australia": "AUD",
}


def build_traditional_panel() -> pd.DataFrame:
    """Wide ts x asset panel of 6 FX rates + WTI crude, aligned on a daily
    business calendar with forward-fill across non-trading days."""
    series: dict[str, pd.Series] = {}
    for country in FX_COUNTRIES:
        df = slice_window(fetch_fx(country), START, END)
        series[FX_LABELS[country]] = df.set_index("ts")["close"]
    wti = slice_window(fetch_commodity("wti"), START, END)
    series["WTI"] = wti.set_index("ts")["close"]
    panel = pd.concat(series, axis=1)
    # Business-day reindex + ffill: FX and WTI have different holiday
    # calendars; aligning to a common business-day grid is the cleanest
    # way to keep the strategy single-clock. Forward-fill from the last
    # observed close is the standard approach (no fabricated data).
    bdays = pd.date_range(panel.index.min(), panel.index.max(), freq="B", tz="UTC")
    panel = panel.reindex(bdays).ffill()
    # WTI went negative on 2020-04-20 (a COVID-era futures-roll anomaly that
    # no spot-trader could actually execute at). vectorbt rejects non-positive
    # prices anyway. Replace any non-positive WTI close with NaN then ffill
    # from the prior positive close — preserves the rest of the panel.
    if "WTI" in panel.columns:
        panel["WTI"] = panel["WTI"].where(panel["WTI"] > 0).ffill()
    panel = panel.dropna(how="all")
    return panel


def build_crypto_panel() -> pd.DataFrame:
    """BTC + ETH from coinmetrics, on a calendar-day grid (crypto trades 24/7)."""
    btc = slice_window(fetch_coin("btc"), START, END)
    eth = slice_window(fetch_coin("eth"), START, END)
    panel = pd.concat(
        {"BTC": btc.set_index("ts")["close"], "ETH": eth.set_index("ts")["close"]},
        axis=1,
    )
    panel.index = panel.index.normalize()
    panel = panel[~panel.index.duplicated(keep="first")]
    cdays = pd.date_range(panel.index.min(), panel.index.max(), freq="D", tz="UTC")
    panel = panel.reindex(cdays).ffill().dropna(how="all")
    return panel


# ---------------------------------------------------------------------------
# Walk-forward helper (the bottlenecks note flagged this is reimplemented
# every round; until ``quant.backtest.walkforward`` exists, do it locally)
# ---------------------------------------------------------------------------


def expanding_walk_forward(
    panel: pd.DataFrame,
    make_strategy: callable,
    *,
    fees_bps: float,
    periods_per_year: int,
    n_folds: int = 5,
    min_train: int = 252,
) -> pd.DataFrame:
    """Expanding-window walk-forward evaluation.

    Splits the panel into ``n_folds`` contiguous OOS chunks. Each fold's
    OOS period is appended to the next fold's training window (expanding).
    No parameter tuning is performed — the same strategy is used in every
    fold; only the *evaluation window* changes. This is the right baseline
    for a strategy designed without in-sample fitting.
    """
    n = len(panel)
    fold_starts = np.linspace(min_train, n, n_folds + 1, dtype=int)
    rows = []
    for k in range(n_folds):
        a, b = fold_starts[k], fold_starts[k + 1]
        if b - a < 20:
            continue
        sub_close = panel.iloc[:b]
        sub_w = make_strategy().target_weights(sub_close)
        oos_close = sub_close.iloc[a:b]
        oos_w = sub_w.iloc[a:b]
        res = PortfolioEngine(
            init_cash=10_000.0,
            fees_bps=fees_bps,
            periods_per_year=periods_per_year,
        ).run(oos_close, oos_w)
        rows.append(
            {
                "fold": k + 1,
                "start": oos_close.index[0].date(),
                "end": oos_close.index[-1].date(),
                "n_bars": len(oos_close),
                "sharpe": round(res.sharpe, 2),
                "cagr": round(res.cagr * 100, 1),
                "max_dd": round(res.max_drawdown * 100, 1),
            }
        )
    return pd.DataFrame(rows)


def train_test_split_eval(
    panel: pd.DataFrame,
    strategy_factory: callable,
    *,
    fees_bps: float,
    periods_per_year: int,
    test_frac: float = 0.30,
) -> dict[str, dict[str, float]]:
    """In-sample / out-of-sample 70/30 evaluation. The strategy is built
    with no in-sample parameter tuning (default constructor) so the OOS
    Sharpe is a clean estimate; the IS Sharpe is reported for the optimism
    diagnostic only."""
    n = len(panel)
    split = int(n * (1 - test_frac))

    strat = strategy_factory()
    weights = strat.target_weights(panel)

    is_close, oos_close = panel.iloc[:split], panel.iloc[split:]
    is_w, oos_w = weights.iloc[:split], weights.iloc[split:]

    eng = PortfolioEngine(init_cash=10_000.0, fees_bps=fees_bps, periods_per_year=periods_per_year)
    is_res = eng.run(is_close, is_w)
    oos_res = eng.run(oos_close, oos_w)
    return {
        "IS": {
            "sharpe": round(is_res.sharpe, 2),
            "cagr": round(is_res.cagr * 100, 1),
            "max_dd": round(is_res.max_drawdown * 100, 1),
            "total_ret": round(is_res.total_return * 100, 1),
        },
        "OOS": {
            "sharpe": round(oos_res.sharpe, 2),
            "cagr": round(oos_res.cagr * 100, 1),
            "max_dd": round(oos_res.max_drawdown * 100, 1),
            "total_ret": round(oos_res.total_return * 100, 1),
        },
    }


# ---------------------------------------------------------------------------
# Parameter sweep
# ---------------------------------------------------------------------------


def param_grid(
    panel: pd.DataFrame,
    *,
    fees_bps: float,
    periods_per_year: int,
) -> pd.DataFrame:
    rows = []
    for lookback in [126, 189, 252, 315, 378]:
        for vol_window in [30, 60, 90]:
            strat = TSMomentum(
                lookback=lookback,
                vol_window=vol_window,
                target_vol=0.10,
                rebalance_days=5,
                periods_per_year=periods_per_year,
            )
            w = strat.target_weights(panel)
            res = PortfolioEngine(
                init_cash=10_000.0,
                fees_bps=fees_bps,
                periods_per_year=periods_per_year,
            ).run(panel, w)
            rows.append(
                {
                    "lookback": lookback,
                    "vol_window": vol_window,
                    "sharpe": round(res.sharpe, 2),
                    "cagr": round(res.cagr * 100, 1),
                    "max_dd": round(res.max_drawdown * 100, 1),
                }
            )
    return pd.DataFrame(rows).pivot(index="lookback", columns="vol_window", values="sharpe")


# ---------------------------------------------------------------------------
# Regime breakdown
# ---------------------------------------------------------------------------

REGIMES = [
    ("2019", "2019-01-01", "2019-12-31"),
    ("2020-COVID", "2020-01-01", "2020-12-31"),
    ("2021-bull", "2021-01-01", "2021-12-31"),
    ("2022-hawk-bear", "2022-01-01", "2022-12-31"),
    ("2023-recovery", "2023-01-01", "2023-12-31"),
    ("2024", "2024-01-01", "2024-12-31"),
    ("2025-now", "2025-01-01", "2026-12-31"),
]


def regime_breakdown(
    panel: pd.DataFrame,
    strategy_factory: callable,
    *,
    fees_bps: float,
    periods_per_year: int,
) -> pd.DataFrame:
    strat = strategy_factory()
    w = strat.target_weights(panel)
    rows = []
    for label, s, e in REGIMES:
        s_ts = pd.Timestamp(s, tz="UTC")
        e_ts = pd.Timestamp(e, tz="UTC")
        sub_idx = panel.loc[s_ts:e_ts].index
        if len(sub_idx) < 21:
            continue
        eq_res = PortfolioEngine(
            init_cash=10_000.0,
            fees_bps=fees_bps,
            periods_per_year=periods_per_year,
        ).run(panel.loc[sub_idx], w.loc[sub_idx])
        rows.append(
            {
                "regime": label,
                "sharpe": round(eq_res.sharpe, 2),
                "cagr": round(eq_res.cagr * 100, 1),
                "max_dd": round(eq_res.max_drawdown * 100, 1),
                "total_ret": round(eq_res.total_return * 100, 1),
            }
        )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Correlation against existing portfolio strategies
# ---------------------------------------------------------------------------


def correlation_matrix(
    panel: pd.DataFrame,
    *,
    fees_bps: float,
    periods_per_year: int,
) -> pd.DataFrame:
    """Daily equity-curve return correlations between TSMomentum and each
    existing PortfolioStrategy that fits this panel."""
    strategies: dict[str, callable] = {
        "TSMomentum (this)": lambda: TSMomentum(
            lookback=252,
            vol_window=60,
            target_vol=0.10,
            rebalance_days=5,
            periods_per_year=periods_per_year,
        ),
        "TrendFollowing": lambda: TrendFollowing(
            entry_lookback=20, exit_lookback=10, regime_filter=True, trend_period=100
        ),
        "RiskParity": lambda: RiskParity(vol_window=60, rebalance_days=30),
        "CSMomentum": lambda: CSMomentum(lookback=28, top_k=2, holding_period=7),
    }
    curves: dict[str, pd.Series] = {}
    for name, factory in strategies.items():
        s = factory()
        w = s.target_weights(panel)
        res = PortfolioEngine(
            init_cash=10_000.0,
            fees_bps=fees_bps,
            periods_per_year=periods_per_year,
        ).run(panel, w)
        curves[name] = res.equity.pct_change().fillna(0.0)
    rets = pd.DataFrame(curves)
    return rets.corr().round(2)


# ---------------------------------------------------------------------------
# Single-asset Sharpe table (for criterion-1 evaluation)
# ---------------------------------------------------------------------------


def per_asset_sharpe(
    panel: pd.DataFrame,
    *,
    fees_bps: float,
    periods_per_year: int,
    factory: callable,
) -> pd.DataFrame:
    """Run TSMomentum independently on each asset (panel of 1 column),
    so we can read off per-instrument Sharpe."""
    rows = []
    for col in panel.columns:
        sub = panel[[col]].dropna()
        if len(sub) < 400:
            continue
        n = len(sub)
        split = int(n * 0.7)
        s = factory()
        w = s.target_weights(sub)
        full_res = PortfolioEngine(
            init_cash=10_000.0, fees_bps=fees_bps, periods_per_year=periods_per_year
        ).run(sub, w)
        oos_res = PortfolioEngine(
            init_cash=10_000.0, fees_bps=fees_bps, periods_per_year=periods_per_year
        ).run(sub.iloc[split:], w.iloc[split:])
        rows.append(
            {
                "asset": col,
                "full_sharpe": round(full_res.sharpe, 2),
                "full_cagr": round(full_res.cagr * 100, 1),
                "full_dd": round(full_res.max_drawdown * 100, 1),
                "oos_sharpe": round(oos_res.sharpe, 2),
                "oos_cagr": round(oos_res.cagr * 100, 1),
                "oos_dd": round(oos_res.max_drawdown * 100, 1),
            }
        )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> None:
    print("=" * 78)
    print("Building TRADITIONAL panel (6 FX + WTI)")
    print("=" * 78)
    trad = build_traditional_panel()
    print(f"Window: {trad.index[0].date()} -> {trad.index[-1].date()},  bars: {len(trad)}")
    print(f"Columns: {list(trad.columns)}")
    print()

    trad_fees = 2.0  # FX 2 bps; WTI a touch higher but a single panel-level fee
    trad_periods = 252

    print("[A] 70/30 in-sample / out-of-sample, default params (252 / 60 / 5)")
    res = train_test_split_eval(
        trad,
        lambda: TSMomentum(
            lookback=252,
            vol_window=60,
            target_vol=0.10,
            rebalance_days=5,
            periods_per_year=trad_periods,
        ),
        fees_bps=trad_fees,
        periods_per_year=trad_periods,
    )
    print(pd.DataFrame(res).T)
    print()

    print("[B] Per-asset OOS Sharpe (single-instrument vol-targeted TSMOM, 70/30 OOS)")
    per_asset = per_asset_sharpe(
        trad,
        fees_bps=trad_fees,
        periods_per_year=trad_periods,
        factory=lambda: TSMomentum(
            lookback=252,
            vol_window=60,
            target_vol=0.10,
            rebalance_days=5,
            periods_per_year=trad_periods,
            max_weight=1.0,
        ),
    )
    print(per_asset.to_string(index=False))
    print()

    print("[C] Expanding walk-forward (5 folds, no parameter tuning)")
    wf = expanding_walk_forward(
        trad,
        lambda: TSMomentum(
            lookback=252,
            vol_window=60,
            target_vol=0.10,
            rebalance_days=5,
            periods_per_year=trad_periods,
        ),
        fees_bps=trad_fees,
        periods_per_year=trad_periods,
        n_folds=5,
        min_train=400,
    )
    print(wf.to_string(index=False))
    print()

    print("[D] Parameter grid — Sharpe (full sample), rebalance_days=5")
    grid = param_grid(trad, fees_bps=trad_fees, periods_per_year=trad_periods)
    print(grid)
    print()

    print("[E] Regime breakdown (default params)")
    regs = regime_breakdown(
        trad,
        lambda: TSMomentum(
            lookback=252,
            vol_window=60,
            target_vol=0.10,
            rebalance_days=5,
            periods_per_year=trad_periods,
        ),
        fees_bps=trad_fees,
        periods_per_year=trad_periods,
    )
    print(regs.to_string(index=False))
    print()

    print("[F] Correlation of daily equity-curve returns vs existing strategies")
    corr = correlation_matrix(trad, fees_bps=trad_fees, periods_per_year=trad_periods)
    print(corr)
    print()

    # ----- crypto cross-check (not in acceptance) -----
    print("=" * 78)
    print("Crypto cross-check (BTC, ETH) — NOT in the acceptance table")
    print("=" * 78)
    crypto = build_crypto_panel()
    print(
        f"Crypto window: {crypto.index[0].date()} -> {crypto.index[-1].date()}, bars: {len(crypto)}"
    )
    res_c = train_test_split_eval(
        crypto,
        lambda: TSMomentum(
            lookback=252,
            vol_window=60,
            target_vol=0.10,
            rebalance_days=5,
            periods_per_year=365,
        ),
        fees_bps=10.0,
        periods_per_year=365,
    )
    print(pd.DataFrame(res_c).T)


if __name__ == "__main__":
    main()
