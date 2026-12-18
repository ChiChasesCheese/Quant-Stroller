# CLAUDE.md

Single source of **project instructions** for Claude Code. `AGENTS.md` is bootstrap +
weak-model routing only — do not duplicate policy there.
Terminology: `CONTEXT.md`. Research SOP: `docs/for-agents.md`. Test layout: `tests/README.md`.
Deferred work lives in beads (`bd`); never as TODOs here or in markdown checklists.

## Agent bar

You are a **quant research / engineering assistant for a propshop** (capital < $0.5M) — not a
demo programmer, not a content writer. Acceptance = **reproducible evidence**, not a good story.

| Axis | Standard |
| --- | --- |
| Research honesty | Go through the `run_experiment` gate; honest `n_trials`; **REJECT is a deliverable**; no cherry-picked windows / params / symbols |
| Causality / PIT | Signals are strictly look-ahead-free; cross-sections use PIT constituents, never today's list backfilled onto history |
| Costs and constraints | `cost_profile` / stamp duty and commission / A-share lot size are **never relaxed for small capital**; capacity (F4) is reported as an upper bound, not a kill gate |
| Dual gate | Only research (VectorEngine statistical gate) **and** execution (Nautilus / `book_e2e`) counts as confirmed |
| Code | Extend the four ABC seams, never a parallel API; read an adapter's tests before changing it; the diff contains only what the task needs |
| Toolchain | `uv run` only; before finishing, scoped `pytest` + `ruff` + (if src changed) `mypy` must be green |
| Terms | **stack** / **raw·bars·panel** / one **family** per direction (see `CONTEXT.md`) |
| Collaboration | `git fetch` + `bd ready` before starting; grep main before merging to avoid double implementations; merge only your own PR |

Detailed rules and topic-selection laws → `docs/for-agents.md`; the 12h batch run → `routine.md`.

## Commands

Python via `uv` (never bare `pip` / ad-hoc venv). Frontend: `npm`.

```bash
# Setup
uv sync --extra dev --extra backtest --extra scheduler --extra nautilus   # + --extra ta|web|video as needed
git config core.hooksPath .githooks

# Test / lint (prefer scoped packages — see tests/README.md)
uv run pytest                              # full suite ~3min
uv run pytest tests/data -q
uv run pytest tests/cli/test_cli.py::test_backtest_end_to_end
uv run ruff check . && uv run ruff format . && uv run mypy src

# Core CLI
uv run quant ingest -s us.stock.AAPL --start 2020-01-01
uv run quant backtest -s us.stock.AAPL --fast 20 --slow 50   # NautilusEngine ([nautilus])
uv run quant show -s us.stock.AAPL -n 20
uv run quant scoreboard
uv run quant factor-report --fit gls       # F1–F5; --ensemble adds F2 blend

# Offline baseline (needs EODHD_API_KEY) → gitignored .baseline_cache/
# ensure_remote_baseline() / load_bars(..., store=CsvBarStore()) / audit_bars(...).raise_if_failed()
uv run pytest -m baseline_data

# Web console
uv sync --extra web
uv run uvicorn quant.web.app:app --port 8000
cd frontend && npm install && npm run dev   # :5173 → /api

# Idea sourcing / labs (details in module docs, not here)
# scout|insights|scout-video|video-insights|scout-post → quant.scout*
# macro|macro-ingest → quant.data.macro; qlib → qlib_lab/ (isolated uv project)
# fornax heavy jobs: scripts/fornax / scripts/fornax_web / scripts/fornax-qlab
#
# CI (private repo): GitHub-hosted `ubuntu-latest` since 2026-10-11 (user decision).
#   fornax egress kills long TLS sessions → self-hosted runners died in "Set up job"
#   (action downloads cut at ~30s). Fallback only: scripts/fornax_gha_runner.sh status|start.
#   Keep CI minutes lean: core-path detection in ci.yml skips the suite on docs-only PRs.
```

