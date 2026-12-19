# warehouse — embedded data warehouse (a thin dbt-duckdb slice)

The starting point for landing [ADR-0003](../docs/adr/0003-embedded-data-platform-duckdb-dbt-sealed-snapshots.md):
move `raw → bars → panel` from read-time Python views to **declarative dbt SQL models**,
materialized into **DuckDB** (already a core dependency). **DuckDB is both the production
warehouse and the test warehouse**: a test is just a temporary `.duckdb` file, with no external
service and no docker.

> This directory is a **thin-slice validation**, not a full migration. Currently only the
> `cn.price → stg_cn_price → bars_cn` chain runs end to end, as a template; the other datasets
> are wired in stages.

## Install and run

This directory is a **standalone uv project** (its own `pyproject.toml` + `uv.lock`, modeled on
`qlib_lab/`): dbt-core drags in bumps of mypy/protobuf and other shared tooling, so putting it in
an extra of the main env would pollute the root lockfile and break the unrelated strict mypy run.
So dbt-duckdb **never goes into the main env**; it is resolved separately here.

```bash
cd warehouse
uv sync --extra dev                  # install dbt-duckdb (separate env, main env unaffected)
uv run pytest                        # end-to-end slice test (dbt build into a temporary DuckDB)

# Run dbt directly:
QUANT_WAREHOUSE_DB=/tmp/wh.duckdb uv run dbt build \
  --project-dir . --profiles-dir . \
  --vars '{cn_price_path: fixtures/cn_price_sample.parquet}'
# In production cn_price_path points at the sealed raw partition (see the ADR-0003 sealed
# snapshot); in tests it points at the small synthetic sample under fixtures/.
```

## Layout

```
models/
  staging/
    stg_cn_price.sql   cleaning: drop suspended rows + true returns from pre_close (raw pct_change books an ex-dividend as a crash)
    sources.yml        source declaration (same dataset as config/data_contracts/cn_price.yaml)
  marts/
    bars_cn.sql        canonical adjusted bars: ret + total-return index
    schema.yml         schema tests (not_null ...)
tests/
  assert_ret_in_bounds.sql   singular test: |daily return| > 50% = data-fault signal
fixtures/
  cn_price_sample.parquet    synthetic sample (2 codes x 60 days, with suspended rows) for offline tests
```

## Why it is built this way

- **dbt** gives a lineage graph + incremental materialization + schema tests + docs, and a
  one-shot `dbt build --select cn.price+` rebuilds only the downstream, so **no resident
  orchestration daemon is needed** (see the orchestration decision in ADR-0003).
- **Contract convergence**: the datasets referenced by `sources.yml` declare their origin as
  `config/data_contracts/` (a single source, no second copy).
- **Isolation**: `warehouse/` is a standalone uv project (own lock); `src/quant` has zero dbt
  dependency and the main env does not install dbt. Removal = delete this directory + the CI
  `warehouse` job.

Test: `tests/test_slice.py` runs `dbt build` into a temporary DuckDB and asserts the cleaned row
count plus all schema tests green; CI runs it as an isolated job (`working-directory: warehouse` +
its own `uv sync`), modeled on qlib-lab.
