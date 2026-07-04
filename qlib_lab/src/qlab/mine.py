"""Expression-factor mining: qlib expressions -> IC scoring -> quant.vault artifacts.

The automation unit for "海量因子挖掘": a :class:`Recipe` declares instruments, span,
a dict of candidate expressions and a label; :func:`run_mining` evaluates every
candidate on the dumped bundle, scores daily cross-sectional IC / ICIR / Rank IC on
the evaluation window only, and persists survivors above the recipe threshold into
``quant.vault`` — where the main framework picks them up for the gated funnel
(``vault.load_factor_panel`` -> ``run_experiment``). qlib proposes; our gates dispose.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
import yaml
from quant import vault

from qlab.data import init_qlib

# Forward return the factor is scored against: next-day open-to-open style label used
# across qlib benchmarks (Ref(.,-2)/Ref(.,-1)-1 on close): tradeable, no same-bar peek.
DEFAULT_LABEL = "Ref($close,-2)/Ref($close,-1)-1"


@dataclass
class Recipe:
    """One declarative mining run."""

    name: str
    instruments: list[str]
    start: str
    end: str
    expressions: dict[str, str]  # factor name -> qlib expression
    universe: str = ""  # label for provenance (e.g. "us_dev25")
    region: str = "us"
    label: str = DEFAULT_LABEL
    eval_start: str = ""  # IC scored from here on (else: full span)
    ic_threshold: float = 0.02  # |mean daily rank IC| needed to persist
    family: str = "qlib_expr"
    extra: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_yaml(cls, path: Path) -> Recipe:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        return cls(**raw)


@dataclass
class MinedFactor:
    factor_id: str
    name: str
    expression: str
    metrics: dict[str, float]
    persisted: bool


def daily_ic(factor: pd.DataFrame, label: pd.DataFrame, *, rank: bool = True) -> pd.Series:
    """Per-day cross-sectional correlation between factor and label panels.

    Both inputs are wide (dates x instruments). Days with fewer than 3 joint
    observations yield NaN and are dropped.
    """
    f, y = factor.align(label, join="inner")
    if rank:
        f, y = f.rank(axis=1), y.rank(axis=1)
    fc = f.sub(f.mean(axis=1), axis=0)
    yc = y.sub(y.mean(axis=1), axis=0)
    joint = fc.notna() & yc.notna()
    fc, yc = fc.where(joint), yc.where(joint)
    cov = (fc * yc).sum(axis=1)
    denom = (fc.pow(2).sum(axis=1) * yc.pow(2).sum(axis=1)).pow(0.5)
    ic = cov / denom.replace(0.0, float("nan"))
    return ic.where(joint.sum(axis=1) >= 3).dropna()


def score(ic: pd.Series) -> dict[str, float]:
    if ic.empty:
        return {"ic": 0.0, "icir": 0.0, "n_days": 0.0}
    mean = float(ic.mean())
    std = float(ic.std())
    return {"ic": mean, "icir": mean / std if std > 0 else 0.0, "n_days": float(len(ic))}


def _features_panel(instruments: list[str], expr: str, start: str, end: str) -> pd.DataFrame:
    from qlib.data import D

    raw = D.features(instruments, [expr], start_time=start, end_time=end)
    wide = raw.iloc[:, 0].unstack(level="instrument")
    wide.index = pd.to_datetime(wide.index)
    return wide


def run_mining(
    recipe: Recipe,
    qlib_dir: Path,
    *,
    vault_root: Path | None = None,
    overwrite: bool = False,
) -> list[MinedFactor]:
    """Evaluate every candidate expression and persist survivors into quant.vault."""
    init_qlib(qlib_dir, region=recipe.region)
    label_panel = _features_panel(recipe.instruments, recipe.label, recipe.start, recipe.end)

    results: list[MinedFactor] = []
    for fname, expr in recipe.expressions.items():
        panel = _features_panel(recipe.instruments, expr, recipe.start, recipe.end)
        eval_panel = panel.loc[recipe.eval_start :] if recipe.eval_start else panel
        eval_label = label_panel.loc[recipe.eval_start :] if recipe.eval_start else label_panel
        rank_ic = daily_ic(eval_panel, eval_label, rank=True)
        plain_ic = daily_ic(eval_panel, eval_label, rank=False)
        metrics = score(rank_ic)
        metrics["rank_ic"] = metrics.pop("ic")
        metrics["rank_icir"] = metrics.pop("icir")
        metrics.update({k: v for k, v in score(plain_ic).items() if k in ("ic", "icir")})

        factor_id = f"{recipe.name}__{fname}"
        persisted = abs(metrics["rank_ic"]) >= recipe.ic_threshold
        if persisted:
            long = (
                panel.rename_axis(index="datetime", columns="instrument")
                .stack()
                .rename("value")
                .reset_index()
            )
            vault.save_factor(
                long,
                vault.FactorMeta(
                    factor_id=factor_id,
                    name=fname,
                    family=recipe.family,
                    source="qlib",
                    universe=recipe.universe,
                    start=recipe.start,
                    end=recipe.end,
                    recipe=expr,
                    metrics=metrics,
                ),
                root=vault_root,
                overwrite=overwrite,
            )
        results.append(
            MinedFactor(
                factor_id=factor_id,
                name=fname,
                expression=expr,
                metrics=metrics,
                persisted=persisted,
            )
        )
    return results
