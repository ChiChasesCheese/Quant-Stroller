"""表面层零消费者清理(qs-6yyk.6,收缩 epic qs-6yyk)——narrowed 2026-08-18。

审计(S1/S7/S11/S12,A 级探针:import 图 + 端点对照 + 引用扫描)最初判四组零消费者,
但用户判据 2026-08-18 收紧了收缩范围:**静态「零 importer」≠ 没用**——agent 常临场用
工具取结果不留档,收缩只准删 RETIRED / OUTDATED / DUPLICATE,能力型工具不删。据此
本票**部分回退**,只保留真正 OUTDATED/DUPLICATE 的四项:

* Streamlit legacy dashboard ``quant.app``(``dashboard.py`` 422 行,DUPLICATE)——web
  控制台 23 个 ``/api`` 端点已镜像全部六 tab,是唯一看板。``[app]`` extra 改名
  ``[scheduler]``(``prefect`` 是 ``quant.scheduler.flows.*`` 的活依赖,streamlit/
  plotly/redis 才是死重)。
* ``quant.data.intraday_accumulate``(71 行 + CLI ``intraday-accumulate``,OUTDATED)——
  唯一源 EODHD 1m 已死。
* ``scripts/migrate_ledger.py``(OUTDATED,ADR-0009 一次性迁移已完成)。
* ``scripts/seed_crypto_options_tickets.sh``(OUTDATED,票已建完)。

**已回退、与 origin/main 逐字节一致**(能力型工具,不是 RETIRED/OUTDATED/DUPLICATE):

* ``scripts/video_harvest_batch.sh``——视频线去留待 qs-6yyk.26 裁决,不在本票范围内抢先删。
* ``scripts/ingest_top_crypto.py``——取数工具,agent 临场调用不留 importer 痕迹。
* ``scripts/seed_sentiment_data.py``——数据种子工具,同上。
* ``quant.notify`` 的 ``data_quality_alert`` / ``build_notify_manager`` /
  ``DEFAULT_EXPERIMENT_ALERT_PATH`` 及其测试、``research/notify_demo.py``——notify
  是能力型 outbound-alert 工具集,静态零 importer 不代表没用。

这是 task 票的收尾探针,不是 bug 探针:同一 PR 内先红后绿,所以**不带** xfail 标记 ——
它的角色是永久回归守卫(有人再把保留删除的这四项加回来会立刻红)。

阳性对照钉住的是「探针测的是保留删除的这四项,不是整个模块/包,也不是被回退的能力型工具」:
``quant.web``、``quant.notify`` 的活/回退符号、``quant --help`` 的 ``data-health``、
``scripts/resolve_market_configs.py``、四个回退文件均须保持在。
"""

from __future__ import annotations

import tomllib
from importlib.util import find_spec
from pathlib import Path

import pytest
from click.testing import CliRunner

from quant.cli import cli

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _root_help() -> str:
    result = CliRunner().invoke(cli, ["--help"])
    assert result.exit_code == 0, result.output
    return result.output


# ---- A. Streamlit legacy dashboard (DUPLICATE — kept deleted) --------------


def test_quant_app_is_gone() -> None:
    assert find_spec("quant.app") is None, "quant.app(Streamlit legacy dashboard)应已退休"


def test_pyproject_has_no_app_extra() -> None:
    data = tomllib.loads((_REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    extras = data["project"]["optional-dependencies"]
    assert "app" not in extras, "[app] extra(streamlit/plotly/redis)应已删除"


# ---- B. intraday-accumulate (OUTDATED — kept deleted) ----------------------


def test_intraday_accumulate_module_is_gone() -> None:
    assert find_spec("quant.data.intraday_accumulate") is None, (
        "intraday_accumulate 唯一源 EODHD 1m 已死,应已退休"
    )


def test_intraday_accumulate_command_is_gone_from_cli_help() -> None:
    assert "intraday-accumulate" not in _root_help()


# ---- C. 2 个 OUTDATED 一次性脚本(kept deleted) -----------------------------


@pytest.mark.parametrize(
    "rel_path",
    [
        "scripts/migrate_ledger.py",
        "scripts/seed_crypto_options_tickets.sh",
    ],
)
def test_outdated_one_off_script_is_gone(rel_path: str) -> None:
    assert not (_REPO_ROOT / rel_path).exists(), (
        f"{rel_path} 应已退休(OUTDATED,一次性迁移/建票已完成)"
    )


# ---- D. notify 零消费辅助符号 — 阳性对照见下(用户判据后回退,不再删除) -------


# ---- 阳性对照 -----------------------------------------------------------------


def test_web_console_still_importable_with_full_api_surface_positive_control() -> None:
    """阳性对照:web 控制台是唯一看板,26 个 /api 端点全须保持在(镜像六 tab)。

    2026-08-23 由 23 升到 26:macroflow 加了 /panel、/latest、/state 三个只读端点(#709)。
    这个数字是**下限守卫**——它防的是 Streamlit 退役时误删端点,不是禁止新增。"""
    from quant.web.app import app

    api_routes = [r for r in app.routes if getattr(r, "path", "").startswith("/api")]
    assert len(api_routes) == 26


def test_notify_manager_still_importable_positive_control() -> None:
    from quant.notify import NotificationManager

    assert NotificationManager is not None


def test_data_health_command_still_in_cli_help_positive_control() -> None:
    assert "data-health" in _root_help()


def test_kept_script_still_exists_positive_control() -> None:
    assert (_REPO_ROOT / "scripts" / "resolve_market_configs.py").exists()


def test_notify_restored_helpers_still_present_positive_control() -> None:
    """阳性对照:用户判据回退了这三个符号——能力型工具,静态零 importer 不代表没用。"""
    import quant.notify as notify

    assert hasattr(notify, "data_quality_alert")
    assert hasattr(notify, "build_notify_manager")
    assert hasattr(notify, "DEFAULT_EXPERIMENT_ALERT_PATH")


@pytest.mark.parametrize(
    "rel_path",
    [
        "scripts/video_harvest_batch.sh",
        "scripts/ingest_top_crypto.py",
        "scripts/seed_sentiment_data.py",
        "research/notify_demo.py",
    ],
)
def test_restored_capability_tool_still_exists_positive_control(rel_path: str) -> None:
    """阳性对照:用户判据回退了这四个文件——能力型工具,不是 RETIRED/OUTDATED/DUPLICATE。"""
    assert (_REPO_ROOT / rel_path).exists(), f"{rel_path} 应与 origin/main 一致地保留"
