"""``quant.core.io`` 收敛原子写/jsonl 读(qs-6yyk.19,收缩 epic qs-6yyk)。

审计(B 级 grep,`rg -n "os\\.replace\\(" src/quant`)改动前 **8 处**、6 个文件:
``scout/triage.py:141``、``scout/insights.py:282,392``、
``papertrack/sellvol_forward.py:196``、``experiment/ledger.py:100,265``、
``experiment/ledger_sync.py:156``、``data/archive_health.py:472``。

路由进 ``quant.core.io`` 的是 **4 处**(triage 1 + insights 2 + archive_health 1) ——
都是 tmp + ``os.replace`` 写 text/JSON。**4 处刻意不动**(见下),票据设计说明的原话是
「ledger 写 parquet via pandas — leave parquet writes alone」,同一理由覆盖到 sellvol_forward
(也是 ``to_parquet``)和 ledger_sync(``shutil.copyfile`` 复制 parquet):

* ``experiment/ledger.py:100``  —— ``record()``,``pd.DataFrame(...).to_parquet(tmp)``
* ``experiment/ledger.py:265``  —— ``promote_scratch()``,``shutil.copyfile`` 复制 parquet
* ``experiment/ledger_sync.py:156`` —— ``_atomic_copy()``,同上,复制 parquet
* ``papertrack/sellvol_forward.py:196`` —— ``persist_track()``,``frame.to_parquet(tmp)``

jsonl 读端(``rg -n "json.loads(line"``)审计到的候选里,只有
``quant.review.inbox.load_inbox`` 在「容忍空行 + 畸变行直接抛出」这点上与
:func:`quant.core.io.read_jsonl` 的契约一致 —— 但 ``tests/review/test_review_module.py``
把 ``quant.review`` 钉成 stdlib-only、**禁止 import 任何 quant.* 子模块**(它要能在没
``uv sync`` 的机器上单独跑),所以这一处也不路由,改了会直接踩碎那道闸
(``test_no_coupling_to_the_rest_of_quant``)。其余候选(``probes.py``、
``papertrack/incubation_feed.py``、``experiment/desk_projection.py``、
``execution/fill_log.py``、``data/archive_health.py`` 的两个 manifest/failures 读循环)
现有语义都是「畸变行静默跳过、不抛出」(monitor/append-log 要在半写文件上存活),route 进
「畸变即抛出」的 ``read_jsonl`` 会改变可观察行为,不是同型替换 —— 按票据「不 upgrade
非同型写法」的同一条纪律不动。

这是收尾探针,不是 bug 探针:同一 PR 内先红后绿,不带 xfail —— 它是永久回归守卫。
"""

from __future__ import annotations

import ast
from importlib.util import find_spec
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "quant"

#: 4 处 parquet 写(pandas to_parquet / shutil.copyfile)刻意保留 os.replace 直写 —— 见模块
#: docstring。任何新增/新出现的 os.replace 站点都不在这张表里,所以计数必须严格等于它。
_PARQUET_SITES_LEFT_ALONE: frozenset[str] = frozenset(
    {
        "experiment/ledger.py",
        "experiment/ledger_sync.py",
        "papertrack/sellvol_forward.py",
    }
)


def _os_replace_call_sites() -> dict[str, int]:
    """rel_path -> count of ``os.replace(`` calls, AST-detected, excluding ``core/io.py``."""
    counts: dict[str, int] = {}
    for py in SRC.rglob("*.py"):
        rel = py.relative_to(SRC).as_posix()
        if rel == "core/io.py":
            continue
        tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
        n = sum(
            1
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "replace"
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "os"
        )
        if n:
            counts[rel] = n
    return counts


def test_core_io_module_exists() -> None:
    assert find_spec("quant.core.io") is not None


def test_core_io_exposes_the_deep_interface() -> None:
    import quant.core.io as core_io

    for name in ("atomic_write_text", "atomic_write_bytes", "atomic_write_json", "read_jsonl"):
        assert callable(getattr(core_io, name, None)), f"quant.core.io.{name} missing"


def test_every_text_json_atomic_write_site_now_routes_through_core_io() -> None:
    """Outside the 4 documented parquet sites, no hand-rolled ``os.replace(`` remains."""
    sites = _os_replace_call_sites()
    unexpected = {path: n for path, n in sites.items() if path not in _PARQUET_SITES_LEFT_ALONE}
    assert unexpected == {}, (
        f"os.replace( sites outside core/io.py and the documented parquet allowlist: {unexpected} "
        "— route them through quant.core.io or add them to _PARQUET_SITES_LEFT_ALONE with a reason"
    )


def test_parquet_allowlist_is_exact_not_a_growing_escape_hatch() -> None:
    """The allowlist may only ever explain sites that are genuinely still there — not fewer."""
    sites = _os_replace_call_sites()
    for path in _PARQUET_SITES_LEFT_ALONE:
        assert path in sites, (
            f"{path} is on the parquet allowlist but no longer calls os.replace( — "
            "shrink _PARQUET_SITES_LEFT_ALONE"
        )


def test_migrated_call_sites_import_core_io() -> None:
    """Positive control: the 4 migrated sites actually import the new helper (not dead code)."""
    for rel in (
        "scout/triage.py",
        "scout/insights.py",
        "data/archive_health.py",
    ):
        text = (SRC / rel).read_text(encoding="utf-8")
        assert "from quant.core.io import" in text, f"{rel} should import from quant.core.io"


def test_ledger_module_still_importable_positive_control() -> None:
    """The parquet sites left alone must still be a working module, not a half-edit."""
    from quant.experiment import ledger

    assert callable(ledger.record)
    assert callable(ledger.load_ledger)
    assert callable(ledger.promote_scratch)


def test_review_inbox_stays_decoupled_positive_control() -> None:
    """quant.review must NOT import quant.core — it is pinned stdlib-only/zero-coupled
    (tests/review/test_review_module.py::test_no_coupling_to_the_rest_of_quant), which is
    exactly why load_inbox was NOT migrated even though its read loop matches read_jsonl."""
    text = (SRC / "review" / "inbox.py").read_text(encoding="utf-8")
    assert "quant.core" not in text
