# 0.6 live/dry-run: event-driven goes through the Nautilus TradingNode, not LEAN

2026-07-21. The focus of release 0.6. It follows up on [9 · Differences from mainstream
frameworks](../architecture/vs-mainstream.md) and the "execution" row of [8b · HF×AI gap
plan](../architecture/hf-ai-gap-plan.md) (which had always been deferred). The full comparison
and requirement scoring are in [13 · Live & event-driven engine](../architecture/live-and-event-driven.md).

## Background: a change of scope

`hf-ai-gap-plan.md` once listed execution depth as **deliberately not pursued** ("do not chase
LEAN/Hummingbot depth"). 0.6 explicitly **changes this trade-off**: we want to **connect
dry-run→live**, and to raise research/live frequency from daily to **minute/second/tick**, going
**event-driven**. This ADR fixes which road to take, so that it is fixed before tickets are
opened (epic `qs-lve`).

Current state (verified): `LiveEngine` (`execution/engine.py`) is **a single reconcile tick**,
and the only difference between dry-run and live is whether the router sits in front of a
`PaperBroker` or a real `BaseBroker`. But **a real broker is never constructed anywhere in
`src/`**: `CCXTBroker`/`AlpacaBroker` are only instantiated in tests, and no config switch
injects them into `BrokerRouter`. And the `LiveEngine.dry_run` field is declared but never read
by `tick()` (vestigial). Nautilus is also used in this repo only via `BacktestEngine`; its
`TradingNode` (the live node) appears zero times across the repo.

## Decision

1. **Deepen NautilusTrader, which is already in the stack, rather than introduce LEAN.** For the
   live/dry-run event-driven engine route, evaluate Nautilus **`TradingNode`** first (its
   `backtest`/`sandbox`/`live` three environments share one architecture, with the official
   first-class feature **backtest-live parity**: the same `Strategy`/`Actor`/`ExecAlgorithm` runs
   in backtest and live with zero code changes). Reuse the signal-replay bridge in
   `strategy/adapter.py` to plug our `Strategy` in.
2. **The anti-self-deception gate layer does not move.** `run_experiment`'s
   truncation/DSR/purged-CV/ledger keep living in the cheap `VectorEngine` scan layer, which has
   to run hundreds to thousands of times and only the vector layer can sustain that. LEAN and
   Nautilus are both "heavy realistic matching layers" and can only serve as the **confirmation
   layer + live layer**; they cannot replace the vector layer. The two gates in series (research
   AND execution) are unchanged.
3. **Correctness gates come before every live feature.** In the spirit of SEC 15c3-5 "market
   access", first land five non-negotiable correctness pieces (not relaxed for small capital):
   (1) a paper↔live broker-factory switch injected into `BrokerRouter`; (2) startup
   reconciliation (pull the venue's real positions/open orders, halt if they cannot be aligned);
   (3) full order-lifecycle persistence + idempotent crash recovery; (4) a live RiskEngine
   (kill-switch/halt + exposure/fat-finger/rate-limit/drawdown breaker); (5) live position/PnL
   reconciliation into the ledger. Latency optimization (nanosecond timestamps/PTP/L3-MBO/kernel
   bypass) is **explicitly deferred**: a propshop is not in the HFT tier.
4. **Frequency becomes a first-class cadence axis.** Daily cross-sectional stays on the
   reconcile tick (that shape is already right); intraday/second/tick switches to the
   event-driven path, aggregated by Nautilus `BarAggregation` (time/tick/volume/imbalance).

## Why not ...

- **Adopt the full LEAN stack**: LEAN is a production-grade OMS with a C# kernel, strong in
  listed options/futures maturity and out-of-the-box broker breadth. But using it as the engine
  = hanging a C# runtime plus out-of-process IPC outside our Python/ABC seams, with **heavy
  functional overlap with Nautilus** (Nautilus also covers IB stocks/futures/options, multiple
  crypto venues, event-driven live + parity), and it still does not solve the "cheap scan layer":
  LEAN has no purged-CV/DSR and is too heavy to run thousands of times for computing DSR. The
  only place LEAN truly wins is **listed options/futures + portfolio margin (SPAN) maturity**;
  if 0.6's focus is not on heavy derivatives, adopting it is negative ROI. This comparison stays
  in `live-and-event-driven.md` and is an input to the `qs-lve.8` decision gate.
- **Build a second live event loop in-house**: rewriting `LiveHeartbeat` from cron into a full
  feed event loop = rebuilding an OMS event bus/exec engine/reconciliation, which is exactly
  what Nautilus already has and has proven in production. Whether to build it ourselves is left
  to `qs-lve.8` to decide on the evidence of the spike (`qs-lve.7`), with no presumption.
- **Keep only the reconcile tick**: daily is enough, but it cannot carry second/tick-level
  event-driven, which conflicts with the 0.6 goal.
- **Move the gates onto a heavy engine**: violates the dual-gate design and destroys the
  multiple-testing premise of DSR/PBO (which needs cheap repeated sampling).

## Consequences

- New epic `qs-lve` (0.6 live & event-driven), 16 sub-tickets, grouped as
  correctness→spike→event-driven→frequency ladder→reconciliation→ops, with P0/P1/P2 priority and
  blocks/parent-child dependencies forming a graph (see §7 of the comparison doc). It points
  back to `qs-1yp` by lineage, and reuses `qs-1yp.3` (`LiveHeartbeat`/`TradeDB`), `qs-1yp.11`
  (Tick/LOB seam), `qs-1yp.16` (ProtectionManager), `qs-1yp.17` (CCXTBroker precision); related
  `qs-jl1`/`qs-1kr`/`qs-av1`/`qs-1yp.10`/`qs-w3l`/`qs-3dx`.
- New doc `docs/architecture/live-and-event-driven.md` (a three-way comparison of current
  state/Nautilus/LEAN + HF-engine requirement scoring + frequency ladder + event-driven
  architecture + test plan); both files go into the mkdocs nav.
- **Gaps to verify** (written into the plan to prevent drift): Nautilus options/futures only has
  per-instrument `margin_init/maint`, with no evidence of SPAN/portfolio margin; options matching
  is quote-driven with no L2 queue; each venue adapter's concrete order types need to be checked
  page by page. `TradingNode` is a single-process singleton (parallelism = multiple processes).
  These are to be falsified/confirmed in the `qs-lve.7` spike.
- The cloud has no beads database, so the sub-tickets are first written to the documented
  fallback mirror `research/backlog/tickets.jsonl`; on a bd host they are `import`ed into beads
  (SoT) from the mirror and then `bd dolt push`ed.

## Addendum (2026-07-22, qs-lve.8): event-driven engine route settled = B (adopt Nautilus TradingNode)

The `qs-lve.7` spike (`research/nautilus_live_spike.md`) proved hermetically in this repo: after
adding `signal_source="incremental"` to `NautilusEngine` (on bar k the strategy sees only
`bars[:k+1]`, which is the truncation semantics of a live `TradingNode`), **for a causal
strategy the incremental source and the precompute source produce trade-for-trade identical fills
and point-for-point identical equity**. That is, the same `Strategy` can already run
event-driven inside Nautilus and agree with the backtest. On this evidence, we settle:

- **Route B (adopt `TradingNode`)**, not route A (self-extending `LiveHeartbeat` into a full feed
  event loop). Reason: A amounts to rebuilding the OMS event bus / ExecEngine / RiskEngine /
  reconciliation that Nautilus already has and has proven in production; B directly reuses the
  strategy class proven by the spike and gets backtest-live parity, multi-venue adapters,
  `TradingState` risk control, and four-report reconciliation for free.
- **Parity criterion**: live==backtest is guaranteed only for **causal strategies that pass the
  `truncation_invariance` gate**; look-ahead strategies diverge and are already rejected by the
  research gate, so the two disciplines align and no extra criterion is built.
- **Daily is untouched**: daily cross-sectional stays on the `LiveEngine` reconcile tick;
  `TradingNode` carries only the minute/second/tick event-driven path (frequency ladder
  `qs-lve.12`). **We do not run two live engines side by side**: traffic splits by cadence.

**Gating checklist for the settlement (if unmet, go back and reconsider; do not advance by
default)**:

1. **A sandbox socket run** (needs creds + network, not hermetic): `TradingNode` → OKX testnet /
   Alpaca paper runs one `data→signal→order→fill` closed loop (the remaining manual step of
   `qs-lve.7` AC 1).
2. Dependencies in place: `qs-lve.10` (live feed `DataClient`), `qs-lve.3` (startup
   reconciliation, reusing Nautilus `generate_*_reports`), `qs-lve.4` (live RiskEngine gate).
3. **Heavy-derivatives gap re-check**: if 0.6's later focus shifts to listed options/futures
   portfolio margin, Nautilus has only per-instrument `margin_init/maint` (no SPAN); at that
   moment the LEAN comparison must be reopened (the "only place LEAN truly wins" item in the ADR
   body).

Until items 1-2 pass in a real run, B is an **evidence-supported direction**, not an **accepted
implementation**; `qs-lve.9` (Strategy event callbacks) proceeds on B, but acceptance of the
production `TradingNode` wiring depends on the checklist above.

### 0.6 engine-route settlement (qs-lve.8, 2026-07-23): the decision gate formally closed out

The addendum above was pre-written by the `qs-lve.7` PR (#469) when it committed the spike, and
its content stands. This section is the decision-gate ticket `qs-lve.8`'s **formal confirmation +
close-out** of it (AC 1, 2, 3, 4): it pins "evidence-supported direction" down as "team
settlement", and explicitly converts the pitfalls the spike did not cover into tickets to be
verified, leaving no implicit assumptions.

**Settlement: route B (adopt Nautilus `TradingNode`).** Route A is not evaluated further. The
reasoning is unchanged: `qs-lve.7` already proved hermetically that, for **causal strategies that
pass the `truncation_invariance` gate**, the `bars[:k+1]` truncation semantics (live's per-bar
trigger) and the full `precompute` replay produce trade-for-trade identical fills and
point-for-point identical equity. This is not "probably consistent" but **a mathematical identity
on the same code path** (`signals(bars[:k+1]).iloc[-1] == signals(full_bars)[k]` always holds for
a causal strategy, which is exactly the property the research gate already enforces). Extending
from "the same `Strategy` already runs event-driven in Nautilus and matches the backtest
trade-for-trade" to `TradingNode` only swaps in a live `DataClient` + a live `ExecutionClient`;
it does not re-prove parity. Route A (upgrading `LiveHeartbeat` from cron to a full feed event
loop) means **hand-building once more the OMS event bus / ExecEngine / RiskEngine / four
reconciliation reports that Nautilus has already proven in production**: reinventing the wheel
without getting the free proof of parity, negative ROI.

**Honest trade-offs and known unproven items (not prettified)**:

- **`TradingNode` is a single-process singleton**: one process can host only one node; running
  multiple strategies/accounts in parallel = multiple processes each starting one node, not
  native multiplexing inside a node. This is an operating cost, not a blocker, but the
  deployment shape (number of systemd units/containers) must be designed on this assumption and
  must not default to "one node does everything".
  <br>To be fairer than route A: if route A built its own event loop it would face the same
  multi-strategy parallelism problem, only swapping "how many processes to start" for "how our
  own event loop schedules". It is not inherently cheaper; it just moves the cost onto ourselves.
- **The real sandbox socket closed loop has not run yet.** What `qs-lve.7` proved is that, in a
  hermetic environment, the two signal sources inside `NautilusEngine` (`precompute` vs
  `incremental`) agree trade-for-trade on `BacktestEngine`; it is **not** a socket round trip of
  `TradingNode` to a real OKX testnet / Alpaca paper. The latter needs creds + network, which the
  spike explicitly left blank (see "remaining" above). Until that is run for real, B is an
  **evidence-supported direction**, not an **accepted implementation**. The decision itself does
  not change because of this (the directional evidence is already strong), but the production
  go-live bar is not lowered. A new `qs-lve.17` is opened to fill this gap (see below).
- **Heavy derivatives** (listed options/futures portfolio margin, SPAN) remain route B's only
  real weakness, as recorded in the ADR body; 0.6's current focus is not here, so we do not
  change the verdict on this account for now.

**No two event-driven engines side by side (clear boundary)**:

- **`LiveHeartbeat` / `LiveEngine` reconcile tick** serves the **daily** path: for
  cross-sectional daily rebalancing, the reconcile-tick shape (pull the target positions once,
  diff, send orders, finish) is already right, and there is no reason to wrap an event loop
  around it. This is not "a leftover of route A".
- **`TradingNode` carries all intraday/event-driven paths** (minute/second/tick, frequency ladder
  `qs-lve.12`). At any time there is only one event-driven engine (TradingNode), with no second
  self-built event loop competing with it for the same responsibility. Any new issue proposing to
  add feed subscriptions/event callbacks to `LiveHeartbeat` is treated as violating this
  decision; come back and amend this ADR first.

### Addendum (2026-07-24): the daily tick is not permanent: freeze new features → parity → deprecate

An architecture re-review corrects the **end-state semantics** of the "permanent split by
cadence" above (the division of capability is still right; the lifetime is not forever two
stacks):

1. **During v0.6**: `LiveEngine.tick` is **frozen for new features** (only correctness / wiring
   bug fixes); daily papertrack / the Prefect book still go through it. `TradingNode` is on the
   critical path (`.9→.10→.11→.17→.13`).
2. **After acceptance**: the daily XS book must also run paper through the Node (or a thin
   wrapper); keep a tick↔Node **parity golden sample**.
3. **End state**: `LiveEngine.tick` is **deprecated and deleted**; the execution substrate
   unifies on Nautilus `TradingNode`. The research gate remains the cheap `VectorEngine`
   (decision 2 of this ADR is unchanged).
4. **Prerequisites for deletion** (all required): (1) `.17`+`.13` green; (2) the daily book runs
   paper through the Node; (3) papertrack/scheduler migrated; (4) the parity golden sample is
   checked in. Until they are met, deleting tick is forbidden.

Companion overview page: [14 · vectorbt / Nautilus and this repo's engines](../architecture/vectorbt-nautilus-and-our-engines.md).
Planning-ticket placeholders (bd tickets to be opened after the phase): `plan-deprecate-liveengine`
etc., see §6.2 of that page.

**v0.6 definition of done (2026-07-24 re-review, hard gates)**:

| Gate | Ticket | Note |
|---|---|---|
| TradingNode chain + first intraday paper | `qs-lve.9`…`.17`→`.13` | Acceptance target: the **intraday execution leg** of overnight momentum (`qs-1yp.10`) |
| overnight real-cost re-ruling | `qs-z2m8` | **Closed: REJECT**: research DSR fail @aggressive/central; live Sharpe 0.40; confirmed revoked |
| Clarabel misdiagnosis cleared | `qs-6d25` | Retract the narrative + rerun with the correct γ |
| Non-hard gates | `qs-kuuy` batch / `qs-y1na` options | Parallel or post-v0.6 |

**Downstream sub-ticket map** (under epic `qs-lve`, all existing or newly opened by this ticket,
all annotated as depending on route B):

| Ticket | Content | Status |
|---|---|---|
| `qs-lve.9` | Strategy ABC event callbacks `on_bar`/`on_tick`/`on_quote`, batch path untouched | Exists, depends on this ticket |
| `qs-lve.10` | live L1 feed handler (the `DataClient` data source of `TradingNode`) | Exists; the in-house quant.data.feed package is retired (qs-6yyk.2): zero vendor transport, zero consumers; `.17` wires to Nautilus `DataClient` natively instead |
| `qs-lve.11` | tick→bar aggregation, evaluating Nautilus `BarAggregator` directly | Exists |
| `qs-lve.13` | First intraday strategy goes through the dual gate and runs to paper (the evidence piece for event-driven landing) | Exists, depends on `.9/.11`, newly depends on `.17` |
| `qs-lve.14` | Live position/PnL + reconcile → ledger | Exists |
| **`qs-lve.17`** | **Newly opened**: assemble the Strategy into a real `TradingNode` (wiring the `DataClient` from `.10` + a live `ExecutionClient` wrapping `broker_factory`/`qs-lve.2`), and fill in the sandbox socket run of gating checklist item 1 | New, parent `qs-lve`, depends on `.4/.9/.10`, blocks `.13` |

`qs-lve.9`/`.10`/`.11`/`.13`/`.14` were each checked with `bd show`; their scope does not overlap
with this decision, so no split or merge is needed. The only gap is "actually wiring the three
pieces (Strategy event callbacks + live feed + live exec) into one runnable `TradingNode` and
passing the sandbox run". No ticket owned this segment before (the `qs-lve.7` spike validated
the causal parity of the signal source only inside `BacktestEngine` and never instantiated
`TradingNode`), so `qs-lve.17` is opened.
