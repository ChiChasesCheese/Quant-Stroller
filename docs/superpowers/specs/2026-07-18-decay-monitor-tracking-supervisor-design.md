# DecayMonitor · TrackingSink · Supervisor orchestration: final architecture

- Date: 2026-07-18
- Status: **IMPLEMENTED** (qs-1yp.2): `DecayMonitor`/`TrackingSink`/`DefaultDecayMonitor` +
  daily patrol with `promoted-decay` always on + `alert_decay_sink` (over threshold → notify) +
  research desk middle column `qs-pc6`/`qs-uxg` = `#328` `/reports/desk`
- Decision maker: user confirmed (three-column research desk / alpha decay monitoring /
  MLflow·W&B sidecar / supervisor–worker as default / configurable Claude Protocol)
- Constraints: ADR-0004 (ledger event log SoT) · ADR-0001–0005 · `CONTEXT.md` terminology ·
  no parallel API

## 0. In one sentence

Gather the already scattered **alpha decay / live-vs-paper** evidence into one deep module
`DecayMonitor.evaluate → DecayReport`; MLflow/W&B serve only as a **TrackingSink sidecar**;
agent orchestration is fixed as **supervisor–worker + one ticket per worktree**, with peer swarm
disabled by default.

## 1. Candidate rulings (grilling summary)

| # | Candidate | Ruling | Reason |
|---|---|---|---|
| 1 | **DecayMonitor** | **Do first** | `sharpe_decay` / `reconcile` / `incubation` / `papertrack` already exist and what is missing is a long-term monitoring interface; highest leverage for production honesty |
| 2 | Three-column research desk | Next | The desk consumes `DecayReport` + ledger + `routine_alerts`; build the projection before laying out the UI |
| 3 | TrackingSink (MLflow/W&B) | Doable, shallow | Does not change the SoT; `NullSink` by default; optional extra |
| 4 | Claude Protocol / supervisor | **Configured this round** | hooks + settings harden the discipline, without introducing a runtime orchestration framework |
| 5 | ReportCard | With #2 | ledger → summary card; automatic summary version of the ideas page |

**Terminology correction**: the industry term is **alpha decay / live-vs-backtest monitoring**,
not the small-library "2/3 vote decay". The repo already has half of the implementation; what is
missing is a **monitor seam**, not a new algorithm.

---

## 2. DecayMonitor (deep module)

### 2.1 Problem (shallow → deep)

**Now (shallow)**: the decay logic is scattered across four places, with no unified outlet.

| Fragment | File | Question it answers |
|---|---|---|
| Signal half-life / IC curve | `quant.alpha.decay` | How long the holding period should be (sizing) |
| OOS half-window Sharpe | `capacity.sharpe_decay` / `decay_gate` | Whether it is rotting at the promote point |
| live vs paper | `experiment.reconcile` | Whether the edge is still there after execution |
| Calendar incubation | `incubation_gate` | Whether it survives min_days after the decision |
| Replay | `papertrack.run_track` | Produces the live/expected streams |

**Deep module goal**: a narrow interface that takes "book + return streams" and emits a
projectable `DecayReport`; promote / daily patrol / web health bar / notify **share the same
verdict**.

### 2.2 Boundary (what it does not do)

- **Does not** rewrite `alpha.decay` (that is signal physics, for the GP trader; this module is
  **book health**).
- **Does not** turn capacity (F4) into a kill gate (propshop: capacity reports only an upper
  bound).
- **Does not** treat MLflow/W&B as the verdict SoT.
- **Does not** pull a `DataSource` or run a backtest inside the monitor: the caller feeds Series.

### 2.3 Interface (final)

