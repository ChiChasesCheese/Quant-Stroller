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
    ContractVerdict,
    load_catalog,
    load_contract,
    validate_contract,
)
from quant.data.quality import Check, Severity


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


def test_load_contract_rejects_non_mapping_yaml(tmp_path: Path) -> None:
    path = tmp_path / "list.yaml"
    path.write_text("- not: a mapping\n", encoding="utf-8")
    with pytest.raises(ContractError, match="must be a YAML mapping"):
        load_contract(path)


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


# ---- 实跑修复的回归钉(2026-07-12 fornax 现实对账中修的三处) -----------------


def test_multi_file_sampling_skips_coverage_start() -> None:
    """check_coverage_start=False 时不产出 coverage_start check——单分区/单 code
    的抽样说明不了全数据集的历史起点(年分区数据集采最新分区必然"起点晚")。"""
    late = _good_frame().assign(date=pd.date_range("2026-01-05", periods=300, freq="B"))
    v = validate_contract(_bars_contract(), late, check_coverage_start=False)
    assert not [c for c in v.checks if c.name == "coverage_start"]
    # 同一样本在默认(单文件)模式下会 WARN——两种模式行为都钉住
    v2 = validate_contract(_bars_contract(), late)
    assert next(c for c in v2.checks if c.name == "coverage_start").severity == Severity.WARN


def test_non_date_declared_start_is_tolerated() -> None:
    """coverage.start 不是日期(如 us.intraday 的 "rolling ~120d")→ 跳过起点核对,不炸。"""
    c = _bars_contract(coverage={"start": "rolling ~120d", "end": "rolling"})
    v = validate_contract(c, _good_frame())
    assert not [chk for chk in v.checks if chk.name == "coverage_start"]


def test_datetime_index_counts_as_date_axis() -> None:
    """日期在 DatetimeIndex 而非列(如 xa_commodities)→ 覆盖/新鲜度照常评估。"""
    idx = pd.date_range("2004-01-05", periods=300, freq="B")
    df = pd.DataFrame({"value": range(300)}, index=idx)
    c = _bars_contract(schema={"value": "float"})
    v = validate_contract(c, df, asof=idx[-1] + pd.Timedelta(days=2))
    assert v.actual_start is not None
    assert next(chk for chk in v.checks if chk.name == "freshness").severity == Severity.OK


def test_freshness_with_unparseable_dates_warns_not_ok() -> None:
    """rolling 数据集抽样里日期全不可解析 → freshness 必须 WARN,不许静默 OK。

    回归钉:此前 dates 为空时 ``dates.max()``=NaT → lag=nan → ``nan > sla``=False,
    陈旧数据集被误判健康。"""
    df = pd.DataFrame({"date": ["n/a"] * 50, "close": [1.0] * 50, "volume": [1.0] * 50})
    v = validate_contract(_bars_contract(schema={"close": "float"}), df, asof="2026-07-12")
    fresh = [chk for chk in v.checks if chk.name == "freshness"]
    assert fresh and fresh[0].severity == Severity.WARN


# ---- timezone: 契约声明 vs 样本日期轴,两端强制的读端(qs-eeg) ----------------


def _tz_check(v: ContractVerdict) -> Check:
    checks = [chk for chk in v.checks if chk.name == "timezone"]
    assert checks, "validate_contract must emit a timezone check when a date axis exists"
    return checks[0]


def test_timezone_naive_declared_tz_aware_sample_fails() -> None:
    """契约声明 naive、样本日期轴却 tz-aware —— 注入违约必须 FAIL(读端强制)。"""
    df = _good_frame()
    df["date"] = df["date"].dt.tz_localize("UTC")  # 人为注入 tz 违约
    v = validate_contract(_bars_contract(timezone="naive"), df)
    chk = _tz_check(v)
    assert chk.severity == Severity.FAIL
    assert v.verdict == Severity.FAIL


def test_timezone_utc_declared_matching_sample_ok() -> None:
    df = _good_frame()
    df["date"] = df["date"].dt.tz_localize("UTC")
    v = validate_contract(_bars_contract(timezone="UTC"), df)
    assert _tz_check(v).severity == Severity.OK
    assert v.verdict == Severity.OK  # tz-aware 样本不再炸 coverage/freshness 比较


def test_timezone_utc_declared_wrong_tz_sample_fails() -> None:
    df = _good_frame()
    df["date"] = df["date"].dt.tz_localize("America/New_York")
    v = validate_contract(_bars_contract(timezone="UTC"), df)
    chk = _tz_check(v)
    assert chk.severity == Severity.FAIL
    assert "America/New_York" in chk.message


def test_timezone_named_tz_naive_daily_sample_ok() -> None:
    """cn 全家现实形态:声明 Asia/Shanghai、盘面存 naive 日历日 —— 日频无歧义,OK。"""
    v = validate_contract(_bars_contract(timezone="Asia/Shanghai"), _good_frame())
    assert _tz_check(v).severity == Severity.OK


def test_timezone_minute_naive_with_epoch_column_ok() -> None:
    """us.intraday 现实形态:naive datetime 列 + int unix timestamp 列承载 UTC —— OK。"""
    df = _good_frame()
    df["timestamp"] = (df["date"].astype("int64") // 10**9).astype("int64")
    c = _bars_contract(timezone="UTC (via timestamp)", cadence="minute")
    assert _tz_check(validate_contract(c, df)).severity == Severity.OK


def test_timezone_minute_naive_without_epoch_column_warns() -> None:
    """分钟级 naive 时间戳真有歧义:声明 UTC、无 epoch 列 → WARN。"""
    c = _bars_contract(timezone="UTC", cadence="minute")
    chk = _tz_check(validate_contract(c, _good_frame()))
    assert chk.severity == Severity.WARN
    assert "ambiguous" in chk.message


def test_timezone_mixed_offset_axis_fails_without_crashing() -> None:
    """混合 offset 样本(评审发现):必须产出 FAIL verdict,而不是 .dt AttributeError
    把整个现实对账扫描崩掉。"""
    df = _good_frame()
    df["date"] = ["2024-03-08 00:00:00-05:00", "2024-03-12 00:00:00-04:00"] * 150
    v = validate_contract(_bars_contract(schema={"close": "float"}), df, asof="2024-04-01")
    chk = _tz_check(v)
    assert chk.severity == Severity.FAIL
    assert "mix" in chk.message


def test_timezone_fixed_offset_equivalent_to_named_tz_ok() -> None:
    """固定偏移形态的同一时区(评审发现):+08:00 轴 vs 声明 Asia/Shanghai 语义同区,
    不许按字符串不等误判 FAIL。"""
    df = _good_frame()
    df["date"] = df["date"].dt.tz_localize("UTC").dt.tz_convert("+08:00")
    v = validate_contract(_bars_contract(timezone="Asia/Shanghai"), df)
    assert _tz_check(v).severity == Severity.OK
