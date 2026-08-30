"""Does OOS-FITTED weighting of cheap OHLCV signals beat the best single signal AND survive costs?

The naive EQUAL-WEIGHT composite (research/signal_composite.py) was *worse* (+0.44 gross) than
the best single signal (illiq +0.72, intraday_rev +0.61): equal weighting diluted the strong
signals with weak / mis-signed ones (low_range's literature sign was even backwards here). The
hypothesis tested here: a composite whose per-signal weights are ESTIMATED FROM PAST DATA ONLY
and applied out-of-sample does better — bad / mis-signed signals get down-weighted or flipped
automatically, and the weighting adapts.

Two disciplined approaches, both fully causal (each date's weight uses only data <= that date,
so the harness truncation-invariance gate is satisfied — the raw OHLCV panels go into the bundle
and the whole signal pipeline is rebuilt inside signal_fn, so truncation actually bites):

  1. IC-weighting   — weight each z-scored signal by its trailing rank-IC (causal cross-sectional
                      rank-corr of signal vs realised forward return), so the weight is the signal's
                      own recent predictive value, sign included.
  2. Rolling ridge  — a cross-sectional ridge fit on an expanding TRAIN window predicting next-period
                      return from the z-scored signals, refit on a fixed schedule, applied forward.

REJECT is an honest outcome. Fitting weights is exactly where overfitting hides, so n_trials is set
to reflect the handful of variants/hyperparameters actually considered.

    uv run python research/ohlcv_fitted_composite.py
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pandas as pd
from signal_composite import build_signals, zscore  # sibling module in research/

from quant.backtest.metrics import compute_metrics
from quant.core.symbols import Symbol
from quant.data.provision import baseline_close_panel, resolve_baseline_root
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

STORE = CsvBarStore(root=resolve_baseline_root())
Panel = pd.DataFrame
SignalFn = Callable[[dict[str, Panel]], Panel]

SIGNAL_ORDER = ["overnight_mom", "intraday_rev", "st_reversal", "mom_12_1", "low_range", "illiq"]
H_FWD = 5  # forward-return horizon the weights are fit against (matches `holding`)


def _panel(field: str, names: list[str]) -> Panel:
    cols = {}
    for t in names:
        df = STORE.read_bars(Symbol(market="us", kind="stock", code=t), "1d")
        if not df.empty:
            cols[t] = df.set_index("ts")[field]
    return pd.DataFrame(cols).sort_index()


def _zsignals(bundle: dict[str, Panel]) -> dict[str, Panel]:
    sig = build_signals(
        bundle["open"], bundle["high"], bundle["low"], bundle["close"], bundle["volume"]
    )
    return {k: zscore(sig[k]) for k in SIGNAL_ORDER}


def _ls_weights(score: Panel, frac: float = 0.3) -> Panel:
    """Long top-frac / short bottom-frac, dollar-neutral (mirrors signal_composite)."""
    k = max(2, int(score.notna().any().sum() * frac))
    top = (score.rank(axis=1, ascending=False) <= k).astype(float)
    bot = (score.rank(axis=1, ascending=True) <= k).astype(float)
    w = top / k - bot / k
    return w.where(score.notna().any(axis=1), 0.0).fillna(0.0)


def _row_ic(a: Panel, b: Panel) -> pd.Series:
    """Per-date cross-sectional correlation between two panels, on their common support."""
    mask = a.notna() & b.notna()
    a = a.where(mask)
    b = b.where(mask)
    a = a.sub(a.mean(axis=1), axis=0)
    b = b.sub(b.mean(axis=1), axis=0)
    num = (a * b).sum(axis=1, min_count=1)
    den = np.sqrt((a * a).sum(axis=1, min_count=1) * (b * b).sum(axis=1, min_count=1))
    return num / den.replace(0.0, np.nan)


# --- approach 1: trailing-IC weighting ---------------------------------------------------------


def make_ic_signal(ic_win: int = 252, smooth_span: int = 5, frac: float = 0.3) -> SignalFn:
    def fn(bundle: dict[str, Panel]) -> Panel:
        c = bundle["close"]
        zs = _zsignals(bundle)
        fwd_r = (c.shift(-H_FWD) / c - 1.0).rank(axis=1)  # forward-return ranks (future @ date t)
        score = pd.DataFrame(0.0, index=c.index, columns=c.columns)
        for name in SIGNAL_ORDER:
            ic = _row_ic(zs[name], fwd_r)  # per-date IC, only *known* H_FWD bars later
            w = ic.shift(H_FWD).rolling(ic_win, min_periods=ic_win // 2).mean()  # causal weight
            score = score.add(zs[name].mul(w, axis=0), fill_value=0.0)
        if smooth_span > 1:
            score = score.ewm(span=smooth_span, min_periods=1).mean()  # cut turnover
        return _ls_weights(score, frac)

    return fn


# --- approach 2: expanding-window cross-sectional ridge ----------------------------------------


def make_ridge_signal(
    alpha: float = 10.0, refit: int = 21, min_train: int = 504, frac: float = 0.3
) -> SignalFn:
    def fn(bundle: dict[str, Panel]) -> Panel:
        c = bundle["close"]
        zs = _zsignals(bundle)
        feats = np.stack([zs[n].to_numpy() for n in SIGNAL_ORDER], axis=2)  # (T, N, F)
        fwd = (c.shift(-H_FWD) / c - 1.0).to_numpy()  # (T, N), future @ row t
        n_t, _, n_f = feats.shape
        score = np.full((n_t, c.shape[1]), np.nan)
        ridge = alpha * np.eye(n_f)
        beta = np.zeros(n_f)
        # refit on a schedule anchored at the start (truncation-invariant), using only samples
        # whose forward return is already realised: row r contributes iff r + H_FWD <= cutoff.
        next_refit = min_train
        for t in range(n_t):
            if t >= next_refit:
                cutoff = max(t - H_FWD, 0)  # only forward returns realised by date t
                xr = feats[:cutoff].reshape(-1, n_f)
                yr = fwd[:cutoff].reshape(-1)
                ok = np.isfinite(yr) & np.isfinite(xr).all(axis=1)
                if ok.sum() > n_f * 10:
                    x, y = xr[ok], yr[ok]
                    beta = np.linalg.solve(x.T @ x + ridge, x.T @ y)
                next_refit += refit
            if t >= min_train:
                score[t] = feats[t] @ beta
        sc = pd.DataFrame(score, index=c.index, columns=c.columns)
        return _ls_weights(sc, frac)

    return fn


# --- diagnostics + gated runs ------------------------------------------------------------------


def _full_sample_ls(weights: Panel, ret: Panel) -> float:
    port = (weights.shift(1) * ret).sum(axis=1)
    return float(compute_metrics((1 + port).cumprod()).sharpe)


def make_single_signal(name: str, frac: float = 0.3) -> SignalFn:
    """Best single signal as a net-OOS BENCHMARK (the bar a fitted combo must clear)."""

    def fn(bundle: dict[str, Panel]) -> Panel:
        return _ls_weights(_zsignals(bundle)[name], frac)

    return fn


def main() -> None:
    # qs-q3dn: 手抄的读盘循环换成单一取数入口。旧目录 market_data/us/stock 于
    # 2026-07-11 退役,列出来的 90 个名字与 config/baseline_universe.yaml 逐字一致,
    # 所以这次替换是**等价**的,不是换了个宇宙。
    names = list(baseline_close_panel().columns)
    o, h, low, c, v = (_panel(f, names) for f in ("open", "high", "low", "close", "volume"))
    bundle = {"open": o, "high": h, "low": low, "close": c, "volume": v}
    ret = c.pct_change(fill_method=None)
    print(f"OHLCV panel: {c.shape}\n")

    # full-sample (diagnostic only) — best single signal is the bar to beat
    zs = _zsignals(bundle)
    print("[diagnostic] full-sample long/short Sharpe (gross, no costs):")
    for name in SIGNAL_ORDER:
        print(f"  {name:16} {_full_sample_ls(_ls_weights(zs[name]), ret):+.2f}")
    ic_fn = make_ic_signal()
    ridge_fn = make_ridge_signal()
    print(f"  {'IC-WEIGHTED':16} {_full_sample_ls(ic_fn(bundle), ret):+.2f}  <-- fitted combo 1")
    print(f"  {'RIDGE':16} {_full_sample_ls(ridge_fn(bundle), ret):+.2f}  <-- fitted combo 2")

    # Net-OOS benchmark: the best single signal (illiq), through the SAME harness/costs.
    # Separate family so it doesn't inflate the fitted-composite crowding count. n_trials=1
    # (it's a fixed literature signal, not a fitted choice).
    print("\n[benchmark] illiq alone (net-OOS bar to beat):")
    bench = run_experiment(
        make_single_signal("illiq"),
        bundle,
        family="ohlcv_single_benchmark",
        lookback=21,
        holding=H_FWD,
        n_trials=1,
        ledger_root=LedgerRoot.canonical(),
        exp_id="ohlcv_single_illiq",
    )
    print(
        f"  [verdict] {bench.verdict}  OOS Sharpe {bench.sharpe:+.2f}  MaxDD {bench.detail['max_dd']:.1%}"
    )

    # n_trials: 2 approaches x ~5 hyperparameter choices considered (ic_win, smooth, alpha,
    # refit, min_train) -> ~10 effective trials. Be conservative.
    runs = [
        ("ic_weighted", ic_fn, "ohlcv_fitted_ic"),
        ("ridge", ridge_fn, "ohlcv_fitted_ridge"),
    ]
    for label, fn, exp_id in runs:
        print(f"\n[gated] {label} via run_experiment:")
        res = run_experiment(
            fn,
            bundle,
            family="ohlcv_fitted_composite",
            lookback=21,
            holding=H_FWD,
            n_trials=10,
            ledger_root=LedgerRoot.canonical(),
            exp_id=exp_id,
        )
        print(
            f"  [verdict] {res.verdict}  OOS Sharpe {res.sharpe:+.2f}  MaxDD {res.detail['max_dd']:.1%}"
        )
        for g in res.gates:
            print(f"    {g.severity.value.upper():4} {g.name}: {g.message}")


if __name__ == "__main__":
    main()
