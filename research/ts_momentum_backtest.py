"""TSMOM validation script — FX major basket (primary) + crypto basket (cross-check).

This is the validation harness for ``quant.strategy.ts_momentum.TSMomentum``.
It is intentionally a self-contained Python script — not a notebook — so the
numbers in ``research/ts_momentum.md`` can be regenerated deterministically:

    uv run python research/ts_momentum_backtest.py

Data sources (all reachable from the sandbox via raw.githubusercontent.com):
  - ``datasets/exchange-rates``     — daily FX rates per USD, through 2026
  - ``coinmetrics/data``            — daily PriceUSD for major coins
  - ``datasets/finance-vix``        — daily VIX OHLC (used as a regime tag,
                                       not as a tradable in the main table)

Universes:
  - FX_MAJORS (primary):  EUR, JPY, GBP, CHF, AUD, CAD, NZD — vs USD
  - FX_BROAD (sensitivity check): primary + NOK, SEK, MXN, ZAR
  - CRYPTO (cross-check):  BTC, ETH, LTC, XRP, ADA, DOGE

Acceptance criteria (per task brief): pass at least one of —
  1.  OOS Sharpe ≥ 1.0 and max DD ≤ 30 % on a traditional-market basket,
      with parameter stability inside ≤30 % of optimum.
  2.  Correlation with existing repo strategies < 0.4 (diversification).
  3.  Clean regime-conditional outperformance, especially in 2022 / high-vol.

Output is a single Markdown blob printed to stdout. Numbers there feed
directly into ``research/ts_momentum.md``.
"""

from __future__ import annotations

import sys
import warnings
from collections.abc import Iterable
from pathlib import Path

import numpy as np
import pandas as pd

# Allow this script to be run from anywhere — local imports first.
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "src"))

import data_loader as dl  # noqa: E402

from quant.backtest.portfolio_engine import PortfolioEngine  # noqa: E402
from quant.strategy.cs_momentum import CSMomentum  # noqa: E402
from quant.strategy.momentum_tilted_rp import MomentumTiltedRP  # noqa: E402
from quant.strategy.risk_parity import RiskParity  # noqa: E402
from quant.strategy.topk_momentum_rp import TopKMomentumRP  # noqa: E402
from quant.strategy.trend_following import TrendFollowing  # noqa: E402
from quant.strategy.ts_momentum import TSMomentum  # noqa: E402

warnings.filterwarnings("ignore")


# -------------------- Universes --------------------

FX_MAJORS = ["EUR", "JPY", "GBP", "CHF", "AUD", "CAD", "NZD"]
FX_BROAD = [*FX_MAJORS, "NOK", "SEK", "MXN", "ZAR"]
US_EQUITY = ["SPY", "AAPL", "MSFT", "INTC", "AMZN", "GS", "GLD", "GDX"]
CRYPTO = ["btc", "eth", "ltc", "xrp", "ada", "doge"]

# Trading-day cost in basis points per round trip (one side; engine applies
# on each buy and each sell).
FEES_FX_BPS = 2.0
FEES_CRYPTO_BPS = 10.0
FEES_EQ_BPS = 5.0


# -------------------- Panel builders --------------------


def build_fx_panel(codes: Iterable[str], start: str, end: str | None) -> pd.DataFrame:
    """Wide close panel (ts x code) of FX rates per USD."""
    series: dict[str, pd.Series] = {}
    for code in codes:
        df = dl.slice_window(dl.fetch_fx(code), start, end)
        series[code] = pd.Series(df["close"].values, index=pd.DatetimeIndex(df["ts"]))
    close = pd.DataFrame(series).sort_index()
    # Drop rows where *every* asset is NaN (typical when one market is closed
    # and the others have data - keep those rows so the strategy can act on
    # the live ones).
    close = close.dropna(how="all")
    return close


