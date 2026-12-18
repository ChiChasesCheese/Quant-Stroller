# ADR-0011 · DecisionMoment becomes the single time primitive, Cadence is demoted to a constructor

**Status** Accepted · **Date** 2026-07-28 · **Follows** ADR-0010 (the criterion left by the
parallel-abstraction audit, "the same thing with two models") · Detailed design
`docs/superpowers/specs/2026-07-28-moment-primitive-unification.md`

## Context

When auditing parallel abstractions, ADR-0010 marked "the same thing with two models" as the
signal for retirement (the `core.types.Order` state mapping table). The same judgment applies
unchanged to **time**; nobody had pointed it out at the time:

- **`src/quant/strategy/contract.py`** (newly landed 2026-07-28 with the lifecycle contract):
  `SessionAnchor` has only `OPEN`/`CLOSE` (`:76-77`); `DecisionMoment.at` is a single `dt.time`
  (`:86`); `next_utc()` hardcodes `+= timedelta(days=1)` (`:97`), so daily is the only period it
  can express; a market with no session (such as `crypto.spot`) raises directly (`:113-118`).
- **`src/quant/core/cadence.py`** (qs-lve.12, landed earlier): `Cadence{DAILY,MINUTE,SECOND,TICK}`
  (`:72-78`), `CadencePlan` (`:259-300`); `BookSpec.cadence` (`papertrack/spec.py:156`) is
  already wired.
- `contract.py` **never references `Cadence`**, and `cadence.py` does not know `DecisionMoment`
  exists. The two models are each complete, each pinned down by its own tests, and unaware of
  each other.
- **`BookSpec` has no `moments` field at all**: `getattr(spec, "moments", None)` in `moments_of`
  (`contract.py:140`) is always `None`, and both registered books (`overnight_etf`/
  `us_diversified`, `papertrack/books.py:154-155`) all go through the `mark_fields` fallback. The
  declarative path exists and has zero consumers.

The full evidence, plus a latent problem newly found during this ticket's check
(`ENTRY_INSET`/`EXIT_INSET` hardcoded into the shared constructor instead of declared by the
book itself), is in §1 of the design spec.

