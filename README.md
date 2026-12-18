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

## How the framework is shaped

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

```mermaid
flowchart LR
    UI["CLI · Web console · Prefect"] --> ST["Strategy"] --> F["Factor"] --> D["DataSource"]
    D --> P[("raw → bars → panel")]
    ST --> RG{"Research gate<br/>VectorEngine"} --> EG{"Execution gate<br/>NautilusTrader"}
    RG --> LG[("Experiment ledger")]
    EG --> R["RiskManager"] --> B["BrokerRouter"] --> V["Paper · Alpaca · CCXT · IBKR"]
```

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
