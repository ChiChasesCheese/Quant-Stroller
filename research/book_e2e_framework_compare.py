"""Framework before/after: sampled per-leg proxy vs whole-book Nautilus, on real data.

The book-portfolio framework round (2026-07-10) replaced the sampled execution proxy
(`quant.experiment.sampled_e2e`, one $1M leg at a time) with a whole-book event run
(`quant.experiment.book_e2e` / `BookNautilusEngine`: shared cash account, board lots,
MarketStructure constraints). This script runs THREE existing strategies on the
committed `market_data/` baseline (offline) through BOTH paths and archives the
numbers the /dataviz report reads:

- vectorized book (research convention) — the unchanged "before" baseline;
- OLD gate: sampled_e2e per-leg gaps (median + gross-weighted, $1M per leg);
- NEW gate: whole-book gap at deployment scale ($0.5M) and at $10M (granularity-free),
  so gap($0.5M) - gap($10M) isolates the integer-share/lot effect the old proxy
  could not see;
- CN what-if: the same book under cn.stock structural config (lot 100, no-short,
  ±10% limit, 2.5bps) — proving the constraint layer binds the book end to end.

Run:  uv run python -m research.book_e2e_framework_compare
Output: research/book_e2e_framework_compare.json (data zone, committed)
"""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.alpha.cross_section import _month_start, low_vol_long, monthly_long
from quant.core.symbols import Symbol
from quant.data.ingest import load_bars
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.book_e2e import book_e2e_check, vector_book_cagr
from quant.experiment.sampled_e2e import sampled_e2e_check

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "research" / "book_e2e_framework_compare.json"

# 24 liquid committed-baseline names across sectors — big enough for a real
# cross-sectional book, small enough for a fast offline run.
UNIVERSE = [
    "AAPL",
    "MSFT",
    "GOOGL",
    "AMZN",
    "META",
    "NVDA",
    "AMD",
    "CRM",
    "JPM",
    "BAC",
    "GS",
    "AXP",
    "UNH",
    "JNJ",
    "PFE",
    "ABT",
    "XOM",
    "CVX",
    "CAT",
    "DE",
    "COST",
    "WMT",
    "DIS",
    "HD",
]
START = datetime(2016, 1, 1, tzinfo=UTC)
END = datetime(2026, 6, 1, tzinfo=UTC)  # inside the committed envelope: zero network
FEE_BPS = 1.0  # us.stock taker_bps — one cost basis for every path


def _bars() -> dict[str, pd.DataFrame]:
    store = CsvBarStore()
    out: dict[str, pd.DataFrame] = {}
    for code in UNIVERSE:
        df = load_bars(Symbol.parse(f"us.stock.{code}"), START, END, store=store)
        if len(df) > 2000:
            out[code] = df
    return out


def _close(bars: dict[str, pd.DataFrame]) -> pd.DataFrame:
    close = pd.DataFrame({c: b.set_index("ts")["close"] for c, b in bars.items()})
    close.index = pd.DatetimeIndex(close.index).tz_localize(None)
    return close.sort_index()


def _month_starts(idx: pd.DatetimeIndex) -> pd.DatetimeIndex:
    # positional month-boundary flag (quant.alpha.cross_section) — NOT PeriodIndex.shift,
    # which shifts by month *value* and marks every row a boundary
    return idx[_month_start(idx)]


def _strategies(
    close: pd.DataFrame,
) -> dict[str, tuple[pd.DataFrame, pd.DatetimeIndex | None]]:
    # 12-1 momentum: cumulative return from t-252 to t-21 (skip the reversal month)
    mom_12_1 = close.pct_change(231, fill_method=None).shift(21)
    idx = pd.DatetimeIndex(close.index)
    return {
        # constant panel never "changes" — an explicit monthly schedule resets drift
        "equal_weight": (
            pd.DataFrame(1.0 / close.shape[1], index=close.index, columns=close.columns),
            _month_starts(idx),
        ),
        "low_vol": (low_vol_long(close, lookback=60, frac=0.2), None),
        "momentum_12_1": (monthly_long(mom_12_1, frac=0.2), None),
    }


