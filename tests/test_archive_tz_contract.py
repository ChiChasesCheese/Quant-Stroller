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


def test_intraday_ts_col_requires_integer_timestamp() -> None:
    """契约声明 UTC (via timestamp):epoch 列就是 tz 的载体,缺了/类型不对 → fail-loud,
    不许再静默回退到 df.columns[0]。"""
    good = pd.DataFrame({"timestamp": [1719321000, 1719321060], "close": [1.0, 2.0]})
    assert archive._intraday_ts_col(good, "AAPL.US") == "timestamp"
    missing = pd.DataFrame({"datetime": ["2024-06-25 13:30"], "close": [1.0]})
    with pytest.raises(ValueError, match="timestamp"):
        archive._intraday_ts_col(missing, "AAPL.US")
    wrong_type = pd.DataFrame({"timestamp": ["2024-06-25"], "close": [1.0]})
    with pytest.raises(ValueError, match="timestamp"):
        archive._intraday_ts_col(wrong_type, "AAPL.US")
