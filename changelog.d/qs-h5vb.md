## 2026-08-21 · Factor id becomes the shared primary key of catalog and ledger (qs-h5vb, #708)

- **New**: `run_experiment(..., factor_ids=[...])`: which catalog factors an experiment is made of
  is written into the ledger row as is (a native parquet list column; old rows read NULL under
  `union_by_name`, round trip verified). It runs through four layers: `run_experiment ->
  precompute_experiment -> PrecomputedExperiment.factor_ids -> finish_experiment -> ledger_row`.
  Cause: `join_ledger_status` already existed and joined live online, but the ledger is named by
  experiment family (`aj_pv_mom_norm`) while the catalog is named by mechanism (`accel+cci`):
  **136 families and 6454 catalog keys intersect in only 9**. What was missing was not wiring but a
  shared primary key. (#708)
- **New**: `catalog.join_ledger_status` first matches by exploding `factor_ids`, then falls back to
  family/id spelling (including the `vault_` prefix). It is built on the **same** pool and the same
  `n_runs` base, so the candidate-pool injection rule (qs-e1nu.23) and the UNDECLARED semantics are
  inherited, not rewritten; the 39 existing catalog tests are the witnesses. The third slice caught
  a real bug: `explode` keeps the source-row label on every child row, so a run declaring two ids
  produced two rows with the same label, `idxmax/.loc` returned two rows and `float()` blew up;
  after `reset_index` each (run, factor) row has its own address. (#708)
- **New**: three live producers wired in: `gate_vault_factor` (it always knew the id and had already
  written it into StrategyMeta, but never passed it to the ledger; `screen_pool` inherits it free
  through `**experiment_kwargs`) and `run_queue` (`alpha.name` is `spec.name` is the catalog id;
  `content_id()` is the experiment hash and deliberately not used). The other `run_experiment`
  callers (promotion/search/commands) gate a strategy and have no single factor to name, so leaving
  it empty is honest, not an omission. (#708)
- **New**: `ledger.backfill_factor_ids(root)`, a one-off migration. The ids of 58 historical
  `vault_*` rows are encoded by the producer in `exp_id` (`<prefix>_<market>_<recipe id>`,
  screen.py:162) and are obtained by dropping two tokens: **recovery, not guessing**; the remaining
  401 strategy rows are left empty. It does not overwrite stamps the producers already wrote, is
  idempotent, and every rewrite goes through the atomic `os.replace` of `record()` and keeps
  `ledger_scope`. `pd.NA` (the real legacy form, which fixtures seeded by `record()` never produce)
  is treated as missing. (#708)
- **Measured (as it is)**: a dry run on a copy of the real snapshot stamps 58/459 rows, and the
  catalog's non-untested count goes **270 -> 270**. **The +0 is a statement, not something hidden**:
  the 48 ids resolvable to the catalog were already matched through the `vault_` prefix fallback.
  The value of the migration is making the primary key explicit data instead of a naming convention
  the join must always remember. Also: the observation "2271 all untested" is an environment
  artifact of **not installing `--extra alphas`** (ta/tsfresh/alpha101/191 are not enumerated) plus
  the snapshot not persisting verdicts in the first place; with it installed the baseline is
  270/1753. (#708)