**Why "multiple coexisting implementations" is not a tolerable hygiene issue but a
regulator-attested risk category**: the SEC order on the 2012 Knight Capital $440M incident
(<https://www.sec.gov/newsroom/press-releases/2013-222>) records the technical facts: in 2005 an
existing order-routing flag was reused to activate a new feature, and an old code path
deactivated in 2003 stayed in production **uncleaned for nine years**; in 2012 a deployment
reached only 7 of 8 servers, and on the 8th that dead code path was reactivated, causing the
incident. This is not an intuition of the "an AI agent might pick the wrong one" kind; it is a
class of consequence established by a regulatory investigation. The two time models in this repo,
plus `next_fire_utc`/`_EXCHANGE_TZ` in `overnight_etf.py` already confirmed as dead code (design
spec §4 Q5), are an early form of the same risk.

## Whether merging holds: criterion and conclusion (not a presumed conclusion)

The shared criterion of Sandi Metz's "The Wrong Abstraction"
(<https://sandimetz.com/blog/2016/1/20/the-wrong-abstraction>) and the false-abstraction
antipattern (<https://mortoray.com/the-false-abstraction-antipattern/>): **the wrong abstraction
is worse than duplication**. So this ticket first did a difference comparison and treated
"unification" as a conclusion that needs to be proven, not a presumed one (design spec §2 has the
two full difference tables; only the conclusions are excerpted here):

- **Model A (`SessionAnchor`/`DecisionMoment`) vs model B (`Cadence`/`CadencePlan`)**: of 6
  comparable dimensions, 5 can be strictly absorbed into the single input "`moments` declaration
  + market calendar" (3 of which are **strict generalizations**, covering shapes the old model
  cannot express, such as "every 5 minutes"); the 6th (whether "action rhythm" and "data
  resolution" are always the same thing) is a theoretical difference recorded but not handled for
  now: zero real books touch it, and by the rule of three we do not split in advance.
  **→ Merging holds.**
- **Inside the unified `DecisionMoment`, three concrete shapes**: after checking the
  `nautilus_trader==1.221.0` `Clock` API, `SessionMoment`/`PeriodicMoment` are identical on every
  dimension (trigger mechanism, whether `next_utc()` is meaningful, whether `VectorEngine` can
  evaluate it, whether an annualization factor can be computed on its own), both being the timer
  type, while `EventMoment` differs on every dimension (reactive; `next_utc()` is meaningless, it
  cannot be natively evaluated by the research gate, and it needs a throttle).
  **→ The first two merge, but `EventMoment` cannot be forced into the same implementation
  path.** The correct structure is two layers:
  `DecisionMoment = TimerMoment(SessionMoment | PeriodicMoment) | EventMoment`. The declaration
  layer is unified (`BookSpec.moments` only needs to "enumerate moments, regardless of shape"),
  while the **implementation layer ("how it becomes a scheduled action") explicitly forks into
  `TimerMoment`/`EventMoment` and does not pretend to be unified**. This matches the repo's
  existing pattern for the four ABC seams (`DataSource`/`Factor`/`Strategy`/`BaseBroker`), "one
  declarative interface, multiple implementation strategies"; it is not a new invention.

## Decision

1. **`DecisionMoment` becomes the declaration layer of the single time primitive**, in two
   layers:
   - `TimerMoment` (timer type, `next_utc()` is meaningful, compiled directly to Nautilus
     `Clock.set_timer`/`set_time_alert`):
     - `SessionMoment(anchor, inset)`: a direct move of the current behavior, behavior
       unchanged; `inset` changes from "inferred back from the anchor" to a field the moment
       declares itself (fixing the latent problem in the fourth piece of evidence in design spec
       §1).
     - `PeriodicMoment(every, within)`: new, `within: "session" | "24x7"`, giving markets with
       no open/close, such as crypto, a way forward.
   - `EventMoment(on, throttle)`: reactive, does not go through `Clock`, compiled to a
     subscription (`on_quote_tick`/`on_trade_tick`) + a callback that applies `throttle`;
     `throttle` is **required** (reasons below).
2. **`Cadence` is demoted to a constructor of `DecisionMoment`, no longer a parallel concept.**
   `Cadence.MINUTE` expands to `(PeriodicMoment(every=1min, within="session"),)`; the four
   derivations of `CadencePlan` (`engine_path`/`bar_freq`/`session_aware`/`periods_per_year`) are
   kept but generalized into functions of the `moments` type combination + market calendar (no
   longer fields declared separately from `moments` that can drift on their own), and this
   generalization **strictly covers** the old four-tier lookup: the old `Cadence.MINUTE` is
   hardcoded to 1 minute and cannot express the "every 5 minutes" that qs-uci7 needs, while the
   new formula can.
3. **`BookSpec.moments` is promoted to a first-class field; `mark_fields` is demoted to a derived
   property**, defined only when a book uses only `SessionMoment` (`PeriodicMoment`/`EventMoment`
   cannot map uniquely to an OHLC bar field: an honest capability boundary, not a regression).
4. **Moments compile to existing Nautilus primitives, not a new scheduler.**
   `SessionMoment`/`PeriodicMoment` map directly to a single `Clock.set_timer(...)` call (the
   `stop_time` parameter of `PeriodicMoment(within="session")` lets the Clock natively do the
   session-window clipping, so the execution layer need not implement an RTH mask again);
   `EventMoment` maps to "subscription + throttled callback". The throttle **mechanism** can
   borrow `nautilus_trader.common.component.Throttler` (a generic message rate-limiting
   primitive; this ticket checked the signature and confirmed it is not specific to orders/
   requests), while the throttle **policy** has no precedent to copy and must be developed in
   house. The declarative design of this layer has industry counterparts (LEAN
   `Schedule.On(DateRules, TimeRules, callback)`, fetched and verified by this ticket; zipline
   `schedule_function(date_rule, time_rule)`), **but Nautilus itself has no such abstraction
   layer**, only the underlying `Clock` primitive. So this adds a declarative shell, already
   proven in the industry, on top of Nautilus; it is not reinventing the wheel.

## Measured research gate at tick scale (the core numbers of this ticket)

ADR-0010 recorded VectorEngine 5.6ms (20 symbols × 5 folds) vs NautilusEngine 417ms (1 symbol) =
74x, and that number settled "the research gate stays on VectorEngine forever". This ticket used
controlled synthetic data (20 symbols, a 5/20 moving-average crossover signal, with rows pushed
from 2.5k to 500k per symbol, roughly the tick-by-tick volume of one active US stock for a day)
to independently measure how this ratio trends with data size (CPython 3.11.5,
`nautilus-trader==1.221.0`, `uv run python /tmp/moment_tick_bench.py`; the script is not
committed, this is a one-off measurement, output copied verbatim):

| Rows per symbol | VectorEngine (20 symbols, 5 folds) | NautilusEngine (1 symbol) | Ratio |
|---|---|---|---|
| 2,500 (daily equivalent) | 11.08ms | 106.30ms | 9.6x |
| 25,000 (minute equivalent ×10) | 39.59ms | 860.44ms | 21.7x |
| 100,000 (second equivalent ×40) | 138.58ms | 3,938.12ms | 28.4x |
| 500,000 (tick equivalent ×200) | 649.90ms | 36,991.19ms | 56.9x |

**The ratio is not constant; it worsens monotonically with data size**: 200 times the rows
worsens the ratio by about 6 times; a single `NautilusEngine` `.run()` is super-linear in time
(200 times the rows is 348 times slower), while `VectorEngine` is close to linear (59 times
slower). Converted to the research gate's actual budget: for 2000 honest trials (the typical
magnitude of "honest N" in CONTEXT.md), `VectorEngine` at the 500k rows/symbol scale covers all
20 symbols in ≈22 minutes in total; `NautilusEngine` running the same number of trials but
covering only 1 symbol takes ≈5.7 hours, and covering all 20 symbols takes ≈114 hours. **The
research gate cannot run at tick data volume; it is not merely slower.** The methodological
boundary (synthetic data uses "a row" as a proxy for event count, and does not include real
tick-level reordering/partial fills/cancel-and-resend) makes these numbers a **conservative**
estimate for `NautilusEngine`: real ticks can only be more expensive, not cheaper. The full
method and finer tiers are in design spec §4 Q1.

**Conclusion**: native tick support goes only as far as the execution/live layer
(`NautilusEngine`/the future `TradingNode`) and **never to the research gate**. This is not a new
stance of this ticket; it is the concrete cost, at tick scale, of ADR-0010's existing stance "do
not fold the research gate into Nautilus". A direct corollary: `VectorEngine` has no native
evaluation path for `EventMoment` and can only evaluate `EventMoment(throttle=Δ)` as a resampled
`PeriodicMoment(every=Δ)`; `throttle=None` (per tick) has by definition no vectorized
approximation and the research gate cannot price it, so `EventMoment.throttle` is designed as
**required**, to keep a book the research gate cannot test from quietly entering `BOOK_REGISTRY`.

## Consequences

**Positive**

- One declaration layer, not two: adding a frequency tier (minute/second/tick) no longer requires
  changing two models that do not know about each other, and the new `PeriodicMoment(every=Δ)`
  strictly covers shapes the old 4-tier lookup cannot express (such as "every 5 minutes").
- Markets with no session, such as crypto 24x7, get a way forward for the first time
  (`PeriodicMoment(within="24x7")`), with no need to fake an opening/closing time.
- **The wiring effort for `SessionMoment`/`PeriodicMoment` is an order of magnitude smaller than
  "designing a new model"**: `overnight_etf.py:107-115` already calls
  `clock.set_timer(interval=timedelta(days=1), start_time=moment.next_utc(), ...)` today, and the
  real change is replacing the literal `interval` with the `moment.interval` property
  (`SessionMoment` is always one day, `PeriodicMoment` is `every`); it is not building a
  scheduler from scratch.
- The session-window clipping of `PeriodicMoment(within="session")` is done natively by the
  `stop_time` of `Clock.set_timer`, so the execution layer need not reimplement the RTH mask
  logic.
- A latent bug is fixed along the way: `ENTRY_INSET`/`EXIT_INSET` change from a hidden table
  "inferred back from the anchor" to fields declared by `SessionMoment` itself. Today only
  `overnight_etf_book`'s direction happens not to trigger this hole; the next intraday book that
  "buys at open and sells at close" would get the inset reversed.
- The duplicated `next_fire_utc`/`_EXCHANGE_TZ` at `overnight_etf.py:44`/`:41` were checked and
  **are already dead code** (zero callers), so after unification this is a pure deletion, not a
  migration.

**Negative / risks**

- **There is no minute/tick cost model for `EventMoment` yet** (`qs-uci7` pending). Unification
  makes "declaring a minute/tick-level moment" syntactically possible, but it cannot pass the
  gate semantically. This is a pending gate that must be kept explicitly visible and must not be
  masked by the appearance of "it is wired up" (design spec §4 Q4). No `EventMoment` book should
  be considered to have passed the research gate before the minute tier of the cost model lands.
- **The throttle policy has no precedent to copy**: the mechanism can borrow `Throttler`, but
  "pure time window vs overlaid with a price-change threshold" is a business judgment we must make
  ourselves, and the acceptance criterion needs to be developed in house; it cannot be settled by
  copying Nautilus or industry convention.
- **Nautilus is not a stream-processing system and has no watermark / allowed-lateness
  mechanism**: if late-data handling is needed in future, it must be built in house and cannot
  borrow Nautilus's capabilities (design spec §8).
- **Migration risk**: both registered books today go through the `mark_fields` fallback, and
  unification requires them to declare `moments`. The safety net is `qs-x8s7` (decision-sequence
  replay + comparator): the `moments_of` output must be unchanged decision by decision, which is
  a hard acceptance criterion of the follow-up implementation ticket (`qs-ohjv`), not of this
  ticket (this ticket only writes the design).
- **The applicability of `BookSpec.mark_fields` narrows**: purely periodic/event books have no
  `mark_fields` to derive, and `VectorEngine` rejects them outright (unless approximated by
  resampling by `throttle`/`every`). This is an honest capability boundary, but it means "can
  this book run on a daily replay" changes from "always" to "depends on the declared moment
  type".
- **A theoretical difference recorded but not resolved by this ticket**: "action rhythm" (what
  moments declare: when to re-decide) and "data resolution" (cadence historically also implicitly
  described the data granularity driving the decision) happen to coincide on the two registered
  books today, but in theory they can be separated (a book decides once at the close but
  internally uses minute bars for an execution price reference). By the rule of three we do not
  split in advance, but if a book that needs them separated appears in future, handle it as an
  independent field and do not stuff it into `moments`.

## Explicitly not doing

- **No code is implemented.** This ticket (qs-r03j) delivers the ADR + design spec + `CONTEXT.md`
  terms; landing `SessionMoment`/`PeriodicMoment`/`EventMoment`/`BookSpec.moments` is in the scope
  of `qs-ohjv` and follow-up implementation tickets.
- **Does not resolve the minute/tick cost model.** `qs-uci7` has already declared "cost model
  before moment expansion"; this ADR only pins it as a gate that must pass before `EventMoment`
  lands, and does not resolve it in this ticket.
- **No third engine.** Echoing ADR-0010: `EventMoment` goes through
  `NautilusEngine`/`TradingNode` and will not spawn a new execution path between
  `VectorEngine`/`NautilusEngine`.
- **No wiring details for `EventMoment`.** How `Throttler` is applied inside the
  `subscribe_quote_ticks` callback and where throttle state is stored belong to the
  implementation ticket that turns the design into code; this ticket only pins the semantics
  (`throttle` required, mechanism may borrow `Throttler`).
- **Does not resolve late-data / watermark semantics.** It cannot be borrowed from Nautilus, needs
  a separate solution, and is out of scope for this ticket.
- **Does not split "data resolution" from "action rhythm" in advance.** Zero real books need it;
  by the rule of three it is not handled for now.
- **Does not fold as-of/knowledge time into `DecisionMoment`.** This dimension is already carried
  orthogonally by the `asof` parameter of `WeightFn(panel, asof, field)`
  (`papertrack/spec.py:24-26`) + `assert_causal`, and modeling it again would recreate a coupling
  of "two problems sharing one variable", exactly the kind of coupling this ticket opened by
  taking apart.

## References

- ADR-0010 · `docs/superpowers/specs/2026-07-28-strategy-lifecycle-contract-design.md` §1/§4
- `docs/superpowers/specs/2026-07-28-moment-primitive-unification.md` (the full evidence of this
  decision, the two difference tables, and the five questions answered one by one)
- `src/quant/strategy/contract.py`, `src/quant/core/cadence.py`,
  `src/quant/papertrack/spec.py`, `src/quant/strategy/overnight_etf.py`
- Sandi Metz, "The Wrong Abstraction" · False Abstraction Antipattern · the SEC Knight Capital
  order (<https://www.sec.gov/newsroom/press-releases/2013-222>) · LEAN `Schedule.On` · zipline
  `schedule_function` · `nautilus_trader==1.221.0` `Clock`/`Throttler`/`DataEngineConfig`/
  `BarDataWrangler` (citations and how they were verified are in the design spec's references
  section)