def build_us_equity_panel(tickers: Iterable[str], start: str, end: str | None) -> pd.DataFrame:
    """Wide close panel (ts x ticker) of US equity / ETF closes (py4fi2nd)."""
    series: dict[str, pd.Series] = {}
    for t in tickers:
        df = dl.slice_window(dl.fetch_us_equity(t), start, end)
        series[t] = pd.Series(df["close"].values, index=pd.DatetimeIndex(df["ts"]))
    close = pd.DataFrame(series).sort_index()
    close = close.dropna(how="all")
    return close


def build_crypto_panel(codes: Iterable[str], start: str, end: str | None) -> pd.DataFrame:
    series: dict[str, pd.Series] = {}
    for code in codes:
        df = dl.slice_window(dl.fetch_coin(code), start, end)
        series[code.upper()] = pd.Series(df["close"].values, index=pd.DatetimeIndex(df["ts"]))
    close = pd.DataFrame(series).sort_index()
    close = close.dropna(how="all")
    return close


# -------------------- Metrics helpers --------------------


def metrics_dict(equity: pd.Series, periods_per_year: int = 252) -> dict[str, float]:
    """Sharpe / Sortino / max-DD / CAGR for an equity curve."""
    e = equity.dropna()
    if len(e) < 2:
        return dict(sharpe=0.0, sortino=0.0, max_dd=0.0, cagr=0.0, total_return=0.0)
    ret = e.pct_change().dropna()
    sharpe = float(ret.mean() / ret.std() * np.sqrt(periods_per_year)) if ret.std() > 0 else 0.0
    dn = ret[ret < 0]
    sortino = (
        float(ret.mean() / dn.std() * np.sqrt(periods_per_year))
        if len(dn) > 0 and dn.std() > 0
        else 0.0
    )
    peak = e.cummax()
    dd = float(((e / peak) - 1.0).min())
    years = max(len(e) / periods_per_year, 1e-9)
    cagr = float((e.iloc[-1] / e.iloc[0]) ** (1.0 / years) - 1.0)
    total = float(e.iloc[-1] / e.iloc[0] - 1.0)
    return dict(
        sharpe=sharpe,
        sortino=sortino,
        max_dd=dd,
        cagr=cagr,
        total_return=total,
    )


def regime_breakdown(
    equity: pd.Series,
    regimes: dict[str, tuple[str, str]],
    periods_per_year: int = 252,
) -> pd.DataFrame:
    """Per-regime Sharpe / Max DD / CAGR table."""
    rows = []
    for name, (a, b) in regimes.items():
        a_ts = pd.Timestamp(a, tz="UTC")
        b_ts = pd.Timestamp(b, tz="UTC")
        sub = equity[(equity.index >= a_ts) & (equity.index <= b_ts)]
        m = metrics_dict(sub, periods_per_year)
        rows.append({"regime": name, **m})
    return pd.DataFrame(rows).set_index("regime")


# -------------------- OOS evaluation --------------------


def train_test(close: pd.DataFrame, train_frac: float = 0.7) -> tuple[pd.DataFrame, pd.DataFrame]:
    n = len(close)
    k = int(n * train_frac)
    return close.iloc[:k], close.iloc[k:]


def expanding_walk_forward(
    close: pd.DataFrame, n_folds: int, min_train_frac: float = 0.4
) -> list[tuple[pd.DataFrame, pd.DataFrame]]:
    """Return n_folds (train, test) splits with an expanding train window."""
    n = len(close)
    min_train = int(n * min_train_frac)
    remainder = n - min_train
    fold = remainder // n_folds
    out = []
    for i in range(n_folds):
        train_end = min_train + i * fold
        test_end = min_train + (i + 1) * fold if i < n_folds - 1 else n
        train = close.iloc[:train_end]
        test = close.iloc[train_end:test_end]
        if len(train) < 100 or len(test) < 20:
            continue
        out.append((train, test))
    return out


# -------------------- Strategy runners --------------------


