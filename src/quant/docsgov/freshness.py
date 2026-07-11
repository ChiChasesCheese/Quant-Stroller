"""freshness — 现状页 review 时限闸(注册表制).

``config/docsgov.json`` 的 ``freshness.pages`` 登记所有「声称当前状态」的页面:
``{path, last_reviewed, window_days}``。超窗 → WARN(kind=freshness-warn);超 2 倍窗
或页面不存在 → FAIL(kind=freshness-fail)。历史记录页(diary/adr/changelog)不登记,
天然豁免。语义与 git last-updated 互补:updated 是"动过",reviewed 是"核对过仍正确"
—— 语义审计 routine 每轮扫完应 ``--touch`` 刷新它扫过的页。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from quant.docsgov.refs import Finding


def check_freshness(
    root: Path, cfg: dict[str, Any], *, now: datetime | None = None
) -> list[Finding]:
    now = now or datetime.now(tz=UTC)
    findings: list[Finding] = []
    for page in cfg.get("freshness", {}).get("pages", []):
        path = str(page["path"])
        window = int(page.get("window_days", 45))
        if not (root / path).is_file():
            findings.append(
                Finding(
                    path, "freshness-fail", path, "registered current-state page does not exist"
                )
            )
            continue
        reviewed = datetime.fromisoformat(str(page["last_reviewed"])).replace(tzinfo=UTC)
        age = (now - reviewed).days
        if age > 2 * window:
            findings.append(
                Finding(
                    path,
                    "freshness-fail",
                    path,
                    f"last reviewed {age}d ago (> 2x window of {window}d) — re-audit it "
                    f"against the code, then `python -m quant.docsgov touch {path}`",
                )
            )
        elif age > window:
            findings.append(
                Finding(
                    path,
                    "freshness-warn",
                    path,
                    f"last reviewed {age}d ago (window {window}d) — due for a review pass",
                )
            )
    return findings


def touch_page(config_file: Path, path: str, *, now: datetime | None = None) -> None:
    """Stamp ``last_reviewed = today`` for one registered page (after a real review)."""
    now = now or datetime.now(tz=UTC)
    data = json.loads(config_file.read_text())
    pages = data.get("freshness", {}).get("pages", [])
    hits = [p for p in pages if p.get("path") == path]
    if not hits:
        raise KeyError(f"{path!r} is not registered under freshness.pages")
    for p in hits:
        p["last_reviewed"] = now.date().isoformat()
    config_file.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
