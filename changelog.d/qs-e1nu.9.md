## 2026-08-30 · Unified ledger root: CLI and web no longer give different answers about the same ledger (qs-e1nu.9, #712)

- **Fix**: the default of `--ledger` in `quant scoreboard` changes from the literal
  `"research/ledger"` to the `readable_ledger()` seam (canonical `$QUANT_LEDGER` -> git snapshot ->
  pre-migration in-repo legacy directory). ADR-0009 moved the verdict ledger out of the worktree, so
  that literal **points at a nonexistent directory** in a clean checkout: on the same machine
  `quant scoreboard` reports "No experiments" while `GET /api/reports/scoreboard`, which already
  went through the seam, reports the real family count. **Two surfaces, one fact, two answers.**
  `show_default=True` would also print that dead path into `--help`; it now describes the seam.
  **Behaviour with an explicit `--ledger <dir>` is unchanged word for word.**
- **Fix**: the same hardcoding in `_LEDGER_ROOT` of `web/routers/research_os.py` (the only one of the
  three web routes that had been missed: `scoreboard.py` / `factor_catalog.py` were already on the
  seam). The consequence was that the promote funnel counted zero on any machine whose ledger had
  moved away, while the scoreboard next to it counted real rows.
- **Probe**: `tests/probes/test_qs_e1nu_9.py` builds a canonical ledger with three families in a tmp
  directory, points `$QUANT_LEDGER` at it, and asserts that CLI and web **report the same family
  count**. Red before the fix (web=3 / CLI=0), green after. It pins the fact a user can see, not
  "the default equals some string", which would pin the implementation and go falsely green after
  any rewording. No network, no `~/` dependency.
- **Not done (deliberately)**: the `ResearchOsProjection` suggested on the ticket (taking path
  details the way `DeskProjection` does) is a separate refactor unrelated to the divergence this
  ticket fixes; the stub-patching style of `tests/web/test_research_os_api.py` is untouched and
  still all green (87 passed), showing that the shape of this seam itself did not change.
