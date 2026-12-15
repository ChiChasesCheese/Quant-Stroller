"""chi_mini_daily.sh:fornax 镜像失败会连带杀掉 IB 纸面跟踪(qs-140a)。

脚本两步:① rsync 把 fornax 的研究产物镜像到 ``~/.quant/from_fornax/``;② 起 IB 纸面网关,
逐本书 forward-track。第 ② 步**不读**第 ① 步的产物(``us_book_forward_track.py`` 里没有
``from_fornax``),但整个脚本跑在 ``set -euo pipefail`` 下,rsync 一失败就整体退出。

实测:fornax 从 2026-11-23 起连不上,之后 16 个工作日的 daily 日志都只有一行
``ssh … Operation timed out``,launchctl 的 last exit 是 255 —— 两本书的纸面跟踪全部中断,
而它们本来跑得了。

探针在临时目录里跑**真脚本**:rsync / uv / git 用 PATH 上的桩替换,IB 网关脚本换成桩,
``HOME`` 指向临时目录。不连网、不碰 IB、不写真实的 ``~/.quant``。

**已修复**:rsync 包进 ``if``,失败只告警、记下退出码,跟踪照常跑;退出码 0 全部成功 ·
1 有书跟踪失败 · 2 仅镜像失败(两本书都跟踪了)。xfail 已摘,下面两条现在是常绿的回归守卫。
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "chi_mini_daily.sh"
_BOOKS = ["us_diversified", "overnight_etf"]


def _stub(path: Path, body: str) -> None:
    path.write_text("#!/bin/bash\n" + body + "\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _run(tmp_path: Path, *, rsync_exit: int, uv_exit: int = 0) -> tuple[int, list[str], str]:
    """在沙盒里跑一次脚本,返回 (退出码, 被 forward-track 的书, 合并输出)。"""
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    shutil.copy2(_SCRIPT, repo / "scripts" / "chi_mini_daily.sh")
    (repo / ".env").write_text("", encoding="utf-8")
    log = tmp_path / "calls.log"
    _stub(repo / "scripts" / "ib_gateway.sh", f'echo "ib_gateway $*" >> "{log}"')

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _stub(
        bin_dir / "rsync",
        f'echo "ssh: connect to host fornax: Operation timed out" >&2\nexit {rsync_exit}',
    )
    _stub(bin_dir / "uv", f'echo "uv $*" >> "{log}"\nexit {uv_exit}')
    _stub(bin_dir / "git", 'echo "abc1234"')

    home = tmp_path / "home"
    home.mkdir()
    env = {**os.environ, "HOME": str(home), "PATH": f"{bin_dir}:/usr/bin:/bin"}
    env.pop("SKIP_FORNAX", None)
    proc = subprocess.run(
        ["/bin/bash", str(repo / "scripts" / "chi_mini_daily.sh")],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    _assert_gateway_brackets_tracking(calls)
    return proc.returncode, _tracked_books(calls), proc.stdout + proc.stderr


def _assert_gateway_brackets_tracking(calls: list[str]) -> None:
    """The gateway comes up before any book is tracked and the EXIT trap takes it down last."""
    gateway = [c for c in calls if c.startswith("ib_gateway")]
    assert gateway[:1] == ["ib_gateway up paper"], calls
    assert calls[-1] == "ib_gateway down paper", calls
    first_book = next((i for i, c in enumerate(calls) if c.startswith("uv")), len(calls))
    assert calls.index("ib_gateway up paper") < first_book, calls


def _tracked_books(calls: list[str]) -> list[str]:
    """检测器:桩日志里,哪些书真的被 forward-track 了。"""
    out: list[str] = []
    for line in calls:
        parts = line.split()
        if parts[:1] == ["uv"] and "--book" in parts:
            out.append(parts[parts.index("--book") + 1])
    return out


def test_a_failed_fornax_mirror_does_not_stop_forward_tracking(tmp_path: Path) -> None:
    rc, tracked, output = _run(tmp_path, rsync_exit=255)
    assert tracked == _BOOKS, output
    assert rc == 2, "镜像失败仍要让 launchd 看到非零退出码,且与跟踪失败(1)区分开"


def test_harness_positive_control(tmp_path: Path) -> None:
    """镜像成功时,桩环境里两本书都会被跟踪、退出码为 0 —— 沙盒本身能跑通、检测器看得见。"""
    rc, tracked, output = _run(tmp_path, rsync_exit=0)
    assert tracked == _BOOKS, output
    assert rc == 0, output


def test_a_book_that_fails_to_track_outranks_a_failed_mirror(tmp_path: Path) -> None:
    """跟踪失败(1)比仅镜像失败(2)更重:两者同时发生时报 1。"""
    rc, tracked, output = _run(tmp_path, rsync_exit=255, uv_exit=1)
    assert tracked == _BOOKS, output  # 一本失败不影响其余的书继续跟踪
    assert rc == 1, output
