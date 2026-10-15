"""Pod AI — zero-trial re-judgement of podAA's min-ticket ``OrderRule`` arms (qs-2ytu.21).

Pre-registration: ``README.md`` (committed before the fornax run). podAA (#745, qs-2ytu.10) failed
only on P3 (cheap500 B0 twin-vs-Nautilus drag gap 15.1 > 10 bps/yr); podAF (#755) fixed the
engine-side cause. This script re-runs podAA's pre-registered books x arms on current main
(#745 + #755) by importing ``research/pods/podAA_min_ticket/eval.py`` (never editing it) and
re-applies podAA's own ``judge_book`` / ``verdict`` (P1 drag cut >= 50%, P2 TE vs B0 <= 1%/yr,
P3 engine agreement <= 10 bps/yr for the arm and B0).

Reported, not judged: old (podAA receipt) vs new per criterion; a 2x-cost execution-side net
(every cost leg doubled, from the same fills); podAA's sleeve research gate carried over (the
VectorEngine / ``share_ledger_construct`` path is untouched by #755). No ``run_experiment``, no
ledger rows, 0 trials. The CNY 5 floor is charged once, in-engine (podAA's accounting).

``--synthetic`` runs podAA's offline random-walk world (smoke). Without it the script needs
fornax's ``~/dataset`` and the zz1000 score cache.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics

HERE = Path(__file__).resolve().parent

# ------------------------------------------------------------------ pre-registered configuration ---
FAMILY = "cn_zz1000_futures_hedge"  # podAA's family (sleeve); cheap500 = cn_ew_bench, exec only
N_TRIALS = 0  # re-evaluation of podAA's already-charged arms on a fixed engine
BOOKS = ("cheap500", "sleeve")
BEFORE = HERE.parent / "podAA_min_ticket" / "results_zz1000.json"  # podAA clean run (pre-#755)


def _load_podaa() -> Any:
    path = HERE.parent / "podAA_min_ticket" / "eval.py"
    spec = importlib.util.spec_from_file_location("podAA_eval", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["podAA_eval"] = mod
    spec.loader.exec_module(mod)
    return mod


AA = _load_podaa()
S = AA.S  # podS's loader + book builders, as podAA uses them


@contextmanager
def capture_fills() -> Iterator[dict[str, Any]]:
    """Record the (equity, fills) podAA's views pass to ``_net_equity`` (its only cost step), so
    the 2x-cost net can be built from the same fills without a second engine run. The wrapped
    function's result is returned unchanged."""
    seen: dict[str, Any] = {}
    orig = AA._net_equity

    def _wrapped(equity: pd.Series, fills: pd.DataFrame) -> pd.Series:
        seen["equity"], seen["fills"] = equity, fills
        return orig(equity, fills)

    AA._net_equity = _wrapped
    try:
        yield seen
    finally:
        AA._net_equity = orig


def net_2x(equity: pd.Series, fills: pd.DataFrame) -> pd.Series:
    """2x central cost: podAA's 1x net (engine fee incl. floor + 1x spread/impact) minus one more
    fee leg incl. the CNY 5 floor per ORDER and one more spread+impact leg per fill."""
    net = AA._net_equity(equity, fills)
    if not len(fills):
        return net
    f = fills.assign(_n=fills["qty"].abs() * fills["px"], _ts=pd.to_datetime(fills["ts"]))
    key = f["order"].astype(str) if "order" in f.columns else pd.Series(np.arange(len(f)), f.index)
    orders = f.groupby(key).agg(n=("_n", "sum"), ts=("_ts", "min"))
    orders = orders[orders["n"] > 1.0]
    fee = np.maximum(AA.MIN_FEE, AA.FEE_BPS / 1e4 * orders["n"].to_numpy(dtype=float))
    legs = [
        (pd.DatetimeIndex(orders["ts"]), fee),
        (pd.DatetimeIndex(f["_ts"]), f["_n"].to_numpy(dtype=float) * AA.OTHER_BPS / 1e4),
    ]
    eidx = pd.DatetimeIndex(equity.index)
    extra = np.zeros(len(equity))
    for ts, amt in legs:
        if (ts.tz is None) != (eidx.tz is None):
            ts = ts.tz_localize(None) if ts.tz is not None else ts.tz_localize("UTC")
        locs = np.clip(eidx.searchsorted(ts.to_numpy()), 0, len(equity) - 1)
        np.add.at(extra, locs, amt)
    return net - np.cumsum(extra)


