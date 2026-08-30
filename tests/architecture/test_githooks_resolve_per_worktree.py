"""钩子必须跟**被操作的那棵工作树**走,不跟某个 checkout 走(qs-indz)。

`core.hooksPath` 是**仓级**配置,被所有 worktree 共享。它存成**绝对路径**时——实测主
checkout 上就是这么配的——每个 worktree agent 推送时执行的,是**主 checkout 当前停在哪个
commit** 上的那份钩子,而主 checkout 长期不在 main 上(它是人在用的工作副本)。

净效果:ADR-0012 最早的拦截点对每一个 worktree worker 都是死的。实测过两次代价:
supervisor 自己立了 qs-zn6a(P1 bug)却没写探针,**本地 pre-push 全绿推了上去**;
qs-e1nu.34/.35 同样,红只在 CI 才出现,并因此继承性阻塞了同期五个 PR。fornax 的
self-hosted runner 只有 4 个且经常排队——闸的价值在于**尽早**响,而这道闸被搬到了最晚的位置。

**这里测的是什么,以及为什么这样测**:qs-indz 立票时说「写不出一条诚实的红探针」,因为
坏的是**安装方式**(操作者机器上的配置),而针对它的断言会变成环境相关、退化成 skip——
那正是 `test_every_probe_in_the_repo_is_free_of_silent_skips` 明令禁止的形状。

那条判断对**探针**成立,对**这个**不成立:下面不去问「这台机器配对了没有」,而是在
`tmp_path` 里**现造一个仓 + 一棵 worktree**,把绝对 `core.hooksPath` 那个坏形状复现出来,
再断言仓里的分发器把它救回来。判据因此是**仓自己的代码**的性质,不是某台机器的状态——
零 skip、任何机器上结论相同。
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
HOOKS = REPO / ".githooks"
HOOK_NAMES = ("pre-commit", "pre-push")


def _git(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, check=True, timeout=60
    )


@pytest.fixture
def two_worktrees(tmp_path: Path) -> tuple[Path, Path]:
    """一个主 checkout + 一棵 worktree(+ 一个裸远端,pre-push 要有地方推),
    两边各有自己的 `.githooks`,内容刻意不同。

    主树那份写成「陈旧」的,worktree 那份写成「新鲜」的 —— 于是钩子实际从哪棵树读出来,
    是一个可以直接读到的事实,而不是一个需要推断的东西。
    """
    main, wt, remote = tmp_path / "main", tmp_path / "wt", tmp_path / "remote.git"
    main.mkdir()
    _git("init", "-q", "--bare", str(remote), cwd=tmp_path)
    _git("init", "-q", "-b", "main", cwd=main)
    _git("config", "user.email", "t@example.invalid", cwd=main)
    _git("config", "user.name", "t", cwd=main)
    _git("remote", "add", "origin", str(remote), cwd=main)
    (main / ".githooks" / "hooks.d").mkdir(parents=True)
    (main / "seed.txt").write_text("seed\n")
    _git("add", "-A", cwd=main)
    _git("commit", "-q", "--no-verify", "-m", "seed", cwd=main)
    _git("worktree", "add", "-q", str(wt), "-b", "wt", cwd=main)
    (wt / ".githooks" / "hooks.d").mkdir(parents=True)
    return main, wt


def _drive(hook: str, wt: Path) -> subprocess.CompletedProcess[str]:
    """Do the operation that fires ``hook`` in the worktree, and return git's own result.

    Driving each hook through the real git command is the point: what is under test is git's
    *resolution* of ``core.hooksPath``, so calling the script directly would test nothing.
    """
    (wt / "f.txt").write_text("x\n")
    _git("add", "-A", cwd=wt)
    if hook == "pre-commit":
        return subprocess.run(
            ["git", "commit", "-m", "x"], cwd=wt, capture_output=True, text=True, timeout=60
        )
    _git("commit", "-q", "--no-verify", "-m", "x", cwd=wt)
    return subprocess.run(
        ["git", "push", "-q", "origin", "wt"], cwd=wt, capture_output=True, text=True, timeout=60
    )


def _install(tree: Path, name: str, tag: str) -> None:
    """把仓里真正的分发器装进 `tree`,底下挂一个会报出自己身份的钩子体。"""
    shutil.copy(HOOKS / name, tree / ".githooks" / name)
    (tree / ".githooks" / name).chmod(0o755)
    body = tree / ".githooks" / "hooks.d" / name
    body.write_text(f'#!/bin/sh\necho "BODY={tag}"\nexit 1\n')
    body.chmod(0o755)


@pytest.mark.parametrize("name", HOOK_NAMES)
def test_an_absolute_hookspath_still_runs_the_worktrees_own_hook(
    name: str, two_worktrees: tuple[Path, Path]
) -> None:
    """核心契约:即使 `core.hooksPath` 被钉成主 checkout 的绝对路径,worktree 里的操作
    仍然执行 **worktree 自己**那份钩子体。这就是 qs-indz 那个坏形状。"""
    main, wt = two_worktrees
    _install(main, name, "STALE-MAIN-CHECKOUT")
    _install(wt, name, "FRESH-WORKTREE")
    _git("config", "core.hooksPath", str(main / ".githooks"), cwd=main)

    out = _drive(name, wt)

    assert "BODY=FRESH-WORKTREE" in out.stderr + out.stdout, out.stderr + out.stdout
    assert "BODY=STALE-MAIN-CHECKOUT" not in out.stderr + out.stdout


@pytest.mark.parametrize("name", HOOK_NAMES)
def test_a_relative_hookspath_needs_no_redirect_positive_control(
    name: str, two_worktrees: tuple[Path, Path]
) -> None:
    """阳性对照一:相对 `core.hooksPath` 本来就按工作树解析,分发器不该多此一举。

    实测(qs-indz 复核):相对值 `.githooks` 在 worktree 里解析到 worktree 自己的那份,
    绝对值才会钉死在主树 —— 所以给操作者的一行修法是**把它改成相对值**,而这一层分发器
    是为「改不动别人机器上的配置」准备的兜底。
    """
    main, wt = two_worktrees
    _install(main, name, "STALE-MAIN-CHECKOUT")
    _install(wt, name, "FRESH-WORKTREE")
    _git("config", "core.hooksPath", ".githooks", cwd=main)

    out = _drive(name, wt)

    assert "BODY=FRESH-WORKTREE" in out.stderr + out.stdout
    assert "钩子体取自本工作树" not in out.stderr  # 无需重定向,也就不该噪声


@pytest.mark.parametrize("name", HOOK_NAMES)
def test_the_hook_body_really_can_block_the_operation_positive_control(
    name: str, two_worktrees: tuple[Path, Path]
) -> None:
    """阳性对照二:这条链**真的**能拦住操作。

    没有它,上面两条可能只是在比对两段 echo,而真正要保证的是「钩子体的非零退出码穿透
    分发器」—— 一个吞掉退出码的 shim 会让每一道闸静默失效,正是本票要消灭的形状。
    """
    main, wt = two_worktrees
    _install(main, name, "STALE-MAIN-CHECKOUT")
    _install(wt, name, "FRESH-WORKTREE")
    _git("config", "core.hooksPath", str(main / ".githooks"), cwd=main)

    out = _drive(name, wt)

    assert out.returncode != 0, "钩子体 exit 1 没有拦住 commit —— 分发器吞掉了退出码"


@pytest.mark.parametrize("name", HOOK_NAMES)
def test_the_shipped_dispatcher_is_executable_and_delegates(name: str) -> None:
    """仓里发布的那两个分发器本身必须是可执行的、且真的指向 hooks.d。

    一个不可执行的钩子 git 会**静默跳过** —— 与「闸绿着但什么都没守」是同一个形状。
    """
    shim = HOOKS / name
    body = HOOKS / "hooks.d" / name

    assert shim.is_file() and shim.stat().st_mode & 0o111, f"{shim} 不可执行"
    assert body.is_file() and body.stat().st_mode & 0o111, f"{body} 不可执行"
    assert f"hooks.d/{name}" in shim.read_text(encoding="utf-8")
    assert "rev-parse --show-toplevel" in shim.read_text(encoding="utf-8")


def test_the_probe_gate_is_still_in_the_pre_push_body() -> None:
    """qs-indz 的原始症状是 pre-push 里**少了** probes 那一行。钉住它还在。"""
    body = (HOOKS / "hooks.d" / "pre-push").read_text(encoding="utf-8")

    assert "quant.probes" in body
