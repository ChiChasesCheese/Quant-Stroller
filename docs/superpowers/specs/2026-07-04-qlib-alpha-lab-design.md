# qlib alpha lab — isolated qlib env for automated factor mining

_2026-07-04. Status: P1 shipped (PR #87), P2 shipped (PR #88 — model mining + vault_gate funnel);
P3 (mass mining on fornax panels) pending fornax runtime._

## Why

The goal is **massive, remotely-automated factor mining** (海量因子挖掘, 免人工) whose
survivors flow back into our honest gated funnel. Microsoft qlib brings exactly the
missing pieces — a point-in-time `.bin` data engine, a declarative alpha *expression
language* (`Ref($close,5)/$close-1`), the Alpha158/360 preset feature sets, and a model
zoo (LightGBM → Transformer) with MLflow-backed run tracking — so we adopt it as a
**subordinate lab**, not a platform migration. Our differentiators (purged-CV / DSR /
PBO gates, NautilusTrader execution gate, cost model, market structure) stay canonical;
qlib is the breadth engine that *proposes* candidates.

Empirically de-risked in a sandbox before this design (2026-07-04):

- `pyqlib 0.9.7` installs and runs on **py3.11 + numpy 2.4 + pandas 2.3** (uv-resolved,
  no downgrade pins). Verified end-to-end: `dump_bin` → `qlib.init` → `D.features`
  expression engine → `Alpha158` handler (158 features) → `LGBModel.fit` →
  `SignalRecord`/`SigAnaRecord` → reload `pred.pkl`/`ic.pkl` from the recorder.
- The wheel does **not** ship `scripts/dump_bin.py` — it must be vendored (MIT).
- qlib pulls heavy deps (mlflow, gym, cvxpy, pymongo, jupyter, redis, fire…): reason
  enough for a hard env boundary.
- MLflow 3.x gates the file store behind `MLFLOW_ALLOW_FILE_STORE=true` (or use
  `sqlite:///…`); qlib's default recorder needs one of the two.

## Non-negotiables (from the request)

1. **Isolated, independent qlib environment** — the main env never installs pyqlib.
2. **Additive only** — no existing path is deleted or rerouted; new/future flows opt in
   via config. Removal of the whole lab must be "delete one directory + one CI job".
3. **Persistence at three levels** — factor values/metrics, strategy performance,
   portfolio/book performance — in one unified, addressable store that also lives on
   the remote SSH machine (fornax).
4. **Unified data contract** — one exporter, one schema, centrally managed; no ad-hoc
   per-script conversions.
5. High cohesion, low coupling, 增删简单.

## Architecture

```
main env (uv, src/quant)                    qlib env (uv, qlib_lab/)
────────────────────────                    ─────────────────────────
quant.data  (stores, panels) ──editable──▶  qlab.data   stage CSVs → vendored dump_bin → .bin
quant.artifacts  ◀───────────── writes ───  qlab.mine   expressions/Alpha158 → model → pred/IC
   │ factors/ strategies/ books/            qlab.cli    `qlab dump|mine|list`
   ▼
quant.alpha / run_experiment (gates)  ◀── factor panels loaded back for the honest funnel
```

### 1. `qlib_lab/` — a separate uv project (the isolation boundary)

Top-level `qlib_lab/` with its **own `pyproject.toml` + `uv.lock`**. Dependencies:
`pyqlib>=0.9.7` plus `quant` as an **editable path dependency** (`[tool.uv.sources]
quant = { path = "..", editable = true }`). Direction of coupling is one-way: the lab
imports `quant` (data readers, artifact store); `src/quant` never imports qlib. The
existing `[qlib]` extra in the main pyproject is left in place (not deleted) with a
comment pointing here; the supported path is `cd qlib_lab && uv sync`.

Layout:

```
qlib_lab/
  pyproject.toml          # pyqlib + quant(editable); ruff/mypy configured like the parent
  src/qlab/
    __init__.py
    vendored/dump_bin.py  # from microsoft/qlib v0.9.7 scripts/ (MIT, wheel doesn't ship it)
    data.py               # stage_csvs(): BarStore/UniversePanel -> per-symbol CSVs; dump(): -> .bin; init_qlib()
    mine.py               # run_mining(recipe) -> FactorArtifact(s): expression sets or Alpha158+model
    recipes.py            # declarative mining recipes (universe, expressions/handler, model, segments)
    cli.py                # `qlab` console script
  tests/                  # runs in the lab env; synthetic bars only, no network, no real data
  configs/                # yaml recipes (e.g. alpha158_lgb_us.yaml)
```

### 2. Unified data contract (`qlab.data`)

One schema, one exporter. Per-symbol staging CSV: `date,open,high,low,close,volume,factor`
— prices **already adjusted** (our CN pre_close total-return convention and Yahoo
adjusted closes both satisfy this), `factor=1.0` (qlib semantics: factor = adj/raw; 1.0
declares "already adjusted", same no-op convention `cn_stock_src` uses). Sources:

- `market_data/` committed baseline via `load_bars(..., store=CsvBarStore())` (US 25-name dev universe);
- `UniversePanel` builders (`sp500_close_panel`, `cn_panel`) for cross-sectional universes;
- fornax `research/data_cache/*.parquet` close panels (already cleaned + audited).

`qlab.data.dump()` invokes the vendored `dump_bin.py` and writes the qlib dir
(calendars/instruments/features) under `$QLAB_DATA_DIR` (default
`qlib_lab/.qlib_data/<bundle>`, gitignored; fornax: `~/workspace/zc/quant/qlib_lab/.qlib_data`).
`audit_bars` runs on every exported frame before staging — a FAIL aborts the dump.

### 3. Unified persistence — `quant.artifacts` (main package, stdlib+pandas only)

The missing "one place" that unifies the three levels. Filesystem-addressable store
(no server), root = `QUANT_ARTIFACTS_DIR` env override, else `<repo>/artifacts`
(gitignored); on fornax `~/workspace/zc/quant/artifacts` — persisted on the remote SSH
machine and query-able with plain DuckDB/pandas.

```
artifacts/
  factors/<factor_id>/values.parquet   # long: datetime, instrument, value
                      meta.json        # name, family, source(qlib|native), expression|model,
                                       # universe, span, metrics{ic,icir,rank_ic}, git_sha,
                                       # qlib_recorder_id?, created_at
  strategies/<strategy_id>/equity.parquet + meta.json   # links exp_id (experiment ledger)
  books/<book_id>/equity.parquet + weights.parquet + meta.json
```

API (all typed, mypy strict): `save_factor/load_factor/list_factors`, same trio for
strategies and books; `load_factor_panel(factor_id)` returns the wide dates×tickers
frame ready for `quant.alpha.cross_section` / `run_experiment`. The experiment ledger
is **not** replaced — it stays the gate-verdict record; artifacts store the *objects*
(values, equity curves) and cross-link via `exp_id` / `factor_id`. qlib's own MLflow
`mlruns/` stays an internal lab detail (kept under `qlib_lab/`, gitignored); everything
worth keeping is extracted into `quant.artifacts` by `qlab.mine`.

### 4. Mining flow (`qlab.mine`) — the automation unit

A **recipe** (yaml/dataclass) declares: universe + span, feature source (expression
list, or Alpha158/360 handler), optional model (none = raw expression factors; LightGBM
default), segments, and label. `run_mining(recipe)`:

1. `init_qlib()` on the dumped bundle (region from recipe);
2. compute features; if model: train, predict → the *prediction* is the mined factor;
3. score every candidate with qlib's `SigAnaRecord`-equivalent metrics (IC/ICIR/RankIC)
   computed on the **valid segment only**;
4. persist each survivor above the recipe's IC threshold as a `FactorArtifact`.

Downstream (main env, existing machinery, unchanged): load the panel via
`load_factor_panel`, run it through `run_experiment` with the usual gates → ledger →
`promote()`. qlib proposes; our gates dispose.

### 5. Config routing (mute, don't delete)

`config/base.yaml` gains an `alpha_lab:` block (`engine: qlib|native`, default
`native`). Nothing existing reads it yet — it is the declared switch **future** flows
consult, so current behavior is bit-identical. The lab itself is driven by its own
recipes; no `src/quant` code path changes.

### 6. CI

A new independent `qlib-lab` job in `.github/workflows/ci.yml` (main `quality` job
untouched): setup-uv → `uv sync` inside `qlib_lab/` → `uv run ruff check` + `uv run
mypy src` + `uv run pytest` (its own suite; synthetic data; `MLFLOW_ALLOW_FILE_STORE=true`).
Lab tests never hit the network — dump/mine run on generated bars, like the sandbox smoke.

### 7. fornax

- `scripts/fornax_qlib_setup` — idempotent one-shot run **on** fornax (via
  `scripts/fornax` or tmux): installs uv if absent, `uv sync` in `qlib_lab/`, creates
  `~/workspace/zc/quant/artifacts` + `.qlib_data`, prints next steps.
- `scripts/fornax-qlab '<cmd>'` — mirrors `scripts/fornax` but execs inside the lab
  venv (`uv run --project qlib_lab`), so long mining jobs run where the data and GPUs
  are; artifacts land on fornax disk (requirement 3) and are rsync-able.
- Data: build bundles from the fornax `data_cache` panels (close-only panels serve
  expression factors needing close/volume; full-OHLCV bundles come from `cn_panel`
  raw parquet where available). GPU note: LightGBM is CPU; torch models later reuse
  the existing `CUDA_VISIBLE_DEVICES=4,5,6,7` convention.

## Removal story (增删简单)

Delete `qlib_lab/`, the `qlib-lab` CI job, and the `alpha_lab:` yaml block.
`quant.artifacts` stays (it is qlib-agnostic and useful on its own) — zero other
touch points exist by construction.

## Phasing

1. **P1 (this cycle)**: `quant.artifacts` + `qlib_lab` skeleton (env, vendored dump,
   `qlab.data`, expression-factor mining, CLI, tests) + CI job + fornax scripts.
2. **P2**: model-based mining recipes at scale on fornax (Alpha158+LGB per market),
   scheduled via the research routine; auto-feed survivors into `run_experiment`.
3. **P3**: qlib nested portfolio/meta-controller evaluation ↔ our book layer, if P2
   proves worth it.
