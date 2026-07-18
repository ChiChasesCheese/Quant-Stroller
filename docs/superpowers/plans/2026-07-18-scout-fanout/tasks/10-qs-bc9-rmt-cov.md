# Task 10 — `qs-bc9` RMT / Marchenko-Pastur cov denoising

## Bead

`qs-bc9` — origin:scout eng (risk, not alpha)

## Seams

1. Covariance cleaner function at `factor_model` / optimize seam
2. Before/after risk metrics on synthetic factor returns

## Steps

1. TDD: spiked covariance → eigenvalues cleaned inside MP bulk.
2. Wire optional flag; default behavior unchanged.

## Acceptance

- [x] Hermetic eigenvalue tests
- [x] No claim of alpha edge
- [x] `TODO.md` row 10 → `[x]`
