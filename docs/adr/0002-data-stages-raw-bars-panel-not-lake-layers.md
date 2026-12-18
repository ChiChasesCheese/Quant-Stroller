# Data stages are named raw / bars / panel; "lake" and L0/L1/L2 numbering are retired

2026-07-12. The data pipeline was being described with two mixed informal vocabularies: the code
says **lake** (`lake.py`/`lake_bars`/`LakeSource`), while the docs/CONTEXT.md say **L0/L1/L2
"layer"**. Both have problems:

- **"lake" is a misnomer**: in industry a data lake is a central pool fed by many sources and
  normalized in one place. In this repo `data_lake/` has only one L0 source (EODHD, under
  `raw/eodhd/…`), and CN's jqdata even lives under a different root (`~/dataset/cn_stock`) and
  follows a separate parallel path. "Lake" is a concept, not a physical entity. Only **raw** is
  actually materialized.
- **The L0/L1/L2 numbering is not intuitive**, and "layer" has long competed with the strategy
  stack for the same word (see ADR-0001).

We decided to name the three stages with **nouns** and to retire both "lake" and
"layer/L0/L1/L2" from code and docs entirely:

| Old | New | What it is | Physicality |
|---|---|---|---|
| L0 / lake | **raw** | Vendor archive as received (`<store>/raw/<vendor>/…`, append-only) | **Materialized** (real parquet) |
| L1 | **bars** | Canonical adjusted single-symbol series `[ts,ohlcv]` (`raw_bars`/`fetch_bars`) | Logical view (computed on read) |
| L2 | **panel** | Aligned date×code + PIT mask + cleaning (`ohlcv_panels`) | Logical view (computed on read) |

These names are not newly invented: `DataSource.fetch_bars` already produces bars, and
`UniversePanel`/`ohlcv_panels` are already called panel. Only L0 needed a physical noun, and that
is **raw**. The three stages read as "raw archive → canonical bars → research panel".

**Vendor dispatch is made first-class along the way (option B)**: raw is partitioned by
`raw/<vendor>/`, and the reader picks a vendor backend by market (us/fx/crypto→eodhd,
cn→jqdata). CN is no longer a special parallel path but "the jqdata vendor backend".
Normalization (L0→bars) is each vendor's own adapter job (the `DataSource` ABC is that seam).
After bars everything is vendor-agnostic, and panel is assembled per market. Adding a new vendor
= adding a raw partition plus an adapter.

## Why not medallion (bronze/silver/gold)

Databricks medallion was considered and dropped: it is more abstract and would introduce a whole
new jargon. raw/bars/panel are domain nouns already latent in this repo's API, so migration cost
is lower and the names read as their business meaning.

## Consequences

- The CONTEXT.md data-stage entries are rewritten; the markers/wording of `test_layer_discipline`
  are updated to match (the layer-boundary **correctness gate stays**, it is just called raw
  rather than L0).
- The physical directory `~/workspace/zc/data_lake` is **not renamed for now**: fornax has a live
  archiver writing to it plus raw data already landed, so a rename is a separate ops step to be
  coordinated on fornax (rename the directory + change the archiver's default root), outside the
  code refactor. The code env var was changed from `QUANT_LAKE_ROOT` to `QUANT_RAW_ROOT` (the old
  variable was never set on any host, and the default path is unchanged, so nothing breaks).
- The long-tail prose sweep (stray L0/L1/L2 in docs/reference/glossary, the domain-model page,
  various script docstrings, and the lake that the polymarket subsystem carries itself) follows
  in batches, so as not to fight in-flight data PRs over the same files.
- In-flight data PRs (e.g. cross-asset loaders) need to rebase onto the new naming. A migration
  table is provided (see `docs/deep/data-pipeline.md`).
