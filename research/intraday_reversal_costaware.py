"""Cost-aware intraday reversal: can a gross-positive reversal survive 5bps costs?

Intraday reversal — short names that ran up intraday (close/open-1), long those that
sold off — is gross-positive (full-sample L/S Sharpe ~+0.6 on our universe) but it
rebalances on a 5-day reversal signal, so it churns and dies net-of-cost (the composite
test was -0.77 net). The signal is fine; the binding constraint is TURNOVER.

This script attacks turnover directly and runs every variant through run_experiment
(5-fold purged/embargo OOS, 5bps x turnover cost, Deflated Sharpe). Levers tried:
  - longer formation window (smoother score)               -> formation in {5,10,21}
  - EWMA-smoothed score                                    -> span 10
  - coarser selection (deciles vs frac=0.3)                -> frac in {0.2,0.4}
  - trade-only-strong (threshold |z|, ignore weak names)
  - rebalance every N days (hold the book, ffill weights)  -> N in {5,10}
  - EWMA-smoothed TARGET WEIGHTS (fresh signal, low churn) -> span in {5,10}

n_trials passed to the harness ~ number of variants actually evaluated, so the
Deflated-Sharpe haircut is honest.

    uv run python research/intraday_reversal_costaware.py
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.core.symbols import Symbol
from quant.data.provision import baseline_close_panel, resolve_baseline_root
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

STORE = CsvBarStore(root=resolve_baseline_root())
LEDGER = LedgerRoot.canonical()
FAMILY = "intraday_reversal_costaware"
INTRADAY = pd.DataFrame()  # populated in main(), used by the diagnostic


def _panel(field: str, names: list[str]) -> pd.DataFrame:
    cols = {}
    for t in names:
        df = STORE.read_bars(Symbol(market="us", kind="stock", code=t), "1d")
        if not df.empty:
            cols[t] = df.set_index("ts")[field]
    return pd.DataFrame(cols).sort_index()


def zscore(f: pd.DataFrame) -> pd.DataFrame:
    """Cross-sectional rank z-score per date — robust, comparable across dates."""
    r = f.rank(axis=1)
    return r.sub(r.mean(axis=1), axis=0).div(r.std(axis=1).replace(0, np.nan), axis=0)


def _ls_from_score(score: pd.DataFrame, *, frac: float) -> pd.DataFrame:
    """Dollar-neutral long-top / short-bottom equal-weight book from a score."""
    valid = score.notna().any(axis=1)
    k = max(2, int(score.notna().any().sum() * frac))
    top = (score.rank(axis=1, ascending=False) <= k).astype(float)
    bot = (score.rank(axis=1, ascending=True) <= k).astype(float)
    return (top / k - bot / k).where(valid, 0.0).fillna(0.0)


def _hold(weights: pd.DataFrame, n: int) -> pd.DataFrame:
    """Rebalance only every n-th row; carry the book forward in between (causal,
    truncation-stable: the schedule is anchored at the index start)."""
    if n <= 1:
        return weights
    arr = weights.to_numpy().copy()
    for i in range(1, len(arr)):
        if i % n != 0:
            arr[i] = arr[i - 1]
    return pd.DataFrame(arr, index=weights.index, columns=weights.columns)


def _threshold(score: pd.DataFrame, *, frac: float, z_min: float) -> pd.DataFrame:
    """Trade only names whose |z-score| clears z_min; weak names go flat."""
    strong = score.where(score.abs() >= z_min)
    return _ls_from_score(strong, frac=frac)


def make_signal(
    *,
    formation: int = 5,
    frac: float = 0.3,
    ewm_score: int | None = None,
    z_min: float | None = None,
    hold_days: int = 1,
    ewm_weight: int | None = None,
):
    """Build a causal intraday-reversal signal_fn with the chosen turnover levers."""

    def signal_fn(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        intraday = bundle["intraday"]
        raw = -intraday.rolling(formation).sum()  # reversal: fade the runner-up
        score = zscore(raw)
        if ewm_score:
            score = score.ewm(span=ewm_score, min_periods=1).mean()
        if z_min is not None:
            w = _threshold(score, frac=frac, z_min=z_min)
        else:
            w = _ls_from_score(score, frac=frac)
        w = _hold(w, hold_days)
        if ewm_weight:
            w = w.ewm(span=ewm_weight, min_periods=1).mean()
        return w

    return signal_fn


def gross_net_diag(signal_fn, close: pd.DataFrame, fee_bps: float = 5.0):
    """Quick full-sample gross & net Sharpe + ann. turnover (diagnostic, not the verdict)."""
    rets = close.pct_change(fill_method=None)
    w = signal_fn({"close": close, "intraday": INTRADAY}).shift(1).reindex(close.index).fillna(0.0)
    turn = w.diff().abs().sum(axis=1).fillna(0.0)
    gross = (w * rets).sum(axis=1)
    net = gross - turn * (fee_bps / 10_000.0)
    g = compute_metrics((1 + gross).cumprod()).sharpe
    n = compute_metrics((1 + net).cumprod()).sharpe
    return float(g), float(n), float(turn.mean() * 252)


def main() -> None:
    global INTRADAY
    # qs-q3dn: 手抄的读盘循环换成单一取数入口。旧目录 market_data/us/stock 于
    # 2026-07-11 退役,列出来的 90 个名字与 config/baseline_universe.yaml 逐字一致,
    # 所以这次替换是**等价**的,不是换了个宇宙。
    names = list(baseline_close_panel().columns)
    o, c = _panel("open", names), _panel("close", names)
    INTRADAY = (c / o - 1.0).replace([np.inf, -np.inf], np.nan)
    print(f"OHLCV panel: {c.shape} ({c.shape[1]} names)\n")

    # Variant menu: (exp_id, kwargs). Each is one honest trial.
    variants: list[tuple[str, dict]] = [
        ("baseline_f5_daily", dict(formation=5, frac=0.3)),
        ("formation10", dict(formation=10, frac=0.3)),
        ("formation21", dict(formation=21, frac=0.3)),
        ("ewm_score10", dict(formation=5, frac=0.3, ewm_score=10)),
        ("deciles_frac20", dict(formation=5, frac=0.2)),
        ("frac40", dict(formation=5, frac=0.4)),
        ("threshold_z1", dict(formation=5, frac=0.3, z_min=1.0)),
        ("hold5", dict(formation=5, frac=0.3, hold_days=5)),
        ("hold10", dict(formation=5, frac=0.3, hold_days=10)),
        ("ewm_weight5", dict(formation=5, frac=0.3, ewm_weight=5)),
        ("ewm_weight10", dict(formation=5, frac=0.3, ewm_weight=10)),
        ("combo_f10_ewmw10", dict(formation=10, frac=0.3, ewm_weight=10)),
    ]
    n_trials = len(variants)

    print("[diagnostic] full-sample gross / net Sharpe and ann. turnover per variant:")
    fns = {}
    for exp_id, kw in variants:
        fn = make_signal(**kw)
        fns[exp_id] = fn
        g, n, turn = gross_net_diag(fn, c)
        print(f"  {exp_id:20} gross {g:+.2f}  net {n:+.2f}  turnover {turn:6.1f}x/yr")

    print(f"\n[gated] each variant via run_experiment (n_trials={n_trials}):")
    results = []
    for exp_id, kw in variants:
        hold_days = int(kw.get("hold_days", 1))
        formation = int(kw.get("formation", 5))
        res = run_experiment(
            fns[exp_id],
            {"close": c, "intraday": INTRADAY},
            family=FAMILY,
            lookback=formation,
            holding=max(hold_days, 5),
            n_trials=n_trials,
            ledger_root=LEDGER,
            exp_id=f"{FAMILY}__{exp_id}",
        )
        results.append((exp_id, res))
        failed = [g.name for g in res.gates if g.severity.value == "fail"]
        print(
            f"  {exp_id:20} {res.verdict:6} OOS Sharpe {res.sharpe:+.2f} "
            f"MaxDD {res.detail['max_dd']:.1%}  failed_gates={failed or '-'}"
        )

    best = max(results, key=lambda kv: kv[1].sharpe)
    print(
        f"\n[best] {best[0]}: {best[1].verdict}  net OOS Sharpe {best[1].sharpe:+.2f}  "
        f"MaxDD {best[1].detail['max_dd']:.1%}"
    )


if __name__ == "__main__":
    main()
