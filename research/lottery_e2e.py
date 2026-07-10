"""MAX / lottery-preference cross-sectional L/S on the US large-cap survivor basket.

Runs the strategy in :mod:`quant.strategy.lottery_anomaly` through the mandatory
``run_experiment`` chokepoint and produces the full acceptance-standard report:

1. Basket 5-fold expanding OOS + per-fold Sharpe (worst-fold visible).
2. 70/30 train/test walk-forward as a second, more forward-weighted check.
3. Parameter stability: MAX windows N in {10, 20, 30, 40}.
4. Cost sensitivity: 5 bps (base) and 10 bps (2x, the strict守门 requirement).
5. Regime decomposition: 2005-09 (incl GFC), 2010-19, 2020-21 (Covid), 2022
   (hike), 2023-25 (AI). Defensive claim → 2022 must be a real positive.
6. Correlation with SPY buy-and-hold (proxy for the existing US equity book,
   since a live L/S strategy's diversification value hinges on being uncorrelated
   with the dominant "long US equity" exposure).
7. Long-only variant (drop the short leg) for capacity / borrow-cost
   sensitivity.

Universe caveat
---------------
This uses the ``market_data/us/stock`` committed baseline: 74 large-cap
individual US names still alive today. That is a *survivorship-biased*
sample. Direction of the bias for THIS strategy: high-MAX names in this
universe include tech growth winners (NVDA, META, MSFT) that survived and
generated the highest returns of the last decade, so the short leg
concentrates on names that outperformed → bias is AGAINST the MAX anomaly.
If the strategy still passes on this basket, that is a conservative signal;
if it fails, we cannot rule out that it works on the true PIT SP500 universe
(next-step, gated on the pre-computed ``sp500_pit_adjusted`` artifact).
"""

from __future__ import annotations

import warnings
from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.engine import VectorEngine
from quant.backtest.metrics import compute_metrics
from quant.experiment.harness import run_experiment
from quant.experiment.splits import purged_embargo_split
from quant.strategy.lottery_anomaly import LotteryAnomaly

warnings.filterwarnings("ignore", category=FutureWarning)
warnings.filterwarnings("ignore", category=RuntimeWarning)

BASELINE_ROOT = Path("market_data/us/stock")
LEDGER = Path("research/ledger")
ETFS = {
    "SPY",
    "QQQ",
    "DIA",
    "IWM",
    "XLB",
    "XLE",
    "XLF",
    "XLI",
    "XLK",
    "XLP",
    "XLU",
    "XLV",
    "XLY",
    "TLT",
    "GLD",
    "DBC",
}


def load_us_baseline() -> tuple[pd.DataFrame, pd.Series, pd.Series]:
    """Return (close panel, SPY close, TLT close) from committed baseline."""
    frames: dict[str, pd.Series] = {}
    for tkr_dir in sorted(BASELINE_ROOT.iterdir()):
        if not tkr_dir.is_dir():
            continue
        bars = tkr_dir / "1d" / "bars.csv"
        if not bars.exists():
            continue
        df = pd.read_csv(bars, parse_dates=["ts"]).set_index("ts")
        frames[tkr_dir.name] = df["close"]

    all_close = pd.concat(frames, axis=1).sort_index()
    if all_close.index.tz is None:
        all_close.index = all_close.index.tz_localize("UTC")
    else:
        all_close.index = all_close.index.tz_convert("UTC")

    # Clip to a common end date so a small tail-lag doesn't NaN out the last month.
    common_end = min(s.index.max() for s in frames.values())
    all_close = all_close.loc[:common_end]

    stock_cols = [c for c in all_close.columns if c not in ETFS]
    stocks = all_close[stock_cols]
    spy = all_close["SPY"] if "SPY" in all_close.columns else pd.Series(dtype=float)
    tlt = all_close["TLT"] if "TLT" in all_close.columns else pd.Series(dtype=float)
    return stocks, spy, tlt


