"""quant.vault — the unified factor/strategy/book artifact store.

Contract under test:
- save_* writes <root>/<kind>/<id>/ with parquet payloads + meta.json, refuses silent
  overwrite, and round-trips both data and metadata exactly.
- load_factor_panel pivots the long frame into the wide dates x instruments panel the
  cross-section machinery consumes.
- list_* aggregates meta.json rows into a DataFrame (empty frame when nothing saved).
- the root resolves from the explicit argument first, then QUANT_ARTIFACTS_DIR.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from quant import vault


def _factor_values() -> pd.DataFrame:
    dates = pd.to_datetime(["2024-01-02", "2024-01-03"])
    rows = [
        {"datetime": d, "instrument": sym, "value": float(i)}
        for i, (d, sym) in enumerate((d, s) for d in dates for s in ("AAA", "BBB"))
    ]
    return pd.DataFrame(rows)


def _factor_meta() -> vault.FactorMeta:
    return vault.FactorMeta(
        factor_id="mom20_us_v1",
        name="mom20",
        family="momentum",
        source="qlib",
        universe="us_dev25",
        start="2024-01-02",
        end="2024-01-03",
        recipe="Ref($close,20)/$close-1",
        metrics={"ic": 0.031, "icir": 0.42, "rank_ic": 0.028},
    )


def test_factor_roundtrip(tmp_path: Path) -> None:
    values = _factor_values()
    meta = _factor_meta()
    out = vault.save_factor(values, meta, root=tmp_path)
    assert out == tmp_path / "factors" / "mom20_us_v1"
    assert (out / "values.parquet").is_file() and (out / "meta.json").is_file()

    loaded, loaded_meta = vault.load_factor("mom20_us_v1", root=tmp_path)
    pd.testing.assert_frame_equal(loaded, values)
    assert loaded_meta == meta
    assert loaded_meta.metrics["icir"] == pytest.approx(0.42)


def test_factor_panel_pivot(tmp_path: Path) -> None:
    vault.save_factor(_factor_values(), _factor_meta(), root=tmp_path)
    panel = vault.load_factor_panel("mom20_us_v1", root=tmp_path)
    assert list(panel.columns) == ["AAA", "BBB"]
    assert len(panel) == 2
    assert panel.loc[pd.Timestamp("2024-01-02"), "BBB"] == 1.0


def test_save_refuses_silent_overwrite(tmp_path: Path) -> None:
    vault.save_factor(_factor_values(), _factor_meta(), root=tmp_path)
    with pytest.raises(FileExistsError):
        vault.save_factor(_factor_values(), _factor_meta(), root=tmp_path)
    # explicit overwrite is allowed and replaces the payload
    vault.save_factor(_factor_values(), _factor_meta(), root=tmp_path, overwrite=True)


def test_factor_values_schema_enforced(tmp_path: Path) -> None:
    bad = pd.DataFrame({"date": ["2024-01-02"], "sym": ["AAA"], "value": [1.0]})
    with pytest.raises(ValueError, match="datetime"):
        vault.save_factor(bad, _factor_meta(), root=tmp_path)


def test_factor_id_must_be_path_safe(tmp_path: Path) -> None:
    meta = _factor_meta()
    meta.factor_id = "../evil"
    with pytest.raises(ValueError, match="factor_id"):
        vault.save_factor(_factor_values(), meta, root=tmp_path)


def test_list_factors(tmp_path: Path) -> None:
    assert vault.list_factors(root=tmp_path).empty
    vault.save_factor(_factor_values(), _factor_meta(), root=tmp_path)
    listing = vault.list_factors(root=tmp_path)
    assert len(listing) == 1
    assert listing.iloc[0]["factor_id"] == "mom20_us_v1"
    assert listing.iloc[0]["source"] == "qlib"


def test_strategy_roundtrip(tmp_path: Path) -> None:
    equity = pd.Series(
        [1.0, 1.01, 0.99],
        index=pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04"]),
        name="equity",
    )
    meta = vault.StrategyMeta(
        strategy_id="mom20_ls_v1",
        name="mom20 long-short",
        factor_ids=["mom20_us_v1"],
        exp_id="abc123",
        market="us.stock",
        metrics={"sharpe": 0.8},
    )
    vault.save_strategy(equity, meta, root=tmp_path)
    loaded_eq, loaded_meta = vault.load_strategy("mom20_ls_v1", root=tmp_path)
    pd.testing.assert_series_equal(loaded_eq, equity)
    assert loaded_meta == meta
    assert vault.list_strategies(root=tmp_path).iloc[0]["exp_id"] == "abc123"


def test_book_roundtrip_with_weights(tmp_path: Path) -> None:
    idx = pd.to_datetime(["2024-01-02", "2024-01-03"])
    equity = pd.Series([1.0, 1.02], index=idx, name="equity")
    weights = pd.DataFrame({"mom20_ls_v1": [0.5, 0.5], "lowvol_v1": [0.5, 0.5]}, index=idx)
    meta = vault.BookMeta(
        book_id="book_v1",
        name="5-sleeve book",
        strategy_ids=["mom20_ls_v1", "lowvol_v1"],
        metrics={"sharpe": 1.1},
    )
    vault.save_book(equity, meta, weights=weights, root=tmp_path)
    loaded_eq, loaded_w, loaded_meta = vault.load_book("book_v1", root=tmp_path)
    pd.testing.assert_series_equal(loaded_eq, equity)
    assert loaded_w is not None
    pd.testing.assert_frame_equal(loaded_w, weights)
    assert loaded_meta == meta


def test_book_weights_optional(tmp_path: Path) -> None:
    equity = pd.Series([1.0], index=pd.to_datetime(["2024-01-02"]), name="equity")
    meta = vault.BookMeta(book_id="bare", name="bare", strategy_ids=[])
    vault.save_book(equity, meta, root=tmp_path)
    _, loaded_w, _ = vault.load_book("bare", root=tmp_path)
    assert loaded_w is None


def test_root_from_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from quant.config import settings

    monkeypatch.setenv("QUANT_ARTIFACTS_DIR", str(tmp_path / "elsewhere"))
    settings.cache_clear()
    try:
        vault.save_factor(_factor_values(), _factor_meta())
        assert (tmp_path / "elsewhere" / "factors" / "mom20_us_v1" / "meta.json").is_file()
    finally:
        settings.cache_clear()


def test_current_git_sha_oserror_returns_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(*_a: object, **_k: object) -> object:
        raise OSError("git missing")

    monkeypatch.setattr(vault.subprocess, "run", _boom)
    assert vault.current_git_sha() == ""


def test_current_git_sha_nonzero_returncode_returns_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        vault.subprocess,
        "run",
        lambda *_a, **_k: SimpleNamespace(returncode=128, stdout="deadbeef\n"),
    )
    assert vault.current_git_sha() == ""


def test_list_books_empty_and_populated(tmp_path: Path) -> None:
    assert vault.list_books(root=tmp_path).empty
    equity = pd.Series(
        [1.0, 1.01], index=pd.to_datetime(["2024-01-02", "2024-01-03"]), name="equity"
    )
    vault.save_book(
        equity,
        vault.BookMeta(book_id="book_a", name="A", strategy_ids=[], metrics={"sharpe": 0.5}),
        root=tmp_path,
    )
    listing = vault.list_books(root=tmp_path)
    assert len(listing) == 1
    assert listing.iloc[0]["book_id"] == "book_a"
    assert listing.iloc[0]["metrics"]["sharpe"] == pytest.approx(0.5)


def test_list_skips_dirs_without_meta(tmp_path: Path) -> None:
    vault.save_factor(_factor_values(), _factor_meta(), root=tmp_path)
    (tmp_path / "factors" / "orphan").mkdir()
    (tmp_path / "factors" / "readme.txt").write_text("ignore me", encoding="utf-8")
    listing = vault.list_factors(root=tmp_path)
    assert list(listing["factor_id"]) == ["mom20_us_v1"]


def test_load_meta_ignores_unknown_keys(tmp_path: Path) -> None:
    vault.save_factor(_factor_values(), _factor_meta(), root=tmp_path)
    meta_path = tmp_path / "factors" / "mom20_us_v1" / "meta.json"
    raw = json.loads(meta_path.read_text(encoding="utf-8"))
    raw["future_field"] = "keep"
    meta_path.write_text(json.dumps(raw, indent=2), encoding="utf-8")
    _, loaded = vault.load_factor("mom20_us_v1", root=tmp_path)
    assert loaded.factor_id == "mom20_us_v1"
    assert not hasattr(loaded, "future_field")
