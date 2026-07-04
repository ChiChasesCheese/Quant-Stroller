"""qlab.mine — IC math on hand-built panels + end-to-end mining into quant.vault."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
from quant import vault

from qlab.mine import Recipe, daily_ic, run_mining, score


def _panels() -> tuple[pd.DataFrame, pd.DataFrame]:
    idx = pd.to_datetime(["2024-01-02", "2024-01-03"])
    cols = ["A", "B", "C", "D"]
    factor = pd.DataFrame([[1, 2, 3, 4], [4, 3, 2, 1]], index=idx, columns=cols, dtype=float)
    label_up = pd.DataFrame(
        [[10, 20, 30, 40], [40, 30, 20, 10]], index=idx, columns=cols, dtype=float
    )
    return factor, label_up


def test_daily_ic_perfect_rank_correlation() -> None:
    factor, label = _panels()
    ic = daily_ic(factor, label, rank=True)
    assert len(ic) == 2
    assert ic.iloc[0] == pytest.approx(1.0)
    assert ic.iloc[1] == pytest.approx(1.0)


def test_daily_ic_sign_flip() -> None:
    factor, label = _panels()
    ic = daily_ic(-factor, label, rank=True)
    assert ic.iloc[0] == pytest.approx(-1.0)


def test_daily_ic_needs_three_joint_obs() -> None:
    factor, label = _panels()
    factor.iloc[0, :2] = float("nan")  # only 2 joint names on day 1
    ic = daily_ic(factor, label, rank=True)
    assert len(ic) == 1  # day 1 dropped


def test_score() -> None:
    ic = pd.Series([0.1, 0.2, 0.3])
    s = score(ic)
    assert s["ic"] == pytest.approx(0.2)
    assert s["icir"] == pytest.approx(0.2 / ic.std())
    assert s["n_days"] == 3.0
    assert score(pd.Series(dtype=float)) == {"ic": 0.0, "icir": 0.0, "n_days": 0.0}


def _recipe(**kw: object) -> Recipe:
    base: dict = {
        "name": "smoke",
        "instruments": ["AAA", "BBB", "CCC", "DDD"],
        "start": "2022-01-03",
        "end": "2023-11-30",
        "expressions": {
            "mom20": "Ref($close,20)/$close-1",
            "vol_ratio10": "Mean($volume,10)/($volume+1e-12)",
        },
        "universe": "synthetic4",
        "eval_start": "2022-07-01",
    }
    base.update(kw)
    return Recipe(**base)


def test_run_mining_persists_survivors(bundle: Path, tmp_path: Path) -> None:
    results = run_mining(_recipe(ic_threshold=0.0), bundle, vault_root=tmp_path)
    assert len(results) == 2
    assert all(r.persisted for r in results)  # threshold 0 keeps everything
    for r in results:
        assert set(r.metrics) >= {"rank_ic", "rank_icir", "ic", "icir", "n_days"}

    listing = vault.list_factors(root=tmp_path)
    assert len(listing) == 2
    assert set(listing["source"]) == {"qlib"}

    panel = vault.load_factor_panel("smoke__mom20", root=tmp_path)
    assert list(panel.columns) == ["AAA", "BBB", "CCC", "DDD"]
    assert len(panel) > 400
    _, meta = vault.load_factor("smoke__mom20", root=tmp_path)
    assert meta.recipe == "Ref($close,20)/$close-1"
    assert meta.universe == "synthetic4"


def test_run_mining_threshold_filters(bundle: Path, tmp_path: Path) -> None:
    results = run_mining(_recipe(ic_threshold=1.1), bundle, vault_root=tmp_path)
    assert not any(r.persisted for r in results)  # |rank IC| can never reach 1.1
    assert vault.list_factors(root=tmp_path).empty


def test_recipe_from_yaml(tmp_path: Path) -> None:
    y = tmp_path / "r.yaml"
    y.write_text(
        "name: demo\ninstruments: [AAA]\nstart: '2022-01-03'\nend: '2022-12-30'\n"
        "expressions:\n  mom5: Ref($close,5)/$close-1\n",
        encoding="utf-8",
    )
    r = Recipe.from_yaml(y)
    assert r.name == "demo"
    assert r.expressions == {"mom5": "Ref($close,5)/$close-1"}
    assert r.ic_threshold == 0.02


def test_run_mining_records_n_candidates(bundle: Path, tmp_path: Path) -> None:
    run_mining(_recipe(ic_threshold=0.0), bundle, vault_root=tmp_path)
    _, meta = vault.load_factor("smoke__mom20", root=tmp_path)
    assert meta.extra["n_candidates"] == 2


def test_run_model_mining(bundle: Path, tmp_path: Path) -> None:
    from qlab.mine import run_model_mining

    recipe = _recipe(
        name="lgbdemo",
        expressions={},
        handler="alpha158",
        model={"num_leaves": 7, "num_boost_round": 15, "early_stopping_rounds": 5},
        segments={
            "train": ["2022-01-03", "2023-03-31"],
            "valid": ["2023-04-01", "2023-07-31"],
            "test": ["2023-08-01", "2023-11-30"],
        },
        ic_threshold=0.0,  # synthetic data: persist regardless of IC
    )
    mined = run_model_mining(recipe, bundle, vault_root=tmp_path)
    assert mined.factor_id == "lgbdemo__pred"
    assert mined.persisted
    assert set(mined.metrics) >= {"rank_ic", "rank_icir", "ic", "icir", "n_days"}

    panel = vault.load_factor_panel("lgbdemo__pred", root=tmp_path)
    assert panel.index.min() >= pd.Timestamp("2023-08-01")  # strictly OOS values only
    assert panel.index.max() <= pd.Timestamp("2023-11-30")
    _, meta = vault.load_factor("lgbdemo__pred", root=tmp_path)
    assert meta.family == "qlib_model"
    assert meta.extra["n_candidates"] == 1


def test_run_model_mining_validates_recipe(bundle: Path, tmp_path: Path) -> None:
    from qlab.mine import run_model_mining

    with pytest.raises(ValueError, match="handler"):
        run_model_mining(_recipe(handler="alpha999"), bundle, vault_root=tmp_path)
    with pytest.raises(ValueError, match="segments"):
        run_model_mining(_recipe(handler="alpha158"), bundle, vault_root=tmp_path)


def test_run_mining_instruments_all(bundle: Path, tmp_path: Path) -> None:
    results = run_mining(_recipe(instruments="all", ic_threshold=0.0), bundle, vault_root=tmp_path)
    panel = vault.load_factor_panel("smoke__mom20", root=tmp_path)
    assert list(panel.columns) == ["AAA", "BBB", "CCC", "DDD"]  # resolved from the bundle
    assert len(results) == 2
