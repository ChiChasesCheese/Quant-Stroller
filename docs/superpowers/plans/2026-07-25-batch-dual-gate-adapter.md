# Batch dual-gate adapter Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deepen the seam from `screen_pool` survivors into `run_batch` so research-gate PASS factors become dual-gate `Candidate`s without hand-wiring promote/ledger in every battery script.

**Architecture:** Add `survivors_to_candidates(ScreenReport, ...) -> list[Candidate]` next to `screen_pool` / `battery.run_batch`. Callers cross one small interface; `charge_batch` / `promote` / `Confirmed` stay behind it. No new gate API; no `DryRunReady` seal.

**Tech Stack:** Python 3.11+, existing `quant.experiment.screen`, `battery`, `promotion`; pytest hermetic fixtures.

## Global Constraints

- Work from `origin/main` (needs `battery.py` / `screen.py`).
- Glossary: `confirmed` ≠ `deployable`; one `family` / honest `n_trials`; `stack` declared.
- Four ABCs only; `uv run` pytest/ruff/mypy; no bars/parquet commits.
- Ticket: **qs-scale.1** (blocks qs-pdt5, qs-scale.6); **qs-scale.2** seeds migrate relates.

---

### Task 1: Hermetic failing tests for survivors_to_candidates

**Files:**
- Create: `tests/experiment/test_survivors_to_candidates.py`
- Modify: `src/quant/experiment/screen.py` or new `src/quant/experiment/batch_adapt.py` (prefer colocate with screen if small; else `batch_adapt.py` imported from `battery`)

**Interfaces:**
- Consumes: `ScreenReport`, `FactorRecipe` / survivor rows from `screen_pool`
- Produces: `survivors_to_candidates(report: ScreenReport, *, family: str, stack: str = "alpha", ...) -> list[Candidate]`

- [ ] **Step 1: Write the failing test**

```python
from quant.experiment.batch_adapt import survivors_to_candidates
from quant.experiment.promotion import Candidate

def test_survivors_to_candidates_maps_pass_rows():
    report = _fake_screen_report(pass_names=["mom12"])  # fixture mirroring ScreenReport
    cands = survivors_to_candidates(report, family="test_fam", stack="alpha")
    assert len(cands) == 1
    assert isinstance(cands[0], Candidate)
    assert cands[0].name == "mom12"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/experiment/test_survivors_to_candidates.py::test_survivors_to_candidates_maps_pass_rows -v`  
Expected: FAIL import or missing symbol

- [ ] **Step 3: Minimal implementation**

```python
# src/quant/experiment/batch_adapt.py
def survivors_to_candidates(
    report: ScreenReport,
    *,
    family: str,
    stack: str = "alpha",
    weights_by_name: dict[str, pd.DataFrame] | None = None,
) -> list[Candidate]:
    """Map screen_pool PASS survivors to promote Candidates (dual-gate entry)."""
    ...
```

- [ ] **Step 4: Tests pass + empty survivors → []**

Run: `uv run pytest tests/experiment/test_survivors_to_candidates.py -q`  
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git commit -m "feat(experiment): survivors_to_candidates adapter (qs-scale.1)"
```

---

### Task 2: Wire adapter into run_batch consumer smoke

**Files:**
- Modify: `research/run_manifest.py` or add `research/run_dual_batch.py`
- Test: `tests/experiment/test_run_batch_from_screen.py`

- [ ] **Step 1: Failing test** — synthetic ScreenReport PASS → `run_batch` returns `BatchReport` with honest trials ≥ n survivors (or all REJECT with charged trials)

- [ ] **Step 2: Implement thin CLI/helper** `screen_then_batch(...)` that calls `survivors_to_candidates` then `run_batch`

- [ ] **Step 3: pytest + ruff + mypy green**

- [ ] **Step 4: Commit** `feat(experiment): screen_then_batch dual-gate path`

---

### Task 3: qs-scale.2 — migrate seeds_battery to screen_pool

**Files:**
- Modify: `research/seeds_battery.py`
- Test: existing seeds tests or add `tests/research/test_seeds_screen_parity.py` (hermetic)

- [ ] **Step 1: Replace hand `for` + `gate_vault_factor` with `screen_pool` recipes**
- [ ] **Step 2: Keep `external_search` / n_trials = scan size semantics**
- [ ] **Step 3: Ledger-equivalent smoke on fixture; commit**

---

### Task 4: Close path notes for qs-pdt5

- [ ] **Step 1:** After Task 2 on main: `bd update qs-pdt5` notes with evidence; close if AC met else leave open with blocker list
- [ ] **Step 2:** `bd dolt push`
