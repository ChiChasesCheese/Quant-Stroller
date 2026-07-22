"""qs-84th book-drill — the composition proof for the three lane-A live-path tickets.

qs-6b3 (A-share board-lot rounding + measured ``cost_profile`` commission), qs-jl1
(``ProtectionManager`` wired onto the book + papertrack paths), and qs-1kr (``TradeDB``
cash/position persistence across ``daily_flow`` calls) each landed with green unit
tests — but nothing proved they COMPOSE on a real promoted book, the exact failure
mode #448's near-silent ProtectionManager regression warned about.

This script takes ``cn_pead_neutral`` (the A-share market-neutral guidance-PEAD
sleeve; PaperTrack line already live under ``research/paper_track/cn_pead_neutral/``)
through the production entrypoint — ``daily_flow(book=..., trade_db_path=...)`` — on
the real spliced jqdata+AkShare panel (fornax-only; reads ``~/dataset`` read-only),
and:

  1. Ticks several real trading days through one ``TradeDB``, proving day N+1
     resumes day N's persisted ``(cash, positions)`` snapshot — not a fresh broker.
  2. Asserts the three lane-A constraints line-by-line: (a) 100-share A-share lot
     rounding actually fires on submitted orders; (b) the charged cost matches
     ``cost_profile("cn.stock").central`` bps end-to-end; (c) a synthetic drawdown
     trips ``ProtectionManager`` and blocks an entry increase through the SAME
     production entrypoint.
  3. Measures execution drift over a recent window: the live ``daily_flow``/
     ``run_track`` path's realized CAGR vs. the vectorized twin at identical
     weights/cost — the ``book_e2e_check`` CAGR-gap convention (``gap_bps =
     (live - vector) * 1e4``). ``book_e2e_check`` itself is not reusable here: its
     ``BookNautilusEngine`` has no notion of this book's synthetic ``INDEX`` hedge
     leg (an IF/IC futures proxy, not a tradable bar series) and its vector twin
     would apply ``MarketStructure.enforce`` and clip the short leg to zero. The
     gap formula is identical; only the engine differs (``run_track`` — proven
     byte-identical to ``daily_flow``'s book path for the same weights/marks/
     manager by ``tests/scheduler/test_daily_book_live.py::
     test_rebalance_book_matches_papertrack_same_weights``).
  4. Attributes the gap to lot rounding / the min-trade-notional rebalance band /
     cost-turnover interaction / protection locks via one-at-a-time ablation.

Run on fornax (jqdata lives there; ``PYTHONPATH=src``):

    scripts/fornax 'python research/qs_84th_book_drill.py --max-codes 120'

Writes a summary next to the book's existing PaperTrack reconcile artifact:
``research/paper_track/cn_pead_neutral/book_drill_qs84th.txt``.
"""

from __future__ import annotations

import argparse
import math
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pandas as pd

import quant.execution.engine as engine_mod
import quant.scheduler.flows.daily as daily_mod
from quant.backtest.metrics import compute_metrics
from quant.core.cost_model import cost_profile
from quant.core.types import OrderStatus
from quant.data.cn_ashare import cn_jqdata_freeze, cn_spliced_close_panel, cn_spliced_guidance
from quant.execution.protections import MaxDrawdownStop, ProtectionManager, default_live_protections
from quant.execution.trade_db import TradeDB
from quant.papertrack.cn_pead import cn_pead_neutral_book, pead_neutral_weights
from quant.papertrack.spec import BookSpec
from quant.papertrack.track import run_track
from quant.scheduler.flows.daily import daily_flow, resolve_book_targets

OUT = Path("research/paper_track/cn_pead_neutral/book_drill_qs84th.txt")
DB_DIR = Path("research/data_cache")


# ---------------------------------------------------------------------------
# Build the real book (same seam cn_papertrack_extend.py uses)
# ---------------------------------------------------------------------------


def build_book(
    universe: str, max_codes: int, frac: float
) -> tuple[BookSpec, dict[str, pd.DataFrame]]:
    today = datetime.now(UTC)
    freeze = cn_jqdata_freeze()
    close = cn_spliced_close_panel(universe, end=today, limit=max_codes or None)
    ew_ret = close.pct_change(fill_method=None).mean(axis=1).fillna(0.0)
    close_h = close.copy()
    close_h["INDEX"] = 100.0 * (1 + ew_ret).cumprod()  # synthetic IF/IC hedge leg
    guidance = cn_spliced_guidance(freeze=freeze)
    weights = pead_neutral_weights(close_h, guidance, frac=frac, index_col="INDEX")
    book = cn_pead_neutral_book(weights, universe=tuple(close_h.columns))
    print(
        f"book={book.name} universe={len(book.universe)} names  "
        f"panel {close_h.index.min().date()} -> {close_h.index.max().date()}  "
        f"(jqdata freeze {freeze.date()})"
    )
    return book, {"close": close_h}


