<!-- One ticket → one worktree → one PR. Keep the diff to what the ticket needs. -->

## Summary

<!-- What changed and why, in two or three sentences. Ticket: qs-xxxx -->

## Changes

-

## Tests

<!-- Evidence, not assertions: paste the summary line of each gate you ran. -->

- [ ] `uv run pytest <scoped paths> -q`
- [ ] `uv run ruff check . && uv run ruff format --check .`
- [ ] `uv run mypy src` (if `src/` changed)
- [ ] Probe added or flipped in `tests/probes/` (bug tickets, ADR-0012)
- [ ] `changelog.d/<ticket>.md` fragment (if `src/quant/**/*.py` changed)

## Notes

<!-- Scope you deliberately left out, follow-up tickets, anything a reviewer should not have to rediscover. -->
