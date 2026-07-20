# NO_CI ACTIVE (supervisor 2026-07-20)

GitHub Actions quota exhausted. **Do not push. Do not open/update PRs. Do not re-run workflows.**

Local PR-ready deliverable only. Paste body below when Actions quota recovers.

## Title
feat(execution): Almgren-Chriss schedule → LiveEngine multi-tick children (qs-1yp.20)

## Body
## Summary
- Wire orphan `optimal_execution_trajectory` into `LiveEngine` via optional `AcBatchConfig`
- Large `|delta|` notional → AC schedule → one child order per tick; remaining slices drain on subsequent ticks
- Slice sum pinned to parent delta; `risk_aversion=0` → TWAP equal children; paper e2e hermetic
- Distinct from qs-lop (TCA three-price → cost_profiles) and qs-tnc (G-P matrix)

## Test plan
- [x] `uv run python -m pytest tests/execution/test_ac_live_batch.py tests/execution/test_live_engine.py tests/execution/test_optimal_execution.py tests/integration/test_public_api.py::test_execution_public_api -q` (28 passed)
- [x] `uv run ruff check` + `ruff format --check` on touched paths
- [x] `uv run mypy src/quant/execution`

Ticket: qs-1yp.20 (Wave2.7 / live-honesty). **Left open** pending supervisor CI/PR when quota recovers.


Made with [Cursor](https://cursor.com)
