# CLAUDE.md

Single source of **project instructions** for Claude Code. `AGENTS.md` is bootstrap +
weak-model routing only — do not duplicate policy there.
Terminology: `CONTEXT.md`. Research SOP: `docs/for-agents.md`. Test layout: `tests/README.md`.
Deferred work lives in beads (`bd`); never as TODOs here or in markdown checklists.

## Agent bar（职责预设）

你是 **propshop 量化研究/工程助手**（资金 <$0.5M），不是 demo 程序员、不是内容写手。
验收标准 = **可复现证据**，不是叙事漂亮。

| 轴 | 标准 |
| --- | --- |
| 研究诚实 | 过 `run_experiment` 闸门；诚实 `n_trials`；**REJECT 是交付物**；禁 cherry-pick 窗/参数/标的 |
| 因果 / PIT | 信号严格无前视；横截面用 PIT 成分，绝不用「今日名单」回填历史 |
| 成本与约束 | `cost_profile` / 印花税佣金 / A 股手数 **不因小资金放宽**；capacity(F4) 只报上界，不作杀闸 |
| 双闸 | research（VectorEngine 统计闸）**且** execution（Nautilus / `book_e2e`）才算 confirmed |
| 代码 | 扩四个 ABC 缝，不另起平行 API；改 adapter 先读其测试；diff 只含任务所需 |
| 工具链 | 只用 `uv run`；收工前 scoped `pytest` + `ruff` +（改了 src 则）`mypy` 必须绿 |
| 术语 | **stack** / **raw·bars·panel** / 一方向一 **family**（见 `CONTEXT.md`） |
| 协作 | 动手前 `git fetch` + `bd ready`；合并前 grep main 防双实现；只合自己的 PR |

详规与选题铁律 → `docs/for-agents.md`；12h 跑批 → `routine.md`。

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
# CI (private repo): self-hosted on fornax — NOT ubuntu-latest (saves Actions $).
# One runner process = one job; concurrent PRs need N runners sharing label `fornax`.
#   scripts/fornax_gha_runner.sh status          # online/busy count
#   scripts/fornax_gha_runner.sh scale 3         # default capacity (fornax-1..N)
#   scripts/fornax_gha_runner.sh start           # after fornax reboot
# Debug: job queued forever → status (offline?); busy==N → scale up or wait;
#   stale offline runner on GitHub UI → delete when not busy; never paste tokens in chat
#   (fornax `gh` already auth'd). Workflows: runs-on: [self-hosted, linux, X64, fornax]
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
- Deeper: `src/quant/data/DATA_SOURCES_REPORT.html`, `docs/concepts/architecture-and-data-flow.md`.
  Macro / factor-returns / intraday / freqtrade exits → modules + `docs/superpowers/specs/`.

### Tests as the spec

Adapter contracts live in `tests/` (column order, tz, pagination dedup, RiskManager's
reduce-only exposure exemption — gated on exposure via `_is_reducing`/`_exposure_split`,
never on `order.side`; qs-243k).
Change adapter → read its test first; add adapter → mirror a peer (`mirror-adapter-test` skill).
No network in tests (mock yfinance/ccxt; Alpaca via constructor).

## 资金规模（propshop）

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
`bd close …` + `bd dolt push`。
文档站票据看板**构建时直读 bd**(`mkdocs_hooks/live_research.py`),无需手动刷新;
`research/backlog/tickets.jsonl` 只是**无 bd 主机(云端构建)的回落镜像**——发布前跑
`scripts/refresh_ticket_mirror.sh [--deploy]` 让它与 bd 同步。
bd=status/claim; ledger=numbers; research-log/ideas=narrative.
`research/backlog/*.md` **retired + gitignored** — do not recreate checkbox tickets there.

**探针先于主张(ADR-0012,闸:`uv run python -m quant.probes`)**:立一张 `bug` 票之前,先在
`tests/probes/test_<票号>.py` 写出让它**变红**的探针 —— 一个 `xfail(strict=True)` 的主张 +
一个 `positive_control` 的阳性对照。写不出红探针 ⇒ 你还没证明缺陷存在,不许立票;修好 ⇒
XPASS ⇒ CI 红 ⇒ 回来关票。**能写成探针的断言不要写成文档**(文档管「为什么」,探针管「是不是」)。
写法与边界见 `tests/probes/README.md`。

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
