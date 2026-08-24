"""Rolling-origin OOS evaluation + artifact writer.

Two protocols, chosen by ``TrainConfig.protocol``:

* ``"cpcv"`` (default since 2026-08-23) — Combinatorial Purged CV through
  :func:`quant.experiment.cpcv_learn.cpcv_predict`: every learner is fitted on each of the
  C(N,k) purged/embargoed splits (embargo = horizon) with de Prado uniqueness weights for the
  overlapping h-day labels, the pieces are stitched into C(N-1,k-1) full OOS paths, and the
  metrics report the *spread* across paths plus a PBO across the learner configs of each
  target. This is the repo's own machinery (``experiment.splits`` / ``overfitting``) finally
  driving a learner instead of sitting exported and unused.
* ``"yearly"`` — the original single-path yearly-block protocol, kept for comparison with the
  snapshots published before the switch:

* yearly test blocks; for test year Y the training set is every row whose outcome window
  ends before Y (purge = last ``horizon`` rows dropped), and Y is scored only if the training
  window spans ≥ ``min_train_years``;
* the same feature matrix goes to every model; each (model, target) is one trial, so the
  honest ``n_trials`` for any downstream gate is ``len(models) * len(targets)``;
* metrics are computed on OOS predictions only: ``r2_oos`` (vs. train-mean zero model),
  Spearman IC on all rows and on a non-overlapping stride-``horizon`` subsample, direction
  hit-rate, and per-year IC so a single regime cannot carry the headline.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from loguru import logger
from scipy.stats import spearmanr

from quant.experiment.cpcv_learn import CPCVPrediction, cpcv_pbo_from_predictions, cpcv_predict
from quant.macroflow.features import (
    FEATURE_GROUPS,
    FEATURE_IDS,
    build_features,
    load_levels,
    trading_grid,
)
from quant.macroflow.targets import TARGET_IDS, TARGET_NAMES, build_targets
from quant.model.learners import ModelSpec, fit_predict
from quant.model.weights import uniqueness_weights


@dataclass(frozen=True)
class TrainConfig:
    horizon: int = 21
    min_train_years: int = 8
    models: tuple[str, ...] = ("ridge", "lightgbm", "mlp")
    targets: tuple[str, ...] = tuple(TARGET_NAMES)
    feature_groups: tuple[str, ...] = tuple(FEATURE_GROUPS)
    start: str = "2003-01-01"
    device: str = "cpu"
    seed: int = 7
    min_feature_coverage: float = 0.6  # drop features with <60% non-NaN rows in the sample
    model_params: dict[str, dict[str, Any]] = field(default_factory=dict)
    protocol: str = "cpcv"  # "cpcv" | "yearly"
    n_groups: int = 6
    n_test_groups: int = 2

    def __post_init__(self) -> None:
        if self.protocol not in ("cpcv", "yearly"):
            raise ValueError(f"protocol must be 'cpcv' or 'yearly', got {self.protocol!r}")

    @property
    def n_trials(self) -> int:
        return len(self.models) * len(self.targets)


@dataclass
class OOSResult:
    preds: pd.DataFrame  # columns = f"{model}|{target}"
    metrics: pd.DataFrame  # index = (model, target)
    yearly_ic: pd.DataFrame  # index = year, columns = f"{model}|{target}"
    importance: dict[str, dict[str, float]]  # f"{model}|{target}" -> feature -> score
    features_used: list[str]
    pbo: dict[str, dict[str, Any]] = field(default_factory=dict)  # target -> cpcv_pbo report


def _features_for(cfg: TrainConfig) -> list[str]:
    cols: list[str] = []
    for g in cfg.feature_groups:
        cols.extend(FEATURE_GROUPS[g])
    return cols


def _ic(a: pd.Series, b: pd.Series) -> float:
    m = a.notna() & b.notna()
    if m.sum() < 10:
        return float("nan")
    return float(spearmanr(a[m], b[m]).statistic)


def rolling_oos(x: pd.DataFrame, y: pd.DataFrame, cfg: TrainConfig) -> OOSResult:
    """OOS evaluation over all (model, target) pairs under ``cfg.protocol``."""
    cov = x.notna().mean()
    keep = [c for c in x.columns if cov[c] >= cfg.min_feature_coverage]
    dropped = sorted(set(x.columns) - set(keep))
    if dropped:
        logger.info("macroflow: dropping low-coverage features {}", dropped)
    x = x[keep]
    if cfg.protocol == "cpcv":
        return _cpcv_oos(x, y, cfg, keep)
    return _yearly_oos(x, y, cfg, keep)


def _cpcv_oos(x: pd.DataFrame, y: pd.DataFrame, cfg: TrainConfig, keep: list[str]) -> OOSResult:
    weights = uniqueness_weights(pd.DatetimeIndex(x.index), horizon=cfg.horizon)
    preds: dict[str, pd.Series] = {}
    importance: dict[str, dict[str, float]] = {}
    cp_by_target: dict[str, dict[str, CPCVPrediction]] = {t: {} for t in cfg.targets}
    for model_name in cfg.models:
        spec = ModelSpec(model_name, cfg.model_params.get(model_name, {}))
        for tgt in cfg.targets:
            key = f"{model_name}|{tgt}"
            cp = cpcv_predict(
                x,
                y[tgt],
                spec,
                n_groups=cfg.n_groups,
                n_test_groups=cfg.n_test_groups,
                embargo=cfg.horizon,
                sample_weight=weights,
                device=cfg.device,
                seed=cfg.seed,
            )
            cp_by_target[tgt][model_name] = cp
            preds[key] = cp.mean_path
            importance[key] = cp.importance
            logger.info("macroflow cpcv {} paths={}", key, len(cp.paths))
    pred_df = pd.DataFrame(preds).reindex(x.index)
    rows, yearly = _score(pred_df, y, cfg)
    for row in rows:
        cp = cp_by_target[row["target"]][row["model"]]
        ics = cp.path_ic(y[row["target"]], stride=cfg.horizon)
        row["n_paths"] = len(cp.paths)
        row["ic_path_min"] = float(ics.min())
        row["ic_path_max"] = float(ics.max())
        row["ic_path_std"] = float(ics.std(ddof=0))
        row["ic_paths_positive"] = float((ics > 0).mean())
    pbo = {
        tgt: cpcv_pbo_from_predictions(
            cps,
            y[tgt],
            n_groups=cfg.n_groups,
            n_test_groups=cfg.n_test_groups,
            embargo=cfg.horizon,
        )
        for tgt, cps in cp_by_target.items()
        if len(cps) >= 2
    }
    metrics = pd.DataFrame(rows).set_index(["model", "target"]) if rows else pd.DataFrame()
    return OOSResult(
        preds=pred_df,
        metrics=metrics,
        yearly_ic=pd.DataFrame(yearly),
        importance=importance,
        features_used=keep,
        pbo=pbo,
    )


def _yearly_oos(x: pd.DataFrame, y: pd.DataFrame, cfg: TrainConfig, keep: list[str]) -> OOSResult:
    years = sorted({d.year for d in x.index})
    preds: dict[str, pd.Series] = {}
    importance: dict[str, dict[str, float]] = {}
    for model_name in cfg.models:
        spec = ModelSpec(model_name, cfg.model_params.get(model_name, {}))
        for tgt in cfg.targets:
            key = f"{model_name}|{tgt}"
            pieces: list[pd.Series] = []
            imp_acc: dict[str, float] = {}
            for yr in years:
                test_mask = x.index.year == yr
                cutoff = pd.Timestamp(f"{yr}-01-01", tz=x.index.tz)
                train_idx = x.index[x.index < cutoff]
                if len(train_idx) <= cfg.horizon:
                    continue
                train_idx = train_idx[: -cfg.horizon]  # purge: outcome windows crossing cutoff
                if (train_idx[-1] - train_idx[0]).days < cfg.min_train_years * 365:
                    continue
                tr = pd.concat([x.loc[train_idx], y.loc[train_idx, tgt]], axis=1).dropna(
                    subset=[tgt]
                )
                if len(tr) < 250:
                    continue
                xtr = tr[keep].to_numpy(dtype=float)
                ytr = tr[tgt].to_numpy(dtype=float)
                xte_df = x.loc[test_mask]
                if xte_df.empty:
                    continue
                fr = fit_predict(
                    spec,
                    xtr,
                    ytr,
                    xte_df.to_numpy(dtype=float),
                    keep,
                    device=cfg.device,
                    seed=cfg.seed,
                )
                pieces.append(pd.Series(fr.pred, index=xte_df.index))
                for k, v in fr.importance.items():
                    imp_acc[k] = imp_acc.get(k, 0.0) + v
            if pieces:
                preds[key] = pd.concat(pieces).sort_index()
                total = sum(imp_acc.values()) or 1.0
                importance[key] = {k: v / total for k, v in imp_acc.items()}
            logger.info("macroflow oos {} years={}", key, len(pieces))
    pred_df = pd.DataFrame(preds).reindex(x.index)
    metrics_rows, yearly = _score(pred_df, y, cfg)
    metrics = (
        pd.DataFrame(metrics_rows).set_index(["model", "target"])
        if metrics_rows
        else pd.DataFrame()
    )
    return OOSResult(
        preds=pred_df,
        metrics=metrics,
        yearly_ic=pd.DataFrame(yearly),
        importance=importance,
        features_used=keep,
    )


def _score(
    pred_df: pd.DataFrame, y: pd.DataFrame, cfg: TrainConfig
) -> tuple[list[dict[str, Any]], dict[str, pd.Series]]:
    """Per-(model,target) OOS metrics on a prediction frame + per-year IC."""
    metrics_rows: list[dict[str, Any]] = []
    yearly: dict[str, pd.Series] = {}
    for key in pred_df.columns:
        model_name, tgt = key.split("|")
        p, t = pred_df[key], y[tgt].reindex(pred_df.index)
        m = p.notna() & t.notna()
        p, t = p[m], t[m]
        if len(p) < 50:
            continue
        sse = float(((t - p) ** 2).sum())
        sst = float(((t - t.mean()) ** 2).sum())
        stride = p.iloc[:: cfg.horizon]
        yearly[key] = pd.Series(
            {
                yr: _ic(p[p.index.year == yr], t[t.index.year == yr])
                for yr in sorted(set(p.index.year))
            }
        )
        metrics_rows.append(
            {
                "model": model_name,
                "target": tgt,
                "n_oos": len(p),
                "years": len(yearly[key]),
                "r2_oos": 1.0 - sse / sst if sst > 0 else float("nan"),
                "ic": _ic(p, t),
                "ic_nonoverlap": _ic(stride, t.reindex(stride.index)),
                "hit_rate": float((np.sign(p) == np.sign(t)).mean()),
                "ic_years_positive": float((yearly[key] > 0).mean()),
            }
        )
    return metrics_rows, yearly


def run(cfg: TrainConfig, artifacts_dir: Path | str, *, run_id: str | None = None) -> Path:
    """End-to-end: load levels → features/targets → rolling OOS → write artifacts. Returns run dir."""
    levels = load_levels(sorted(set(FEATURE_IDS) | set(TARGET_IDS)), start=cfg.start)
    dates = trading_grid(levels)
    x_all = build_features(levels, dates)
    y_all = build_targets(levels, dates, horizon=cfg.horizon)
    x = x_all[_features_for(cfg)]
    res = rolling_oos(x, y_all[list(cfg.targets)], cfg)

    run_id = run_id or datetime.now(tz=UTC).strftime("%Y%m%dT%H%M%SZ")
    out = Path(artifacts_dir) / run_id
    out.mkdir(parents=True, exist_ok=True)
    res.preds.to_parquet(out / "preds.parquet")
    x_all.to_parquet(out / "features.parquet")
    y_all.to_parquet(out / "targets.parquet")
    corr = x_all.corr(method="spearman")
    latest_feat = x_all.iloc[-1].dropna()
    latest_pred = res.preds.iloc[-1].dropna() if not res.preds.empty else pd.Series(dtype=float)
    feat_target_ic = {
        tgt: {f: _ic(x_all[f], y_all[tgt]) for f in x_all.columns} for tgt in cfg.targets
    }
    summary = {
        "run_id": run_id,
        "generated_at": datetime.now(tz=UTC).isoformat(),
        "config": {**asdict(cfg), "n_trials": cfg.n_trials},
        "sample": {
            "start": str(dates[0].date()),
            "end": str(dates[-1].date()),
            "n_days": len(dates),
        },
        "features_used": res.features_used,
        "target_names": {t: TARGET_NAMES[t] for t in cfg.targets},
        "metrics": res.metrics.reset_index().to_dict(orient="records"),
        "yearly_ic": {
            k: {str(i): (None if pd.isna(v) else float(v)) for i, v in s.items()}
            for k, s in res.yearly_ic.items()
        },
        "importance": res.importance,
        "pbo": res.pbo,
        "feature_target_ic": feat_target_ic,
        "latest_features": {k: float(v) for k, v in latest_feat.items()},
        "latest_predictions": {k: float(v) for k, v in latest_pred.items()},
        "latest_date": str(dates[-1].date()),
    }
    (out / "metrics.json").write_text(json.dumps(summary, indent=1, default=_json_default))
    (out / "corr.json").write_text(
        json.dumps(
            {"columns": list(corr.columns), "values": np.nan_to_num(corr.to_numpy()).tolist()}
        )
    )
    (Path(artifacts_dir) / "latest.json").write_text(json.dumps({"run_id": run_id}))
    logger.info("macroflow run {} written to {}", run_id, out)
    return out


def _json_default(o: Any) -> Any:
    if isinstance(o, (np.floating, np.integer)):
        return None if (isinstance(o, np.floating) and np.isnan(o)) else o.item()
    if isinstance(o, float) and np.isnan(o):
        return None
    return str(o)