def _sample_equity(eq: pd.Series, n: int = 130) -> list[list[object]]:
    step = max(1, len(eq) // n)
    s = eq.iloc[::step] / eq.iloc[0]
    return [[str(pd.Timestamp(t).date()), round(float(v), 5)] for t, v in s.items()]


def main() -> None:
    bars = _bars()
    close = _close(bars)
    print(f"universe: {len(bars)} names, {close.index[0].date()} -> {close.index[-1].date()}")

    results: dict[str, object] = {
        "meta": {
            "generated": datetime.now(tz=UTC).isoformat(timespec="seconds"),
            "universe": sorted(bars),
            "span": [str(close.index[0].date()), str(close.index[-1].date())],
            "fee_bps": FEE_BPS,
            "bars_total": int(sum(len(b) for b in bars.values())),
        }
    }

    strategies = {}
    for name, (w, schedule) in _strategies(close).items():
        print(f"== {name}")
        entry: dict[str, object] = {}

        # BEFORE (unchanged): the vectorized research book
        vec_cagr = vector_book_cagr(w, close, fee_bps=FEE_BPS, periods_per_year=252)
        entry["vector_cagr"] = vec_cagr

        # BEFORE (old gate): sampled per-leg proxy, $1M per leg
        t0 = time.perf_counter()
        old = sampled_e2e_check(w, bars, top=5, fee_bps=FEE_BPS)
        entry["old_sampled"] = {
            "median_gap_bps": old.median_gap_bps,
            "book_gap_bps": old.book_gap_bps,
            "verdict": old.verdict,
            "legs": len(old.table),
            "seconds": round(time.perf_counter() - t0, 1),
        }

        # AFTER (new gate): whole book, deployment scale + granularity-free scale
        new_entry: dict[str, dict[str, object]] = {}
        for label, balance in (("500k", 500_000.0), ("10m", 10_000_000.0)):
            t0 = time.perf_counter()
            res = book_e2e_check(
                w,
                bars,
                market="us.stock",
                fee_bps=FEE_BPS,
                starting_balance=balance,
                rebalance_on=schedule,
            )
            new_entry[label] = {
                "gap_bps": res.gap_bps,
                "e2e_cagr": res.e2e_cagr,
                "verdict": res.verdict,
                "fills": len(res.book.fills),
                "skipped_lot": int((res.book.skipped["reason"] == "lot").sum()),
                "lot_truncated_notional": res.book.constraints.get("lot_truncated_notional", 0.0),
                "seconds": round(time.perf_counter() - t0, 1),
            }
            if label == "500k":
                entry["equity_book_500k"] = _sample_equity(res.book.equity)
        entry["new_whole_book"] = new_entry
        gap_500k = float(new_entry["500k"]["gap_bps"])  # type: ignore[arg-type]
        gap_10m = float(new_entry["10m"]["gap_bps"])  # type: ignore[arg-type]
        entry["granularity_bps"] = gap_500k - gap_10m

        # CN what-if: same book under A-share structural config
        cn = book_e2e_check(
            w, bars, market="cn.stock", starting_balance=500_000.0, rebalance_on=schedule
        )
        entry["cn_whatif"] = {
            "gap_bps": cn.gap_bps,
            "verdict": cn.verdict,
            "fills": len(cn.book.fills),
            "skipped_lot": int((cn.book.skipped["reason"] == "lot").sum()),
            "skipped_price_limit": int((cn.book.skipped["reason"] == "price_limit").sum()),
            "short_gross_clipped": cn.book.constraints.get("short_gross_clipped", 0.0),
            "lot_truncated_notional": cn.book.constraints.get("lot_truncated_notional", 0.0),
        }

        # vector equity for the overlay chart
        ret = close.pct_change(fill_method=None).fillna(0.0)
        wa = w.reindex(index=close.index).fillna(0.0)
        turn = (wa - wa.shift(1, fill_value=0.0)).abs().sum(axis=1)
        net = (wa.shift(1, fill_value=0.0) * ret).sum(axis=1) - turn * FEE_BPS / 1e4
        entry["equity_vector"] = _sample_equity((1.0 + net).cumprod())

        strategies[name] = entry
        print(
            f"   vector={vec_cagr:+.2%}  old(median/book)={old.median_gap_bps:+.0f}/"
            f"{old.book_gap_bps:+.0f}bps  new(0.5M/10M)={gap_500k:+.0f}/{gap_10m:+.0f}bps"
            f"  granularity={gap_500k - gap_10m:+.0f}bps"
        )

    results["strategies"] = strategies
    OUT.write_text(json.dumps(results, indent=1))
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
