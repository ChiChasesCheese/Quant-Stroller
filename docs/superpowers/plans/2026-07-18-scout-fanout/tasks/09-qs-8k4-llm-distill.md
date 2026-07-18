# Task 09 — `qs-8k4` Scout LLM distill loop

## Bead

`qs-8k4`

## Seams

1. Scheduler design doc (cron/agent roles, idempotency, quotas)
2. Thin glue: auto tier1/2 → `post_insight` curated path (if already partially present)

## Steps

1. Write design into existing scout docs or short plan note under this folder.
2. Implement only minimal glue with hermetic tests; no unbounded LLM spend in CI.

## Acceptance

- [x] Design written
- [x] Glue + tests OR explicit defer with bead note
- [x] `TODO.md` row 09 → `[x]`
