"""quant.macroflow — features/targets causality, model seam, rolling OOS protocol (hermetic)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quant.macroflow.features import FEATURE_GROUPS, FEATURE_IDS, build_features, trading_grid
from quant.macroflow.model import ModelSpec, fit_predict
from quant.macroflow.report import render_markdown
from quant.macroflow.targets import TARGET_IDS, TARGET_NAMES, build_targets
from quant.macroflow.train import TrainConfig, rolling_oos


def _levels(n_days: int = 2600, seed: int = 3) -> pd.DataFrame:
    """Synthetic level panel on a daily calendar covering every id the builders consume."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2010-01-01", periods=n_days, freq="D", tz="UTC")
    ids = sorted(set(FEATURE_IDS) | set(TARGET_IDS))
    data = {}
    for sid in ids:
        walk = np.cumsum(rng.normal(0, 0.01, n_days))
        data[sid] = 100.0 * np.exp(walk)
    df = pd.DataFrame(data, index=idx)
    # monthly series only print on the 1st; weekly on Wednesdays; rates in percent
    for sid in ["M2_US", "M1_US", "M2_EA", "M2_JP", "M2_CN", "M1_CN", "BOJ_ASSETS"]:
        df.loc[idx.day != 1, sid] = np.nan
    for sid in ["FED_WALCL", "US_TGA", "FED_RESERVES", "ECB_ASSETS"]:
        df.loc[idx.dayofweek != 2, sid] = np.nan
    for sid in ["SOFR", "EFFR", "IORB", "UST10Y", "UST2Y", "UST3M", "HY_OAS"]:
        df[sid] = 3.0 + 0.5 * np.sin(np.arange(n_days) / 90.0)
    df["PM_FED_CUT_NEXT"] = rng.uniform(0, 1, n_days)
    # weekend gaps on the price anchor so trading_grid is a business-day grid
    df.loc[idx.dayofweek >= 5, "SPX"] = np.nan
    return df


def test_feature_groups_cover_every_feature_exactly_once() -> None:
    levels = _levels(800)
    x = build_features(levels)
    grouped = [c for cols in FEATURE_GROUPS.values() for c in cols]
    assert sorted(grouped) == sorted(x.columns)
    assert len(grouped) == len(set(grouped))


def test_features_are_causal_to_level_edits() -> None:
    """Changing a level at T must not change any feature row strictly before T."""
    levels = _levels(1200)
    dates = trading_grid(levels)
    base = build_features(levels, dates)
    bumped = levels.copy()
    t = levels.index[900]
    bumped.loc[t:, :] = bumped.loc[t:, :] * 1.5
    after = build_features(bumped, dates)
    before_t = dates[dates < t]
    pd.testing.assert_frame_equal(base.loc[before_t], after.loc[before_t])


def test_monthly_money_features_respect_publication_lag() -> None:
    """A new M2 print dated the 1st must not move m2 features until pub_lag_bdays later."""
    levels = _levels(1500)
    dates = trading_grid(levels)
    base = build_features(levels, dates)
    bumped = levels.copy()
    print_date = pd.Timestamp("2013-03-01", tz="UTC")
    bumped.loc[print_date, "M2_US"] = bumped.loc[print_date, "M2_US"] * 2.0
    after = build_features(bumped, dates)
    diff = (after["m2_us_chg_252"] - base["m2_us_chg_252"]).abs().fillna(0.0)
    first_move = diff[diff > 1e-12].index.min()
    assert first_move >= print_date + pd.tseries.offsets.BDay(20)


def test_targets_are_forward_and_nan_at_the_end() -> None:
    levels = _levels(600)
    dates = trading_grid(levels)
    y = build_targets(levels, dates, horizon=21)
    assert list(y.columns) == list(TARGET_NAMES)
    assert y.iloc[-21:]["spx"].isna().all()
    spx = levels["SPX"].reindex(levels.index.union(dates)).ffill().reindex(dates)
    expected = np.log(spx.shift(-21) / spx)
    pd.testing.assert_series_equal(y["spx"], expected.rename("spx"), check_names=False)


