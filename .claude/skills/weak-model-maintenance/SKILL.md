---
name: weak-model-maintenance
description: >-
  Runs scoped maintenance tasks safe for Cursor Auto/Composer when Claude
  quota is exhausted — lint cleanup, mirror tests, coverage gaps, docs hygiene.
  Use when the user says weak model, Auto/Composer maintenance, quota exhausted,
  or asks for agent-friendly cleanup without design work.
---

# weak-model-maintenance

Use when the session model is Auto / Composer / other non-frontier models.
Optimize for **small diffs + machine acceptance**, not architecture.

## Allowed task classes

| Class | How |
| --- | --- |
| Mirror / add tests | skill `mirror-adapter-test` |
| Coverage holes | skill `coverage-gap` |
| Lint/format/types on touched paths | `ruff check` / `ruff format` / `mypy` on scoped paths |
| Doc link / typo / nav hygiene | keep docs-only; `mkdocs` only if docs round |
| Dead import / obvious unused | prove with ruff |

## Forbidden without escalate

- New strategy / factor / gate semantics
- `run_experiment` / ledger / promote / family naming
- Data contract changes (raw/bars/panel, fornax paths)
- New dependencies, beads ticket design, multi-module refactors
- Editing `CLAUDE.md` / `CONTEXT.md` terminology

## Protocol

1. Restate **files allowed** and **files forbidden** (default forbid: `research/ledger/**`, strategy alpha logic unless tests-only).
2. Write the acceptance commands up front.
3. Do one class of work per session.
4. End with a **handoff** block (use personal `handoff` skill if available):

```markdown
## Goal
## Files touched
## Acceptance (paste command output summary)
## Escalate / leftover
```

## Default accept commands

```bash
uv run pytest <paths> -q
uv run ruff check <paths>
uv run ruff format --check <paths>
# if src touched:
uv run mypy src/quant/<module>
```
