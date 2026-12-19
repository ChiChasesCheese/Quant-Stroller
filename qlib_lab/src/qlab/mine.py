"""Expression-factor mining: qlib expressions -> IC scoring -> quant.vault artifacts.

The automation unit for "mass factor mining": a :class:`Recipe` declares instruments, span,
a dict of candidate expressions and a label; :func:`run_mining` evaluates every
candidate on the dumped bundle, scores daily cross-sectional IC / ICIR / Rank IC on
the evaluation window only, and persists survivors above the recipe threshold into
``quant.vault`` — where the main framework picks them up for the gated funnel
(``vault.load_factor_panel`` -> ``run_experiment``). qlib proposes; our gates dispose.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd
import yaml
from quant import vault

from qlab.data import init_qlib

# Forward return the factor is scored against: next-day open-to-open style label used
# across qlib benchmarks (Ref(.,-2)/Ref(.,-1)-1 on close): tradeable, no same-bar peek.
DEFAULT_LABEL = "Ref($close,-2)/Ref($close,-1)-1"


@dataclass
class Recipe:
    """One declarative mining run.

    Two modes, picked by which fields are set:

    - **expression mining** — ``expressions`` maps factor names to qlib expressions;
      each is IC-scored on the eval window (``run_mining``).
    - **model mining** — ``handler`` names a preset feature set (``alpha158``) and
      ``segments`` gives train/valid/test spans; a LightGBM model is trained and its
      *test-segment prediction* is the mined factor (``run_model_mining``).
    """

    name: str
    instruments: list[str] | str  # explicit codes, or "all" = every name in the bundle
    start: str
    end: str
    expressions: dict[str, str] = field(default_factory=dict)  # factor name -> expression
    universe: str = ""  # label for provenance (e.g. "us_dev25")
    region: str = "us"
    label: str = DEFAULT_LABEL
    eval_start: str = ""  # IC scored from here on (else: full span)
    ic_threshold: float = 0.02  # |mean daily rank IC| needed to persist
    family: str = "qlib_expr"
    handler: str = ""  # "alpha158" -> model mining
    model: dict[str, Any] = field(default_factory=dict)  # LGBModel kwargs
    segments: dict[str, list[str]] = field(default_factory=dict)  # train/valid/test [start,end]
    # Optional self-contained data spec so `qlab pipeline` can stage+dump+mine from one
    # yaml: {source: baseline|cn|panel, staging, qlib_dir, universe?/parquet?/symbols?}
    bundle: dict[str, str] = field(default_factory=dict)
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


def _resolve_instruments(instruments: list[str] | str) -> list[str]:
    """Expand ``"all"`` to every instrument in the initialized bundle (fornax panels
    carry thousands of names — enumerating them in a yaml recipe doesn't scale)."""
    if isinstance(instruments, str):
        if instruments != "all":
            raise ValueError(f"instruments must be a list or 'all', got {instruments!r}")
        from qlib.data import D

        return sorted(
            str(s).upper() for s in D.list_instruments(D.instruments("all"), as_list=True)
        )
    return instruments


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
    instruments = _resolve_instruments(recipe.instruments)
    label_panel = _features_panel(instruments, recipe.label, recipe.start, recipe.end)

    results: list[MinedFactor] = []
    for fname, expr in recipe.expressions.items():
        panel = _features_panel(instruments, expr, recipe.start, recipe.end)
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
                    # honest multiple-testing provenance: the funnel's Deflated Sharpe
                    # must pay for the whole candidate set, not just this survivor
                    extra={"n_candidates": len(recipe.expressions)},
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


def run_model_mining(
    recipe: Recipe,
    qlib_dir: Path,
    *,
    vault_root: Path | None = None,
    overwrite: bool = False,
) -> MinedFactor:
    """Train a model on a preset qlib feature set; the OOS prediction IS the mined factor.

    qlib-native path (Alpha158 handler -> DatasetH -> LGBModel); the prediction on the
    *test* segment only is scored and persisted, so the factor values in the vault are
    strictly out-of-sample relative to training. Requires ``recipe.handler='alpha158'``
    and ``recipe.segments`` with train/valid/test ``[start, end]`` spans.
    """
    if recipe.handler != "alpha158":
        raise ValueError(f"unsupported handler {recipe.handler!r} (supported: 'alpha158')")
    for seg in ("train", "valid", "test"):
        if seg not in recipe.segments:
            raise ValueError(f"recipe.segments missing {seg!r}")

    init_qlib(qlib_dir, region=recipe.region)
    instruments = _resolve_instruments(recipe.instruments)
    from qlib.contrib.data.handler import Alpha158
    from qlib.contrib.model.gbdt import LGBModel
    from qlib.data.dataset import DatasetH

    train = recipe.segments["train"]
    handler = Alpha158(
        instruments=instruments,
        start_time=recipe.start,
        end_time=recipe.end,
        fit_start_time=train[0],
        fit_end_time=train[1],
    )
    dataset = DatasetH(
        handler=handler,
        segments={k: (v[0], v[1]) for k, v in recipe.segments.items()},
    )
    params: dict[str, Any] = {"num_leaves": 31, "num_boost_round": 100, **recipe.model}
    model = LGBModel(**params)
    model.fit(dataset)
    pred = model.predict(dataset, segment="test")

    panel = pred.unstack(level="instrument")
    panel.index = pd.to_datetime(panel.index)
    test = recipe.segments["test"]
    label_panel = _features_panel(instruments, recipe.label, test[0], test[1])
    rank_ic = daily_ic(panel, label_panel, rank=True)
    plain_ic = daily_ic(panel, label_panel, rank=False)
    metrics = score(rank_ic)
    metrics["rank_ic"] = metrics.pop("ic")
    metrics["rank_icir"] = metrics.pop("icir")
    metrics.update({k: v for k, v in score(plain_ic).items() if k in ("ic", "icir")})

    factor_id = f"{recipe.name}__pred"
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
                name=f"{recipe.name}_pred",
                family="qlib_model",
                source="qlib",
                universe=recipe.universe,
                start=test[0],
                end=test[1],
                recipe=f"{recipe.handler}+lgb {params}",
                metrics=metrics,
                extra={"n_candidates": 1, "segments": recipe.segments},
            ),
            root=vault_root,
            overwrite=overwrite,
        )
    return MinedFactor(
        factor_id=factor_id,
        name=f"{recipe.name}_pred",
        expression=f"{recipe.handler}+lgb",
        metrics=metrics,
        persisted=persisted,
    )
