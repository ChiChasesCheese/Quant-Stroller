<!--
changelog.d/ is a towncrier-style fragment directory (qs-t2s2): any PR that changes
`src/quant/**/*.py` must add **one new file** here (not edit docs/changelog.md itself), named
`changelog.d/<ticket-or-#PR>.md` (e.g. `qs-t2s2.md` or `571.md`). Each PR writes its own new file,
so parallel PRs structurally cannot conflict and a rebase never touches the same line.

Files starting with `_` (such as this one) are reserved names: both the docsgov changelog hard gate
and `scripts/changelog_compile.py` skip them, so they are neither mistaken for fragments nor
aggregated into docs/changelog.md.

Copy this template, drop the `_` prefix, and write the body in the format below (the same format
as the existing entries in docs/changelog.md; aggregation concatenates them verbatim, with no
second rewrite):

## YYYY-MM-DD · One-line title (ticket, #PR)

- **Added/Changed/Fixed**: what changed, why it matters, where to read the details (can link a
  deep page / ledger / `research/backlog`). At least one bullet, and it must carry a PR link
  (`#NNN`); the docsgov changelog-malformed criterion requires both.

When aggregation happens: fragments are **not** folded into docs/changelog.md automatically; at
release time someone runs `scripts/changelog_compile.sh` (or
`uv run python -m scripts.changelog_compile`) by hand. Entries are inserted in descending date order
after the `---` in docs/changelog.md and before the first existing `## `, and once aggregated the
fragment files are **deleted** (so fragments do not pile up forever or get aggregated twice). This
step produces a docs-only PR that follows the "Doc-knowledge rounds" rebase-merge flow in
`CLAUDE.md`; it needs no new dependency in the main env and no CI auto-commit.
-->
