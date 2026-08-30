"""data 域重复实现(DUPLICATE)已从生产包中移走(qs-6yyk.1,收缩 2026-08)。

审计(D2/D5/D6/D7/D8/D10/D13)最初按「静态零 importer」列了七组模块。用户判据(2026-08-18)
收窄了范围:**静态零 importer ≠ 没用**——agent 常临场 import 工具取结果不留档;收缩只准删
RETIRED / OUTDATED / DUPLICATE,能力型工具不删不迁。于是本票最终只动两项 DUP:

* ``quant.data.sources.yfinance_src`` —— 与 ``yahoo_chart`` 同后端,从不在 ``_SOURCE_BUILDERS``
  → 删
* ``quant.data.storage.parquet_store`` + ``ingest.ingest(parquet=)`` + ``quant ingest --parquet``
  —— 四个 bar store 对一个概念,IntradayStore 已 parquet 落盘 → 删

另 ``quant.data.tick.nautilus_bars`` 只是两个测试的 R-vs-N 平价 oracle → 移入 ``tests/helpers``
(oracle 仍在,不算删能力)。

**按用户判据恢复、与 origin/main 逐字节一致**的五项(它们从否定断言改成阳性对照,钉住「还在」):
``options/reconcile``、``openbb/fundamental_src`` + ``to_fundamentals``、``universe_pipeline``、
``sources/gecko_src``、``storage/r2_artifacts``。

这份探针写在动手**之前**(ADR-0012):此刻每一条否定主张都红;删完之后绿,并留下来当
永久回归守卫——谁把 DUP 模块加回 ``src/`` 就会再次变红。

阳性对照钉住 KEEP 清单:``tick/aggregate``(VectorEngine 用的 R 实现)、``CsvBarStore``
(CI 基线唯一后端)、``yahoo`` builder 与 EODHD 家族都**必须仍在**——否则「find_spec 为 None」
可能只是因为整个 ``quant.data`` 都坏了,而不是因为这些模块被删了。
"""

from __future__ import annotations

import importlib.util
import inspect
from pathlib import Path

import pytest

from quant.data import ingest

_REPO_ROOT = Path(__file__).resolve().parents[2]

_REMOVED_FROM_SRC = (
    "quant.data.sources.yfinance_src",
    "quant.data.storage.parquet_store",
    "quant.data.tick.nautilus_bars",
)

_KEPT_IN_SRC = (
    # 用户判据(2026-08-18)恢复的五项:能力型工具,静态零 importer 不等于没用
    "quant.data.options.reconcile",
    "quant.data.openbb.fundamental_src",
    "quant.data.openbb.to_fundamentals",
    "quant.data.universe_pipeline",
    "quant.data.sources.gecko_src",
    "quant.data.storage.r2_artifacts",
    # 原 KEEP 清单
    "quant.data.tick.aggregate",
    "quant.data.storage.csv_store",
    "quant.data.storage.duckdb_store",
    "quant.data.storage.intraday_store",
    "quant.data.sources.eodhd_eod_src",
    "quant.data.sources.eodhd_intraday_src",
    "quant.data.sources.yahoo_chart_src",
    "quant.data.options.provider",
    "quant.data.openbb.source",
)


@pytest.mark.parametrize("module", _REMOVED_FROM_SRC)
def test_the_zero_consumer_module_is_gone_from_the_production_package(module: str) -> None:
    """核心契约:判定为 DUPLICATE 的模块不再住在 ``src/quant``。"""
    assert importlib.util.find_spec(module) is None, f"{module} still importable from src/"


def test_ingest_no_longer_takes_a_parquet_side_store() -> None:
    """``ingest.ingest(parquet=)`` 是 ParquetStore 唯一的生产入口;store 走了,参数也走。"""
    assert "parquet" not in inspect.signature(ingest.ingest).parameters


def test_the_ingest_cli_no_longer_offers_parquet() -> None:
    """``quant ingest --parquet`` 是同一个概念的 CLI 面。"""
    from quant.data.commands import ingest as ingest_cmd

    names = {opt for p in ingest_cmd.params for opt in p.opts}
    assert "--parquet" not in names


def test_the_public_data_namespace_no_longer_exports_parquet_store() -> None:
    import quant.data as data
    import quant.data.storage as storage

    assert "ParquetStore" not in data.__all__
    assert "ParquetStore" not in storage.__all__


def test_no_test_file_still_imports_the_removed_modules() -> None:
    """删模块不删测试会留下一堆 ImportError 的收集失败——把那也钉住。"""
    hits: list[str] = []
    for path in (_REPO_ROOT / "tests").rglob("*.py"):
        if path.name == Path(__file__).name:
            continue
        text = path.read_text(encoding="utf-8")
        hits.extend(f"{path}:{m}" for m in _REMOVED_FROM_SRC if m in text)
    assert hits == []


@pytest.mark.parametrize("module", _KEPT_IN_SRC)
def test_the_keep_list_is_still_importable_positive_control(module: str) -> None:
    """阳性对照:``find_spec`` 找得到 KEEP 清单(含用户判据恢复的五项)——上面那些 None
    不是整包坏了,而恢复项也确实还在。"""
    assert importlib.util.find_spec(module) is not None


def test_the_yahoo_and_eodhd_builders_are_still_registered_positive_control() -> None:
    """阳性对照:``yfinance`` 从来不在 ``_SOURCE_BUILDERS`` 里;``yahoo`` / ``eodhd`` 仍在。"""
    assert "yahoo" in ingest._SOURCE_BUILDERS
    assert "eodhd" in ingest._SOURCE_BUILDERS
    assert "yfinance" not in ingest._SOURCE_BUILDERS


def test_the_ingest_cli_still_offers_its_other_options_positive_control() -> None:
    """阳性对照:``--parquet`` 没了,但 ``--timeframe`` / ``--exchange`` 还在——命令没被掏空。"""
    from quant.data.commands import ingest as ingest_cmd

    names = {opt for p in ingest_cmd.params for opt in p.opts}
    assert {"--timeframe", "--exchange", "--start"} <= names