def _is_lot_multiple(qty: float, lot: float = 100.0) -> bool:
    return math.isclose(qty % lot, 0.0, abs_tol=1e-6) or math.isclose(qty % lot, lot, abs_tol=1e-6)


# ---------------------------------------------------------------------------
# Phase 1a+1b — production entrypoint over N real days: persistence + lot/cost
# ---------------------------------------------------------------------------


def phase1_persistence_and_constraints(
    book: BookSpec, panel: dict[str, pd.DataFrame], n_days: int, db_path: Path
) -> dict[str, Any]:
    if db_path.exists():
        db_path.unlink()
    close = panel["close"]
    dates = close.dropna(how="all").index
    days = dates[-n_days:]

    cost_calls: list[tuple[str, str, float | None, float, float]] = []
    orig_resolve_cost = engine_mod._resolve_cost_bps

    def _spy_resolve_cost(
        market_full: str, scenario: str, fee_bps: float | None, notional: float
    ) -> float:
        bps = orig_resolve_cost(market_full, scenario, fee_bps, notional)
        cost_calls.append((market_full, scenario, fee_bps, notional, bps))
        return bps

    equities: list[tuple[pd.Timestamp, float, int]] = []
    with patch.object(engine_mod, "_resolve_cost_bps", _spy_resolve_cost):
        for day in days:
            row = close.loc[day]
            marks = {
                f"cn.stock.{c}": float(row[c])
                for c in close.columns
                if pd.notna(row[c]) and row[c] > 0
            }
            targets = resolve_book_targets(book, panel, day, field="close")
            tw = {} if targets is None else {s.code: w for s, w in targets.items()}
            now = day.to_pydatetime()
            out = daily_flow(
                book=book,
                marks=marks,
                target_weights=tw,
                cash=book.initial_cash,
                run_patrol=False,
                now=now,
                trade_db_path=db_path,
            )
            r = next(x for x in out if x.name == "book-rebalance")
            equities.append((day, float(r.data["equity"]), int(r.data["submitted"])))
            print(
                f"  {day.date()}  equity={r.data['equity']:,.0f}  "
                f"submitted={r.data['submitted']} blocked={r.data['blocked']}"
            )

    db = TradeDB(db_path)
    orders = [o for o in db.orders() if o.status == OrderStatus.FILLED]
    cn_orders = [o for o in orders if str(o.symbol).startswith("cn.stock.")]

    # --- assertion (a): board-lot rounding fires on every filled cn.stock order ---
    lot_violations = [
        (str(o.symbol), o.filled_qty) for o in cn_orders if not _is_lot_multiple(o.filled_qty)
    ]
    assertion_a = len(cn_orders) > 0 and not lot_violations

    # --- assertion (b): charged cost == cost_profile("cn.stock").central, end-to-end ---
    cn_cost_calls = [c for c in cost_calls if c[0] == "cn.stock"]
    central = cost_profile("cn.stock").scenario("central")
    bps_mismatches = [
        (mk, sc, fb, nz, bps)
        for (mk, sc, fb, nz, bps) in cn_cost_calls
        if sc != "central"
        or fb is not None
        or not math.isclose(bps, central.effective_total_bps(nz), rel_tol=1e-9)
    ]
    assertion_b = len(cn_cost_calls) > 0 and not bps_mismatches

    # --- persistence proof: >=2 scheduling days, equity genuinely compounds/moves
    #     with price (not silently reset to `cash` each call) ---
    persisted_ok = len(equities) >= 2 and len({round(e, 2) for _, e, _ in equities}) > 1
    total_submitted = sum(s for _, _, s in equities)

    print(
        f"\nassertion (a) lot rounding    : {'PASS' if assertion_a else 'FAIL'}  "
        f"({len(cn_orders)} cn.stock fills, {len(lot_violations)} off-lot)"
    )
    print(
        f"assertion (b) cost=cost_profile: {'PASS' if assertion_b else 'FAIL'}  "
        f"({len(cn_cost_calls)} cost resolutions, {len(bps_mismatches)} mismatched)"
    )
    print(
        f"persistence ({len(days)} days) : {'PASS' if persisted_ok else 'FAIL'}  "
        f"({total_submitted} orders across the run, equity varies day to day)"
    )

    return {
        "n_days": len(days),
        "n_orders": len(orders),
        "n_cn_orders": len(cn_orders),
        "lot_violations": lot_violations,
        "assertion_a_lot": assertion_a,
        "n_cost_calls": len(cn_cost_calls),
        "bps_mismatches": bps_mismatches,
        "assertion_b_cost": assertion_b,
        "persisted_ok": persisted_ok,
        "equities": equities,
    }


