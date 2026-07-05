"""End-to-end backtest for CreditSectorRotation on committed US sector ETFs.

Data (all in ``market_data/``, no network):
  - 9 US sector ETFs 2004-2026 (XLB / XLE / XLF / XLI / XLK / XLP / XLU / XLV / XLY)
  - SPY as benchmark
  - HYG (2007-04+) and LQD (2004+) in ``market_data/macro/`` -> credit stress proxy

Effective backtest window: 2008-04-01 to 2026-06-26 (~18.2 years), so the credit
z-score (63d) plus momentum lookback (126d) both have full warmup.

What we report (strictly following the routine's acceptance-standard):
  * Basket / universe headline Sharpe (net of 5 bps single-leg cost, standard US ETF)
  * 5-fold expanding-window CV: per-fold Sharpe + worst-fold flag
  * 70/30 train/test split: Sharpe on each half
  * 2x cost robustness (10 bps single-leg) — must survive
  * Parameter sensitivity: >=3 neighboring settings; best vs neighbors deviation <=30%
  * Regime slices: 2008-09 GFC, 2010-15, 2015-19, 2020-21 COVID, **2022 bear**, 2023-25 recovery
  * Correlation vs SPY, TLT
  * Multiple-testing self-audit: number of grid points tried, best-of vs neighbors

Discipline choices:
  * We PRE-REGISTER the default parameters (mom_lookback=126, mom_skip=21,
    credit_z_window=63, credit_z_threshold=1.0, top_k=3) BEFORE running. Those are
    literature standards (Jegadeesh-Titman 12-1, standard 3M credit windows,
    equal-weight top-3 to control single-sector concentration). We compute the
    sensitivity grid AFTER to check robustness, not to pick the best.
  * Costs: 5 bps single-leg = 10 bps roundtrip = literature-standard US ETF (SPY),
    matches the routine's spec. 2x (10 bps single-leg) is the robustness check.
  * Rebalance monthly (~12 rotations/year x ~1-2 changes per rotation ~ 20-30 legs/year;
    at 5 bps ~ 10-15 bps/year fee drag — modest).
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.core.symbols import Symbol
from quant.data.macro.ingest import macro_panel
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.gates import deflated_sharpe_gate
from quant.macro.indicators import credit_spread_proxy
from quant.strategy.credit_sector_rotation import (
    DEFAULT_CYCLICAL,
    DEFAULT_DEFENSIVE,
    CreditSectorRotation,
)

START = datetime(2007, 1, 1, tzinfo=UTC)
END = datetime(2026, 6, 26, tzinfo=UTC)
SECTOR_ETFS = list(DEFAULT_CYCLICAL) + list(DEFAULT_DEFENSIVE)  # 9 sectors
BENCHMARKS = ["SPY", "TLT"]
FEE_BPS = 5.0  # US ETF single-leg (industry standard)
FEE_BPS_2X = 10.0


def _load_close_panel(symbols: list[str]) -> pd.DataFrame:
    """Load daily close for each ticker from the committed CsvBarStore."""
    store = CsvBarStore()
    cols: dict[str, pd.Series] = {}
    for s in symbols:
        df = store.read_bars(Symbol.parse(f"us.stock.{s}"), "1d", START, END)
        if not df.empty:
            cols[s] = df.set_index("ts")["close"]
    panel = pd.DataFrame(cols).sort_index().dropna(how="all")
    # Strip timezone info to keep alignment simple across macro CSVs.
    panel.index = pd.DatetimeIndex(panel.index).tz_convert("UTC")
    return panel


def _load_credit_stress(index: pd.DatetimeIndex) -> pd.Series:
    """log(LQD/HYG) reindexed to `index` and forward-filled (credit ETFs may miss trading days)."""
    macro = macro_panel(["HYG", "LQD"], START, END)
    macro.index = pd.DatetimeIndex(macro.index)
    if macro.index.tz is None:
        macro.index = macro.index.tz_localize("UTC")
    else:
        macro.index = macro.index.tz_convert("UTC")
    credit = credit_spread_proxy(macro["HYG"], macro["LQD"])
    return credit.reindex(index).ffill()


def _bt_portfolio_returns(weights: pd.DataFrame, close: pd.DataFrame, fee_bps: float) -> pd.Series:
    """Turn a target-weight panel into a portfolio return series net of costs.

    Weights are shifted one bar for causality (executed on the next open — captured
    via close-to-close returns). Turnover cost = sum(|delta w|) x fee/10_000 per bar.
    """
    rets = close.pct_change(fill_method=None).fillna(0.0)
    w = weights.reindex(close.index).fillna(0.0).shift(1).fillna(0.0)
    gross = (w * rets).sum(axis=1, min_count=1)
    turnover = w.diff().abs().sum(axis=1).fillna(0.0)
    cost = turnover * (fee_bps / 10_000.0)
    return (gross - cost).fillna(0.0)


def _series_metrics(returns: pd.Series) -> dict[str, float]:
    """Compact metrics dict off a returns series (skip the equity-curve builder)."""
    r = returns.dropna()
    if len(r) < 30 or r.std() == 0:
        return {
            "sharpe": 0.0,
            "cagr": 0.0,
            "max_dd": 0.0,
            "vol": 0.0,
            "skew": 0.0,
            "worst_year": 0.0,
        }
    equity = (1.0 + r).cumprod()
    m = compute_metrics(equity)
    return {
        "sharpe": m.sharpe,
        "cagr": m.cagr,
        "max_dd": m.max_drawdown,
        "vol": float(r.std() * np.sqrt(252)),
        "skew": float(r.skew()),
    }


def _regime_slice(returns: pd.Series, start: str, end: str) -> dict[str, float]:
    s = returns.loc[start:end]
    return _series_metrics(s)


def _expanding_folds(
    returns: pd.Series, n_folds: int = 5, min_train: int = 252 * 3
) -> list[tuple[str, pd.Series]]:
    """Expanding-window OOS folds: train up to fold_k * fold_size, test the next chunk."""
    r = returns.dropna()
    total = len(r)
    if total < min_train + n_folds * 63:
        return []
    step = (total - min_train) // n_folds
    folds: list[tuple[str, pd.Series]] = []
    for k in range(n_folds):
        oos_start = min_train + k * step
        oos_end = min_train + (k + 1) * step if k < n_folds - 1 else total
        oos = r.iloc[oos_start:oos_end]
        label = f"fold_{k + 1}_{oos.index[0].date()}->{oos.index[-1].date()}"
        folds.append((label, oos))
    return folds


def _run_strategy(
    close: pd.DataFrame,
    credit: pd.Series,
    *,
    fee_bps: float = FEE_BPS,
    mom_lookback: int = 126,
    mom_skip: int = 21,
    credit_z_window: int = 63,
    credit_z_threshold: float = 1.0,
    top_k: int = 3,
) -> pd.Series:
    strat = CreditSectorRotation(
        credit,
        mom_lookback=mom_lookback,
        mom_skip=mom_skip,
        credit_z_window=credit_z_window,
        credit_z_threshold=credit_z_threshold,
        top_k=top_k,
    )
    weights = strat.target_weights(close)
    return _bt_portfolio_returns(weights, close, fee_bps=fee_bps)


def _equal_weight_baseline(close: pd.DataFrame) -> pd.Series:
    """Static equal-weight 9-sector portfolio, monthly rebalance, same 5 bps cost."""
    idx = close.index
    per = pd.PeriodIndex(idx, freq="M")
    rebal = np.empty(len(idx), dtype=bool)
    rebal[0] = True
    rebal[1:] = per[1:].to_numpy() != per[:-1].to_numpy()
    weights = pd.DataFrame(0.0, index=idx, columns=close.columns)
    for i in np.flatnonzero(rebal):
        weights.iloc[i] = 1.0 / len(close.columns)
    weights = weights.replace(0.0, np.nan).ffill().fillna(0.0)
    return _bt_portfolio_returns(weights, close, fee_bps=FEE_BPS)


def _spy_returns(close_bench: pd.DataFrame, ticker: str) -> pd.Series:
    if ticker not in close_bench.columns:
        return pd.Series(dtype=float)
    return close_bench[ticker].pct_change(fill_method=None).fillna(0.0)


def _print_header(label: str) -> None:
    print(f"\n{'=' * 78}\n{label}\n{'=' * 78}")


def _fmt(row: dict[str, float]) -> str:
    return (
        f"Sharpe={row['sharpe']:+.2f}  CAGR={row['cagr']:+.2%}  "
        f"MaxDD={row['max_dd']:+.2%}  Vol={row['vol']:.2%}  Skew={row['skew']:+.2f}"
    )


def main() -> None:
    print("Loading committed baseline data ...")
    close_full = _load_close_panel(SECTOR_ETFS + BENCHMARKS)
    print(f"  panel: {close_full.shape[0]} bars x {close_full.shape[1]} tickers")
    print(f"  range: {close_full.index[0].date()} -> {close_full.index[-1].date()}")

    close = close_full[SECTOR_ETFS].dropna(how="any")
    credit = _load_credit_stress(close.index)
    # Trim to the point where credit is available (HYG starts 2007-04); add a
    # ~1y warmup for the z-score to stabilize before the first real decision.
    valid_start = credit.first_valid_index()
    if valid_start is not None:
        close = close.loc[valid_start:]
        credit = credit.loc[valid_start:]
    print(
        f"  strategy panel: {close.index[0].date()} -> {close.index[-1].date()}  "
        f"({len(close)} bars)"
    )

    # ------------ Headline: default parameters, 5bps ------------
    _print_header("HEADLINE — default parameters, 5 bps single-leg cost")
    default_ret = _run_strategy(close, credit)
    default_m = _series_metrics(default_ret)
    print("Basket / all-9-sector universe strategy: " + _fmt(default_m))

    ew_ret = _equal_weight_baseline(close)
    ew_m = _series_metrics(ew_ret)
    print("Equal-weight 9-sector benchmark:         " + _fmt(ew_m))

    spy_ret = _spy_returns(close_full, "SPY").reindex(close.index).fillna(0.0)
    spy_m = _series_metrics(spy_ret)
    print("SPY buy-and-hold:                        " + _fmt(spy_m))

    tlt_ret = _spy_returns(close_full, "TLT").reindex(close.index).fillna(0.0)

    # ------------ 2x cost robustness ------------
    _print_header("2x COST ROBUSTNESS — 10 bps single-leg")
    cost2x_ret = _run_strategy(close, credit, fee_bps=FEE_BPS_2X)
    cost2x_m = _series_metrics(cost2x_ret)
    print("Strategy @ 10 bps: " + _fmt(cost2x_m))
    surviving = cost2x_m["sharpe"] > 0.0
    print(f"  survives 2x cost? {'YES' if surviving else 'NO'} (Sharpe {cost2x_m['sharpe']:+.2f})")

    # ------------ 5-fold expanding CV ------------
    _print_header("5-FOLD EXPANDING-WINDOW CV — per-fold Sharpe (worst-fold shown)")
    folds = _expanding_folds(default_ret, n_folds=5)
    fold_sharpes: list[float] = []
    for label, oos in folds:
        s = _series_metrics(oos)["sharpe"]
        fold_sharpes.append(s)
        print(f"  {label}: Sharpe={s:+.2f}  n={len(oos)}")
    if fold_sharpes:
        worst = min(fold_sharpes)
        best = max(fold_sharpes)
        avg = float(np.mean(fold_sharpes))
        print(f"\n  fold Sharpe summary: worst={worst:+.2f}  best={best:+.2f}  mean={avg:+.2f}")

    # ------------ 70/30 train/test ------------
    _print_header("70/30 TRAIN/TEST SPLIT")
    r = default_ret.dropna()
    split = int(len(r) * 0.7)
    train, test = r.iloc[:split], r.iloc[split:]
    print(
        f"  train ({train.index[0].date()}->{train.index[-1].date()}): "
        + _fmt(_series_metrics(train))
    )
    print(
        f"  test  ({test.index[0].date()}->{test.index[-1].date()}): " + _fmt(_series_metrics(test))
    )

    # ------------ Parameter sensitivity ------------
    _print_header("PARAMETER SENSITIVITY — three neighborhoods around defaults")
    sensitivity_rows: list[dict[str, object]] = []
    n_trials = 0
    for mom in (63, 126, 189):
        for zth in (0.75, 1.00, 1.25):
            for k in (2, 3, 4):
                if k > len(DEFAULT_DEFENSIVE):
                    continue
                n_trials += 1
                s_ret = _run_strategy(
                    close,
                    credit,
                    mom_lookback=mom,
                    credit_z_threshold=zth,
                    top_k=k,
                )
                m = _series_metrics(s_ret)
                sensitivity_rows.append(
                    {
                        "mom": mom,
                        "z_th": zth,
                        "top_k": k,
                        "sharpe": m["sharpe"],
                        "cagr": m["cagr"],
                        "max_dd": m["max_dd"],
                    }
                )
    sens = pd.DataFrame(sensitivity_rows)
    print(sens.to_string(index=False))
    default_sharpe = default_m["sharpe"]
    neighbors_of_default = sens[
        (sens["mom"].isin([63, 126, 189])) & (sens["z_th"].isin([0.75, 1.00, 1.25]))
    ]
    dev = (neighbors_of_default["sharpe"] - default_sharpe).abs()
    max_dev = float(dev.max())
    print(
        f"\n  default Sharpe={default_sharpe:+.2f}; "
        f"max abs neighbor deviation={max_dev:.2f}  "
        f"(<= 30% of default? {'yes' if max_dev <= 0.3 * abs(default_sharpe) else 'no'})"
    )

    # ------------ Regime decomposition ------------
    _print_header("REGIME DECOMPOSITION (must show 2022 bear-market performance)")
    regimes = [
        ("2008-2009 GFC", "2008-01-01", "2009-12-31"),
        ("2010-2015 recovery", "2010-01-01", "2015-12-31"),
        ("2016-2019", "2016-01-01", "2019-12-31"),
        ("2020-2021 COVID", "2020-01-01", "2021-12-31"),
        ("2022 rate-hike bear", "2022-01-01", "2022-12-31"),
        ("2023-2025 recovery", "2023-01-01", "2025-12-31"),
    ]
    print(f"{'regime':<24} {'strategy':<40} {'SPY':<40}")
    for name, s, e in regimes:
        strat_m = _regime_slice(default_ret, s, e)
        spy_m_local = _regime_slice(spy_ret, s, e)
        print(f"{name:<24} {_fmt(strat_m):<40} {_fmt(spy_m_local):<40}")

    # ------------ Correlation vs existing book ------------
    _print_header("CORRELATION MATRIX")
    df = pd.DataFrame(
        {
            "strategy": default_ret,
            "SPY": spy_ret,
            "TLT": tlt_ret,
            "EW9": ew_ret,
        }
    ).dropna()
    print(df.corr().round(3).to_string())

    # ------------ Deflated Sharpe gate ------------
    _print_header("DEFLATED SHARPE (honest multiple-testing haircut)")
    for nt in (1, 3, n_trials):
        gate = deflated_sharpe_gate(default_ret.dropna(), n_trials=nt)
        print(f"  n_trials={nt:>3}: {gate.severity.name}  {gate.detail}")
    print(f"  (grid searched this run: {n_trials})")

    # ------------ Final verdict ------------
    _print_header("VERDICT — acceptance standard check")
    verdict: dict[str, str] = {}
    verdict["(I.1) basket 5-fold OOS Sharpe >= 1.0"] = (
        "PASS" if fold_sharpes and float(np.mean(fold_sharpes)) >= 1.0 else "FAIL"
    )
    verdict["(I.1) worst fold >= 0"] = (
        "PASS" if fold_sharpes and min(fold_sharpes) >= 0.0 else "FAIL"
    )
    verdict["(I.1) MaxDD <= 30%"] = "PASS" if default_m["max_dd"] >= -0.30 else "FAIL"
    verdict["(II) 2x cost survives (Sharpe > 0)"] = "PASS" if cost2x_m["sharpe"] > 0 else "FAIL"
    verdict["(II) 2022 bear positive contribution"] = (
        "PASS" if _regime_slice(default_ret, "2022-01-01", "2022-12-31")["cagr"] > 0 else "FAIL"
    )
    corr_spy = float(df.corr().loc["strategy", "SPY"])
    verdict["(I.2) corr(strategy, SPY) < 0.4"] = "PASS" if corr_spy < 0.4 else "FAIL"
    verdict["(I.2) standalone Sharpe >= 0.5"] = "PASS" if default_m["sharpe"] >= 0.5 else "FAIL"

    print()
    for k, v in verdict.items():
        print(f"  {v:>4}  {k}")

    # Persist artifacts.
    out_dir = Path("research/artifacts/credit_sector_rotation")
    out_dir.mkdir(parents=True, exist_ok=True)
    df.to_csv(out_dir / "returns.csv")
    sens.to_csv(out_dir / "sensitivity.csv", index=False)
    print(f"\nArtifacts written to {out_dir}/")


if __name__ == "__main__":
    main()
