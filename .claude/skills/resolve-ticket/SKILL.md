---
name: resolve-ticket
description: One-command ticket-to-merged-PR pipeline. Claim a ticket from beads (bd), then route by ticket type through PRD -> architecture design -> TDD implementation + review -> backtest/e2e verification -> old-vs-new pipeline comparison -> dataviz -> docs + changelog -> PR + close the ticket. Usage /resolve-ticket [qs-ticket-id | module name | ticket keywords | auto]
---

# resolve-ticket: automated pipeline for resolving backlog tickets

End-to-end orchestration that takes one backlog ticket from "beads ticket" to "merged PR +
closed ticket". All discipline comes from existing repo conventions (the five "Backlog ticket
system" rules in CLAUDE.md + the multi-session collaboration discipline, `routine.md`, docsgov;
the operational entry page is `docs/guides/agent-ticket-workflow.md`). This skill only chains
them into a one-command pipeline and adds the best practices that industry auto-resolvers
(SWE-agent / OpenHands / Copilot coding agent / spec-driven dev) have converged on. **Since
2026-07-13 the single source of truth for open tickets is beads (bd)**:
`research/backlog/*.md` holds narrative archives only; adding or editing `- [ ]` status markers
is forbidden.

**Core principles (industry consensus, applied throughout):**
1. **One ticket, one PR, small vertical slices.** Never fix a second ticket in passing within one
   PR (scope creep is the largest category of enterprise agent incidents; the ticket's
   "non-goals" list is the anchor for checking scope in review).
2. **Every step needs a check the agent can run itself.** Tests red then green, CI, e2e; a stage
   with no executable verdict inevitably degrades into "looks done". If verification fails,
   honestly call it a fail; never "mark complete without verifying".
3. **Evidence, not assertions.** Each stage leaves a hard artifact: PRD/design are files,
   verification is a receipt (JSON/table/chart), conclusions go into the ledger/changelog; paste
   test output and receipts in the PR so the next session can pick up from main.
4. **Separate contexts.** Plan, implement, and review each use a clean context; the implementer
   does not grade its own work (/code-review or an independent agent, which will not favor the
   code it just wrote).
5. **Bounded iteration budget.** If the same error survives 2 fixes, stop continuing in the
   polluted context and restart in a fresh context with a better problem description; if
   verification keeps failing, take the honest-fail exit rather than burning budget forever.

## Step 0: Intake -- parse the trigger argument, pick the ticket

| Argument | Behavior |
|---|---|
| `qs-ticket-id` | `bd show qs-xxx` reads the ticket directly (AC/description/narrative anchor/audit trail) |
| `auto` (or empty) | `bd ready --json` (already sorted by priority, naturally excludes claimed/blocked) -> pick one that is "P0/earliest + data reachable + file domain disjoint from in-flight work" |
| module name (e.g. `experiment`) | `bd ready --json`, then filter by label `module:<name>` |
| keywords / raw ticket text | `bd list --json` and search titles; if not found, treat as a new ticket via `bd create` (with `--acceptance` + `-l module:<name>,type:<eng\|research>`) before starting |

**Ticket-quality gate (empirically, merge rate is driven mainly by ticket quality, not agent
capability).** Before starting, confirm the ticket has at least: a problem statement, acceptance
criteria (e.g. "OOS Sharpe >= 0.5 net", "scoreboard gets a new column"), the code/data location it
points at, and non-goals (what is explicitly not done). For a ticket missing acceptance criteria,
the first step is `bd update qs-xxx --acceptance "<criteria>"`, not diving in. Once claimed, a
ticket is a snapshot (bd keeps its own audit trail): raise mid-flight requirement changes in PR
comments rather than editing the ticket to re-scope. The ticket's narrative anchor
(`research/backlog/<module>.md`) is **required reading** before starting: mechanism details,
past verdicts, and pitfalls live there; the ticket holds only a summary.

## Step 1: Collision avoidance and claim (hard rule, from the 2026-07-04 field lesson)

