# Crypto options book — from VRP diagnostic to a gated sell-vol pod

_2026-07-22. Status: IN PROGRESS. Parent `qs-cob`; phases `qs-cob0`..`qs-cob5` + `qs-cob-eth`.
Landed (#477, cloud, fornax-independent): `qs-cob2` Black-Scholes pricing/greeks core
(`quant.data.options.black_scholes`) + `qs-cob0` option-code grammar
(`quant.data.options.instrument`) — the pure halves. Remaining phases need fornax (see Relay)._
_Handoff target: **fornax** for every data/execution phase (the raw option chain and the
book-level e2e both need the SOT host); the pure pricing/greeks phase (`qs-cob2`) is
weak-model-safe (hermetic, tests-as-spec)._

## Why

A user with small capital asked the obvious question: can this framework reproduce the
"100x crypto options" P&L that circulates on Twitter, as a small-stakes gamble? The honest
answer (research-log 2026-07-22) is **no** — a 100x is a survivorship draw on a negative-EV
long-option lottery, not a reproducible method. But the *inverse* trade — being the
insurance **seller** and harvesting the variance risk premium (VRP) — is a real, studied
edge, and the on-hand crypto data already shows the premium is there and, if anything,
**fatter than equities**:

- `research/crypto_vrp_e2e.py` (tradable overlay, gated): VRP-timing a long-BTC book
  beats buy-and-hold on drawdown (MaxDD −42%/−46% vs −53%) and Sharpe (0.78/0.87 vs
  0.69) — but **all variants REJECT** (DVOL sample starts 2021-03; ~0.9 correlation to
  BTC beta; DSR gate unmet). Timing spot with VRP is not established.
- `research/crypto_vrp_harvest_e2e.py` (diagnostic, NOT gated): the naked short-variance
  carry on BTC runs at **~2.6 naked Sharpe, 80% up-days**, but that is an explicit **upper
  bound** — no bid/ask, no margin, no gap-through, no delta-hedge slippage — and the payoff
  is the textbook "collect rent, blow up" shape (worst day −0.023 variance, one bad day
  erases ~1.3 months of rent).

The premium existing is what makes this build worth scoping. What it does **not** settle is
whether a *real, chain-traded, delta-hedged, cost-laden* seller book survives the double
gate. That question cannot be answered with the DVOL index alone — it needs the per-strike
option chain, greeks, and an execution model. **This spec is the plumbing to get an honest
answer, not a promise that the answer is yes.**

Positioning discipline (unchanged from `src/quant/data/options/__init__.py`): the CN option
subpackage is deliberately *overlay-only* because there is no tradable sell-side venue wired.
This spec is exactly the work that would give crypto one — so it must clear the same bar the
rest of the repo does, or stay a diagnostic.

## Non-goals

- **Not** a long-option / lottery-ticket book. Buying convexity is a sized, ring-fenced
  ≤2–5% sleeve (a risk-budget decision, not alpha) and needs none of this machinery.
- **Not** relaxing costs, lot sizes, or the double gate because capital is small
  (`CLAUDE.md` §资金规模). Capacity (F4) is an upper-bound report, never a kill gate.
- **Not** an equity/CN options venue — Deribit (BTC/ETH) first; OKX options is a later
  adapter mirror once the seam is proven.

## What exists today (reuse, do not re-build)

| Piece | Where | Role in this build |
| --- | --- | --- |
| DVOL implied-vol index | `data/macro/sources/deribit_src.py` | regime feature + IV sanity check vs chain |
| Deribit funding (keyless) | `data/funding/deribit.py` | perp leg funding for the hedge |
| BS implied-vol inversion | `data/options/provider.py::bs_implied_vol` | reuse/generalize for per-strike IV |
| VRP / skew / risk-off overlay | `data/options/signals.py` | the sizing gate on top of the seller book |
| `short_variance_carry` | `macro/indicators.py` | the pre-build diagnostic (this session) |
| Gated harness | `experiment/harness.py::run_experiment` | research gate (VectorEngine / DSR / PBO) |
| Book-level e2e | `experiment/book_e2e.py::BookNautilusEngine` | execution gate (`promote` = both) |

## Design — five seams, four ABCs, no parallel API

The rule (`CLAUDE.md`): extend the four ABCs, do not start a parallel options stack. The
option instrument is the one genuinely new primitive; everything downstream is an adapter.

### Phase 0 — `crypto.option` Symbol + market (`qs-cob0`, fornax not required)

`Symbol.kind` already reserves `"option"`. Define the code grammar to mirror Deribit's
instrument names so the round-trip is lossless:

```
crypto.option.BTC-28MAR25-100000-C     # <underlying>-<expiry>-<strike>-<C|P>
```

- Add `config/markets/crypto_option.yaml` (mirror `crypto_spot.yaml`): `calendar: 24x7`,
  `settlement: T+0`, `allow_short: true`, and a **contract multiplier / min-tick** block —
  Deribit BTC options are 1 contract = 1 BTC, priced in BTC, min tick 0.0005 BTC. These are
  hard structural constraints (`MarketStructure`), not fees, and **do not relax for small
  capital**.
- Extend `MarketStructure` with an `option` trade-mode that carries `right`, `strike`,
  `expiry` so the leak/trade-mode gates can reason about expiry (no trading a contract past
  its expiry; no PIT peeking at a strike that had not listed yet).
- Tests-as-spec: parse/round-trip every Deribit name shape; reject malformed
  (mirror `tests/core/test_symbols.py`).

### Phase 1 — Deribit option-chain raw zone + `RawSource` adapter (`qs-cob1`, ⚑ fornax)

The chain is the expensive, missing datum. Follow the data-plane contract (`raw → bars →
panel`, ADR-0002): **only raw is materialized**; IV/greeks panels are schema-on-read.

- `raw/deribit_options/<currency>/<date>/…parquet` under the fornax data_lake — per-day
  snapshots of the chain: `instrument, ts, underlying_index, strike, expiry, right,
  bid, ask, mark_price, mark_iv, delta, gamma, vega, theta, open_interest, volume`.
- Ingest: Deribit public `get_book_summary_by_currency` + `get_instruments` (keyless,
  cloud-reachable for *live* snapshots) accumulated forward; **historical** depth is the
  hard part — Deribit's public history is thin, so a paid vendor (Tardis / Amberdata /
  Laevitas) is the realistic backfill. **This is a DATA-BLOCKED axis until backfill lands**
  — label it so, exactly as `qs-tp3` (Trends) is labeled, and do not fake depth.