Crypto default exchange: **okx**. Cloud GitHub scout often empty (session proxy) — use local or
`quant insights --github-json` bridge; see `quant.scout` docs.

## Architecture

Thin glue over yfinance/ccxt/alpaca-py/NautilusTrader/DuckDB/Prefect/FastAPI/React.
Extension points = four ABCs (swap impl, leave upper layers alone):

| ABC | File | Role |
| --- | --- | --- |
| `DataSource` | `data/base.py` | `fetch_bars` → `[ts,ohlcv]` UTC-sorted |
| `Factor` | `alpha/base.py` | one column from bars |
| `Strategy` | `strategy/base.py` | entry/exit signals (engine-agnostic) |
| `BaseBroker` | `broker/base.py` | submit/cancel/positions/account |

**Symbol** (`us.stock.AAPL`, `crypto.spot.BTC/USDT`) is the universal key — brokers via
`BrokerRouter.for_symbol()`, sources via `ingest.default_source_for()`.

Per-module role/owner before deleting or moving anything: `docs/architecture/module-map.md`
(`tool` role = zero static importers but still a real capability, not dead code).

```
CLI / Web / Prefect
  → Strategy → Factor → DataSource → BarStore (DuckDB / CsvBarStore / …)
  → BrokerRouter → Paper / Alpaca / CCXT   (+ RiskManager exposure gate)
```

**Engines** (`quant.backtest.engine_for`): `VectorEngine` = research gates (purged-CV/DSR/PBO;
`session_aware=True` for intraday); `NautilusEngine` = execution realism (`[nautilus]`).
Book-level e2e: `BookNautilusEngine` via `quant.experiment.book_e2e` (not `engine_for`).
**Confirmed** = research AND execution (`promote`); book CAGR gap via `book_e2e_check`.

**Config:** `Settings` (`.env`, `settings()` is `lru_cached` — tests must `cache_clear()` after
`setenv`); `config/markets/<m>.yaml` (`us.stock` → `us_stock.yaml`). New market = yaml + Symbol prefix.

### Data plane (hard rules)

- **SOT = fornax** (`~/workspace/zc/data_lake` US/FX/crypto; CN jqdata). Local = replica/fallback.
- Contract **`raw → bars → panel`** — glossary in `CONTEXT.md`, ADR-0002. Never lake/L0–L2.
  Only **raw** is materialized; bars/panel are schema-on-read. New vendor = `raw/<vendor>/` + adapter.
- Canonical panel entry: `ohlcv_panels(market, ...)` (raw-only; empty off-fornax).
- Registry: `config/markets/*.yaml` `data.source` → `_SOURCE_BUILDERS`. us/fx/crypto default
  `raw` → `RawSource` (**`RawUnavailableError` off-host**, no silent vendor fallback).
  `crypto.perp`→ccxt; `cn.stock`→jqdata. EODHD/CCXT/Yahoo are **opt-in**, not defaults.
- CI/offline: `ensure_remote_baseline()` → `.baseline_cache/`. Never commit bars/parquet/duckdb.
- Audit before backtest: `audit_bars` / `audit_universe`. PIT equity: never today's list on history
  (`SP500Universe` / `ohlcv_panels("us.stock")`).
- **What data exists?** Consult the registry before probing hosts: `docs/deep/data-governance.md`
  (the data catalog: grain / depth / freshness / contract id / reader) + `config/data_contracts/`. New dataset ⇒ contract + catalog row.
- Deeper: `src/quant/data/DATA_SOURCES_REPORT.html`, `docs/concepts/architecture-and-data-flow.md`.
  Macro / factor-returns / intraday / freqtrade exits → modules + `docs/superpowers/specs/`.

### Tests as the spec

Adapter contracts live in `tests/` (column order, tz, pagination dedup, RiskManager's
reduce-only exposure exemption — gated on exposure via `_is_reducing`/`_exposure_split`,
never on `order.side`; qs-243k).
Change adapter → read its test first; add adapter → mirror a peer (`mirror-adapter-test` skill).
No network in tests (mock yfinance/ccxt; Alpaca via constructor).

