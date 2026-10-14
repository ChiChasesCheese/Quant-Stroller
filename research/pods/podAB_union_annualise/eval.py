"""Pod AB — re-judge the xs_momentum union-calendar rows at their own bar rate (qs-2ytu.13, qs-p9ut).

Pre-registration: ``README.md`` in this directory (committed before the rerun).

ZERO new trials. For each affected canonical exp_id (``deep_country_xs_mom_12_1``,
``deep_breadth_xs_mom_3block``) this runs the fixed script twice on the same data:

1. ``--annualise 252`` into a THROWAWAY ledger. This is the data-identity check: it must reproduce
   the canonical row (Sharpe, DSR p, OOS bars, n_trials_effective) to 1e-6, or the comparison for
   that exp_id is void.
2. ``--annualise realised`` (the fix) into a throwaway scratch root; the row is then copied into
   this pod's SCRATCH ledger (``ledger/`` next to this file, in the fornax run dir). The PM
   supersedes the canonical row.

The charge is pinned AS OF EACH ROW'S WRITE. ``xs_momentum`` has grown since these rows were written
(the breadth row came after the country row, and later legacy rows changed how
``_cumulative_trials`` sums the family), so re-running against today's canonical would charge a
different k and a different dispersion: a second change, not a re-judgement. Each run therefore
sees a temporary canonical ledger holding exactly the family rows that existed when its row was
written (copied verbatim from the real canonical ledger, :data:`AS_OF`). The harness's own
``family_history`` then computes the charge from them. Run 1 proves the reconstruction: it must
reproduce the recorded DSR p.

Run on fornax::

    FORNAX_DIR=workspace/zc/pods-run-podAB scripts/pod_fleet.sh run podAB_union_annualise

Offline smoke (a synthetic INDX raw root with union calendars; temp ledgers, no family history)::

    uv run python research/pods/podAB_union_annualise/eval.py --synthetic
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import shutil
import sys
import tempfile
from pathlib import Path
from types import ModuleType
from typing import Any

import numpy as np
import pandas as pd

FAMILY = "xs_momentum"
HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
#: fornax's canonical ledger (ADR-0009) — what ``scripts/fornax`` exports as QUANT_LEDGER.
FORNAX_CANONICAL = Path("~/workspace/zc/.quant/ledger").expanduser()
KNIFE_EDGE = 0.005
DSR_BAR = 0.95
TOL = 1e-6

#: exp_id -> (script, the xs_momentum rows that existed when the canonical row was written).
#: Reconstruction (verified by run 1, not assumed): the country row records k = 12, i.e. 11 prior
#: = demo_xs_momentum_pit (10) + e2e_regime_benchmark (1), two rows so no realised dispersion
#: (analytic null). The breadth row records k = 13 and was written after the country row, whose
#: own k = 12 is the family-union charge it then saw, with a 3-row realised dispersion.
STUDIES: dict[str, tuple[str, tuple[str, ...]]] = {
    "deep_country_xs_mom_12_1": (
        "deep_country_xs_momentum_e2e.py",
        ("demo_xs_momentum_pit", "e2e_regime_benchmark"),
    ),
    "deep_breadth_xs_mom_3block": (
        "deep_breadth_xs_momentum_e2e.py",
        ("demo_xs_momentum_pit", "e2e_regime_benchmark", "deep_country_xs_mom_12_1"),
    ),
}


def _load(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _seed_as_of(canonical: Path | None, exp_ids: tuple[str, ...], dest: Path) -> list[str]:
    """A temporary canonical ledger holding exactly ``exp_ids``' rows, copied verbatim."""
    dest.mkdir(parents=True, exist_ok=True)
    seeded = []
    if canonical is None:
        return seeded
    for e in exp_ids:
        src = canonical / f"{e}.parquet"
        if not src.is_file():
            raise SystemExit(f"podAB: as-of row {e} missing from {canonical} — charge not pinned")
        shutil.copy2(src, dest / src.name)
        seeded.append(e)
    return seeded


def _run(script: str, tag: str, as_of: Path, ledger: Path, out: Path, annualise: str) -> Any:
    os.environ["QUANT_LEDGER"] = str(as_of)  # family_history reads scratch + THIS canonical
    mod = _load(REPO / "research" / script, f"podAB_{tag}_{annualise}")
    return mod.main(["--annualise", annualise, "--ledger", str(ledger), "--out", str(out)])


def _side(old: float | None, new: float | None) -> dict[str, float | None]:
    ratio = new / old if old not in (None, 0.0) and new is not None else None
    return {"old_252": old, "new_realised": new, "ratio": ratio}


