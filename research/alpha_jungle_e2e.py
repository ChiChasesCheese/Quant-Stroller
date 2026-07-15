"""Gate the six Alpha-Jungle paper-seed alphas through run_experiment on real data.

Source: Shi et al., *Navigating the Alpha Jungle* (AAAI2026, arXiv:2505.11122). The six
formulas in :data:`quant.alpha.alpha_jungle.ALPHA_JUNGLE_SEEDS` are alphas the paper's
LLM+MCTS framework mined on CSI300/CSI1000. This script runs each through OUR anti-self-
deception gate (purged-CV / DSR / PBO) so we get an honest verdict, not the paper's.

Two markets:

* ``cn`` (**the paper's own market**, fornax-only): real A-share panels via
  ``cn_ohlcv_panels`` — survivorship-free, ``pre_close``-adjusted, PIT-masked, with a REAL
  ``vwap`` field (not a proxy). Long-only book + ``MarketStructure`` (T+1 / ±10% / no single-
  stock short) so the gate is faithful to A-share tradability. CSI300≈``hs300``,
  CSI1000≈``zz1000``. This is the run that actually reproduces the paper's setting.

      scripts/fornax 'python research/alpha_jungle_e2e.py cn hs300+zz1000'

* ``us`` (offline, runs anywhere): a ~80-name US large-cap basket via the ``CsvBarStore``
  baseline cache (EODHD-provisioned once, then zero-network), vwap = (H+L+C)/3 proxy. This is
  a cross-regime travel test, NOT a reproduction — expect REJECT (US large-cap is the wrong
  regime for CN small/mid-cap-mined alphas).

      uv run --extra dev --extra backtest --extra app python research/alpha_jungle_e2e.py us

n_trials counts all six as one search family (DSR pays for the whole battery).
"""

from __future__ import annotations

import sys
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
HOLDING = 21  # ~monthly, matches panel_signal's monthly rebalance


def load_us_bundle() -> dict[str, pd.DataFrame]:
    """US large-cap OHLCV panels via the offline baseline cache (EODHD -> CsvBarStore)."""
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
    out = {k: pd.DataFrame(v).reindex(index=close.index, columns=cols) for k, v in fields.items()}
    for k in ("open", "high", "low", "close"):  # micro-cap split-artifact guard
        out[k] = out[k].where(out[k] >= 5.0)
    return out


def load_cn_bundle(universe: str) -> dict[str, pd.DataFrame]:
    """Real A-share OHLCV(+vwap) panels — the paper's own market (fornax-only)."""
    from quant.data.cn_ashare import cn_ohlcv_panels

    return cn_ohlcv_panels(universe)


def main() -> None:
    market = sys.argv[1] if len(sys.argv) > 1 else "us"
    if market == "cn":
        universe = sys.argv[2] if len(sys.argv) > 2 else "hs300+zz1000"
        bundle = load_cn_bundle(universe)
        run_market, long_short, label = "cn.stock", False, f"CN {universe}"
        from quant.core.market_structure import MarketStructure

        construct = MarketStructure.from_market("cn.stock").as_construct()
    else:
        bundle = load_us_bundle()
        run_market, long_short, label = "us.stock", True, "US large-cap (offline)"
        construct = None

    close = bundle["close"]
    print(
        f"[data] {label}: {close.shape[1]} names x {close.shape[0]} sessions "
        f"({close.index.min().date()} -> {close.index.max().date()})  "
        f"vwap={'real' if market == 'cn' else 'proxy (H+L+C)/3'}\n"
    )
    # forward HOLDING-day return, the horizon the book rebalances on (observable at t+1 onward).
    fwd = close.pct_change(HOLDING, fill_method=None).shift(-HOLDING)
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
        signal_fn = panel_signal(factor, frac=0.2, long_short=long_short)
        res = run_experiment(
            signal_fn,
            {"close": close},
            family=name,  # seed keys already carry the ``aj_`` namespace prefix
            lookback=HOLDING,
            holding=HOLDING,
            n_trials=n_trials,
            ledger_root=LEDGER,
            market=run_market,
            construct=construct,
            exp_id=f"{name}_{market}",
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
            f"\nbest by Sharpe: {best[0]} (sharpe {best[2]:+.2f}, rankIC {best[3]:+.4f}, {best[1]})."
        )
        if market == "cn":
            print(
                "This is the paper's own market (CSI300≈hs300 / CSI1000≈zz1000). Compare rankIC\n"
                "against the paper's ~0.05; long-only book + A-share T+1/±10%/no-short constraints."
            )
        else:
            print(
                "US large-cap is out-of-regime for these CN small/mid-cap-mined alphas; run\n"
                "`... cn hs300+zz1000` on fornax to reproduce the paper's actual setting."
            )


if __name__ == "__main__":
    main()
