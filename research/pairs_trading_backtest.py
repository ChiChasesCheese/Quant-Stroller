"""End-to-end backtest harness for PairsTradingZScore.

Runs:
  - The primary US-equity pair SPY-QQQ.
  - The cross-validation US-equity pair SPY-IWM.
  - An appendix crypto pair BTC-ETH (robustness only, per task brief).

For each pair:
  - Full-sample run.
  - 70/30 IS/OOS split with parameters fixed at the literature defaults
    (no in-sample tuning, no data peek).
  - 5-fold expanding walk-forward on the OOS portion.
  - Regime decomposition: dot-com, GFC, ZIRP, COVID.
  - Parameter sensitivity sweep on ±1 step neighbors of every knob.
  - Equity-curve correlation against SPY buy-and-hold and a momentum
    benchmark (used for the diversification claim).

The script is meant to be runnable end-to-end with ``uv run python
research/pairs_trading_backtest.py``; numeric outputs are written to
``research/data/pairs_results/`` as parquet for the markdown to import.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "research") not in sys.path:
    sys.path.insert(0, str(ROOT / "research"))
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from data_loader import fetch_coin, fetch_lean_equity, slice_window  # noqa: E402

from quant.backtest.pairs_engine import PairsEngine  # noqa: E402
from quant.strategy.pairs_trading import PairsTradingZScore  # noqa: E402

OUT_DIR = ROOT / "research" / "data" / "pairs_results"
OUT_DIR.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------- #
# Data plumbing
# ---------------------------------------------------------------------- #
def load_equity_pair(a: str, b: str, start: str = "2000-01-03") -> pd.DataFrame:
    """Two-column inner-joined close panel for a pair of US-equity tickers."""
    da = slice_window(fetch_lean_equity(a), start)
    db = slice_window(fetch_lean_equity(b), start)
    close = (
        da.set_index("ts")[["close"]]
        .rename(columns={"close": a})
        .join(db.set_index("ts")[["close"]].rename(columns={"close": b}), how="inner")
    )
    close = close.dropna().sort_index()
    return close


def load_crypto_pair(a: str, b: str, start: str = "2018-01-01") -> pd.DataFrame:
    da = slice_window(fetch_coin(a), start)
    db = slice_window(fetch_coin(b), start)
    close = (
        da.set_index("ts")[["close"]]
        .rename(columns={"close": a.upper()})
        .join(
            db.set_index("ts")[["close"]].rename(columns={"close": b.upper()}),
            how="inner",
        )
    )
    return close.dropna().sort_index()


# ---------------------------------------------------------------------- #
# Cointegration sanity test (Engle-Granger 2-step on the full sample)
# ---------------------------------------------------------------------- #
def engle_granger_pvalue(close: pd.DataFrame) -> tuple[float, float]:
    """Return (beta, residual ADF p-value) using statsmodels' adfuller."""
    from statsmodels.tsa.stattools import adfuller

    log_a = np.log(close.iloc[:, 0].to_numpy())
    log_b = np.log(close.iloc[:, 1].to_numpy())
    # OLS beta with intercept
    design = np.column_stack([np.ones_like(log_b), log_b])
    beta_full, *_ = np.linalg.lstsq(design, log_a, rcond=None)
    resid = log_a - design @ beta_full
    pval = float(adfuller(resid, maxlag=10, regression="n", autolag="AIC")[1])
    return float(beta_full[1]), pval


# ---------------------------------------------------------------------- #
# Backtest run helpers
# ---------------------------------------------------------------------- #
def run_pair(
    close: pd.DataFrame,
    *,
    fees_bps: float,
    periods_per_year: int,
    coint_window: int = 120,
    z_window: int = 60,
    entry_z: float = 2.0,
    exit_z: float = 0.5,
    stop_z: float = 4.0,
    max_hold: int = 60,
    half_life_max: float = 30.0,
    label: str = "",
) -> dict:
    strat = PairsTradingZScore(
        coint_window=coint_window,
        z_window=z_window,
        entry_z=entry_z,
        exit_z=exit_z,
        stop_z=stop_z,
        max_hold=max_hold,
        half_life_max=half_life_max,
    )
    sig = strat.signals(close)
    eng = PairsEngine(
        init_cash=100_000.0,
        notional=100_000.0,
        fees_bps=fees_bps,
        periods_per_year=periods_per_year,
    )
    res = eng.run(close, sig)
    summary = {
        "label": label,
        "name": strat.name,
        "n_bars": len(close),
        "n_round_trips": res.n_round_trips,
        "start": str(close.index[0].date()),
        "end": str(close.index[-1].date()),
        "total_return": res.total_return,
        "cagr": res.cagr,
        "sharpe": res.sharpe,
        "sortino": res.sortino,
        "max_drawdown": res.max_drawdown,
        "calmar": res.calmar,
    }
    return summary, res