def _verdict(new: dict[str, Any], reproduced: bool | None) -> tuple[str, str]:
    """The pre-registered rule: the harness verdict at the realised rate, then the knife edge."""
    if reproduced is False:
        return "VOID", "the 252 rerun did not reproduce the canonical row; no comparison"
    p = float(new["dsr_prob"])
    if abs(p - DSR_BAR) < KNIFE_EDGE:
        return "UNDECIDED (knife edge)", f"DSR p {p:.5f} within {KNIFE_EDGE} of {DSR_BAR}"
    return str(new["verdict"]), f"harness verdict at the realised rate; DSR p {p:.5f}"


def _canonical_row(canonical: Path | None, exp_id: str) -> dict[str, Any] | None:
    if canonical is None:
        return None
    f = canonical / f"{exp_id}.parquet"
    if not f.is_file():
        return None
    r = pd.read_parquet(f).iloc[0]
    return {
        k: (r[k].item() if hasattr(r[k], "item") else r[k])
        for k in (
            "sharpe",
            "dsr_prob",
            "verdict",
            "oos_n_bars",
            "oos_start",
            "oos_end",
            "n_trials_effective",
            "periods_per_year",
        )
        if k in r.index
    }


def _study(
    exp_id: str, canonical: Path | None, tmp: Path, scratch: Path, synthetic: bool
) -> dict[str, Any]:
    script, as_of_ids = STUDIES[exp_id]
    as_of = tmp / f"as_of_{exp_id}"
    seeded = _seed_as_of(canonical, () if synthetic else as_of_ids, as_of)
    print(f"\n######## {exp_id}: as-of canonical = {seeded}")

    print(f"\n######## {exp_id} run 1/2: --annualise 252 (data identity, throwaway ledger)")
    old = _run(script, exp_id, as_of, tmp / f"legacy_{exp_id}", tmp / f"old_{exp_id}.json", "252")
    print(f"\n######## {exp_id} run 2/2: --annualise realised (the fix)")
    new_root = tmp / f"realised_{exp_id}"
    new = _run(script, exp_id, as_of, new_root, tmp / f"new_{exp_id}.json", "realised")
    scratch.mkdir(parents=True, exist_ok=True)
    shutil.copy2(new_root / f"{exp_id}.parquet", scratch / f"{exp_id}.parquet")

    ppy_old = int(old["annualisation"]["periods_per_year"])
    ppy_new = int(new["annualisation"]["periods_per_year"])
    scale = math.sqrt(ppy_new / ppy_old)
    canon = _canonical_row(canonical, exp_id)
    checks: dict[str, Any] = {"expected_sharpe_scale": scale, "canonical_row": canon}
    reproduced: bool | None = None
    if canon is not None and not synthetic:
        reproduced = bool(
            abs(old["sharpe"] - float(canon["sharpe"])) < TOL
            and abs(old["dsr_prob"] - float(canon["dsr_prob"])) < TOL
            and old["oos"]["n_bars"] == int(canon["oos_n_bars"])
            and old["charge"]["n_trials_effective"] == int(canon["n_trials_effective"])
        )
        checks["reproduces_canonical"] = reproduced
    checks["charge_unchanged"] = bool(
        old["charge"]["n_trials_effective"] == new["charge"]["n_trials_effective"]
        and old["charge"]["trials_sr_std"] == new["charge"]["trials_sr_std"]
    )
    checks["headline_scale_rel_dev"] = abs(new["sharpe"] / old["sharpe"] / scale - 1.0)
    pairs = zip(old["fold_sharpes"], new["fold_sharpes"], strict=True)
    checks["fold_scale_max_rel_dev"] = max(
        (abs(n / o / scale - 1.0) for o, n in pairs if o), default=float("nan")
    )
    checks["only_convention_changed"] = bool(
        checks["charge_unchanged"]
        and old["oos"] == new["oos"]
        and checks["headline_scale_rel_dev"] < 1e-9
    )
    for k, v in checks.items():
        print(f"podAB {exp_id} check {k}: {v}")

    verdict, why = _verdict(new, reproduced)
    return {
        "exp_id": exp_id,
        "script": f"research/{script}",
        "verdict": verdict,
        "verdict_reason": why,
        "ledger_verdict": {"old_252": old["verdict"], "new_realised": new["verdict"]},
        "n_trials": {
            "new_this_pod": 0,
            "as_of_rows": seeded,
            "prior": new["charge"]["prior_trials"],
            "effective": new["charge"]["n_trials_effective"],
            "trials_sr_std": new["charge"]["trials_sr_std"],
            "use_ledger_trials": True,
        },
        "annualisation": {"old": old["annualisation"], "new": new["annualisation"]},
        "checks": checks,
        "sharpe": _side(old["sharpe"], new["sharpe"]),
        "dsr_prob": _side(old["dsr_prob"], new["dsr_prob"]),
        "required_sharpe": _side(
            old["charge"]["required_sharpe"], new["charge"]["required_sharpe"]
        ),
        "gate_deflated_sharpe": {
            "old_252": old["gates"].get("deflated_sharpe"),
            "new_realised": new["gates"].get("deflated_sharpe"),
        },
        "max_dd": new["max_dd"],
        "fold_sharpes": {"old_252": old["fold_sharpes"], "new_realised": new["fold_sharpes"]},
        "worst_fold": {"old_252": old["worst_fold"], "new_realised": new["worst_fold"]},
        "cost_2x": {"old_252": old["cost_2x"], "new_realised": new["cost_2x"]},
        "decades": {"old_252": old["decades"], "new_realised": new["decades"]},
        "oos": new["oos"],
    }


