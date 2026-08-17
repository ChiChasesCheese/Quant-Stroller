"""experiment 零消费者清理(qs-6yyk.3,收缩 epic qs-6yyk)—— 删掉的东西真的不在了。

主张(审计 PROBED:AST 计数 + rg src/tests/research/scripts/docs/routine/.claude/.github):

- ``quant.experiment.alpha_league``:仅 ``__init__`` 再导出,research/scripts 零消费者;
- ``quant.experiment.research_loop`` + CLI ``research-loop`` 组:默认 checkpoint
  ``research/ops/research_loop.json`` 不存在,PhaseRunner 唯一实现 ClickPhaseRunner
  (用 CliRunner 自调 CLI),routine.md/skills/scripts/CI 零引用;
- ``quant.experiment.tracking`` + ``Settings.tracking_backend``:mlflow/wandb 不在任何 extra,
  只有 Null sink 可实例化,``harness.emit_tracking`` 永远是 no-op;
- ``quant.experiment.xref``:``check_xref`` 的 src 消费者为零,不在 CI/hook 里 —— 删,
  ``family_aliases`` 留下(ledger n_trials 别名合并依赖);
- CLI ``experiment`` / ``book`` 玩具命令:硬编码信号写 ``cli_momentum``/``cli_book`` 家族,
  ledger_root=tempfile,不是任何流程的一环。

探针形状:``find_spec`` 为 None(模块级)+ ``quant --help`` 表面(CLI 级)+
``Settings.model_fields``(配置级);阳性对照证明同一套检测手段对**该留下的东西**答得出「在」。
本票是 task 不是 bug:探针在同一 PR 内由红转绿,不挂 xfail。
"""

from __future__ import annotations

from importlib.util import find_spec

from click.testing import CliRunner

from quant.cli import cli
from quant.config import Settings

_DELETED_MODULES = (
    "quant.experiment.alpha_league",
    "quant.experiment.research_loop",
    "quant.experiment.tracking",
    "quant.experiment.xref",
)

_DELETED_COMMANDS = ("experiment", "book", "research-loop")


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


def test_zero_consumer_modules_are_gone() -> None:
    """四个模块的 spec 都找不到 —— 不是「还在但没人 import」。"""
    assert [m for m in _DELETED_MODULES if find_spec(m) is not None] == []


def test_toy_and_research_loop_commands_left_the_cli_surface() -> None:
    assert set(_DELETED_COMMANDS).isdisjoint(_root_commands())


def test_settings_no_longer_carry_tracking_backend() -> None:
    assert "tracking_backend" not in Settings.model_fields


def test_experiment_facade_dropped_the_deleted_names() -> None:
    """``from quant.experiment import ...`` 不再暴露 alpha_league / tracking 的名字。"""
    import quant.experiment as pkg

    gone = {
        "signal_catalog",
        "feed_ensemble",
        "feed_gate_book",
        "strategy_corr_matrix",
        "emit_tracking",
        "tracking_sink",
        "TrackingSink",
    }
    assert gone.isdisjoint(pkg.__all__)
    assert [n for n in gone if hasattr(pkg, n)] == []


def test_kept_modules_still_import_positive_control() -> None:
    """同一把尺子量该留下的:ledger / family_aliases / probes 都在。"""
    for mod in ("quant.experiment.ledger", "quant.experiment.family_aliases", "quant.probes"):
        assert find_spec(mod) is not None, mod


def test_kept_commands_still_on_the_cli_surface_positive_control() -> None:
    """``scoreboard`` / ``check-ledger-charges``(ADR-0009)还在同一份 help 里。"""
    assert {"scoreboard", "check-ledger-charges"} <= _root_commands()


def test_settings_probe_can_see_a_real_field_positive_control() -> None:
    assert "quant_data_cache" in Settings.model_fields
