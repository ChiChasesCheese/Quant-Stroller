"""docsgov.freshness — 现状页 last_reviewed 时限(Giant Swarm frontmatter-validator 模式).

last-updated(git,另一 agent 的 #190 已做可见性)≠ last-reviewed(有人断言"核对过
仍正确")。注册表登记所有「声称现状」的页面;超窗 WARN,超 2 倍窗 FAIL,历史页
(diary/adr/changelog)不登记即天然豁免。
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from quant.docsgov.freshness import check_freshness, touch_page

NOW = datetime(2026, 7, 11, tzinfo=UTC)


def _cfg(pages: list[dict]) -> dict:
    return {"freshness": {"pages": pages}}


def _repo(tmp_path: Path) -> Path:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/current.md").write_text("# 现状页\n")
    return tmp_path


class TestFreshness:
    def test_within_window_is_silent(self, tmp_path: Path) -> None:
        root = _repo(tmp_path)
        cfg = _cfg([{"path": "docs/current.md", "last_reviewed": "2026-07-01", "window_days": 45}])
        assert check_freshness(root, cfg, now=NOW) == []

    def test_over_window_warns_over_double_fails(self, tmp_path: Path) -> None:
        root = _repo(tmp_path)
        warn_cfg = _cfg(
            [{"path": "docs/current.md", "last_reviewed": "2026-05-20", "window_days": 45}]
        )
        warns = check_freshness(root, cfg=warn_cfg, now=NOW)
        assert len(warns) == 1 and warns[0].kind == "freshness-warn"
        fail_cfg = _cfg(
            [{"path": "docs/current.md", "last_reviewed": "2026-03-01", "window_days": 45}]
        )
        fails = check_freshness(root, cfg=fail_cfg, now=NOW)
        assert len(fails) == 1 and fails[0].kind == "freshness-fail"

    def test_registered_page_must_exist(self, tmp_path: Path) -> None:
        root = _repo(tmp_path)
        cfg = _cfg([{"path": "docs/gone.md", "last_reviewed": "2026-07-01", "window_days": 45}])
        findings = check_freshness(root, cfg, now=NOW)
        assert len(findings) == 1 and findings[0].kind == "freshness-fail"

    def test_touch_updates_the_registry_in_place(self, tmp_path: Path) -> None:
        root = _repo(tmp_path)
        cfg_file = root / "config/docsgov.json"
        cfg_file.parent.mkdir()
        import json

        cfg_file.write_text(
            json.dumps(
                _cfg(
                    [{"path": "docs/current.md", "last_reviewed": "2026-01-01", "window_days": 45}]
                )
            )
        )
        touch_page(cfg_file, "docs/current.md", now=NOW)
        data = json.loads(cfg_file.read_text())
        assert data["freshness"]["pages"][0]["last_reviewed"] == "2026-07-11"