@pytest.mark.parametrize("kind", ["ridge", "lightgbm"])
def test_fit_predict_recovers_a_linear_signal(kind: str) -> None:
    # ridge is pure numpy and always runs; lightgbm lives in the optional [ml] extra, which
    # CI does not install — the seam raises a clear ImportError there rather than falling back
    # to another learner, so the test skips instead of asserting on a model that never ran.
    if kind == "lightgbm":
        pytest.importorskip("lightgbm")
    rng = np.random.default_rng(0)
    x = rng.normal(size=(2000, 5))
    y = 2.0 * x[:, 0] - 1.0 * x[:, 1] + rng.normal(scale=0.1, size=2000)
    res = fit_predict(ModelSpec(kind), x[:1500], y[:1500], x[1500:], [f"f{i}" for i in range(5)])
    corr = np.corrcoef(res.pred, y[1500:])[0, 1]
    assert corr > 0.9
    top = max(res.importance, key=res.importance.get)
    assert top in {"f0", "f1"}


def test_fit_predict_mlp_runs_on_cpu() -> None:
    pytest.importorskip("torch")
    rng = np.random.default_rng(1)
    x = rng.normal(size=(600, 4))
    y = x[:, 0] ** 2 - x[:, 1] + rng.normal(scale=0.1, size=600)
    res = fit_predict(
        ModelSpec("mlp", {"epochs": 60, "hidden": 16}), x[:500], y[:500], x[500:], list("abcd")
    )
    assert res.pred.shape == (100,)
    assert np.isfinite(res.pred).all()


def test_unknown_model_kind_rejected() -> None:
    with pytest.raises(ValueError):
        ModelSpec("xgboost")