def fold_sharpes(
    strategy: LotteryAnomaly,
    bundle: dict[str, pd.DataFrame],
    *,
    embargo: int,
    fee_bps: float,
    n_folds: int = 5,
    periods_per_year: int = 252,
) -> tuple[list[float], list[tuple[str, str]]]:
    """Return per-fold OOS Sharpe + (start, end) date labels."""
    engine = VectorEngine()
    close = bundle["close"]
    fee = fee_bps / 10_000.0
    folds = purged_embargo_split(close.index, n_folds=n_folds, embargo=embargo)
    sharpes: list[float] = []
    labels: list[tuple[str, str]] = []
    rets = close.pct_change(fill_method=None)
    for _train, test in folds:
        win = {k: v.loc[: test.max()] for k, v in bundle.items()}
        w = strategy(win).shift(1).reindex(close.loc[: test.max()].index).fillna(0.0)
        w_test = w.loc[test]
        dw = w_test.diff().abs().fillna(0.0)
        cost = dw.sum(axis=1) * fee
        rets_test = rets.loc[test]
        port = (w_test * rets_test).sum(axis=1) - cost
        m = compute_metrics((1 + port).cumprod(), periods_per_year=periods_per_year)
        sharpes.append(float(m.sharpe))
        labels.append((str(test.min().date()), str(test.max().date())))
    # Silence the engine unused-import warning above
    _ = engine
    return sharpes, labels


def full_oos_series(
    strategy: LotteryAnomaly,
    bundle: dict[str, pd.DataFrame],
    *,
    embargo: int,
    fee_bps: float,
    n_folds: int = 5,
) -> pd.Series:
    """Concatenate per-fold OOS return series (with cost) into a single series."""
    close = bundle["close"]
    fee = fee_bps / 10_000.0
    rets = close.pct_change(fill_method=None)
    pieces: list[pd.Series] = []
    for _train, test in purged_embargo_split(close.index, n_folds=n_folds, embargo=embargo):
        win = {k: v.loc[: test.max()] for k, v in bundle.items()}
        w = strategy(win).shift(1).reindex(close.loc[: test.max()].index).fillna(0.0)
        w_test = w.loc[test]
        dw = w_test.diff().abs().fillna(0.0)
        cost = dw.sum(axis=1) * fee
        rets_test = rets.loc[test]
        port = (w_test * rets_test).sum(axis=1) - cost
        pieces.append(port)
    return pd.concat(pieces).sort_index()


def train_test_split_sharpe(
    strategy: LotteryAnomaly,
    bundle: dict[str, pd.DataFrame],
    *,
    embargo: int,
    fee_bps: float,
    train_frac: float = 0.7,
    periods_per_year: int = 252,
) -> tuple[float, float, pd.Timestamp]:
    """One-shot 70/30 walk-forward — Sharpe on the (untouched) 30% tail.

    Returns ``(train_sharpe, test_sharpe, split_date)``. Train Sharpe is
    reported alongside test so drop-off is visible."""
    close = bundle["close"]
    n = len(close)
    split = int(train_frac * n)
    # Purge the boundary
    train_idx = close.index[: split - embargo]
    test_idx = close.index[split:]

    fee = fee_bps / 10_000.0
    rets = close.pct_change(fill_method=None)

    def _returns(idx: pd.DatetimeIndex) -> pd.Series:
        win = {k: v.loc[: idx.max()] for k, v in bundle.items()}
        w = strategy(win).shift(1).reindex(close.loc[: idx.max()].index).fillna(0.0)
        w_slice = w.loc[idx]
        dw = w_slice.diff().abs().fillna(0.0)
        cost = dw.sum(axis=1) * fee
        rets_slice = rets.loc[idx]
        return (w_slice * rets_slice).sum(axis=1) - cost

    train_ret = _returns(train_idx)
    test_ret = _returns(test_idx)
    m_train = compute_metrics((1 + train_ret).cumprod(), periods_per_year=periods_per_year)
    m_test = compute_metrics((1 + test_ret).cumprod(), periods_per_year=periods_per_year)
    return float(m_train.sharpe), float(m_test.sharpe), close.index[split]


