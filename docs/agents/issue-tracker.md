# Issue tracker: beads (`bd`)

Open work for this repo lives in **beads** — the CLI `bd`, this project's single source of
truth for open tickets (status, claim, dependency graph). GitHub is used for **code review
(PRs)**, not for issue tracking; the ledger (canonical `$QUANT_LEDGER`, default
`~/.quant/ledger`, ADR-0009; the repo only carries the derived `research/ledger_snapshot.parquet`)
holds numbers and research-log/ideas hold narrative. Never recreate markdown checkbox tickets under
`research/backlog/*.md` — those are retired and gitignored.

The matt-pocock engineering skills (`to-tickets`, `triage`, `to-spec`, `qa`, `wayfinder`)
map their generic issue-tracker operations onto `bd` as follows.

## Conventions

- **Create an issue**: `bd create --title "..." --description "..." [--type task|bug|feature] [-p 0..4]`.
  For a quick capture that prints only the new id: `bd q "..."`.
- **Read an issue**: `bd show <id>` (add `--json` for machine-readable output).
- **List issues**: `bd list --status open --json`, or the frontier query `bd ready --json`
  (open, unblocked, unclaimed). Filter with `bd query` for richer selection.
- **Comment on an issue**: `bd comment <id> "..."` (or `bd note <id> "..."` to append a note).
- **Apply / remove labels**: `bd label add <id> <label>` / `bd label remove <id> <label>`
  (`bd tag <id> <label>` is the add shorthand). Triage roles are label strings — see
  `triage-labels.md`.
- **Claim / assign**: `bd update <id> --claim` (assigns to the current worker) or
  `bd assign <id> <who>`.
- **Close**: `bd close <id> --reason "..."`. Reopen with `bd reopen <id>`.
- **After a state change others depend on**: `bd dolt push` to sync the shared graph. Before
  publishing the docs site, refresh the fallback mirror with `scripts/refresh_ticket_mirror.sh` (bd =
  status/claim SoT and is read live at docs build time; `research/backlog/tickets.jsonl` is only the
  read-only mirror for bd-less cloud builds).

Issue ids in this repo are prefixed (e.g. `qs-v0j`, `qs-p45`). A bare number is not enough —
use the full id.

## Agent identity (`created_by` / actor)

Beads stamps `created_by` at create time from the **actor chain** (not mutable via a
first-class rename):

`bd --actor` → `$BEADS_ACTOR` → deprecated `$BD_ACTOR` → `git user.name` → `$USER`.

Python filing paths (`quant.scout.backlog.file_ticket`, triage accept, `quant.review.coord`)
inject `--actor` via `quant.core.bd_cli.run_bd` so cloud sessions do not collapse into a
vague `Cursor Agent` identity.

| Role | Recommended actor | Who sets it |
| --- | --- | --- |
| Cloud Cursor agent (manual `bd create`) | `cursor-cloud` | `export BEADS_ACTOR=cursor-cloud` in the session |
| Local Claude Code / human | git name / email | leave unset (git config) |
| Scout harvest | `scout-harvest` | default in `file_ticket` |
| Scout triage | `scout-triage:<reviewer>` | default in `apply_verdict` |
| Review findings | `review-coord` | default in `file_findings` |

**Title rules:** outcome-first; Chinese OK; ASCII `:` (not the fullwidth colon); do **not** put
the agent name in the title. Batch prefixes only: `coverage-gap:`, `docs:`, `review pr#N:`.

**Labels (required on create):** `module:<name>`, `type:eng|research|docs`, plus origin when
applicable (`origin:scout|review|agent|maintenance`). Optional: `group:<epic-group>`,
`family:<name>`, `skill:<skill>`.

**Do not** overload `assignee` with slot tags like `fanout-*` unless a real claim lease is
intended — use a label (`worker:fanout`) instead. Historical `created_by` values are audit
trail; fix forward with actor, do not rewrite history.

## When a skill says "publish to the issue tracker"

Create a bead: `bd create ...` (or `bd q "..."` for a stub), then flesh out the description and
set `-p`/`--type`. Prefer one bead per implementation ticket; keep specs/PRDs as the bead
description or a linked research-log entry, not as a new markdown checkbox file.

## When a skill says "fetch the relevant ticket"

`bd show <id>` (the user normally passes the id). Use `bd search "<text>"` or
`bd find-duplicates` first if you only have a description, to avoid filing a duplicate.

## Wayfinding operations

Used by `/wayfinder`. beads has first-class dependencies and a native frontier query, so the
map/child/blocking model maps directly onto the bead graph — no task-list emulation needed.

- **Map**: a parent bead holding the Notes / Decisions-so-far / Fog body. Label it
  `wayfinder:map`. Children attach as child beads (`bd create ... --parent <map>`, inspected
  with `bd children <map>`).
- **Child ticket**: a bead linked to the map as a child. Record its type with a
  `wayfinder:<type>` label (`research` / `prototype` / `grilling` / `task`). On claim, assign
  it to the driving worker (`bd update <id> --claim`).
- **Blocking**: use native dependencies — `bd link <child> <blocker>` (the second id blocks
  the first; shorthand for `bd dep add <child> <blocker>`). A bead is unblocked when every blocker is closed; `bd ready` already excludes
  blocked beads, so it is the live gate.
- **Frontier query**: `bd ready --json` scoped to the map's children — open, unblocked,
  unclaimed; first in map order wins.
- **Claim**: `bd update <id> --claim` — the session's first write.
- **Resolve**: `bd comment <id> "<answer>"`, then `bd close <id> --reason "..."`, then append a
  context pointer (gist + link) to the map's Decisions-so-far, and `bd dolt push`.
