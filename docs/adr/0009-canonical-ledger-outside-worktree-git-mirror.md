# The canonical ledger lives outside the worktree; git keeps only a derived snapshot

2026-07-26. Extends [ADR-0004](0004-experiment-ledger-event-log-not-rdbms.md) (ledger =
immutable event log, no move to an RDBMS). **The write model does not change by one character**;
what changes is the **location** and the **type**. Ticket `qs-ldg`, spec
`docs/superpowers/specs/2026-07-26-ledger-canonical-location-design.md`.

## Decision

1. **The canonical ledger lives outside the git worktree**: `$QUANT_LEDGER`, defaulting to
   `~/.quant/ledger`. One per machine, shared by all worktrees / sessions; `git clean` cannot
   wipe it.
2. **Git keeps only a derived single-file snapshot** `research/ledger_snapshot.parquet`, for
   **cloud read-only consumers** (the web console scoreboard / factor-catalog and the docs-site
   build, where there is no `~/`). It is refreshed by `scripts/refresh_ledger_mirror.py`.
3. **`LedgerRoot` types "which ledger"**: `canonical()` / `scratch(path)`; a bare `Path` is
   always **treated as scratch** (the conservative direction). Every row is stamped with
   `ledger_scope`.
4. **Never-lenient**: a sandbox ledger's `family_history` **also reads the canonical ledger**, so
   switching root never buys cheaper multiple-testing charges; the reverse direction (a sandbox
   search counting toward the future) must be an explicit `promote_scratch`.

## Why (this is not a "storage format" problem)

Someone asked: should the ledger go into a database? Different worktrees/sessions clash, and git
is a mess. ADR-0004 already argued against moving to an RDBMS and its reasons still stand
(immutable parquet-per-run + atomic rename = free **lock-free parallel writes**; a full scan of
374 rows takes microseconds; the borrowed fornax cannot run resident services). **But those
pain points are real, and ADR-0004 did not cover them.**

The 2026-07-24/26 batch run is living evidence: one round passed the gate 197 times, and the
canonical ledger received only 49 entries; 104 stayed in fornax `bscratch/`; the 33 from zz1000
were written to `research/logs/` (gitignored scratch) and **were wiped out by the CI runner's
`git clean`**; meanwhile 374 parquet files were committed into the code repo.

**What is decisive is that this is a correctness problem.** `family_history` →
`_cumulative_trials` uses the ledger history to compute the **honest cumulative DSR charge**.
Once the ledger is fragmented, earlier trials of the same family are invisible to future runs →
**DSR is silently under-charged**: the same class of disaster as `qs-ctdi`, only this time it
gets in through a hole in **storage topology** rather than a hole in code. We already closed it
off once at the type level (`HonestTrials` can only be minted by `charge_batch`), yet left it
open at the **free parameter** `ledger_root: Path` (219 call sites, written in assorted ways).

## The shape comes from the repo's own proven precedent

beads: `dolt` is the SoT, `research/backlog/tickets.jsonl` is a **git mirror for cloud builds to
read**, refreshed by `scripts/refresh_ticket_mirror.sh`. The ledger is fully isomorphic:
**an off-repo SoT + an in-repo derived mirror**. This is also exactly the industry form that
ADR-0004 pointed to when citing Man Group's ArcticDB (immutable parquet on object storage +
derived views). We were **already in this form**, just in the wrong place.

## Why not ...

- **RDBMS / SQLite / a single mutable store**: already rejected by ADR-0004. It would invite
  write contention and lose lock-free parallel writes.
- **ArcticDB**: designed for billions to trillions of rows; we have 374 rows / 45 KB, 6 to 9
  orders of magnitude apart. Adopting it would **replace the write model** in exchange for a
  dependency, while the backlog has no performance ticket. What it proves is the **form**, not an
  implementation to copy.
- **Dolt** (already used for beads): mutable tables + merge semantics, the right tool for mutable
  ticket state; an append-only immutable log **needs no merge**, and layering it on would only
  lose lock-free parallel writes.
- **Keep it in git**: that is the source of the git mess and the `git clean` incident.

## Consequences / trade-offs

- **Lost**: `git log` no longer directly traces the history of each row's verdict (the snapshot
  is aggregated). Acceptable: the traceability of a verdict comes from the immutable `exp_id`
  file itself + provenance fields, not from git history.
- **One extra step**: run `refresh_ledger_mirror.py` before publishing (the same convention as
  the beads mirror).
- **Tests must be hermetic**: never-lenient cross-ledger reads mean tests would read the
  developer's real canonical ledger, so `tests/conftest.py` gets an autouse fixture pointing
  `$QUANT_LEDGER` at tmp. **This is itself a bug fix**: a test suite that can read the
  developer's home directory is wrong regardless.
- **The migration is reversible**: `scripts/migrate_ledger.py` only **copies** (originals stay on
  disk) + `git rm --cached` (does not delete from disk).

## Follow-up (seam left in place, out of scope for this round)

A cross-machine durability layer: files are immutable and content-named → `rsync` never
conflicts and needs no merge. Object storage (R2/S3, zero egress) is a later adapter on the same
seam.

### Correction (qs-kuuy.8, 2026-07-27): "never conflicts" in the previous paragraph is wrong

When cross-machine sync landed, we first checked this premise, and **it does not hold**: the
write path has two places that make the same `exp_id` differ across two machines:

1. `ledger.record()` stamps `ledger_scope` by the **root passed in** (not by the experiment), so
   one batch run writes two different `ledger_scope` values under the local canonical / fornax
   scratch;
2. `search._record_plateau()` **rewrites an existing `exp_id`**, appending sweep-level columns.
   So a ledger file is "written once per batch run" and is **not immutable**; the machine that
   ran the sweep holds a strictly richer row.

This is not academic: once the premise fails, `rsync --ignore-existing` is not "avoiding
conflicts" but **silently adjudicating conflicts by arrival order**, dropping a verdict. That is
exactly the failure mode cumulative DSR charging can least afford (the same class as qs-ldg,
only the replication path instead of the storage topology).

So sync lands in `quant.experiment.ledger_sync`: **compare content, not bytes** (parquet bytes
vary with the writer version). `ledger_scope` is classed as provenance (reported separately and
not counted as a conflict, because `promote_scratch` already leaves scratch-stamped rows in the
canonical directory); any other disagreement = a real conflict → **keep both** (the peer's copy
goes into a `_conflicts/` subdirectory that `load_ledger`'s non-recursive glob cannot see, so a
duplicate `exp_id` never inflates `n_runs` or the charge) + alert + non-zero exit, for a human to
adjudicate. In `scripts/sync_ledger.sh`, rsync only does transport.
