"""quant.data.contract — 声明式数据契约的加载 + 校验 spec。

契约是 config/data_contracts/<id>.yaml。这里测:契约往返、目录加载(去模板/查重)、
以及「用现实抽样对账自己的声明」——schema 缺列 FAIL、dtype 漂移 WARN、行数下限、
起点覆盖、rolling 数据集的新鲜度 SLA。纯逻辑、零网络、零 fornax。
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pandas as pd
import pytest

from quant.data.contract import (
    Contract,
    ContractError,
    load_catalog,
    load_contract,
    validate_contract,
)
from quant.data.quality import Severity


def _bars_contract(**over: object) -> Contract:
    base = {
        "id": "demo.bars",
        "source": "eodhd",
        "stage": "bars",
        "path": "eod/US/{code}.parquet",
        "grain": "code x date",
        "schema": {"date": "datetime", "close": "float", "volume": "float"},
        "coverage": {"start": "2004-01-01", "end": "rolling"},
        "cadence": "daily",
        "freshness_sla_days": 7,
        "legality": {"min_rows": 100},
    }
    base.update(over)
    return Contract.from_dict(base)


def _good_frame() -> pd.DataFrame:
    idx = pd.date_range("2004-01-05", periods=300, freq="B")
    return pd.DataFrame(
        {"date": idx, "close": [100.0 + i for i in range(300)], "volume": [1e6] * 300}
    )


# ---- contract round-trip + validation of the file itself -------------------


def test_contract_from_dict_roundtrips_declared_fields() -> None:
    c = _bars_contract(pit=True, adjustment="split+div", timezone="UTC")
    d = c.to_dict()
    assert d["id"] == "demo.bars"
    assert d["pit"] is True
    assert d["adjustment"] == "split+div"
    assert Contract.from_dict(d).schema == c.schema


def test_missing_required_field_is_rejected() -> None:
    with pytest.raises(ContractError, match="required field"):
        Contract.from_dict({"id": "x", "source": "eodhd"})  # no stage/path/grain/schema


def test_invalid_stage_is_rejected() -> None:
    with pytest.raises(ContractError, match="stage"):
        Contract.from_dict(
            {
                "id": "x",
                "source": "s",
                "stage": "L1",  # must be raw/bars/panel
                "path": "p",
                "grain": "g",
                "schema": {"a": "float"},
            }
        )


# ---- catalog loading -------------------------------------------------------


def _write(tmp: Path, name: str, body: str) -> None:
    (tmp / name).write_text(textwrap.dedent(body), encoding="utf-8")


def test_load_catalog_skips_underscore_templates(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "_schema.yaml",
        """
        id: TEMPLATE
        source: x
        stage: bars
        path: p
        grain: g
        schema: {a: float}
        """,
    )
    _write(
        tmp_path,
        "real.yaml",
        """
        id: real.set
        source: jqdata
        stage: raw
        path: daily/price/{code}.parquet
        grain: code x date
        schema: {date: datetime, close: float}
        """,
    )
    cat = load_catalog(tmp_path)
    assert set(cat) == {"real.set"}  # _schema.yaml skipped


def test_load_catalog_rejects_duplicate_ids(tmp_path: Path) -> None:
    for fn in ("a.yaml", "b.yaml"):
        _write(
            tmp_path,
            fn,
            """
            id: dup.id
            source: s
            stage: bars
            path: p
            grain: g
            schema: {a: float}
            """,
        )
    with pytest.raises(ContractError, match="duplicate"):
        load_catalog(tmp_path)


def test_load_contract_reads_yaml(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "c.yaml",
        """
        id: cn.price
        source: jqdata
        stage: raw
        path: daily/price/{code}.parquet
        grain: code x date
        schema: {date: datetime, close: float, pre_close: float}
        adjustment: pre_close total-return
        pit: true
        """,
    )
    c = load_contract(tmp_path / "c.yaml")
    assert c.id == "cn.price"
    assert c.adjustment == "pre_close total-return"
    assert c.pit is True


# ---- validation: reality vs the declaration --------------------------------


def test_conforming_frame_passes() -> None:
    v = validate_contract(_bars_contract(), _good_frame(), asof="2004-03-05")
    assert v.verdict is Severity.OK
    assert v.actual_start == "2004-01-05"


def test_missing_declared_column_fails() -> None:
    df = _good_frame().drop(columns=["volume"])
    v = validate_contract(_bars_contract(), df)
    assert v.verdict is Severity.FAIL
    assert any(c.name == "schema" and c.severity is Severity.FAIL for c in v.checks)


def test_dtype_drift_warns_not_fails() -> None:
    df = _good_frame()
    df["volume"] = df["volume"].astype(str)  # float -> object
    v = validate_contract(_bars_contract(), df, asof="2004-03-05")
    assert v.verdict is Severity.WARN
    assert any(c.name == "schema" and c.severity is Severity.WARN for c in v.checks)


def test_row_floor_fails_when_too_few() -> None:
    df = _good_frame().head(10)
    v = validate_contract(_bars_contract(**{"legality": {"min_rows": 100}}), df)
    assert v.verdict is Severity.FAIL
    assert any(c.name == "min_rows" and c.severity is Severity.FAIL for c in v.checks)


def test_stale_rolling_dataset_fails_freshness() -> None:
    # last obs is 2004-01-05+299 business days ≈ 2005; asof far later -> stale
    v = validate_contract(_bars_contract(), _good_frame(), asof="2026-07-01")
    assert v.verdict is Severity.FAIL
    assert any(c.name == "freshness" and c.severity is Severity.FAIL for c in v.checks)


def test_coverage_start_warns_when_sample_starts_late() -> None:
    late = _good_frame().copy()
    late["date"] = pd.date_range("2020-01-01", periods=300, freq="B")
    v = validate_contract(_bars_contract(), late, asof="2020-03-01")
    assert any(c.name == "coverage_start" and c.severity is Severity.WARN for c in v.checks)


def test_real_catalog_loads_and_is_nonempty() -> None:
    """The committed config/data_contracts/ must parse and cover the core datasets."""
    cat = load_catalog()
    assert cat, "no contracts found in config/data_contracts/"
    # the two fully-integrated markets must have a contract
    assert any("cn" in cid and "price" in cid for cid in cat)
    assert any("eodhd" in cid or "us" in cid for cid in cat)