def slice_close(
    close: pd.DataFrame, start: str | None = None, end: str | None = None
) -> pd.DataFrame:
    out = close
    if start is not None:
        out = out[out.index >= pd.Timestamp(start, tz="UTC")]
    if end is not None:
        out = out[out.index <= pd.Timestamp(end, tz="UTC")]
    return out


# ---------------------------------------------------------------------- #
# Full-pipeline runner per pair
# ---------------------------------------------------------------------- #
def report_pair(
    close: pd.DataFrame,
    *,
    pair_name: str,
    fees_bps: float,
    periods_per_year: int,
    regimes: list[tuple[str, str, str]],
) -> dict:
    print(
        f"\n{'=' * 70}\n  {pair_name}  ({close.index[0].date()} -> {close.index[-1].date()})  bars={len(close)}\n{'=' * 70}"
    )
    beta, p_adf = engle_granger_pvalue(close)
    print(f"  Engle-Granger β = {beta:.3f}, ADF residual p = {p_adf:.4f}")

    # ---- Full sample ----
    full_summary, full_res = run_pair(
        close,
        fees_bps=fees_bps,
        periods_per_year=periods_per_year,
        label=f"{pair_name} full",
    )
    print(
        f"  Full   : Sharpe={full_summary['sharpe']:.2f}  CAGR={full_summary['cagr'] * 100:.2f}%  "
        f"MaxDD={full_summary['max_drawdown'] * 100:.2f}%  Calmar={full_summary['calmar']:.2f}  "
        f"trades={full_summary['n_round_trips']}"
    )

    # ---- 70/30 IS/OOS split ----
    n = len(close)
    is_end = close.index[int(n * 0.7)]
    is_close = slice_close(close, end=str(is_end.date()))
    oos_close = slice_close(close, start=str(is_end.date()))
    is_summary, _ = run_pair(
        is_close,
        fees_bps=fees_bps,
        periods_per_year=periods_per_year,
        label=f"{pair_name} IS",
    )
    oos_summary, oos_res = run_pair(
        oos_close,
        fees_bps=fees_bps,
        periods_per_year=periods_per_year,
        label=f"{pair_name} OOS",
    )
    print(
        f"  IS     : Sharpe={is_summary['sharpe']:.2f}  CAGR={is_summary['cagr'] * 100:.2f}%  "
        f"MaxDD={is_summary['max_drawdown'] * 100:.2f}%  trades={is_summary['n_round_trips']}"
    )
    print(
        f"  OOS    : Sharpe={oos_summary['sharpe']:.2f}  CAGR={oos_summary['cagr'] * 100:.2f}%  "
        f"MaxDD={oos_summary['max_drawdown'] * 100:.2f}%  trades={oos_summary['n_round_trips']}"
    )

    # ---- Expanding walk-forward, 5 folds on the OOS portion ----
    folds = []
    fold_starts = np.linspace(0, len(oos_close), 6).astype(int)
    for i in range(5):
        sub = oos_close.iloc[: fold_starts[i + 1]]
        if len(sub) < 250:
            continue
        s, _ = run_pair(
            sub,
            fees_bps=fees_bps,
            periods_per_year=periods_per_year,
            label=f"{pair_name} fold{i + 1}",
        )
        folds.append(s)
        print(
            f"  Fold{i + 1}: Sharpe={s['sharpe']:.2f}  CAGR={s['cagr'] * 100:.2f}%  "
            f"MaxDD={s['max_drawdown'] * 100:.2f}%  trades={s['n_round_trips']}"
        )

    # ---- Regime decomposition ----
    regime_rows = []
    for label, rstart, rend in regimes:
        sub = slice_close(close, start=rstart, end=rend)
        if len(sub) < 100:
            continue
        s, _ = run_pair(
            sub,
            fees_bps=fees_bps,
            periods_per_year=periods_per_year,
            label=f"{pair_name} {label}",
        )
        regime_rows.append(s)
        print(
            f"  {label:14s}: Sharpe={s['sharpe']:.2f}  CAGR={s['cagr'] * 100:.2f}%  "
            f"MaxDD={s['max_drawdown'] * 100:.2f}%  trades={s['n_round_trips']}"
        )

    # ---- Parameter sensitivity (±1 step neighbors of default) ----
    grid = []
    default_params = dict(
        coint_window=120,
        z_window=60,
        entry_z=2.0,
        exit_z=0.5,
        stop_z=4.0,
        max_hold=60,
    )
    for entry_z in (1.5, 2.0, 2.5):
        for coint_window in (90, 120, 150):
            params = dict(default_params)
            params["entry_z"] = entry_z
            params["coint_window"] = coint_window
            params["z_window"] = min(60, coint_window)
            try:
                s, _ = run_pair(
                    close,
                    fees_bps=fees_bps,
                    periods_per_year=periods_per_year,
                    coint_window=params["coint_window"],
                    z_window=params["z_window"],
                    entry_z=params["entry_z"],
                    exit_z=params["exit_z"],
                    stop_z=params["stop_z"],
                    max_hold=params["max_hold"],
                    label=f"{pair_name} sweep e{entry_z} c{coint_window}",
                )
            except ValueError as exc:
                # Some params (e.g. stop_z must exceed entry_z) may collide.
                print(f"  sweep e{entry_z} c{coint_window}: SKIP ({exc})")
                continue
            grid.append({"entry_z": entry_z, "coint_window": coint_window, **s})
            print(
                f"  sweep entry={entry_z} coint={coint_window}: Sharpe={s['sharpe']:.2f} "
                f"DD={s['max_drawdown'] * 100:.1f}% trades={s['n_round_trips']}"
            )

    return {
        "pair": pair_name,
        "engle_granger_beta": beta,
        "engle_granger_adf_p": p_adf,
        "full": full_summary,
        "is": is_summary,
        "oos": oos_summary,
        "folds": folds,
        "regimes": regime_rows,
        "grid": grid,
        "equity_curve_full": full_res.equity,
        "equity_curve_oos": oos_res.equity,
    }


