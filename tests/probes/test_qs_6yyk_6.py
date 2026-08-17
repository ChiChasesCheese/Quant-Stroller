"""表面层零消费者清理(qs-6yyk.6,收缩 epic qs-6yyk)。

审计(S1/S7/S11/S12,A 级探针:import 图 + 端点对照 + 引用扫描)四组均确认零消费者:

* Streamlit legacy dashboard ``quant.app``(``dashboard.py`` 422 行)——唯一 import 自身;
  web 控制台 23 个 ``/api`` 端点全部被前端消费,与六 tab 一一对应(routers 文档串 "Mirrors
  the Streamlit tab_*"),web 已是唯一看板。``tests/app/test_app_views.py`` 测的是
  UI 无关的 ``quant.reports`` 计算层(非 dashboard 本身),搬到 ``tests/reports/``。
* ``quant.data.intraday_accumulate``(71 行 + CLI ``intraday-accumulate``):唯一源
  EODHD 1m 已死,0 文档/0 routine/0 CLI 测试引用。
* 5 个一次性脚本(``ingest_top_crypto.py`` / ``migrate_ledger.py`` /
  ``seed_crypto_options_tickets.sh`` / ``seed_sentiment_data.py`` /
  ``video_harvest_batch.sh``):文件名词干在 docs/CI/CLAUDE/routine/src/tests 里
  除脚本自身与 ADR/spec 历史叙事外零命中。
* ``quant.notify`` 的 ``data_quality_alert`` / ``build_notify_manager`` /
  ``DEFAULT_EXPERIMENT_ALERT_PATH``:src 零消费者(仅 tests/研究 demo);
  ``research/notify_demo.py``(195 行)一并退休。notify 其余 7 个活消费者
  (``Notification``/``NotificationManager``/``experiment_verdict``/``promotion_verdict``/
  ``emit_notify`` 等)不动。

这是 task 票的收尾探针,不是 bug 探针:同一 PR 内先红后绿,所以**不带** xfail 标记 ——
它的角色是永久回归守卫(有人再把这些表面加回来会立刻红)。

阳性对照钉住的是「探针测的是这四组表面,不是整个模块/包」:``quant.web``、
``quant.notify.NotificationManager``、``quant --help`` 的 ``data-health``、
``scripts/resolve_market_configs.py`` 均须保持在。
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


# ---- A. Streamlit legacy dashboard -----------------------------------------


def test_quant_app_is_gone() -> None:
    assert find_spec("quant.app") is None, "quant.app(Streamlit legacy dashboard)应已退休"


def test_pyproject_has_no_app_extra() -> None:
    data = tomllib.loads((_REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    extras = data["project"]["optional-dependencies"]
    assert "app" not in extras, "[app] extra(streamlit/plotly/redis)应已删除"


# ---- B. intraday-accumulate -------------------------------------------------


def test_intraday_accumulate_module_is_gone() -> None:
    assert find_spec("quant.data.intraday_accumulate") is None, (
        "intraday_accumulate 唯一源 EODHD 1m 已死,应已退休"
    )


def test_intraday_accumulate_command_is_gone_from_cli_help() -> None:
    assert "intraday-accumulate" not in _root_help()


# ---- C. 5 个一次性脚本 -------------------------------------------------------


@pytest.mark.parametrize(
    "rel_path",
    [
        "scripts/ingest_top_crypto.py",
        "scripts/migrate_ledger.py",
        "scripts/seed_crypto_options_tickets.sh",
        "scripts/seed_sentiment_data.py",
        "scripts/video_harvest_batch.sh",
    ],
)
def test_one_off_script_is_gone(rel_path: str) -> None:
    assert not (_REPO_ROOT / rel_path).exists(), f"{rel_path} 应已退休(零活引用,仅剩历史叙事)"


# ---- D. notify 零消费辅助符号 -------------------------------------------------


def test_notify_zero_consumer_helpers_are_gone() -> None:
    import quant.notify as notify

    assert not hasattr(notify, "data_quality_alert")
    assert not hasattr(notify, "build_notify_manager")
    assert not hasattr(notify, "DEFAULT_EXPERIMENT_ALERT_PATH")


def test_notify_demo_script_is_gone() -> None:
    assert not (_REPO_ROOT / "research" / "notify_demo.py").exists()


# ---- 阳性对照 -----------------------------------------------------------------


def test_web_console_still_importable_with_full_api_surface_positive_control() -> None:
    """阳性对照:web 控制台是唯一看板,23 个 /api 端点全须保持在(镜像六 tab)。"""
    from quant.web.app import app

    api_routes = [r for r in app.routes if getattr(r, "path", "").startswith("/api")]
    assert len(api_routes) == 23


def test_notify_manager_still_importable_positive_control() -> None:
    from quant.notify import NotificationManager

    assert NotificationManager is not None


def test_data_health_command_still_in_cli_help_positive_control() -> None:
    assert "data-health" in _root_help()


def test_kept_script_still_exists_positive_control() -> None:
    assert (_REPO_ROOT / "scripts" / "resolve_market_configs.py").exists()
