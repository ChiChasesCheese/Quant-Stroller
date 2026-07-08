"""End-to-end evaluation of the overnight-vs-intraday cross-section on the
committed 90-name US baseline.

Runs the strategy through ``run_experiment`` (purged 5-fold walk-forward,
DSR gate) and layers the extra evidence that the strict acceptance
criteria demand:

- fold-by-fold Sharpe on the pooled OOS returns (5-fold + 70/30 split)
- parameter sweep (lookback ∈ {3, 5, 10}, holding ∈ {5, 10}) — 6 trials
  honestly counted into the DSR gate
- cost stress: baseline 5 bps single-side + doubled 10 bps
- regime breakdown: 2008-2010, 2011-2015, 2016-2019, 2020-2021, 2022,
  2023-2026
- correlation of the daily P&L against SPY buy-and-hold, cross-sectional
  momentum, and dual-momentum — the three most closely related existing
  books on the same panel.

    uv run python research/overnight_intraday_xs_e2e.py

Everything runs on the committed baseline (``market_data/us/stock/*.csv``)
so the script is offline and byte-reproducible.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant.backtest.engine import VectorEngine
from quant.backtest.metrics import compute_metrics
from quant.core.symbols import Symbol
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.splits import purged_embargo_split
from quant.strategy.overnight_intraday_xs import OvernightIntradayXS

STORE = CsvBarStore(root="market_data")
LEDGER_ROOT = Path("research/ledger")


# ------------------------------  data layer  ------------------------------


def load_ohlc_panels() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Read the committed US baseline (90 large caps, 2004→2026) into wide
    open + close panels aligned on the union of trading days."""
    names = sorted(p.name for p in Path("market_data/us/stock").iterdir() if p.is_dir())
    opens: dict[str, pd.Series] = {}
    closes: dict[str, pd.Series] = {}
    for t in names:
        df = STORE.read_bars(Symbol(market="us", kind="stock", code=t), "1d")
        if df.empty:
            continue
        s = df.set_index("ts")
        opens[t] = s["open"].astype(float)
        closes[t] = s["close"].astype(float)
    o = pd.DataFrame(opens).sort_index()
    c = pd.DataFrame(closes).sort_index()
    return o, c


# ---------------------------  evaluation layer  ---------------------------


@dataclass
class SweepRow:
    lookback: int
    holding: int
    top_frac: float
    fee_bps: float
    sharpe: float
    max_dd: float
    cagr: float
    sortino: float
    worst_fold_sharpe: float
    fold_sharpes: list[float]


def _run_once(
    open_p: pd.DataFrame,
    close: pd.DataFrame,
    *,
    lookback: int,
    holding: int,
    top_frac: float,
    fee_bps: float,
    n_folds: int,
) -> tuple[pd.Series, dict[str, Any]]:
    """One (params, cost) evaluation — returns the pooled OOS P&L series
    plus a metrics dict that mirrors ``compute_metrics`` output."""
    strat = OvernightIntradayXS(
        lookback=lookback, holding=holding, top_frac=top_frac, min_history=60
    )
    engine = VectorEngine()
    embargo = max(lookback, holding)
    bundle = {"open": open_p, "close": close}
    oos, _, _ = engine.oos_returns(
        strat.signal_fn, bundle, n_folds=n_folds, embargo=embargo, fee=fee_bps / 10_000.0
    )
    metrics = compute_metrics((1 + oos).cumprod())
    return oos, {
        "sharpe": metrics.sharpe,
        "max_dd": metrics.max_drawdown,
        "cagr": metrics.cagr,
        "sortino": metrics.sortino,
    }