1. `git fetch origin` + list open PRs (GitHub MCP `list_pull_requests`) + `git branch -a`.
2. grep main for a same-named function/test (an equivalent implementation of the same feature
   landing on main first has really happened).
3. `bd update qs-xxx --claim` (atomic, idempotent, leased: it expires automatically if the
   session dies; take over someone else's claim only after it has stalled for >2 weeks, and run
   `bd show` for the audit trail before taking over).
4. Define this ticket's **file domain** and list it in the PRD/design; if it intersects
   in-flight work, switch tickets or wait.

## Step 2: Tiered routing (not every ticket needs the full pipeline)

| Tier | Criterion | Stages to run |
|---|---|---|
| **S** | single file / pure fix / docs ticket | 3->5->7->8 (skip PRD/design; TDD still applies) |
| **M** | single module, multiple files, behavior change | 4 (mini-design)->5->6->7->8 |
| **L** | cross-module / new capability / new data layer / strategy ticket | 3 (PRD)->4 (design)->5->6 (+ old-vs-new comparison)->7->8 |
| **Strategy research ticket** (label `type:research`) | n/a | follow the full `routine.md` discipline; this skill only orchestrates; acceptance criteria follow routine.md's tightened (I)+(II); verdict numbers must be written to the ledger via `run_experiment` (family = the ticket's `family:` label; REJECT is also a legitimate completion) |

Detailed templates and criteria: `references/triage-prd-design.md`

## Steps 3-4: PRD and architecture design

- The PRD goes in `docs/superpowers/specs/YYYY-MM-DD-<name>-prd.md`, the design in
  `...-design.md`, and a multi-phase implementation plan in `docs/superpowers/plans/` (all have
  precedent; templates are in references).
- The design must answer: which ABC/seam (the four extension points) is touched, the file-domain
  list, whether market rules all go through `config/markets/*.yaml` (no hardcoding), and
  terminology aligned with `CONTEXT.md` (the family name is unique).
- **Commit the PRD/design as soon as it is written.** This is the repo version of plan approval:
  in async settings the user can course-correct on the PR midway, rather than seeing the wrong
  direction only after everything is done.

## Step 5: TDD implementation + review

- Vertical-slice TDD (the discipline stated in CLAUDE.md): for each behavior, write a failing
  test first and **watch it go red**, implement minimally and watch it go green, then move to the
  next. Do not write all the tests first and implement afterwards. Test names are the spec; zero
  network and zero real APIs (mock yfinance/ccxt).
- During development run the in-module tests (the `pytest -k` filter in the last column of the
  table in `research/backlog/README.md`, seconds-fast); before committing run the full set:
  `uv run pytest && uv run ruff check . && uv run ruff format . && uv run mypy src`.
- **Review with a fresh context**: /code-review (or an independent reviewer agent); fix per the
  findings before the next step. Details: `references/tdd-review.md`

## Step 6: Verification -- backtest gates / old-vs-new pipeline e2e comparison

- Strategy tickets: `audit_bars` receipt -> `run_experiment` (research gate) ->
  NautilusEngine/`book_e2e` (execution gate) -> `promote` (confirmed = research AND execution)
  -> verdict goes into the ledger.
- **Tickets that change the pipeline/engine/data layer must do a past/new comparison**: freeze the
  same input, run the old path and the new path, align the numbers digit for digit or explain the
  diff to its root cause, and freeze the comparison JSON into `research/` (precedent:
  `book_e2e_framework_compare.json`). Details: `references/verify-backtest-e2e.md`

## Step 7: Dataviz

**For strategy tickets and architecture/pipeline-change tickets, charts are a hard deliverable,
not decoration.** Strategy tickets must include the worst fold and the 2x cost line;
architecture/pipeline tickets must include an old-vs-new comparison chart (equity overlay / diff
attribution). The numeric receipt answers "how much differs", and the chart answers "in which
segment". **Read the dataviz skill before drawing any chart.** Output lands in: research-note
figures / web console reports (if the ticket is itself a reporting capability). Only S tickets
(pure fix/docs tickets with no behavioral numbers to compare) may be exempt. Details:
`references/docs-viz-changelog.md`

