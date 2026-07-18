# Task 07 — `qs-54e` Fill-timing sensitivity（honest gate）

## Bead

`qs-54e`

## Seams

1. Report helper: next-open vs MOC (or close-fill) equity curves side-by-side
2. WARN in experiment summary — **do not** change default fill semantics

## Steps

1. TDD synthetic path with known fill gap.
2. Hook optional WARN into `run_experiment` summary dict only.

## Acceptance

- [x] Tests for report helper
- [x] Default engine fill unchanged
- [x] `TODO.md` row 07 → `[x]`
