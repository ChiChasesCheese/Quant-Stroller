"""zz1000 microcap sleeve + REAL IF/IC/IM index-futures hedge — dual-gate market-neutral (qs-9zt).

The confirmed zz1000 microcap sleeve (``paper_track_zz1000.py`` / ``alpha_zoo_cn.md``: frac=0.1,
monthly, MarketStructure-enforced, excess @10bps Sharpe 1.39) cannot be shorted single-name on
``cn.stock`` — the only route to a deployable market-neutral book is an index-futures short leg.
``research/zz1000_hedged.py`` took a first pass with a SYNTHETIC cap-weighted CSI1000 proxy and a
GUESSED annual basis drag (0/3/6/9%/yr), because at the time this repo had no real futures price
wired through the data layer. It now does (``quant.data.crossasset.cn_futures_continuous``, PR
#209 crossasset panels) — this script replaces the proxy + guess with the REAL IF8888 (CSI300) /
IC8888 (CSI500) / IM8888 (CSI1000) continuous-contract close (roll + basis/贴水 already embedded
in the series — no more guessing), and runs the hedged book through the project's formal dual-gate
machinery instead of a standalone metric dump:

  1. RESEARCH gate — ``run_experiment(market="cn.stock", hedge_cols=(MARKET_HEDGE_COL,))`` per
     instrument: purged-CV OOS + honest CUMULATIVE DSR (real ledger family, not a temp dir — every
     call here persists to ``research/ledger/`` and the next call's DSR is charged the true prior
     count) + **both** CSCV (``probability_of_backtest_overfitting``) and CPCV (``cpcv_pbo``) PBO
     across the {long_only, IF, IC, IM, synth} sweep (does the "best hedge instrument" reverse
     OOS — a legitimate new multi-config sweep this ticket adds honest trials for).
     The gated hedge is DOLLAR-NEUTRAL (``quant.experiment.idiosyncratic.hedge_book`` — short one
     unit of futures notional per unit gross long, no fitted ratio, no peeking — same
     pre-registered convention as the confirmed PR #245 guidance-PEAD/IF8888 precedent).
  2. CAUSAL ROLLING-BETA diagnostic — the ticket's actual deployability ask ("size the hedge by
     the book's causal rolling beta ... report the realized net beta, target ~=0") is a REPORT-ONLY
     overlay on realized returns per ``quant.experiment.market_neutral.rolling_beta_overlay`` /
     ``beta_decompose`` (both already exist, unmodified here) — beta at day t uses only the
     trailing ``BETA_LB``-day window ending at day t-1 (``.shift(1)`` inside the helper), so no
     future information ever prices an earlier hedge. Reported side-by-side with the naive
     dollar-neutral realized beta so the reader sees exactly how much a NON-fitted 1:1 hedge
     misses vs. the causally-fitted one.
  3. EXECUTION gate — ``book_e2e_check(market="cn.stock")`` on the STOCK LEG through
     ``BookNautilusEngine``. This sleeve's stock leg has never run through the CURRENT whole-book
     e2e gate — only the now-RETIRED ``sampled_e2e`` (deleted 2026-07-10). The futures leg is a
     single, deep-liquidity continuous contract with basis/roll already embedded in its close
     series (``cn_futures_continuous``'s docstring); it is NOT itself replayed through
     BookNautilusEngine — no ``cn.futures`` instrument_spec / cost model exists in this repo yet —
     so its P&L is the honestly-charged realized-return overlay on the e2e-verified stock stream.
     Quoted BOTH without and with an assumed futures round-trip commission (CFFEX-scale, ~1bp) —
     the ticket's "if you can't charge it honestly, say so and quote both ways" discipline.

Causality-by-construction (``truncation_invariance_gate`` is known-blind to monthly books —
audit finding qs-owbg, fix in flight elsewhere): every weight at date t uses only data <= t —
the score cache is PIT by construction (frozen, reused, not re-mined), the HOLD-day mask is a
fixed modulo grid, the dollar-neutral hedge weight is a same-day function of the (already-PIT)
long weights, and the rolling-beta diagnostic explicitly shifts its beta by one day. Data-
availability limit stated up front, not buried: IF8888 starts 2010-04-16, IC8888 2015-04-16,
**IM8888 only 2022-07-25** (955 obs at write time) — the CSI1000-matched hedge (the economically
"right" instrument for a zz1000 book) only has ~4 years of real futures history to test against.

    scripts/fornax 'python research/zz1000_futures_hedge_e2e.py'
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import numpy as np
import pandas as pd

from quant.core.cost_model import cost_bps
from quant.core.market_structure import MarketStructure
from quant.core.symbols import Symbol
from quant.data.cn_ashare import cn_panel
from quant.data.crossasset import cn_futures_continuous
from quant.data.sources.cn_stock_src import CNStockSource
from quant.experiment.book_e2e import book_e2e_check
from quant.experiment.harness import ExperimentResult, run_experiment
from quant.experiment.idiosyncratic import MARKET_HEDGE_COL, hedge_book, market_index_close
from quant.experiment.ledger import LedgerRoot
from quant.experiment.market_neutral import ann_sharpe, beta_decompose, rolling_beta_overlay
from quant.experiment.overfitting import cpcv_pbo, probability_of_backtest_overfitting

HOLD, FRAC, GROSS = 21, 0.1, 0.95
PPY = 243  # A-share trading days/yr (matches quant.core.clock for the SSE calendar)
CENTRAL = cost_bps("cn.stock", "central")
BETA_LB = 120  # causal rolling hedge-beta window (matches zz1000_hedged.py precedent)
HEDGE = MARKET_HEDGE_COL
FUT_COMMISSION_BPS = 1.0  # CFFEX-scale round-trip approximation (no cn.futures cost model exists)
LEDGER = LedgerRoot.canonical()
FAMILY = "cn_zz1000_futures_hedge"
OUT = Path("research/paper_track") / "zz1000_futures_hedge"
INSTRUMENTS: dict[str, str | None] = {
    "IF_csi300": "IF8888.CCFX",
    "IC_csi500": "IC8888.CCFX",
    "IM_csi1000": "IM8888.CCFX",
    "synth_eqwt": None,  # data-free proxy (idiosyncratic.market_index_close), no basis/roll
}


def stock_leg() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Frozen zz1000 microcap sleeve (frac=0.1, monthly, MarketStructure-enforced) — reused whole."""
    score = pd.read_parquet(Path("research/data_cache") / "cn_zoo_score_zz1000.parquet")
    score.index = pd.DatetimeIndex(score.index).tz_localize(None)
    close = cn_panel("zz1000").close
    close.index = pd.DatetimeIndex(close.index).tz_localize(None)
    score = score.reindex(index=close.index, columns=close.columns).where(close.notna())
    ms = MarketStructure.from_market("cn.stock")
    keep = pd.Series(np.arange(len(score)) % HOLD == 0, index=score.index)
    n = score.notna().sum(axis=1)
    k = (n * FRAC).clip(lower=1).astype(int)
    w = score.rank(axis=1, ascending=False).le(k, axis=0).astype(float)
    w = w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0) * GROSS
    w = ms.enforce(w.where(keep, np.nan).ffill().fillna(0.0), close)
    start = w.abs().sum(axis=1).gt(0).idxmax()
    return w.loc[start:], close.loc[start:]


