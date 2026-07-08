"""YieldCurveSectorRotation: end-to-end backtest on the committed baseline.

Runs the strategy through the mandatory ``run_experiment`` chokepoint (truncation
+ deflated-Sharpe with an honest ``n_trials``) plus:

- 5-fold OOS decomposition (each fold's Sharpe reported so the worst is visible).
- 2x cost sensitivity (headline must survive doubled fees).
- Regime breakdown: 2008 GFC, COVID 2020, 2022 hikes, 2023-25.
- Parameter stability across neighbouring z-windows and rebalance cadences.
- Correlation to a naive market benchmark (equal-weight the 9 sector ETFs).
- Turnover per year (does the story reconcile with the cost sensitivity?).

Universe: 9 SPDR sector ETFs (XLB, XLE, XLF, XLI, XLK, XLY, XLP, XLU, XLV)
Signal:   5-year z-score of (UST10Y - UST3M), causal (shift 1), clipped to +/-1.
Trade:    dollar-neutral L/S — cyclicals long, defensives short when the curve
          is steep; the opposite when inverted. 100% gross when saturated.

    uv run python research/yc_sector_rotation_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.engine import VectorEngine
from quant.core.symbols import Symbol
from quant.data.macro.ingest import macro_panel
from quant.data.macro.store import MacroStore
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.macro.indicators import term_spread
from quant.strategy.yc_sector_rotation import yc_sector_signal_fn

START = datetime(2004, 1, 1, tzinfo=UTC)
LEDGER = Path("research/ledger")
BARS = CsvBarStore(root="market_data")

SECTORS = ("XLB", "XLE", "XLF", "XLI", "XLK", "XLY", "XLP", "XLU", "XLV")


def _sector_panel() -> pd.DataFrame:
    """Load committed baseline for the 9 SPDR sector ETFs."""
    cols: dict[str, pd.Series] = {}
    for t in SECTORS:
        df = BARS.read_bars(Symbol(market="us", kind="stock", code=t), "1d")
        if df.empty:
            raise RuntimeError(f"missing sector {t} in baseline — cannot run without full set")
        cols[t] = df.set_index("ts")["close"]
    close = pd.DataFrame(cols).sort_index()
    close.index = pd.DatetimeIndex(close.index)  # normalize
    close = close.loc[close.index >= pd.Timestamp(START)]
    return close


def _spread_series(index: pd.DatetimeIndex) -> pd.Series:
    """UST10Y - UST3M, aligned to sector-price calendar. Both are % yields."""
    m = macro_panel(
        ["UST10Y", "UST3M"], START, datetime.now(tz=UTC), store=MacroStore(root="market_data/macro")
    ).ffill()
    s = term_spread(m["UST10Y"], m["UST3M"])
    # align to sector index; ffill business-day gaps
    return s.reindex(index.union(s.index)).ffill().reindex(index)


def _fold_sharpe(oos: pd.Series, n_folds: int = 5) -> list[float]:
    """Split the OOS return path into ``n_folds`` equal contiguous blocks and
    report each block's annualized Sharpe. Complements the harness's own DSR
    by making the worst-fold explicit (the tightened acceptance criterion)."""
    r = oos.dropna()
    if len(r) < n_folds * 20:
        return []
    edges = np.linspace(0, len(r), n_folds + 1, dtype=int)
    out = []
    for i in range(n_folds):
        block = r.iloc[edges[i] : edges[i + 1]]
        if block.std(ddof=0) == 0 or len(block) < 5:
            out.append(float("nan"))
        else:
            out.append(float(block.mean() / block.std(ddof=0) * np.sqrt(252)))
    return out


def _annualized_turnover(weights: pd.DataFrame) -> float:
    """Half-notional turnover per year (100% = full round-trip on the book)."""
    if len(weights) < 2:
        return 0.0
    dw = weights.diff().abs().sum(axis=1)
    daily = float(dw.mean())
    return daily * 252.0 / 2.0


def _corr_to_bench(strategy_oos: pd.Series, close: pd.DataFrame) -> float:
    """Correlation of strategy OOS returns to an equal-weight sector benchmark."""
    ew_ret = close.pct_change().mean(axis=1)
    both = pd.concat([strategy_oos, ew_ret], axis=1, join="inner").dropna()
    both.columns = ["strat", "bench"]
    return float(both.corr().iloc[0, 1])


def _regime_row(oos: pd.Series, label: str, window: tuple[str, str]) -> dict[str, float]:
    """Sharpe / total return / MaxDD for a named window."""
    lo, hi = pd.Timestamp(window[0], tz="UTC"), pd.Timestamp(window[1], tz="UTC")
    sub = oos.loc[lo:hi].dropna()
    if len(sub) < 20:
        return {"label": label, "sharpe": float("nan"), "ret": float("nan"), "dd": float("nan")}
    eq = (1.0 + sub).cumprod()
    dd = (eq / eq.cummax() - 1.0).min()
    sharpe = float(sub.mean() / sub.std(ddof=0) * np.sqrt(252)) if sub.std(ddof=0) > 0 else 0.0
    return {"label": label, "sharpe": sharpe, "ret": float(eq.iloc[-1] - 1), "dd": float(dd)}


def _summary(name: str, res, oos: pd.Series, weights: pd.DataFrame, close: pd.DataFrame) -> None:
    print(f"\n===== {name} =====")
    print(f"  verdict          {res.verdict}")
    print(f"  full-sample Sharpe {res.sharpe:+.2f}")
    print(f"  MaxDD              {res.detail['max_dd']:+.1%}")
    print(f"  ann. turnover      {_annualized_turnover(weights):.2f}x/yr")
    print(f"  corr(EW sectors)   {_corr_to_bench(oos, close):+.2f}")
    print("  --- 5-fold OOS Sharpe (worst first) ---")
    folds = _fold_sharpe(oos, n_folds=5)
    if folds:
        print("  folds " + " ".join(f"{s:+.2f}" for s in folds))
        print(f"  worst-fold   {min(folds):+.2f}")
        print(f"  mean-of-folds {np.mean(folds):+.2f}")
    for g in res.gates:
        print(f"  gate {g.name:32} {g.severity.value}")


def main() -> None:
    close = _sector_panel()
    print(f"Sector panel: {close.shape} {close.index[0].date()} -> {close.index[-1].date()}")
    ts = _spread_series(close.index)
    print(
        f"Term spread (UST10Y - UST3M): "
        f"{ts.dropna().index[0].date()} -> {ts.dropna().index[-1].date()}\n"
    )

    bundle: dict[str, pd.DataFrame] = {"close": close}
    n_trials = 6  # 1 headline + 5 sensitivities is our honest search budget

    # =========== headline: 5y z, monthly rebalance, 1x cost ===========
    engine = VectorEngine()
    fn = yc_sector_signal_fn(ts, z_window=1260, rebalance_days=21)
    res_main = run_experiment(
        fn,
        bundle,
        family="yc_sector_rotation",
        lookback=1260,
        holding=21,
        n_trials=n_trials,
        ledger_root=LEDGER,
        fee_bps=5.0,  # US equity default
        exp_id="e2e_ycsr_main",
        engine=engine,
    )
    oos_main = res_main.detail["oos_returns"]
    weights_main = engine.oos_returns(fn, bundle, n_folds=5, embargo=1260, fee=0.0005)[1]
    _summary("headline (z=1260, rebal=21, fee=5bps)", res_main, oos_main, weights_main, close)

    # =========== regime breakdown vs equal-weight sector benchmark ===========
    ew_ret = close.pct_change().mean(axis=1).reindex(oos_main.index).fillna(0.0)
    windows = [
        ("gfc_2008", ("2008-01-01", "2009-06-30")),
        ("covid_2020", ("2020-02-01", "2020-06-30")),
        ("recovery_20_21", ("2020-07-01", "2021-12-31")),
        ("hike_2022", ("2022-01-01", "2022-12-31")),
        ("post_hike_23_25", ("2023-01-01", "2025-12-31")),
    ]
    print("\n--- Regime decomposition (headline strategy vs equal-weight sectors) ---")
    for label, w in windows:
        s = _regime_row(oos_main, label, w)
        b = _regime_row(ew_ret, label, w)
        print(
            f"  {label:18} strat Sharpe {s['sharpe']:+.2f} ret {s['ret']:+7.1%} DD {s['dd']:+6.1%}"
            f"  |  EW-sect ret {b['ret']:+7.1%}"
        )

    # =========== 2x cost sensitivity ===========
    print("\n--- Cost sensitivity ---")
    for fee in (0.0, 5.0, 10.0, 20.0):
        res = run_experiment(
            fn,
            bundle,
            family="yc_sector_rotation",
            lookback=1260,
            holding=21,
            n_trials=n_trials,
            ledger_root=LEDGER,
            fee_bps=fee,
            exp_id=f"e2e_ycsr_fee{int(fee)}",
        )
        oos = res.detail["oos_returns"]
        folds = _fold_sharpe(oos, n_folds=5)
        worst = min(folds) if folds else float("nan")
        print(
            f"  fee {fee:5.1f}bps  Sharpe {res.sharpe:+.2f}  MaxDD {res.detail['max_dd']:+.1%}"
            f"  worst-fold {worst:+.2f}  verdict {res.verdict}"
        )

    # =========== parameter stability (neighbouring params) ===========
    print("\n--- Parameter stability (fee=5bps) ---")
    stable_pairs = [
        (1000, 21),
        (1260, 21),  # headline
        (1500, 21),
        (1260, 10),
        (1260, 42),
    ]
    for zw, rb in stable_pairs:
        fn_p = yc_sector_signal_fn(ts, z_window=zw, rebalance_days=rb)
        res = run_experiment(
            fn_p,
            bundle,
            family="yc_sector_rotation",
            lookback=zw,
            holding=rb,
            n_trials=n_trials,
            ledger_root=LEDGER,
            fee_bps=5.0,
            exp_id=f"e2e_ycsr_z{zw}_r{rb}",
        )
        folds = _fold_sharpe(res.detail["oos_returns"], n_folds=5)
        worst = min(folds) if folds else float("nan")
        print(
            f"  z={zw:4d}  rebal={rb:3d}  Sharpe {res.sharpe:+.2f}  worst-fold {worst:+.2f}"
            f"  verdict {res.verdict}"
        )

    # =========== correlation to existing simple books ===========
    print("\n--- Correlation to plausible existing books ---")
    spy = BARS.read_bars(Symbol(market="us", kind="stock", code="SPY"), "1d")
    spy_ret = spy.set_index("ts")["close"].pct_change().reindex(oos_main.index)
    tlt = BARS.read_bars(Symbol(market="us", kind="stock", code="TLT"), "1d")
    tlt_ret = tlt.set_index("ts")["close"].pct_change().reindex(oos_main.index)
    ew_ret_all = ew_ret
    for label, r in (("SPY", spy_ret), ("TLT", tlt_ret), ("EW-sectors", ew_ret_all)):
        both = pd.concat([oos_main, r], axis=1, join="inner").dropna()
        rho = float(both.corr().iloc[0, 1])
        print(f"  corr(strategy, {label}) = {rho:+.2f}")

    print(
        "\n(Acceptance summary lives in research/yc_sector_rotation.md — headline "
        "Sharpe must be >= 1.0 with worst-fold >= 0 for (I.1), or >= 0.5 with corr "
        "< 0.4 to existing books for (I.2). 2x cost must not kill the edge.)"
    )


if __name__ == "__main__":
    main()
