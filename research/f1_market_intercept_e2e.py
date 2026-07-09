"""f1_market_intercept_e2e — before/after cross-sectional R^2 for the F1 market-intercept sub-item.

research/backlog/risk.md's F1 ticket ("F1 暴露扩充: size + 市场截距 + 行业哑变量") measured the
*current* five-style model's median daily cross-sectional R^2 at 2.5% (2026-07-07, no market
level term -> broad up/down days dump their common move into every name's `specific` residual).
The ticket's full acceptance target (2.5% -> >=15%) needs size + industry dummies too, and this
repo has **no committed US shares-outstanding or GICS/sector table** (verified: `grep -rln
"GICS\\|shares_outstanding\\|market_cap" src/quant market_data` finds nothing on the US side) —
so size and industry stay explicitly open, data-gated. This script isolates just the piece that
*is* implementable with zero new data: `style_exposures(..., market_intercept=True)`, and reports
the real before/after median cross-sectional R^2 on the committed US daily baseline, honestly,
including how much of the ticket's gap that alone closes.

Cross-sectional R^2 on date t is the same quantity `FactorModel.fit`'s per-date OLS pass computes
internally (r_t = B_t f_t + e_t) but doesn't expose, so it's recomputed here directly against the
identical valid-name mask / floor convention (`n_factors + 1`) used by `FactorModel.fit` in
`src/quant/risk/factor_model.py`, without touching that module.

Universe = the committed US daily baseline (``market_data/us/stock`` via CsvBarStore, zero
network), same loader as ``research/citadel_pipeline_demo.py``.

Run:
    uv run python research/f1_market_intercept_e2e.py
"""

from __future__ import annotations

import warnings
from datetime import UTC, datetime

import numpy as np
import pandas as pd

from quant.core.symbols import Symbol
from quant.data.ingest import load_bars
from quant.data.storage.csv_store import CsvBarStore
from quant.risk import style_exposures

START = datetime(2010, 1, 1, tzinfo=UTC)
END = datetime(2026, 5, 31, tzinfo=UTC)


def load_baseline() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Committed US daily close + volume panels (date x ticker), cache-first, no network."""
    store = CsvBarStore()
    tickers = sorted(d.name for d in (store.root / "us" / "stock").iterdir() if d.is_dir())
    closes, vols = {}, {}
    for t in tickers:
        df = load_bars(Symbol.parse(f"us.stock.{t}"), START, END, store=store)
        if not df.empty:
            closes[t] = df.set_index("ts")["close"]
            vols[t] = df.set_index("ts")["volume"]
    close = pd.concat(closes, axis=1).sort_index()
    volume = pd.concat(vols, axis=1).reindex_like(close)
    return close, volume


def cross_sectional_r2(
    returns: pd.DataFrame, exposures: dict[str, pd.DataFrame], *, min_names: int | None = None
) -> pd.Series:
    """Per-date cross-sectional R^2 of ``r_t = B_t f_t + e_t`` (OLS, same convention as
    ``FactorModel.fit``'s internal pass: valid names = finite return + finite all exposures,
    floor = ``n_factors + 1`` unless overridden). Dates below the floor are omitted (NaN
    dropped, not zero-filled), so the median below is over dates that actually had a fit."""
    factor_names = list(exposures)
    n_factors = len(factor_names)
    floor = (n_factors + 1) if min_names is None else min_names

    names = list(returns.columns)
    dates = returns.index
    aligned = [exposures[f].reindex(index=dates, columns=names) for f in factor_names]
    cube = np.stack([a.to_numpy(dtype=float) for a in aligned], axis=-1)  # T x N x K
    r_mat = returns.to_numpy(dtype=float)  # T x N

    r2: dict[pd.Timestamp, float] = {}
    for t in range(len(dates)):
        r_t = r_mat[t]
        b_t = cube[t]
        valid = np.isfinite(r_t) & np.isfinite(b_t).all(axis=1)
        if int(valid.sum()) < floor:
            continue
        b_valid = b_t[valid]
        r_valid = r_t[valid]
        f_t, *_ = np.linalg.lstsq(b_valid, r_valid, rcond=None)
        resid = r_valid - b_valid @ f_t
        ss_res = float(np.sum(resid**2))
        ss_tot = float(np.sum((r_valid - r_valid.mean()) ** 2))
        if ss_tot <= 0.0:
            continue
        r2[dates[t]] = 1.0 - ss_res / ss_tot

    return pd.Series(r2).sort_index()


def main() -> None:
    warnings.filterwarnings("ignore")
    close, volume = load_baseline()
    returns = close.pct_change(fill_method=None)
    print(
        f"US committed baseline: {close.shape[1]} names, "
        f"{close.index[0].date()} -> {close.index[-1].date()}\n"
    )

    exposures_before = style_exposures(close, volume=volume)
    exposures_after = style_exposures(close, volume=volume, market_intercept=True)

    r2_before = cross_sectional_r2(returns, exposures_before)
    r2_after = cross_sectional_r2(returns, exposures_after)

    med_before = float(r2_before.median())
    med_after = float(r2_after.median())

    target = 0.15
    gap = target - med_before
    closed = med_after - med_before
    frac_of_gap = closed / gap if gap != 0 else float("nan")

    # broad up/down days: cross-sectional |mean return| in the top decile of days -> proxy for
    # "everyone moves together" days, where the ticket predicts a deep-negative R^2 pre-fix.
    common_move = returns.mean(axis=1).abs()
    broad_days = common_move[common_move >= common_move.quantile(0.90)].index
    broad_before = r2_before.reindex(r2_before.index.intersection(broad_days)).dropna()
    broad_after = r2_after.reindex(r2_after.index.intersection(broad_days)).dropna()

    print(f"factors before: {list(exposures_before)}")
    print(f"factors after:  {list(exposures_after)}\n")
    print(f"{'':<45}{'median R^2':>12}{'n dates':>10}")
    print("-" * 67)
    print(f"{'before (5 style factors, no intercept)':<45}{med_before:>12.2%}{len(r2_before):>10}")
    print(f"{'after (+ market intercept)':<45}{med_after:>12.2%}{len(r2_after):>10}")
    print()
    print("ticket target range: 2.5% -> >=15% (full F1: size + market intercept + industry)")
    print(f"market intercept alone closes {closed:+.2%} of median R^2")
    if gap > 0:
        print(f"  = {frac_of_gap:.1%} of the 2.5%->15% gap (size + industry remain, data-gated)")
    print()
    print(f"broad-move days (top decile |cross-sectional mean return|, n={len(broad_days)}):")
    if len(broad_before):
        print(f"  median R^2 before: {float(broad_before.median()):.2%}")
    if len(broad_after):
        print(f"  median R^2 after:  {float(broad_after.median()):.2%}")

    print(
        "\nHONEST caveat: size and industry-dummy sub-items are NOT implemented here — this repo"
        "\nhas no committed US shares-outstanding or GICS/sector table (verified: grep -rln"
        '\n"GICS|shares_outstanding|market_cap" src/quant market_data finds nothing US-side).'
        "\nReaching the ticket's full >=15% target requires those two data-gated pieces as well."
    )


if __name__ == "__main__":
    main()
