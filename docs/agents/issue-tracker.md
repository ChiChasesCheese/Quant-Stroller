# Issue tracker: beads (`bd`)

Open work for this repo lives in **beads** — the CLI `bd`, this project's single source of
truth for open tickets (status, claim, dependency graph). GitHub is used for **code review
(PRs)**, not for issue tracking; the ledger (`research/ledger/`) holds numbers and
research-log/ideas hold narrative. Never recreate markdown checkbox tickets under
`research/backlog/*.md` — those are retired and gitignored.

The matt-pocock engineering skills (`to-tickets`, `triage`, `to-spec`, `qa`, `wayfinder`)
map their generic issue-tracker operations onto `bd` as follows.

## Conventions

- **Create an issue**: `bd create --title "..." --description "..." [--type task|bug|feature] [-p 0..3]`.
  For a quick capture that prints only the new id: `bd q "..."`.
- **Read an issue**: `bd show <id>` (add `--json` for machine-readable output).
- **List issues**: `bd list --status open --json`, or the frontier query `bd ready --json`
  (open, unblocked, unclaimed). Filter with `bd query` for richer selection.
- **Comment on an issue**: `bd comment <id> "..."` (or `bd note <id> "..."` to append a note).
- **Apply / remove labels**: `bd label add <id> <label>` / `bd label rm <id> <label>`
  (`bd tag <id> <label>` is the add shorthand). Triage roles are label strings — see
  `triage-labels.md`.
- **Claim / assign**: `bd update <id> --claim` (assigns to the current worker) or
  `bd assign <id> <who>`.
- **Close**: `bd close <id> --reason "..."`. Reopen with `bd reopen <id>`.
- **After a state change others depend on**: `bd dolt push` to sync the shared graph, and
  refresh the fallback mirror with `scripts/refresh_ticket_mirror.sh` (bd = status/claim SoT; the jsonl is a
  read-only mirror for tooling).

Issue ids in this repo are prefixed (e.g. `qs-v0j`, `qs-p45`). A bare number is not enough —
use the full id.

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
- **Blocking**: use native dependencies — `bd link <child> --blocked-by <blocker>` (or
  `bd dep add`). A bead is unblocked when every blocker is closed; `bd ready` already excludes
  blocked beads, so it is the live gate.
- **Frontier query**: `bd ready --json` scoped to the map's children — open, unblocked,
  unclaimed; first in map order wins.
- **Claim**: `bd update <id> --claim` — the session's first write.
- **Resolve**: `bd comment <id> "<answer>"`, then `bd close <id> --reason "..."`, then append a
  context pointer (gist + link) to the map's Decisions-so-far, and `bd dolt push`.
