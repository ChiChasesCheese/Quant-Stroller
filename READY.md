# NO_CI ACTIVE (supervisor 2026-07-20)

GitHub Actions quota exhausted. **Do not push. Do not open/update PRs. Do not re-run workflows.**

Local PR-ready deliverable only. Paste body below when Actions quota recovers.

## Status: `local_ready`

Hermetic acceptance complete on this Mac. Full fornax cron e2e is a **deploy gap** (no `~/workspace/zc/data_lake` / jqdata / `fornax` CLI here).

## Title
feat(experiment): qlib vault→gate_vault_factor unattended loop (qs-1yp.22)

## Body
## Summary
- Add `quant.experiment.qlib_gate_loop`: vault mine survivors → `gate_vault_factor` (`n_trials` from mine `n_candidates`) → ledger; dry-run plans only; no skip-gates escape hatch
- Cron entry `scripts/qlib_gate_loop.py` with hermetic `--synthetic` path (works without fornax)
- Synthetic recipe stub `qlib_lab/configs/synthetic_gate_hermetic.yaml` + README/changelog
- Distinct from jungle autoloop (`qs-1yp.4`), zoo `run_queue` (`qs-1xb`), RD-Agent (`qs-g6c`)

## Test plan
- [x] `uv run pytest tests/vault/test_qlib_gate_loop.py tests/vault/test_vault_gate.py -q` → **14 passed**
- [x] `ruff check` + `ruff format --check` + `mypy src/quant/experiment/qlib_gate_loop.py` → clean
- [x] Hermetic dry-run (no ledger write):
  ```
  uv run python scripts/qlib_gate_loop.py --synthetic --dry-run \
    --vault-root /tmp/qlib_vault_qs1yp22 --ledger-root /tmp/qlib_ledger_qs1yp22
  → [DRY-RUN] planned=3 skipped=0 results=0; n_trials=3 each; ledger dir absent
  ```
- [x] Hermetic wet smoke (real gates, synthetic panel):
  ```
  uv run python scripts/qlib_gate_loop.py --synthetic \
    --vault-root /tmp/qlib_vault_qs1yp22w --ledger-root /tmp/qlib_ledger_qs1yp22w --n-candidates 2
  → [GATE] planned=2 results=2; both REJECT; n_trials=2 (honest mine meta)
  ```
- [ ] Full fornax e2e (`qlab pipeline` → CN panel gate): **blocked** — deploy on fornax after merge

## Fornax blocker (cron deploy gap)
This Mac has no `~/workspace/zc/data_lake` and no `fornax` CLI. Local acceptance = hermetic dry-run + wet synthetic gate above.

Full unattended chain needs fornax host after merge:
1. `scripts/fornax-qlab 'qlab pipeline --recipe configs/cn_hs300zz500_ohlcv.yaml'`
2. `scripts/fornax 'python scripts/qlib_gate_loop.py --close-from cn --market cn.stock --long-only --vault-root ~/workspace/zc/quant/artifacts --ledger-root ~/workspace/zc/a26_ledger'`

Ticket: qs-1yp.22 · branch `agent/qs-1yp.22-qlib-gate-loop` · worktree `.claude/worktrees/qs-1yp.22`
