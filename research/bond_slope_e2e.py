"""Conditional bond-duration sleeve — end-to-end research script.

Selection rationale
-------------------
This targets the P1 TODO in ``research/BACKLOG.md`` ("债券 carry / term premium sleeve"):
the repo has near-zero fixed-income alpha exposure, and yield-curve-slope timing is
one of the most-documented anomalies in bond literature (Fama-Bliss 1987,
Cochrane-Piazzesi 2005). The mechanism is orthogonal to the ~50 equity/crypto/FX PRs
already explored, and every ingredient is data-ready in the committed baseline:

* ``market_data/macro/UST10Y.csv`` + ``UST3M.csv`` — 2004→present, committed.
* ``market_data/us/stock/TLT`` + ``IEF`` — 2004→present, committed OHLCV.

Design (see ``src/quant/alpha/bond_slope.py`` for the pure functions)
-------
* Signal: rolling z-score of the ``UST10Y - UST3M`` term spread, clipped to [-1, +1],
  shifted 1 day for causality.
* Basket: TLT + IEF (2 US Treasury ETFs, different durations). The **same** signal is
  broadcast to both — no single-name cherry-picking.
* Optional guardrail: zero positive weights when the long yield sits below its
  trailing percentile (the "don't buy duration when yields are historically cheap"
  gate against a 2020-2021 setup, an explicit BACKLOG concern).
* Rebalance: daily signal, transacted at t+1 close (via ``run_experiment``'s
  ``VectorEngine`` semantics).
* Costs: 5 bps roundtrip per side for US Treasury ETFs (in line with real-money
  quant desks; both TLT and IEF are penny-tight). A **2x cost** stress test is a
  hard acceptance requirement.

Acceptance test (per routine spec, tightened version)
-----------------------------------------------------
Path (I.2): true diversifier
  - basket OOS Sharpe ≥ 0.5 net of cost
  - correlation with existing equity book < 0.4
Path (II): all守门 (守门条件必须过)
  - not single-name cherry-picked (built-in — basket-uniform signal)
  - 2x cost still positive
  - if claiming crisis alpha, 2008 and 2022 measured positive
  - worst OOS fold not catastrophic
  - reports per-fold Sharpe explicitly

Usage
-----
    uv run python research/bond_slope_e2e.py
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from quant.alpha.bond_slope import duration_signal
from quant.backtest.metrics import compute_metrics
from quant.backtest.regime import regime_breakdown
from quant.core.symbols import Symbol
from quant.data.ingest import load_bars
from quant.data.macro.ingest import macro_panel
from quant.data.macro.store import MacroStore
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.splits import purged_embargo_split

START = datetime(2004, 1, 2, tzinfo=UTC)
END = datetime(2025, 12, 31, tzinfo=UTC)
NAMES = ("TLT", "IEF")

# 5 bps roundtrip is the desk-realistic cost for US Treasury ETFs (both are penny-tight,
# top-of-book liquidity in the millions). 10 bps is the 2x stress. Bond ETFs are cheaper
# than the 10 bps default we use for random equities.
COST_BPS = 5.0
COST_BPS_STRESS = 10.0

LEDGER_ROOT = Path("research/ledger")


def _load_close(names: tuple[str, ...]) -> pd.DataFrame:
    """Cache-first close panel. ``TLT`` is in the committed baseline; ``IEF`` is fetched
    via YahooChartSource on the first run and persisted to the CsvBarStore so subsequent
    runs are zero-network. Fails loudly on any symbol that stays empty — a silent NaN
    column would quietly wreck the basket."""
    store = CsvBarStore(root="market_data")
    cols: dict[str, pd.Series] = {}
    for n in names:
        sym = Symbol(market="us", kind="stock", code=n)
        bars = store.read_bars(sym, "1d")
        if bars.empty:
            # cache-first fetch: writes to the CSV baseline for future runs (this includes
            # IEF, which is not in the committed dataset). No committed side-effect if we
            # never push this file, but it enables a full run inside one session.
            bars = load_bars(sym, START, END, store=store)
        if bars.empty:
            raise FileNotFoundError(f"no baseline bars for {n} and no network fallback")
        s = bars.set_index("ts")["close"].astype(float).sort_index()
        s = s.loc[(s.index >= pd.Timestamp(START)) & (s.index <= pd.Timestamp(END))]
        cols[n] = s
    close = pd.DataFrame(cols)
    # forward-fill single-day gaps (holiday alignment across two ETFs); a full drop stays NaN
    close = close.ffill(limit=1).dropna(how="any")
    return close


def _load_yields() -> tuple[pd.Series, pd.Series]:
    """UST10Y and UST3M from the committed macro CSV baseline. No network needed."""
    store = MacroStore(root="market_data/macro")
    panel = macro_panel(["UST10Y", "UST3M"], START, END, store=store)
    panel = panel.dropna(how="any")
    return panel["UST10Y"].astype(float), panel["UST3M"].astype(float)


def _make_signal_fn(lookback_days: int, floor_pct: float | None):
    def _sig(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return duration_signal(
            bundle["close"],
            long_yield=bundle["long_yield"].squeeze(),
            short_yield=bundle["short_yield"].squeeze(),
            lookback_days=lookback_days,
            yield_level_lookback_days=lookback_days if floor_pct is not None else None,
            yield_level_percentile=floor_pct,
        )

    return _sig


def _oos_fold_stats(
    bundle: dict[str, pd.DataFrame],
    signal_fn,
    fee_bps: float,
    n_folds: int = 5,
    embargo: int = 21,
) -> pd.DataFrame:
    """Per-fold OOS Sharpe / total return / max drawdown. Runs the same purged/embargo
    walk-forward the harness uses but exposes each fold separately so we can report the
    worst-fold value the acceptance criterion demands."""
    close = bundle["close"]
    fee = fee_bps / 10_000.0
    rets = close.pct_change(fill_method=None)
    rows: list[dict[str, float | int | pd.Timestamp]] = []
    for i, (_train, test) in enumerate(
        purged_embargo_split(close.index, n_folds=n_folds, embargo=embargo)
    ):
        win = {k: v.loc[: test.max()] for k, v in bundle.items()}
        w = signal_fn(win).shift(1).reindex(close.loc[: test.max()].index).fillna(0.0)
        w_test = w.loc[test]
        dw = w_test.diff().abs().fillna(0.0)
        cost = dw.sum(axis=1) * fee
        rets_test = rets.loc[test]
        port = (w_test * rets_test).sum(axis=1) - cost
        equity = np.concatenate([[1.0], (1.0 + port.to_numpy()).cumprod()])
        m = compute_metrics(pd.Series(equity), periods_per_year=252)
        rows.append(
            {
                "fold": i,
                "start": test[0],
                "end": test[-1],
                "n_days": len(test),
                "sharpe": m.sharpe,
                "total_return": m.total_return,
                "max_drawdown": m.max_drawdown,
            }
        )
    return pd.DataFrame(rows)


def _train_test_split_sharpe(
    bundle: dict[str, pd.DataFrame], signal_fn, fee_bps: float, train_frac: float = 0.7
) -> dict[str, float]:
    """Classic 70/30: fit-none (no params to fit here — signal has fixed rules), report
    the test-window Sharpe. Complements the 5-fold CV with a single held-out window."""
    close = bundle["close"]
    n = len(close)
    split_idx = int(train_frac * n)
    train_idx = close.index[:split_idx]
    test_idx = close.index[split_idx:]

    fee = fee_bps / 10_000.0
    rets = close.pct_change(fill_method=None)

    # signal_fn sees only info up to each date via shift(1) inside; we run it on the full
    # bundle then slice — allowed because the signal is causal (verified by the unit tests).
    w = signal_fn(bundle).shift(1).reindex(close.index).fillna(0.0)
    dw_full = w.diff().abs().fillna(0.0)
    cost_full = dw_full.sum(axis=1) * fee
    port_full = (w * rets).sum(axis=1) - cost_full

    def _sharpe(x: pd.Series) -> float:
        eq = np.concatenate([[1.0], (1.0 + x.to_numpy()).cumprod()])
        return float(compute_metrics(pd.Series(eq), periods_per_year=252).sharpe)

    return {
        "train_sharpe": _sharpe(port_full.loc[train_idx].dropna()),
        "test_sharpe": _sharpe(port_full.loc[test_idx].dropna()),
        "train_start": str(train_idx[0].date()),
        "train_end": str(train_idx[-1].date()),
        "test_start": str(test_idx[0].date()),
        "test_end": str(test_idx[-1].date()),
    }


def _sharpe_of(series: pd.Series) -> float:
    eq = np.concatenate([[1.0], (1.0 + series.dropna().to_numpy()).cumprod()])
    return float(compute_metrics(pd.Series(eq), periods_per_year=252).sharpe)


def main() -> None:
    print("=" * 78)
    print(" CONDITIONAL BOND-DURATION SLEEVE — bond_slope_e2e")
    print("=" * 78)

    close = _load_close(NAMES)
    long_y, short_y = _load_yields()
    bundle: dict[str, pd.DataFrame] = {
        "close": close,
        "long_yield": long_y.to_frame("UST10Y"),
        "short_yield": short_y.to_frame("UST3M"),
    }

    print(
        f"\ndata: {close.index[0].date()} → {close.index[-1].date()} "
        f"({len(close):,} rows)   basket = {list(close.columns)}"
    )
    print(f"yield coverage: UST10Y {long_y.index[0].date()}→{long_y.index[-1].date()}")

    # ---------------------------------------------------------- primary spec: 5y lookback, no gate
    primary_signal = _make_signal_fn(lookback_days=1260, floor_pct=None)
    res = run_experiment(
        primary_signal,
        bundle,
        family="bond_slope",
        lookback=1260,
        holding=21,
        n_trials=9,  # 3 lookback x 3 gate values, upfront haircut
        ledger_root=LEDGER_ROOT,
        exp_id="bond_slope_primary",
        market="us.stock",
        fee_bps=COST_BPS,
    )
    print(f"\n[gate verdict @ {COST_BPS:.0f} bps]  {res.verdict}   Sharpe {res.sharpe:+.3f}")
    for g in res.gates:
        print(f"  gate {g.name:32s} {g.severity.value:5s} {g.detail}")

    # ----------------------------------------------------------------- 5-fold OOS explicit
    print("\n--- 5-fold OOS, per-fold Sharpe (headline number is BASKET, not single name)")
    folds = _oos_fold_stats(bundle, primary_signal, fee_bps=COST_BPS, n_folds=5)
    print(folds.round(3).to_string(index=False))
    worst_fold_sharpe = folds["sharpe"].min()
    print(f"  worst-fold Sharpe: {worst_fold_sharpe:+.3f}")
    print(f"  mean-fold Sharpe : {folds['sharpe'].mean():+.3f}")
    print(f"  positive folds   : {(folds['sharpe'] > 0).sum()}/{len(folds)}")

    # ----------------------------------------------------------------- 70/30 split
    print("\n--- 70/30 train/test split (independent of 5-fold)")
    tt = _train_test_split_sharpe(bundle, primary_signal, fee_bps=COST_BPS)
    print(f"  train {tt['train_start']} → {tt['train_end']}  Sharpe {tt['train_sharpe']:+.3f}")
    print(f"  test  {tt['test_start']} → {tt['test_end']}  Sharpe {tt['test_sharpe']:+.3f}")

    # ----------------------------------------------------------------- 2x cost stress
    print(f"\n--- 2x cost stress ({COST_BPS_STRESS:.0f} bps)")
    folds_2x = _oos_fold_stats(bundle, primary_signal, fee_bps=COST_BPS_STRESS, n_folds=5)
    print(folds_2x.round(3).to_string(index=False))
    print(f"  worst-fold @ 2x  : {folds_2x['sharpe'].min():+.3f}")
    print(f"  mean-fold @ 2x   : {folds_2x['sharpe'].mean():+.3f}")

    # ----------------------------------------------------------------- parameter stability
    print("\n--- parameter stability (lookback x gate percentile)")
    grid_rows: list[dict[str, float | int | str]] = []
    for lookback in (756, 1260, 1764):  # 3y, 5y, 7y
        for gate in (None, 0.30, 0.50):
            f = _oos_fold_stats(
                bundle,
                _make_signal_fn(lookback, gate),
                fee_bps=COST_BPS,
                n_folds=5,
            )
            grid_rows.append(
                {
                    "lookback_days": lookback,
                    "gate_pct": "none" if gate is None else f"p{int(gate * 100)}",
                    "mean_sharpe": f["sharpe"].mean(),
                    "worst_sharpe": f["sharpe"].min(),
                    "n_pos_folds": int((f["sharpe"] > 0).sum()),
                }
            )
    grid = pd.DataFrame(grid_rows)
    print(grid.round(3).to_string(index=False))
    primary_row = grid[(grid["lookback_days"] == 1260) & (grid["gate_pct"] == "none")]
    if not primary_row.empty:
        primary_sharpe = float(primary_row["mean_sharpe"].iloc[0])
        others = grid[~((grid["lookback_days"] == 1260) & (grid["gate_pct"] == "none"))]
        max_dev = (others["mean_sharpe"] - primary_sharpe).abs().max() / max(
            abs(primary_sharpe), 1e-9
        )
        print(f"  primary spec mean Sharpe : {primary_sharpe:+.3f}")
        print(f"  max deviation across grid: {max_dev * 100:+.1f}%  (routine wants <=30%)")

    # ----------------------------------------------------------------- regime breakdown
    print("\n--- regime breakdown (OOS returns from the 5-fold walk-forward)")
    rb = regime_breakdown(res.detail["oos_returns"].dropna())
    print(rb.round(3).to_string())

    # ----------------------------------------------------------------- correlation with equity book
    print("\n--- correlation with equity book (SPY buy-hold proxy)")
    try:
        spy_bars = CsvBarStore(root="market_data").read_bars(
            Symbol(market="us", kind="stock", code="SPY"), "1d"
        )
        spy = spy_bars.set_index("ts")["close"].astype(float).pct_change(fill_method=None)
        strategy_ret = res.detail["oos_returns"].dropna()
        aligned = pd.concat([strategy_ret.rename("bond_slope"), spy.rename("SPY")], axis=1).dropna()
        corr = aligned.corr().iloc[0, 1]
        print(f"  corr(bond_slope, SPY) = {corr:+.3f}  (routine wants < 0.4)")
        print(f"  SPY Sharpe over same window: {_sharpe_of(aligned['SPY']):+.3f}")
        print(f"  bond_slope Sharpe          : {_sharpe_of(aligned['bond_slope']):+.3f}")
    except FileNotFoundError:
        print("  SPY not in baseline — skipping correlation check")

    # ----------------------------------------------------------------- headline table
    print("\n--- BASKET headline (I.2 diversifier path)")
    dsr = next((g for g in res.gates if g.name == "deflated_sharpe"), None)
    print(f"  basket OOS Sharpe @ {COST_BPS:.0f} bps : {res.sharpe:+.3f}")
    print(
        f"  basket OOS Sharpe @ {COST_BPS_STRESS:.0f} bps: mean-fold {folds_2x['sharpe'].mean():+.3f}"
    )
    print(f"  worst-fold @ primary cost         : {worst_fold_sharpe:+.3f}")
    print(
        f"  DSR probability                   : {(dsr.detail.get('prob') if dsr else float('nan')):.3f}"
    )
    print("  n_trials budgeted                 : 9  (3 lookback x 3 gate)")

    print("\nprimary ledger row for this run: exp_id = bond_slope_primary  family = bond_slope")
    print(f"ledger written to: {LEDGER_ROOT}")


if __name__ == "__main__":
    main()
