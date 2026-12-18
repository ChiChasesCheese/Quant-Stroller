# Quant-Stroller

[![CI](https://github.com/ChiChasesCheese/Quant-Stroller/actions/workflows/ci.yml/badge.svg)](https://github.com/ChiChasesCheese/Quant-Stroller/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
[![uv](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/uv/main/assets/badge/v0.json)](https://github.com/astral-sh/uv)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
![mypy](https://img.shields.io/badge/mypy-strict-blue)
![Built with Claude Code](https://img.shields.io/badge/built%20with-Claude%20Code-d97757)

**A multi-market quant research and execution framework, built by a supervised fleet of coding
agents — where every claim has to survive a gate.**

Quant-Stroller is a prop-shop-style research stack for a small book (< $0.5M): data → factors →
strategies → gated backtests → paper and live execution, across US equities, crypto, FX, China
A-shares and futures. Almost all of it was written by AI agents working tickets in parallel under
human supervision. The interesting part is not that agents wrote it. It is the machinery that
keeps what they write *true*: executable probes, statistical gates, an append-only experiment
ledger, and CI that treats documentation as code.

| | |
| --- | --- |
| **Code** | ~82k lines of typed Python (`mypy --strict`) + a React/TypeScript research console |
| **Tests** | 4,800+ tests in 600+ files, plus 75 executable defect probes |
| **Delivery** | 880+ pull requests · 530+ tickets · 13 ADRs · 4 tagged releases |
| **Research record** | 560 gated experiments across 166 strategy families → **539 REJECT, 21 PASS** |

That last row is the point. A REJECT is a deliverable, and the ledger keeps every one of them.

## The system in one picture

```mermaid
flowchart TB
    subgraph IDEAS["① IDEAS · where hypotheses come from"]
        direction LR
        SC["Scout<br/>papers · repos · videos"] --> TR["Triage<br/>rubric verdict"] --> TK["Ticket<br/>acceptance criteria"]
    end
    subgraph DATA["② DATA PLANE · one contract for every market"]
        direction LR
        VD["Vendors<br/>EODHD · JoinQuant<br/>CCXT · IBKR<br/>EDGAR · FRED"] --> RAW[("raw<br/>immutable archive")] --> BARS["bars<br/>adjusted · UTC"] --> PANEL["panel<br/>point-in-time"]
    end
    subgraph BUILD["③ SIGNAL · small, swappable pieces"]
        direction LR
        FA["Factor<br/>one column of numbers"] --> ST["Strategy<br/>alpha · overlay · book"]
    end
    subgraph GATES["④ TWO GATES · a strategy must pass both"]
        direction LR
        RG{{"Research gate<br/>look-ahead check<br/>purged cross-validation<br/>Deflated Sharpe"}} -- "PASS · 4%" --> EG{{"Execution gate<br/>event-driven replay<br/>real fees · lot sizes<br/>market rules"}}
    end
    subgraph LIVE["⑤ EXECUTION · the only road to a broker"]
        direction LR
        BK["Certified book<br/>sealed token"] --> RM["RiskManager<br/>limits · kill switch"] --> BR["BrokerRouter"] --> VN["Paper · Alpaca<br/>CCXT · IBKR"]
    end
    MON["⑥ WATCH<br/>reconcile · TCA<br/>decay monitor"]
    LEDGER[("⑦ EXPERIMENT LEDGER<br/>append-only<br/>every verdict kept")]

    IDEAS --> DATA
    DATA --> BUILD
    BUILD --> GATES
    GATES -- "confirmed" --> LIVE
    GATES -- "every verdict · 96% REJECT" --> LEDGER
    LIVE --> MON
    MON --> LEDGER

    classDef gate fill:#d97757,stroke:#8a3b20,color:#ffffff,stroke-width:2px
    classDef store fill:#2f6f8f,stroke:#17445a,color:#ffffff
    classDef watch fill:#3f7d58,stroke:#1f4a32,color:#ffffff
    class RG,EG gate
    class LEDGER,RAW store
    class MON watch
```

| Stage | In plain words |
| --- | --- |
| ① Ideas | Collect ideas, grade them with a rubric, and write the pass/fail definition before any code. |
| ② Data plane | Keep vendor data exactly as it arrived, like receipts. Everything cleaner is computed on demand, using only what was knowable that day. |
| ③ Signal | A factor is one column of numbers; a strategy turns columns into trades. Each piece swaps out without touching the rest. |
| ④ Two gates | Is the edge real, or did we try enough things to get lucky? Then: does it survive an exchange that charges fees and enforces its rules? |
| ⑤ Execution | Only a book carrying a certificate can reach a broker, and every order still passes the risk manager. |
| ⑥ Watch | Compare intended trades with actual fills, and flag an edge that starts to fade. |
| ⑦ Ledger | The lab notebook nobody can tear pages out of. Every verdict is kept and steers the next idea. |

Each stage in depth — data plane, gate stack, the sealed path to a broker, module tiers — is in
[`ARCHITECTURE.md`](ARCHITECTURE.md).

## How the agent fleet works

```mermaid
flowchart LR
    T["Ticket<br/>with acceptance criteria"] --> S["Supervisor<br/>plans, never writes code"]
    S -->|"one ticket = one worktree"| W["Worker agents<br/>in parallel, WIP-capped"]
    W --> PR["Pull request"]
    PR --> G{"Gates<br/>hooks → CI → probes → docs"}
    G -->|"review findings"| W
    G -->|"green"| M["Squash-merge"]
    M --> L["Ledger · changelog · ticket closed"]
```

| Practice | What enforces it |
| --- | --- |
| **One source of agent instructions** | [`CLAUDE.md`](CLAUDE.md) is canonical. [`AGENTS.md`](AGENTS.md) only bootstraps other tools and routes work by model strength. [`CONTEXT.md`](CONTEXT.md) pins the vocabulary. |
| **Supervisor–worker, not a swarm** | One ticket → one git worktree → one PR. A `PreToolUse` hook in [`.claude/hooks/`](.claude/hooks) blocks the supervisor from editing the primary checkout. |
| **Tickets are the only backlog** | A [beads](https://github.com/steveyegge/beads) dependency graph: `ready` → `claim` → PR → `close`. No TODO comments, no markdown checklists. |
| **Probes before claims** | No bug ticket without a failing executable probe and a positive control in [`tests/probes/`](tests/probes). Fixing the bug turns CI red until the ticket is closed ([ADR-0012](docs/adr/0012-findings-carry-executable-probes.md)). |
| **Layered gates** | [`.githooks/`](.githooks) (ruff, mypy, strict docs build, probes) → required CI check → import-linter tier contracts. |
| **Review is a loop** | `quant.review` turns AI-reviewer, human and CI findings into a structured inbox and action plan, worked item by item. A merge gate decides on CI state, not on opinion. |
| **Workflows are code** | [`.claude/skills/`](.claude/skills): `resolve-ticket` (ticket → merged PR), `consume-review`, `mirror-adapter-test`, `coverage-gap`, `weak-model-maintenance`. |
| **Docs cannot drift** | `quant.docsgov`: every page has an owner and a freshness window, every backticked path must exist, and source changes require a [`changelog.d/`](changelog.d) fragment. |
| **Autonomous research desks** | [`research/fleet/`](research/fleet): a PM agent runs ticks — admission gate → up to 3 pods → serial merge train → verdicts into the ledger. |

## Two design rules

**Narrow seams, thin adapters.** Four abstract base classes are the only extension points; swap
an implementation and nothing above it changes.

| Seam | File | Contract |
| --- | --- | --- |
| `DataSource` | `src/quant/data/base.py` | `fetch_bars` → UTC-sorted OHLCV |
| `Factor` | `src/quant/alpha/base.py` | one column from bars |
| `Strategy` | `src/quant/strategy/base.py` | engine-agnostic entry/exit signals |
| `BaseBroker` | `src/quant/broker/base.py` | submit / cancel / positions / account |

**Evidence over narrative.** Every experiment goes through one chokepoint (`run_experiment`):
purged cross-validation, look-ahead checks, Deflated Sharpe on an honest cumulative trial count.
A strategy is *confirmed* only when it passes the research gate **and** the execution gate —
NautilusTrader with full costs, lot sizes and market rules.

One symbol format keys everything: `us.stock.AAPL`, `crypto.spot.BTC/USDT`, `cn.stock.000001`.
A new market is a YAML file in `config/markets/` plus a symbol prefix.

## Quickstart

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync --extra dev --extra backtest

# Every experiment the fleet has run, and what killed it (reads the committed ledger)
uv run quant scoreboard

# End to end on public data: ingest → execution-realistic backtest
uv run quant ingest -s crypto.spot.BTC/USDT --start 2023-01-01 --exchange coinbase
uv run quant backtest -s crypto.spot.BTC/USDT --fast 20 --slow 50
```

US equity, FX and A-share research reads a private raw archive on the research host, so those
markets need your own vendor keys (see `.env.example`).

## Repository map

```
src/quant/     core · data · alpha · strategy · backtest · experiment · portfolio · risk
               broker · execution · review · docsgov · web · scout
tests/         contracts as the spec; tests/probes holds executable defect claims
config/        markets/ (sessions, fees, lot sizes) · data_contracts/ (97 dataset contracts)
research/      experiment ledger mirror, pod write-ups, fleet charter and log
docs/          ADRs, design specs, milestones, handbook
frontend/      React + TypeScript research console
warehouse/     dbt-duckdb models (isolated uv project)
.claude/       agent settings, skills, hooks      .githooks/   local gates
```

## Quality gates

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy src
uv run pytest                        # full suite, about 3 minutes
uv run python -m quant.probes        # every open defect claim still has a red probe
uv run python -m quant.docsgov all   # documentation governance
```

## Status

A research platform with paper trading: books that pass both gates are forward-tracked on paper
accounts. There is no real-money track record, and most ideas die at the Deflated Sharpe gate.
The retrospectives in [`docs/milestones/`](docs/milestones) cover the failures as plainly as the
wins.

Entry-point documents — this README, the agent instructions, [ADRs](docs/adr) and milestones —
are in English. The long-form research notebook under `docs/` and `research/` is largely in
Chinese, the author's working language.

Built by [@ChiChasesCheese](https://github.com/ChiChasesCheese) with Claude Code. Source is
shared for review; all rights reserved.