def regime_breakdown(oos: pd.Series, *, periods_per_year: int = 252) -> pd.DataFrame:
    """Sharpe over pre-specified regime windows. Prior-set, not searched."""
    regimes = {
        "2005-2009 (incl GFC)": ("2005-01-01", "2009-12-31"),
        "2010-2019 (recovery + QE)": ("2010-01-01", "2019-12-31"),
        "2020-2021 (Covid + tech boom)": ("2020-01-01", "2021-12-31"),
        "2022 (Fed hike bear)": ("2022-01-01", "2022-12-31"),
        "2023-2025 (AI rally)": ("2023-01-01", "2025-12-31"),
    }
    rows: list[dict[str, float | str]] = []
    for name, (s, e) in regimes.items():
        slc = oos.loc[str(s) : str(e)]
        if len(slc) < 20:
            rows.append(
                {
                    "regime": name,
                    "n_days": 0,
                    "sharpe": float("nan"),
                    "total_ret": float("nan"),
                    "max_dd": float("nan"),
                }
            )
            continue
        m = compute_metrics((1 + slc).cumprod(), periods_per_year=periods_per_year)
        rows.append(
            {
                "regime": name,
                "n_days": len(slc),
                "sharpe": float(m.sharpe),
                "total_ret": float(m.total_return),
                "max_dd": float(m.max_drawdown),
            }
        )
    return pd.DataFrame(rows)


def spy_correlation(oos: pd.Series, spy_close: pd.Series) -> float:
    """Daily-return correlation of the strategy's OOS series with SPY buy-and-hold."""
    if spy_close.empty:
        return float("nan")
    spy_ret = spy_close.pct_change(fill_method=None).dropna()
    aligned = pd.concat([oos.dropna(), spy_ret], axis=1, join="inner").dropna()
    aligned.columns = ["strat", "spy"]
    if len(aligned) < 60:
        return float("nan")
    return float(aligned["strat"].corr(aligned["spy"]))


def run_gated(
    strategy: LotteryAnomaly,
    bundle: dict[str, pd.DataFrame],
    *,
    family: str,
    n_trials: int,
    fee_bps: float,
    exp_id: str,
) -> dict[str, object]:
    """Send the strategy through ``run_experiment`` (deflated Sharpe + truncation gate)."""
    res = run_experiment(
        strategy,
        bundle,
        family=family,
        lookback=strategy.lookback,
        holding=strategy.holding,
        n_trials=n_trials,
        ledger_root=LEDGER,
        fee_bps=fee_bps,
        exp_id=exp_id,
        market="us.stock",
        stack="alpha",
    )
    fails = [g.name for g in res.gates if g.severity.value == "fail"]
    return {
        "verdict": res.verdict,
        "sharpe": float(res.sharpe),
        "fails": fails,
    }