- `DeribitOptionChainSource(RawSource)`: `.available()` gates off-host (returns empty,
  never raises — mirror `OptionVolProvider`); on fornax it reads the raw zone.
- `audit_bars`/`audit_universe` equivalents for the chain (stale-quote, crossed-book,
  zero-OI strikes dropped) before anything is tradable.

### Phase 2 — pricing + greeks module (`qs-cob2`, weak-model-safe, hermetic)

- Generalize `bs_implied_vol` beyond the ATM `spot≈strike` shortcut to a full BS surface:
  per-strike IV, delta/gamma/vega/theta, and a variance-swap fair-strike (the replication
  the carry proxy approximated). Pure functions on synthetic frames, unit-tested with no
  network — this is the one phase Cursor Auto/Composer can own.
- Cross-check the module's ATM IV against Deribit `mark_iv` and against the DVOL index
  (reconciliation, mirror `deribit.py::reconcile_funding`): a >X vol-point divergence is a
  data or model bug, surfaced, not smoothed.

### Phase 3 — options order model in a broker adapter (`qs-cob3`, ⚑ fornax/live)

- Extend `BaseBroker` (NOT a new ABC) with an option order path: `submit` an
  `crypto.option.*` symbol, model **margin** (Deribit portfolio margin), assignment/expiry
  settlement, and the **real seller frictions** the diagnostic ignored — bid/ask on the
  option, funding on the perp hedge, liquidation gap-through.
- `BrokerRouter.for_symbol()` already dispatches on the Symbol prefix — wire
  `crypto.option` → the Deribit options broker; paper-first (`broker/paper.py` mirror) so it
  is testable with no venue.
- The delta hedge (short-straddle → delta-neutral via BTC-PERPETUAL) is a `Strategy`, not
  special-cased in the broker.

### Phase 4 — the sell-vol Strategy + research gate (`qs-cob4`, ⚑ fornax)

- A `Strategy` (engine-agnostic) that sells the ~30-delta strangle / ATM straddle, delta-
  hedges on the perp, sized by the `VrpRegimeOverlay` (risk-off in DVOL/skew stress) and a
  10% vol-target (repo default). VRP-timing the *entry* is where the (rejected) overlay work
  is recycled honestly — as sizing, not as the alpha claim.
- Run through `run_experiment` with `market="crypto.option"`, `cost_scenario` = measured
  Deribit option spreads (NOT the spot 12 bps — options spreads are far wider), honest
  `n_trials` for every strike/delta/tenor grid point, and **mandatory crisis-window
  reporting** (2021-05, 2022 LUNA/FTX) — a short-vol book's verdict is not honest without
  them. **REJECT is the expected, acceptable outcome.**

### Phase 5 — execution gate + promote (`qs-cob5`, ⚑ fornax)

