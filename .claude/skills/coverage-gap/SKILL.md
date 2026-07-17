---
name: coverage-gap
description: >-
  Finds focused pytest-cov missing lines in a quant module and adds hermetic
  tests for the highest-value gaps. Use when increasing test coverage, closing
  coverage holes, or when the user mentions cov, uncovered lines, or
  pytest-cov — not for chasing 100% repo-wide coverage.
---

# coverage-gap

This repo has 1500+ tests. **Do not chase 100% coverage.** Close small, meaningful
gaps in one module at a time. Prefer `mirror-adapter-test` patterns.

## Steps

1. Agree a **narrow target** (one package or file), e.g. `quant.data.quality` or `src/quant/cli.py`.
2. Run coverage for that target only:

```bash
uv run pytest tests/ -q \
  --cov=<dotted.module.or_omit_for_path> \
  --cov-report=term-missing:skip-covered \
  -k "<optional keyword>"
```

Or path-scoped:

```bash
uv run pytest tests/<pkg>/test_foo.py -q --cov=quant.foo --cov-report=term-missing:skip-covered
```

(`pytest-cov` is already in the `[dev]` extra.)

3. From `Missing` lines, pick **≤5** branches that are real behavior
   (error paths, market rejection, empty input) — skip dead debug prints / trivial `__repr__`.
4. For each gap, add a hermetic test via **mirror-adapter-test** (read nearest test first).
5. Re-run the same cov command; show before/after missing lines.
6. Stop when the agreed gaps are closed or the next gap needs product design — escalate.

## Anti-goals

- No repo-wide `--cov` to 100%.
- No deleting code solely to raise %.
- No network, no live EODHD, no changing gate thresholds.
- Do not confuse with the global `pytest-coverage` skill's "cover every line" goal — **this skill wins inside this repo**.

## Done when

```bash
uv run pytest tests/<touched>.py -q   # green
# + term-missing no longer lists the agreed lines
```
