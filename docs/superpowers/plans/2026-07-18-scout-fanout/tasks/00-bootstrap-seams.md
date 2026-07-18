# Task 00 — Bootstrap: seams & fan-out discipline

## Goal

锁定后续任务共用的 TDD 缝与 agent 纪律，避免平行 API / 文件域冲突。

## Seams (confirmed for this feature)

| Seam | Public API | Assert |
|------|------------|--------|
| Strategy / Portfolio | `Strategy.signals` / `PortfolioStrategy.target_weights` | 因果、权重约束 |
| Factor | `Factor.compute` → one column | PIT / no lookahead |
| Experiment | `run_experiment` / `promote` / `gate_book` / `book_e2e_check` | 四闸 + ledger |
| Scout | `quant.scout` sources / insights / triage | hermetic fetchers |

## Steps

1. Read `CONTEXT.md`, `docs/for-agents.md`, `.cursor/skills/resolve-ticket/references/tdd-review.md`.
2. `git fetch` + `bd ready --json`；确认 `qs-i2c`/`qs-wkf`/… 未双重认领。
3. 一票一 worktree（`agent -w` 或 `git worktree`）；文件域不相交。
4. Mark this task `[x]` in `TODO.md`.

## Acceptance

- [ ] 缝表与主 Todo 一致
- [ ] 无新平行 API 提案写入实现任务

## Done protocol

Update `TODO.md` row 00 → `[x]`.