- `book_e2e` / `BookNautilusEngine` with the option order model: does the research-gate
  Sharpe survive real fills, margin, and the CAGR gap check (`book_e2e_check`)?
- **Confirmed** only when research AND execution both pass (`promote`). Until then it is a
  diagnostic, sizing input, or REJECT — never "confirmed", never real capital.

## Risks / honesty ledger

- **Data backfill is the gating risk.** Without paid historical chain depth this is
  DATA-BLOCKED past live-forward accumulation; say so, don't fabricate a backtest on 6
  months of self-collected snapshots and call it a verdict.
- **The naked 2.6 Sharpe will shrink hard.** Option bid/ask, portfolio-margin haircuts,
  liquidation gap-through, and hedge slippage are precisely what the diagnostic could not
  price. Expect the honest, cost-laden number to be a fraction of it — possibly a REJECT.
- **Left-tail / short-gamma is the whole risk.** Position caps and tail-hedge (a small long
  wing, family-6 #48) are structural requirements, not optimizations. A book that clears the
  gate on smooth rent but has no wing is not shippable.
- **Small capital ≠ relaxed constraints.** Deribit min contract sizes and option spreads
  bite *harder* at small size; capacity here is a floor problem, not the usual ceiling.

## Acceptance

1. `crypto.option` symbols parse/round-trip; `crypto_option.yaml` structural constraints
   enforced by `MarketStructure` (Phase 0, testable now).
2. Pricing/greeks module reconciles with Deribit `mark_iv` + DVOL within tolerance (Phase 2,
   hermetic).
3. A sell-vol `Strategy` runs end-to-end through `run_experiment` with option-grade costs and
   crisis windows — verdict reported honestly, REJECT allowed (Phase 4).
4. `book_e2e` execution gate run; `promote` only on both gates green (Phase 5).
5. Every phase blocked on fornax data is **labeled DATA-BLOCKED**, not silently skipped.

## Relay

bd is unavailable on the cloud build host. **Correction to the original plan:** the mirror
`research/backlog/tickets.jsonl` is a *read-only projection* of bd —
`scripts/refresh_ticket_mirror.sh` (`bd export`) regenerates it wholesale, so rows written
straight into the mirror do **not** persist. (The `qs-cob*` rows added to the mirror in #474 were
overwritten by the next `bd export` in #476 — exactly this failure mode.) So the durable ticket
source is **this document** (phases + acceptance above), and the remaining phases are handed off as
a batch seeder: **`scripts/seed_crypto_options_tickets.sh`** — run it once **on a fornax/bd host**
to create the whole epic + phase graph (correct priorities, `blocked-by` edges, DATA-BLOCKED
label, per-ticket acceptance/context), then `bd dolt push`. It supports `--dry-run`, and was
validated against a throwaway bd DB so `bd ready` surfaces exactly the startable set
(`qs-cob0` market-yaml, `qs-cob1` chain-data, `qs-cob-eth`) with `qs-cob2..5` gated open. Another
session can then work the graph end to end.

Dependency graph the seeder builds (→ = blocked-by):

```
qs-cob (epic)
├─ qs-cob0  market yaml + MarketStructure option mode   (ready; parser landed #477)
├─ qs-cob1  Deribit chain raw + adapter  [DATA-BLOCKED] (ready; live-forward can start, backfill blocked)
├─ qs-cob2  greeks ↔ mark_iv reconciliation  → qs-cob1  (core landed #477)
├─ qs-cob3  options order model in BaseBroker → qs-cob0
├─ qs-cob4  sell-vol Strategy + research gate → qs-cob1, qs-cob3
├─ qs-cob5  book_e2e execution gate + promote → qs-cob4
└─ qs-cob-eth  ETH VRP extension (seed ETH spot)        (ready; independent, P3)
```

Status for the seed (mark landed as closed, the rest open):

| Ticket | Phase | State |
| --- | --- | --- |
| `qs-cob0` | crypto.option Symbol grammar + market yaml | **code grammar landed (#477)**; market-yaml registration remains |
| `qs-cob2` | pricing + greeks | **BS core landed (#477)**; greeks-vs-`mark_iv` reconciliation remains (needs chain) |
| `qs-cob1` | Deribit chain raw + adapter | open — **DATA-BLOCKED** on historical backfill |
| `qs-cob3` | options order model in `BaseBroker` | open (fornax/live) |
| `qs-cob4` | sell-vol `Strategy` + research gate | open (fornax) |
| `qs-cob5` | `book_e2e` execution gate + promote | open (fornax) |
| `qs-cob-eth` | ETH VRP extension (seed ETH spot) | open |
