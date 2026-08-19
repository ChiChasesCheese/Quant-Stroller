"""experiment 零消费者清理(qs-6yyk.3,收缩 epic qs-6yyk)—— 收窄复核(2026-08-18)。

用户规则(2026-08-18):静态「0 importers」≠ 未用 —— agent 会临时 import 工具模块、不留代码
痕迹;shrink 只能删 RETIRED / OUTDATED / DUPLICATE,能力模块要留。据此复核原票四项删除:

- ``quant.experiment.alpha_league``:**恢复**。Alpha League 是能力模块(vault 相关矩阵 →
  ensemble/gate_book 入口),不是废弃代码,即使 research/scripts 目前零消费者。
- ``quant.experiment.research_loop`` + CLI ``research-loop`` 组(含 ``ClickPhaseRunner``):
  **恢复**。研究状态机是能力,routine/skills/CI 零引用不代表它是 RETIRED/OUTDATED/DUPLICATE。
- ``quant.experiment.tracking`` + ``Settings.tracking_backend``:**恢复**。MLflow/W&B sidecar
  懒导入薄适配,主 env 不装不代表能力该删。
- ``quant.experiment.xref``:**恢复**。``check_xref`` 是完整性检测能力(接 ledger 家族名与
  ``family_aliases`` 注册表的交叉引用),不是 demo;``family_aliases.registered_alias_pairs``
  随之恢复(xref 唯一消费者)。
- CLI ``experiment`` / ``book`` 玩具命令:**维持删除**。硬编码信号写 ``cli_momentum``/
  ``cli_book`` 家族,ledger_root=tempfile,是 demo 不是能力,符合 RETIRED/OUTDATED 判据——
  这两个才是本票唯一站得住的删除。

探针形状:``find_spec`` 为 not None(模块级,四项全恢复)+ ``quant --help`` 表面(CLI 级:
research-loop 回归,experiment/book 仍不在)+ ``Settings.model_fields``(配置级:
tracking_backend 回归)。阳性对照证明同一套检测手段对**该留下的东西**(ledger /
family_aliases / probes / scoreboard / check-ledger-charges / quant_data_cache)答得出「在」。
"""

from __future__ import annotations

from importlib.util import find_spec

from click.testing import CliRunner

from quant.cli import cli
from quant.config import Settings

# Restored per the 2026-08-18 user rule: capability modules, not zero-consumer cruft.
_RESTORED_MODULES = (
    "quant.experiment.alpha_league",
    "quant.experiment.research_loop",
    "quant.experiment.tracking",
    "quant.experiment.xref",
)

# Toy CLI commands stay gone (demo signals writing throwaway ledger families).
_STILL_DELETED_COMMANDS = ("experiment", "book")

# research-loop is a capability group (checkpoint/HITL/replay orchestration) — restored.
_RESTORED_COMMANDS = ("research-loop",)


def _root_help() -> str:
    result = CliRunner().invoke(cli, ["--help"])
    assert result.exit_code == 0, result.output
    return result.output


def _root_commands() -> set[str]:
    """``quant --help`` 列出的顶层命令名(取 Commands: 块每行首个 token)。"""
    text = _root_help()
    block = text.split("Commands:", 1)[1]
    return {
        line.split()[0] for line in block.splitlines() if line.startswith("  ") and line.split()
    }


def test_restored_capability_modules_import() -> None:
    """alpha_league / research_loop / tracking / xref are back — capability, not cruft."""
    assert [m for m in _RESTORED_MODULES if find_spec(m) is None] == []


def test_toy_commands_left_the_cli_surface() -> None:
    assert set(_STILL_DELETED_COMMANDS).isdisjoint(_root_commands())


def test_research_loop_command_is_on_the_cli_surface() -> None:
    assert set(_RESTORED_COMMANDS) <= _root_commands()


def test_settings_still_carry_tracking_backend() -> None:
    assert "tracking_backend" in Settings.model_fields


def test_experiment_facade_still_exposes_restored_names() -> None:
    """``from quant.experiment import ...`` still surfaces alpha_league / tracking names."""
    import quant.experiment as pkg

    restored = {
        "signal_catalog",
        "feed_ensemble",
        "feed_gate_book",
        "strategy_corr_matrix",
        "emit_tracking",
        "tracking_sink",
        "TrackingSink",
    }
    assert restored <= set(pkg.__all__)
    assert [n for n in restored if not hasattr(pkg, n)] == []


def test_kept_modules_still_import_positive_control() -> None:
    """同一把尺子量该留下的:ledger / family_aliases / probes 都在。"""
    for mod in ("quant.experiment.ledger", "quant.experiment.family_aliases", "quant.probes"):
        assert find_spec(mod) is not None, mod


def test_kept_commands_still_on_the_cli_surface_positive_control() -> None:
    """``scoreboard`` / ``check-ledger-charges``(ADR-0009)还在同一份 help 里。"""
    assert {"scoreboard", "check-ledger-charges"} <= _root_commands()


def test_settings_probe_can_see_a_real_field_positive_control() -> None:
    assert "quant_data_cache" in Settings.model_fields
