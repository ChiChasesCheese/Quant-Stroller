# NO_CI ACTIVE (supervisor 2026-07-20)

GitHub Actions quota exhausted. **Do not push. Do not open/update PRs. Do not re-run workflows.**

Local PR-ready deliverable only. Paste body below when Actions quota recovers.
**Ticket qs-lop left OPEN** — supervisor merge + close.

## Title
feat(execution): TCA three-price fills backfill cost_profiles (qs-lop)

## Body
## Summary
- `FillTCA` + `aggregate_fills_to_profiles` / `write_cost_profiles`: every fill carries decision / arrival / fill; aggregate by `market x scenario` back into `cost_profiles.csv` (fee preserved; spread←median trading; impact←median delay).
- `LiveEngine.tick(..., scenario=)` stamps decision; `PaperBroker` stamps arrival; `TrackResult.fills` exposes the PaperTrack TCA trail.
- Docs: costs-and-prices §9 TCA loop + changelog (add real `#NNN` PR link when opening PR).

Closes nothing yet — beads **qs-lop** left open for supervisor.

## Test plan
- [x] `uv run pytest tests/execution/test_tca.py tests/execution/test_live_engine.py tests/papertrack/test_papertrack.py tests/broker/test_broker_paper.py tests/core/test_types.py tests/backtest/test_cost_model.py -q` → **68 passed**
- [x] `uv run ruff check` + `ruff format --check` on touched paths
- [x] `uv run mypy` on touched `src/quant/{execution,broker,core,papertrack}` modules
- [ ] CI green (deferred — NO_CI)
- [ ] Changelog PR link `#NNN` when PR opens (docsgov gate)

## Local commit
`agent/qs-lop-tca-loop` @ worktree `.claude/worktrees/qs-lop` (ahead of origin/main, not pushed).

Made with [Cursor](https://cursor.com)


## Architecture notes (campaign re-review 2026-07-20)

TCA module is deep (measurement loop). Deferred: bridge aggregate → ProfileCost CostModel adapter; avoid growing Order with TCA-only fields.

**Deepened this round?** notes-only (deferred implementation).

## Formal deployment review — 2026-07-20

- **Base:** rebased locally onto exact `a910507ba1dbe5b80cf0b7eb03c99970d6c576b5`; branch is unpublished and no force update is needed.
- **AC:** three-price fill capture, aggregation, profile writer, PaperTrack exposure, docs and tests are present.
- **Seam:** `FillTCA` is the measurement interface; `aggregate_fills_to_profiles` localizes cost-profile calibration.
- **Evidence:** regression reproduced negative `spread_bps` from favorable fills; final scoped run: 69 tests passed, ruff clean, 14 files format-clean, mypy clean, `git diff --check` clean.
- **Risk:** timing delay is still stored in the existing `impact_bps` bucket; this is a calibration approximation, not a causal impact estimator.
- **Rollback:** revert the local ticket/review commits; no artifact is written unless `write_cost_profiles` is explicitly called.
- **Gaps:** production sample-size/confidence policy, atomic artifact replacement and CI.
- **Verdict:** **READY_LOCAL_CONDITIONAL** — P1 fixed; publish as a new branch/PR and require review of the calibration approximation.
