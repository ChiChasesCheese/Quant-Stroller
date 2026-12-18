# Architecture

How Quant-Stroller turns an idea into a position, and how the repository keeps itself honest
while agents build it. Every diagram is followed by a plain-words explanation; every box names
something that exists in the code.

1. [The system in one picture](#1-the-system-in-one-picture)
2. [Data plane: raw → bars → panel](#2-data-plane-raw--bars--panel)
3. [The two gates](#3-the-two-gates)
4. [The only road to a broker](#4-the-only-road-to-a-broker)
5. [Module tiers](#5-module-tiers)
6. [How the code gets built](#6-how-the-code-gets-built)
7. [Design principles](#7-design-principles)

## 1. The system in one picture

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

| Stage | In plain words | Where it lives |
| --- | --- | --- |
| ① Ideas | Collect ideas from papers, repos and videos, grade them with a rubric, and turn the good ones into tickets with a pass/fail definition written up front. | `src/quant/scout` |
| ② Data plane | Keep the vendor's data exactly as it arrived, like keeping receipts. Everything cleaner is computed on demand, and only from what was knowable on that day. | `src/quant/data` |
| ③ Signal | A factor is one column of numbers; a strategy turns columns into "buy this, sell that". Each piece is small enough to swap without touching the rest. | `src/quant/alpha`, `src/quant/strategy` |
| ④ Two gates | First: is the edge real, or did we just try enough things to get lucky? Second: does it still make money once a realistic exchange charges fees and enforces its rules? | `src/quant/experiment` |
| ⑤ Execution | Only a book that carries a certificate can reach a broker, and every order still passes the risk manager. | `src/quant/execution`, `src/quant/broker` |
| ⑥ Watch | Compare what we meant to trade with what actually filled, and raise a flag when a live edge starts to fade. | `src/quant/papertrack` |
| ⑦ Ledger | The lab notebook nobody can tear pages out of. 560 experiments so far, 539 of them REJECT, and each one tells the next ticket what not to try. | `research/ledger_snapshot.parquet` |

## 2. Data plane: raw → bars → panel

```mermaid
flowchart TB
    subgraph SRC["VENDORS · each one gets an archiver, nothing else"]
        direction LR
        V1["Equities<br/>EODHD · Yahoo<br/>JoinQuant · AkShare"]
        V2["Crypto<br/>CCXT · Deribit"]
        V3["FX and futures<br/>IBKR · HistData"]
        V4["Alt data<br/>EDGAR · FINRA<br/>FRED · CFTC"]
    end
    RAW[("raw<br/>vendor data exactly as received<br/>the only thing written to disk")]
    subgraph VIEWS["VIEWS · computed at read time, never stored"]
        direction LR
        AD["Vendor adapter<br/>DataSource.fetch_bars"] --> BARS["bars<br/>one symbol · adjusted<br/>UTC · close-stamped"] --> PANEL["panel<br/>date × symbol matrix<br/>point-in-time members"]
    end
    USE["Research and backtests<br/>may only read bars and panel · enforced in CI"]
    DC["Data contracts<br/>grain · depth · freshness"]
    AU["Audits<br/>bad bars · stale data<br/>cross-source mismatch"]

    SRC -- "archive · idempotent · resumable" --> RAW
    RAW --> VIEWS
    VIEWS --> USE
    DC -. "declares what must exist" .-> RAW
    AU -. "blocks a backtest on bad data" .-> VIEWS

    classDef store fill:#2f6f8f,stroke:#17445a,color:#ffffff
    classDef check fill:#d97757,stroke:#8a3b20,color:#ffffff
    class RAW store
    class DC,AU check
```

**In plain words.** Imagine a kitchen that keeps every grocery receipt but never stores a cooked
meal: each dish is made fresh from the original ingredients, so a bad recipe can be fixed without
anything going stale. Here the receipts are `raw`; `bars` and `panel` are cooked on request.

**Why it is built this way.**

- **Only `raw` is materialized.** A bug in cleaning or adjustment logic is fixed in code and is
  instantly fixed for all history; there is no derived dataset to rebuild or to drift.
- **`bars` is where vendors stop mattering.** Above the adapter, nothing knows whether a price
  came from EODHD or JoinQuant. A new vendor is one archiver plus one adapter.
- **Point-in-time is structural.** Index membership, fundamentals and announcements are visible
  only from their publication date, so "today's constituents applied to 2010" cannot happen by
  accident.
- **Contracts and audits are code.** 97 dataset contracts in `config/data_contracts/` declare
  what should exist; `audit_bars` and `audit_universe` refuse to hand broken data to a backtest.
  The first day the cross-source check ran, it caught a bug in our own EDGAR parser, not a vendor
  error ([v0.3 retrospective](docs/milestones/2026-07-19-v0.3-week-review.md)).

Decision records: [ADR-0002](docs/adr/0002-data-stages-raw-bars-panel-not-lake-layers.md),
[ADR-0003](docs/adr/0003-embedded-data-platform-duckdb-dbt-sealed-snapshots.md),
[ADR-0006](docs/adr/0006-eodhd-raw-archive-contract.md).

## 3. The two gates

```mermaid
flowchart TB
    C["Candidate<br/>signal + declared costs"]
    subgraph RG["RESEARCH GATE · run_experiment · is the edge real?"]
        direction LR
        G1["Data quality<br/>no broken bars"] --> G2["Look-ahead<br/>truncation sweep"] --> G3["Market rules<br/>T+1 · no shorting<br/>price limits"] --> G4["Purged CV<br/>embargoed folds<br/>net of costs"] --> G5["Deflated Sharpe<br/>pays for every<br/>trial ever run"]
    end
    subgraph EG["EXECUTION GATE · promote · does it survive a real exchange?"]
        direction LR
        E1["Whole-book replay<br/>NautilusTrader<br/>fees · lots · fills"] --> E2["CAGR gap<br/>replay vs research<br/>must stay small"]
    end
    OK(["CONFIRMED<br/>eligible for the book registry"])
    L[("Ledger<br/>verdict recorded either way")]

    C --> RG
    RG -- "PASS" --> EG
    EG -- "PASS" --> OK
    RG -. "any FAIL = REJECT" .-> L
    EG -. "any FAIL = REJECT" .-> L
    OK --> L

    classDef gate fill:#d97757,stroke:#8a3b20,color:#ffffff
    classDef store fill:#2f6f8f,stroke:#17445a,color:#ffffff
    classDef ok fill:#3f7d58,stroke:#1f4a32,color:#ffffff
    class G1,G2,G3,G4,G5,E1,E2 gate
    class L store
    class OK ok
```

| Check | The question it asks, in plain words |
| --- | --- |
| Data quality | Are we about to measure a strategy on bars that are obviously broken? |
| Look-ahead | If we hide the future and recompute, does yesterday's signal change? If it does, the signal was peeking. |
| Market rules | Could this trade actually be placed? China A-shares cannot be sold the day they are bought, and nothing trades through a price limit. |
| Purged cross-validation | Does it work on data it never saw, with the overlapping edges between train and test cut away, after costs? |
| Deflated Sharpe | Flip a coin enough times and you will see ten heads in a row. Every experiment ever run on this family is counted against the result, including the ones from last month. |
| Execution replay | Run the whole portfolio through an event-driven exchange simulator with real fees, lot sizes and fills. If the return differs much from the research number, the research number was an artifact. |

**Why it is built this way.**

- **One chokepoint.** There is exactly one function that can produce a verdict
  (`run_experiment`), so there is no ungated side door for a promising-looking backtest.
- **The trial count is not self-reported.** It is read from the append-only ledger, which is why
  deleting failed runs is not possible and re-rolling parameters gets more expensive each time.
- **Two engines on purpose.** The vectorized engine is fast enough for statistics; NautilusTrader
  is slow and realistic. A strategy is *confirmed* only when both agree.
- **REJECT is a result.** 96% of experiments end here. Each row records which gate it died at,
  and that death taxonomy drives which ideas get admitted next.

## 4. The only road to a broker

```mermaid
flowchart TB
    subgraph CERT["BEFORE · can this book trade at all?"]
        direction LR
        SP["Book spec"] --> CT{{"certify_tradable<br/>in the registry?<br/>charges costs?<br/>schedulable?"}} --> TK["TradableToken<br/>sealed · cannot be<br/>built by hand"]
    end
    subgraph RUN["AT RUN TIME · every order, every time"]
        direction LR
        AR{{"Live arming<br/>explicit switch +<br/>sandbox attestation"}} --> RM["RiskManager<br/>exposure limits<br/>protections"] --> BR["BrokerRouter"] --> VN["Venue<br/>paper or live"]
    end
    NO(["Refused · fail closed<br/>never a silent downgrade"])
    KS["quant kill<br/>cancel every open order"]

    CERT -- "token" --> RUN
    CERT -. "any check fails" .-> NO
    RUN -. "not armed" .-> NO
    KS -.-> RUN

    classDef gate fill:#d97757,stroke:#8a3b20,color:#ffffff
    classDef stop fill:#8f2f2f,stroke:#5a1717,color:#ffffff
    classDef ok fill:#3f7d58,stroke:#1f4a32,color:#ffffff
    class CT,AR gate
    class NO,KS stop
    class TK ok
```

**In plain words.** A research notebook cannot place an order, in the same way a recipe cannot
turn on the stove. To trade, a book needs a certificate that only one function can issue, the
venue must have been switched on deliberately, and each order still goes past a risk manager.

**Why it is built this way.**

- **Make the wrong thing hard to construct, not just forbidden.** A live node takes a
  `TradableToken`, not a raw spec. The token can only be minted by `certify_tradable`, which
  checks that the book is in the registry, charges costs, and can be scheduled on a clock.
- **Signal code cannot import execution code.** An import-linter contract states it directly:
  books are the only route from research to a broker.
- **Fail closed.** Live trading needs a key, an explicit arming switch, and a recorded sandbox
  round-trip for that venue. Anything missing is a hard refusal, never a quiet fallback to paper.
- **Costs and market rules are never relaxed for small capital.** Stamp duty, commissions and
  100-share lots apply in research, in replay and in live sizing alike.

Decision records: [ADR-0008](docs/adr/0008-live-event-driven-nautilus-not-lean.md),
[ADR-0010](docs/adr/0010-nautilus-as-hard-dependency-retire-parallel-abstractions.md).

## 5. Module tiers

```mermaid
flowchart TB
    T1["Shell<br/>quant.web"] --> T2["Reports<br/>quant.reports"] --> T3["Research<br/>quant.experiment"] --> T4["Signal<br/>quant.alpha"] --> T5["Data<br/>quant.data"]
    T4 -. "must not import" .-x EX["quant.execution<br/>quant.broker"]
    T5 -. "must not import" .-x T3

    classDef tier fill:#2f6f8f,stroke:#17445a,color:#ffffff
    classDef exec fill:#3f7d58,stroke:#1f4a32,color:#ffffff
    class T1,T2,T3,T4,T5 tier
    class EX exec
```

**In plain words.** Higher floors may call down; lower floors never call up. The data layer does
not know experiments exist, and the signal layer does not know brokers exist.

The rules are nine import-linter contracts in `.importlinter`, checked in CI on every pull
request:

| Contract | What it guarantees |
| --- | --- |
| Tier spine | `web` > `reports` > `experiment` > `alpha` > `data`; imports only point down |
| Alpha ↛ execution, broker | Research cannot reach a broker except through a certified book |
| Data ↛ experiment | The data layer stays reusable without the research stack |
| Alpha ↛ web | Presentation stays above signal |
| Three seals | The modules that mint `TradableToken`, battery results and boot-reconcile proofs each have exactly one permitted importer |
| Acyclic siblings | Top-level packages form no import cycles |

Extension happens at four seams, each an abstract base class with its contract pinned by tests:

| Seam | File | Swap it to |
| --- | --- | --- |
| `DataSource` | `src/quant/data/base.py` | add a data vendor |
| `Factor` | `src/quant/alpha/base.py` | add a signal |
| `Strategy` | `src/quant/strategy/base.py` | add a trading rule, engine-agnostic |
| `BaseBroker` | `src/quant/broker/base.py` | add a venue |

A new market is a YAML file in `config/markets/` (sessions, fees, lot size, trade mode) plus a
symbol prefix. No strategy code changes.

## 6. How the code gets built

The same idea — nothing counts until a gate says so — applies to the engineering process.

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

**In plain words.** One manager hands out numbered jobs. Each worker gets a private copy of the
workshop, so nobody trips over anybody else, and a finished job only counts once the inspectors
sign it off.

| Layer | What runs | When |
| --- | --- | --- |
| Agent hook | Blocks the supervisor from editing the primary checkout | every edit |
| `pre-commit` | ruff, mypy strict, strict docs build | every commit |
| `pre-push` | documentation governance, probes | every push |
| CI | lint, types, 4,800+ tests, import-linter tiers, docs governance | every pull request (required) |
| Review loop | AI-reviewer, human and CI findings → structured inbox → action plan | until the inbox is empty |

### Probes before claims

A defect report is only a hypothesis until code can demonstrate it
([ADR-0012](docs/adr/0012-findings-carry-executable-probes.md)).

```mermaid
flowchart TB
    S["Suspicion<br/>'this looks broken'"] --> P{"Can you write<br/>a probe that fails?"}
    P -- "no" --> D(["Dropped · not a defect"])
    P -- "yes, plus a positive control" --> T["Ticket filed<br/>probe is red"]
    T --> F["Fix merged<br/>probe turns green"]
    F --> X["Strict xfail<br/>turns CI red"]
    X --> C(["Ticket closed<br/>probe stays as a regression test"])

    classDef gate fill:#d97757,stroke:#8a3b20,color:#ffffff
    classDef ok fill:#3f7d58,stroke:#1f4a32,color:#ffffff
    class P gate
    class C ok
```

**In plain words.** "I think the smoke alarm is broken" is not a bug report. Light a match under
it. If it stays silent you have a ticket; and you also test a second alarm that you know works,
so you can be sure the match was real.

This rule exists because of a measurement: in one architecture review, 5 of 8 confidently stated
defects turned out to be wrong or overstated once someone ran the check. There are 75 probes in
`tests/probes/` today.

## 7. Design principles

1. **Evidence over narrative.** A claim about a strategy needs a ledger row; a claim about a bug
   needs a probe; a claim in a document needs a path that exists.
2. **One chokepoint per decision.** One function issues verdicts, one function certifies a book,
   one file is the agent instruction source. Fewer doors, fewer side doors.
3. **Make the wrong thing unrepresentable.** Sealed tokens and import contracts, rather than
   conventions people are asked to remember.
4. **Store facts, compute views.** Raw data and experiment verdicts are append-only; everything
   else is derived and can be recomputed.
5. **Narrow seams, thin adapters.** Four base classes absorb every vendor, venue and market.
6. **Constraints in CI, not in prose.** If a rule matters it is a test, a hook or a contract.
7. **Negative results are assets.** 539 recorded REJECTs are what makes the 21 PASSes mean
   something.