def _run(close: pd.DataFrame, strat: object, fees_bps: float, periods_per_year: int) -> pd.Series:
    """Run a portfolio strategy on a close panel; return equity curve."""
    eng = PortfolioEngine(init_cash=10_000.0, fees_bps=fees_bps, periods_per_year=periods_per_year)
    w = strat.target_weights(close)  # type: ignore[attr-defined]
    res = eng.run(close, w)
    return res.equity


def buy_and_hold(close: pd.DataFrame) -> pd.Series:
    """Equal-weight static portfolio benchmark."""
    n_assets = close.shape[1]
    w = pd.DataFrame(
        np.full(close.shape, 1.0 / n_assets),
        index=close.index,
        columns=close.columns,
    )
    eng = PortfolioEngine(init_cash=10_000.0, fees_bps=FEES_FX_BPS, periods_per_year=252)
    res = eng.run(close, w)
    return res.equity


# -------------------- Sweeps & tables --------------------


def parameter_sweep(close: pd.DataFrame, fees_bps: float, ppy: int) -> pd.DataFrame:
    """Sweep TSMOM over the standard literature grid; report full-sample
    metrics for each setting. The mid-grid (lookback=63, vol_target=0.10)
    is the announced default — robustness is judged by *neighbour stability*,
    not by picking the best."""
    grids = []
    for lookback in (21, 63, 126, 252):
        for vol_target in (0.05, 0.10, 0.15):
            for rebalance in (5, 21, 63):
                strat = TSMomentum(
                    lookback=lookback,
                    vol_lookback=63,
                    vol_target=vol_target,
                    rebalance_period=rebalance,
                    periods_per_year=ppy,
                )
                eq = _run(close, strat, fees_bps, ppy)
                m = metrics_dict(eq, ppy)
                grids.append(
                    {
                        "lookback": lookback,
                        "vol_target": vol_target,
                        "rebalance": rebalance,
                        **m,
                    }
                )
    return pd.DataFrame(grids)


def oos_table(close: pd.DataFrame, fees_bps: float, ppy: int) -> pd.DataFrame:
    """70/30 train/test split + 5-fold expanding walk-forward.

    For each split we report both TSMOM and the equal-weight buy-and-hold
    benchmark, so the reader sees absolute alpha (TSMOM Sharpe - B&H Sharpe),
    not just headline Sharpe.
    """
    rows = []

    def _bh_metrics(df: pd.DataFrame) -> dict[str, float]:
        n_assets = df.shape[1]
        w = pd.DataFrame(np.full(df.shape, 1.0 / n_assets), index=df.index, columns=df.columns)
        eng_bh = PortfolioEngine(init_cash=10_000.0, fees_bps=fees_bps, periods_per_year=ppy)
        return metrics_dict(eng_bh.run(df, w).equity, ppy)

    # 70/30 split — default params decided on no in-sample tuning.
    tr, te = train_test(close, 0.7)
    for label, df in (("train_70", tr), ("test_30", te)):
        eq = _run(
            df,
            TSMomentum(
                lookback=63,
                vol_lookback=63,
                vol_target=0.10,
                rebalance_period=21,
                periods_per_year=ppy,
            ),
            fees_bps,
            ppy,
        )
        m_strat = metrics_dict(eq, ppy)
        m_bh = _bh_metrics(df)
        rows.append(
            {
                "split": label,
                "n_days": len(df),
                **m_strat,
                "bh_sharpe": m_bh["sharpe"],
                "bh_max_dd": m_bh["max_dd"],
            }
        )

    # 5-fold expanding walk-forward.
    for i, (_train, test) in enumerate(expanding_walk_forward(close, n_folds=5)):
        eq = _run(
            test,
            TSMomentum(
                lookback=63,
                vol_lookback=63,
                vol_target=0.10,
                rebalance_period=21,
                periods_per_year=ppy,
            ),
            fees_bps,
            ppy,
        )
        m_strat = metrics_dict(eq, ppy)
        m_bh = _bh_metrics(test)
        rows.append(
            {
                "split": f"oos_fold{i + 1}",
                "n_days": len(test),
                **m_strat,
                "bh_sharpe": m_bh["sharpe"],
                "bh_max_dd": m_bh["max_dd"],
            }
        )
    return pd.DataFrame(rows)


