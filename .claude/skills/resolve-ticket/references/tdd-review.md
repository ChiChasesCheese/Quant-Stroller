# TDD implementation + review: detailed guide

## Vertical-slice TDD (operationalizing the CLAUDE.md discipline)

The loop body, one turn per behavior:

1. **Write one failing test, run it, and watch it go red.** The reason for the red must be
   "behavior not implemented", not an import error.
2. **Implement minimally to make it green.** Write only the code that makes this test pass; do not
   pre-spend the next behavior.
3. **Run the in-module filter** (the `pytest -k` in the table of `research/backlog/README.md`,
   seconds-fast feedback).
4. Next behavior, back to 1.

Hard rules:
- **Do not write all the tests first and implement afterwards** (the original discipline; a batch
  of red tests invites a one-shot implementation and loses step-by-step verification).
- A test name is the spec: granularity like
  `test_uncorrelated_pods_with_vol_1_vs_2_get_inverse_vol_weights`; build synthetic data to be
  unambiguous (cross-check against a known mathematical result).
- Zero network and zero real APIs: patch yfinance/ccxt with `unittest.mock`; construct Alpaca
  without touching the network (`tests/` is full of precedent; for a new adapter, copy a
  same-kind test file).
- Factor/signal code must have a **look-ahead counterexample test** (truncation invariance:
  truncate future data and the historical signals do not change).
- `settings()` is lru_cached: after `monkeypatch.setenv` in a test, you must call
  `settings.cache_clear()`.

## Full pre-commit gate (run in order; all green before review)

```bash
uv run pytest                 # full run ~3min; module boundaries organize the backlog, they are not test-isolation boundaries
uv run ruff check .
uv run ruff format .          # ruff is the formatter; auto-reflow of long argument lists is deliberate, do not revert it
uv run mypy src               # strict; all public functions need annotations
```

## Review: fresh context, the implementer does not grade itself

Industry consensus (SWE-agent/Copilot reviewer separation, Anthropic's multi-agent patterns): the
context that wrote the code is full of "why I wrote it this way" self-defense, so self-review
finds little. In practice:

1. **Prefer `/code-review`** (effort >= medium; findings are reported only after adversarial
   verification).
2. Or fan out an independent reviewer agent (worktree-isolated); the prompt gives only the diff +
   the ticket's acceptance criteria, not the implementation process, so it reads cold for "does
   this diff meet the acceptance criteria + what bugs does it have".
3. Review along two axes, and **constrain the reviewer to report only findings that affect
   correctness/acceptance criteria** (a reviewer prompted to "always find a gap" always finds
   one, and chasing each leads to defensive code and over-abstraction, a well-known industry
   anti-pattern):
   - **Correctness axis**: bugs, edge cases, look-ahead, numerical stability;
   - **Diff-vs-design axis**: is every acceptance criterion implemented, is there any change
     outside the ticket's "non-goals"/file domain (scope creep is caught here), and does the test
     test the acceptance criterion itself (reward hacking is caught here).
4. Handle each finding: fix / argue for no change (write it in the PR); after fixing, rerun the
   full gate. **If the same finding fails after 2 fixes, stop and restart the analysis in a fresh
   context**; do not grind in a polluted context.
5. Strategy/numerical code gets an extra round of **domain review self-check**: multiple testing
   (is n_trials honest), survivorship bias (is the universe PIT), costs (the three cost_profile
   tiers), market structure (was market= passed).

## When to fan out multiple agents

By default a single ticket is done sequentially by one agent (orchestration overhead > benefit).
Fan out only when:
- the design stage of an L ticket: 2-3 independent proposals + a judge (judge-panel pattern);
- the review stage: a fresh-context reviewer, as above;
- **the precondition is always disjoint file domains** (original CLAUDE.md text), one isolated
  worktree per agent.
