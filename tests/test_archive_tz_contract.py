"""EODHD archiver 写端 timezone 契约强制(qs-eeg)。

契约声明(config/data_contracts/):us.eod `timezone: naive (exchange date)`,
us.intraday `timezone: UTC (via timestamp)`。archiver 是 raw 的唯一写入方,落盘前
必须 assert 声明的约定 —— vendor 漂移(date 列突然带 tz offset / intraday 丢
timestamp 列)要 fail-loud,不许静默写进 raw。

Loaded via importlib because scripts/ is not an importable package.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pandas as pd
import pytest

_SPEC = importlib.util.spec_from_file_location(
    "eodhd_archive", Path(__file__).resolve().parent.parent / "scripts" / "eodhd_archive.py"
)
assert _SPEC and _SPEC.loader
archive = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(archive)


def test_assert_dates_naive_passes_plain_exchange_dates() -> None:
    df = pd.DataFrame({"date": ["2024-06-03", "2024-06-04"], "close": [1.0, 2.0]})
    archive._assert_dates_naive(df, "eod/US/AAPL")  # no raise


def test_assert_dates_naive_rejects_tz_offset_dates() -> None:
    """契约声明 naive (exchange date):vendor 突然给带 offset 的日期 → fail-loud。"""
    df = pd.DataFrame({"date": ["2024-06-03T00:00:00+02:00"], "close": [1.0]})
    with pytest.raises(ValueError, match="naive"):
        archive._assert_dates_naive(df, "eod/US/AAPL")
    zulu = pd.DataFrame({"date": ["2024-06-03T00:00:00Z"], "close": [1.0]})
    with pytest.raises(ValueError, match="naive"):
        archive._assert_dates_naive(zulu, "eod/US/AAPL")


def test_assert_dates_naive_noop_without_date_column() -> None:
    archive._assert_dates_naive(pd.DataFrame({"code": ["AAPL"]}), "symbol-list")  # no raise


def test_assert_dates_naive_rejects_negative_offset_and_aware_dtype() -> None:
    """评审发现的回归钉:负偏移(美东 -05:00/-04:00,最可能的 vendor 漂移形态)
    与 tz-aware datetime64 列同样必须被写端拦下,不许只拦正偏移。"""
    eastern = pd.DataFrame({"date": ["2024-06-03T00:00:00-05:00"], "close": [1.0]})
    with pytest.raises(ValueError, match="naive"):
        archive._assert_dates_naive(eastern, "eod/US/AAPL")
    aware = pd.DataFrame(
        {"date": pd.to_datetime(["2024-06-03"]).tz_localize("America/New_York"), "close": [1.0]}
    )
    with pytest.raises(ValueError, match="naive"):
        archive._assert_dates_naive(aware, "eod/US/AAPL")


def test_assert_intraday_epoch_requires_integer_timestamp() -> None:
    """契约声明 UTC (via timestamp):fresh vendor 帧的 epoch 列就是 tz 的载体,
    缺了/类型不对 → fail-loud,不许再静默回退到 df.columns[0]。"""
    good = pd.DataFrame({"timestamp": [1719321000, 1719321060], "close": [1.0, 2.0]})
    archive._assert_intraday_epoch(good, "AAPL.US")  # no raise
    missing = pd.DataFrame({"datetime": ["2024-06-25 13:30"], "close": [1.0]})
    with pytest.raises(ValueError, match="timestamp"):
        archive._assert_intraday_epoch(missing, "AAPL.US")
    wrong_type = pd.DataFrame({"timestamp": ["2024-06-25"], "close": [1.0]})
    with pytest.raises(ValueError, match="timestamp"):
        archive._assert_intraday_epoch(wrong_type, "AAPL.US")


def test_pull_intraday_tolerates_legacy_parquet_without_epoch(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """评审发现的回归钉:契约检查只对 fresh vendor 帧生效;与旧 fallback 落盘的遗留
    parquet(无 timestamp 列 → concat 后 float64)合并不许 raise,否则该 symbol 的
    归档会永久停更且每日重复烧全量 API 预算。"""
    arch = archive.Archiver(tmp_path, "k", archive.Budget("k", 10**9))
    legacy_dir = tmp_path / "raw" / "eodhd" / "intraday" / "1m"
    legacy_dir.mkdir(parents=True)
    pd.DataFrame({"datetime": ["2024-06-24 13:30"], "close": [99.0]}).to_parquet(
        legacy_dir / "AAPL.US.parquet", index=False
    )
    fresh_rows = [{"timestamp": 1719321000, "close": 100.0}]
    monkeypatch.setattr(arch, "_get", lambda *a, **k: fresh_rows)
    n = arch._pull_intraday("AAPL.US", "1m", 1)
    assert n == 2  # legacy row + fresh row merged, not raised


def test_refresh_eod_asserts_fresh_not_stored_history(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """评审发现的回归钉:增量路径只对 fresh(本次要写的新数据)断言;历史存量
    在写入时已验过,tainted 遗留文件不该让每天的增量刷新永久崩死整个 t1 tier,
    而 fresh 里的 vendor 漂移必须当场拦下。"""
    arch = archive.Archiver(tmp_path, "k", archive.Budget("k", 10**9))
    path = tmp_path / "raw" / "eodhd" / "eod" / "US" / "AAPL.parquet"
    path.parent.mkdir(parents=True)
    pd.DataFrame({"date": ["2024-06-03"], "close": [1.0], "adjusted_close": [1.0]}).to_parquet(
        path, index=False
    )
    drifted = [{"date": "2024-06-04T00:00:00-05:00", "close": 2.0, "adjusted_close": 2.0}]
    monkeypatch.setattr(arch, "_get", lambda *a, **k: drifted)
    with pytest.raises(ValueError, match="naive"):
        arch._refresh_eod("US", "AAPL", path)
