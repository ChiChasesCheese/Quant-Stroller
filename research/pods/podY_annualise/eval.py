"""Pod Y — re-judge ``deep_macro_trend_mop2012`` annualised at its own bar rate (qs-5sph).

Pre-registration: ``README.md`` in this directory (committed before the rerun).

ZERO new trials. This runs ``research/deep_macro_trend_e2e.py --data qs-2ytu.7`` twice, on the
same data, folds and held book as podV (#738):

1. ``--annualise 252`` into a THROWAWAY ledger. This is the data-identity check: it must
   reproduce podV's committed headline, or the comparison is void.
2. ``--annualise realised`` (the fix) into this pod's SCRATCH ledger (``ledger/`` next to this
   file, in the fornax run dir). The PM promotes or supersedes the canonical row.

Both runs charge the family exactly as podV did (scratch root + ``use_ledger_trials=True``, so
``family_history`` also reads the canonical ledger: k = 6 and the realised SR dispersion).

Run on fornax::

    FORNAX_DIR=workspace/zc/pods-run-podY_annualise scripts/pod_fleet.sh run podY_annualise

Offline smoke (podV's synthetic raw root: every adapter on the real code path, fake numbers;
temp canonical + scratch ledgers)::

    uv run python research/pods/podY_annualise/eval.py --synthetic
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import sys
import tempfile
from pathlib import Path
from types import ModuleType
from typing import Any

FAMILY = "multiasset_tsmom"
HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
E2E = REPO / "research" / "deep_macro_trend_e2e.py"
PODV = REPO / "research" / "pods" / "podV_carry_data"
#: fornax's canonical ledger (ADR-0009) — what ``scripts/fornax`` exports as QUANT_LEDGER.
FORNAX_CANONICAL = Path("~/workspace/zc/.quant/ledger").expanduser()
KNIFE_EDGE = 0.005
DSR_BAR = 0.95
DEPLOY_BAR = 0.46
HEADLINE = "decide:per_leg@dtb3/history/residual0%"
DECIDE = [f"decide:per_leg@dtb3/history/residual{f}%" for f in (0, 2, 4)]


def _load(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run(ledger: Path, out: Path, annualise: str) -> dict[str, Any]:
    e2e = _load(E2E, f"deep_macro_trend_e2e_{annualise}")
    payload: dict[str, Any] = e2e.main(
        [
            "--data",
            "qs-2ytu.7",
            "--annualise",
            annualise,
            "--ledger",
            str(ledger),
            "--out",
            str(out),
        ]
    )
    return payload


def _side(old: float | None, new: float | None) -> dict[str, float | None]:
    ratio = new / old if old not in (None, 0.0) and new is not None else None
    return {"old_252": old, "new_realised": new, "ratio": ratio}


def _arm(p: dict[str, Any], name: str) -> dict[str, Any]:
    a = p["arms"].get(name, {})
    return {k: a.get(k) for k in ("sharpe", "dsr_prob", "sharpe_pre1990", "sharpe_1990on")}


def _pod_verdict(new: dict[str, Any]) -> tuple[str, str]:
    """The pre-registered rule: podV's decision, then the PM's knife-edge clause."""
    probs = {k: float(new["arms"][k]["dsr_prob"]) for k in DECIDE}
    edge = {k: p for k, p in probs.items() if abs(p - DSR_BAR) < KNIFE_EDGE}
    script = str(new["decision"])
    if script == "PASS" and edge:
        return "UNDECIDED (knife edge)", f"DSR p within {KNIFE_EDGE} of {DSR_BAR}: {edge}"
    if script.startswith("REJECT") and edge:
        return "UNDECIDED (knife edge)", f"gate fails inside the knife-edge band: {edge}"
    if script.startswith("UNDECIDED"):
        return script, "a decision call flips across residual 0/2/4%"
    return script, "podV decision rule; no decision arm inside the knife-edge band"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--synthetic", action="store_true", help="offline smoke on a fake raw root")
    args = ap.parse_args(argv)

    tmp = Path(tempfile.mkdtemp(prefix="podY_"))
    if args.synthetic:
        _load(PODV / "eval.py", "podV_eval").build_synthetic_raw(tmp / "lake")
        os.environ["QUANT_RAW_ROOT"] = str(tmp / "lake")
        os.environ["QUANT_LEDGER"] = str(tmp / "canonical")  # empty: no real family history
        ledger, out = tmp / "scratch", HERE / "results_synthetic.json"
    else:
        if "QUANT_LEDGER" not in os.environ and FORNAX_CANONICAL.is_dir():
            os.environ["QUANT_LEDGER"] = str(FORNAX_CANONICAL)  # the family charge reads this
        ledger, out = HERE / "ledger", HERE / "results.json"
    print(f"podY: QUANT_LEDGER={os.environ.get('QUANT_LEDGER')}  scratch ledger={ledger}")

    print("\n######## run 1/2: --annualise 252 (data-identity reproduction, throwaway ledger)")
    old = _run(tmp / "legacy_ledger", tmp / "legacy.json", "252")
    print("\n######## run 2/2: --annualise realised (the fix, scratch ledger)")
    new = _run(ledger, tmp / "realised.json", "realised")

    ppy_old = int(old["annualisation"]["periods_per_year"])
    ppy_new = int(new["annualisation"]["periods_per_year"])
    scale = math.sqrt(ppy_new / ppy_old)

    # --- checks: same data, same charge, only the convention moved -----------------------
    checks: dict[str, Any] = {"expected_sharpe_scale": scale}
    podv_path = PODV / "results_dtb3_history.json"
    if not args.synthetic and podv_path.exists():
        podv = json.loads(podv_path.read_text())
        checks["podV_headline_sharpe"] = podv["headline"]["sharpe"]
        checks["podV_headline_dsr_prob"] = podv["headline"]["dsr_prob"]
        checks["reproduces_podV"] = bool(
            abs(old["headline"]["sharpe"] - podv["headline"]["sharpe"]) < 1e-6
            and abs(old["headline"]["dsr_prob"] - podv["headline"]["dsr_prob"]) < 1e-6
            and old["oos"]["n_bars"] == podv["oos"]["n_bars"]
        )
        checks["charge_matches_podV"] = bool(
            new["charge"]["n_trials_effective"] == 6
            and new["charge"]["prior_trials"] == podv["charge"]["prior_trials"]
            and abs(float(new["charge"]["trials_sr_std"] or 0.0) - podv["charge"]["trials_sr_std"])
            < 1e-9
        )
    per_leg = [k for k in new["arms"] if "per_leg" in k] + ["as_recorded_gross"]
    worst_dev = max(
        abs(new["arms"][k]["sharpe"] / old["arms"][k]["sharpe"] / scale - 1.0)
        for k in per_leg
        if old["arms"][k]["sharpe"]
    )
    checks["per_leg_sharpe_scale_max_rel_dev"] = worst_dev
    checks["only_convention_changed"] = bool(
        worst_dev < 1e-9 and old["oos"]["n_bars"] == new["oos"]["n_bars"]
    )
    for k, v in checks.items():
        print(f"podY check {k}: {v}")

    verdict, why = _pod_verdict(new)
    oh, nh = old["headline"], new["headline"]
    worst = nh.get("worst_fold") or {}
    payload: dict[str, Any] = {
        "pod": "podY_annualise",
        "ticket": "qs-5sph",
        "family": FAMILY,
        "exp_id": new["exp_id"],
        "verdict": verdict,
        "verdict_reason": why,
        "script_decision": {"old_252": old["decision"], "new_realised": new["decision"]},
        "n_trials": {
            "new_this_pod": 0,
            "prior": new["charge"]["prior_trials"],
            "effective": new["charge"]["n_trials_effective"],
            "trials_sr_std": new["charge"]["trials_sr_std"],
            "use_ledger_trials": True,
        },
        "annualisation": {"old": old["annualisation"], "new": new["annualisation"]},
        "checks": checks,
        "headline": {
            "arm": HEADLINE,
            "sharpe": _side(oh["sharpe"], nh["sharpe"]),
            "dsr_prob": _side(oh["dsr_prob"], nh["dsr_prob"]),
            "gate_deflated_sharpe": {
                "old_252": oh["gate_deflated_sharpe"],
                "new_realised": nh["gate_deflated_sharpe"],
            },
            "ledger_verdict": {"old_252": oh["verdict"], "new_realised": nh["verdict"]},
            "ts_alpha_sharpe": _side(oh["ts_alpha_sharpe"], nh["ts_alpha_sharpe"]),
            "max_dd": nh["max_dd"],
            "required_sharpe": _side(
                old["charge"]["required_sharpe"], new["charge"]["required_sharpe"]
            ),
        },
        "fold_sharpes": {"old_252": oh["fold_sharpes"], "new_realised": nh["fold_sharpes"]},
        "worst_fold": {"old_252": oh.get("worst_fold"), "new_realised": worst},
        "cost_2x": {
            "old_252": old.get("cost_2x"),
            "new_realised": new.get("cost_2x"),
        },
        "regime_split": {
            "pre1990": _side(
                old["arms"][HEADLINE]["sharpe_pre1990"], new["arms"][HEADLINE]["sharpe_pre1990"]
            ),
            "1990on": _side(
                old["arms"][HEADLINE]["sharpe_1990on"], new["arms"][HEADLINE]["sharpe_1990on"]
            ),
        },
        "residual_fill": {
            k.rsplit("residual", 1)[1]: {"old_252": _arm(old, k), "new_realised": _arm(new, k)}
            for k in DECIDE
        },
        "decades": {"old_252": old["decades"], "new_realised": new["decades"]},
        "arms": {k: {"old_252": _arm(old, k), "new_realised": _arm(new, k)} for k in new["arms"]},
        "oos": new["oos"],
        "scratch_ledger": str(ledger),
    }
    if args.synthetic:
        payload["synthetic"] = True
    out.write_text(json.dumps(payload, indent=2, default=str))
    print(f"\npodY: wrote {out}")
    print(
        f"podY: VERDICT {verdict} ({why})\n  headline Sharpe {oh['sharpe']:.4f} -> "
        f"{nh['sharpe']:.4f}, DSR p {oh['dsr_prob']:.5f} -> {nh['dsr_prob']:.5f} "
        f"(ppy {ppy_old} -> {ppy_new}), n_trials_effective {new['charge']['n_trials_effective']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
