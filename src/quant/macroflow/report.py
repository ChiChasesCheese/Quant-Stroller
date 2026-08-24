"""Markdown report from a macroflow run's ``metrics.json`` — the narrative twin of the artifacts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def load_summary(run_dir: Path | str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((Path(run_dir) / "metrics.json").read_text())
    return data


def _f(v: Any, nd: int = 3) -> str:
    if v is None:
        return "—"
    try:
        return f"{float(v):+.{nd}f}"
    except (TypeError, ValueError):
        return str(v)


def render_markdown(summary: dict[str, Any]) -> str:
    cfg = summary["config"]
    lines = [
        f"# macroflow run `{summary['run_id']}`",
        "",
        f"Generated {summary['generated_at']} · sample {summary['sample']['start']} → "
        f"{summary['sample']['end']} ({summary['sample']['n_days']} trading days) · horizon "
        f"{cfg['horizon']}d · models {', '.join(cfg['models'])} · **n_trials = {cfg['n_trials']}**",
        "",
        "Protocol: yearly-block rolling OOS, expanding train window (≥ "
        f"{cfg['min_train_years']}y), purge = horizon, features standardized on train only. "
        "Metrics are OOS-only. Standing prior: macro state predicts *volatility*, not return.",
        "",
        "## OOS metrics (model x target)",
        "",
        "| model | target | n | years | R² OOS | IC | IC non-overlap | hit | yrs IC>0 |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for m in summary["metrics"]:
        lines.append(
            f"| {m['model']} | {m['target']} | {m['n_oos']} | {m['years']} | {_f(m['r2_oos'])} | "
            f"{_f(m['ic'])} | {_f(m['ic_nonoverlap'])} | {_f(m['hit_rate'])} | "
            f"{_f(m['ic_years_positive'], 2)} |"
        )
    lines += ["", "## Reading the table", ""]
    lines.append(
        "- A return target (spx / em_vs_us / btc_vs_spx / dxy / credit / ust10y_chg) with "
        "R² OOS ≤ 0 and IC non-overlap inside ±0.05 is the null: liquidity flows add no "
        "return-side edge beyond what price already carries."
    )
    lines.append(
        "- `spx_fwd_rv` is the control: the macro-volatility law is expected to show R² OOS "
        "well above 0 for every model; if it does not, the pipeline is broken, not the thesis."
    )
    lines.append(
        "- `yrs IC>0` below ~0.6 means a single regime carries the headline IC — treat as noise."
    )
    if any("n_paths" in m for m in summary["metrics"]):
        lines += ["", "## CPCV path spread (non-overlapping IC per path)", ""]
        lines.append("| model | target | paths | IC min | IC max | IC std | paths IC>0 |")
        lines.append("|---|---|---:|---:|---:|---:|---:|")
        for m in summary["metrics"]:
            if "n_paths" not in m:
                continue
            lines.append(
                f"| {m['model']} | {m['target']} | {m['n_paths']} | {_f(m['ic_path_min'])} | "
                f"{_f(m['ic_path_max'])} | {_f(m['ic_path_std'])} | {_f(m['ic_paths_positive'], 2)} |"
            )
    if summary.get("pbo"):
        lines += ["", "## Probability of backtest overfitting (across learners, per target)", ""]
        lines.append("| target | PBO | configs |")
        lines.append("|---|---:|---:|")
        for tgt, rep in summary["pbo"].items():
            lines.append(f"| {tgt} | {_f(rep.get('pbo'))} | {rep.get('n_configs')} |")
        lines.append("")
        lines.append(
            "- PBO ~0.5 = the in-sample best learner is a coin flip out of sample; -> 1 means the "
            "IS winner systematically reverses. Read together with the path spread above."
        )
    lines += ["", "## Top features by OOS importance", ""]
    for key, imp in summary.get("importance", {}).items():
        top = sorted(imp.items(), key=lambda kv: -kv[1])[:6]
        lines.append(f"- **{key}**: " + ", ".join(f"{k} {v:.2f}" for k, v in top))
    lines += ["", "## Latest snapshot", "", f"As of {summary['latest_date']}:", ""]
    lp = summary.get("latest_predictions", {})
    if lp:
        lines.append("| model|target | predicted " + f"{cfg['horizon']}d outcome |")
        lines.append("|---|---:|")
        for k, v in lp.items():
            lines.append(f"| {k} | {_f(v, 4)} |")
    lines += [
        "",
        f"Features used ({len(summary['features_used'])}): " + ", ".join(summary["features_used"]),
        "",
    ]
    return "\n".join(lines)


def write_report(run_dir: Path | str, out_path: Path | str) -> Path:
    text = render_markdown(load_summary(run_dir))
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text)
    return out