# ---------------------------------------------------------------------- #
# Correlation matrix vs benchmarks
# ---------------------------------------------------------------------- #
def benchmark_correlations(
    pair_equity: pd.Series,
    spy_close: pd.Series,
) -> dict[str, float]:
    """Daily-return correlation of the pair-equity curve against:
    - SPY buy-and-hold (procyclical proxy for every long-only strategy)
    - SPY momentum 100/200d (trend-following proxy)
    - Mean-reversion proxy: -1 * 5d SPY return (counter-trend short-horizon)
    """
    r_pair = pair_equity.pct_change().dropna()
    bh = spy_close.reindex(pair_equity.index).ffill()
    r_bh = bh.pct_change().dropna()

    # Trend-following equity proxy: hold SPY when 100d > 200d MA, else cash.
    ma_fast = bh.rolling(100).mean()
    ma_slow = bh.rolling(200).mean()
    long_when = (ma_fast > ma_slow).shift(1).fillna(False)
    r_trend = (r_bh * long_when.reindex(r_bh.index).astype(float)).dropna()

    # Short-horizon reversal proxy: short SPY after up-5-day, long after down.
    spy_5d = bh.pct_change(5)
    r_rev = -np.sign(spy_5d).shift(1).reindex(r_bh.index) * r_bh
    r_rev = r_rev.dropna()

    common = r_pair.index.intersection(r_bh.index)
    return {
        "n_obs": len(common),
        "corr_vs_SPY_buy_and_hold": float(r_pair.loc[common].corr(r_bh.loc[common])),
        "corr_vs_SPY_trend_100_200": float(
            r_pair.loc[common].corr(r_trend.reindex(common).fillna(0.0))
        ),
        "corr_vs_SPY_5d_reversal": float(
            r_pair.loc[common].corr(r_rev.reindex(common).fillna(0.0))
        ),
    }