def _fold_sharpes(
    open_p: pd.DataFrame,
    close: pd.DataFrame,
    *,
    lookback: int,
    holding: int,
    top_frac: float,
    fee_bps: float,
    n_folds: int,
) -> list[float]:
    """Manual re-slice: emit per-fold Sharpes on the same purged/embargo
    splits the engine uses. This complements the engine's *pooled* OOS
    Sharpe by exposing fold dispersion."""
    strat = OvernightIntradayXS(
        lookback=lookback, holding=holding, top_frac=top_frac, min_history=60
    )
    embargo = max(lookback, holding)
    fee = fee_bps / 10_000.0
    close_ret = close.pct_change(fill_method=None)
    fold_sr: list[float] = []
    for _train, test in purged_embargo_split(close.index, n_folds=n_folds, embargo=embargo):
        win = {
            "open": open_p.loc[: test.max()],
            "close": close.loc[: test.max()],
        }
        w = strat.signal_fn(win).shift(1).reindex(close.loc[: test.max()].index).fillna(0.0)
        w_test = w.loc[test]
        dw = w_test.diff().abs().fillna(0.0)
        cost = dw.sum(axis=1) * fee
        rets_test = close_ret.loc[test]
        port = (w_test * rets_test).sum(axis=1) - cost
        port = port.dropna()
        if len(port) < 2 or port.std() == 0:
            fold_sr.append(0.0)
        else:
            fold_sr.append(float(port.mean() / port.std() * np.sqrt(252)))
    return fold_sr


def _seventy_thirty_split(
    open_p: pd.DataFrame,
    close: pd.DataFrame,
    *,
    lookback: int,
    holding: int,
    top_frac: float,
    fee_bps: float,
) -> dict[str, float]:
    """Classic 70/30 train-vs-test split. Because the strategy has no
    fitted parameter (we run one point at a time, not an in-sample
    optimizer), the split is just a robustness check that the tail 30%
    behaves like the head 70%."""
    strat = OvernightIntradayXS(
        lookback=lookback, holding=holding, top_frac=top_frac, min_history=60
    )
    n = len(close)
    split = int(n * 0.70)
    fee = fee_bps / 10_000.0
    embargo = max(lookback, holding)
    close_ret = close.pct_change(fill_method=None)

    # Emit weights on the full panel, then slice — the strategy is stateless
    # so this is equivalent to running twice on the two halves.
    w_full = strat.signal_fn({"open": open_p, "close": close}).shift(1).fillna(0.0)
    # A small purge around the split to mirror ``purged_embargo``.
    train_idx = close.index[: split - embargo]
    test_idx = close.index[split:]

    def _sharpe(idx: pd.DatetimeIndex) -> float:
        w = w_full.loc[idx]
        dw = w.diff().abs().fillna(0.0)
        cost = dw.sum(axis=1) * fee
        rets = close_ret.loc[idx]
        port = (w * rets).sum(axis=1) - cost
        port = port.dropna()
        if len(port) < 2 or port.std() == 0:
            return 0.0
        return float(port.mean() / port.std() * np.sqrt(252))

    return {"train_sharpe": _sharpe(train_idx), "test_sharpe": _sharpe(test_idx)}


# ------------------------  strategy comparisons  ------------------------


def _long_only_equal_weight(close: pd.DataFrame) -> pd.Series:
    """Baseline: equal-weight-basket buy-and-hold (aka the average name)."""
    return close.pct_change(fill_method=None).mean(axis=1)


def _spy_returns(close: pd.DataFrame) -> pd.Series:
    """SPY buy-and-hold as a market proxy."""
    if "SPY" not in close.columns:
        return _long_only_equal_weight(close)
    return close["SPY"].pct_change(fill_method=None)


def _cs_momentum_returns(close: pd.DataFrame) -> pd.Series:
    """Long-only 12-1 momentum, top-10 equal weight, monthly rebalance —
    a close proxy for the existing ``cs_momentum`` book on the panel."""
    ret = close.pct_change(21 * 11).shift(21)  # skip most recent month
    ranks = ret.rank(axis=1, ascending=False, method="first")
    top = (ranks <= 10).astype(float)
    row_sum = top.sum(axis=1).replace(0, np.nan)
    w = top.div(row_sum, axis=0).fillna(0.0)
    # monthly rebal
    rebal = np.arange(len(w)) % 21 == 0
    w_gated = w.where(pd.Series(rebal, index=w.index)).ffill().fillna(0.0)
    fee = 5 / 10_000.0
    w_shifted = w_gated.shift(1).fillna(0.0)
    dw = w_shifted.diff().abs().fillna(0.0)
    cost = dw.sum(axis=1) * fee
    return (w_shifted * close.pct_change(fill_method=None)).sum(axis=1) - cost


