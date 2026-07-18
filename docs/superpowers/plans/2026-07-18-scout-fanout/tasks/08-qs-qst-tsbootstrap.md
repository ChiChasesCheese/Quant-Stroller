# Task 08 — `qs-qst` tsbootstrap CI PoC

## Bead

`qs-qst` — origin:scout eng

## Seams

1. Pure function: returns series → bootstrap CI for Sharpe (or agreed metric)
2. Comparison note vs closed-form DSR — **not** a second kill gate

## Steps

1. Evaluate dependency / vendoring; prefer optional extra or pure numpy PoC.
2. Hermetic tests with seeded RNG.
3. Stop at report helper; do not weld into production gates unless clearly additive.

## Acceptance

- [x] PoC module + tests
- [x] Docstring: not a kill gate
- [x] `TODO.md` row 08 → `[x]`
