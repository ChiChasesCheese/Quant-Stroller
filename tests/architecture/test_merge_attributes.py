"""Spec for the `.gitattributes` merge policy — which files may auto-resolve, and which must not.

The problem this policy solves is measured, not hypothetical: across the last 80 commits on
main, ``docs/changelog.md`` was touched by 53 of them and ``docs/research-log.md`` by 17. Both
are append-at-top logs, so every pair of concurrent PRs collides on the same hunk. With N PRs in
flight, landing one dirties the other N-1, each of which then needs a rebase and a full CI run --
so the pipeline costs O(N^2) CI for O(N) work. On a four-runner self-hosted pool that is the
binding constraint on how much parallel work the repo can absorb.

``merge=union`` is git's built-in answer: on a conflicting hunk, keep BOTH sides. For an
append-only log that is not a heuristic, it is the correct merge -- two independent entries were
both genuinely added.

**And it is exactly wrong for everything else.** Union keeps both sides verbatim, so:

* a structured file (JSON / YAML / TOML) gets both versions of a hunk concatenated and stops
  being parseable -- ``config/docsgov.json`` unioned is not JSON, and the failure surfaces far
  from the merge that caused it;
* a keyed record file (``tickets.jsonl``) gets the same id on two lines, which no reader will
  flag -- it just silently reports a ticket twice, possibly at two different statuses;
* a curated document (``CONTEXT.md``) gets a duplicated glossary entry, and glossary
  contradictions are precisely what a human is supposed to adjudicate.

So the invariant worth pinning is **not** "changelog is unioned" (a one-line fact) but "union is
confined to append-only prose" -- the failure mode is someone later widening the pattern to
``*.json`` or ``*.yml`` to stop a conflict, and getting invalid config that no test blames on
them. That is what this suite guards.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[2]
_ATTRS = _REPO / ".gitattributes"

#: Append-only logs: new material always goes on at one end, existing lines are not rewritten.
#: Keeping both sides of a conflict is the semantically correct merge for these.
APPEND_ONLY = ("docs/changelog.md", "docs/research-log.md")

#: Files that must NEVER be unioned, with the reason each one breaks. Union concatenates both
#: sides verbatim, which for these produces silently-wrong content rather than a conflict a
#: human would have looked at.
NEVER_UNION = {
    "config/docsgov.json": "union of two JSON hunks is not valid JSON",
    "mkdocs.yml": "union of two YAML hunks is not valid YAML",
    "pyproject.toml": "union of two TOML hunks is not valid TOML",
    "research/backlog/tickets.jsonl": "same ticket id on two lines; no reader flags a duplicate",
    "CONTEXT.md": "a duplicated glossary entry is exactly what a human should adjudicate",
}


def _attr_for(path: str, attr: str = "merge") -> str:
    """What git itself resolves the attribute to -- not what the file appears to say.

    Asking git rather than parsing ``.gitattributes`` matters because pattern precedence (last
    match wins, directory scoping, negation) is subtle enough that a hand-rolled parser would
    agree with the file and disagree with git, which is the only opinion that affects a merge."""
    out = subprocess.run(
        ["git", "check-attr", attr, "--", path],
        cwd=_REPO,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    return out.rsplit(": ", 1)[-1] if out else "unspecified"


def test_gitattributes_exists() -> None:
    assert _ATTRS.exists(), (
        "the merge policy has to live in .gitattributes for git to apply it; documenting it "
        "in prose only means every merge still stops on a conflict"
    )


@pytest.mark.parametrize("path", APPEND_ONLY)
def test_append_only_logs_auto_resolve_by_keeping_both_sides(path: str) -> None:
    assert _attr_for(path) == "union", (
        f"{path} is an append-at-top log edited by nearly every PR; without merge=union each "
        f"landed PR dirties every other one and costs the pipeline a full CI rerun"
    )


@pytest.mark.parametrize(("path", "why"), sorted(NEVER_UNION.items()))
def test_structured_and_curated_files_are_never_unioned(path: str, why: str) -> None:
    """The guard that matters. Widening the union pattern to silence a conflict is the tempting
    wrong move, and its damage shows up somewhere else entirely."""
    assert _attr_for(path) != "union", f"{path} must not be unioned: {why}"


def test_union_actually_keeps_both_entries_on_a_real_conflicting_merge() -> None:
    """Prove the policy with git, not with a reading of the docs.

    Two branches each prepend a different entry to the changelog -- the exact shape of every
    conflict this repo has been hitting. Under union the merge must succeed with BOTH entries
    present. Asserting only that the attribute is set would pass even if the driver were
    misconfigured or unsupported by the local git."""

    def run(*args: str, cwd: Path) -> str:
        return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=True).stdout

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        run("git", "init", "-q", "-b", "main", ".", cwd=d)
        run("git", "config", "user.email", "t@t", cwd=d)
        run("git", "config", "user.name", "t", cwd=d)
        (d / ".gitattributes").write_text("log.md merge=union\n", encoding="utf-8")
        (d / "log.md").write_text("# Log\n\n## old entry\n", encoding="utf-8")
        run("git", "add", "-A", cwd=d)
        run("git", "commit", "-qm", "base", cwd=d)

        (d / "log.md").write_text("# Log\n\n## entry A\n\n## old entry\n", encoding="utf-8")
        run("git", "commit", "-qam", "A", cwd=d)

        run("git", "checkout", "-q", "-b", "side", "HEAD~1", cwd=d)
        (d / "log.md").write_text("# Log\n\n## entry B\n\n## old entry\n", encoding="utf-8")
        run("git", "commit", "-qam", "B", cwd=d)

        run("git", "checkout", "-q", "main", cwd=d)
        run("git", "merge", "--no-edit", "-q", "side", cwd=d)  # must not conflict

        merged = (d / "log.md").read_text(encoding="utf-8")
        assert "## entry A" in merged and "## entry B" in merged
        assert "<<<<<<<" not in merged


def test_a_structured_file_would_actually_break_under_union() -> None:
    """The never-union list is a claim about consequences, so demonstrate one.

    The demonstration has to be the RIGHT case, and the obvious one is not it: when two branches
    each prepend a syntactically complete ``"key": value,`` line, union concatenates two whole
    lines and the result happens to still parse. That near-miss is the reason the rule is worth
    a test rather than an assertion -- the danger is intermittent, so a reviewer who tries the
    easy case once concludes union is fine for JSON.

    The case that does break is appending at the END of an object, because that requires editing
    the previous line to add a comma. Union then keeps both edited versions, and the file gains
    a key with no separator after it."""
    import json

    def run(*args: str, cwd: Path) -> str:
        return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=True).stdout

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        run("git", "init", "-q", "-b", "main", ".", cwd=d)
        run("git", "config", "user.email", "t@t", cwd=d)
        run("git", "config", "user.name", "t", cwd=d)
        (d / ".gitattributes").write_text("cfg.json merge=union\n", encoding="utf-8")
        (d / "cfg.json").write_text('{\n  "base": 1\n}\n', encoding="utf-8")
        run("git", "add", "-A", cwd=d)
        run("git", "commit", "-qm", "base", cwd=d)

        (d / "cfg.json").write_text('{\n  "base": 1,\n  "a": 1\n}\n', encoding="utf-8")
        run("git", "commit", "-qam", "A", cwd=d)
        run("git", "checkout", "-q", "-b", "side", "HEAD~1", cwd=d)
        (d / "cfg.json").write_text('{\n  "base": 1,\n  "b": 2\n}\n', encoding="utf-8")
        run("git", "commit", "-qam", "B", cwd=d)
        run("git", "checkout", "-q", "main", cwd=d)
        run("git", "merge", "--no-edit", "-q", "side", cwd=d)  # union: merges "cleanly"

        merged = (d / "cfg.json").read_text(encoding="utf-8")
        assert "<<<<<<<" not in merged, "union suppressed the conflict, as advertised"
        with pytest.raises(json.JSONDecodeError):
            json.loads(merged)  # ... and produced a file that is no longer JSON
