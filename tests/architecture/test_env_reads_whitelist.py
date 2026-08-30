"""Guard: bare ``os.environ`` reads outside ``config.py`` stay on the documented whitelist
(qs-6yyk.8, epic qs-6yyk codebase shrink 2026-08).

Audit (S8/S9/T14/X8) found 10 env keys read directly via ``os.environ.get`` / ``os.getenv`` /
``os.environ[...]`` outside ``Settings`` — mostly data-plane roots (``CN_DATASET``,
``FORNAX_DATASET``, ``QUANT_RAW_ROOT``, ``QUANT_LAKE``) and a handful of narrow one-off knobs
(``QUANT_WAREHOUSE_INVENTORY``, ``QUANT_YT_COOKIES``/``QUANT_YT_PROXY``, ``QUANT_REPO_ROOT``,
``BD_BIN``, ``DOCSGOV_PR_NUMBER``). None of these were moved into ``Settings``: ``settings()``
is ``lru_cache``d and fornax deploys override env at runtime, so pydantic-izing them would fight
``cache_clear()`` (see the module docstring in ``quant/config.py``, "环境变量白名单").

Instead of chasing sprawl by hand, this test parses every ``.py`` file under ``src/quant``
(excluding ``config.py``, the one file allowed to own env reads freely) with ``ast``, collects
every **string-literal** key passed to ``os.environ.get(...)``, ``os.environ[...]`` or
``os.getenv(...)``, and asserts the set is a subset of ``WHITELIST``. Keys read indirectly via a
named constant (e.g. ``os.environ.get(RAW_ROOT_ENV)``) are invisible to a literal-key scan by
construction — that is fine, the module docstring lists those read points too; this guard's job
is to catch a *new* bare literal showing up somewhere it shouldn't, not to enumerate every
indirection.
"""

from __future__ import annotations

import ast
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SRC_QUANT = REPO / "src" / "quant"

#: The only string-literal env keys allowed outside config.py (qs-6yyk.8 audit).
WHITELIST = {
    "CN_DATASET",
    "FORNAX_DATASET",
    "QUANT_RAW_ROOT",
    "QUANT_LAKE",
    "QUANT_WAREHOUSE_INVENTORY",
    "QUANT_YT_COOKIES",
    "QUANT_YT_PROXY",
    "QUANT_REPO_ROOT",
    "BD_BIN",
    "DOCSGOV_PR_NUMBER",
}

_ENV_CALL_ATTRS = {"get", "getenv"}


def _literal_env_keys(tree: ast.AST) -> set[str]:
    keys: set[str] = set()
    for node in ast.walk(tree):
        # os.environ.get("KEY", ...) / os.getenv("KEY", ...)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            attr = node.func.attr
            value = node.func.value
            is_os_environ_get = (
                attr == "get"
                and isinstance(value, ast.Attribute)
                and value.attr == "environ"
                and isinstance(value.value, ast.Name)
                and value.value.id == "os"
            )
            is_os_getenv = attr == "getenv" and isinstance(value, ast.Name) and value.id == "os"
            if (is_os_environ_get or is_os_getenv) and node.args:
                arg = node.args[0]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    keys.add(arg.value)
        # os.environ["KEY"]
        if isinstance(node, ast.Subscript):
            base = node.value
            if (
                isinstance(base, ast.Attribute)
                and base.attr == "environ"
                and isinstance(base.value, ast.Name)
                and base.value.id == "os"
            ):
                idx = node.slice
                if isinstance(idx, ast.Constant) and isinstance(idx.value, str):
                    keys.add(idx.value)
    return keys


def _all_literal_env_keys() -> dict[str, set[str]]:
    """{key: {files it appears in}} for every literal env key found outside config.py."""
    found: dict[str, set[str]] = {}
    for path in sorted(SRC_QUANT.rglob("*.py")):
        if path == SRC_QUANT / "config.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for key in _literal_env_keys(tree):
            found.setdefault(key, set()).add(str(path.relative_to(REPO)))
    return found


def test_env_reads_outside_config_are_whitelisted() -> None:
    found = _all_literal_env_keys()
    leaked = set(found) - WHITELIST
    assert not leaked, (
        f"新 os.environ 字面量读取未登记进白名单: {sorted(leaked)} — 见于 "
        f"{[found[k] for k in sorted(leaked)]}。要么改走 Settings,要么把键名加进 "
        f"tests/architecture/test_env_reads_whitelist.py::WHITELIST 并同步 quant/config.py "
        f"顶部文档(qs-6yyk.8)。"
    )


def test_whitelist_has_no_stale_entries() -> None:
    """反向兜底:白名单条目若在源码里已经找不到,说明它该被摘掉——防止清单只涨不缩。"""
    found = _all_literal_env_keys()
    stale = WHITELIST - set(found)
    assert not stale, f"白名单里这些键已经没有字面量读取点了,应该删掉: {sorted(stale)}"


def test_config_py_itself_is_exempt_and_still_owns_settings() -> None:
    """阳性对照:config.py 自己不受此扫描约束(否则 Settings 的 env 绑定会先自触发)。"""
    from quant.config import Settings

    assert "eodhd_api_key" in Settings.model_fields
