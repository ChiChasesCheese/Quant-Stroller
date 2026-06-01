"""End-to-end backtest for ``VolRegimeLong`` on traditional markets.

The acceptance protocol (see the agent brief and CLAUDE.md):

  * **Primary universe: traditional markets.** SPY (US equity total return,
    1900-2025, close-only from SteelCerberus/us-market-data) plus two major
    forex pairs (EUR/USD and USD/JPY, daily OHLC 2013-2022 from
    ejtraderLabs/historical-data). At least two of these must clear the
    bar for the strategy to count as accepted.
  * **Crypto only as a robustness check** (BTC reference rate from
    coinmetrics) — not eligible for the acceptance table.
  * **Costs:** US equity 5 bps per side, FX 2 bps per side, crypto 10 bps.
  * **Walk-forward:** 70 / 30 in-sample / out-of-sample split *plus* a
    5-fold expanding-window walk-forward. The OOS Sharpe is what counts;
    the IS Sharpe is reported only as a contextual diagnostic.
  * **Parameter stability:** for each asset we run a grid of neighbouring
    parameter sets and report the Sharpe spread (max vs neighbours).
  * **Regime decomposition:** 2020-2021 / 2022 (Fed-hike bear) /
    2023-2025 (where data permits).
  * **Diversification:** correlations of daily portfolio returns against
    buy-and-hold and against the existing strategies in the repo.

Output:
  * Stdout: human-readable Markdown tables, ready to paste into the
    research note.
  * ``research/vol_regime_results.json``: machine-readable mirror.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.vbt_engine import VBTEngine
from quant.strategy.base import Strategy
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.sma_crossover import SmaCrossover
from quant.strategy.vol_regime import VolRegimeLong
from research.data_loader import (
    fetch_coin,
    fetch_forex_d1,
    fetch_us_equity_close,
    slice_window,
)

OUT_DIR = Path(__file__).resolve().parent
RESULTS_PATH = OUT_DIR / "vol_regime_results.json"

# --------------------- universe + cost configuration ---------------------

# Asset config: (label, loader-callable, fees-bps-per-side, periods-per-year,
# start-date, end-date or None for the loader's tail, group label).
ASSETS: list[tuple[str, str, float, int, str, str | None, str]] = [
    ("SPY", "spy", 5.0, 252, "1995-01-01", None, "traditional"),
    ("EURUSD", "eurusd", 2.0, 252, "2013-06-01", None, "traditional"),
    ("USDJPY", "usdjpy", 2.0, 252, "2013-06-01", None, "traditional"),
    ("BTC", "btc", 10.0, 365, "2015-01-01", None, "crypto"),
]

DEFAULT_PARAMS = dict(vol_window=21, calib_window=252, low_pct=50.0, high_pct=80.0)

PARAM_NEIGHBORHOOD = [
    dict(vol_window=15, calib_window=252, low_pct=50.0, high_pct=80.0),
    dict(vol_window=21, calib_window=252, low_pct=50.0, high_pct=80.0),  # base
    dict(vol_window=30, calib_window=252, low_pct=50.0, high_pct=80.0),
    dict(vol_window=21, calib_window=200, low_pct=50.0, high_pct=80.0),
    dict(vol_window=21, calib_window=378, low_pct=50.0, high_pct=80.0),
    dict(vol_window=21, calib_window=252, low_pct=40.0, high_pct=70.0),
    dict(vol_window=21, calib_window=252, low_pct=60.0, high_pct=85.0),
]

REGIME_WINDOWS: list[tuple[str, str, str]] = [
    ("2020-2021 post-COVID", "2020-01-01", "2021-12-31"),
    ("2022 Fed-hike bear", "2022-01-01", "2022-12-31"),
    ("2023-2025 disinflation", "2023-01-01", "2025-12-31"),
]


# ---------------------- data loading helpers ----------------------------


def load_bars(key: str) -> pd.DataFrame:
    if key == "spy":
        return fetch_us_equity_close()
    if key == "eurusd":
        return fetch_forex_d1("EURUSD")
    if key == "usdjpy":
        return fetch_forex_d1("USDJPY")
    if key == "btc":
        return fetch_coin("btc")
    raise KeyError(key)


# ----------------------- backtest helpers --------------------------------


@dataclass
class Metrics:
    n_bars: int
    sharpe: float
    sortino: float
    cagr: float
    max_drawdown: float
    total_return: float
    calmar: float


def _safe_metrics(equity: pd.Series, periods_per_year: int) -> Metrics:
    equity = equity.dropna()
    if len(equity) < 2:
        return Metrics(len(equity), 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    rets = equity.pct_change().dropna()
    sharpe = float(rets.mean() / rets.std() * np.sqrt(periods_per_year)) if rets.std() > 0 else 0.0
    downside = rets[rets < 0]
    sortino = (
        float(rets.mean() / downside.std() * np.sqrt(periods_per_year))
        if len(downside) > 0 and downside.std() > 0
        else 0.0
    )
    total_return = float(equity.iloc[-1] / equity.iloc[0] - 1.0)
    years = max(len(equity) / periods_per_year, 1e-9)
    cagr = float((equity.iloc[-1] / equity.iloc[0]) ** (1.0 / years) - 1.0)
    dd = equity / equity.cummax() - 1.0
    max_dd = float(dd.min())
    calmar = float(cagr / abs(max_dd)) if max_dd < 0 else 0.0
    return Metrics(len(equity), sharpe, sortino, cagr, max_dd, total_return, calmar)


def run_strategy(
    bars: pd.DataFrame,
    strat: Strategy,
    fees_bps: float,
    periods_per_year: int,
) -> tuple[Metrics, pd.Series]:
    """Run a strategy and return (metrics, equity_curve)."""
    if len(bars) < 50:
        return Metrics(len(bars), 0.0, 0.0, 0.0, 0.0, 0.0, 0.0), pd.Series(dtype=float)
    res = VBTEngine(init_cash=100_000.0, fees_bps=fees_bps).run(
        bars, strat, periods_per_year=periods_per_year
    )
    return _safe_metrics(res.equity, periods_per_year), res.equity


def buy_and_hold(bars: pd.DataFrame, periods_per_year: int) -> tuple[Metrics, pd.Series]:
    px = bars.set_index("ts")["close"].astype(float).dropna()
    if len(px) < 2:
        return Metrics(len(px), 0.0, 0.0, 0.0, 0.0, 0.0, 0.0), pd.Series(dtype=float)
    equity = 100_000.0 * (px / px.iloc[0])
    return _safe_metrics(equity, periods_per_year), equity


# ------------------ walk-forward (70/30 + 5-fold expanding) --------------


def split_70_30(bars: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Chronological split: first 70% is in-sample, last 30% is OOS.
    The split is on bar index, not on date — handles the irregular FX
    trading calendar cleanly.
    """
    cut = round(0.7 * len(bars))
    return bars.iloc[:cut].reset_index(drop=True), bars.iloc[cut:].reset_index(drop=True)


