# Intake / tiering / PRD / architecture design: detailed guide

## Ticket quality: what an "agent-solvable" ticket looks like

The shared conclusion of industry auto-resolvers (OpenHands resolver, Copilot coding agent):
**the resolution rate is driven mainly by ticket quality, not agent capability**. An empirical
study of real Copilot coding agent PRs (arXiv 2512.21426; predicting merge or not from issue
features alone reaches AUC 72%) quantified each factor's effect on merge rate:

| Ticket feature | Effect on merge rate |
|---|---|
| Narrow, self-contained scope (a single focused change) | **+16.4% (largest single factor)** |
| Actionable step breakdown | +7.6% |
| File/component pointers ("touch `src/quant/experiment/ledger.py`") | +6.4% |
| Suggested solution direction | +6.1% |
| Verbose body | **-9%** (short, clear tickets merge more easily) |
| Depends on an external API / environment config | -6.9% / -9.4% (negative signals: resolve the dependency first or leave it to a human) |

The six elements of a qualified ticket:

1. **Problem statement**: what is wrong/missing today, in one paragraph.
2. **Acceptance criteria** (most important): a machine-judgeable definition of done. Repo
   examples: "OOS Sharpe >= 0.5 net", "scoreboard gets a new column cum_trials", "a gate behavior
   change comes with a before/after comparison".
3. **Location pointers**: the matching `src/quant/<module>` / data file / related tests (the top
   of each backlog module file already notes them; being precise to function level inside the
   ticket is better).
4. **Background links**: related specs / docs / prior PRs / REJECTED records (to avoid repeating
   past mistakes).
5. **Constraints**: data bottlenecks, propshop capital constraints (<$0.5M, capacity is reported
   only and never eliminates), market structure (China A-shares T+1 / price limits / no short).
6. **Non-goals**: what is explicitly not done. This is the anchor for the scope-creep review
   (diff-vs-design).

**What if the ticket is unqualified**: first spend 5 minutes writing the missing elements into
the backlog entry (itself a valuable commit), then start. For a ticket whose acceptance criteria
cannot really be made objective (such as "refactor more elegantly"), downgrade it to an S ticket
and self-prove in the PR with before/after numbers (line count / cyclomatic complexity / test
duration).

## Tiering criteria (S/M/L) in detail

- **S**: the change is estimated at < ~100 lines, a single file or a few adjacent files, with no
  public API signature change and no data schema change. Examples: fix a bug, add a test, a docs
  ticket, add a parameter to an existing function.
- **M**: multiple files within one module, with behavior change, possibly changing an internal
  API. Examples: add a column to the ledger and have the scoreboard consume it, add retry logic
  to a source.
- **L**: meets any of: crosses >= 2 `src/quant/<module>`, a new ABC implementation, a new data
  layer / new market, changes the signatures of the four extension points, or a strategy
  research ticket.
- **When unsure, go up one tier**: an L's PRD costs about 20 minutes, while rework from a wrong
  direction costs about half a day.
- **But ceremony must scale with uncertainty** (the number-one failure of spec-driven dev; the
  Fowler team measured a small bug inflated into 16 acceptance criteria in Kiro, where the burden
  of reviewing markdown replaced the burden of reviewing code): a ticket whose diff fits in one
  sentence must not get the PRD template; an S ticket's "spec" is the failing test itself.

## PRD template (`docs/superpowers/specs/YYYY-MM-DD-<name>-prd.md`)

Precedent: `2026-07-02-citadel-methodology-prd.md`. Structure:

```markdown
# <name> PRD

## Problem and motivation   # the gap today; link to the original backlog ticket text
## Users and scenarios      # this repo's "users" = future agents / researchers / web console readers
## Acceptance criteria      # inherited from the ticket and refined into a tickable list; numeric criteria pinned down
## Non-goals                # what is explicitly not done (the first gate against scope creep)
## Data and constraints     # data reachability, propshop constraints, market-structure constraints
## Phased delivery          # each phase independently mergeable (vertical slice); phase 1 already has an end-to-end skeleton
```

## Architecture design template (`...-design.md`)

Precedent: `2026-06-28-nautilus-engine-design.md` and 15 others. The must-answer checklist:

```markdown
# <name> design

## Seam choice       # which of the four ABCs (DataSource/Factor/Strategy/BaseBroker) is touched?
                     # or an existing seam (BarStore/BacktestEngine/UniversePanel/MacroSource)?
                     # a new seam must argue why the existing ones are not enough
## File domain list  # every file this ticket will touch (precondition for collision avoidance + parallel fan-out)
## Data flow         # input -> processing -> landing point; L0/L1/L2 layer discipline (layer discipline CI checks it)
## Externalized config  # market rules (session/fee/calendar/trading constraints) all go through config/markets/*.yaml
## Terminology alignment  # family/stack names match CONTEXT.md; one direction, one family name
## Test strategy     # which behaviors -> which test files; what the in-module pytest -k filter is
## Removal path      # if this capability is deleted someday, what gets deleted (precedent: qlib_lab's one-line "removal = ...")
```

## Why commit the PRD/design immediately

This is the async version of industry spec-driven dev (plan approval, Kiro-style spec-first):
while the agent runs autonomously the user is absent, and pushing the PRD/design to the branch
first gives the user a "mid-course correction point". The user can judge the direction from the
first few commits of the PR without waiting for the full implementation. It also leaves a
deterministic anchor for resuming after an interruption.