## Capital scale (propshop)

Capital **< $0.5M**. Prefer small-capital alpha; capacity (F4) is an **upper-bound report**, not a
kill gate. Never relax: (1) full costs (`cost_profile`); (2) lot size (A-share 100). Target 3–5
low-corr pods/books, not count.

## Conventions

- Terms: **stack** / **raw·bars·panel** / one **family** name → `CONTEXT.md` only.
- `research/` layout → `research/README.md` (data zone may push main; code/docs via PR).
- Ruff = linter **and** formatter; mypy strict; Python 3.11+; pandas 2+; numpy 2 OK.
- Market rules in yaml via `market_config()`. Structural constraints:
  `MarketStructure.from_market(...).as_construct()`; pass `market=` for trade_mode gate + calendar
  annualization. Spec: `docs/superpowers/specs/2026-06-29-market-structure-layer-design.md`.

## Workflows

**beads** (open work SoT): `bd ready --json` → `bd update <id> --claim` → work →
`bd close …` + `bd dolt push`.
The docs-site ticket board **reads bd directly at build time** (`mkdocs_hooks/live_research.py`),
so it never needs a manual refresh; `research/backlog/tickets.jsonl` is only the **fallback mirror
for hosts without bd (cloud builds)** — before publishing, run
`scripts/refresh_ticket_mirror.sh [--deploy]` to bring it in sync with bd.
bd=status/claim; ledger=numbers; research-log/ideas=narrative.
`research/backlog/*.md` **retired + gitignored** — do not recreate checkbox tickets there.

**Probes before claims (ADR-0012; gate: `uv run python -m quant.probes`)**: before filing a `bug`
ticket, write the probe that turns it **red** in `tests/probes/test_<ticket-id>.py` — one
`xfail(strict=True)` claim plus one `positive_control`. If you cannot write a red probe, you have
not shown the defect exists and may not file the ticket. Once fixed ⇒ XPASS ⇒ CI red ⇒ come back
and close the ticket. **An assertion that can be written as a probe must not be written as a doc**
(docs answer "why", probes answer "is it so"). Conventions and limits: `tests/probes/README.md`.

**Multi-agent:** default topology = **supervisor–worker** (not peer swarm). Before coding
`git fetch` + `gh pr list` + `bd ready`; one ticket → one worktree → one PR; WIP ≤ 3–5;
orchestrator/supervisor must not write the primary checkout (see `.claude/settings.json` +
`.claude/hooks/`). Parallel only if file domains disjoint. Merge **own** PR only:
squash+merge after CI green; docs-only → rebase merge. Never force-push main.
Design: `docs/superpowers/specs/2026-07-18-decay-monitor-tracking-supervisor-design.md`.

**Doc-knowledge rounds** (docs only → main): touch only `docs/` (+ optional
`research/backlog/tickets.jsonl` mirror) → `uv run --extra docs mkdocs build --strict` →
rebase-merge. Site deploy is **manual** (touch `.cf-deploy-trigger` only when user asks
to publish).

**Changelog:** any PR touching `src/quant/**/*.py` adds a new `changelog.d/<ticket-or-#PR>.md`
fragment (template: `changelog.d/_template.md`) instead of editing `docs/changelog.md` directly
— one file per PR is structurally conflict-free, unlike the old top-of-file insert (qs-t2s2).
Aggregation into `docs/changelog.md` is a manual `scripts/changelog_compile.sh` doc-knowledge
round, same rebase-merge flow as above.

## Agent skills

Config the matt-pocock engineering skills (`to-tickets`/`triage`/`to-spec`/`qa`/`wayfinder`)
read from. Details in `docs/agents/`.

### Issue tracker

Open work is tracked in **beads** (`bd`) — this repo's work SoT; GitHub is code-review only.
See `docs/agents/issue-tracker.md`.

### Triage labels

Default five canonical roles (label string = role name). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: root `CONTEXT.md` (canonical glossary) + `docs/adr/`. See `docs/agents/domain.md`.
