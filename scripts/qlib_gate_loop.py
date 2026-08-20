"""Cron entry: qlab vault survivors → gate_vault_factor → ledger.

Unattended loop for ``qs-1yp.22``. Examples:

    # Hermetic dry-run (no fornax / no qlib) — plan only:
    uv run python scripts/qlib_gate_loop.py --synthetic --dry-run \\
        --vault-root /tmp/qlib_vault --ledger-root /tmp/qlib_ledger

    # Hermetic wet run (synthetic vault + close, real gates):
    uv run python scripts/qlib_gate_loop.py --synthetic \\
        --vault-root /tmp/qlib_vault --ledger-root /tmp/qlib_ledger

    # Fornax (after qlab pipeline filled the vault; needs CN/US close panel):
    scripts/fornax-qlab 'qlab pipeline --recipe configs/cn_hs300zz500_ohlcv.yaml'
    scripts/fornax 'python scripts/qlib_gate_loop.py --market cn.stock \\
        --long-only --vault-root ~/workspace/zc/quant/artifacts \\
        --ledger-root ~/workspace/zc/a26_ledger --close-from cn'

Never bypasses gates. ``n_trials`` comes from each factor's mine ``n_candidates``.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))  # qlib_gate_loop_lib lives next door


def _run_pipeline(recipe: Path, vault_root: Path | None) -> int:
    """Optional pre-step: ``qlab pipeline`` inside qlib_lab (needs qlib + data)."""
    lab = ROOT / "qlib_lab"
    cmd = [sys.executable, "-m", "qlab.cli", "pipeline", "--recipe", str(recipe)]
    if vault_root is not None:
        cmd += ["--vault-root", str(vault_root)]
    print(f"$ {' '.join(cmd)}", flush=True)
    return subprocess.run(cmd, cwd=lab, check=False).returncode


def _load_close(*, close_from: str, close_parquet: Path | None) -> dict:
    if close_parquet is not None:
        import pandas as pd

        return {"close": pd.read_parquet(close_parquet)}
    if close_from == "synthetic":
        from qlib_gate_loop_lib import make_synthetic_close  # type: ignore[import-not-found]

        return {"close": make_synthetic_close()}
    if close_from == "cn":
        from datetime import UTC, datetime

        from quant.data.cn_ashare import cn_ohlcv_panels

        panels = cn_ohlcv_panels("hs300+zz500", start=datetime(2010, 1, 4, tzinfo=UTC))
        return {"close": panels["close"]}
    raise SystemExit(f"unknown --close-from {close_from!r} (synthetic|cn) or pass --close-parquet")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--vault-root", type=Path, default=None)
    ap.add_argument("--ledger-root", type=Path, default=ROOT / "research" / "ledger")
    ap.add_argument("--dry-run", action="store_true", help="plan only; no gate / no ledger write")
    ap.add_argument(
        "--synthetic",
        action="store_true",
        help="seed hermetic vault + synthetic close (no fornax)",
    )
    ap.add_argument("--run-pipeline", action="store_true", help="qlab pipeline first (needs qlib)")
    ap.add_argument(
        "--recipe",
        type=Path,
        default=ROOT / "qlib_lab" / "configs" / "cn_hs300zz500_ohlcv.yaml",
    )
    ap.add_argument("--close-from", default="synthetic", help="synthetic|cn")
    ap.add_argument("--close-parquet", type=Path, default=None)
    ap.add_argument("--lookback", type=int, default=20)
    ap.add_argument("--holding", type=int, default=21)
    ap.add_argument("--long-only", action="store_true")
    ap.add_argument("--ascending", action="store_true", help="force ascending (ignore IC sign)")
    ap.add_argument("--no-auto-ascending", action="store_true")
    ap.add_argument("--market", default=None)
    ap.add_argument("--family", default=None)
    ap.add_argument("--n-candidates", type=int, default=3, help="synthetic seed size")
    args = ap.parse_args()

    if args.run_pipeline:
        rc = _run_pipeline(args.recipe, args.vault_root)
        if rc != 0:
            raise SystemExit(f"qlab pipeline failed with exit {rc}")

    from qlib_gate_loop_lib import (  # type: ignore[import-not-found]
        run_qlib_gate_loop,
        seed_synthetic_vault,
    )

    close_from = "synthetic" if args.synthetic else args.close_from
    bundle = _load_close(close_from=close_from, close_parquet=args.close_parquet)

    if args.synthetic:
        if args.vault_root is None:
            raise SystemExit("--synthetic requires --vault-root")
        ids = seed_synthetic_vault(
            bundle["close"], vault_root=args.vault_root, n_candidates=args.n_candidates
        )
        print(f"seeded synthetic vault factors: {ids}", flush=True)

    ascending: bool | None
    if args.ascending:
        ascending = True
    elif args.no_auto_ascending:
        ascending = False
    else:
        ascending = None

    kwargs: dict = {}
    if args.market:
        kwargs["market"] = args.market

    out = run_qlib_gate_loop(
        bundle,
        ledger_root=args.ledger_root,
        vault_root=args.vault_root,
        dry_run=args.dry_run,
        lookback=args.lookback,
        holding=args.holding,
        long_short=not args.long_only,
        ascending=ascending,
        family=args.family,
        persist_strategy=not args.dry_run,
        **kwargs,
    )
    mode = "DRY-RUN" if out.dry_run else "GATE"
    print(
        f"\n[{mode}] planned={len(out.planned)} skipped={len(out.skipped)} results={len(out.results)}"
    )
    for item in out.planned:
        print(
            f"  plan {item.factor_id:40s} n_trials={item.n_trials} "
            f"asc={item.ascending} exp_id={item.exp_id}"
        )
    for exp_id in out.skipped:
        print(f"  skip {exp_id} (already ledgered)")
    for res in out.results:
        print(
            f"  {res.verdict:6s} {res.detail.get('factor_id', '?'):40s} "
            f"sharpe={res.sharpe:+.3f} n_trials={res.detail.get('n_trials')}"
        )


if __name__ == "__main__":
    main()