# ---------------------------------------------------------------------------
# Phase 1c — protection: synthetic drawdown must block an entry increase,
# through the SAME production entrypoint (daily_flow(book=, trade_db_path=)).
# ---------------------------------------------------------------------------


def phase1c_protection_blocks_entry(
    book: BookSpec, panel: dict[str, pd.DataFrame], db_path: Path
) -> bool:
    if db_path.exists():
        db_path.unlink()
    close = panel["close"]
    code = next(c for c in book.universe if c != "INDEX")
    base_px = float(close[code].dropna().iloc[-1])

    tiny_mgr = ProtectionManager(
        [MaxDrawdownStop(max_drawdown=0.05, lookback=timedelta(days=30), lock=timedelta(days=3))]
    )
    orig_mgr_fn = daily_mod.flow_protection_manager
    daily_mod.flow_protection_manager = lambda: tiny_mgr
    try:
        spec = replace(
            book,
            name="cn_pead_neutral_protection_probe",
            max_position_pct=0.95,
            max_gross_exposure=1.5,
            expected_fee_bps=0.0,
            slippage_bps=0.0,
        )
        day1 = daily_flow(
            book=spec,
            marks={f"cn.stock.{code}": base_px},
            target_weights={code: 0.90},
            cash=spec.initial_cash,
            run_patrol=False,
            now=datetime(2026, 1, 5, tzinfo=UTC),
            trade_db_path=db_path,
        )
        r1 = next(x for x in day1 if x.name == "book-rebalance")

        crashed_px = base_px * 0.7  # -30% -> a real ~27% equity drawdown at 90% exposure
        day2 = daily_flow(
            book=spec,
            marks={f"cn.stock.{code}": crashed_px},
            target_weights={code: 0.90},
            cash=spec.initial_cash,
            run_patrol=False,
            now=datetime(2026, 1, 6, tzinfo=UTC),
            trade_db_path=db_path,
        )
        r2 = next(x for x in day2 if x.name == "book-rebalance")

        day3 = daily_flow(
            book=spec,
            marks={f"cn.stock.{code}": crashed_px},
            target_weights={code: 0.95},  # increase -> must be locked
            cash=spec.initial_cash,
            run_patrol=False,
            now=datetime(2026, 1, 7, tzinfo=UTC),
            trade_db_path=db_path,
        )
        r3 = next(x for x in day3 if x.name == "book-rebalance")

        pos_key = f"cn.stock.{code}"
        pos_unchanged = math.isclose(
            r3.data["positions"].get(pos_key, 0.0),
            r2.data["positions"].get(pos_key, 0.0),
            abs_tol=1e-6,
        )
        blocked = r3.data["submitted"] == 0 and pos_unchanged
        print(
            f"\nprotection probe ({code}): day1 eq={r1.data['equity']:,.0f} "
            f"day2 eq={r2.data['equity']:,.0f} (drawdown {(1 - r2.data['equity'] / r1.data['equity']):.1%}) "
            f"day3 submitted={r3.data['submitted']} (target increase attempted)"
        )
        print(f"assertion (c) protection on chain: {'PASS' if blocked else 'FAIL'}")
        return bool(blocked)
    finally:
        daily_mod.flow_protection_manager = orig_mgr_fn


# ---------------------------------------------------------------------------
# Phase 2 — drift measurement + one-at-a-time attribution over a recent window
# ---------------------------------------------------------------------------


def _gap_bps(
    book: BookSpec, panel: dict[str, pd.DataFrame], *, manager: ProtectionManager | None
) -> tuple[float, float, float]:
    res = run_track(book, panel=panel, out_root=None, manager=manager)
    live_cagr = float(res.metrics.cagr)
    vec_equity = (1.0 + res.expected_returns).cumprod()
    vec_cagr = float(compute_metrics(vec_equity, periods_per_year=res.periods_per_year).cagr)
    gap_bps = (live_cagr - vec_cagr) * 1e4
    return live_cagr, vec_cagr, gap_bps