```python
# proposed location: src/quant/experiment/decay_monitor.py
from dataclasses import dataclass
from typing import Literal, Protocol
import pandas as pd
from quant.experiment.reconcile import ReconcileResult

Verdict = Literal["ok", "warn", "fail"]

@dataclass(frozen=True)
class DecayReport:
    book_id: str
    verdict: Verdict
    # point estimates (can reuse the capacity.sharpe_decay fields)
    first_half_sharpe: float
    second_half_sharpe: float
    decay_ratio: float
    # post-decision incubation (optional)
    incubation_days: int | None
    incubation_sharpe: float | None
    # live vs paper (optional; filled when papertrack exists)
    reconcile: ReconcileResult | None
    # human-readable: who loses / where it is stuck / next step
    who_loses: str          # e.g. "second-half Sharpe < 0.5× first"
    blocked_by: tuple[str, ...]  # e.g. ("oos_decay",) / ("incubation_days",)
    next_action: str        # e.g. "archive REJECT" / "keep incubating" / "OK — continue track"
    detail: dict            # raw numbers, for UI / TrackingSink

class DecayMonitor(Protocol):
    def evaluate(
        self,
        *,
        book_id: str,
        paper_returns: pd.Series,
        live_returns: pd.Series | None = None,
        decision_ts: pd.Timestamp | None = None,
        periods_per_year: int = 252,
        min_ratio: float = 0.5,
        incubation_min_days: int = 90,
        incubation_min_sharpe: float = 0.0,
    ) -> DecayReport: ...
```

**Default implementation** `DefaultDecayMonitor`: a pure composition of existing functions:
`sharpe_decay` + (if live exists) `reconcile` + (if `decision_ts` exists) `incubation_gate` run
on live/paper slices starting from the decision date. **Zero new math**.

**Adapters (the two ends of the seam)**:

| Adapter | Role |
|---|---|
| `FileDecaySink` | append to `research/ops/decay_alerts.jsonl` (same shape as `routine_alerts`) |
| `NotifyDecaySink` | reuses `NotificationManager` |
| `alert_decay_sink` | daily patrol: full JSONL + `FilteringDecaySink(warn/fail)` → console/webhook |
| Web projection | research desk "24h health" bar + book page read `DecayReport` |
| `NullSink` | default |

**Integration points (no parallel new CLI)**:

1. `papertrack.run_track` can optionally call `monitor.evaluate(...)` when it finishes.
2. The `scheduler.flows.daily` patrol has `promoted-decay` **always on** (empty input → ZERO
   heartbeat; with `decay_inputs` → over threshold goes to notify).
3. The desk middle column renders `DecayReport` + the 24h health bar (`#328`).

### 2.4 Depth checks

| Check | Result |
|---|---|
| locality | Decay thresholds/wording live only in `decay_monitor.py` |
| leverage | promote / patrol / UI / notify share one surface |
| two adapters | FileSink + Web → the seam deserves to exist |
| deletion test | Deleting the MLflow sink costs nothing; deleting DecayMonitor = losing the production-honesty outlet |

---

## 3. TrackingSink (auxiliary visualization, no added complexity)

### 3.1 Decision

Follow **ADR-0004**: ledger parquet = write-model SoT; scoreboard / MLflow / W&B = derived
projections. **Forbid** moving verdict authority to a tracker.

### 3.2 Interface (final)

```python
# proposed location: src/quant/experiment/tracking.py
from typing import Any, Mapping, Protocol
from pathlib import Path

class TrackingSink(Protocol):
    def record_run(
        self,
        row: Mapping[str, Any],
        *,
        artifacts: Mapping[str, Path] | None = None,
    ) -> None: ...

class NullTrackingSink:
    def record_run(self, row, *, artifacts=None) -> None: ...

# optional extras, lazily imported:
# class MlflowTrackingSink: ...
# class WandbTrackingSink: ...
```

**Wiring**: called once, only **after** `ledger.record` **succeeds**. Failures are swallowed and
logged (a sidecar must not block the research gate). Default `NullTrackingSink`;
`Settings.tracking_backend ∈ {null,mlflow,wandb}`.

**Dependencies**: `mlflow` / `wandb` go in optional extras (can reuse the `qlib_lab` isolation
experience; **the main env is not forced to install them**). Each implementation body is a thin
adapter of <= ~40 lines.

**Complexity cap**: one Protocol + Null + at most two adapters; **no** new experiment API and
**no change** to the `run_experiment` signature (injecting the sink via kwargs / settings is
enough).

---

## 4. Supervisor orchestration and Claude Protocol configuration

### 4.1 Default topology (fixed)

```
Supervisor (claim / spawn / verify / merge gate)
  ├─ Worker WT₁  (qs-aaa, isolation: worktree) → PR₁
  ├─ Worker WT₂  (qs-bbb, isolation: worktree) → PR₂
  └─ ✗ forbidden to write the main checkout
Peer swarm / agent-teams chatting freely  →  default OFF
```

**Rationale** (consistent with `research/meta/2026-07-11-agent-auto-resolver-survey.md`):

- The gain of orchestrator–worker comes mainly from **independent context windows**, not from the
  number of agents;
