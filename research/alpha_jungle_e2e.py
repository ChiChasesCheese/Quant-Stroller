"""Gate the six Alpha-Jungle paper-seed alphas through run_experiment on real data.

Source: Shi et al., *Navigating the Alpha Jungle* (AAAI2026, arXiv:2505.11122). The six
formulas in :data:`quant.alpha.alpha_jungle.ALPHA_JUNGLE_SEEDS` are alphas the paper's
LLM+MCTS framework mined on CSI300/CSI1000. This script runs each through OUR anti-self-
deception gate (purged-CV / DSR / PBO) so we get an honest verdict, not the paper's.

Data reality: the paper's market is Chinese A-shares, which we cannot read off-fornax. This
runs on a ~80-name US large-cap basket via the offline ``CsvBarStore`` baseline cache
(provisioned from EODHD once, then zero-network). So this tests the *machinery and whether
these specific formulas travel to US large-caps* — NOT a reproduction of the paper's CN
numbers. A REJECT is a perfectly honest outcome (US large-cap is the wrong regime for
small-cap-mined alphas); the point is that the module drives the full gated pipeline on real
prices. n_trials counts all six as one search family (DSR pays for the whole battery).

    uv run --extra dev --extra backtest --extra app python research/alpha_jungle_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.alpha.alpha_jungle import ALPHA_JUNGLE_SEEDS, evaluate
from quant.core.symbols import Symbol
from quant.data.ingest import load_bars
from quant.data.provision import ensure_remote_baseline
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.vault_gate import panel_signal
from quant.model.combine import rank_ic

# A liquid US large-cap basket present in the baseline universe manifest.
SYMBOLS = [
    "AAPL",
    "ABT",
    "ACN",
    "ADBE",
    "AMD",
    "AMGN",
    "AMZN",
    "AXP",
    "BA",
    "BAC",
    "BLK",
    "BMY",
    "C",
    "CAT",
    "CL",
    "CMCSA",
    "COP",
    "COST",
    "CRM",
    "CSCO",
    "CVX",
    "DE",
    "DHR",
    "DIS",
    "DUK",
    "GILD",
    "GOOGL",
    "GS",
    "HD",
    "HON",
    "IBM",
    "INTC",
    "JNJ",
    "JPM",
    "KO",
    "LLY",
    "LMT",
    "LOW",
    "MA",
    "MCD",
    "MDT",
    "META",
    "MO",
    "MRK",
    "MS",
    "MSFT",
    "NEE",
    "NFLX",
    "NKE",
    "NVDA",
    "ORCL",
    "PEP",
    "PFE",
    "PG",
    "PNC",
    "QCOM",
    "RTX",
    "SBUX",
    "SCHW",
    "SLB",
    "SO",
    "SPGI",
    "T",
    "TMO",
    "TXN",
    "UNH",
    "UNP",
    "UPS",
    "USB",
    "V",
    "VZ",
    "WFC",
    "WMT",
    "XOM",
]
START = datetime(2010, 1, 1, tzinfo=UTC)
END = datetime(2024, 11, 30, tzinfo=UTC)
MIN_BARS = 252
LEDGER = Path(__file__).resolve().parent / "ledger"


def load_bundle() -> dict[str, pd.DataFrame]:
    """Aligned OHLCV panels for the basket via the offline baseline cache.

    Provisions the ~80 names from EODHD into the gitignored CsvBarStore cache (incremental —
    a covered window fetches nothing), then reads them back offline into wide panels."""
    universe = [{"code": c, "start": "2004-01-01"} for c in SYMBOLS]
    ensure_remote_baseline(universe=universe, end=END)
    store = CsvBarStore()
    fields: dict[str, dict[str, pd.Series]] = {
        k: {} for k in ("open", "high", "low", "close", "volume")
    }
    for code in SYMBOLS:
        try:
            df = load_bars(Symbol.parse(f"us.stock.{code}"), START, END, store=store)
        except Exception:
            continue
        if len(df) < MIN_BARS:
            continue
        s = df.set_index("ts")
        for k in fields:
            fields[k][code] = s[k]
    close = pd.DataFrame(fields["close"]).sort_index()
    cols = close.columns[close.notna().sum() >= MIN_BARS]
    out = {}
    for k, series in fields.items():
        panel = pd.DataFrame(series).reindex(index=close.index, columns=cols)
        out[k] = panel
    # micro-cap split-artifact guard on prices
    for k in ("open", "high", "low", "close"):
        out[k] = out[k].where(out[k] >= 5.0)
    return out


def main() -> None:
    bundle = load_bundle()
    close = bundle["close"]
    print(
        f"[data] offline US basket: {close.shape[1]} names x {close.shape[0]} sessions "
        f"({close.index.min().date()} -> {close.index.max().date()})\n"
    )
    # forward 21d return, the horizon the book rebalances on (observable at t+1 onward).
    fwd = close.pct_change(21, fill_method=None).shift(-21)
    n_trials = len(ALPHA_JUNGLE_SEEDS)  # DSR pays for the whole six-alpha battery
    print(f"{'alpha':22s} {'verdict':8s} {'sharpe':>7s} {'rankIC':>7s} {'IC_IR':>6s}  formula")
    print("-" * 108)
    results = []
    for name, formula in ALPHA_JUNGLE_SEEDS.items():
        try:
            factor = evaluate(formula, bundle)
        except Exception as exc:
            print(
                f"{name:22s} {'SKIP':8s} {'--':>7s} {'--':>7s} {'--':>6s}  {type(exc).__name__}: {exc}"
            )
            continue
        if not np.isfinite(factor.to_numpy()).any():
            print(f"{name:22s} {'SKIP':8s} {'--':>7s} {'--':>7s} {'--':>6s}  all-NaN factor")
            continue
        ic = rank_ic(factor.where(close.notna()), fwd)
        ic_mean = float(ic.mean())
        ic_ir = ic_mean / (float(ic.std()) + 1e-12)
        signal_fn = panel_signal(factor, frac=0.2, long_short=True)
        res = run_experiment(
            signal_fn,
            {"close": close},
            family=name,  # seed keys already carry the ``aj_`` namespace prefix
            lookback=21,
            holding=21,
            n_trials=n_trials,
            ledger_root=LEDGER,
            market="us.stock",
            exp_id=f"{name}_us",
            use_ledger_trials=False,
            stack="alpha",
        )
        results.append((name, res.verdict, res.sharpe, ic_mean, ic_ir))
        print(
            f"{name:22s} {res.verdict:8s} {res.sharpe:>+7.2f} {ic_mean:>+7.4f} {ic_ir:>+6.2f}  {formula}"
        )
    print("-" * 108)
    if results:
        best = max(results, key=lambda r: r[2])
        print(
            f"\nbest by Sharpe: {best[0]} (sharpe {best[2]:+.2f}, rankIC {best[3]:+.4f}, {best[1]}).\n"
            "Verdicts are honest US-large-cap out-of-regime results, not the paper's CN numbers.\n"
            "The paper reports rankIC ~0.05 on CSI1000; a |rankIC| here near 0 = the signal does\n"
            "not travel to US large-caps (expected: mined on CN small/mid-cap)."
        )


if __name__ == "__main__":
    main()
