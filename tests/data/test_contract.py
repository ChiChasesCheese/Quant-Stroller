"""quant.data.contract -- spec for loading + validating declarative data contracts.

A contract is config/data_contracts/<id>.yaml. Tested here: contract round trip, catalog
loading (template skipping / duplicate detection), and "reconciling one's own declaration
against a real sample" -- missing schema column FAIL, dtype drift WARN, row-count floor, start
coverage, freshness SLA for rolling datasets. Pure logic, zero network, zero fornax.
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


# ---- regression pins from live runs (three fixes made in the 2026-07-12 fornax reality
# reconciliation) ----


def test_multi_file_sampling_skips_coverage_start() -> None:
    """With check_coverage_start=False no coverage_start check is produced -- a single-partition /
    single-code sample cannot speak for the whole dataset's history start (a year-partitioned
    dataset sampling its latest partition necessarily "starts late")."""
    late = _good_frame().assign(date=pd.date_range("2026-01-05", periods=300, freq="B"))
    v = validate_contract(_bars_contract(), late, check_coverage_start=False)
    assert not [c for c in v.checks if c.name == "coverage_start"]
    # The same sample WARNs under the default (single-file) mode -- both modes are pinned
    v2 = validate_contract(_bars_contract(), late)
    assert next(c for c in v2.checks if c.name == "coverage_start").severity == Severity.WARN


def test_non_date_declared_start_is_tolerated() -> None:
    """coverage.start is not a date (e.g. us.intraday's "rolling ~120d") -> skip the start check, no
    blow-up."""
    c = _bars_contract(coverage={"start": "rolling ~120d", "end": "rolling"})
    v = validate_contract(c, _good_frame())
    assert not [chk for chk in v.checks if chk.name == "coverage_start"]


def test_datetime_index_counts_as_date_axis() -> None:
    """Dates in a DatetimeIndex rather than a column (e.g. xa_commodities) -> coverage/freshness
    still evaluated."""
    idx = pd.date_range("2004-01-05", periods=300, freq="B")
    df = pd.DataFrame({"value": range(300)}, index=idx)
    c = _bars_contract(schema={"value": "float"})
    v = validate_contract(c, df, asof=idx[-1] + pd.Timedelta(days=2))
    assert v.actual_start is not None
    assert next(chk for chk in v.checks if chk.name == "freshness").severity == Severity.OK


def test_freshness_with_unparseable_dates_warns_not_ok() -> None:
    """Rolling dataset whose sampled dates are all unparseable -> freshness must WARN, never
    silently OK.

    Regression pin: previously with empty dates ``dates.max()``=NaT -> lag=nan -> ``nan >
    sla``=False,
    so a stale dataset was misjudged healthy."""
    df = pd.DataFrame({"date": ["n/a"] * 50, "close": [1.0] * 50, "volume": [1.0] * 50})
    v = validate_contract(_bars_contract(schema={"close": "float"}), df, asof="2026-07-12")
    fresh = [chk for chk in v.checks if chk.name == "freshness"]
    assert fresh and fresh[0].severity == Severity.WARN


# ---- timezone: contract declaration vs sample date axis, read-side enforcement at both ends (qs-
# eeg) ----


def _tz_check(v: ContractVerdict) -> Check:
    checks = [chk for chk in v.checks if chk.name == "timezone"]
    assert checks, "validate_contract must emit a timezone check when a date axis exists"
    return checks[0]


def test_timezone_naive_declared_tz_aware_sample_fails() -> None:
    """Contract declares naive but the sample date axis is tz-aware -- an injected violation must
    FAIL (read-side enforcement)."""
    df = _good_frame()
    df["date"] = df["date"].dt.tz_localize("UTC")  # deliberately inject a tz violation
    v = validate_contract(_bars_contract(timezone="naive"), df)
    chk = _tz_check(v)
    assert chk.severity == Severity.FAIL
    assert v.verdict == Severity.FAIL


def test_timezone_utc_declared_matching_sample_ok() -> None:
    df = _good_frame()
    df["date"] = df["date"].dt.tz_localize("UTC")
    v = validate_contract(_bars_contract(timezone="UTC"), df)
    assert _tz_check(v).severity == Severity.OK
    # a tz-aware sample no longer blows up the coverage/freshness comparison
    assert v.verdict == Severity.OK


def test_timezone_utc_declared_wrong_tz_sample_fails() -> None:
    df = _good_frame()
    df["date"] = df["date"].dt.tz_localize("America/New_York")
    v = validate_contract(_bars_contract(timezone="UTC"), df)
    chk = _tz_check(v)
    assert chk.severity == Severity.FAIL
    assert "America/New_York" in chk.message


def test_timezone_named_tz_naive_daily_sample_ok() -> None:
    """Real-world shape of the whole cn family: declares Asia/Shanghai, panel stores naive calendar
    days -- daily frequency is unambiguous, OK."""
    v = validate_contract(_bars_contract(timezone="Asia/Shanghai"), _good_frame())
    assert _tz_check(v).severity == Severity.OK


def test_timezone_minute_naive_with_epoch_column_ok() -> None:
    """Real-world shape of us.intraday: a naive datetime column + an int unix timestamp column
    carrying UTC -- OK."""
    df = _good_frame()
    df["timestamp"] = (df["date"].astype("int64") // 10**9).astype("int64")
    c = _bars_contract(timezone="UTC (via timestamp)", cadence="minute")
    assert _tz_check(validate_contract(c, df)).severity == Severity.OK


def test_timezone_minute_naive_without_epoch_column_warns() -> None:
    """Minute-level naive timestamps really are ambiguous: declares UTC, no epoch column -> WARN."""
    c = _bars_contract(timezone="UTC", cadence="minute")
    chk = _tz_check(validate_contract(c, _good_frame()))
    assert chk.severity == Severity.WARN
    assert "ambiguous" in chk.message


def test_timezone_mixed_offset_axis_fails_without_crashing() -> None:
    """Mixed-offset sample (found in review): must produce a FAIL verdict, not an .dt AttributeError
    that crashes the whole real-world reconciliation scan."""
    df = _good_frame()
    df["date"] = ["2024-03-08 00:00:00-05:00", "2024-03-12 00:00:00-04:00"] * 150
    v = validate_contract(_bars_contract(schema={"close": "float"}), df, asof="2024-04-01")
    chk = _tz_check(v)
    assert chk.severity == Severity.FAIL
    assert "mix" in chk.message


def test_timezone_fixed_offset_equivalent_to_named_tz_ok() -> None:
    """Same timezone in fixed-offset form (found in review): a +08:00 axis vs a declared
    Asia/Shanghai is the same zone semantically and must not be misjudged FAIL by string
    inequality."""
    df = _good_frame()
    df["date"] = df["date"].dt.tz_localize("UTC").dt.tz_convert("+08:00")
    v = validate_contract(_bars_contract(timezone="Asia/Shanghai"), df)
    assert _tz_check(v).severity == Severity.OK
