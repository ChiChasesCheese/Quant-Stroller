# Design: Cloud Review Loop (`quant.review`)

**Date:** 2026-07-16  
**Status:** implementing  
**Ticket:** ad-hoc (Cloud Agent session — close the `subscribe_pr_activity` gap)

## Problem

Cursor Bugbot / Cloud Reviewer already posts findings on GitHub PRs, but coding
agents (local Claude Code, Cursor Cloud Agent, fornax sessions) have **no
ingress**. The resolve-ticket skill names `subscribe_pr_activity` as the closing
loop; nothing implements it. Review → fix remains a manual `gh pr view` habit.

## Goals

1. **Ingress**: pull PR review activity (Bugbot + human + CI) into a structured,
   agent-readable inbox — zero network in tests (injectable fetcher).
2. **Neutral rubric**: a local structural gate for new modules (design doc,
   tests, docs links, changelog/website sync, low coupling / high cohesion)
   that runs without GitHub.
3. **Action plan**: findings → prioritized, dispositioned actions the implementer
   agent can execute (fix / docs / changelog / argue / skip).
4. **Cross-platform coord**: JSONL inbox + optional beads tickets with
   `--external-ref`, so Mac / cloud / fornax agents share the same open set.
5. **Bugbot alignment**: ship `.cursor/BUGBOT.md` so the Cloud Reviewer itself
   enforces this repo's strict standards.

## Non-goals

- Replacing Bugbot / calling Cursor Bugbot Enterprise API (optional later;
  GitHub comments are the portable source of truth).
- Auto-merge or auto-reply on every comment without agent judgment.
- Touching `.cf-deploy-trigger` (docs-site publish stays manual per CLAUDE.md).

## Seam & file domain

| Piece | Role |
|---|---|
| `quant.review` | New stdlib-only module (mirror `docsgov` discipline) |
| `Fetcher` protocol | `Callable[[str], dict\|list]` — production = `gh api` |
| `Runner` protocol | Reuse scout-style injectable `bd` runner |
| `.cursor/BUGBOT.md` | Project rules for Bugbot |
| Skill `consume-review` | Agent playbook: sync → plan → fix → re-sync |
| resolve-ticket Step 8 | Replace placeholder with `quant review-sync` |

## Data model

```
ReviewEvent  →  ReviewFinding  →  ActionItem[] (ActionPlan)
                     ↓
              inbox JSONL  /  bd ticket (optional)
```

- `source`: `bugbot` | `human` | `ci` | `rubric`
- `severity`: `blocker` | `major` | `minor` | `nit`
- `category`: `correctness` | `security` | `design` | `docs` | `changelog` |
  `test` | `coupling` | `other`
- Idempotency key: `sha1(source|path|line|normalized_body)[:12]`

## Rubric (new modules — low coupling, high cohesion)

When a PR adds `src/quant/<pkg>/` (new package):

| Check | Fail if |
|---|---|
| design | no `docs/superpowers/specs/*-<pkg>-*.md` matching the package |
| tests | no `tests/test_<pkg>*.py` |
| docs page | package not mentioned in `docs/` (guide/reference/concepts) |
| changelog | `src/quant/**` changed but `docs/changelog.md` not in the same diff |
| coupling | package top-level imports other `quant.*` outside itself (stdlib-only preferred; internal `quant.<pkg>.*` OK) |
| website | changelog gate covers web console 更新日志 (reads `docs/changelog.md`) |

## CLI

```bash
uv run python -m quant.review sync --pr 42 --json   # fetch → inbox + plan
uv run python -m quant.review inbox --pr 42 --json  # read persisted inbox
uv run python -m quant.review plan --pr 42 --json   # recompute plan from inbox
uv run python -m quant.review rubric --changed <list> --json
uv run quant review-sync --pr 42 --json             # click shim
```

## Industry alignment (Cursor Bugbot 2026)

- GitHub App posts check `Cursor Bugbot` + inline comments; trigger via
  `cursor review` / `bugbot run`.
- Project rules live in `.cursor/BUGBOT.md` (root + path-scoped).
- Autofix spawns a Cloud Agent; our loop lets **any** coding agent (not only
  Bugbot Autofix) consume the same findings via GitHub + inbox.
- Best practice: treat PR as a dialogue surface; CI + review comments must
  flow back into the agent (OpenHands / Copilot / this survey).

## Acceptance

1. Tests green: ingest / normalize / plan / inbox / rubric / coupling / CLI.
2. `quant.review` stdlib-only + no coupling to rest of `quant.*` (machine test).
3. Docs page + mkdocs nav + changelog + docsgov inventory/impact.
4. resolve-ticket references the real command, not the placeholder.
