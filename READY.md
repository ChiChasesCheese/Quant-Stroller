# NO_CI ACTIVE (supervisor 2026-07-20)

GitHub Actions quota exhausted. **Do not push. Do not open/update PRs. Do not re-run workflows.**

Local PR-ready deliverable only. Paste body below when Actions quota recovers.

## Title
feat(web): desk read-only projection adapter (qs-9hj)

## Body
## Summary
- Add `quant.experiment.desk_projection`: `DeskProjection` Protocol + `FileDeskProjection` folds decay/routine JSONL + ledger into `DeskHealthSnapshot` / `DecayEvidence` / `ReportCard`.
- Thin `quant.web.routers.desk` — routes depend only on the narrow projection seam; no scattered `DEFAULT_DECAY_ALERT_PATH` / JSONL I/O in the presentation tier.
- Hermetic unit + API tests (inject `_projection` with tmp paths); CONTEXT / capabilities / changelog / decay-monitor design pointer.

Closes beads ticket `qs-9hj` (epic `qs-9i7`). Changelog `#0` → replace with real PR number on open.

## Test plan
- [x] `uv run pytest tests/experiment/test_desk_projection.py tests/web/test_desk_api.py -q` (11 passed)
- [x] `uv run ruff check` + `ruff format --check` on touched paths
- [x] `uv run mypy src` (358 files, clean)
- [ ] CI green on PR
- [ ] Replace changelog `(#0)` with real PR link

Beads: qs-9hj — leave open until PR merges; local_ready.


Made with [Cursor](https://cursor.com)


## Architecture notes (campaign re-review 2026-07-20)

Inventory-reviewed. Cross-cutting deepenings landed in Strong clusters (C1 core sinks, B1 OpenBB registry, Cost lifecycle, overlay_eval). This ticket: no additional code deepen this round unless listed in HTML report.

**Deepened this round?** inventory-only.