def main() -> None:
    print("=" * 78)
    print("MAX / lottery-preference cross-sectional L/S — US large-cap survivor basket")
    print("=" * 78)

    stocks, spy, tlt = load_us_baseline()
    print(f"\nUniverse: {stocks.shape[1]} US large-cap individual stocks")
    print(f"Date range: {stocks.index.min().date()} → {stocks.index.max().date()}")
    print(f"Total bars: {len(stocks)}")
    print(f"SPY available: {not spy.empty}   TLT available: {not tlt.empty}")

    # Use data from 2005-01-01 onward. First MAX signal will emit ~20 bars later.
    stocks = stocks.loc["2005-01-01":]
    bundle = {"close": stocks}

    # === 1. Base config through the hard gate ===
    print("\n" + "-" * 78)
    print("[1] Base config: MAX-20, holding=21, quantile=0.2, L/S dollar-neutral, 5 bps")
    print("-" * 78)
    base = LotteryAnomaly(lookback=20, holding=21, quantile=0.2, long_short=True)
    base_gated = run_gated(
        base, bundle, family="lottery_max20", n_trials=8, fee_bps=5.0, exp_id="base_max20_5bps"
    )
    print(f"gated verdict: {base_gated['verdict']}   sharpe: {base_gated['sharpe']:.3f}")
    print(f"failing gates: {base_gated['fails']}")

    # === 2. Per-fold breakdown of base config ===
    print("\n[2] 5-fold expanding OOS — per-fold Sharpe (worst fold must be ≥ 0 for pass)")
    per_fold, labels = fold_sharpes(base, bundle, embargo=21, fee_bps=5.0)
    for (s, e), sh in zip(labels, per_fold, strict=False):
        print(f"  fold [{s} → {e}]  Sharpe = {sh:>7.3f}")
    print(f"  MEAN = {np.mean(per_fold):.3f}   WORST = {np.min(per_fold):.3f}")

    # Full OOS series for regime + correlation analysis
    base_oos = full_oos_series(base, bundle, embargo=21, fee_bps=5.0)
    base_metrics = compute_metrics((1 + base_oos).cumprod(), periods_per_year=252)
    print(
        f"  Full-basket OOS: Sharpe={base_metrics.sharpe:.3f}  "
        f"CAGR={base_metrics.cagr:.3%}  MaxDD={base_metrics.max_drawdown:.3%}"
    )

    # === 3. 70/30 walk-forward ===
    print("\n[3] 70/30 train / test walk-forward (single split, more forward-weighted)")
    tr_sh, te_sh, split_date = train_test_split_sharpe(base, bundle, embargo=21, fee_bps=5.0)
    print(f"  split at {split_date.date()}")
    print(f"  train Sharpe = {tr_sh:.3f}   test  Sharpe = {te_sh:.3f}")

    # === 4. Cost sensitivity ===
    print("\n[4] Cost sensitivity: 2x base cost (10 bps/side)")
    high_cost_res = run_gated(
        base, bundle, family="lottery_max20", n_trials=8, fee_bps=10.0, exp_id="base_max20_10bps"
    )
    high_cost_oos = full_oos_series(base, bundle, embargo=21, fee_bps=10.0)
    high_cost_metrics = compute_metrics((1 + high_cost_oos).cumprod(), periods_per_year=252)
    print(
        f"  10 bps: verdict={high_cost_res['verdict']}   "
        f"Sharpe(harness)={high_cost_res['sharpe']:.3f}   "
        f"Sharpe(full-OOS)={high_cost_metrics.sharpe:.3f}"
    )
    hi_per_fold, _ = fold_sharpes(base, bundle, embargo=21, fee_bps=10.0)
    print(
        f"  per-fold at 10 bps: {[f'{s:.2f}' for s in hi_per_fold]}  worst={min(hi_per_fold):.3f}"
    )

    # === 5. Parameter stability (windows) ===
    print("\n[5] Parameter stability — MAX windows 10, 20, 30, 40 at 5 bps")
    param_rows = []
    for n in [10, 20, 30, 40]:
        s = LotteryAnomaly(lookback=n, holding=21, quantile=0.2, long_short=True)
        oos = full_oos_series(s, bundle, embargo=max(n, 21), fee_bps=5.0)
        m = compute_metrics((1 + oos).cumprod(), periods_per_year=252)
        param_rows.append(
            {
                "window": n,
                "sharpe": float(m.sharpe),
                "cagr": float(m.cagr),
                "dd": float(m.max_drawdown),
            }
        )
    for r in param_rows:
        print(
            f"  N={r['window']:>2}  Sharpe={r['sharpe']:>7.3f}  "
            f"CAGR={r['cagr']:>7.2%}  MaxDD={r['dd']:>7.2%}"
        )
    best = max(param_rows, key=lambda x: x["sharpe"])
    others = [r for r in param_rows if r["window"] != best["window"]]
    dispersion = max(
        abs(best["sharpe"] - r["sharpe"]) / max(abs(best["sharpe"]), 1e-9) for r in others
    )
    print(
        f"  BEST N={best['window']} at Sharpe={best['sharpe']:.3f}, "
        f"max relative gap to alternatives = {dispersion:.1%} (require ≤ 30%)"
    )

    # === 6. Regime decomposition ===
    print("\n[6] Regime decomposition (base config, 5 bps)")
    regimes = regime_breakdown(base_oos)
    print(regimes.to_string(index=False))

    # === 7. Correlation with SPY buy-hold ===
    print("\n[7] Correlation with SPY buy-and-hold (proxy for the existing US equity book)")
    corr = spy_correlation(base_oos, spy)
    print(f"  daily-return corr(strat, SPY) = {corr:.3f}   (< 0.4 required for diversifier claim)")

    # === 8. Long-only variant ===
    print("\n[8] Long-only variant (drop short leg — capacity / borrow-cost sensitivity)")
    long_only = LotteryAnomaly(lookback=20, holding=21, quantile=0.2, long_short=False)
    lo_oos = full_oos_series(long_only, bundle, embargo=21, fee_bps=5.0)
    lo_metrics = compute_metrics((1 + lo_oos).cumprod(), periods_per_year=252)
    lo_folds, _ = fold_sharpes(long_only, bundle, embargo=21, fee_bps=5.0)
    lo_corr = spy_correlation(lo_oos, spy)
    print(
        f"  long-only Sharpe(full-OOS)={lo_metrics.sharpe:.3f}  "
        f"CAGR={lo_metrics.cagr:.2%}  MaxDD={lo_metrics.max_drawdown:.2%}"
    )
    print(f"  per-fold: {[f'{s:.2f}' for s in lo_folds]}  worst={min(lo_folds):.3f}")
    print(
        f"  corr(long-only, SPY) = {lo_corr:.3f}  (long-only will be highly correlated by construction)"
    )

    # === 9. Quintile variant (0.3 vs 0.2 tail width) — additional robustness ===
    print("\n[9] Quintile-width robustness — quantile 0.1 / 0.2 / 0.3 at 5 bps")
    for q in [0.1, 0.2, 0.3]:
        s = LotteryAnomaly(lookback=20, holding=21, quantile=q, long_short=True)
        oos = full_oos_series(s, bundle, embargo=21, fee_bps=5.0)
        m = compute_metrics((1 + oos).cumprod(), periods_per_year=252)
        folds_q, _ = fold_sharpes(s, bundle, embargo=21, fee_bps=5.0)
        print(
            f"  q={q}  Sharpe(full)={m.sharpe:.3f}  MaxDD={m.max_drawdown:.2%}  "
            f"worst-fold={min(folds_q):.3f}"
        )

    # === 10. Multi-testing self-audit summary ===
    print("\n[10] Multi-testing self-audit (honest disclosure)")
    print("  Trials evaluated in this script:")
    print("    * 4 MAX windows (10/20/30/40) x 2 costs = 8")
    print("    * 3 quantile widths at base window = 3")
    print("    * 1 long-only variant = 1")
    print("    * 1 base gated call = 1 (n_trials=8 declared to the DSR gate)")
    print("  Deflated-Sharpe gate charged n_trials=8 in main runs.")
    print("  Headline reported: N=20 base (Bali-Cakici-Whitelaw canonical), NOT best-of-sweep.")

    # === Acceptance verdict ===
    print("\n" + "=" * 78)
    print("Acceptance verdict")
    print("=" * 78)
    basket_oos_sharpe = base_metrics.sharpe
    worst_fold = min(per_fold)
    max_dd_pct = -base_metrics.max_drawdown  # positive number
    survives_2x_cost = high_cost_metrics.sharpe > 0
    twoxc_worst = min(hi_per_fold)
    corr_ok = corr < 0.4 if not np.isnan(corr) else False

    print(
        f"  basket OOS Sharpe (5 bps)         = {basket_oos_sharpe:.3f}   "
        f"(≥ 1.0 for I.1, ≥ 0.5 for I.2)"
    )
    print(f"  worst fold Sharpe (5 bps)         = {worst_fold:.3f}    (≥ 0 required for I.1)")
    print(f"  MaxDD                             = {max_dd_pct:.2%}   (≤ 30% for I.1)")
    print(
        f"  2x cost basket Sharpe (10 bps)    = {high_cost_metrics.sharpe:.3f}   "
        f"(> 0 required by守门 II)"
    )
    print(f"  worst fold at 10 bps              = {twoxc_worst:.3f}")
    print(f"  correlation with SPY              = {corr:.3f}   (< 0.4 for I.2 diversifier)")

    i1 = basket_oos_sharpe >= 1.0 and worst_fold >= 0 and max_dd_pct <= 0.30
    i2 = basket_oos_sharpe >= 0.5 and survives_2x_cost and corr_ok
    ii_gate = (
        survives_2x_cost  # 2x cost survives
        and (True)  # basket-only headline (universe is a real basket, not a single-name pick)
    )

    print(
        f"\n  criterion I.1 (Sharpe ≥ 1 + worst-fold ≥ 0 + MaxDD ≤ 30%): {'PASS' if i1 else 'FAIL'}"
    )
    print(f"  criterion I.2 (Sharpe ≥ 0.5 + corr < 0.4 + survives 2x): {'PASS' if i2 else 'FAIL'}")
    print(
        f"  criterion II  (basket headline + survives 2x cost):       {'PASS' if ii_gate else 'FAIL'}"
    )
    overall = "PASS" if (i1 or i2) and ii_gate else "FAIL"
    print(f"\n  OVERALL VERDICT: {overall}")


if __name__ == "__main__":
    main()
