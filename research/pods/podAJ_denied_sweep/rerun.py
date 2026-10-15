"""podAJ (qs-2ytu.22): re-run a pre-#745 book_e2e execution gate on three engine vintages.

Zero alpha trials. Nothing is re-implemented. The original pod's own script (podX
``exec_regate.py``, podW ``exec_mixed.py`` or podAD ``eval.py``) is imported unmodified, pointed at
the original fornax input dump (copied read-only into ``exec_inputs/<pod>/``, gitignored), and its
own ``main()`` is called. Only two things change: which ``quant`` source tree is on the path (the
engine vintage) and where the receipt is written.

Vintages (README "Engine vintages"):

* ``v0`` = ``c3d96d5e`` (#751 merged; last main commit before #745). It is the positive control.
  It must reproduce the committed receipt of the pod bit-for-bit, or that pod's re-run is void.
* ``v1`` = ``bcc520e9`` (#745: qs-m7rp order-rate fix + qs-qhxw in-engine min_fee).
* ``v2`` = the current checkout (#745 + #755 one-NAV-per-rebalance). This is the judged run.

For ``v0``/``v1`` the vintage's ``src/`` is exported with ``git archive`` into
``$TMPDIR/podAJ_denied_sweep_src/<sha>/`` (outside the repo) and the run happens in a child process with ``PYTHONPATH`` pointing
there. The child asserts which ``quant`` it imported. Market yamls are unchanged between the
three commits (``git diff c3d96d5e HEAD -- config/markets`` is empty), so ``config/`` resolves
from the checkout.

    uv run python research/pods/podAJ_denied_sweep/rerun.py --pod podAD --vintage v0
    uv run python research/pods/podAJ_denied_sweep/rerun.py --all
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
PODS = HERE.parent
REPO = PODS.parent.parent
INPUTS = HERE / "exec_inputs"  # gitignored (research/pods/**/exec_inputs/)
# Old src trees live OUTSIDE the repo: repo-wide probes scan the working tree (gitignored files
# included) and would flag a second copy of quant/ under research/.
SRC_CACHE = Path(tempfile.gettempdir()) / "podAJ_denied_sweep_src"

VINTAGES = {
    "v0": "c3d96d5e",  # pre-#745 (main after #751)
    "v1": "bcc520e9",  # #745
    "v2": None,  # current checkout: #745 + #755
}

#: pod -> (script, receipt file the script writes, the committed receipt it must reproduce on v0,
#: argv for its main(), the input dir it reads)
PODS_RERUN: dict[str, tuple[str, str, str, list[str], str]] = {
    "podX": (
        "podX_ic_regate/exec_regate.py",
        "results_exec_regate.json",
        "podX_ic_regate/results_exec_regate.json",
        [],
        "podX",
    ),
    "podW": (
        "podW_ic_sizing/exec_mixed.py",
        "results_exec_mixed.json",
        "podW_ic_sizing/results_exec_mixed.json",
        [],
        "podW",
    ),
    "podAD": (
        "podAD_pension_exec/eval.py",
        "results_exec_gate.json",
        "podAD_pension_exec/results_exec_gate.json",
        ["--gate"],
        "podAD",
    ),
}


def _src_for(vintage: str) -> Path | None:
    sha = VINTAGES[vintage]
    if sha is None:
        return None
    dest = SRC_CACHE / sha
    if not (dest / "src" / "quant").is_dir():
        dest.mkdir(parents=True, exist_ok=True)
        tar = dest / "src.tar"
        subprocess.run(["git", "archive", "-o", str(tar), sha, "src"], cwd=REPO, check=True)
        with tarfile.open(tar) as tf:
            tf.extractall(dest, filter="data")
        tar.unlink()
    return dest / "src"


def _prepare_inputs(pod: str) -> Path:
    d = INPUTS / PODS_RERUN[pod][4]
    if pod == "podW":
        # podW read weights/bars from podR's dump plus the raw EODHD 510500 rows. podX's dump
        # carries the same three files (the same podR dump function, plus the EODHD archive rows
        # under another name). Whether they are byte-identical to podW's inputs is decided by the
        # v0 control, not assumed.
        d.mkdir(parents=True, exist_ok=True)
        src = INPUTS / "podX"
        for a, b in (
            ("weights.parquet", "weights.parquet"),
            ("bars.parquet", "bars.parquet"),
            ("meta.json", "meta.json"),
            ("eodhd_510500_eod.parquet", "etf_510500_eodhd.parquet"),
        ):
            if not (d / b).exists():
                shutil.copy2(src / a, d / b)
    if not (d / "weights.parquet").exists():
        raise SystemExit(f"no inputs at {d}: rsync the pod's fornax exec_inputs/ (README Run)")
    return d


def _child(pod: str, vintage: str, out: Path) -> None:
    """Runs inside the vintage's interpreter environment: import the pod script, redirect its
    inputs and receipt, call its own main()."""
    import quant

    src = _src_for(vintage)
    got = Path(quant.__file__).resolve()
    want = (src / "quant") if src is not None else (REPO / "src" / "quant")
    if want.resolve() not in got.parents:
        raise SystemExit(f"vintage {vintage}: imported quant from {got}, expected under {want}")
    script, receipt, _, argv, _ = PODS_RERUN[pod]
    path = PODS / script
    spec = importlib.util.spec_from_file_location(f"podaj_{pod}", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    tmp = Path(tempfile.mkdtemp(prefix=f"podaj_{pod}_{vintage}_"))
    mod.HERE = tmp  # the receipt lands here, never in the original pod's committed file
    mod.INPUTS = _prepare_inputs(pod)
    old_argv = sys.argv
    sys.argv = [str(path), *argv]
    try:
        rc = mod.main(*([argv] if pod == "podAD" else []))
    finally:
        sys.argv = old_argv
    if rc not in (None, 0):
        raise SystemExit(f"{pod} main() returned {rc}")
    res = json.loads((tmp / receipt).read_text())
    res["podAJ_rerun"] = {
        "vintage": vintage,
        "engine_commit": VINTAGES[vintage] or _head(),
        "quant_imported_from": (
            f"git archive {VINTAGES[vintage]} src/quant"
            if src is not None
            else "checkout src/quant"
        ),
        "inputs_dir": str(mod.INPUTS.relative_to(REPO)),
        "n_trials_new_this_pod": 0,
    }
    out.write_text(json.dumps(res, indent=2, default=str, ensure_ascii=False))
    print(f"wrote {out}")


def _head() -> str:
    r = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True)
    return r.stdout.strip()


def out_path(pod: str, vintage: str) -> Path:
    return HERE / f"results_rerun_{pod}_{vintage}.json"


def launch(pod: str, vintage: str) -> None:
    src = _src_for(vintage)
    _prepare_inputs(pod)
    env = dict(os.environ)
    if src is not None:
        env["PYTHONPATH"] = os.pathsep.join([str(src), env.get("PYTHONPATH", "")]).rstrip(
            os.pathsep
        )
    cmd = [sys.executable, str(Path(__file__)), "--child", "--pod", pod, "--vintage", vintage]
    print(f"== {pod} {vintage} ({VINTAGES[vintage] or 'checkout'})", flush=True)
    subprocess.run(cmd, cwd=REPO, env=env, check=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--pod", choices=sorted(PODS_RERUN))
    ap.add_argument("--vintage", choices=sorted(VINTAGES))
    ap.add_argument("--all", action="store_true", help="every pod x every vintage")
    ap.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.child:
        _child(a.pod, a.vintage, out_path(a.pod, a.vintage))
        return
    jobs = [(p, v) for p in PODS_RERUN for v in VINTAGES] if a.all else [(a.pod, a.vintage)]
    for pod, vintage in jobs:
        if pod is None or vintage is None:
            ap.error("--pod and --vintage, or --all")
        launch(pod, vintage)


def receipt(pod: str, vintage: str) -> dict[str, Any] | None:
    p = out_path(pod, vintage)
    return json.loads(p.read_text()) if p.exists() else None


if __name__ == "__main__":
    main()
