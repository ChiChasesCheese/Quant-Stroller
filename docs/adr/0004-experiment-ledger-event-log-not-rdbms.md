# The experiment ledger stays a parquet-per-run event log and does not move to an RDBMS; the scoreboard is a derived projection

2026-07-14. Someone asked whether the experiment ledger (currently **223 parquet files, 1 row
each, 2.2 MB total**; one file per run, a full `load_ledger` glob, and DuckDB `union_by_name`)
is "hard to maintain and query" and should become a database. This ADR records **why we
deliberately do not migrate**, so the next session does not have to ask again, and generalizes
the judgment into a principle across subsystems.

## Decision

**The ledger stays an append-only, parquet-per-run structure. It does not move to a relational
database or a single mutable store.** Two layers are distinguished explicitly:

- **ledger = immutable event log (write model)**: one `run_experiment` appends one immutable
  file `research/ledger/{exp_id}.parquet`, landed with an atomic `os.replace`
  (`src/quant/experiment/ledger.py:22-24`). This is the **sole source of truth** for verdict
  numbers.
- **scoreboard / family_history / cum_trials / DSR = derived projections (read model)**:
  aggregates/rankings/cumulative counts computed on top of the log (`ledger.py:39-78,162-217`).
  They are **not a source of truth**; at current scale a full recompute on every read is fine.
  If they get heavy, materialize them as a derived mart with ADR-0003's DuckDB+dbt, and leave
  **the storage form of the underlying event log untouched**.

The perceived "hard to maintain" does **not come from the storage format; it comes from semantic
consistency**: family aliases (`mvt_mom ≡ macro_vol_target_momentum` inflating the scoreboard,
ticket `qs-dgj`), referential integrity across the three stores (ticket `qs-p5y`), and schema
drift (legacy rows missing columns, backstopped by `union_by_name`). These are solved with
**validation + one canonical family registry + a write-time schema contract**, and have **nothing
to do with the medium they sit on**. Switching to a DB cures none of them (a DB will not merge
aliases for you).

## Why not ...

- **Postgres/MySQL/any DB server**: same as ADR-0003. A resident process pollutes the borrowed
  fornax, needs operations, and is overkill for a <$0.5M single-machine propshop. Also, a full
  scan of 223 rows takes microseconds, so the query time saved is about zero (the backlog has
  **no ticket saying "ledger is slow"**). Net negative.
- **A single mutable parquet / a single SQLite store**: it would **invite write contention**.
  Today each worker writes its own one immutable file plus an atomic rename, which is **free
  lock-free parallel writes**: fornax and local each write their own, idempotently push straight
  to git main, and readers never see a half-written file. Merging into one mutable file or one
  database loses this property.
- **Materializing the scoreboard as a mart now**: YAGNI. A pandas groupby over 223 rows is
  instant. Do it when the scoreboard segments / factor-report join / the three web dashboards
  are all repeatedly globbing thousands of files, and when we do, **add only a derived mart and
  leave the write path alone**.

**Benchmark against hedge-fund level**: even a giant like Man Group does not keep research data
in an RDBMS. Its in-house ArcticDB is a **versioned columnar layer** over object storage
(parquet), and it **explicitly gives up isolation** in exchange for agility in parallel writes.
The threshold that triggers "we need to build our own DB layer" is **billion- to trillion-row/day
ticks and thousands of concurrent researchers**; we are 6 to 9 orders of magnitude short. The
industry form is already **immutable log + derived views**, not a mutable relational database,
and parquet-per-run already sits naturally in that form.

## Generalization: write model = immutable event log / read model = derived projection

This judgment is not limited to the ledger. After a repo-wide survey, the comparison on the same
axis:

- **Positive isomorphs (already the right form)**: `vault` (one immutable directory per object
  with parquet/meta, writes refused on id collision, `src/quant/vault.py:113-119`),
  `papertrack` (a reproducible projection from deterministic replay, rewrites are byte-identical,
  `src/quant/papertrack/track.py:181-182`), and the `macro store` and `sp500 PIT` constituents
  (a revisable/static fact source + derived read-time masks, `data/macro/store.py:50-66`,
  `data/universe.py:47-52`).
- **A positive template for projection materialization**: `factor catalog`
  (`src/quant/alpha/catalog.py:463-482`) materializes the expensive build snapshot
  (`research/catalog/`), but **the ledger-status verdict is never baked into the snapshot and is
  joined live on every read** (`catalog.py:471-475`). This is the end state the scoreboard should
  match when it eventually "should be materialized": materialize the stable part, recompute the
  volatile verdict on each read.
- **Counter-examples (violating the same principle)**:
  - The `insights` six-bucket archive (`src/quant/scout/insights.py:242-263`): one file **per
    day** + read-modify-write of the whole file, so concurrent writes lose updates. An event
    stream that should be append-only uses a mutable single file, only at "per day" granularity,
    and a single-writer cron currently masks it. It contrasts with the ledger's per-run
    immutable files.
  - `research/backlog/tickets.jsonl`: a projection derived from beads (dolt) was frozen into a
    one-shot committed mirror with no sync back, so later dolt changes inevitably make it drift
    (fortunately it is already correctly **labelled a "mirror" rather than a source of truth**,
    `research/backlog/README.md:24-25`).

The principle in one sentence: **first ask "is this the source of truth or a projection of it?"
Make the source of truth immutable, append-only, one record per file (lock-free parallel, can be
pushed to main). Do not persist a projection as a source of truth, and do not treat a full-table
recompute on every read as a given; when it gets heavy, materialize it with ADR-0003's dbt mart.
Semantic consistency (aliases/references/schema) is a validation problem, never a storage problem
of the "we should use a DB" kind.**

## Consequences

- The ledger write path and the flat `research/ledger/*.parquet` layout are **unchanged**.
- The CONTEXT.md glossary adds the distinction between **ledger = append-only event log (write
  model)** and the new **scoreboard/family_history = derived projection (read model)**.
- The ledger's semantic consistency goes through `qs-dgj` (family alias normalization) / `qs-p5y`
  (three-store reference gate) + a write-time schema contract, **not through migrating storage**.
- If the scoreboard's read side gets heavy in the future, it lands as **a derived mart of ADR-0003's
  `warehouse/`** (with `research/ledger/*.parquet` as the dbt source, materializing
  cum_trials/DSR/alias normalization), following the factor catalog's snapshot pattern; **the
  write path still does not move**.
- The survey found the write contention of `insights`' per-day mutable single file (class C),
  which is an independent candidate outside this ADR's scope, left as a backlog topic (changing
  the granularity to per-item immutable appends removes the contention), and is not handled this
  round.