def expanding_5_fold(bars: pd.DataFrame) -> list[pd.DataFrame]:
    """Five expanding test windows.

    Test window k = bars[fold_k_start : fold_{k+1}_start], where the cuts
    divide the full series into 5 equal-length test slices starting after
    a minimum warm-up of 252 bars (one calib_window). The strategy's
    internal rolling stats serve as the implicit "training" — we don't
    refit parameters per fold (this is parameter robustness across time,
    not hyperparameter tuning).
    """
    n = len(bars)
    if n < 252 * 2:
        return []
    starts = np.linspace(252, n, 6, dtype=int)  # 6 cut points -> 5 windows
    folds = []
    for i in range(5):
        slc = bars.iloc[starts[i] : starts[i + 1]].reset_index(drop=True)
        if len(slc) >= 50:
            folds.append(slc)
    return folds


# -------------------- parameter stability ---------------------------------


def param_stability(
    bars: pd.DataFrame, fees_bps: float, periods_per_year: int
) -> list[tuple[str, float]]:
    """Run base + 6 neighbouring parameter sets; return list of
    (label, sharpe) ordered as in PARAM_NEIGHBORHOOD."""
    out = []
    for params in PARAM_NEIGHBORHOOD:
        strat = VolRegimeLong(**params, periods_per_year=periods_per_year)
        m, _ = run_strategy(bars, strat, fees_bps, periods_per_year)
        out.append((strat.name, m.sharpe))
    return out