def correlation_matrix(close: pd.DataFrame, fees_bps: float, ppy: int) -> pd.DataFrame:
    """Correlation of *daily returns* between TSMomentum and existing
    portfolio strategies on the same close panel."""
    n_assets = close.shape[1]
    strategies: dict[str, object] = {
        "ts_momentum": TSMomentum(
            lookback=63, vol_target=0.10, rebalance_period=21, periods_per_year=ppy
        ),
        "trend_following": TrendFollowing(entry_lookback=20, exit_lookback=10),
        "cs_momentum": CSMomentum(lookback=28, top_k=max(1, n_assets // 2), holding_period=7),
        "topk_mom_rp": TopKMomentumRP(
            top_frac=0.5, vol_window=60, rebalance_days=21, mom_lookback=126
        ),
        "momentum_tilted_rp": MomentumTiltedRP(vol_window=60, rebalance_days=21, mom_lookback=126),
        "risk_parity": RiskParity(vol_window=60, rebalance_days=21),
    }
    curves: dict[str, pd.Series] = {}
    for name, strat in strategies.items():
        try:
            eq = _run(close, strat, fees_bps, ppy)
            curves[name] = eq.pct_change()
        except Exception as e:  # pragma: no cover - defensive
            print(f"  [warn] {name} failed: {e}", file=sys.stderr)
    if not curves:
        return pd.DataFrame()
    df = pd.DataFrame(curves).dropna(how="all")
    return df.corr().round(3)


# -------------------- Print helpers --------------------


def print_table(label: str, df: pd.DataFrame, fmt: str = ".3f") -> None:
    print(f"\n### {label}\n")
    if df.empty:
        print("(empty)\n")
        return
    print(df.to_markdown(floatfmt=fmt))
    print()


# -------------------- Main --------------------


def main() -> None:
    start, end = "2019-01-01", "2026-05-29"

    print(f"# TSMOM backtest report — start={start} end={end}")
    print(f"\nRun: `uv run python {Path(__file__).relative_to(HERE.parent)}`\n")

    # ============== FX majors (PRIMARY traditional-market basket) ==============
    fx_majors = build_fx_panel(FX_MAJORS, start, end)
    print(f"\n## FX majors universe: {list(fx_majors.columns)}  rows={len(fx_majors)}")
    print(f"date range: {fx_majors.index.min().date()} .. {fx_majors.index.max().date()}\n")

    # Buy-and-hold benchmark first — sanity check on the data.
    bh_eq = buy_and_hold(fx_majors)
    print(
        f"Equal-weight buy-and-hold benchmark: "
        f"Sharpe={metrics_dict(bh_eq)['sharpe']:.2f}, "
        f"CAGR={metrics_dict(bh_eq)['cagr']:.2%}, "
        f"MaxDD={metrics_dict(bh_eq)['max_dd']:.2%}"
    )

    # TSMomentum @ defaults — full sample numbers.
    default = TSMomentum(lookback=63, vol_lookback=63, vol_target=0.10, rebalance_period=21)
    eq_default = _run(fx_majors, default, FEES_FX_BPS, 252)
    print(f"TSMomentum @ defaults (full sample): {metrics_dict(eq_default)}")

    print_table(
        "OOS table — FX majors (defaults; no in-sample tuning)",
        oos_table(fx_majors, FEES_FX_BPS, 252),
    )

    sweep_fx = parameter_sweep(fx_majors, FEES_FX_BPS, 252)
    print_table(
        "Parameter sweep — FX majors (full sample, default vol_lookback=63)",
        sweep_fx.sort_values("sharpe", ascending=False).head(20),
    )

    regimes = {
        "covid_crash_2020-Q1": ("2020-01-01", "2020-04-30"),
        "covid_recov_2020-2021": ("2020-05-01", "2021-12-31"),
        "tightening_2022": ("2022-01-01", "2022-12-31"),
        "recovery_2023-2025": ("2023-01-01", "2025-12-31"),
        "current_2026_ytd": ("2026-01-01", "2026-05-29"),
    }
    print_table(
        "Regime breakdown — FX majors @ default params",
        regime_breakdown(eq_default, regimes),
    )

    print_table(
        "Correlation matrix vs existing strategies — FX majors",
        correlation_matrix(fx_majors, FEES_FX_BPS, 252),
    )

    # ============== FX broad (sensitivity to universe choice) ==============
    fx_broad = build_fx_panel(FX_BROAD, start, end)
    eq_broad = _run(fx_broad, default, FEES_FX_BPS, 252)
    print(f"\n## FX broad (G7 + EM) universe: {list(fx_broad.columns)}")
    print(f"TSMomentum @ defaults: {metrics_dict(eq_broad)}")
    print_table(
        "OOS table — FX broad (defaults)",
        oos_table(fx_broad, FEES_FX_BPS, 252),
    )

    # ============== US equity 2010-2018 (SECOND traditional-market basket) ==============
    print("\n## US equity 2010-2018 (py4fi2nd) — second traditional-market basket")
    us_start, us_end = "2010-01-04", "2018-06-29"
    us_eq = build_us_equity_panel(US_EQUITY, us_start, us_end)
    print(f"Universe: {list(us_eq.columns)}  rows={len(us_eq)}")
    print(f"date range: {us_eq.index.min().date()} .. {us_eq.index.max().date()}")
    eq_us_default = _run(us_eq, default, FEES_EQ_BPS, 252)
    print(f"TSMomentum @ defaults: {metrics_dict(eq_us_default)}")
    print(f"Equal-weight buy-and-hold benchmark: {metrics_dict(buy_and_hold(us_eq))}")
    print_table(
        "OOS table — US equity 2010-2018 (defaults)",
        oos_table(us_eq, FEES_EQ_BPS, 252),
    )
    print_table(
        "Parameter sweep — US equity 2010-2018",
        parameter_sweep(us_eq, FEES_EQ_BPS, 252).sort_values("sharpe", ascending=False).head(15),
    )
    us_regimes = {
        "post_gfc_recov_2010-2012": ("2010-01-04", "2012-12-31"),
        "ecb_qe_2013-2014": ("2013-01-01", "2014-12-31"),
        "china_scare_2015-2016Q1": ("2015-01-01", "2016-03-31"),
        "trump_rally_2016Q2-2017": ("2016-04-01", "2017-12-31"),
        "vix_spike_2018H1": ("2018-01-01", "2018-06-29"),
    }
    print_table(
        "Regime breakdown — US equity 2010-2018",
        regime_breakdown(eq_us_default, us_regimes),
    )
    print_table(
        "Correlation matrix vs existing strategies — US equity 2010-2018",
        correlation_matrix(us_eq, FEES_EQ_BPS, 252),
    )

    # ============== Crypto cross-check (NOT a primary-acceptance signal) ==============
    print("\n## Crypto cross-check (supplementary — not a primary-acceptance signal)")
    crypto = build_crypto_panel(CRYPTO, start, end)
    print(f"Universe: {list(crypto.columns)}  rows={len(crypto)}")
    default_crypto = TSMomentum(
        lookback=63,
        vol_lookback=63,
        vol_target=0.10,
        rebalance_period=21,
        periods_per_year=365,
    )
    eq_crypto = _run(crypto, default_crypto, FEES_CRYPTO_BPS, 365)
    print(f"TSMomentum @ defaults: {metrics_dict(eq_crypto, 365)}")
    print_table(
        "OOS table — crypto basket",
        oos_table(crypto, FEES_CRYPTO_BPS, 365),
    )
    print_table(
        "Regime breakdown — crypto basket",
        regime_breakdown(eq_crypto, regimes, periods_per_year=365),
    )


if __name__ == "__main__":
    main()