def phase2_drift_and_attribution(
    book: BookSpec, panel: dict[str, pd.DataFrame], drift_days: int
) -> dict[str, Any]:
    close = panel["close"]
    window_index = close.dropna(how="all").index[-drift_days:]
    sub_panel = {"close": close.loc[window_index[0] :]}
    print(
        f"\ndrift window: {window_index[0].date()} -> {window_index[-1].date()} "
        f"({len(window_index)} trading days)"
    )

    runs: dict[str, tuple[float, float, float]] = {}
    runs["A_full"] = _gap_bps(book, sub_panel, manager=default_live_protections())
    runs["B_no_protection"] = _gap_bps(book, sub_panel, manager=None)
    runs["C_no_band"] = _gap_bps(
        replace(book, min_trade_notional=0.0), sub_panel, manager=default_live_protections()
    )
    runs["D_no_cost"] = _gap_bps(
        replace(book, expected_fee_bps=0.0), sub_panel, manager=default_live_protections()
    )
    with patch.object(engine_mod, "_lot_size", lambda market_full: 0.0):
        runs["E_no_lot"] = _gap_bps(book, sub_panel, manager=default_live_protections())

    for name, (live_cagr, vec_cagr, gap) in runs.items():
        print(
            f"  {name:18s}: live CAGR {live_cagr:+.2%}  vector CAGR {vec_cagr:+.2%}  gap {gap:+.1f} bps/yr"
        )

    gap_a = runs["A_full"][2]
    attribution = {
        "protection": gap_a - runs["B_no_protection"][2],
        "min_trade_band": gap_a - runs["C_no_band"][2],
        "cost_turnover_interaction": gap_a - runs["D_no_cost"][2],
        "lot_rounding": gap_a - runs["E_no_lot"][2],
    }
    residual = gap_a - sum(attribution.values())

    print(
        f"\nexecution drift (gap_bps, live - vector, book_e2e_check convention): {gap_a:+.1f} bps/yr"
    )
    print("attribution (one-at-a-time ablation, +bps/yr recovered by removing that constraint):")
    for k, v in attribution.items():
        print(f"  {k:26s}: {v:+.1f} bps/yr")
    print(f"  {'residual (interaction)':26s}: {residual:+.1f} bps/yr")

    return {"runs": runs, "gap_bps": gap_a, "attribution": attribution, "residual_bps": residual}


# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="qs-84th book deployment e2e drill (cn_pead_neutral)")
    p.add_argument("--universe", default="hs300+zz500")
    p.add_argument("--max-codes", type=int, default=60)
    p.add_argument("--frac", type=float, default=0.2)
    p.add_argument("--persistence-days", type=int, default=6)
    p.add_argument("--drift-days", type=int, default=500)
    args = p.parse_args(argv)

    DB_DIR.mkdir(parents=True, exist_ok=True)
    book, panel = build_book(args.universe, args.max_codes, args.frac)

    print("\n=== phase 1: production entrypoint (daily_flow(book=, trade_db_path=)) ===")
    p1 = phase1_persistence_and_constraints(
        book, panel, args.persistence_days, DB_DIR / "qs_84th_persistence.db"
    )
    c_ok = phase1c_protection_blocks_entry(book, panel, DB_DIR / "qs_84th_protection.db")

    print("\n=== phase 2: execution drift + attribution ===")
    p2 = phase2_drift_and_attribution(book, panel, args.drift_days)

    lines = [
        f"as_of={datetime.now(UTC).date()}  book={book.name}  qs-84th book-drill",
        f"universe={len(book.universe)} names  persistence_days={p1['n_days']}  "
        f"drift_days={args.drift_days}",
        "",
        "-- constraint assertions --",
        f"(a) lot rounding (100-share, cn.stock): {'PASS' if p1['assertion_a_lot'] else 'FAIL'}  "
        f"({p1['n_cn_orders']} fills, {len(p1['lot_violations'])} off-lot)",
        f"(b) cost == cost_profile('cn.stock').central: {'PASS' if p1['assertion_b_cost'] else 'FAIL'}  "
        f"({p1['n_cost_calls']} resolutions, {len(p1['bps_mismatches'])} mismatched)",
        f"(c) ProtectionManager blocks entry on drawdown: {'PASS' if c_ok else 'FAIL'}",
        f"persistence across >=2 scheduling days: {'PASS' if p1['persisted_ok'] else 'FAIL'}",
        "",
        "-- execution drift (book_e2e_check CAGR-gap convention) --",
        f"gap_bps (live daily_flow/run_track path - vectorized twin, same weights/cost): "
        f"{p2['gap_bps']:+.1f} bps/yr",
        "attribution (one-at-a-time ablation):",
    ]
    for k, v in p2["attribution"].items():
        lines.append(f"  {k}: {v:+.1f} bps/yr")
    lines.append(f"  residual (interaction): {p2['residual_bps']:+.1f} bps/yr")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(lines) + "\n")
    print(f"\nwrote {OUT}")


if __name__ == "__main__":
    main()
