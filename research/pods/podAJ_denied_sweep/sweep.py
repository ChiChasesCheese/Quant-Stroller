"""podAJ (qs-2ytu.22): denied-order and engine-vintage sweep over every committed book_e2e receipt.

Offline. It reads only committed files: other pods' ``results_*.json`` and this pod's
``results_rerun_*.json``. ``git`` is used only to check each receipt's engine vintage against
merge order on main. It writes ``results_sweep.json`` and prints the README tables.

Zero alpha trials: no ``run_experiment`` call, no ledger row.

    uv run python research/pods/podAJ_denied_sweep/sweep.py
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
PODS = HERE.parent
REPO = PODS.parent.parent

FIX_745 = "bcc520e9"  # qs-m7rp (order-rate denials) + qs-qhxw (in-engine min_fee)
FIX_755 = "28c88560"  # qs-2ytu.18 (one NAV per rebalance ts in _BookReplay)
DENIAL_REASONS = ("denied", "rejected", "risk_denied")
NAUTILUS_SUBMIT_CAP = 100  # orders per bar before qs-m7rp's throttle denies the rest


@dataclass
class Receipt:
    """One committed results file that ran a book through BookNautilusEngine."""

    pod: str
    file: str
    pr: str
    vintage: str  # V0 pre-#745 / V1 #745 only / V2 #745+#755
    vintage_source: str  # "merge order" or the README line that names the run commit
    judged: bool  # does a verdict rest on this receipt?
    max_orders_per_bar: str  # structural bound from the book's construction
    note: str = ""
    cells: list[dict[str, Any]] = field(default_factory=list)
    denied: int | None = None
    fills: int | None = None
    denied_share: float | None = None  # over every engine run in the receipt
    max_cell_share: float | None = None  # worst single book x arm x capital x window
    vintage_check: str = ""


# Every receipt with a BookNautilusEngine arm (README "Scope"). Synthetic receipts are not listed:
# they are smoke tests and nothing is judged on them.
RECEIPTS: list[Receipt] = [
    Receipt(
        "podI2_lockup_v2",
        "results_zz1000.json",
        "#729",
        "V0",
        "merge order",
        True,
        "500 (cheap500: 500 names, monthly)",
    ),
    Receipt(
        "podS_mincomm_band",
        "results_zz1000.json",
        "#732",
        "V0",
        "merge order",
        True,
        "~100 sleeve / 500 cheap500",
    ),
    Receipt(
        "podR_ic_basis",
        "results_exec_e2e.json",
        "#736",
        "V0",
        "merge order",
        True,
        "2 (one IC contract held; a roll closes one and opens the next)",
    ),
    Receipt(
        "podW_ic_sizing",
        "results_exec_mixed.json",
        "#739",
        "V0",
        "merge order",
        True,
        "3 (IC roll pair + 510500)",
    ),
    Receipt(
        "podX_ic_regate",
        "results_exec_regate.json",
        "#741",
        "V0",
        "merge order",
        True,
        "3 (IC roll pair + 510500)",
    ),
    Receipt(
        "podAD_pension_exec",
        "results_exec_gate.json",
        "#751",
        "V0",
        "merge order",
        True,
        "8 (8 ETF legs)",
        note="#751 merged 18:48 PDT, 40 min before #745; gate ran locally at 32ab5550",
    ),
    Receipt(
        "podAA_min_ticket",
        "results_zz1000_confounded.json",
        "#745",
        "V0",
        "podAA README: first run hit qs-m7rp (fixed later in the same PR)",
        False,
        "~100 sleeve / 500 cheap500",
        note="kept as evidence; superseded inside #745 by the clean run",
    ),
    Receipt(
        "podAA_min_ticket",
        "results_zz1000.json",
        "#745",
        "V1",
        "podAA README: clean run at fornax 3c61d89d (qs-m7rp fixed, pre-#755)",
        True,
        "~100 sleeve / 500 cheap500",
        note="FAIL on P3 (B0 twin gap 15.1); re-judge on V2 = qs-2ytu.21 (open)",
    ),
    Receipt(
        "podAF_b0_order_count",
        "results_zz1000.json",
        "#755",
        "V2",
        "podAF README: fornax 4b1b47ff carries the #755 fix",
        True,
        "~100 sleeve / 500 cheap500",
    ),
    Receipt(
        "podAG_rejudge",
        "results_zz1000_pre755.json",
        "#754",
        "V1",
        "podAG README: fornax e4762962 = f9f0258d (+#745, -#755)",
        False,
        "~100 sleeve / 500 cheap500",
        note="receipt only, not judged (PM rule)",
    ),
    Receipt(
        "podAG_rejudge",
        "results_zz1000.json",
        "#754",
        "V2",
        "podAG README: fornax 4ac859ca = 28c88560 + pod",
        True,
        "~100 sleeve / 500 cheap500",
    ),
]


# ---------------------------------------------------------------------------- extraction --
def _fill_count(node: dict[str, Any]) -> int | None:
    # podAF stores Nautilus *orders* (fills grouped by order id) instead of fills
    for k in ("fills", "n_fills", "orders_nautilus"):
        if isinstance(node.get(k), int):
            return int(node[k])
    if isinstance(node.get("n_fills_futures"), int) and isinstance(node.get("n_fills_etf"), int):
        return int(node["n_fills_futures"]) + int(node["n_fills_etf"])
    return None


def cells(obj: Any, path: str = "") -> list[dict[str, Any]]:
    """Every engine run inside a receipt: a dict carrying a full skip-reason value-count dict
    (``skipped`` / ``skipped_by_reason``). A run that stored its reason value-counts recorded every
    reason it saw, so a missing ``denied`` key is a recorded 0 (README "Measurement")."""
    out: list[dict[str, Any]] = []
    if isinstance(obj, dict):
        sk = next(
            (obj[k] for k in ("skipped_by_reason", "skipped") if isinstance(obj.get(k), dict)),
            None,
        )
        if sk is not None:
            out.append(
                {
                    "path": path or "/",
                    "fills": _fill_count(obj),
                    "denied": int(sum(int(sk.get(r, 0)) for r in DENIAL_REASONS)),
                    "skipped": {str(k): int(v) for k, v in sk.items()},
                }
            )
        for k, v in obj.items():
            if k in ("skipped_by_reason", "skipped"):
                continue
            out.extend(cells(v, f"{path}/{k}"))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out.extend(cells(v, f"{path}[{i}]"))
    return out


def _git(*args: str) -> str:
    r = subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def _contains(commit: str, fix: str) -> bool | None:
    if not commit:
        return None
    r = subprocess.run(
        ["git", "merge-base", "--is-ancestor", fix, commit], cwd=REPO, capture_output=True
    )
    return r.returncode == 0 if r.returncode in (0, 1) else None


def vintage_check(rec: Receipt) -> str:
    """The receipt's adding commit on main vs the two fixes. Merge order is only an upper bound
    on the engine: a receipt produced inside a fixing PR (podAA #745, podAF #755) or run before a
    fix merged but committed after it (podAG's pre-#755 run) takes its vintage from the run
    commit its README names."""
    rel = f"research/pods/{rec.pod}/{rec.file}"
    added = _git("log", "--diff-filter=A", "--format=%h", "--", rel).splitlines()
    touched = _git("log", "--format=%h", "--", rel).splitlines()
    if not added:
        return "git history unavailable (shallow clone?)"
    first = added[-1]
    has745, has755 = _contains(first, FIX_745), _contains(first, FIX_755)
    by_merge = "V2" if has755 else "V1" if has745 else "V0"
    later = f"; modified again by {', '.join(touched[:-1])}" if len(touched) > 1 else ""
    if rec.vintage_source == "merge order":
        ok = "ok" if by_merge == rec.vintage else f"MISMATCH (merge order says {by_merge})"
        return f"added {first}: {ok}{later}"
    return f"added {first}; merge-order bound {by_merge}, run commit per README{later}"


def sweep() -> list[Receipt]:
    for rec in RECEIPTS:
        data = json.loads((PODS / rec.pod / rec.file).read_text())
        rec.cells = cells(data)
        known = [c for c in rec.cells if c["fills"] is not None]
        if known:
            rec.denied = sum(c["denied"] for c in known)
            rec.fills = sum(c["fills"] for c in known)
            rec.denied_share = rec.denied / max(rec.fills + rec.denied, 1)
            rec.max_cell_share = max(c["denied"] / max(c["fills"] + c["denied"], 1) for c in known)
        rec.vintage_check = vintage_check(rec)
    return RECEIPTS


# -------------------------------------------------------------------------------- reruns --
def _rerun(pod: str, v: str) -> dict[str, Any] | None:
    p = HERE / f"results_rerun_{pod}_{v}.json"
    return json.loads(p.read_text()) if p.exists() else None


def _close(a: float, b: float, tol: float) -> bool:
    return abs(float(a) - float(b)) <= tol


def podx_numbers(r: dict[str, Any]) -> dict[str, Any]:
    hf, ho = r["full"]["headline_cny_3.5m"], r["oos"]["headline_cny_3.5m"]
    af, ao = hf["after_mixed"], ho["after_mixed"]
    return {
        "E1_gap_bps": af["gap_bps"],
        "E2_gap_bps": ao["gap_bps"],
        "E3_lots_min": min(af["contracts_held_min"], ao["contracts_held_min"]),
        "E3_ic_lot_skips": af["ic_lot_skips"] + ao["ic_lot_skips"],
        "te_full": af["te_vs_vector"],
        "te_oos": ao["te_vs_vector"],
        "fills_full": af["n_fills_futures"] + af["n_fills_etf"],
        "fills_oos": ao["n_fills_futures"] + ao["n_fills_etf"],
        "denied_full_oos": sum(
            int(a["skipped"].get(x, 0)) for a in (af, ao) for x in DENIAL_REASONS
        ),
        "prepass_mismatch_full": af["prepass_vs_engine_contract_mismatches"],
        "prepass_mismatch_oos": ao["prepass_vs_engine_contract_mismatches"],
        "podR_futures_only_E1_gap_bps": hf["before_futures_only"]["gap_bps"],
        "podR_futures_only_E2_gap_bps": ho["before_futures_only"]["gap_bps"],
        "podR_futures_only_fills_full": hf["before_futures_only"]["n_fills"],
        "checks": r["judgement"]["checks"],
        "verdict": r["judgement"]["execution_verdict"],
    }


def podw_numbers(r: dict[str, Any]) -> dict[str, Any]:
    ho, hf = r["oos"]["headline_cny_3.5m"], r["full"]["headline_cny_3.5m"]
    ao = ho["after_mixed"]
    return {
        "W1_gap_bps": ao["gap_bps"],
        "W2_te": ao["te_vs_vector"],
        "W3_prepass_mismatch_oos": ao["prepass_vs_engine_contract_mismatches"],
        "prepass_mismatch_full": hf["after_mixed"]["prepass_vs_engine_contract_mismatches"],
        "full_gap_bps_report_only": hf["after_mixed"]["gap_bps"],
        "fills_oos": ao["n_fills_futures"] + ao["n_fills_etf"],
        "fills_full": hf["after_mixed"]["n_fills_futures"] + hf["after_mixed"]["n_fills_etf"],
        "denied_full_oos": sum(
            int(h["after_mixed"]["skipped"].get(x, 0)) for h in (hf, ho) for x in DENIAL_REASONS
        ),
        "checks": r["judgement"]["checks"],
        "verdict": r["judgement"]["verdict"],
    }


def podad_numbers(r: dict[str, Any]) -> dict[str, Any]:
    hf, ho = r["full"]["headline_usd_500k"], r["oos"]["headline_usd_500k"]
    return {
        "E1_gap_bps": hf["gap_bps"],
        "E2_gap_bps": ho["gap_bps"],
        "E3_oos_e2e_sharpe": ho["e2e"]["sharpe"],
        "E4_denied_rejected_risk_lot": sum(
            h["denied_or_rejected"] + h["risk_denied"] + h["lot_skips"] for h in (hf, ho)
        ),
        "fills_full": hf["n_fills"],
        "fills_oos": ho["n_fills"],
        "stale_fill_share_max": max(hf["stale_fill_share"], ho["stale_fill_share"]),
        "checks": r["judgement"]["checks"],
        "verdict": r["judgement"]["execution_verdict"],
    }


RERUNS = {
    "podX": ("podX_ic_regate/results_exec_regate.json", podx_numbers),
    "podW": ("podW_ic_sizing/results_exec_mixed.json", podw_numbers),
    "podAD": ("podAD_pension_exec/results_exec_gate.json", podad_numbers),
}

#: pre-registered thresholds of each pod's own criteria: (key, threshold, kind)
#: kind "abs_le": |x| <= t; "le": x <= t; "ge": x >= t; "eq0": x == 0
CRITERIA: dict[str, list[tuple[str, str, float, str]]] = {
    "podX": [
        ("E1", "E1_gap_bps", 200.0, "abs_le"),
        ("E2", "E2_gap_bps", 200.0, "abs_le"),
        ("E3 lots", "E3_lots_min", 1.0, "ge"),
    ],
    "podAD": [
        ("E1", "E1_gap_bps", 200.0, "abs_le"),
        ("E2", "E2_gap_bps", 200.0, "abs_le"),
        ("E3", "E3_oos_e2e_sharpe", 0.304, "ge"),
        ("E4", "E4_denied_rejected_risk_lot", 0.0, "eq0"),
        ("PM breakeven (report only)", "E3_oos_e2e_sharpe", 0.641, "ge"),
    ],
    "podW": [
        ("W1", "W1_gap_bps", 30.0, "abs_le"),
        ("W2", "W2_te", 0.01, "le"),
        ("W3 mismatch", "W3_prepass_mismatch_oos", 0.0, "eq0"),
    ],
}


def _margin(x: float, t: float, kind: str) -> float:
    if kind == "abs_le":
        return t - abs(x)
    if kind == "le":
        return t - x
    if kind == "ge":
        return x - t
    return -abs(x)  # eq0: 0 when it holds


def control(pod: str) -> dict[str, Any]:
    committed_file, fn = RERUNS[pod]
    committed = fn(json.loads((PODS / committed_file).read_text()))
    v0 = _rerun(pod, "v0")
    if v0 is None:
        return {"ran": False}
    got = fn(v0)
    diffs = {}
    for k, a in committed.items():
        b = got[k]
        if isinstance(a, bool | str | dict) or a is None or isinstance(a, int):
            same = a == b
        else:
            same = _close(a, b, 1e-6)
        if not same:
            diffs[k] = [a, b]
    return {"ran": True, "reproduced": not diffs, "diffs": diffs}


def rerun_table(pod: str) -> dict[str, Any]:
    _, fn = RERUNS[pod]
    runs = {v: _rerun(pod, v) for v in ("v0", "v1", "v2")}
    nums = {v: fn(r) for v, r in runs.items() if r is not None}
    out: dict[str, Any] = {"control": control(pod), "numbers": nums, "criteria": []}
    if not {"v0", "v2"} <= nums.keys():
        return out
    for name, key, t, kind in CRITERIA[pod]:
        m0, m2 = _margin(nums["v0"][key], t, kind), _margin(nums["v2"][key], t, kind)
        shift = nums["v2"][key] - nums["v0"][key]
        holds0, holds2 = m0 >= 0, m2 >= 0
        out["criteria"].append(
            {
                "criterion": name,
                "threshold": t,
                "kind": kind,
                "v0": nums["v0"][key],
                "v1": nums.get("v1", {}).get(key),
                "v2": nums["v2"][key],
                "shift_v2_minus_v0": shift,
                "margin_v0": m0,
                "margin_v2": m2,
                "holds_v0": holds0,
                "holds_v2": holds2,
                "flipped": holds0 != holds2,
                "thin": holds0 and m0 > 0 and abs(shift) >= 0.5 * m0,
            }
        )
    return out


# ---------------------------------------------------------------------------------- main --
def main() -> None:
    recs = sweep()
    reruns = {p: rerun_table(p) for p in RERUNS}
    at_risk = [
        f"{p} {c['criterion']}"
        for p, t in reruns.items()
        for c in t["criteria"]
        if (c["flipped"] or c["thin"]) and "report only" not in c["criterion"]
    ]
    out = {
        "pod": "podAJ_denied_sweep",
        "ticket": "qs-2ytu.22",
        "n_trials_new_this_pod": 0,
        "trial_accounting": "audit + re-evaluation of already-charged configs on a fixed engine; "
        "no run_experiment, no ledger row",
        "fixes": {"745": FIX_745, "755": FIX_755},
        "receipts": [asdict(r) for r in recs],
        "reruns": reruns,
        "confirmed_books_at_risk": at_risk,
        "outcome": "no confirmed book at risk" if not at_risk else "AT RISK: " + "; ".join(at_risk),
    }
    (HERE / "results_sweep.json").write_text(json.dumps(out, indent=2, default=str))

    print(
        "| pod | receipt | PR | vintage | max orders/bar | runs | fills | denied | share | "
        "worst run | check |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    for r in recs:

        def pct(x: float | None) -> str:
            return "unknown" if x is None else f"{100 * x:.1f}%"

        fills = "unknown" if r.fills is None else f"{r.fills:,}"
        denied = "unknown" if r.denied is None else f"{r.denied:,}"
        print(
            f"| {r.pod} | {r.file} | {r.pr} | {r.vintage} | {r.max_orders_per_bar} | "
            f"{len(r.cells)} | {fills} | {denied} | {pct(r.denied_share)} | "
            f"{pct(r.max_cell_share)} | {r.vintage_check} |"
        )
    for p, t in reruns.items():
        print(f"\n{p}: control {t['control']}")
        for c in t["criteria"]:
            print(
                f"  {c['criterion']:<28} v0 {c['v0']:+.4f} v1 {c['v1']:+.4f} v2 {c['v2']:+.4f} "
                f"shift {c['shift_v2_minus_v0']:+.4f} margin {c['margin_v0']:+.4f} -> "
                f"{c['margin_v2']:+.4f} flipped={c['flipped']} thin={c['thin']}"
            )
        for v, n in t["numbers"].items():
            keys = [k for k in n if k.startswith(("fills", "prepass", "denied", "podR", "te_"))]
            print(f"  {v}: " + ", ".join(f"{k}={n[k]}" for k in keys))
    print(f"\n{out['outcome']}")


if __name__ == "__main__":
    main()