# ------------------- correlation with existing strategies ----------------


def correlation_with_existing(bars: pd.DataFrame, periods_per_year: int) -> dict[str, float]:
    """Compute Pearson correlation of daily VolRegime returns against
    buy-and-hold, BBReversion (with default-ish params), and SMA crossover.
    """
    fees_bps = 5.0  # use the equity assumption for the corr calc (consistent)
    _, vr_eq = run_strategy(
        bars,
        VolRegimeLong(**DEFAULT_PARAMS, periods_per_year=periods_per_year),
        fees_bps,
        periods_per_year,
    )
    _, bh_eq = buy_and_hold(bars, periods_per_year)
    _, bb_eq = run_strategy(
        bars,
        BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10),
        fees_bps,
        periods_per_year,
    )
    _, sma_eq = run_strategy(bars, SmaCrossover(fast=20, slow=50), fees_bps, periods_per_year)

    def _rets(s: pd.Series) -> pd.Series:
        return s.pct_change().dropna()

    vr = _rets(vr_eq)
    bench = {
        "buy_and_hold": _rets(bh_eq),
        "bb_reversion": _rets(bb_eq),
        "sma_crossover": _rets(sma_eq),
    }
    out = {}
    for name, b in bench.items():
        joined = pd.concat([vr.rename("vr"), b.rename("b")], axis=1).dropna()
        if len(joined) < 30:
            out[name] = float("nan")
        else:
            out[name] = float(joined["vr"].corr(joined["b"]))
    return out


# --------------- regime decomposition ------------------------------------


