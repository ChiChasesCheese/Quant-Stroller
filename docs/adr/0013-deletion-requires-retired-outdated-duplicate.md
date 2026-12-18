# ADR-0013 · Deletion must prove RETIRED / OUTDATED / DUPLICATE; static zero importers is not a reason to delete

- Status: Ruled (2026-08-18, user ruling; written up 2026-08-20)
- Background ticket: epic `qs-6yyk` (codebase shrink 2026-08); the record of the criterion
  correction is in `docs/superpowers/specs/2026-08-16-codebase-shrink-plan.md`, section
  "2026-08-18 criterion correction"

## Context

The 2026-08 shrink campaign originally used "static zero consumers" as the deletion criterion:
AST importer count (src/tests/research/scripts) + ledger family literals + a runtime-load probe
from production entry points. By that yardstick, 18 PRs at one point deleted/migrated about
20,000 lines.

The user pointed out the blind spot of this criterion and asked for a re-review: **a great deal
of work in this repo is done by agents on the spot: `import` a tool module, get a result, leave
no code behind.** This kind of use is not in the importer graph, not in the ledger, and not in
the CLI registry; static "zero consumers" therefore systematically misjudges **capability tools**
as dead code. After the re-review about 54% of the "deleted volume" was restored; the module map
generated afterwards (`docs/architecture/module-map.md`) confirmed the scale: of 480 modules,
**324 (68%)** are `tool` modules with zero cross-package importers but with tests/role
descriptions.

## Ruling

Deleting or moving out of the `quant.*` namespace must prove membership in one of three classes
(evidence accompanies the PR, with a probe per ADR-0012):

| Class | Criterion | Example |
| --- | --- | --- |
| **RETIRED** | An ADR/doc has judged it retired; the engine/data source it depends on is dead; it has been wholly replaced by another implementation | `data.feed` (ADR-0008 hands it to Nautilus DataClient), `positions.py` (ADR-0010 parallel abstraction) |
| **OUTDATED** | Points at dead infrastructure; a one-off migration/seed task has completed | `intraday-accumulate` (EODHD already 401), `migrate_ledger.py` |
| **DUPLICATE** | The same concept exists elsewhere in src, and is numerically equivalent (aligned at atol=0 with the differences table published) | Multiple Sharpe implementations, `yfinance_src` ≡ `yahoo_chart`, bd_cli ×2 |

Counter-rules:

- **"Zero static importers" is never a fourth class of reason.** Zero importers + usable for
  fetching results = **CAPABILITY**: neither deleted nor moved; registering it in the module map
  (role=`tool`) is enough.
- **Moving into `research/` is equivalent to moving out of the namespace** (an agent's
  `from quant.x import` will fail); it applies only to REJECT families and legacy strategies;
  toolbox items (optimizers, execution strategies, panel primitives, probe scripts,
  cross-sectional/forecasting tools) are not moved.
- demo/toy entry points are a gray area: delete by default, but list them separately in the
  PR/report so they are easy to flip back.
- Before deletion, still re-check with `rg -w` + the probe goes red then green (ADR-0012); module
  roles follow `docs/architecture/module-map.md` (`python -m quant.docsgov module-map`, with a CI
  freshness gate).

## Consequences

- Benefit: the capability surface (the agent's on-the-spot toolbox) is no longer collateral
  damage of "cleanup"; deletion decisions have three classes of auditable evidence; the module
  map makes "which ones are tools" explicit, so a new agent no longer guesses from the importer
  graph.
- Cost: src permanently keeps a batch of zero-importer modules (≈68%), and LOC is no longer a
  shrink KPI; the real room for shrinking is only the part the three classes of evidence can
  cover.
- Two PRs retracted by this ADR: #682 (scout social/douyin), #691 (portfolio optimizer zoo); the
  code stays in src.
