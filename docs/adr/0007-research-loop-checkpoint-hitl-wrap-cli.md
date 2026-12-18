# Research state machine: wrap the existing CLIs with checkpoint / HITL / replay (not a LangGraph rewrite)

2026-07-20. Benchmarked against the LangGraph-style state machine that is the 2026 production
default (explicit edges, checkpoint, HITL, replayable), but **forbidding** a second research
verdict API and **forbidding** replacing `run_experiment` / ledger / `promote` with
LangGraph/CrewAI (see HF×AI gap plan G2.4 / ticket `qs-1yp.6`).

## Decision

Land a **thin orchestration state machine** in `quant.experiment.research_loop`:

1. **Fixed funnel phases**: `harvest → triage → propose → gate → promote → patrol` (the `PHASES`
   tuple is the sole SoT for ordering).
2. **Durable checkpoint**: a JSON file (`CheckpointStore`) records `phase` / `status` /
   an append-only `history`, so a crash can resume and `replay()` works.
3. **HITL nodes**: after success, `triage` / `propose` / `promote` / `patrol` stop at
   `awaiting_hitl` and must `approve(note=…)` to advance; `tick()` hard-refuses on HITL.
4. **Wrap the existing CLIs, do not rewrite verdicts**:
   - `harvest` → `quant scout-harvest`
   - `triage` → `quant triage-queue` (apply still goes through `triage-apply` by agent/human)
   - `gate` → `quant experiment` (internally still `run_experiment` → ledger)
   - `propose` / `promote` / `patrol` have no dedicated CLI yet → empty argv, tick goes straight
     into HITL, and after jungle / `promote` / `DecayMonitor` is run externally, `approve` leaves
     the record.
5. **CLI entry**: `quant research-loop {status,tick,approve,replay}`.

**Hard rule**: this module only looks at CLI exit codes / orchestration state; PASS/REJECT is
**never** produced inside the state machine.

## Why not ...

- **Introduce a LangGraph / CrewAI graph runtime**: this repo's differentiator is the research
  gate, not a generic agent framework; it adds an orchestration dependency with zero verdict
  gain and easily tempts a "second verdict".
- **Write PASS/REJECT / Sharpe thresholds inside the state machine**: that is a second verdict
  API and directly violates the CLAUDE.md dual-gate discipline.
- **Stuff the jungle autoloop / triage agent into this ticket**: those are `qs-1yp.4` /
  `qs-1yp.5`; this ticket only provides the persistable orchestration seam for them to attach to.

## Consequences

- New module `src/quant/experiment/research_loop.py` + CLI group `research-loop`.
- Default checkpoint: `research/ops/research_loop.json` (ops zone, machine state that can be
  pushed straight to main).
- Tests: `tests/experiment/test_research_loop.py` + `tests/cli/test_research_loop_cli.py`
  (injecting `PhaseRunner`, zero network).
- Later `qs-1yp.4`/`qs-1yp.5` can replace the empty phases for propose/triage with real CLIs
  without changing the funnel order.
