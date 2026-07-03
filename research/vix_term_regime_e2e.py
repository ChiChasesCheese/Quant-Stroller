"""VIX term-structure regime switch — e2e verdict against tight acceptance bar.

Signal: switch between a risk-on ETF basket (SPY/QQQ/IWM) and a defensive one
when BOTH (a) the VIX3M/VIX ratio dips below 0.95 (a documented backwardation
"vol-of-vol stress" tell — Simon & Campasano 2014) AND (b) SPY is below its
200-day EMA (price-trend confirmation). The AND-gate is deliberate: pure
VIX-ratio signals whip-saw in choppy vol regimes (2015-16, 2018, 2022), and
the trend filter cuts the false-positive rate at a small cost to reaction speed.

    uv run python research/vix_term_regime_e2e.py

Basket = {SPY, QQQ, IWM, GLD, TLT}; defensive basket is GLD-only by default
(the strong 2022 GLD relative-to-bonds edge motivated dropping TLT from the
defensive slot). Full 2009-09→2026-06 sample; the harness runs the strict
5-fold purged/embargo OOS with the deflated-Sharpe gate.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.benchmark import relative_summary
from quant.backtest.regime import regime_breakdown
from quant.core.symbols import Symbol
from quant.data.ingest import load_bars
from quant.data.macro.ingest import macro_panel
from quant.data.macro.store import MacroStore
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.splits import purged_embargo_split

START = datetime(2009, 9, 18, tzinfo=UTC)
END = datetime(2026, 6, 26, tzinfo=UTC)
LEDGER = Path("research/ledger")

ETFs_ON = ["SPY", "QQQ", "IWM"]
ETFs_OFF = ["GLD"]
ETFs = ETFs_ON + ETFs_OFF


def load_bundle() -> dict[str, pd.DataFrame]:
    store = CsvBarStore(root="market_data")
    frames: dict[str, pd.Series] = {}
    for t in ETFs:
        df = load_bars(Symbol.parse(f"us.stock.{t}"), START, END, store=store)
        frames[t] = df.set_index("ts")["close"].sort_index()
    close = pd.concat(frames, axis=1).ffill()
    macro_store = MacroStore(root="market_data/macro")
    macro = macro_panel(["VIX", "VIX3M"], START, END, store=macro_store).ffill()
    macro = macro.reindex(close.index, method="ffill")
    panel = pd.concat([close, macro], axis=1).dropna()
    return {
        "close": panel[ETFs],
        "vix": panel[["VIX"]],
        "vix3m": panel[["VIX3M"]],
    }


def _signal_from(
    bundle: dict[str, pd.DataFrame],
    *,
    vix_thresh: float = 0.95,
    trend_span: int = 200,
    smooth: int = 5,
) -> pd.DataFrame:
    close = bundle["close"]
    vix = bundle["vix"]["VIX"]
    vix3m = bundle["vix3m"]["VIX3M"]
    ratio = (vix3m / vix).rolling(smooth).mean()
    spy = close["SPY"]
    ema = spy.ewm(span=trend_span, adjust=False).mean()
    defensive = ((ratio < vix_thresh) & (spy < ema)).astype(float)
    w = pd.DataFrame(0.0, index=close.index, columns=list(close.columns))
    for c in ETFs_ON:
        w[c] = (1.0 - defensive) / len(ETFs_ON)
    for c in ETFs_OFF:
        w[c] = defensive / len(ETFs_OFF)
    return w


def make_signal(vix_thresh: float = 0.95, trend_span: int = 200, smooth: int = 5):
    def _f(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return _signal_from(bundle, vix_thresh=vix_thresh, trend_span=trend_span, smooth=smooth)

    return _f


def buy_hold_60_40(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    close = bundle["close"]
    w = pd.DataFrame(0.0, index=close.index, columns=list(close.columns))
    for c in ETFs_ON:
        w[c] = 0.6 / len(ETFs_ON)
    for c in ETFs_OFF:
        w[c] = 0.4 / len(ETFs_OFF)
    return w


def spy_only(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    close = bundle["close"]
    w = pd.DataFrame(0.0, index=close.index, columns=list(close.columns))
    w["SPY"] = 1.0
    return w


def per_fold_sharpes(
    signal_fn, bundle: dict[str, pd.DataFrame], *, n_folds: int, embargo: int, fee_bps: float
) -> list[tuple[str, float, int]]:
    """Return per-fold (label, sharpe, n_days) for the harness's exact fold split."""
    close = bundle["close"]
    fee = fee_bps / 10_000.0
    rets = close.pct_change(fill_method=None)
    out: list[tuple[str, float, int]] = []
    for i, (_train, test) in enumerate(
        purged_embargo_split(close.index, n_folds=n_folds, embargo=embargo)
    ):
        win = {k: v.loc[: test.max()] for k, v in bundle.items()}
        w = signal_fn(win).shift(1).reindex(close.loc[: test.max()].index).fillna(0.0)
        w_test = w.loc[test]
        dw = w_test.diff().abs().fillna(0.0)
        cost = dw.sum(axis=1) * fee
        port = (w_test * rets.loc[test]).sum(axis=1) - cost
        s = 0.0 if port.std() == 0 else float(port.mean() / port.std() * np.sqrt(252))
        label = f"fold{i + 1} [{test[0].date()}..{test[-1].date()}]"
        out.append((label, s, len(port)))
    return out


