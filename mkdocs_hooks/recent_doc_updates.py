"""mkdocs hook -- the "recent doc updates" page: lists the **specific pages** changed recently
(not commits/PRs); each card links straight to that page. At build time one
`git log --name-only -- docs` call yields a "file path -> date of last change" map (commits are
walked newest to oldest and each file keeps only its first occurrence, i.e. its latest change),
which is rendered as Material-native grid cards. No third-party dependencies -- only the
``attr_list`` and ``md_in_html`` markdown extensions.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from mkdocs.structure.files import File

_ROOT = Path(__file__).resolve().parent.parent
_DOCS_PREFIX = "docs/"
_URI = "live/recent-doc-updates.md"
_TITLE = "最近文档更新"
_NAV_AFTER = "更新日志 (Changelog)"
_MAX_PAGES = 15
_MAX_COMMITS_SCAN = 300
_SKIP_URIS = {"ideas/_template.md"}
_DATE_MARK = "\x01"


def _page_files(files: Any) -> dict[str, Any]:
    return {
        f.src_uri: f
        for f in files.documentation_pages()
        if not f.src_uri.startswith(("live/", "research/")) and f.src_uri not in _SKIP_URIS
    }


def _recent_uris(valid_uris: set[str]) -> list[tuple[str, str]]:
    """[(src_uri, date), ...] most-recently-changed first, deduped, capped at _MAX_PAGES."""
    try:
        proc = subprocess.run(
            [
                "git",
                "log",
                f"-n{_MAX_COMMITS_SCAN}",
                "--name-only",
                f"--pretty=format:{_DATE_MARK}%ad",
                "--date=short",
                "--",
                "docs",
            ],
            cwd=_ROOT,
            capture_output=True,
            text=True,
            timeout=15,
            check=True,
        )
    except (subprocess.CalledProcessError, OSError, subprocess.TimeoutExpired):
        return []
    date = None
    seen: dict[str, str] = {}
    for line in proc.stdout.splitlines():
        if line.startswith(_DATE_MARK):
            date = line[len(_DATE_MARK) :]
            continue
        if not line or date is None or not line.startswith(_DOCS_PREFIX):
            continue
        uri = line[len(_DOCS_PREFIX) :]
        if uri in seen or uri not in valid_uris:
            continue
        seen[uri] = date
        if len(seen) >= _MAX_PAGES:
            break
    return list(seen.items())


def _title(file: Any) -> str:
    try:
        text = file.content_string
    except OSError:
        return Path(file.src_uri).stem
    for line in text.splitlines()[:10]:
        line = line.strip()
        if line.startswith("# "):
            return line[2:].strip()
    return Path(file.src_uri).stem


def _card(uri: str, date: str, file: Any) -> str:
    title = _title(file).replace("__", r"\_\_")
    link = f"../{uri}"
    return f"-   [__{title}__]({link})\n\n    ---\n\n    最后更新 {date}"


def _gen(recents: list[tuple[str, str]], page_files: dict[str, Any]) -> str:
    lines = [
        f"# {_TITLE}\n",
        f"构建时从 `git log`(限 `docs/` 路径)取最近改过的 {_MAX_PAGES} 个页面,自动生成——"
        "每张卡片直接链到对应页面,不用手动维护这份列表。\n",
    ]
    if not recents:
        lines.append(
            "(本次构建环境拿不到完整 git 历史,暂无数据——CI 已用 `fetch-depth: 0`,"
            "本地构建若是浅克隆,先 `git fetch --unshallow`。)"
        )
        return "\n".join(lines)
    lines.append('<div class="grid cards" markdown>\n')
    lines.append("\n\n".join(_card(uri, date, page_files[uri]) for uri, date in recents))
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
    page_files = _page_files(files)
    recents = _recent_uris(set(page_files))
    files.append(File.generated(config, _URI, content=_gen(recents, page_files)))
    return files
