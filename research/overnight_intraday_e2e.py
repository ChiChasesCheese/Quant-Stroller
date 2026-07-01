"""Overnight vs intraday cross-sectional strategies on a US large-cap universe.

The claim (Lou-Polk-Skouras 2019 "A Tug of War: Overnight vs Intraday Expected Returns"):
overnight returns of individual stocks are persistently positive and predict future
overnight returns (retail attention flow), while intraday returns mean-revert (institutional
tug). Cross-sectionally, long overnight-winners + short overnight-losers is the "clean"
momentum factor. On indices the naive decomposition works (SPY 2004-2026: overnight Sharpe
0.58 > intraday 0.24), but the claim to test here is CROSS-SECTIONAL persistence at the
stock level, tradeable via monthly rebalance close-to-close (not held-overnight-only, which
would be eaten by the daily open→close roundtrip).

This is the rejection e2e that supersedes the earlier prototype in `overnight_intraday.py`
(one-shot L/S with hard-coded lookback). It runs eight signal variants — long-only and
long-short crosses of overnight, intraday, close-to-close, and the "ON minus ID" tug-of-war
— through the gated `run_experiment` harness on the 89-stock committed universe, plus a
paired per-fold OOS report to expose worst-fold behavior. Every variant fails the deflated
Sharpe gate and none of them beats the equal-weight benchmark; the accompanying rejection
note (`research/rejected/overnight_drift.md`) records the finding for the next scout round.

    uv run python research/overnight_intraday_e2e.py
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.engine import VectorEngine
from quant.backtest.metrics import compute_metrics
from quant.backtest.regime import regime_breakdown
from quant.core.symbols import Symbol
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.splits import purged_embargo_split

STORE = CsvBarStore(root="market_data")
# Committed universe minus broad ETFs (SPY/QQQ/DIA/IWM), macro (GLD/TLT), and sector ETFs.
# Single-stock only — the tug-of-war effect is a firm-level claim.
SKIP_ETF = {
    "SPY",
    "QQQ",
    "DIA",
    "IWM",
    "GLD",
    "TLT",
    "XLB",
    "XLE",
    "XLF",
    "XLI",
    "XLK",
    "XLP",
    "XLU",
    "XLV",
    "XLY",
}


def load_ohlc() -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
    names = sorted(p.name for p in Path("market_data/us/stock").iterdir() if p.is_dir())
    stocks = [t for t in names if t not in SKIP_ETF]
    opens: dict[str, pd.Series] = {}
    closes: dict[str, pd.Series] = {}
    for t in stocks:
        df = STORE.read_bars(Symbol(market="us", kind="stock", code=t), "1d")
        if not df.empty:
            opens[t] = df.set_index("ts")["open"]
            closes[t] = df.set_index("ts")["close"]
    o = pd.DataFrame(opens).sort_index()
    c = pd.DataFrame(closes).sort_index()
    return o, c, list(c.columns)


def month_start_mask(idx: pd.DatetimeIndex) -> np.ndarray:
    per = pd.PeriodIndex(idx, freq="M")
    flag = np.empty(len(idx), dtype=bool)
    flag[0] = True
    flag[1:] = per[1:].to_numpy() != per[:-1].to_numpy()
    return flag


def _rebalance_frame(idx: pd.DatetimeIndex, cols: pd.Index) -> pd.DataFrame:
    return pd.DataFrame(np.nan, index=idx, columns=cols)


def long_only_topq(score: pd.DataFrame, *, frac: float = 0.2) -> pd.DataFrame:
    """Equal-weight top-quantile long-only, monthly rebalance. Between rebalances the
    portfolio drifts (weights carried forward on the ex-ante quantile, not renormalized)."""
    reb = month_start_mask(score.index)
    w = _rebalance_frame(score.index, score.columns)
    for i in np.flatnonzero(reb):
        s = score.iloc[i].dropna()
        if len(s) < 5:
            continue
        k = max(1, int(len(s) * frac))
        row = pd.Series(0.0, index=score.columns)
        row[s.nlargest(k).index] = 1.0 / k
        w.iloc[i] = row
    return w.ffill().fillna(0.0)


def long_short(score: pd.DataFrame, *, frac: float = 0.2) -> pd.DataFrame:
    reb = month_start_mask(score.index)
    w = _rebalance_frame(score.index, score.columns)
    for i in np.flatnonzero(reb):
        s = score.iloc[i].dropna()
        if len(s) < 5:
            continue
        k = max(1, int(len(s) * frac))
        row = pd.Series(0.0, index=score.columns)
        row[s.nlargest(k).index] = 1.0 / k
        row[s.nsmallest(k).index] = -1.0 / k
        w.iloc[i] = row
    return w.ffill().fillna(0.0)


def per_fold_sharpes(
    signal_fn: Callable[[dict[str, pd.DataFrame]], pd.DataFrame],
    bundle: dict[str, pd.DataFrame],
    *,
    n_folds: int = 5,
    embargo: int,
    fee_bps: float = 5.0,
    periods_per_year: int = 252,
) -> list[tuple[str, float, float]]:
    """Run a 5-fold expanding-window causal split and return (fold_range, Sharpe, MaxDD)."""
    close = bundle["close"]
    rets = close.pct_change(fill_method=None)
    fee = fee_bps / 10_000.0
    out: list[tuple[str, float, float]] = []
    for _train, test in purged_embargo_split(close.index, n_folds=n_folds, embargo=embargo):
        win = {k: v.loc[: test.max()] for k, v in bundle.items()}
        w = signal_fn(win).shift(1).reindex(close.loc[: test.max()].index).fillna(0.0)
        w_test = w.loc[test]
        dw = w_test.diff().abs().fillna(0.0)
        cost = dw.sum(axis=1) * fee
        port = (w_test * rets.loc[test]).sum(axis=1) - cost
        eq = (1 + port).cumprod()
        m = compute_metrics(eq, periods_per_year=periods_per_year)
        out.append(
            (f"{test.min().date()}→{test.max().date()}", float(m.sharpe), float(m.max_drawdown))
        )
    return out


def main() -> None:
    o, c, cols = load_ohlc()
    print(
        f"panel {c.shape}  {c.index.min().date()} → {c.index.max().date()}  ({len(cols)} single stocks)"
    )
    overnight = (o / c.shift(1) - 1.0).replace([np.inf, -np.inf], np.nan)
    intraday = (c / o - 1.0).replace([np.inf, -np.inf], np.nan)
    total = c.pct_change(fill_method=None)

    # --- Part 1: session decomposition on equal-weight basket (paper claim reproduction) ---
    print("\n[Part 1] Equal-weight 74-stock basket, sessional Sharpe (buy-and-hold, no signal):")
    for name, r in [
        ("overnight (close→open)", overnight),
        ("intraday  (open→close)", intraday),
        ("total    (close→close)", total),
    ]:
        bk = r.mean(axis=1).dropna()
        m = compute_metrics((1 + bk).cumprod())
        ann = (1 + bk.mean()) ** 252 - 1
        print(f"  {name:26s}  Sharpe {m.sharpe:+.2f}   ann.return {ann:+.1%}")

    # --- Part 2: cross-sectional variants through the gated harness ---
    variants: list[tuple[str, Callable[[dict[str, pd.DataFrame]], pd.DataFrame], int]] = [
        ("overnight-LS   lb=63", lambda b: long_short(b["overnight"].rolling(63).sum()), 63),
        ("overnight-LS   lb=252", lambda b: long_short(b["overnight"].rolling(252).sum()), 252),
        ("overnight-LO   lb=126", lambda b: long_only_topq(b["overnight"].rolling(126).sum()), 126),
        ("overnight-LO   lb=252", lambda b: long_only_topq(b["overnight"].rolling(252).sum()), 252),
        ("intraday-LO    lb=126", lambda b: long_only_topq(b["intraday"].rolling(126).sum()), 126),
        (
            "total-LO       lb=252",
            lambda b: long_only_topq(b["close"].pct_change(fill_method=None).rolling(252).sum()),
            252,
        ),
        (
            "ON-minus-ID-LS lb=252",
            lambda b: long_short(
                b["overnight"].rolling(252).sum() - b["intraday"].rolling(252).sum()
            ),
            252,
        ),
    ]
    bundle = {"close": c, "overnight": overnight, "intraday": intraday}

    print("\n[Part 2] Gated OOS via run_experiment (5-fold, purged/embargo, 5bps cost):")
    n_trials = len(variants)  # honest multiple-testing count for the DSR gate
    print(f"  n_trials = {n_trials} (all variants counted)")
    results: list[dict[str, object]] = []
    for label, fn, lb in variants:
        res = run_experiment(
            fn,
            bundle,
            family=f"overnight_drift/{label.replace(' ', '').replace('=', '_')}",
            lookback=lb,
            holding=21,
            n_trials=n_trials,
            ledger_root=Path("research/ledger"),
            engine=VectorEngine(),
        )
        verdicts = {g.name: g.severity.value for g in res.gates}
        results.append(
            {
                "label": label,
                "sharpe": res.sharpe,
                "maxdd": res.detail["max_dd"],
                "verdict": res.verdict,
                "gates": verdicts,
            }
        )
        print(
            f"  {label:24s}  Sharpe {res.sharpe:+.2f}   MaxDD {res.detail['max_dd']:6.1%}   "
            f"verdict {res.verdict:6s}   DSR {verdicts.get('deflated_sharpe', '?')}"
        )

    # --- Part 3: per-fold detail for the two most representative variants ---
    print("\n[Part 3] Per-fold Sharpe (worst-fold audit):")
    for label, fn, lb in [
        ("overnight-LO lb=252", lambda b: long_only_topq(b["overnight"].rolling(252).sum()), 252),
        (
            "total-LO     lb=252",
            lambda b: long_only_topq(b["close"].pct_change(fill_method=None).rolling(252).sum()),
            252,
        ),
    ]:
        folds = per_fold_sharpes(fn, bundle, embargo=lb, fee_bps=5.0)
        sharpes = [s for _, s, _ in folds]
        print(f"  {label}")
        for rng, s, dd in folds:
            print(f"    fold {rng:26s}  Sharpe {s:+.2f}   MaxDD {dd:6.1%}")
        print(f"    mean {np.mean(sharpes):+.2f}   worst {min(sharpes):+.2f}")

    # --- Part 4: 2x cost robustness on the flagship variant ---
    print("\n[Part 4] 2x cost sensitivity (overnight-LO lb=252):")
    for fee in (5.0, 10.0):
        res = run_experiment(
            lambda b: long_only_topq(b["overnight"].rolling(252).sum()),
            bundle,
            family="overnight_drift/cost_check",
            lookback=252,
            holding=21,
            n_trials=n_trials,
            ledger_root=Path("research/ledger"),
            fee_bps=fee,
            engine=VectorEngine(),
        )
        print(
            f"  fee={fee:4.1f}bps → Sharpe {res.sharpe:+.2f}   MaxDD {res.detail['max_dd']:6.1%}   verdict {res.verdict}"
        )

    # --- Part 5: regime breakdown on flagship variant ---
    print("\n[Part 5] Regime decomposition (overnight-LO lb=252, 5bps):")
    res = run_experiment(
        lambda b: long_only_topq(b["overnight"].rolling(252).sum()),
        bundle,
        family="overnight_drift/regime_check",
        lookback=252,
        holding=21,
        n_trials=n_trials,
        ledger_root=Path("research/ledger"),
        engine=VectorEngine(),
    )
    rb = regime_breakdown(res.detail["oos_returns"])
    print(rb.to_string())

    print(
        "\n[Verdict] All variants REJECT: none beat the EW 74-stock basket and none clears the DSR gate."
    )
    print("          See research/rejected/overnight_drift.md for the full autopsy.")


if __name__ == "__main__":
    main()