# --- synthetic raw root -------------------------------------------------------------------------


def _write(root: Path, code: str, index: pd.DatetimeIndex, seed: int) -> None:
    d = root / "raw" / "eodhd" / "eod" / "INDX"
    d.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    px = 100 * np.cumprod(1 + rng.normal(0.0002, 0.01, len(index)))
    pd.DataFrame(
        {
            "date": index.tz_localize(None),
            "open": px,
            "high": px,
            "low": px,
            "close": px,
            "adjusted_close": px,
            "volume": 1.0,
        }
    ).to_parquet(d / f"{code}.parquet")


def build_synthetic_raw(root: Path) -> None:
    """Union calendars the real panel builder has to stitch: Mon-Fri markets, and Asian markets
    with Saturday sessions until 2001 (as TWII / KS11 traded). Fake prices, real code path."""
    days = pd.date_range("1970-01-01", "2026-07-06", freq="D", tz="UTC")
    weekdays = days[days.dayofweek < 5]
    saturday_era = days[(days.dayofweek < 6) & (days < pd.Timestamp("2001-01-01", tz="UTC"))]
    asia = saturday_era.union(weekdays[weekdays >= pd.Timestamp("2001-01-01", tz="UTC")])
    seed = 0
    for code in ("GSPC", "N225", "GDAXI", "AORD", "GSPTSE", "AEX", "SPGSCI", "NYICDX"):
        _write(root, code, weekdays, seed := seed + 1)
    for code in ("HSI", "KS11", "TWII"):
        _write(root, code, asia, seed := seed + 1)
    blocks = [f"BCOM{c}" for c in ("CO", "GC", "HG", "NG", "SB", "WH")]
    blocks += [f"SP500-{n}" for n in (10, 15, 20, 25, 30, 35)]
    for code in blocks:
        _write(
            root, code, weekdays[weekdays >= pd.Timestamp("1985-01-01", tz="UTC")], seed := seed + 1
        )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--synthetic", action="store_true", help="offline smoke on a fake raw root")
    args = ap.parse_args(argv)

    tmp = Path(tempfile.mkdtemp(prefix="podAB_"))
    canonical: Path | None
    if args.synthetic:
        build_synthetic_raw(tmp / "lake")
        os.environ["QUANT_RAW_ROOT"] = str(tmp / "lake")
        canonical, scratch, out = None, tmp / "scratch", HERE / "results_synthetic.json"
    else:
        env = os.environ.get("QUANT_LEDGER")
        canonical = Path(env).expanduser() if env else FORNAX_CANONICAL
        if not canonical.is_dir():
            raise SystemExit(f"podAB: canonical ledger {canonical} not found — run on fornax")
        scratch, out = HERE / "ledger", HERE / "results.json"
    print(f"podAB: canonical={canonical}  scratch ledger={scratch}")

    studies = {e: _study(e, canonical, tmp, scratch, args.synthetic) for e in STUDIES}
    payload: dict[str, Any] = {
        "pod": "podAB_union_annualise",
        "ticket": "qs-2ytu.13",
        "bug": "qs-p9ut",
        "family": FAMILY,
        "verdict": {e: s["verdict"] for e, s in studies.items()},
        "n_trials_new": 0,
        "studies": studies,
        "not_affected": {
            "tradable_tsmom_daily_drift / tradable_tsmom_true_monthly": (
                "single exchange (US): 4207 OOS bars 2009-10-09 -> 2026-07-02 = 251.4 bars/yr vs "
                "252 recorded; not re-run (guard: tests/probes/test_qs_2ytu_13.py)"
            ),
        },
        "scratch_ledger": str(scratch),
    }
    if args.synthetic:
        payload["synthetic"] = True
    out.write_text(json.dumps(payload, indent=2, default=str))
    print(f"\npodAB: wrote {out}")
    for e, s in studies.items():
        print(
            f"podAB: {e}: {s['verdict']} ({s['verdict_reason']})\n  Sharpe "
            f"{s['sharpe']['old_252']:.4f} -> {s['sharpe']['new_realised']:.4f}, DSR p "
            f"{s['dsr_prob']['old_252']:.5f} -> {s['dsr_prob']['new_realised']:.5f} (ppy "
            f"{s['annualisation']['old']['periods_per_year']} -> "
            f"{s['annualisation']['new']['periods_per_year']}), k {s['n_trials']['effective']}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
