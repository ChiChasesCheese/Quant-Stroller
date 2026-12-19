"""Spec for the changelog governance gate (docsgov changelog, qs-t2s2 fragment directory).

Contract: a PR that changes `src/quant/**/*.py` code must add, in the same PR, a
`changelog.d/*.md` fragment file, and the fragment must carry a **PR link (#NNN) + bullets
listing the changes**. This is a hard gate (an upgrade of the old narrative's advisory
reminder); fake diffs of plain lists are fed in, zero git (mirrors test_check_docs_sync.py).

Before qs-t2s2 this gate checked the added lines of `docs/changelog.md` itself; the fragment
directory moved the editing site to `changelog.d/<ticket>.md` (structurally conflict-free), and
the criterion changed from "changed contains docs/changelog.md" to "changed contains a
non-reserved-name changelog.d/*.md".
"""

from __future__ import annotations

from quant.docsgov.changelog import check_changelog, is_changelog_fragment


def test_code_change_without_fragment_fails() -> None:
    findings = check_changelog(["src/quant/scout/triage.py"], fragment_added_lines=[])
    assert [f.kind for f in findings] == ["changelog-fragment-missing"]
    assert findings[0].doc == "changelog.d"


def test_code_change_with_fragment_pr_link_and_bullet_passes() -> None:
    changed = ["src/quant/scout/triage.py", "changelog.d/qs-abc1.md"]
    added = [
        "## 2026-07-14 · scout 想法漏斗",
        "**新增**",
        "- **`quant.scout.triage`**: raw idea 事件日志 → agent 复审 (#246)",
    ]
    assert check_changelog(changed, fragment_added_lines=added) == []


def test_fragment_touched_but_missing_pr_link_fails() -> None:
    changed = ["src/quant/scout/triage.py", "changelog.d/qs-abc1.md"]
    added = ["- 加了个 triage 漏斗但没写 PR 号"]  # bullet present, PR link absent
    findings = check_changelog(changed, fragment_added_lines=added)
    assert [f.kind for f in findings] == ["changelog-malformed"]
    assert "PR link" in findings[0].detail


def test_fragment_touched_but_no_bullet_fails() -> None:
    changed = ["src/quant/scout/triage.py", "changelog.d/qs-abc1.md"]
    added = [
        "## 2026-07-14 · 标题 (#246)",
        "一段没有 bullet 的散文",
    ]  # PR link present, bullet absent
    findings = check_changelog(changed, fragment_added_lines=added)
    assert [f.kind for f in findings] == ["changelog-malformed"]
    assert "bullet" in findings[0].detail


def test_docs_only_change_needs_no_fragment() -> None:
    # A docs-only change is not a code change -- no changelog fragment is enforced
    assert check_changelog(["docs/concepts/foo.md"], fragment_added_lines=[]) == []


def test_tests_only_change_needs_no_fragment() -> None:
    # tests/ is not under src/quant -- changing tests does not enforce a changelog fragment
    assert check_changelog(["tests/scout/test_scout_triage.py"], fragment_added_lines=[]) == []


def test_pr_url_form_also_counts_as_link() -> None:
    changed = ["src/quant/cli.py", "changelog.d/qs-abc1.md"]
    added = ["- 新命令 (https://github.com/ChiChasesCheese/Quant-Stroller/pull/246)"]
    assert check_changelog(changed, fragment_added_lines=added) == []


def test_template_fragment_does_not_satisfy_the_gate() -> None:
    # Touching only a reserved-name template file (e.g. a wording tweak) does not count as
    # "added a fragment" -- avoids a false pass.
    findings = check_changelog(
        ["src/quant/scout/triage.py", "changelog.d/_template.md"],
        fragment_added_lines=["- 编辑了模板 (#1)"],
    )
    assert [f.kind for f in findings] == ["changelog-fragment-missing"]


def test_multiple_fragments_only_need_one_valid() -> None:
    # In principle one PR can add several fragments (e.g. linked to two tickets at once); as
    # long as the combined added lines satisfy bullet + PR link it passes -- the criterion is
    # "the added lines of this batch of fragments", not an independent per-file judgement.
    changed = ["src/quant/cli.py", "changelog.d/qs-abc1.md", "changelog.d/qs-abc2.md"]
    added = ["## 2026-07-14 · 标题", "- 改了 A (#1)"]
    assert check_changelog(changed, fragment_added_lines=added) == []


def test_expected_pr_own_number_passes() -> None:
    changed = ["src/quant/cli.py", "changelog.d/qs-uou4.md"]
    added = ["## 标题(qs-uou4,#588)", "- 新增 X (#588)"]
    assert check_changelog(changed, fragment_added_lines=added, expected_pr="588") == []


def test_expected_pr_rejects_cross_reference_to_a_different_ticket() -> None:
    # qs-uou4 review finding: the fragment's only `#\\d+` was a cross-reference to a SIBLING
    # ticket's PR (qs-spuj, #587), not its own (#588) — the lenient any-match gate let it
    # through. With `expected_pr` set, that must now fail.
    changed = ["src/quant/cli.py", "changelog.d/qs-uou4.md"]
    added = [
        "## 标题(qs-uou4)",
        "- 复用 ex_date_free_window(qs-spuj,#587)",
    ]
    findings = check_changelog(changed, fragment_added_lines=added, expected_pr="588")
    assert [f.kind for f in findings] == ["changelog-malformed"]
    assert "#588" in findings[0].detail


def test_expected_pr_none_falls_back_to_lenient_any_match() -> None:
    # No PR number available (local run / push event) — old lenient behavior preserved.
    changed = ["src/quant/cli.py", "changelog.d/qs-uou4.md"]
    added = ["## 标题(qs-uou4)", "- 复用 …(qs-spuj,#587)"]
    assert check_changelog(changed, fragment_added_lines=added, expected_pr=None) == []


def test_expected_pr_matches_pull_url_form() -> None:
    changed = ["src/quant/cli.py", "changelog.d/qs-abc1.md"]
    added = ["- 新命令 (https://github.com/ChiChasesCheese/Quant-Stroller/pull/246)"]
    assert check_changelog(changed, fragment_added_lines=added, expected_pr="246") == []


def test_expected_pr_does_not_match_a_number_that_merely_contains_it() -> None:
    # #246 must not satisfy expected_pr="24" or "2460" — substring false positives.
    changed = ["src/quant/cli.py", "changelog.d/qs-abc1.md"]
    added = ["- 新命令 (#246)"]
    assert check_changelog(changed, fragment_added_lines=added, expected_pr="24") != []
    assert check_changelog(changed, fragment_added_lines=added, expected_pr="2460") != []


def test_is_changelog_fragment() -> None:
    assert is_changelog_fragment("changelog.d/qs-t2s2.md") is True
    assert is_changelog_fragment("changelog.d/571.md") is True
    assert is_changelog_fragment("changelog.d/_template.md") is False
    assert is_changelog_fragment("docs/changelog.md") is False
    assert is_changelog_fragment("changelog.d/nested/qs-abc1.md") is False
