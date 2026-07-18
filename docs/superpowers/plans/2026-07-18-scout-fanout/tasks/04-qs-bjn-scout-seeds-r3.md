# Task 04 — `qs-bjn` Scout seeds r3+（pipeline）

## Bead

`qs-bjn` — arXiv/SSRN → `alpha_seeds_*.json`

## Seams

1. Scout harvest → seed schema (mirror `alpha_seeds_r2`)
2. `seeds_battery` idempotent gate

## Steps

1. One harvest round into agreed schema path (gitignored/raw as existing convention).
2. Hermetic parser/tests for schema validation (no live network in pytest).
3. Do not conflate with triage accept/reject.

## Acceptance

- [ ] Schema-compatible seed dump OR documented empty round
- [ ] Hermetic schema tests green
- [ ] `TODO.md` row 04 → `[x]`

## Fan-out note (2026-07-18)

**DEFER per bead — skipped in fan-out.** Bead notes: `P2 refine: DEFER — type:research scout seeds battery`.
常驻扫种无完成态；本 fan-out 不 claim/close。