## Step 8: Docs + Changelog + PR + write-back (the wrap-up trio; none may be skipped)

1. **docs**: if capability boundaries change -> add an entry to `docs/changelog.md` (in the same
   PR as the code; a hard repo convention); a strategy idea (PASS or REJECT) ->
   `docs/ideas/<name>.md` + mkdocs nav; settled knowledge -> `docs/concepts/`. Gates:
   `uv run python -m quant.docsgov all` + `uv run --extra docs mkdocs build --strict` all green.
2. **The PR is a conversation, not an endpoint** (the systems with the best merge rates closed
   this outer loop): push the branch -> open a draft PR (body carries: ticket link, acceptance
   criteria ticked off one by one, audit/comparison receipts, charts) ->
   `uv run python -m quant.review sync --pr <N> --json` +
   `python -m quant.review merge-gate --pr <N>`
   (`quant.review` / `/consume-review`). **Merge gate = this repo's GitHub Actions CI green.**
   Cursor Bugbot is advisory (quota exhausted / did not run / NEUTRAL must **never** block a
   merge; other agents squash-merge as usual). If there are real human/CI findings, clear the
   inbox where possible, but do not stop work waiting for Bugbot. Code PRs squash+merge (only
   your own session's), docs-only PRs rebase merge.
3. **Close the ticket + sync**: `bd close qs-xxx --reason "PR#N + one-sentence conclusion"`
   (research tickets: the numbers are already in the ledger, so the reason holds only a summary +
   the family name) -> `bd export > research/backlog/tickets.jsonl` -> `bd dolt push` (the mirror
   rides along with this PR or a direct push to the data zone). Write the verdict **narrative**
   (mechanism explanation, pitfalls, revival conditions) into the matching
   `research/backlog/<module>.md` / `done-and-rejected.md` as before: md holds narrative, bd
   holds status; do not mix them. **A fail is also closed and written back** (reason carries
   REJECTED + why + under what conditions a retry is worthwhile): an honest fail is worth more
   than a forced PASS. New gaps found along the way get a new ticket via
   `bd create --deps discovered-from:qs-xxx`, not stuffed into the current PR.

## Failure and interruption handling

- If any stage is stuck (data unreachable, acceptance criteria unreachable, conflict with
  in-flight work), do not force it: push the WIP, note progress in the commit,
  `bd update qs-xxx --append-notes "<where stuck / next step>"`; if there is a concrete blocker,
  `bd dep add qs-xxx --blocked-by <blocking ticket>` (bd ready hides it automatically), otherwise
  release the claim with `--status open` so another session can take it. The next session
  resumes with `bd show`.
- After a session interruption, **resume on the original branch**; do not start over (a ticket
  whose lease expired automatically returns to ready; re-`--claim` before resuming).

## Anti-pattern cheat sheet (top categories of industry incidents, for self-checking)

| Anti-pattern | Countermeasure (where this pipeline hooks in) |
|---|---|
| Grading your own work ("looks done") | Step 6 receipts + fresh-context review; paste evidence, not assertions, in the PR |
| Reward hacking (tests that test the wrong thing / suppressing errors instead of fixing the root cause) | Review must check "does the test test the acceptance criteria"; error suppression is forbidden |
| Scope creep (changing things outside the ticket in passing) | Diff-vs-design file-domain check; the ticket's "non-goals" list |
| Fix loops polluting context | 2 failed fixes -> restart in a fresh context |
| Over-ceremony (16 acceptance criteria on a small ticket) | S/M/L tiering; a diff describable in one sentence jumps straight to Step 5 |
| Over-review (the reviewer is prompted to "always find a gap" -> over-design) | Review reports only findings that affect correctness/acceptance criteria, not style preferences |
| Unreliable verification environment (missing deps -> "verified" on a broken environment) | `uv sync --extra dev...` first; audit_bars before the backtest |
| Automating before it is stable | Run this skill manually until smooth, then consider hooking it to a routine/cron |