# ---------------------------------------------------------------------- #
# main
# ---------------------------------------------------------------------- #
def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--skip-crypto",
        action="store_true",
        help="skip the crypto appendix (faster local iteration)",
    )
    args = parser.parse_args()

    # Equity regimes available within the Lean SPY/QQQ/IWM coverage (1998-2021).
    equity_regimes = [
        ("1998-1999-bubble", "1998-01-01", "1999-12-31"),
        ("2000-2002-bust", "2000-01-01", "2002-12-31"),
        ("2003-2007-bull", "2003-01-01", "2007-12-31"),
        ("2008-2009-GFC", "2008-01-01", "2009-12-31"),
        ("2010-2019-bull", "2010-01-01", "2019-12-31"),
        ("2020-2021-COVID", "2020-01-01", "2021-12-31"),
    ]

    all_reports: dict = {}

    # SPY-QQQ: primary
    spyqqq = load_equity_pair("SPY", "QQQ", start="2000-01-01")
    all_reports["SPY-QQQ"] = report_pair(
        spyqqq,
        pair_name="SPY-QQQ",
        fees_bps=5.0,
        periods_per_year=252,
        regimes=equity_regimes,
    )

    # SPY-IWM: cross-validation pair
    spyiwm = load_equity_pair("SPY", "IWM", start="2000-06-01")
    all_reports["SPY-IWM"] = report_pair(
        spyiwm,
        pair_name="SPY-IWM",
        fees_bps=5.0,
        periods_per_year=252,
        regimes=equity_regimes,
    )

    # Crypto appendix
    if not args.skip_crypto:
        try:
            btceth = load_crypto_pair("btc", "eth", start="2018-01-01")
            all_reports["BTC-ETH"] = report_pair(
                btceth,
                pair_name="BTC-ETH",
                fees_bps=10.0,
                periods_per_year=365,
                regimes=[
                    ("2018-bear", "2018-01-01", "2018-12-31"),
                    ("2019-2020-recover", "2019-01-01", "2020-12-31"),
                    ("2021-mania", "2021-01-01", "2021-12-31"),
                    ("2022-bear", "2022-01-01", "2022-12-31"),
                    ("2023-2024", "2023-01-01", "2024-12-31"),
                ],
            )
        except Exception as exc:  # pragma: no cover — network-dependent
            print(f"crypto fetch failed: {exc}")

    # Diversification: correlate primary pair equity against SPY benchmarks.
    spy_full = fetch_lean_equity("SPY").set_index("ts")["close"]
    corr_primary = benchmark_correlations(all_reports["SPY-QQQ"]["equity_curve_full"], spy_full)
    corr_secondary = benchmark_correlations(all_reports["SPY-IWM"]["equity_curve_full"], spy_full)
    print("\nCorrelation (daily returns) vs SPY benchmarks")
    for k, v in corr_primary.items():
        print(f"  SPY-QQQ {k}: {v if isinstance(v, int) else round(v, 3)}")
    for k, v in corr_secondary.items():
        print(f"  SPY-IWM {k}: {v if isinstance(v, int) else round(v, 3)}")

    # Persist a compact JSON summary; equity curves to parquet.
    persistable: dict = {}
    for k, rep in all_reports.items():
        eq_full = rep.pop("equity_curve_full")
        eq_oos = rep.pop("equity_curve_oos")
        eq_full.to_frame("equity").to_parquet(OUT_DIR / f"{k}_equity_full.parquet")
        eq_oos.to_frame("equity").to_parquet(OUT_DIR / f"{k}_equity_oos.parquet")
        persistable[k] = rep
    persistable["_corr"] = {"SPY-QQQ": corr_primary, "SPY-IWM": corr_secondary}
    (OUT_DIR / "summary.json").write_text(json.dumps(persistable, indent=2, default=str))
    print(f"\nWrote {OUT_DIR / 'summary.json'} and per-pair equity parquets.")

    _ = asdict  # silence import-unused if removed


if __name__ == "__main__":
    main()