- peer / debate token cost is ~15× chat and is only worth it for high-leverage research critique;
- This repo's discipline is already "one ticket, one worktree, one PR", **isomorphic** to the
  official Claude Code worktree / `isolation: worktree`, so there is no need to bring in CrewAI.

### 4.2 Open-source support (what to use)

| Mechanism | Purpose | This repo's trade-off |
|---|---|---|
| **Claude Code `--worktree` / `isolation: worktree`** | File isolation | **Adopted** (settings + worker agent) |
| **Claude Code hooks** (`PreToolUse`, `WorktreeCreate`) | Hard-block main / customize worktree | **Adopted** |
| **beads claim + lease** | Task lease, prevent stalling | **Already exists** |
| LangGraph `create_supervisor` | General graph orchestration | **Not introduced** (no need for a Python runtime dependency) |
| OpenHands / SWE-agent | Sandbox resolver | Methodology reference; does not replace beads |
| Claude **Agent Teams** (experimental chat between agents) | peer coordination | **Disabled by default**; can be turned on by hand only for research critique |

### 4.3 Configuration landing points (landed this round)

| File | Purpose |
|---|---|
| `.claude/settings.json` | `worktree.baseRef=fresh`; WIP hint; hooks mounted |
| `.claude/agents/worker.md` | The default worker with `isolation: worktree` |
| `.claude/hooks/block-main-checkout-write.sh` | PreToolUse: forbid Edit/Write on the primary checkout |
| `.worktreeinclude` | Copy `.env` into a new worktree |
| `.gitignore` | Ignore `.claude/worktrees/` |
| `docs/guides/agent-ticket-workflow.md` | supervisor default / peer OFF / WIP<=5 |
| `CLAUDE.md` Multi-agent section | One line of hard discipline |

**WIP cap**: concurrent in_progress <= **5** (recommended 3); over the limit the supervisor only
queues and does not spawn.
**Weak-model routing**: keep using the `AGENTS.md` table: eng/docs → Auto/Composer; research gate
/ overlay / new family → frontier.

### 4.4 agent-flow (already close, with explicit phase names)

```
scout → triage → ticket → implement → review → ledger write-back
```

Aligned with the `resolve-ticket` skill / the ADR-0005 scout funnel; when there are phases, go
through `agent-flow` and do not use a flat peer group chat.

---

## 5. Research desk and ReportCard (landed · `#328`)

The middle-column evidence is already wired to the API + SPA (`/reports/desk`):

| Projection | Entry point |
|---|---|
| 24h health bar | `GET /api/reports/desk/health` ← `DeskProjection.health` |
| DecayReport | `GET /api/reports/desk/decay?book_id=` ← `DeskProjection.decay` (does not rerun the monitor) |
| ReportCard | `GET /api/reports/desk/report-card?family=` ← `DeskProjection.report_card` |

A read-only projection adapter (`quant.experiment.desk_projection`, ticket `qs-9hj`): the path /
JSONL / ledger details are contained in `FileDeskProjection`; the web/desk routes depend only on
the `DeskProjection` Protocol and do not touch `DEFAULT_DECAY_ALERT_PATH` directly.

The `ReportCard` fields align with `DecayReport`:
`mechanism` · `who_loses` · `n_trials` · `blocked_by` · `next_action`.
The left-column `bd ready` / right-column action are still product-surface previews and not
built.

---

## 6. Implementation order (suggested tickets)

1. **eng** `DecayMonitor` + unit tests (composing existing functions) + an optional daily patrol
   task + FileSink.
2. **eng** TrackingSink Protocol + Null + (optional) a thin MlflowSink adapter; settings switch.
3. **eng/docs** The research desk middle column wired to `DecayReport` + the 24h health bar
   (consuming `routine_alerts.jsonl`).
4. ReportCard projection (with the desk).

This design PR **lands only configuration + this document**, and does not change `src/` (to avoid
a half implementation).

## 7. Acceptance (for the implementation tickets)

```bash
uv run pytest tests/experiment/test_decay_monitor.py -q
uv run pytest tests/experiment/test_tracking_sink.py -q   # if doing #2
uv run ruff check src/quant/experiment/decay_monitor.py
uv run mypy src
```

Patrol: one daily flow against a seeded papertrack writes one line of `decay_alerts.jsonl` with
`verdict∈{ok,warn,fail}`.
