"""``quant macroflow`` — refresh the liquidity axis, train the rolling-OOS check, render the report.

Registered into the root group by ``quant.cli``.
"""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

import click

DEFAULT_ARTIFACTS = "artifacts/macroflow"
COMMITTED_SUMMARY = "research/macroflow/latest.json"


@click.group("macroflow")
def macroflow_group() -> None:
    """Global liquidity / fund-flow monitor (spec 2026-08-23)."""


@macroflow_group.command("refresh")
@click.option("--start", default="1999-01-01", show_default=True)
@click.option("--only", default="", help="Comma-separated canonical ids (default: whole axis)")
def refresh_cmd(start: str, only: str) -> None:
    """Pull new observations for the macroflow series into market_data/macro (idempotent)."""
    from quant.data.macro.catalog import SERIES, macroflow_ids
    from quant.data.macro.ingest import load_macro
    from quant.macroflow.features import FEATURE_IDS
    from quant.macroflow.targets import TARGET_IDS

    ids = [s for s in only.split(",") if s] or sorted(
        set(macroflow_ids()) | set(FEATURE_IDS) | set(TARGET_IDS)
    )
    t0 = datetime.fromisoformat(start).replace(tzinfo=UTC)
    t1 = datetime.now(tz=UTC)
    for sid in ids:
        if sid not in SERIES:
            click.echo(f"{sid:20s} unknown id — skipped")
            continue
        df = load_macro([sid], t0, t1)
        if df.empty:
            click.echo(f"{sid:20s} EMPTY")
        else:
            click.echo(
                f"{sid:20s} n={len(df):6d} {df['date'].min().date()} -> {df['date'].max().date()}"
            )


@macroflow_group.command("train")
@click.option("--models", default="ridge,lightgbm,mlp", show_default=True)
@click.option("--targets", default="", help="Comma-separated targets (default: all)")
@click.option("--horizon", default=21, show_default=True)
@click.option("--min-train-years", default=8, show_default=True)
@click.option("--device", default="cpu", show_default=True, help="cpu | cuda:0 (mlp only)")
@click.option("--artifacts", default=DEFAULT_ARTIFACTS, show_default=True)
@click.option("--run-id", default=None)
@click.option(
    "--publish/--no-publish",
    default=True,
    show_default=True,
    help=f"Also copy metrics.json to {COMMITTED_SUMMARY} (the committed, web-served snapshot)",
)
def train_cmd(
    models: str,
    targets: str,
    horizon: int,
    min_train_years: int,
    device: str,
    artifacts: str,
    run_id: str | None,
    publish: bool,
) -> None:
    """Rolling yearly OOS over all (model, target) pairs; writes artifacts/<run_id>/."""
    from quant.macroflow.targets import TARGET_NAMES
    from quant.macroflow.train import TrainConfig, run

    cfg = TrainConfig(
        horizon=horizon,
        min_train_years=min_train_years,
        models=tuple(m for m in models.split(",") if m),
        targets=tuple(t for t in targets.split(",") if t) or tuple(TARGET_NAMES),
        device=device,
    )
    out = run(cfg, artifacts, run_id=run_id)
    click.echo(f"run dir: {out}")
    summary = json.loads((out / "metrics.json").read_text())
    for m in summary["metrics"]:
        click.echo(
            f"{m['model']:9s} {m['target']:12s} r2={m['r2_oos']:+.3f} ic={m['ic']:+.3f} "
            f"ic_no={m['ic_nonoverlap']:+.3f} hit={m['hit_rate']:.3f} yrs+={m['ic_years_positive']:.2f}"
        )
    if publish:
        dst = Path(COMMITTED_SUMMARY)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(out / "metrics.json", dst)
        shutil.copy(out / "corr.json", dst.with_name("corr.json"))
        click.echo(f"published snapshot -> {dst}")


@macroflow_group.command("report")
@click.option("--artifacts", default=DEFAULT_ARTIFACTS, show_default=True)
@click.option("--run-id", default=None, help="Default: artifacts/latest.json pointer")
@click.option("--out", default="research/macroflow/report.md", show_default=True)
def report_cmd(artifacts: str, run_id: str | None, out: str) -> None:
    """Render research/macroflow/report.md from a run's metrics.json."""
    from quant.macroflow.report import write_report

    root = Path(artifacts)
    if run_id is None:
        run_id = json.loads((root / "latest.json").read_text())["run_id"]
    path = write_report(root / run_id, out)
    click.echo(f"report -> {path}")


def register(group: click.Group) -> None:
    group.add_command(macroflow_group)