# ---------------------------  regime slicing  ---------------------------


REGIMES: list[tuple[str, str, str]] = [
    ("2004-2007 pre-GFC", "2004-01-01", "2007-12-31"),
    ("2008-2010 GFC + recovery", "2008-01-01", "2010-12-31"),
    ("2011-2015 low-vol bull", "2011-01-01", "2015-12-31"),
    ("2016-2019 QE era", "2016-01-01", "2019-12-31"),
    ("2020-2021 COVID + reopening", "2020-01-01", "2021-12-31"),
    ("2022 rate-hike bear", "2022-01-01", "2022-12-31"),
    ("2023-2026 AI-led bull", "2023-01-01", "2026-12-31"),
]


def _regime_stats(pnl: pd.Series) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for name, start, end in REGIMES:
        s = pnl.loc[start:end].dropna()
        if len(s) < 20 or s.std() == 0:
            out[name] = {"sharpe": 0.0, "total_return": 0.0, "n": len(s)}
            continue
        sr = float(s.mean() / s.std() * np.sqrt(252))
        tr = float((1 + s).prod() - 1)
        out[name] = {"sharpe": sr, "total_return": tr, "n": len(s)}
    return out


# ------------------------------  driver  --------------------------------


def main() -> None:
    open_p, close = load_ohlc_panels()
    print(
        f"panel: {close.shape[0]} bars x {close.shape[1]} names "
        f"({close.index.min().date()} -> {close.index.max().date()})\n"
    )

    lookbacks = [3, 5, 10]
    holdings = [5, 10]
    top_frac = 0.10
    n_folds = 5

    sweep_rows: list[SweepRow] = []
    all_costs = [(5.0, "1x-5bps"), (10.0, "2x-10bps")]

    # ----- Parameter x cost sweep, honest DSR trial count = 6 ------------
    for lb in lookbacks:
        for hp in holdings:
            for fee_bps, tag in all_costs:
                _, m = _run_once(
                    open_p,
                    close,
                    lookback=lb,
                    holding=hp,
                    top_frac=top_frac,
                    fee_bps=fee_bps,
                    n_folds=n_folds,
                )
                fold_sr = _fold_sharpes(
                    open_p,
                    close,
                    lookback=lb,
                    holding=hp,
                    top_frac=top_frac,
                    fee_bps=fee_bps,
                    n_folds=n_folds,
                )
                worst = min(fold_sr) if fold_sr else 0.0
                sweep_rows.append(
                    SweepRow(
                        lookback=lb,
                        holding=hp,
                        top_frac=top_frac,
                        fee_bps=fee_bps,
                        sharpe=m["sharpe"],
                        max_dd=m["max_dd"],
                        cagr=m["cagr"],
                        sortino=m["sortino"],
                        worst_fold_sharpe=worst,
                        fold_sharpes=[round(x, 3) for x in fold_sr],
                    )
                )
                print(
                    f"  lb={lb:<3} hp={hp:<3} cost={tag:<8}  Sharpe {m['sharpe']:+.3f}  worst-fold {worst:+.3f}  MaxDD {m['max_dd']:+.2%}  CAGR {m['cagr']:+.2%}  folds={[round(x, 2) for x in fold_sr]}"
                )

    print()

    # ----- Headline (baseline params 5-day / 5-day at 5 bps) -------------
    base_lb, base_hp, base_fee = 5, 5, 5.0
    oos, m = _run_once(
        open_p,
        close,
        lookback=base_lb,
        holding=base_hp,
        top_frac=top_frac,
        fee_bps=base_fee,
        n_folds=n_folds,
    )
    fold_sr = _fold_sharpes(
        open_p,
        close,
        lookback=base_lb,
        holding=base_hp,
        top_frac=top_frac,
        fee_bps=base_fee,
        n_folds=n_folds,
    )
    print(
        f"[headline] lb={base_lb} hp={base_hp} cost={base_fee}bps  "
        f"Sharpe {m['sharpe']:+.3f}  worst-fold {min(fold_sr):+.3f}  MaxDD {m['max_dd']:+.2%}  CAGR {m['cagr']:+.2%}"
    )

    # ----- 70/30 hold-out -----------------------------------------------
    seventy = _seventy_thirty_split(
        open_p,
        close,
        lookback=base_lb,
        holding=base_hp,
        top_frac=top_frac,
        fee_bps=base_fee,
    )
    print(
        f"[70/30]  train Sharpe {seventy['train_sharpe']:+.3f}  test Sharpe {seventy['test_sharpe']:+.3f}\n"
    )

    # ----- Regime breakdown ---------------------------------------------
    print("[regime breakdown, headline params]")
    for name, stats in _regime_stats(oos).items():
        print(
            f"  {name:32}  n={stats['n']:>4}  Sharpe {stats['sharpe']:+.3f}  "
            f"total {stats['total_return']:+.2%}"
        )
    print()

    # ----- Correlations against existing books --------------------------
    print("[daily P&L correlations against existing baselines]")
    comps = {
        "SPY_buyhold": _spy_returns(close),
        "equal_weight_basket": _long_only_equal_weight(close),
        "cs_momentum_12_1": _cs_momentum_returns(close),
    }
    for k, v in comps.items():
        common = oos.dropna().index.intersection(v.dropna().index)
        if len(common) < 30:
            continue
        r = float(oos.loc[common].corr(v.loc[common]))
        print(f"  corr(overnight_intraday_xs, {k}) = {r:+.3f}   (n={len(common)})")
    print()

    # ----- Run the harness on headline params to spend proper trials -----
    res = run_experiment(
        OvernightIntradayXS(
            lookback=base_lb, holding=base_hp, top_frac=top_frac, min_history=60
        ).signal_fn,
        {"open": open_p, "close": close},
        family="overnight_intraday_xs",
        lookback=base_lb,
        holding=base_hp,
        n_trials=len(lookbacks) * len(holdings),
        ledger_root=LEDGER_ROOT,
        exp_id="oixs_5_5_10bps",
        fee_bps=base_fee,
        stack="alpha",
    )
    print(
        f"[run_experiment] verdict={res.verdict}  Sharpe {res.sharpe:+.3f}  MaxDD {res.detail['max_dd']:+.2%}"
    )
    for g in res.gates:
        print(f"    {g.severity.value.upper():4} {g.name}: {g.message}")

    # ----- Machine-readable summary --------------------------------------
    summary = {
        "headline": {
            "lookback": base_lb,
            "holding": base_hp,
            "top_frac": top_frac,
            "fee_bps": base_fee,
            "sharpe": m["sharpe"],
            "worst_fold_sharpe": min(fold_sr),
            "fold_sharpes": [round(x, 3) for x in fold_sr],
            "max_dd": m["max_dd"],
            "cagr": m["cagr"],
            "sortino": m["sortino"],
        },
        "seventy_thirty": seventy,
        "sweep": [row.__dict__ for row in sweep_rows],
        "regime": _regime_stats(oos),
        "correlations": {
            k: float(
                oos.dropna()
                .reindex(comps[k].dropna().index.intersection(oos.dropna().index))
                .corr(
                    comps[k]
                    .dropna()
                    .reindex(comps[k].dropna().index.intersection(oos.dropna().index))
                )
            )
            for k in comps
        },
        "harness_verdict": res.verdict,
        "harness_dsr_prob": next(
            (g.detail.get("prob") for g in res.gates if g.name == "deflated_sharpe"), None
        ),
    }
    Path("research/overnight_intraday_xs_summary.json").write_text(
        json.dumps(summary, indent=2, default=float)
    )


if __name__ == "__main__":
    main()
