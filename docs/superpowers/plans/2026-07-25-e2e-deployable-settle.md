# E2E deployable settle Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close the ops gap from `Confirmed` → papertrack → `incubation_gate` → `deployable` without inventing a fourth seal type; re-adjudicate overnight_etf under true costs (`qs-z2m8`).

**Architecture:** Wire existing `promote(..., incubation_returns=)` and papertrack LiveEngine so confirmed books automatically accumulate calendar-time evidence. Kuuy “dry-run-ready” = confirmed + hung on papertrack (glossary in CONTEXT.md). `deployable` still requires `incubation.passed`.

**Tech Stack:** `quant.experiment.promotion`, `incubation`, `quant.papertrack`, ledger/scoreboard; fornax for qs-z2m8.

## Global Constraints

- No `DryRunReady` type / seal.
- `confirmed` ≠ `deployable`.
- Tickets: **qs-av1** (blocks qs-kuuy epic), **qs-z2m8** (independent), kuuy notes wording.
- Full `cost_profile` — never academic 5bps on cn/us when yaml says otherwise.

---

### Task 1: qs-av1 — Confirmed → papertrack feed

**Files:**
- Modify: `src/quant/papertrack/` and/or `src/quant/experiment/promotion.py` call sites
- Create: `tests/experiment/test_incubation_paper_feed.py`
- Possibly: scheduler daily flow hook

**Interfaces:**
- Consumes: `Confirmed` / promote result with `confirmed=True`
- Produces: paper return series keyed by candidate name for `incubation_returns=`

- [ ] **Step 1: Failing test** — after synthetic confirm, helper registers papertrack and `incubation_gate` sees `days_elapsed` increase under frozen clock / injected returns

- [ ] **Step 2: Implement `feed_incubation_from_papertrack(name, since) -> Series`** (or equivalent deep helper)

- [ ] **Step 3: Scoreboard / ReportCard surfaces `deployable` when incubation passes**

- [ ] **Step 4: Commit** `feat(experiment): papertrack → incubation feed (qs-av1)`

---

### Task 2: qs-kuuy epic notes — glossary alignment

- [ ] **Step 1:** `bd update qs-kuuy` notes: dry-run-ready = confirmed + papertrack; deployable = incubation; **no DryRunReady seal**
- [ ] **Step 2:** `bd dep` ensure qs-av1 blocks qs-kuuy; qs-scale.1 relates
- [ ] **Step 3:** `bd dolt push`

---

### Task 3: qs-z2m8 — overnight_etf true cost dual-gate

**Files:**
- Research script under `research/` (fornax)
- Ledger family continues prior overnight_etf trials (honest cum_trials)

- [ ] **Step 1:** Load yaml `cost_profile` for the book market; forbid fee_bps=5 override unless documenting academic arm as extra trial
- [ ] **Step 2:** `run_experiment` / `promote` dual-gate; REJECT or PASS with evidence
- [ ] **Step 3:** Update qs-z2m8 notes + close or leave open with blocker; `bd dolt push`

---

### Task 4: Optional qs-scale.4 — research_loop promote CLI

- [ ] Wire `DEFAULT_PHASE_CLI` promote/patrol to real `quant promote` argv (P2; not critical path)
