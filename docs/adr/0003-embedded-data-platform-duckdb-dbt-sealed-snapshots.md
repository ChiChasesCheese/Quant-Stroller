# Data platform: DuckDB warehouse + dbt transforms + sealed snapshots, one-shot orchestration (no DB server, no resident daemon)

2026-07-12. After the contract layer landed (#210, unrelated to this ADR: `config/data_contracts`
+ the reality reconciliation scan), the next gap is **transformation and orchestration**. Today
raw→bars→panel are **Python views computed on read**, ingest **triggers nothing** downstream,
derived data has no schema tests, and there is no history / rollback / lock. The ask is: "when
data is pulled in, automatically trigger cleaning → derived views, with a clear schema,
rollback, and a test DB, done the most standard industry way".

This ADR fixes the architectural direction. Implementation is phased (this round delivers only
the ADR plus one working thin slice).

## Decision

**Adopt the embedded version of the "modern data stack"**: promote the existing DuckDB to be the
warehouse, let dbt own transformation, keep orchestration one-shot/imperative, and use sealed
snapshots for history/rollback. The core constraint: **zero resident services and zero pollution
of the host on the borrowed fornax** (global hard rule), and no over-engineering for a <$0.5M
propshop.

### 1. DuckDB = the warehouse, and also the test warehouse

DuckDB (already a dependency, `duckdb>=1.0`) is an embedded OLAP engine: it reads parquet
directly, supports SQL views, and needs zero service operations. **No DB server** (Postgres/MySQL):
that would mean a resident process on a borrowed machine, which violates the hard rule and is a
burden at our scale. The nicest property of DuckDB is that **production and test use the same
engine**: a test is just `duckdb.connect()` on a temp file, loaded with fixtures, running the
same models. "Well tested with a testing DB dependency" needs docker-launched databases in other
stacks; here it is zero external dependencies and runs in seconds in CI.

### 2. dbt-duckdb = the transformation layer (raw→staging→bars→panel as SQL models)

`raw→bars→panel` moves from Python computed on read to a **declarative dbt SQL DAG**: one model
per stage, with `schema.yml` tests (unique/not-null/accepted values/relationships/freshness),
a lineage graph, incremental materialization, and docs. "Call a view to get derived data" is
literally a dbt model. dbt lives in an **isolated, standalone `warehouse/` uv project** (its own
`pyproject.toml` + `uv.lock`, following qlib_lab's one-way isolation: `src/quant` has zero dbt
dependency, the main env does not install dbt, and removal = delete `warehouse/` plus one CI
job). **Why not a `[warehouse]` extra in the main env**: dbt-core drags in bumps to the shared
toolchain (mypy/protobuf etc.); putting it in the root lockfile once silently upgraded mypy and
broke unrelated strict checks. A separate lockfile is the only clean isolation. The contract
layer (`config/data_contracts`) and dbt `sources` converge: the contract declares the sources,
and dbt sources reference the same datasets.

### 3. Orchestration = one-shot / imperative, no resident daemon

**Key decision (a direct answer to "stop once the pull is done"): no resident orchestrator.**
The resident daemons of Dagster/Prefect exist for **unattended scheduling + sensor polling**.
We only work interactively during development and want "pull → do the work → exit". So:

- The core loop needs neither Dagster nor Prefect: **dbt brings its own DAG + selective
  rebuild**: `dbt build --select cn.price+` rebuilds only cn.price and its downstream. One-shot,
  exits when done.
- The entry point `quant pipeline run <dataset>` chains: `incremental ingest → contract validate
  (stop if the gate fails) → dbt build --select <dataset>+ → dbt test → seal`. One command, stops
  when done.
- Prefect (already present as `quant.scheduler.flows`) is added only if **unattended scheduling**
  is ever needed; even then cron + this one-shot entry point is enough, with no daemon.

### 4. history / rollback / lock = sealed snapshots

The core idea of the industry `_SUCCESS` marker (Spark) / commit log (Delta/Iceberg), hand-rolled
minimally:

- raw partitions are **immutable + append-only**.
- A batch whose ingest+validate passes writes a seal manifest `_sealed.json` (batch id / time /
  row count / checksum / contract verdict). Downstream **reads only sealed** partitions; this is
  the "lock".
- **Rollback** = a `CURRENT` pointer pointing back to the previous seal; derived tables are
  rebuilt from the sealed raw (derived data can always be rebuilt from raw).
- If row-level time travel is truly needed, adopt **Iceberg** (it is this scheme formalized);
  YAGNI for now.

## Why not ...

- **A Postgres/MySQL server**: a resident process pollutes the borrowed host, needs operations,
  and is overkill for a single-machine propshop. Embedded DuckDB covers every need.
- **A resident Dagster/Prefect daemon**: built for unattended operation; we run one-shot during
  development and stop, and dbt's DAG already gives selective rebuild. Revisit when there is a
  real unattended-scheduling need.
- **Apache Iceberg (now)**: real time travel/ACID, but heavy engineering for the current research
  stage; sealed snapshots cover lock/rollback first, and Iceberg is left as later formalization.
- **Databricks medallion (bronze/silver/gold)**: same reason as ADR-0002. raw/bars/panel are
  already this repo's domain nouns, so no new jargon.
- **A one-shot big rewrite**: phased instead. This ADR plus a thin-slice validation, then migrate
  dataset by dataset; the read-time Python views and dbt models can coexist during the
  transition.

## Consequences

- A new **standalone `warehouse/` uv project** (its own `pyproject.toml` + `uv.lock`; `dbt-duckdb`
  resolves only there) plus one isolated CI job (modeled on qlib-lab, `working-directory:
  warehouse` + its own `uv sync`); the main env and the root lockfile contain no dbt.
- Thin slice (this round): `cn.price` source → `stg_cn_price` (cleaning: drop paused, true
  return from pre_close) → `bars_cn` (adjusted) + schema tests, run end to end with a temporary
  DuckDB as the test warehouse, serving as the migration template.
- Sealed snapshots (`quant.data.snapshot`: `seal` / `current` / `rollback`) and the `quant
  pipeline run` entry point are later phases; the ADR fixes the contract and implementation is
  phased.
- The contract layer and dbt sources converge (one declaration of dataset provenance), not two
  sets.
- The physical data root and the fornax archiver are unchanged; the orchestration entry point
  runs one-shot locally/on fornax and introduces no resident service.
