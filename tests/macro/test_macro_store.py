"""MacroStore: git-friendly per-series CSV, append+dedup, fetch-envelope tracking."""

from __future__ import annotations

import pandas as pd
import pytest

from quant.data.macro.base import MACRO_COLS
from quant.data.macro.store import MacroStore


def _long(series_id: str, dates: list[str], values: list[float]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "series_id": series_id,
            "date": pd.to_datetime(dates, utc=True),
            "value": values,
        }
    )[MACRO_COLS]


def test_write_read_roundtrip(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = MacroStore(root=tmp_path)
    store.write(_long("UST10Y", ["2024-06-03", "2024-06-04"], [4.4, 4.33]))
    df = store.read(["UST10Y"])
    assert list(df.columns) == MACRO_COLS
    assert df["value"].tolist() == [4.4, 4.33]
    assert df["date"].dt.tz is not None


def test_write_is_idempotent_dedup_on_date(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = MacroStore(root=tmp_path)
    store.write(_long("VIX", ["2024-06-03", "2024-06-04"], [13.0, 13.1]))
    store.write(_long("VIX", ["2024-06-04", "2024-06-05"], [13.15, 13.2]))  # 06-04 re-stated
    df = store.read(["VIX"])
    assert df["date"].dt.date.astype(str).tolist() == ["2024-06-03", "2024-06-04", "2024-06-05"]
    assert df.set_index("date")["value"].iloc[1] == 13.15  # last write wins


def test_read_filters_series_and_range(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = MacroStore(root=tmp_path)
    store.write(_long("UST10Y", ["2024-06-03", "2024-06-04", "2024-06-05"], [1.0, 2.0, 3.0]))
    store.write(_long("VIX", ["2024-06-03"], [13.0]))
    df = store.read(
        ["UST10Y"],
        start=pd.Timestamp("2024-06-04", tz="UTC"),
        end=pd.Timestamp("2024-06-05", tz="UTC"),
    )
    assert df["series_id"].unique().tolist() == ["UST10Y"]
    assert df["value"].tolist() == [2.0, 3.0]


def test_coverage(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = MacroStore(root=tmp_path)
    assert store.coverage("UST10Y") == (None, None)
    store.write(_long("UST10Y", ["2024-06-03", "2024-06-05"], [1.0, 3.0]))
    lo, hi = store.coverage("UST10Y")
    assert lo == pd.Timestamp("2024-06-03", tz="UTC")
    assert hi == pd.Timestamp("2024-06-05", tz="UTC")


def test_fetched_envelope_tracking(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = MacroStore(root=tmp_path)
    assert store.fetched_envelope("UST10Y") == (None, None)
    store.record_fetch(
        "UST10Y", pd.Timestamp("2024-01-01", tz="UTC"), pd.Timestamp("2024-06-30", tz="UTC")
    )
    lo, hi = store.fetched_envelope("UST10Y")
    assert lo == pd.Timestamp("2024-01-01", tz="UTC")
    assert hi == pd.Timestamp("2024-06-30", tz="UTC")


def test_read_missing_series_empty(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = MacroStore(root=tmp_path)
    df = store.read(["NOPE"])
    assert df.empty
    assert list(df.columns) == MACRO_COLS


def test_write_rejects_naive_dates_fail_loud(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """写端强制(qs-eeg ②):naive date 落盘前 TypeError,而不是静默 utc=True 本地化。"""
    store = MacroStore(root=tmp_path)
    naive = pd.DataFrame(
        {"series_id": ["VIX"], "date": pd.to_datetime(["2024-06-03"]), "value": [13.0]}
    )
    with pytest.raises(TypeError, match="tz-aware"):
        store.write(naive)


def test_write_accepts_mixed_offset_aware_dates(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """合法输入回归钉(评审发现):跨 DST 的混合 offset 字符串全部 tz-aware,
    必须照旧归一 UTC 落盘,不许在守卫里 AttributeError 崩掉。"""
    store = MacroStore(root=tmp_path)
    mixed = pd.DataFrame(
        {
            "series_id": ["VIX", "VIX"],
            "date": ["2024-03-08 00:00:00-05:00", "2024-03-12 00:00:00-04:00"],
            "value": [14.0, 15.0],
        }
    )
    assert store.write(mixed) == 2
    df = store.read(["VIX"])
    assert df["date"].dt.tz is not None
    assert len(df) == 2


def test_write_naive_rejected_before_any_series_persists(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """帧级校验(评审发现):多 series 帧里任一 naive 违约 → 整帧拒绝,
    不许先写完前面的 series 才炸(部分写窗口)。"""
    store = MacroStore(root=tmp_path)
    frame = pd.DataFrame(
        {
            "series_id": ["AAA", "ZZZ"],
            "date": [pd.Timestamp("2024-06-03", tz="UTC"), pd.Timestamp("2024-06-03")],
            "value": [1.0, 2.0],
        }
    )
    with pytest.raises(TypeError, match="tz-aware"):
        store.write(frame)
    assert not (tmp_path / "AAA.csv").exists()


def test_relative_root_is_repo_anchored_not_cwd_anchored(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """相对 root 锚在 PROJECT_ROOT,不随 cwd 漂(qs-e1nu.31)。

    `MacroStore(root="market_data/macro")` 在仓里有 18 个调用点(research/ 十几个脚本、
    dashboard、CLI 默认值)。它们说的都是「committed 那个仓」,不是「我碰巧从哪个目录启动」。
    """
    from quant.config import PROJECT_ROOT

    monkeypatch.chdir(tmp_path)

    assert MacroStore(root="market_data/macro").root == PROJECT_ROOT / "market_data" / "macro"
    assert MacroStore().root == PROJECT_ROOT / "market_data" / "macro"
    assert MacroStore(root=tmp_path / "scratch").root == tmp_path / "scratch"  # 绝对路径照旧


def test_constructing_a_store_creates_nothing(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """建仓对象不碰文件系统 —— 目录留到写路径再建(qs-e1nu.31)。

    只读调用方(web 的 dataset 列表、offline 的 short_rate_series)不该因为「问了一句有没有」
    就在别人的目录树里留下一个空目录。
    """
    root = tmp_path / "not_yet"
    store = MacroStore(root=root)
    assert not root.exists()

    assert store.read(["VIX"]).empty
    assert store.coverage("VIX") == (None, None)
    assert store.fetched_envelope("VIX") == (None, None)
    assert not root.exists()  # 三个读操作之后仍然没有

    store.write(_long("VIX", ["2024-06-03"], [13.0]))
    assert root.is_dir()  # 写才建
