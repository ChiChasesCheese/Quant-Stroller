#!/usr/bin/env bash
# Compile changelog.d/*.md fragments into docs/changelog.md (qs-t2s2).
#
# Fragments are the per-PR changelog entries (changelog.d/<ticket-or-#PR>.md, see
# changelog.d/_template.md) — structurally conflict-free because each PR writes its own new
# file instead of editing docs/changelog.md's top anchor. This script is the aggregation step:
# run it manually, around a release / doc-knowledge round, to fold whatever fragments have
# accumulated into docs/changelog.md (newest-first) and delete the fragments it compiled.
#
# Usage:  scripts/changelog_compile.sh [--check|--dry-run]
#           (bare)      compile + delete fragments, leaves the result staged in the worktree
#           --check     exit 1 if any fragment is pending (no writes) — CI/pre-push friendly
#           --dry-run   print the compiled changelog; touch nothing
#
# It stages nothing and pushes nothing — commit through the normal PR flow (docs-only,
# rebase-merge per CLAUDE.md's "Doc-knowledge rounds").
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"

uv run python -m scripts.changelog_compile "$@"
