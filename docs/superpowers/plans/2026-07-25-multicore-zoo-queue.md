# Multicore zoo + run_queue Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Land zoo multicore research entry on main (`qs-1xb`): `zoo_alphas` + `compute_library(n_jobs)` + Prefect `alpha_queue_flow`; expose jungle `--n-jobs`; later parallelize `run_batch` only after qs-scale.1.

**Architecture:** Reuse `run_queue(..., n_jobs=)` loky pattern in [`alpha_queue.py`](../../src/quant/experiment/alpha_queue.py). Prefect wraps the same function (observability only). Parallel ≡ serial on verdicts/Sharpe bits.

**Tech Stack:** joblib loky, Prefect optional extra, existing alpha library/zoo loaders.

## Global Constraints

- Work from branch that has zoo work OR port from `agent/qs-1xb-zoo-queue` onto main.
- Tickets: **qs-1xb**, **qs-scale.5**, **qs-scale.6** (blocked by qs-scale.1).
- Honest `n_trials`; no second harness.

---

### Task 1: Merge/port qs-1xb onto main

**Files (expected):**
- `src/quant/alpha/sources.py` — `zoo_alphas()`
- `src/quant/experiment/` or library — `compute_library(n_jobs=)`
- `src/quant/scheduler/flows/alpha_queue.py`
- `research/alpha_queue_run.py` — `--sources zoo --prefect --n-jobs`
- `tests/alpha/test_zoo_queue.py`, `tests/scheduler/test_alpha_queue_flow.py`

- [ ] **Step 1:** `git fetch`; rebase/port onto `origin/main`; resolve conflicts
- [ ] **Step 2:** Hermetic tests: parallel≡serial for fixed seed / content_id
- [ ] **Step 3:** `uv run pytest tests/alpha/test_zoo_queue.py tests/scheduler/test_alpha_queue_flow.py -q`
- [ ] **Step 4:** Open PR; fornax wall-clock note in ticket (n_jobs=N ≈ /N when CPU-bound)
- [ ] **Step 5:** Squash-merge; `bd close qs-1xb`

---

### Task 2: qs-scale.5 — jungle-autoloop --n-jobs

**Files:**
- Modify: `src/quant/cli.py` jungle-autoloop command
- Modify: `src/quant/experiment/jungle_autoloop.py` if needed (kwargs already exist)

- [ ] **Step 1:** Add CLI `--n-jobs` default 1; pass into `run_autoloop(..., queue_kwargs={"n_jobs": n})`
- [ ] **Step 2:** Hermetic test CLI parse or unit test kwargs plumbing
- [ ] **Step 3:** Commit + close qs-scale.5

---

### Task 3: qs-scale.6 — run_batch / screen_pool n_jobs (after qs-scale.1)

**Files:**
- Modify: `src/quant/experiment/battery.py`, `screen.py`
- Test: parallel≡serial on BatchReport verdicts

- [ ] **Step 1:** Block until qs-scale.1 merged
- [ ] **Step 2:** loky map over candidates in `run_batch`; ledger write safety (per-file)
- [ ] **Step 3:** pytest bit-identical vs n_jobs=1
- [ ] **Step 4:** Close qs-scale.6

---

### Task 4: Fornax Wave-3 research campaign (ops, not new API)

- [ ] **Step 1:** On fornax after qs-1xb:  
  `uv run python research/alpha_queue_run.py --sources zoo --n-jobs 8` (or Prefect deploy)
- [ ] **Step 2:** Orthogonal axes only (US/CN structure, short/EDGAR when panel ready) — not ta re-grid
- [ ] **Step 3:** Ledger + honest n_trials; REJECT OK
