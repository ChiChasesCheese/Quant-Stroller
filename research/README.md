# research/ structure standard: three zones for code / data / docs

`research/` is a **folder** (the research workspace under the repo root), not a branch. It is a
first-class citizen of main: research code, data, and docs are all extended here, as long as the
zoning and write discipline on this page are respected.

## The three zones

### Code zone (`research/*.py`, flat)

Re-runnable research scripts: battery / sweep / probe / e2e / factory. Named `<direction>_<type>.py`
(e.g. `library_battery.py`, `alpha2026_sweep.py`, `cn_pead_zz1000_e2e.py`).

Hard requirements: **idempotent** (the ledger dedupes by exp_id, a rerun only fills the gaps), a
docstring carrying its own usage and an honest n_trials note, and no library code (reusable logic
goes into `src/quant`, scripts only orchestrate). The layering discipline is enforced in CI by
`tests/data/test_layer_discipline.py` (only the data layer may touch raw paths).

Two subdirectories of the code zone (since 2026-08-16, qs-6yyk.11;
`tests/architecture/test_research_imports_resolve.py` statically checks that every `quant.*` import
in `research/**/*.py` resolves, including these two):

| Directory | Contents | Discipline |
|---|---|---|
| `archive/` | e2e / probe / demo scripts that have a verdict and no active consumer (the verdict is in the ledger; the script is kept only for reproducibility). Condition for entering: a repo-wide `rg -w` finds only historical references (changelog / tickets mirror). No longer iterated; to revive one, move it back to the root | append-only; a script with zero references at the root and **no verdict, no sibling artifacts** is not archived, it is deleted |
| `probes/` | provenance scripts: the cost_profiles measurements (`adhoc_measure_*.py` → `market_data/reference/cost_profiles.csv`, referenced by `core/cost_model.py`), the qs-3jxz timestamp probe (`.py` + `.json/.txt` receipts), baseline rebuild | named in `src/` / `tests/` docstrings → **must not be deleted**; a move must update the references in sync (probe `test_qs_6yyk_11` guards this) |

There are also several **subdirectories with code** (also covered by the import static check above):
`pods/` (alpha fleet, one `pod<ID>_<name>/` per pod, a self-contained `eval.py` + report; `_shared/`
holds fetch/event helpers shared between pods; structure per `fleet/POD_BRIEF.md`), `strategies/`
(the portfolio-strategy zoo retired from `src` in qs-6yyk.14, `REGISTRY` → `run_manifest.py`), and
directories grouped by campaign (`crisis/`, `factor_timing_nagel/`, `scout_labs/` …; where there is a
README, it governs).

`logs/` **holds no code**: it is local run output, entirely ignored by `.gitignore`, with only the
receipt allowlist in `logs/README.md` tracked.

### Data zone (subdirectories, machine-written)

| Directory | Contents | Written by | git |
|---|---|---|---|
| `ledger_snapshot.parquet` | the **derived single-file snapshot** of experiment verdicts. The canonical ledger (one file per exp_id, append-only) lives outside the worktree in `$QUANT_LEDGER` (default `~/.quant/ledger`, ADR-0009); the old `research/ledger/` is gitignored | `scripts/refresh_ledger_mirror.py` (battery/sweep write the canonical ledger) | **committed** (gitignore allowlist) |
| `ideas/` | idea funnel event log (ADR-0005): `raw/<idea_id>.json` + `verdicts/` review verdicts + `reconcile/` mappings, one immutable file per idea | `quant scout-harvest` / `triage-apply` / `triage-reconcile` | **committed** |
| `insights/` | daily Scout insights `YYYY-MM-DD.json` (six-tier methodology, idempotent by title) | `quant insights` CLI / cloud routine / `post_insight` | **committed** |
| `video_scout/` | collection/tiering/distillation archive of video-source scout (see its README) | `quant scout-video` / `video-insights` + agent distillation | **committed** |
| `catalog/` | snapshot of the factor catalog **entities** (`entries.csv`+`meta.json`, no verdicts, see below) | `research/export_catalog.py` (needs the `alphas` extra installed for the full set) | **committed** |
| `vault/` | factor-object showcase (a git slice of quant.vault) | qlib lab / battery | **committed** (working objects stay in `/artifacts/`, ignored) |
| `fleet/` | the alpha fleet's PM charter `CHARTER.md`, pod contract `POD_BRIEF.md`, topic pool `SCOUT.md`, per-tick log `LOG.md` | `scripts/fleet_tick.sh` on chi-mini (LaunchAgent) and by hand | **committed** (verdicts still go only to the ledger; the log carries narrative only) |
| `paper_track/` | deployment-line reconcile summary + target positions | paper-track loop | committed (equity.csv is regenerable, ignored) |
| root `*.json` | seeds/candidates (`alpha2026_candidates.json`, `alpha_seeds_*.json`) | scout distillation rounds | committed (the catalog picks them up automatically) |
| `logs/`, `data_cache/` | local run output | each script | **not committed** (except the few receipts on the `logs/README.md` allowlist) |

**`catalog/` stores only entities, never verdicts**: a factor's formula/tags/provenance needs the
`alphas` extra (ta_cn/ta/tsfresh) to enumerate in full, and is worth persisting for hosts without
that extra (docs-site builds, some web deployments) to read; but verdicts (status/Sharpe) come from
`ledger/`, with new battery results written to the ledger every day, so readers must **read and join
fresh every time** (`quant.alpha.catalog.load_or_build_entries_table` + `join_ledger_status`):
welding verdicts into the snapshot would make the docs site show conclusions that are days stale.

### Docs zone (`research/*.md` + `meta/` + `rejected/`)

Campaign/round reports (`factor_catalog_campaign.md`, `alpha_zoo_cn.md`, `alpha2026_report.md`),
`meta/` (methodology reflections), `rejected/` (death certificates for falsified directions). **Open
tickets are not in markdown**: use `bd ready`; the audit mirror is `backlog/tickets.jsonl` (the docs
site renders the board automatically). The old `BACKLOG.md` / `backlog/*.md` narrative pages were
retired and gitignored on 2026-07-18. The docs site is built from `docs/`; research docs are
referenced by code path and do not enter the mkdocs nav.

## Write discipline (who may write where, PR or direct push)

- **Data zone = may push directly to main** (user ruling 2026-07-09): small, textual, idempotent
  machine archives that cannot break CI (insights JSON, ideas JSON, ledger snapshot, seed JSON) are
  committed straight to main by the routine/script, with a `git pull --rebase` retry guard, never
  force-pushed, and the commit contains only data-zone files. The cloud routine
  `daily-scout-insights` (daily 01:30 UTC) is this pattern.
- **Code zone + docs zone = via PR**: branch → CI all green → rebase-merge (linear history);
  docs-only / research-md-only PRs may be self-merged by the originating agent per the CLAUDE.md
  convention.
- **Binaries stay out of git** (the parquet allowlist is only `ledger_snapshot.parquet` and
  `vault/`); large objects stay on fornax `~/workspace/zc/quant/artifacts`.
- Concurrent multi-session work: before starting, `git fetch` + `bd ready` / `bd update --claim`;
  the data zone is naturally disjoint by filename (one file per exp_id / date), which is the
  structural precondition for allowing direct pushes.

## Principle for extending main

Research output should land on main as far as possible (rather than stay on branches/local): verdicts
into the ledger, objects into the vault, insights into insights, conclusions into md. **Every
shovelful is archived**, so any session/frontend can see the full research state from main. The one
exception: half-finished rounds in exploration (experiment branches with a temporary ledger) by
convention do not land on main, and land as verdict + report once they converge.