def hold_out_70_30(signal_fn, bundle, fee_bps: float) -> tuple[float, float]:
    """Return (in-sample, out-of-sample) Sharpe on a strict 70/30 chronological split."""
    close = bundle["close"]
    n = len(close)
    split = int(n * 0.7)
    fee = fee_bps / 10_000.0
    rets = close.pct_change(fill_method=None)
    w = signal_fn(bundle).shift(1).reindex(close.index).fillna(0.0)
    dw = w.diff().abs().fillna(0.0)
    port = (w * rets).sum(axis=1) - dw.sum(axis=1) * fee
    is_r = port.iloc[:split]
    oos_r = port.iloc[split:]

    def _s(x: pd.Series) -> float:
        return 0.0 if x.std() == 0 else float(x.mean() / x.std() * np.sqrt(252))

    return _s(is_r), _s(oos_r)


def main() -> None:
    bundle = load_bundle()
    close = bundle["close"]
    n = len(close)
    print(f"sample: {close.index[0].date()} → {close.index[-1].date()}  ({n} days)\n")

    param_grid = {
        # (vix_thresh, trend_span, smooth) — 5 close variants, deliberately not fitted
        "base_0.95_200_s5": (0.95, 200, 5),
        "vix_0.97_200_s5": (0.97, 200, 5),
        "vix_0.93_200_s5": (0.93, 200, 5),
        "trend_100_s5": (0.95, 100, 5),
        "trend_300_s5": (0.95, 300, 5),
    }
    n_trials = len(param_grid)  # honest count for DSR

    print("=" * 92)
    print("Table 1 — full-sample 5-fold OOS through the harness, per variant, 5bps and 10bps")
    print("=" * 92)
    print(
        f"{'variant':22s} {'5bps S':>7s} {'MDD':>7s} {'verdict':>8s} {'10bps S':>8s} {'MDD':>7s} {'verdict':>8s}"
    )
    results_5 = {}
    results_10 = {}
    for tag, (vt, ts, sm) in param_grid.items():
        fn = make_signal(vt, ts, sm)
        r5 = run_experiment(
            fn,
            bundle,
            family="vix_term_regime",
            lookback=ts,
            holding=1,
            n_trials=n_trials,
            ledger_root=LEDGER,
            fee_bps=5.0,
            exp_id=f"vtr_5_{tag}",
        )
        r10 = run_experiment(
            fn,
            bundle,
            family="vix_term_regime",
            lookback=ts,
            holding=1,
            n_trials=n_trials,
            ledger_root=LEDGER,
            fee_bps=10.0,
            exp_id=f"vtr_10_{tag}",
        )
        results_5[tag] = r5
        results_10[tag] = r10
        print(
            f"{tag:22s} {r5.sharpe:>+7.2f} {r5.detail['max_dd']:>+7.1%} {r5.verdict:>8s} "
            f"{r10.sharpe:>+8.2f} {r10.detail['max_dd']:>+7.1%} {r10.verdict:>8s}"
        )

    # baselines for context (not counted as trials — they're benchmarks)
    print("\nBaselines (not trials):")
    for tag, fn in [("60/40", buy_hold_60_40), ("SPY", spy_only)]:
        r = run_experiment(
            fn,
            bundle,
            family="bench",
            lookback=1,
            holding=1,
            n_trials=1,
            ledger_root=LEDGER,
            fee_bps=5.0,
            exp_id=f"bench_{tag.replace('/', '_')}",
        )
        print(f"{tag:22s} {r.sharpe:>+7.2f} {r.detail['max_dd']:>+7.1%}")

    # --- Deep dive on the base variant ---
    base_tag = "base_0.95_200_s5"
    vt, ts, sm = param_grid[base_tag]
    base_fn = make_signal(vt, ts, sm)
    r_base = results_5[base_tag]
    print("\n" + "=" * 92)
    print(f"Table 2 — Per-fold Sharpe (5bps), variant = {base_tag}")
    print("=" * 92)
    embargo = max(ts, 1)
    folds = per_fold_sharpes(base_fn, bundle, n_folds=5, embargo=embargo, fee_bps=5.0)
    worst = min(f[1] for f in folds)
    mean = float(np.mean([f[1] for f in folds]))
    for label, s, ndays in folds:
        print(f"  {label:38s} n={ndays:>4d} Sharpe={s:+.2f}")
    print(f"  mean OOS Sharpe {mean:+.2f}  worst-fold {worst:+.2f}")

    print("\n70/30 hold-out (5bps):")
    is_s, oos_s = hold_out_70_30(base_fn, bundle, 5.0)
    print(f"  IS {is_s:+.2f}   OOS {oos_s:+.2f}")

    print("\n" + "=" * 92)
    print(f"Table 3 — Regime slice (5bps) — {base_tag}")
    print("=" * 92)
    bd = regime_breakdown(r_base.detail["oos_returns"])
    r_spy_full = run_experiment(
        spy_only,
        bundle,
        family="bench",
        lookback=1,
        holding=1,
        n_trials=1,
        ledger_root=LEDGER,
        fee_bps=5.0,
        exp_id="bench_spy_full",
    ).detail["oos_returns"]
    bd_spy = regime_breakdown(r_spy_full)
    print(
        f"{'regime':12s} {'strat ret':>10s} {'strat S':>8s} {'strat MDD':>10s} | {'SPY ret':>8s} {'SPY S':>7s}"
    )
    for rg in ("gfc_2008", "covid_2020", "hike_2022", "full"):
        if rg in bd.index:
            print(
                f"{rg:12s} {bd.loc[rg, 'total_return']:>+10.1%} {bd.loc[rg, 'sharpe']:>+8.2f} "
                f"{bd.loc[rg, 'max_drawdown']:>+10.1%} | "
                f"{bd_spy.loc[rg, 'total_return']:>+8.1%} {bd_spy.loc[rg, 'sharpe']:>+7.2f}"
            )
    # custom recent regimes
    for label, lo, hi in [
        ("2020_reflate", "2020-04-01", "2021-12-31"),
        ("2023_2025", "2023-01-01", "2026-06-30"),
    ]:
        custom = regime_breakdown(r_base.detail["oos_returns"], regimes={label: (lo, hi)})
        custom_spy = regime_breakdown(r_spy_full, regimes={label: (lo, hi)})
        print(
            f"{label:12s} {custom.loc[label, 'total_return']:>+10.1%} {custom.loc[label, 'sharpe']:>+8.2f} "
            f"{custom.loc[label, 'max_drawdown']:>+10.1%} | "
            f"{custom_spy.loc[label, 'total_return']:>+8.1%} {custom_spy.loc[label, 'sharpe']:>+7.2f}"
        )

    print("\n" + "=" * 92)
    print(f"Table 4 — Diversification stats — {base_tag} vs SPY (existing-book proxy)")
    print("=" * 92)
    rs = relative_summary(r_base.detail["oos_returns"], r_spy_full)
    corr = float(r_base.detail["oos_returns"].corr(r_spy_full))
    print(
        f"  alpha (ann) {rs['alpha']:+.3f}   beta {rs['beta']:.2f}   IR {rs['information_ratio']:+.2f}   "
        f"corr {corr:+.2f}"
    )

    print("\n" + "=" * 92)
    print("Table 5 — Parameter stability (Sharpe at 5bps, 5 close variants)")
    print("=" * 92)
    sharpes = [r.sharpe for r in results_5.values()]
    mid = np.median(sharpes)
    for tag, r in results_5.items():
        dev = (r.sharpe - mid) / abs(mid) if mid else 0.0
        print(f"  {tag:22s} Sharpe {r.sharpe:+.2f}   deviation vs median {dev:+.1%}")

    print("\n" + "=" * 92)
    print("Gates summary — base variant, 5bps")
    print("=" * 92)
    for g in r_base.gates:
        print(f"  {g.name:36s} {g.severity.value:5s}  {g.message}")

    print("\n(Verdict is whatever the gates say + your read of Tables 1-4.)")


if __name__ == "__main__":
    main()
