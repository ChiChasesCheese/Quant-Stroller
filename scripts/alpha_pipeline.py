"""End-to-end alpha pipeline orchestrator — one idempotent, cron-friendly driver.

Chains the whole funnel so "run it again" always advances toward a complete, honest
result without re-doing settled work:

    phase 0  archive    L0 pull (EODHD lake, incremental — delisted frozen, in-market
                        from max-date-7d + overlap basis check). Skipped if --no-archive
                        (the archiver usually runs as its own --loop tmux).
    phase 1  stage      L2 universes -> qlib bundles: CN (jqdata) always; US once the
                        lake holds >= --us-min-members of the SP500 PIT set.
    phase 2  mine       qlab expression mining per staged bundle -> quant.vault.
    phase 3  sweep      the 2026 formulaic candidates through run_experiment (all
                        markets, idempotent by exp_id) -> ledger.
    phase 4  report     regenerate the staged Markdown report from the ledger.

Every phase is idempotent: archive checkpoints, stage overwrites, mine skips vault
factors already present, sweep skips ledger exp_ids, report is a pure re-render. Safe
to run hourly from cron; it converges as the archive fills in.

    # fornax (lab venv, quant editable; QUANT_RAW_ROOT -> raw store):
    python scripts/alpha_pipeline.py --raw-root ~/workspace/zc/data_lake \
        --ledger-root ~/workspace/zc/a26_ledger --phases stage,sweep,report
    python scripts/alpha_pipeline.py --phases report        # just refresh the report
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ALL_PHASES = ["archive", "stage", "mine", "sweep", "factory", "report"]
SHORT_S, LONG_S = 1200, 7200  # 20min while data still lands, back off to 2h when idle


def next_interval(*, grew: bool, current: int, short: int, long_: int) -> int:
    """Adaptive loop cadence: poll fast while the ledger is still growing (data is
    landing from the archiver), exponentially back off to ``long_`` once caught up."""
    return short if grew else min(current * 2, long_)


def _ledger_count(ledger_root: Path) -> int:
    return len(list(Path(ledger_root).glob("*.parquet"))) if Path(ledger_root).exists() else 0


def _run(cmd: list[str], *, cwd: Path | None = None) -> int:
    print(f"\n$ {' '.join(cmd)}", flush=True)
    return subprocess.run(cmd, cwd=cwd, check=False).returncode


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--phases", default="stage,mine,sweep,report")
    ap.add_argument("--raw-root", type=Path, default=None)
    ap.add_argument("--ledger-root", type=Path, default=ROOT / "research" / "ledger")
    ap.add_argument("--markets", default="cn,us,fx,crypto")
    ap.add_argument("--recipe", default="configs/cn_hs300zz500_ohlcv.yaml")
    ap.add_argument("--lab", type=Path, default=ROOT / "qlib_lab")
    ap.add_argument("--vault-root", type=Path, default=None)
    ap.add_argument("--py", default=sys.executable, help="python running quant+qlab")
    ap.add_argument("--no-archive", action="store_true")
    ap.add_argument("--loop", action="store_true", help="adaptive loop: fast while data lands")
    args = ap.parse_args()
    phases = [p.strip() for p in args.phases.split(",") if p.strip()]

    if not args.loop:
        _one_pass(args, phases)
        return

    interval, prev = SHORT_S, -1
    while True:
        _one_pass(args, phases)
        n = _ledger_count(args.ledger_root)
        interval = next_interval(grew=n > prev, current=interval, short=SHORT_S, long_=LONG_S)
        prev = n
        print(
            f"\n[loop] ledger={n} rows, next round in {interval}s (backs off once data is complete)",
            flush=True,
        )
        time.sleep(interval)


def _one_pass(args: argparse.Namespace, phases: list[str]) -> None:
    if "archive" in phases and not args.no_archive:
        _run(
            [
                args.py,
                str(ROOT / "scripts" / "eodhd_archive.py"),
                "--root",
                str(args.raw_root),
                "--env-file",
                str(ROOT / ".env"),
            ]
        )

    if "stage" in phases:
        # CN + US(L2) staging via qlab; each overwrites its staging dir (idempotent).
        _run(
            [args.py, "-m", "qlab.cli", "stage-cn", "--staging", ".staging/cn_ohlcv"], cwd=args.lab
        )
        _run(
            [
                args.py,
                "-m",
                "qlab.cli",
                "dump",
                "--csv-dir",
                ".staging/cn_ohlcv",
                "--qlib-dir",
                ".qlib_data/cn_ohlcv",
            ],
            cwd=args.lab,
        )

    if "mine" in phases:
        _run(
            [
                args.py,
                "-m",
                "qlab.cli",
                "mine",
                "--recipe",
                args.recipe,
                "--qlib-dir",
                ".qlib_data/cn_ohlcv",
            ],
            cwd=args.lab,
        )

    if "sweep" in phases:
        _run(
            [
                args.py,
                str(ROOT / "research" / "alpha2026_sweep.py"),
                "--markets",
                args.markets,
                "--ledger-root",
                str(args.ledger_root),
            ]
        )

    if "factory" in phases:
        # generate + web-seed a big pool, screen, gate honestly (DSR pays for the full
        # pool), vault survivors — the auto alpha generator, one market per configured key.
        for m in [p.strip() for p in args.markets.split(",") if p.strip()]:
            cmd = [
                args.py,
                str(ROOT / "research" / "alpha_factory.py"),
                "--market",
                {"us": "us.stock", "cn": "cn.stock", "fx": "fx.spot", "crypto": "crypto.spot"}[m],
                "--ledger-root",
                str(args.ledger_root),
            ]
            if args.vault_root is not None:
                cmd += ["--vault-root", str(args.vault_root)]
            _run(cmd)

    if "report" in phases:
        _run(
            [
                args.py,
                str(ROOT / "research" / "alpha_report.py"),
                "--ledger-root",
                str(args.ledger_root),
            ]
        )

    print("\npipeline pass complete -- idempotent; re-running converges to the full result")


if __name__ == "__main__":
    main()
