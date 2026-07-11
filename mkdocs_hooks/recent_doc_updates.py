"""mkdocs hook —"最近文档更新"页:构建时读 `git log`(限 `docs/` + `mkdocs.yml` 路径),
把最近改过文档站的提交/PR 渲染成 Material 原生的 grid cards。不装额外插件——grid cards
只需要 ``attr_list`` + ``md_in_html`` 两个已有/新增的 markdown 扩展,零第三方依赖。

commit subject 形如 ``... (#123)``(squash-merge 默认格式)时识别出 PR 号并链到该 PR,
否则退化成链到具体 commit——跟仓库里 PR 为主、少数直推 main 的提交习惯(如 `.cf-deploy-trigger`
那类哨兵改动)一致。
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

from mkdocs.structure.files import File

_ROOT = Path(__file__).resolve().parent.parent
_URI = "live/recent-doc-updates.md"
_TITLE = "最近文档更新"
_NAV_AFTER = "更新日志 (Changelog)"
_REPO = "https://github.com/ChiChasesCheese/Quant-Stroller"
_WATCH_PATHS = ("docs", "mkdocs.yml")
_MAX_COMMITS = 12
_PR_SUFFIX = re.compile(r"\(#(\d+)\)\s*$")
_SEP = "\x1f"


def _commits() -> list[dict[str, str]]:
    fmt = f"%h{_SEP}%ad{_SEP}%s"
    try:
        proc = subprocess.run(
            [
                "git",
                "log",
                f"-n{_MAX_COMMITS}",
                f"--pretty=format:{fmt}",
                "--date=short",
                "--",
                *_WATCH_PATHS,
            ],
            cwd=_ROOT,
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
    except (subprocess.CalledProcessError, OSError, subprocess.TimeoutExpired):
        return []
    commits = []
    for line in proc.stdout.splitlines():
        parts = line.split(_SEP)
        if len(parts) != 3:
            continue
        sha, date, subject = parts
        commits.append({"sha": sha, "date": date, "subject": subject})
    return commits


def _url(commit: dict[str, str]) -> str:
    m = _PR_SUFFIX.search(commit["subject"])
    if m:
        return f"{_REPO}/pull/{m.group(1)}"
    return f"{_REPO}/commit/{commit['sha']}"


def _card(commit: dict[str, str]) -> str:
    subject = commit["subject"].replace("__", r"\_\_")
    return f"-   __{subject}__\n\n    ---\n\n    {commit['date']} · [查看改动]({_url(commit)})"


def _gen() -> str:
    lines = [
        f"# {_TITLE}\n",
        f"构建时从 `git log`(限 `{'`、`'.join(_WATCH_PATHS)}` 路径)取最近 {_MAX_COMMITS} 条改动,"
        "自动生成——不用手动维护这个列表。\n",
    ]
    commits = _commits()
    if not commits:
        lines.append(
            "(本次构建环境拿不到完整 git 历史,暂无数据——CI 已用 `fetch-depth: 0`,"
            "本地构建若是浅克隆,先 `git fetch --unshallow`。)"
        )
        return "\n".join(lines)
    lines.append('<div class="grid cards" markdown>\n')
    lines.append("\n\n".join(_card(c) for c in commits))
    lines.append("\n</div>")
    return "\n".join(lines)


def on_config(config: Any) -> Any:
    entry = {_TITLE: _URI}
    nav = config.get("nav")
    if not isinstance(nav, list) or entry in nav:
        return config
    idx = next((i for i, n in enumerate(nav) if isinstance(n, dict) and _NAV_AFTER in n), None)
    nav.insert(idx + 1 if idx is not None else len(nav), entry)
    return config


def on_files(files: Any, config: Any) -> Any:
    files.append(File.generated(config, _URI, content=_gen()))
    return files