def regime_decomposition(
    bars: pd.DataFrame, fees_bps: float, periods_per_year: int
) -> dict[str, Metrics]:
    out = {}
    for label, start, end in REGIME_WINDOWS:
        slc = slice_window(bars, start, end)
        if len(slc) < 50:
            out[label] = Metrics(len(slc), 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
            continue
        # IMPORTANT: we need the strategy to have its warm-up history, so
        # build the signal on the *full* bars but score it only on the slice.
        full_strat = VolRegimeLong(**DEFAULT_PARAMS, periods_per_year=periods_per_year)
        _, full_eq = run_strategy(bars, full_strat, fees_bps, periods_per_year)
        if full_eq.empty:
            out[label] = Metrics(0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
            continue
        start_ts = pd.Timestamp(start, tz="UTC")
        end_ts = pd.Timestamp(end, tz="UTC")
        slice_eq = full_eq[(full_eq.index >= start_ts) & (full_eq.index <= end_ts)]
        # Re-normalize to 1.0 at slice start so CAGR/MaxDD reflect the regime.
        if len(slice_eq) >= 2 and slice_eq.iloc[0] > 0:
            slice_eq = slice_eq / slice_eq.iloc[0]
        out[label] = _safe_metrics(slice_eq, periods_per_year)
    return out


# --------------------------- main driver --------------------------------


def fmt_metrics(m: Metrics) -> str:
    return (
        f"sharpe={m.sharpe:+.2f} sortino={m.sortino:+.2f} "
        f"CAGR={m.cagr * 100:+5.1f}% maxDD={m.max_drawdown * 100:+5.1f}% "
        f"ret={m.total_return * 100:+5.1f}% calmar={m.calmar:+.2f} "
        f"(n={m.n_bars})"
    )


def main() -> None:
    print("=" * 78)
    print("VolRegimeLong — backtest")
    print("=" * 78)

    all_results: dict[str, object] = {"assets": {}}

    for label, key, fees, ppy, start, end, group in ASSETS:
        bars_full = slice_window(load_bars(key), start, end)
        print(
            f"\n## {label}  ({group}; n={len(bars_full)};  "
            f"{bars_full['ts'].iloc[0].date()} → {bars_full['ts'].iloc[-1].date()};  "
            f"fees={fees}bps; ppy={ppy})"
        )

        # ---- Full-sample reference -----
        strat = VolRegimeLong(**DEFAULT_PARAMS, periods_per_year=ppy)
        full_m, _full_eq = run_strategy(bars_full, strat, fees, ppy)
        bh_m, _bh_eq = buy_and_hold(bars_full, ppy)
        print(f"  full-sample VolRegime: {fmt_metrics(full_m)}")
        print(f"  full-sample buy/hold:  {fmt_metrics(bh_m)}")

        # ---- 70/30 IS/OOS --------------
        is_bars, oos_bars = split_70_30(bars_full)
        is_m, _ = run_strategy(
            is_bars, VolRegimeLong(**DEFAULT_PARAMS, periods_per_year=ppy), fees, ppy
        )
        oos_m, _ = run_strategy(
            oos_bars, VolRegimeLong(**DEFAULT_PARAMS, periods_per_year=ppy), fees, ppy
        )
        oos_bh, _ = buy_and_hold(oos_bars, ppy)
        print(f"  IS (first 70%):        {fmt_metrics(is_m)}")
        print(f"  OOS (last 30%):        {fmt_metrics(oos_m)}")
        print(f"  OOS buy/hold:          {fmt_metrics(oos_bh)}")

        # ---- 5-fold expanding -----------
        folds = expanding_5_fold(bars_full)
        fold_sharpes = []
        for i, fold in enumerate(folds):
            m, _ = run_strategy(
                fold, VolRegimeLong(**DEFAULT_PARAMS, periods_per_year=ppy), fees, ppy
            )
            fold_sharpes.append(m.sharpe)
            print(
                f"  fold {i + 1}/{len(folds)} "
                f"({fold['ts'].iloc[0].date()}→{fold['ts'].iloc[-1].date()}): "
                f"{fmt_metrics(m)}"
            )

        # ---- parameter stability --------
        print("  parameter sweep (in-sample, full):")
        sweep = param_stability(bars_full, fees, ppy)
        for name, sh in sweep:
            print(f"    {name:55s} sharpe={sh:+.2f}")
        # max-vs-neighbour spread on the SPY/FX assets only
        sharpes = [sh for _, sh in sweep]
        if sharpes:
            best = max(sharpes)
            worst = min(sharpes)
            stability_pct = (
                float(abs(best - worst) / max(abs(best), 1e-9)) if abs(best) > 1e-6 else 0.0
            )
            print(
                f"  param spread: best={best:+.2f}, worst={worst:+.2f}, "
                f"max-min/best = {stability_pct * 100:.0f}%"
            )

        # ---- regime decomposition -------
        print("  regime decomposition:")
        regimes = regime_decomposition(bars_full, fees, ppy)
        for rlabel, rm in regimes.items():
            print(f"    {rlabel:30s} {fmt_metrics(rm)}")

        # ---- correlation with existing --
        print("  correlation with existing strategies:")
        corrs = correlation_with_existing(bars_full, ppy)
        for cname, cv in corrs.items():
            print(f"    vs {cname:20s} corr = {cv:+.2f}")

        all_results["assets"][label] = {  # type: ignore[index]
            "group": group,
            "n_bars": len(bars_full),
            "full": asdict(full_m),
            "buy_hold": asdict(bh_m),
            "is_70": asdict(is_m),
            "oos_30": asdict(oos_m),
            "oos_buy_hold": asdict(oos_bh),
            "folds_sharpe": fold_sharpes,
            "param_sweep": sweep,
            "regimes": {k: asdict(v) for k, v in regimes.items()},
            "correlations": corrs,
        }

    with RESULTS_PATH.open("w") as f:
        json.dump(all_results, f, indent=2, default=str)
    print(f"\nWrote {RESULTS_PATH}")


if __name__ == "__main__":
    main()
