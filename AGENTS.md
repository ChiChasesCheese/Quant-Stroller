# AGENTS.md

Cross-tool agent instructions for this repo (the [AGENTS.md](https://agents.md/) convention).
**The canonical, complete instructions live in [`CLAUDE.md`](CLAUDE.md).**

## Bootstrap

Tools that load only `AGENTS.md` must read `CLAUDE.md` before changing this repository.
Do not define independent policy here: Cursor loads both files automatically, while Claude Code
loads `CLAUDE.md`, so duplicated rules would waste context and eventually drift.

Terminology (stack vs layer, family naming) is canonical in `CONTEXT.md`.
Agent operating manual: `docs/for-agents.md`. Architecture: `CLAUDE.md`.

Cursor-scoped rules (do not duplicate CLAUDE): `.cursor/rules/*.mdc`.

## Model routing (Cursor Auto/Composer vs Claude Code)

When Claude / frontier quota is exhausted, keep shipping **maintenance** on Cursor **Auto** or
**Composer**. Escalate design and research gates to Claude Code when quota returns.

| Prefer Auto / Composer (weak) | Prefer Claude Code / frontier |
| --- | --- |
| Mirror tests, coverage gaps | New alpha / overlay / book logic |
| ruff / mypy cleanup on scoped paths | `run_experiment` / ledger / promote |
| Docs typos, link hygiene | Data contract (raw/bars/panel) changes |
| Dead code flagged by ruff | Architecture / deep-module refactors |
| Agent-friendly tidy (names, small splits) | beads PRD / ticket design |

**Session protocol for weak models:** load skill `weak-model-maintenance`, state allowed/forbidden
files up front, one task class per chat, finish with a handoff block (`handoff` skill).

## Project skills

| Skill | When |
| --- | --- |
| `weak-model-maintenance` | Quota-low maintenance; Auto/Composer sessions |
| `mirror-adapter-test` | New tests by copying an existing `tests/` peer |
| `coverage-gap` | Focused pytest-cov holes (not 100% repo-wide) |
| `resolve-ticket` | Full beads ticket → PR pipeline (strong model) |

Personal skills already expected on this machine (mattpocock + helpers): `tdd`,
`improve-codebase-architecture`, `handoff`, `codebase-design`, plus `pytest-coverage` and
`code-review-and-quality`. Inside this repo, **`coverage-gap` overrides** the global
`pytest-coverage` "chase 100%" goal.

## Acceptance defaults

```bash
uv run pytest tests/<module> -q          # prefer scoped package dirs — see tests/README.md
uv run pytest <paths> -q
uv run ruff check <paths>
uv run ruff format --check <paths>
uv run mypy src   # if src changed
```

Old path `tests/test_foo.py` → look up in `tests/LAYOUT.tsv` or `find tests -name test_foo.py`.
