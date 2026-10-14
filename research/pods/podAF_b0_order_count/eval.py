"""Pod AF — podAA's books re-measured on the one-NAV-per-rebalance replay (qs-2ytu.18).

Pre-registration: ``README.md`` (committed before any fornax run). Engine measurement, 0 alpha
trials: no ``run_experiment`` call, no ledger row. The books, weights, bars, capital and cost are
podAA's (``research/pods/podAA_min_ticket/eval.py`` is imported, and its ``twin_view`` /
``nautilus_view`` are reused). The only change vs podAA's clean run is the engine fix in
``quant.backtest.book_engine._replay``.

Judged on cheap500 ``B0``: C1 ``|drag_twin - drag_nautilus| <= 10 bps/yr`` and C2
``|orders_nautilus - orders_twin| / orders_twin <= 2%``. The other book x arm cells are reported only.

``--synthetic`` runs podAA's offline random-walk world (smoke). Without it the script needs
fornax's ``~/dataset`` and the zz1000 score cache.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pandas as pd

HERE = Path(__file__).resolve().parent

# ------------------------------------------------------------------ pre-registered configuration ---
FAMILY = "cn_ew_bench"  # cheap500 = podI2's benchmark basket (execution side only, 0 trials)
N_TRIALS = 0
JUDGED = ("cheap500", "B0")
C1_MAX_GAP_BPS = 10.0
C2_MAX_ORDER_DIFF = 0.02
BOOKS = ("cheap500", "sleeve")
ARMS = ("B0", "L1", "T10k")
BEFORE = HERE.parent / "podAA_min_ticket" / "results_zz1000.json"  # podAA clean run, pre-fix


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


def _cell(twin: dict[str, Any], naut: dict[str, Any]) -> dict[str, float]:
    t, n = int(twin["orders"]), int(naut["orders"])
    return {
        "orders_twin": t,
        "orders_nautilus": n,
        "order_diff": (n - t) / max(t, 1),
        "drag_twin_bps_yr": float(twin["min_fee_drag_bps_yr"]),
        "drag_nautilus_bps_yr": float(naut["min_fee_drag_bps_yr"]),
        "gap_bps_yr": abs(float(twin["min_fee_drag_bps_yr"]) - float(naut["min_fee_drag_bps_yr"])),
    }


def _before() -> dict[str, dict[str, dict[str, float]]]:
    """podAA's pre-fix cells from its committed receipt (empty when not available)."""
    if not BEFORE.exists():
        return {}
    books = json.loads(BEFORE.read_text())["books"]
    return {
        b: {a: _cell(r["twin"], r["nautilus"]) for a, r in books[b]["arms"].items()}
        for b in BOOKS
        if b in books
    }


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
        cells: dict[str, Any] = {}
        for arm in ARMS:
            rule = AA.ARMS[arm]
            t0 = time.perf_counter()
            twin = AA.twin_view(w, bars, rule, capital=capital)
            naut = AA.nautilus_view(w, {c: bars[c] for c in cols}, rule, capital=capital)
            naut.pop("_net_returns", None)
            cell = _cell(twin, naut)
            cell["skipped_by_reason"] = naut["skipped_by_reason"]
            cell["seconds"] = round(time.perf_counter() - t0, 1)
            print(
                f"  {book}/{arm}: orders N={cell['orders_nautilus']} twin={cell['orders_twin']} "
                f"({cell['order_diff']:+.2%}) drag N={cell['drag_nautilus_bps_yr']:.1f} "
                f"twin={cell['drag_twin_bps_yr']:.1f} gap={cell['gap_bps_yr']:.1f} bps/yr "
                f"({cell['seconds']}s)",
                flush=True,
            )
            cells[arm] = cell
        out[book] = {"n_instruments_e2e": len(cols), "arms": cells}
    return out


def judge(books: dict[str, Any]) -> dict[str, Any]:
    book, arm = JUDGED
    cell = books[book]["arms"][arm]
    c1 = bool(cell["gap_bps_yr"] <= C1_MAX_GAP_BPS)
    c2 = bool(abs(cell["order_diff"]) <= C2_MAX_ORDER_DIFF)
    death = None if c1 and c2 else ("C1_drag_gap" if not c1 else "C2_order_diff")
    return {
        "verdict": "PASS" if c1 and c2 else "FAIL",
        "death_cause": death,
        "C1_drag_gap": {"pass": c1, "value_bps_yr": cell["gap_bps_yr"]},
        "C2_order_diff": {"pass": c2, "value": cell["order_diff"]},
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
    result: dict[str, Any] = {
        "pod": "podAF_b0_order_count",
        "ticket": "qs-2ytu.18",
        "follows": "qs-2ytu.10 (podAA, #745)",
        "family": FAMILY,
        "market": AA.MARKET,
        "label": label,
        "commit": _commit(),
        **judge(books),
        "n_trials": N_TRIALS,
        "trial_accounting": "0: engine-fidelity fix + measurement; no run_experiment, no ledger row",
        "capital_cny": capital,
        "cost": {
            "fee_bps_in_engine": AA.FEE_BPS,
            "min_fee_cny_in_engine": AA.MIN_FEE,
            "spread_impact_bps_post_fill": AA.OTHER_BPS,
        },
        "criteria": {
            "judged": list(JUDGED),
            "C1_max_drag_gap_bps_yr": C1_MAX_GAP_BPS,
            "C2_max_order_diff": C2_MAX_ORDER_DIFF,
        },
        "books": books,
        "before_fix_podAA": _before() if label == "zz1000" else {},
    }
    out = HERE / ("results_synthetic.json" if args.synthetic else "results.json")
    out.write_text(json.dumps(result, indent=2, default=str))
    print(json.dumps({k: result[k] for k in ("verdict", "death_cause")}, indent=2))
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