def test_rolling_oos_trains_strictly_before_each_test_year(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every fit for test year Y sees only rows whose outcome window ends before Y (purge)."""
    import quant.macroflow.train as train_mod

    rng = np.random.default_rng(5)
    idx = pd.bdate_range("2005-01-01", "2020-12-31", tz="UTC")
    n = len(idx)
    x = pd.DataFrame(rng.normal(size=(n, 3)), index=idx, columns=["a", "b", "c"])
    y = pd.DataFrame({"spx": rng.normal(size=n)}, index=idx)
    seen: list[tuple[int, int]] = []
    real = train_mod.fit_predict

    def spy(spec, xtr, ytr, xte, names, **kw):  # type: ignore[no-untyped-def]
        seen.append((len(xtr), len(xte)))
        return real(spec, xtr, ytr, xte, names, **kw)

    monkeypatch.setattr(train_mod, "fit_predict", spy)
    cfg = TrainConfig(
        models=("ridge",), targets=("spx",), min_train_years=5, horizon=21, protocol="yearly"
    )
    res = rolling_oos(x, y, cfg)
    years = sorted(set(res.preds.dropna().index.year))
    assert years[0] >= 2010  # >= 5 training years before the first scored year
    # training rows for test year Y == rows before Y minus the purge, minus NaN targets
    for (n_tr, n_te), yr in zip(seen, years, strict=True):
        before = int((idx < pd.Timestamp(f"{yr}-01-01", tz="UTC")).sum())
        assert n_tr == before - cfg.horizon
        assert n_te == int((idx.year == yr).sum())
    assert res.metrics.loc[("ridge", "spx"), "years"] == len(years)
    assert cfg.n_trials == 1


def test_render_markdown_lists_every_metric_row(tmp_path: Path) -> None:
    summary = {
        "run_id": "t",
        "generated_at": "now",
        "sample": {"start": "2005-01-01", "end": "2020-12-31", "n_days": 10},
        "config": {"horizon": 21, "models": ["ridge"], "n_trials": 1, "min_train_years": 8},
        "metrics": [
            {
                "model": "ridge",
                "target": "spx",
                "n_oos": 100,
                "years": 3,
                "r2_oos": -0.01,
                "ic": 0.02,
                "ic_nonoverlap": None,
                "hit_rate": 0.51,
                "ic_years_positive": 0.5,
            }
        ],
        "importance": {"ridge|spx": {"a": 0.7, "b": 0.3}},
        "latest_predictions": {"ridge|spx": 0.001},
        "latest_date": "2020-12-31",
        "features_used": ["a", "b"],
    }
    md = render_markdown(summary)
    assert "| ridge | spx | 100 | 3 | -0.010 | +0.020 | — | +0.510 | +0.50 |" in md
    assert "n_trials = 1" in md
    (tmp_path / "m.json").write_text(json.dumps(summary))


def test_cpcv_protocol_reports_a_distribution_over_paths_and_a_pbo() -> None:
    """Default protocol is CPCV: metrics carry per-path spread + PBO, not one fragile number."""
    rng = np.random.default_rng(11)
    idx = pd.bdate_range("2006-01-01", "2020-12-31", tz="UTC")
    n = len(idx)
    x = pd.DataFrame(rng.normal(size=(n, 3)), index=idx, columns=["a", "b", "c"])
    y = pd.DataFrame({"spx": 0.5 * x["a"] + rng.normal(size=n)}, index=idx)
    cfg = TrainConfig(models=("ridge", "pcr"), targets=("spx",), horizon=21)
    assert cfg.protocol == "cpcv"
    res = rolling_oos(x, y, cfg)
    row = res.metrics.loc[("ridge", "spx")]
    assert row["n_paths"] >= 5
    # the headline ic is on the path-averaged prediction (less noisy than any single path),
    # so it may sit above the per-path max; the spread itself is what must be reported
    assert row["ic_path_min"] <= row["ic_path_max"]
    assert row["ic_path_std"] >= 0.0
    assert row["ic_paths_positive"] == 1.0  # a real signal is positive on every path
    assert row["ic"] > 0.3
    assert 0.0 <= res.pbo["spx"]["pbo"] <= 1.0
    assert res.pbo["spx"]["n_configs"] == 2
    assert cfg.n_trials == 2


def test_cpcv_protocol_weights_overlapping_labels_by_uniqueness(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The trainer hands uniqueness weights to the learner — every split sees a weight vector
    whose interior is ~1/horizon, not the equal weights that overstate n by ~horizon."""
    import quant.experiment.cpcv_learn as cl

    seen: list[np.ndarray] = []
    real = cl.fit_predict

    def spy(spec, xtr, ytr, xte, names, **kw):  # type: ignore[no-untyped-def]
        if kw.get("sample_weight") is not None:
            seen.append(np.asarray(kw["sample_weight"]))
        return real(spec, xtr, ytr, xte, names, **kw)

    monkeypatch.setattr(cl, "fit_predict", spy)
    rng = np.random.default_rng(12)
    idx = pd.bdate_range("2006-01-01", "2018-12-31", tz="UTC")
    n = len(idx)
    x = pd.DataFrame(rng.normal(size=(n, 3)), index=idx, columns=["a", "b", "c"])
    y = pd.DataFrame({"spx": rng.normal(size=n)}, index=idx)
    rolling_oos(x, y, TrainConfig(models=("ridge",), targets=("spx",), horizon=21))
    assert seen, "no split received sample weights"
    interior = np.concatenate([w[30:-30] for w in seen if len(w) > 60])
    assert np.median(interior) == pytest.approx(1.0 / 21, rel=0.25)


def test_yearly_protocol_is_still_available_for_comparison() -> None:
    rng = np.random.default_rng(13)
    idx = pd.bdate_range("2004-01-01", "2020-12-31", tz="UTC")
    n = len(idx)
    x = pd.DataFrame(rng.normal(size=(n, 3)), index=idx, columns=["a", "b", "c"])
    y = pd.DataFrame({"spx": rng.normal(size=n)}, index=idx)
    res = rolling_oos(x, y, TrainConfig(models=("ridge",), targets=("spx",), protocol="yearly"))
    assert res.metrics.loc[("ridge", "spx"), "years"] >= 8
    assert res.pbo == {}