def _te(r: pd.Series, base: pd.Series) -> float:
    d = (r - base.reindex(r.index)).dropna()
    return float(d.std() * np.sqrt(AA.PPY)) if len(d) > 2 else 0.0


def evaluate(data: dict[str, Any], *, n_cheap: int, capital: float) -> dict[str, Any]:
    close, bundle, oos_start = S._prepare(data)
    idx = pd.DatetimeIndex(close.index)
    print(f"panel {close.shape} {idx[0].date()}->{idx[-1].date()} OOS from {oos_start.date()}")

    def sleeve(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return S.sleeve_weights(
            b["score"], b["raw_close"], None,
            frac=AA.FRAC, gross=AA.GROSS, hold=AA.HOLD, capital=capital, lot=int(AA.LOT),
        )  # fmt: skip

    def cheap(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        live = b["close"].notna()
        return S._hold(
            S._equal_weight(S._cheap_basket(b["raw_close"], live, n_cheap)),
            b["close"],
            monthly=True,
        )

    out: dict[str, Any] = {}
    for book, fn in (("cheap500", cheap), ("sleeve", sleeve)):
        target = fn(bundle)
        w_all = S.limit_aware_construct(AA.MARKET)(target, bundle).loc[oos_start:]
        active = [c for c in w_all.columns if (w_all[c].abs() > 0).any()]
        bars = S._e2e_bars(data["ohlcv"], active, pd.Timestamp(oos_start).tz_localize("UTC"))
        cols = [c for c in active if c in bars]
        w = w_all[cols]
        arms: dict[str, dict[str, Any]] = {}
        r2x: dict[str, pd.Series] = {}
        for arm, rule in AA.ARMS.items():
            print(f"[{book}/{arm}] twin + nautilus ({len(cols)} instruments)", flush=True)
            rec: dict[str, Any] = {"rule": rule.__dict__}
            rec["twin"] = AA.twin_view(w, bars, rule, capital=capital)
            with capture_fills() as seen:
                rec["nautilus"] = AA.nautilus_view(
                    w, {c: bars[c] for c in cols}, rule, capital=capital
                )
            n2 = net_2x(seen["equity"], seen["fills"])
            r2x[arm] = n2.pct_change(fill_method=None).dropna()
            rec["cost_2x"] = {
                "net_cagr": AA._cagr(n2),
                "net_sharpe": float(compute_metrics(n2, periods_per_year=AA.PPY).sharpe),
            }
            n, t = rec["nautilus"], rec["twin"]
            print(
                f"  {book}/{arm}: orders N={n['orders']} twin={t['orders']} drag "
                f"N={n['min_fee_drag_bps_yr']:.1f} twin={t['min_fee_drag_bps_yr']:.1f} bps/yr "
                f"netCAGR={n['net_cagr']:+.4%} 2x={rec['cost_2x']['net_cagr']:+.4%} "
                f"denied={n['skipped_by_reason'].get('denied', 0)} ({n['seconds']}s)",
                flush=True,
            )
            arms[arm] = rec
        base_r = arms["B0"]["nautilus"]["_net_returns"]
        for arm, rec in arms.items():
            rec["nautilus"]["te_vs_B0"] = _te(rec["nautilus"].pop("_net_returns"), base_r)
            rec["cost_2x"]["te_vs_B0"] = _te(r2x[arm], r2x["B0"])
        out[book] = {
            "n_instruments_e2e": len(cols),
            "arms": arms,
            "judgement": AA.judge_book(arms, judge_cut=book == AA.HEADLINE_BOOK),
        }
        print(f"  judgement {book}: {json.dumps(out[book]['judgement'], default=str)}", flush=True)
    return out


def _old_new(books: dict[str, Any], before: dict[str, Any]) -> dict[str, Any]:
    """Per book x arm: podAA's value (pre-#755) and the new value of every criterion input."""

    def row(b: dict[str, Any], book: str, arm: str) -> dict[str, Any]:
        rec = b[book]["arms"][arm]
        r: dict[str, Any] = {
            "drag_nautilus_bps_yr": rec["nautilus"]["min_fee_drag_bps_yr"],
            "drag_twin_bps_yr": rec["twin"]["min_fee_drag_bps_yr"],
            "orders_nautilus": rec["nautilus"]["orders"],
            "orders_twin": rec["twin"]["orders"],
            "net_cagr": rec["nautilus"]["net_cagr"],
            "te_vs_B0": rec["nautilus"]["te_vs_B0"],
        }
        if arm != "B0":
            j = b[book]["judgement"][arm]
            r |= {
                "P1_drag_cut": j["P1_drag_cut"]["value"],
                "P1_pass": j["P1_drag_cut"]["pass"],
                "P2_pass": j["P2_te_vs_B0"]["pass"],
                "P3_arm_gap_bps": j["P3_engine_agreement"]["arm_gap_bps"],
                "P3_B0_gap_bps": j["P3_engine_agreement"]["B0_gap_bps"],
                "P3_pass": j["P3_engine_agreement"]["pass"],
                "pass": j["pass"],
            }
        return r

    return {
        book: {
            arm: {
                "old": row(before, book, arm) if before else None,
                "new": row(books, book, arm),
            }
            for arm in AA.ARMS
        }
        for book in BOOKS
    }


def _carried_research_gate(before: dict[str, Any]) -> dict[str, Any]:
    if not before:
        return {}
    return {
        arm: {
            tag: {k: g[k] for k in ("verdict", "oos_sharpe", "failed_gates")}
            for tag, g in rec["research_gate"].items()
        }
        for arm, rec in before["sleeve"]["arms"].items()
    }


def _commit() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], cwd=HERE, capture_output=True, text=True
        ).stdout.strip()
    except OSError:
        return "?"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--synthetic", action="store_true", help="offline random-walk smoke")
    args = ap.parse_args()
    if args.synthetic:
        data, label, n_cheap = S._synthetic(), "synthetic", 60
        capital = 7_200.0 * n_cheap  # podAA's synthetic sizing
    else:
        data, label, n_cheap, capital = S._load_fornax(), "zz1000", AA.N_CHEAP, AA.CAPITAL_CNY
    books = evaluate(data, n_cheap=n_cheap, capital=capital)
    head = AA.verdict(books)
    before = json.loads(BEFORE.read_text())["books"] if label == "zz1000" else {}
    result: dict[str, Any] = {
        "pod": "podAI_rejudge_min_ticket",
        "ticket": "qs-2ytu.21",
        "rejudges": "qs-2ytu.10 (podAA, #745) on #745 + #755 (qs-2ytu.18)",
        "family": FAMILY,
        "market": AA.MARKET,
        "label": label,
        "commit": _commit(),
        "verdict": "ADOPT" if head["verdict"] == "PASS" else "NOT ADOPT",
        "podAA_rule_verdict": head["verdict"],
        "adopted_arm": head["adopted_arm"],
        "death_cause": head["death_cause"],
        "n_trials": N_TRIALS,
        "trial_accounting": (
            "0: re-evaluation of podAA's already-charged arms (L1/T10k in cn_zz1000_futures_hedge "
            "k=16; cheap500 = cn_ew_bench execution variants) on a fixed engine; no "
            "run_experiment, no ledger rows"
        ),
        "capital_cny": capital,
        "cost": {
            "scenario": AA.COST_SCENARIO,
            "fee_bps_in_engine": AA.FEE_BPS,
            "min_fee_cny_in_engine": AA.MIN_FEE,
            "spread_impact_bps_post_fill": AA.OTHER_BPS,
            "floor_charged": "once, in-engine (podAA accounting; drag is a reported statistic)",
            "cost_2x": "fee incl. floor charged once more per order + 2x spread/impact per fill",
        },
        "criteria": {
            "P1_min_drag_cut": AA.P1_MIN_DRAG_CUT,
            "P2_max_te": AA.P2_MAX_TE,
            "P3_max_engine_gap_bps": AA.P3_MAX_GAP_BPS,
            "headline_book": AA.HEADLINE_BOOK,
            "arm_order": list(AA.ARM_ORDER),
        },
        "books": books,
        "old_vs_new": _old_new(books, before),
        "research_gate_carried_over_from_podAA": _carried_research_gate(before),
    }
    out = HERE / ("results_synthetic.json" if args.synthetic else "results.json")
    out.write_text(json.dumps(result, indent=2, default=str))
    print(json.dumps({k: result[k] for k in ("verdict", "adopted_arm", "death_cause")}, indent=2))
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
