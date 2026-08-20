"""配置收口(qs-6yyk.8,epic qs-6yyk 代码库收缩 2026-08)——ADR-0012 探针。

审计(D14/S8/S9/T14/X8,正则扫 src/tests/research/scripts/config/.github)发现两类沉积:

1. ``Settings`` 23 字段里 7 个零读者:``binance_api_key/secret/testnet``、``polygon_api_key``、
   ``tushare_token``、``pmdata_api_key``(唯一读者 ``scripts/pmdata_archive.py``,已改直读
   ``os.environ.get("PMDATA_API_KEY")``)、``quant_log_level``(CLI 用自己的 ``--log-level``,
   从没读过这个字段)。删除前逐个 ``rg -w`` 核实读者数=0。
2. ``CN_DATASET`` / ``FORNAX_DATASET`` 各有 3 处直读:正典读取点在
   ``quant.data.cn_ashare.cn_root`` / ``cn_archive_root``;``sources/cn_stock_src.py``、
   ``sources/spliced_cn_src.py``、``data/crossasset.py``(**模块级 ``DS`` 常量,import 时读一次,
   不可 monkeypatch**)、``data/options/provider.py`` 各自重复读了一遍。统一改调正典 helper;
   ``crossasset.DS`` 改成函数调用(``cn_archive_root()`` 在每次用到时调,而不是 import 时算一次)。

这是收尾探针,不是 bug 探针:同一 PR 内先红后绿,不带 xfail —— 它是永久回归守卫(有人再往
``Settings`` 塞一个没人读的 provider key,或者再手搓一次 ``os.environ.get("CN_DATASET")``,
这里会立刻红)。

阳性对照钉住「探针测的是这 7+2 个具体点,不是把 Settings/cn_ashare 测穿」:``eodhd_api_key``
仍在;``okx_api_key`` 仍在;``cn_root`` 可 import 且可调用;``Settings`` 字段总数确实变少了
(不是新增字段把计数抵消掉,伪造 diff=0 混过去)。
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src" / "quant"

_RETIRED_SETTINGS_FIELDS = (
    "binance_api_key",
    "binance_api_secret",
    "binance_testnet",
    "polygon_api_key",
    "tushare_token",
    "pmdata_api_key",
    "quant_log_level",
)


def test_retired_fields_are_gone_from_settings() -> None:
    from quant.config import Settings

    present = set(_RETIRED_SETTINGS_FIELDS) & set(Settings.model_fields)
    assert not present, f"这些零读者字段应已从 Settings 删除: {sorted(present)}"


def test_settings_field_count_actually_shrank() -> None:
    """反伪造:字段数真的少了 7,不是删 7 加 7 让计数骗过上面那条断言。"""
    from quant.config import Settings

    # 收口前 Settings.model_fields 有 23 个字段(ticket 描述实测数);删 7 个零读者字段后应为 16。
    assert len(Settings.model_fields) == 23 - len(_RETIRED_SETTINGS_FIELDS)


def test_positive_control_surviving_provider_keys_untouched() -> None:
    """阳性对照:同类字段(有读者的 provider key)一个没被误删。"""
    from quant.config import Settings

    for field in ("eodhd_api_key", "okx_api_key", "okx_api_secret", "alpaca_api_key"):
        assert field in Settings.model_fields, f"{field} 不该被这张票动到"


def _literal_string_args(call_name_suffix: str, keys: tuple[str, ...]) -> dict[str, list[str]]:
    """统计 ``src/quant`` 里(``cn_ashare.py`` 除外)每个字面量 env 键出现的文件——粗量 rg 的 ast 版。"""
    hits: dict[str, list[str]] = {k: [] for k in keys}
    for path in sorted(SRC.rglob("*.py")):
        if path.name == "cn_ashare.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "get"
                and node.args
            ):
                arg = node.args[0]
                if isinstance(arg, ast.Constant) and arg.value in keys:
                    hits[arg.value].append(str(path.relative_to(REPO)))
    return hits


@pytest.mark.parametrize("env_key", ["CN_DATASET", "FORNAX_DATASET"])
def test_dataset_env_key_has_exactly_one_reader_outside_cn_ashare(env_key: str) -> None:
    """``CN_DATASET``/``FORNAX_DATASET`` 曾各有 2 处重复读(cn_stock_src/spliced_cn_src 一处,
    crossasset/provider 一处);统一改调 cn_ashare 的正典 helper 后,``cn_ashare.py`` 之外应该
    再也找不到字面量 ``os.environ.get("CN_DATASET"/...)``。"""
    hits = _literal_string_args("get", (env_key,))
    assert hits[env_key] == [], f"{env_key} 在 cn_ashare.py 之外仍有直读: {hits[env_key]}"


def test_cn_ashare_itself_is_the_single_reader() -> None:
    tree = ast.parse((SRC / "data" / "cn_ashare.py").read_text(encoding="utf-8"))
    keys = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and node.args
            and isinstance(node.args[0], ast.Constant)
        ):
            keys.add(node.args[0].value)
    assert {"CN_DATASET", "FORNAX_DATASET"} <= keys


def test_crossasset_module_has_no_module_level_ds_constant() -> None:
    """``crossasset.DS`` 曾是 import 时算一次的模块级常量(不可 monkeypatch)。收口后要么这个名字
    不存在,要么它是个函数——不能再是 import 时求值的字符串/Path 常量。"""
    import quant.data.crossasset as crossasset

    ds = getattr(crossasset, "DS", None)
    assert ds is None or callable(ds), (
        "crossasset.DS 仍是模块级常量(不可 monkeypatch)——qs-6yyk.8 要求改成函数调用"
    )


def test_crossasset_reads_fornax_dataset_via_canonical_helper(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """行为探针:monkeypatch ``FORNAX_DATASET`` 后,crossasset 的 loader 在**调用时**读到新值——
    如果还是模块级常量,这个探针在 import 之后 monkeypatch 就会保持旧值,红。"""
    import importlib

    import quant.data.crossasset as crossasset

    importlib.reload(crossasset)  # 确保从一个干净的 import 状态开始
    monkeypatch.setenv("FORNAX_DATASET", "/tmp/qs-6yyk-8-probe-root")
    with pytest.raises(FileNotFoundError) as exc:
        crossasset.cn_futures_continuous("IF8888.CCFX")
    assert "qs-6yyk-8-probe-root" in str(exc.value)


def test_positive_control_cn_root_importable_and_callable() -> None:
    from quant.data.cn_ashare import cn_root

    assert callable(cn_root)
    assert str(cn_root("/tmp/x")) == "/tmp/x" or Path(cn_root("/tmp/x")) == Path("/tmp/x")


def test_env_reads_whitelist_guard_exists() -> None:
    """C 段兜底:白名单守卫测试文件真的存在且能收集到用例(不是空文件混过去)。"""
    guard = REPO / "tests" / "architecture" / "test_env_reads_whitelist.py"
    assert guard.is_file()
    tree = ast.parse(guard.read_text(encoding="utf-8"))
    test_funcs = [
        n.name
        for n in ast.walk(tree)
        if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")
    ]
    assert test_funcs, "白名单守卫文件里一个 test_ 函数都没有"