def hedge_price(code: str | None, ret_stock: pd.DataFrame, index: pd.DatetimeIndex) -> pd.Series:
    """Real futures continuous close (roll+basis embedded) or the synthetic eq-wt index proxy."""
    if code is None:
        return market_index_close(ret_stock).reindex(index).ffill()
    s = cn_futures_continuous(code)
    idx = pd.DatetimeIndex(s.index)
    s.index = idx.tz_localize(None) if idx.tz is not None else idx
    return s.reindex(s.index.union(index)).sort_index().ffill().reindex(index).rename(HEDGE)


def _dsr(res: ExperimentResult) -> float:
    return next(
        (g.detail.get("prob", float("nan")) for g in res.gates if g.name == "deflated_sharpe"),
        float("nan"),
    )


def main() -> None:
    w_stock, close = stock_leg()
    ret_stock = close.pct_change(fill_method=None)
    print(
        f"zz1000 sleeve: {close.shape[1]} names x {close.shape[0]} days  "
        f"{close.index[0].date()} -> {close.index[-1].date()}  central cost {CENTRAL:.0f}bps",
        flush=True,
    )

    # Causal realized daily return of the FROZEN unhedged stock book — used ONLY to estimate the
    # report-only rolling-beta diagnostic below; never fed back into the gated signal.
    book_gross_ret = (w_stock.shift(1) * ret_stock).sum(axis=1).dropna()

    hedged_panel = hedge_book(w_stock)  # dollar-neutral hedge_cols column: -gross_long, no fitting

    def sig_long(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return w_stock.reindex(index=b["close"].index).fillna(0.0)

    def sig_hedged(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return hedged_panel.reindex(index=b["close"].index).fillna(0.0)

    rows: list[dict[str, object]] = []
    oos_matrix: dict[str, pd.Series] = {}

    res_long = run_experiment(
        sig_long,
        {"close": close},
        family=FAMILY,
        lookback=HOLD,
        holding=HOLD,
        n_trials=1,
        ledger_root=LEDGER,
        market="cn.stock",
        periods_per_year=PPY,
        exp_id=f"{FAMILY}_long_only",
    )
    oos_matrix["long_only"] = res_long.detail["oos_returns"]
    rows.append(
        {
            "book": "long_only",
            "sharpe": round(float(res_long.sharpe), 3),
            "verdict": res_long.verdict,
            "dsr_prob": round(_dsr(res_long), 3),
            "net_exposure": round(float(w_stock.sum(axis=1).mean()), 3),
            "dollar_neutral_realized_beta": float("nan"),
            "rolling_beta_hedged_sharpe": float("nan"),
            "rolling_beta_residual_beta": float("nan"),
            "instrument_history_start": "n/a",
            "instrument_n_days": 0,
        }
    )
    print(f"  long_only  Sharpe {res_long.sharpe:.3f}  verdict={res_long.verdict}", flush=True)

    for label, code in INSTRUMENTS.items():
        price = hedge_price(code, ret_stock, close.index)
        bundle = {"close": pd.concat([close, price], axis=1)}
        res = run_experiment(
            sig_hedged,
            bundle,
            family=FAMILY,
            lookback=HOLD,
            holding=HOLD,
            n_trials=1,
            ledger_root=LEDGER,
            market="cn.stock",
            hedge_cols=(HEDGE,),
            periods_per_year=PPY,
            exp_id=f"{FAMILY}_{label}",
        )
        oos_matrix[label] = res.detail["oos_returns"]

        hedge_ret = price.pct_change(fill_method=None)
        common = book_gross_ret.index.intersection(hedge_ret.dropna().index)
        rb = rolling_beta_overlay(book_gross_ret.loc[common], hedge_ret.loc[common], window=BETA_LB)
        bd_rolling = beta_decompose(rb, hedge_ret.reindex(rb.index).fillna(0.0), PPY)
        bd_dollar = beta_decompose(
            oos_matrix[label], hedge_ret.reindex(oos_matrix[label].index).fillna(0.0), PPY
        )
        hist = hedge_ret.dropna()

        rows.append(
            {
                "book": label,
                "sharpe": round(float(res.sharpe), 3),
                "verdict": res.verdict,
                "dsr_prob": round(_dsr(res), 3),
                "net_exposure": 0.0,  # dollar-neutral by construction (gated config)
                "dollar_neutral_realized_beta": round(bd_dollar["beta"], 3),
                "rolling_beta_hedged_sharpe": round(ann_sharpe(rb, PPY), 3),
                "rolling_beta_residual_beta": round(bd_rolling["beta"], 3),
                "instrument_history_start": str(hist.index.min().date()) if len(hist) else "n/a",
                "instrument_n_days": len(hist),
            }
        )
        print(
            f"  {label:<12} Sharpe {res.sharpe:.3f}  verdict={res.verdict}  "
            f"dollar-neutral realized beta {bd_dollar['beta']:+.3f}  "
            f"rolling-beta hedged Sharpe {ann_sharpe(rb, PPY):.3f}  "
            f"rolling-beta residual beta {bd_rolling['beta']:+.3f}  "
            f"({len(hist)}d from {hist.index.min().date() if len(hist) else 'n/a'})",
            flush=True,
        )

    matrix = pd.DataFrame(oos_matrix).dropna(how="any")
    cscv = probability_of_backtest_overfitting(matrix, n_splits=12)
    cpcv = cpcv_pbo(matrix, n_groups=6, n_test_groups=2, embargo=HOLD)

    tbl = pd.DataFrame(rows)
    print(
        "\n=== research gate — dollar-neutral hedge sweep (n=5 configs, cumulative ledger DSR) ==="
    )
    print(tbl.to_string(index=False))
    print(
        f"\nCSCV PBO={cscv['pbo']:.3f} (n_splits={cscv.get('n_splits', 0)})  "
        f"CPCV PBO={cpcv['pbo']:.3f} (n_splits={cpcv.get('n_splits', 0)}, n_paths={cpcv.get('n_paths', 0)})"
    )

    # ---------------------------------------------------------------- execution gate (book_e2e)
    held = sorted(c for c in w_stock.columns if (w_stock[c] != 0).any())
    print(
        f"\nfetching OHLCV bars for {len(held)} held codes (book_e2e stock-leg execution gate)...",
        flush=True,
    )
    src = CNStockSource()
    start_dt = datetime(2005, 1, 1, tzinfo=UTC)
    end_dt = datetime(2026, 12, 31, tzinfo=UTC)
    bars_by_code: dict[str, pd.DataFrame] = {}
    for i, code in enumerate(held):
        b = src.fetch_bars(Symbol(market="cn", kind="stock", code=code), start_dt, end_dt)
        if not b.empty:
            bars_by_code[code] = b
        if (i + 1) % 50 == 0:
            print(f"  fetched {i + 1}/{len(held)}", flush=True)
    book = book_e2e_check(w_stock, bars_by_code, market="cn.stock", periods_per_year=PPY)
    print(
        f"\nbook_e2e (STOCK LEG ONLY, {len(bars_by_code)}/{len(held)} codes priced): "
        f"vector CAGR {book.vector_cagr:+.2%}  e2e CAGR {book.e2e_cagr:+.2%}  "
        f"gap {book.gap_bps:+.0f}bps/yr  verdict={book.verdict}",
        flush=True,
    )

    # ---------------------------------------------------------- combined market-neutral verdict
    # Best-available deployable hedge = the causal rolling-beta overlay on the e2e-verified stock
    # stream, using the CSI1000-matched instrument if it has enough history, else the widest-
    # history real instrument. Charged both WITHOUT and WITH an assumed futures commission.
    e2e_equity = book.book.equity.copy()
    e2e_idx = pd.DatetimeIndex(e2e_equity.index)
    e2e_equity.index = e2e_idx.tz_localize(None) if e2e_idx.tz is not None else e2e_idx
    e2e_equity = e2e_equity.groupby(e2e_equity.index).last().sort_index()
    e2e_stock_ret = e2e_equity.pct_change(fill_method=None).dropna()
    best_label = "IM_csi1000" if cast(int, rows[3]["instrument_n_days"]) > 250 else "IF_csi300"
    best_code = INSTRUMENTS[best_label]
    assert best_code is not None
    price = hedge_price(best_code, ret_stock, close.index)
    hedge_ret_full = price.pct_change(fill_method=None)
    common2 = e2e_stock_ret.index.intersection(book_gross_ret.index).intersection(
        hedge_ret_full.dropna().index
    )
    combined_rolling = rolling_beta_overlay(
        e2e_stock_ret.loc[common2], hedge_ret_full.loc[common2], window=BETA_LB
    )
    combined_with_comm = (
        combined_rolling - FUT_COMMISSION_BPS / 1e4 / HOLD
    )  # amortized per rebalance
    m_no_comm = ann_sharpe(combined_rolling, PPY)
    m_comm = ann_sharpe(combined_with_comm, PPY)

    research_confirmed = any(
        r["book"] != "long_only"
        and r["verdict"] == "PASS"
        and cast(int, r["instrument_n_days"]) > 250
        for r in rows
    )
    execution_confirmed = book.verdict == "ok"
    confirmed = research_confirmed and execution_confirmed

    print(
        "\n=== combined market-neutral book (e2e stock leg + causal rolling-beta futures overlay) ==="
    )
    print(f"  hedge instrument used: {best_label} ({best_code})")
    print(f"  Sharpe (no futures commission)  = {m_no_comm:.3f}")
    print(f"  Sharpe (+{FUT_COMMISSION_BPS:.1f}bp/roll futures commission) = {m_comm:.3f}")
    print(
        f"\nFINAL VERDICT: research={'PASS' if research_confirmed else 'no PASS w/ >250d instrument history'}"
        f"  execution(book_e2e)={'ok' if execution_confirmed else book.verdict}"
        f"  => {'CONFIRMED' if confirmed else 'NOT CONFIRMED (see caveats)'}"
    )

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "results.json").write_text(
        json.dumps(
            {
                "table": rows,
                "cscv_pbo": cscv,
                "cpcv_pbo": {
                    k: v
                    for k, v in cpcv.items()
                    if k
                    not in (
                        "lambdas",
                        "is_best",
                        "is_sharpe",
                        "oos_sharpe",
                        "path_sharpe",
                        "path_splits",
                        "splits",
                    )
                },
                "book_e2e": {
                    "vector_cagr": book.vector_cagr,
                    "e2e_cagr": book.e2e_cagr,
                    "gap_bps": book.gap_bps,
                    "verdict": book.verdict,
                    "n_codes_priced": len(bars_by_code),
                    "n_codes_held": len(held),
                },
                "combined_book": {
                    "hedge_instrument": best_label,
                    "sharpe_no_commission": m_no_comm,
                    "sharpe_with_commission": m_comm,
                },
                "confirmed": confirmed,
            },
            indent=2,
            default=str,
        )
    )
    print(f"\nwrote {OUT / 'results.json'}")


if __name__ == "__main__":
    main()
