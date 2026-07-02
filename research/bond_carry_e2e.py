"""bond_carry — term-slope carry timing on a US bond ETF basket.

The signal is the trailing z-score of the 10y-3m Treasury slope (committed
under ``market_data/macro/`` — no network needed), gated by an asset-level
3-month momentum filter. When both agree the strategy is long duration; any
disagreement flushes to cash. This is the standard "steep curve pays you to
own duration; inverted curve + falling ETF = get out of the way" playbook.

Universe (all US-traded bond ETFs — the "traditional-markets" requirement):
  - TLT   iShares 20+ year Treasury         — long-duration Treasury
  - LQD   iShares Investment-Grade Corp     — mixed duration + IG credit
  - HYG   iShares High-Yield Corp           — mostly credit spread (low duration)

The basket headline metric averages the per-asset returns (equal weight over
the common window). TLT is the cleanest term-premium play; LQD/HYG anchor the
robustness check that the signal is bond-specific (not just a duration mono-bet).

Acceptance battery
------------------
  - 5-fold expanding-window OOS (worst-fold explicit)
  - 70/30 train/test as a second cut
  - 2x cost sensitivity (does the edge survive doubled friction?)
  - Parameter stability across 3 nearby carry/mom windows
  - Regime breakdown (2020-21 / 2022 hike / 2023-25) — the 2022 test is decisive
  - Correlation matrix vs SPY and a coarse equity book
  - Cost basis: 5 bps per trade (US ETF; realistic retail)

    uv run python research/bond_carry_e2e.py
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path

import numpy as np
import pandas as pd

from quant.alpha.bond_carry import TermSlopeCarry, build_term_slope
from quant.backtest.metrics import compute_metrics
from quant.backtest.regime import regime_breakdown
from quant.core.symbols import Symbol
from quant.data.macro.store import MacroStore
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.portfolio.sleeves import correlation_matrix

START = datetime(2007, 4, 12, tzinfo=UTC)  # HYG inception + 1 day
END = datetime(2026, 6, 26, tzinfo=UTC)

# US ETF baseline transaction cost (5 bps per trade in bps of notional).
FEE_BPS = 5.0
LEDGER = Path("research/ledger")

# 2020-2021 = COVID crash + recovery; 2022 = the Fed hike bear that destroyed TLT;
# 2023-2025 = high-rate steady-state. If the strategy's pitch is
# "cheap term premium harvest", it must not blow up in 2022.
REGIMES = {
    "covid_2020_21": ("2020-01-01", "2021-12-31"),
    "hike_2022": ("2022-01-01", "2022-12-31"),
    "steady_23_25": ("2023-01-01", "2025-12-31"),
}


def _load_macro() -> pd.Series:
    """Committed UST10Y - UST3M term slope, in percent, tz-aware daily."""
    store = MacroStore()
    long_ = store.read(["UST10Y"], start=pd.Timestamp(START), end=pd.Timestamp(END))
    short_ = store.read(["UST3M"], start=pd.Timestamp(START), end=pd.Timestamp(END))
    long_s = long_.set_index("date")["value"].astype(float)
    short_s = short_.set_index("date")["value"].astype(float)
    return build_term_slope(long_s, short_s)


def _bond_prices() -> pd.DataFrame:
    """Wide (date x asset) close panel for the bond ETF basket.

    TLT lives under ``market_data/us/stock/`` (a US ETF); LQD and HYG live
    under ``market_data/macro/`` as credit-side reference prices. All three
    are total-return proxies (dividend-reinvested) coming from the same
    Yahoo/EODHD upstream, so cross-asset comparability is fine.
    """
    tlt = (
        CsvBarStore()
        .read_bars(Symbol(market="us", kind="stock", code="TLT"), "1d", start=START, end=END)
        .set_index("ts")["close"]
        .astype(float)
    )
    lqd_hyg = MacroStore().read(["LQD", "HYG"], start=pd.Timestamp(START), end=pd.Timestamp(END))
    lqd = lqd_hyg[lqd_hyg["series_id"] == "LQD"].set_index("date")["value"].astype(float)
    hyg = lqd_hyg[lqd_hyg["series_id"] == "HYG"].set_index("date")["value"].astype(float)
    df = pd.concat({"TLT": tlt, "LQD": lqd, "HYG": hyg}, axis=1).dropna(how="any").sort_index()
    return df


def _make_signal_fn(
    slope: pd.Series,
    carry_z_window: int,
    carry_z_min_periods: int,
    mom_window: int,
) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """A causal weight panel for the bond basket, driven by the same carry gate on all cols.

    Weight = 1 (equal-weight the basket, cash-normalized) when both gates agree; 0 otherwise.
    Column-wise identical structure ⇒ ``run_experiment`` scores a basket, not a single asset.
    """

    def sig(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        close = bundle["close"]
        # z-score of the slope on the bars calendar.
        carry_bars = pd.DataFrame(
            {"ts": close.index, "close": np.zeros(len(close))}
        )  # placeholder — TermSlopeCarry only reads ts
        z = TermSlopeCarry(
            slope, z_window=carry_z_window, z_min_periods=carry_z_min_periods
        ).compute(carry_bars)
        z.index = close.index
        z_prev = z.shift(1)

        mom_prev = close.pct_change(mom_window).shift(1)

        carry_ok = (z_prev > 0.0).fillna(False)
        # Per-asset momentum filter.
        mom_ok = (mom_prev > 0.0).fillna(False)
        # Combine: broadcast carry_ok (Series) across columns of mom_ok (DataFrame).
        long_ok = mom_ok.mul(carry_ok.astype(float), axis=0) > 0.0
        # Equal-weight the basket, cash-normalized: on a day where 0 assets qualify, portfolio
        # is 100% cash (not levered).
        w = long_ok.astype(float) / max(len(close.columns), 1)
        return w.fillna(0.0)

    return sig


def _fold_sharpes(returns: pd.Series, n_folds: int = 5) -> tuple[list[float], float]:
    """Per-fold OOS Sharpes and the worst fold, computed on an already-concatenated OOS series.

    The engine's five folds are contiguous windows in time; we recover them by simply cutting
    the returns series into equal-length pieces. Slight edge effects at the boundary don't
    change the picture (worst fold is the sanity check, not a hyperparameter).
    """
    rets = returns.dropna()
    if len(rets) < n_folds:
        return ([float("nan")] * n_folds, float("nan"))
    edges = np.linspace(0, len(rets), n_folds + 1, dtype=int)
    fold_sharpes = []
    for a, b in pairwise(edges):
        piece = rets.iloc[a:b]
        eq = (1 + piece).cumprod()
        m = compute_metrics(eq)
        fold_sharpes.append(m.sharpe)
    return (fold_sharpes, min(fold_sharpes))


def _train_test_70_30(returns: pd.Series) -> tuple[float, float]:
    rets = returns.dropna()
    if rets.empty:
        return (float("nan"), float("nan"))
    cut = int(len(rets) * 0.7)
    train = rets.iloc[:cut]
    test = rets.iloc[cut:]
    return (
        compute_metrics((1 + train).cumprod()).sharpe,
        compute_metrics((1 + test).cumprod()).sharpe,
    )


def _summ(returns: pd.Series) -> dict[str, float]:
    m = compute_metrics((1 + returns.dropna()).cumprod())
    return {
        "sharpe": m.sharpe,
        "sortino": m.sortino,
        "max_dd": m.max_drawdown,
        "cagr": m.cagr,
    }


def _run_config(
    slope: pd.Series,
    close: pd.DataFrame,
    *,
    carry_z_window: int,
    carry_z_min_periods: int,
    mom_window: int,
    fee_bps: float,
    exp_id: str,
) -> pd.Series:
    signal_fn = _make_signal_fn(
        slope,
        carry_z_window=carry_z_window,
        carry_z_min_periods=carry_z_min_periods,
        mom_window=mom_window,
    )
    res = run_experiment(
        signal_fn,
        {"close": close},
        family="bond_carry",
        lookback=max(carry_z_min_periods, mom_window),
        holding=21,
        n_trials=6,  # honest count of parameter configs tested in this note
        ledger_root=LEDGER,
        exp_id=exp_id,
        fee_bps=fee_bps,
    )
    return res.detail["oos_returns"]


def main() -> None:
    slope = _load_macro()
    close = _bond_prices()
    print(
        f"[data] TLT+LQD+HYG panel: {close.index.min().date()} -> {close.index.max().date()} "
        f"({len(close)} rows, {len(close.columns)} assets)"
    )
    print(
        f"[data] UST10Y - UST3M slope: {slope.index.min().date()} -> "
        f"{slope.index.max().date()} ({len(slope)} rows)"
    )

    # -- baseline config: z-window 756 (3y), mom_window 63 (~3m).
    base_params = dict(carry_z_window=756, carry_z_min_periods=252, mom_window=63)

    print("\n" + "=" * 72)
    print("[main] baseline: 3y carry z-score + 3m momentum filter, 5 bps cost")
    print("=" * 72)
    r_base = _run_config(slope, close, fee_bps=FEE_BPS, exp_id="bond_carry_base", **base_params)
    fold_sh, worst = _fold_sharpes(r_base, n_folds=5)
    tr_s, te_s = _train_test_70_30(r_base)
    s = _summ(r_base)
    print(f"  basket OOS Sharpe (5-fold concat): {s['sharpe']:+.2f}")
    print(f"  fold Sharpes: {[f'{x:+.2f}' for x in fold_sh]}   worst: {worst:+.2f}")
    print(f"  70/30 train Sharpe {tr_s:+.2f}, test Sharpe {te_s:+.2f}")
    print(f"  Sortino {s['sortino']:+.2f}  MaxDD {s['max_dd']:+.1%}  CAGR {s['cagr']:+.1%}")

    # -- 2x cost sensitivity: same signal at 10 bps.
    print("\n[cost] 2x cost (10 bps) sensitivity:")
    r_2x = _run_config(slope, close, fee_bps=FEE_BPS * 2, exp_id="bond_carry_2xcost", **base_params)
    s_2x = _summ(r_2x)
    print(
        f"  basket OOS Sharpe {s_2x['sharpe']:+.2f}   MaxDD {s_2x['max_dd']:+.1%}   "
        f"CAGR {s_2x['cagr']:+.1%}"
    )

    # -- parameter stability: 3 nearby configs.
    print("\n[stability] neighboring parameters (each also 5 bps):")
    grid = [
        dict(carry_z_window=504, carry_z_min_periods=180, mom_window=63),
        dict(carry_z_window=1000, carry_z_min_periods=320, mom_window=63),
        dict(carry_z_window=756, carry_z_min_periods=252, mom_window=42),
        dict(carry_z_window=756, carry_z_min_periods=252, mom_window=126),
    ]
    stab = []
    for i, params in enumerate(grid):
        r = _run_config(slope, close, fee_bps=FEE_BPS, exp_id=f"bond_carry_stab_{i}", **params)
        sh = _summ(r)["sharpe"]
        stab.append(sh)
        print(f"  {params}  ->  Sharpe {sh:+.2f}")
    max_stab_dev = max(abs(sh - s["sharpe"]) for sh in stab) / max(abs(s["sharpe"]), 0.01)
    print(f"  max relative deviation vs baseline: {max_stab_dev:.1%}")

    # -- regime breakdown of the baseline returns.
    print("\n[regime] per-window contribution of baseline strategy:")
    rb = regime_breakdown(r_base, REGIMES)
    print(rb.round(3).to_string())

    # -- correlation with SPY and a coarse equity book.
    print("\n[corr] baseline vs SPY and an equal-weight US book:")
    spy = (
        CsvBarStore()
        .read_bars(Symbol(market="us", kind="stock", code="SPY"), "1d", start=START, end=END)
        .set_index("ts")["close"]
        .astype(float)
        .pct_change()
    )
    us_names = sorted(p.name for p in Path("market_data/us/stock").iterdir() if p.is_dir())
    eq_book = (
        pd.DataFrame(
            {
                t: CsvBarStore()
                .read_bars(Symbol(market="us", kind="stock", code=t), "1d", start=START, end=END)
                .set_index("ts")["close"]
                for t in us_names
            }
        )
        .pct_change()
        .mean(axis=1)
    )
    tlt_bh = (
        CsvBarStore()
        .read_bars(Symbol(market="us", kind="stock", code="TLT"), "1d", start=START, end=END)
        .set_index("ts")["close"]
        .astype(float)
        .pct_change()
    )
    corr = correlation_matrix(
        {
            "bond_carry": r_base,
            "SPY": spy,
            "us_equity_ew": eq_book,
            "TLT_bh": tlt_bh,
        }
    ).round(2)
    print(corr.to_string())

    # -- vs buy-and-hold TLT: does the timing add alpha over the naive long?
    print("\n[timing_vs_beta] baseline vs buy-hold TLT (over the OOS window):")
    bh = tlt_bh.reindex(r_base.index).fillna(0.0)
    print(f"  bond_carry timed:  Sharpe {compute_metrics((1 + r_base).cumprod()).sharpe:+.2f}")
    print(f"  buy-hold TLT:      Sharpe {compute_metrics((1 + bh).cumprod()).sharpe:+.2f}")
    hike_slice = ("2022-01-01", "2022-12-31")
    bc_22 = r_base.loc[hike_slice[0] : hike_slice[1]]
    bh_22 = bh.loc[hike_slice[0] : hike_slice[1]]
    print(
        f"  2022 hike:  bond_carry {(1 + bc_22).prod() - 1:+.1%}  vs  TLT {(1 + bh_22).prod() - 1:+.1%}"
    )

    # -- verdict summary (I/II) for the note.
    print("\n" + "=" * 72)
    print("[verdict] acceptance summary")
    print("=" * 72)
    print(
        f"  headline basket OOS Sharpe (5-fold concat): {s['sharpe']:+.2f}   worst fold {worst:+.2f}"
    )
    print(f"  2x cost sensitivity:                        {s_2x['sharpe']:+.2f}")
    print(f"  parameter max relative deviation:           {max_stab_dev:.1%}")
    print("  headline is a *basket* (equal-weight TLT+LQD+HYG), not a single-asset pick.")


if __name__ == "__main__":
    main()
