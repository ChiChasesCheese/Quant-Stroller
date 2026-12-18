---
name: consume-review
description: Pull Cloud Reviewer (Bugbot) / human / CI reviews -> structured inbox -> fix item by item per the ActionPlan. Shared across Cursor Cloud / Claude Code / fornax. Usage /consume-review [--pr N]
---

# consume-review: the review feedback loop

Fills the placeholder `subscribe_pr_activity` that used to sit in resolve-ticket Step 8.
The source of truth is the comments/checks on the GitHub PR (including Cursor Bugbot); this
repo's `quant.review` turns them into an inbox + ActionPlan readable by any coding agent.

## Hard merge discipline (robustness)

**Bugbot is advisory, not a merge gate.**

| Merge allowed | Merge not allowed |
|---|---|
| This repo's GitHub Actions CI all green (`lint · type · test` / docs / ...) | This repo's CI red |
| Bugbot check absent / `neutral` / usage-limit / did not run | n/a (these **never** block a merge) |

```bash
uv run python -m quant.review merge-gate --pr <N> --json   # exit 0 => OK to squash-merge
```

Quota exhausted, on-demand off, Bugbot paused -> discard all of it as noise; **other agents merge
as usual**. `review-sync` exits 0 by default (a successful sync is enough); only an explicit
`--strict` sets exit 1 because of open findings.

## When to use

- A draft/ready PR is open and Bugbot or a human left **actionable** comments
- This repo's CI is red and needs feeding back
- Cross-platform handoff: another agent must continue fixing the review

## Steps

1. **Sync** (does not block merging)

```bash
uv run python -m quant.review sync --pr <N> --json
```

2. **Merge gate** (looks only at this repo's CI)

```bash
uv run python -m quant.review merge-gate --pr <N> --json
```

`merge_allowed: true` -> squash-merge per the CLAUDE.md discipline; **do not wait for Bugbot**.

3. **When there are real findings, clear the inbox where possible** (best-effort, does not block merging)

```bash
uv run python -m quant.review plan --pr <N> --json
```

| disposition | Action |
|---|---|
| `fix` | change code + add/fix tests (TDD) |
| `docs` | add docs pages, mkdocs nav, backtick links |
| `changelog` | update `docs/changelog.md` |
| `argue` | rebut only with evidence |
| `skip` | nit / outdated / Bugbot infra |

4. **Optional: file tickets across platforms** -- `quant.review.coord.file_findings`

## Anti-patterns

- Getting stuck and not merging because of a Bugbot usage-limit / NEUTRAL check
- Making Bugbot a branch-protection required check
- Looking only at Bugbot Autofix while the local agent does not read human comments
- Treating open findings from `review-sync` as a red CI (by default they are not)
