# Quant framework domain vocabulary (canonical)

The repo's single canonical glossary: align with it before writing code, writing docs, or naming a
family. A plain-language explanation for readers with no background lives in
`docs/reference/glossary.md`; this file is the **convention**: one word per concept, with the
synonyms to avoid listed. Domain overview page: `docs/concepts/domain-model.md`.

## Language

### Strategy stack

**stack**:
The layer in which an experiment declares its claim. Values: `alpha | overlay | book`, recorded
on every ledger row.
_Avoid_: layer (not intuitive, deprecated; for data stages say raw/bars/panel, for the strategy
axis say stack. Historically "layer" meant two things and caused a layer mix-up incident)

**alpha**:
A stock-selection or timing signal that claims a **predictive edge**: it says "I know who will go
up / when they will go up". Single-asset timing is also alpha.
_Avoid_: strategy (too generic), factor strategy

**overlay**:
A risk/position rule applied on top of an existing book (vol-target, VRP de-risking, stop-loss).
It reshapes the return distribution and does not create edge. Its PASS must be read against the
bare benchmark without the overlay, and it cannot share a leaderboard with alpha.
_Avoid_: timing (that is an alpha claim), enhancement

**book**:
A tradable portfolio assembled from several sleeves/signals by risk budget (e.g. a risk-parity
multi-asset book).
_Avoid_: portfolio (colloquial), portfolio strategy

**sleeve**:
An independent strategy branch inside a book, with its own signal and risk budget.

### Data

**data stages: raw / bars / panel**:
Data passes through three stages from vendor to research. They are named with nouns, not L0/L1/L2
numbers:
- **raw** = the vendor's data archived as-is, the **only materialized entity** (real parquet,
  `<store>/raw/<vendor>/…`, append-only). It is private to the data layer; research code never
  opens raw files directly (enforced by `test_layer_discipline`).
- **bars** = a canonical adjusted series per instrument, `[ts,ohlcv]` (UTC, de-duplicated), a
  **logical view** computed at read time by the vendor adapter (`raw_bars` /
  `DataSource.fetch_bars`). This is the vendor-agnostic meeting point: past it, downstream no
  longer cares which vendor the data came from.
- **panel** = an aligned date×code cross-section + PIT mask + cleaning, a **logical view**
  computed at read time per market (`ohlcv_panels`; the generic cadence primitive is
  `panel_view`. The old `UniversePanel` Protocol was removed).
raw is the entity; bars/panel are its read-time views (schema-on-read, never written to disk).
Research and backtests may only touch bars/panel; CI enforces this.
_Avoid_: **lake** (the old nickname for the whole pipeline: it meant several things, and the
implementation at the time was only a single-source EODHD archive; deprecated, see ADR-0002);
**L0/L1/L2 and "layer"** (the numbers are not intuitive, and "layer" is confused with the
strategy stack).

**archive endpoint**:
One kind of fetch the raw archiver does against a vendor (eod / div / splits / intraday /
sentiments). It is a **different print of the same instrument's data**, not an economically
independent source. Contract: ADR-0006.
_Avoid_: calling it a **data axis** (a data axis specifically means an economically independent
source, see below; eod and div are two endpoints of the same price-volume family, not two axes).

**archive tier**:
The raw archiver's fetch scheduling unit (`lists / t0 / t1 / t2 / t3`), which batches
endpoint×universe by what the daily budget allows. Resumption relies on the idempotent keys in
`_state/done.txt` (a rerun refreshes), not on `--resume`. See ADR-0006.

**adjustment basis**:
The two bases for reading bars: `adjusted` (default; OHL scaled by the vendor's `adjusted_close`,
fully adjusted for splits/dividends/spinoffs) and `raw` (as-traded prints, for audit only).
Return-oriented research **must** use adjusted (lesson of the WMT split phantom crash).
_Avoid_: using the vendor `close` directly (unadjusted, contains phantom gaps).

**PIT (point-in-time)**:
Any value is visible only after its publication date. Index membership, fundamentals, and earnings
guidance are all aligned PIT; violating this is look-ahead.
_Avoid_: backfilling history with today's list (survivorship bias)

**bar timestamp convention**:
A bar's timestamp denotes the bar's **close**, not its open; the interval a bar covers is
**left-open, right-closed** `(start, end]`. This matches NautilusTrader's rule: ordering and
look-ahead protection rest solely on `ts_init` (stable sort), and `ts_init` must be the close time
(the official rationale is that it prevents look-ahead bias); `time_bars_interval_type` also
defaults to `(start, end]`. Every `raw/bars/panel` index in the repo, and the paths where
`book_engine`/`nautilus_engine` key on `bar.ts_event`, must obey the same convention. If another
vendor's raw timestamps have different semantics (open vs close), normalizing them to this
convention is the adapter's responsibility, not downstream's.
_Avoid_: assuming a vendor's raw timestamp is "obviously" the close without verifying; passing an
open-time timestamp straight through to `ts_event`/the panel index without normalizing

**bundle**:
The set of data panels for one experiment (`close/high/...` plus declared non-price panels),
resolved and injected by providers.

**data axis**:
One economically independent kind of data source (earnings guidance / margin financing /
dragon-tiger list / options), integrated through one DataProvider.
_Avoid_: treating a vendor fetch endpoint (eod/div/splits) as an axis: that is an **archive
endpoint**. An axis is served by a provider via requirement keys and can materialize across several
endpoints (e.g. the total-return axis consumes the eod+div endpoints).

### Alpha production

**AlphaDef**:
A declarative alpha artifact: formula + `data_requirements` + market + honest N. It only declares
"what data is needed and what transform to apply", and contains nothing about fetching or backtest
mechanics.
_Avoid_: hardcoding an alpha in a script loop

**DataProvider**:
An adapter that supplies named panels by requirement key (`ohlcv`/`fundamental`/`guidance`/
`short`/`macro`/...). Adding a data axis = adding a provider, with zero change to the queue.

**resolve_bundle**:
Hands `data_requirements` to the list of providers and merges the result into one experiment's
**bundle**. A missing axis raises `LookupError`; a duplicate panel key raises `ValueError` (silent
overwrite is forbidden).

**cross-modal**:
Formulas/mining that consume both price-volume and non-price axes (fundamentals / short interest /
macro). Entry point: `mine_from_requirements` → `resolve_bundle` → jungle DSL (allowlist = bundle
keys).
_Avoid_: writing cross-modal as a second miner API; pretending to have searched non-price axes on
an OHLCV-only proposer

**short_interest vs short_ratio**:
- **short_interest** = US FINRA short positions (ShortInterestProvider, `provides=("short",)`)
- **short_ratio** = CN margin-lending balance ratio (MarginProvider)
The two are economically similar but differ in **market and unit**; never mix the names.

**stair-step / DaysSince / OnUpdate**:
Slowly-updating panels (quarterly fundamentals) look like stairs; the jungle operators
`DaysSince`/`OnUpdate` make time-series operators interpretable on stairs, instead of computing
noise over a constant window.

**test queue (queue)**:
The data-agnostic runner (`run_alpha`/`run_queue`): resolve declared data → pass the gate → write
to the ledger. Idempotent (content hash). `n_jobs>1` runs in parallel processes (joblib loky);
parallel verdicts/Sharpe are bit-identical to serial. Zoo sources (`zoo_alphas` /
`extra["library"]`) go through the same queue, with no separate API. Orchestration entry point:
`quant.experiment.alpha_queue.run_queue` (since qs-6yyk.5 there is no 1:1 Prefect flow wrapper).
_Avoid_: a hand-written serial `run_experiment` loop to run the zoo; standing up a separate
Celery/RQ

### Workflow (backlog)

**ticket**:
An open unit of work (an engineering change or a research topic), recorded in the beads ticket
database; the sole source of truth for open status. Verdict numbers belong to the ledger;
narrative conclusions belong to `docs/research-log.md` / ideas (one-way pointer).
_Avoid_: tracking tasks with `- [ ]` in markdown (status drifts; `research/backlog/*.md` is
retired and gitignored); issue (generic term)

**research loop (research state machine)**:
A durable orchestration seam `harvest→triage→propose→gate→promote→patrol`
(`quant.experiment.research_loop` + CLI `quant research-loop`), with checkpoint / HITL / replay.
It only wraps existing CLIs and does **not** produce PASS/REJECT (those still come only from
`run_experiment` / ledger / `promote`). See ADR-0007.
_Avoid_: rewriting the core in LangGraph; a second verdict API

**claim**:
Marks a ticket as owned by an executor, with a lease; when the session dies the lease expires and
is released automatically.
_Avoid_: a "claimed-by" text footnote (the old convention, with no expiry semantics)

**ready**:
The set of tickets with no open dependency and no claimant: the machine's answer to "what should
be done next".
_Avoid_: reading through backlog files by hand to pick work

**idea funnel**:
scout source → **raw idea event log** → **agent review (triage)** → prioritized ticket / archived
reject. It turns "distill + land" from manual agent work into "deterministic rails + agent
judgment"; see ADR-0005 (built on ADR-0004).

**raw idea**:
A cross-source normalized idea captured by scout (`RawIdea`); `idea_id` = content-hash (source +
natural key), so harvest is idempotent. One idea, one immutable file
`research/ideas/raw/<idea_id>.json`; this is the idea funnel's **event log (write model)**.
_Avoid_: stuffing raw ideas into `insights`' mutable per-day single file (write contention,
anti-pattern C of ADR-0004)

**triage / verdict**:
The agent's review verdict on a raw idea (`Verdict`: accept|reject|hold + priority + rationale),
one idea, one immutable file under `research/ideas/verdicts/`. **A reject is also recorded**
(looked at, said no, and why). `triage-queue` = raw minus verdicts, a **derived projection** (the
set not yet reviewed). The priority of an accept is decided by the agent (not hardcoded). Do not
confuse it with the experiment ledger's `verdict` (gate PASS/REJECT): the same word in two
different domains.
_Avoid_: not recording rejected ideas (they get reviewed again next time); using a substring
keyword bucket as the accept/reject decision

### Experiments and gates

**experiment**:
One `run_experiment` gate check, producing one ledger row.

**family**:
The unit of multiple-testing accounting: all attempts in the same research direction share one
family name, and cumulative DSR accumulates by it. **One direction gets exactly one name**:
aliases (`mvt_mom` ≡ `macro_vol_target_momentum`) inflate the scoreboard and drop trials from the
cumulative N.
_Avoid_: giving one strategy several family names

**n_trials / cum_trials (honest N)**:
The number of attempts paid for in this run / cumulatively for that direction. DSR charges for the
**whole search**, not only the survivors.

**DSR (Deflated Sharpe)**:
The "probability it is real" after discounting Sharpe by the honest N. The threshold is 0.95.

**gate / verdict**:
A single check (data quality / truncation invariance / trade_mode / cost / DSR) / the aggregate
verdict (PASS/REJECT).
**What PASS means depends on the stack**: for alpha, PASS = has edge; for overlay, PASS is not
alpha.

**canonical / scratch ledger**:
The two have **the same format but different standing**, distinguished by the `LedgerRoot` type
(ADR-0009). The **canonical ledger** is the sole SoT **and the base for cumulative
multiple-testing charges**; it lives **outside** the git worktree (`$QUANT_LEDGER`, default
`~/.quant/ledger`), shared by every worktree/session on the machine, and `git clean` cannot wipe
it. A **scratch ledger** is a disposable batch-run directory; a bare `Path` is always treated as
scratch (the conservative direction). Iron rule **never-lenient**: when a scratch ledger computes
charges it **reads the canonical ledger too**, so switching the root never buys a cheaper DSR
penalty; the reverse (scratch searches counting toward the future) must be explicit via
`promote_scratch`. The git repo keeps only a **derived** single-file snapshot
`research/ledger_snapshot.parquet`, for read-only cloud consumers (web/docs), isomorphic to the
beads `tickets.jsonl` mirror.

**ledger**:
The append-only record of verdicts and the **sole source of truth** for verdict numbers: **one
immutable parquet per run** (`{exp_id}.parquet`), i.e. an **event log (write model)**: lock-free
parallel writes, idempotent, pushable straight to main. The ledger records **verdicts**; the
vault records **objects**. **Deliberately not migrated to an RDBMS / single mutable store** (that
would invite write contention; the perceived "hard to maintain" comes from alias / reference /
schema-semantics problems, not storage), see ADR-0004.
_Avoid_: imagining the ledger as a mutable database table (it is an immutable event log)

**projection (read model)**:
An aggregate view computed on top of the ledger event log: the **scoreboard** (ranking by
stack/family) and **family_history** (cumulative cum_trials/DSR). **Not a source of truth**: at
the current scale, recomputing from the full table on each read is fine; if it gets heavy,
materialize it as a derived mart with dbt per ADR-0003 (the same snapshot pattern as the
`factor catalog`), **leaving the underlying log untouched**.
_Avoid_: persisting a projection as a source of truth (it drifts); taking "recompute the full
table on every read" as a given and wrongly concluding "we need a DB"

**vault**:
Persistent storage for research objects such as factor values and equity curves (parquet + meta).

**dual gate**:
The research gate (VectorEngine: purged-CV/DSR/cost) AND the execution gate (NautilusEngine: real
fills). `confirmed` = both true; passing only the research gate makes a candidate.

**deployable**:
`confirmed AND incubation.passed`: passing the dual gate in backtest is only the entry ticket;
after the decision the book must also spend a real calendar incubation period on papertrack
(broker=`paper`) before deployment is allowed. See `incubation_gate` /
`promote(..., incubation_returns=)`.
_Avoid_: treating confirmed as safe for real money; inventing a fourth sealed type (e.g.
DryRunReady) that collides with paper dry-run / confirmed / deployable. The kuuy colloquial
"dry-run-ready" = the operational ready state of being attached to papertrack after confirmed; it
is not a new seal.

**DecayMonitor / DecayReport**:
Folds OOS `sharpe_decay` + live-vs-paper `reconcile` + `incubation_gate` into one deep-module
output (`evaluate → DecayReport`: verdict/who_loses/next_action). Patrol / the research desk
consume the projection and do not invent their own algorithm.
_Avoid_: recomputing half-window Sharpe in web/CLI; reading thin overlap (n≈0) as OK

**ReportCard**:
A ledger/scoreboard row → a research-desk summary card, with fields aligned to DecayReport
(`mechanism`/`who_loses`/`n_trials`/`blocked_by`/`next_action`). Entry points:
`report_card_from_row` + `GET /api/reports/desk/report-card`.
_Avoid_: inventing a separate set of narrative field names for ideas/desk

**DeskProjection**:
The research desk's read-only seam: `health` / `decay` / `report_card` assemble projections from
decay+routine JSONL and the ledger; `FileDeskProjection` holds the path details. The web/desk
routes depend only on `DeskProjection` and never touch `DEFAULT_DECAY_ALERT_PATH` / JSONL I/O
directly.
_Avoid_: scattering paths/JSONL across the presentation tier; re-running `DecayMonitor.evaluate`
on the request path

**TrackingSink**:
A **sidecar** for experiment tracking such as MLflow/W&B (ADR-0004: the ledger remains the SoT).
Defaults to `NullTrackingSink`; an unknown backend warns and falls back to Null, and a failure
must not block the research gate.
_Avoid_: treating the tracker as the source of truth for verdicts

**family `crossmodal_jungle`**:
The sole family name for the cross-modal jungle mining direction (price × fundamentals / short
interest / macro search). It picks up the space pointed to by the alpha-zoo price-volume-only
REJECT; PASS is not the goal, the honest `n_trials` = search size is.

**lead**:
A strong signal that did not pass the gate but has a credible mechanism and deserves further
validation (internal jargon, e.g. guidance PEAD×momentum).
_Avoid_: deploying a lead as if it were confirmed

**weak-lead**:
A candidate judged REJECT but **not yet dead**: it has OOS edge and DSR falls just short. **It is
not a state to leave hanging indefinitely**: re-review must follow the protocol (carry the
cumulative `n_trials` forward without reset, fix known measurement biases first, and write the
conclusion, positive or negative, back to the research ledger).
_Avoid_: picking a weak-lead back up weeks later as "almost made it" while dropping its original
multiple-testing debt

**construction death**:
A third way to die (distinct from overfitting death and cost-wall death): the signal and the alpha
are both there, but **the portfolio construction itself carries an unrecognized exposure** that
makes net return negative. Typical case: dollar-neutral ≠ beta-neutral, and the negative Sharpe of
a cross-sectional long-short is really unhedged short beta.
_Avoid_: misjudging construction death as "the anomaly is invalid"; reporting a cross-sectional
long-short Sharpe without also reporting the **realized beta** (causal rolling, never full-sample)

### Risk and attribution

**factor (risk factor / common factor)**:
An exposure dimension that measures the **co-movement** of individual stocks
(momentum/beta/size/industry…). It claims **explained variance** and makes no prediction; money
made by betting on it is beta/style, not alpha. The same mathematical object (e.g. momentum) can
be both an alpha candidate (entering the gate) and a risk factor (entering the exposure matrix):
**the role is named by the layer that consumes it**.
_Avoid_: using the bare word "factor" for an alpha candidate (in mining contexts "factor" is
qlib/industry usage and is tolerated in vault/mining contexts, but at the gate/ledger/scoreboard
always say alpha); in new code use Factor to name alpha-side objects (except the legacy
`alpha/base.Factor` ABC, which is the compute interface of an alpha signal)

**specific / idio (idiosyncratic return)**:
The ε in r = B·f + ε: the stock return left over after stripping out all **modeled** factors.
Specific is relative to the model: the more complete the factor set, the closer it gets to pure
stock alpha. It is what pod mode aims to earn and purify.
_Avoid_: reading "large specific" as "strong stock-picking ability" (when the model's factors are
incomplete, specific contains unmodeled co-movement)

**factor share**:
The book's cumulative factor PnL ÷ cumulative total PnL. The **acceptance metric** for a
neutralized book (should be ≈0).
_Avoid_: reading it as model explanatory power. Distinguish two R²s: the model's cross-sectional
R² should be as high as possible (a more complete ruler), while the book's R² on the factors
(≈ factor share) is the one to push down to 0 (see `docs/diary/2026-07-07.md`)

**neutralize**:
Projects the book weights onto the orthogonal complement of the factor exposures (B'w=0), washing
out common-factor exposure and keeping specific. **It only purifies and creates no alpha**.
_Avoid_: "fully neutralize and then catch alpha" (a book with no real stock-picking edge is zero
after neutralization; neutralize exposures that are uncompensated and cheap to hedge, and keep
"the thesis itself" exposures, such as micro-cap size, explicit and under decay monitoring)

### Market and execution

**Symbol**:
The global key `<market>.<kind>.<code>` (`us.stock.AAPL`); every layer routes by the market
prefix.

**MarketStructure / trade_mode**:
A market's structural constraints (T+1 / price limits / no short selling), which causally clamp
the book; the `trade_mode` gate blocks signals that force single-stock shorts in a market where
shorting is impossible.

**venue_mode**:
The switch for which broker execution lands on: `paper` (in-memory `PaperBroker`, the default,
dry-run) / `sandbox` (broker testnet: CCXT `set_sandbox_mode` / Alpaca paper URL) / `live` (real
fills). The only switch between dry-run and live is "which broker sits behind the router"
(ADR-0008), resolved by `broker_factory` according to this mode; a `sandbox`/`live` with a missing
key, or an endpoint that contradicts the mode, is a **hard refusal** (`LiveBrokerConfigError`),
and it never silently connects to a real broker. It is a different thing from `trade_mode` (the
long/short mode gate); do not mix them.
Since qs-e1nu.8 the production book routine (`daily._run_book_path` → `_book_venue`) really reads
this switch: `paper` seeds the qs-1kr snapshot and uses a named exemption; `sandbox`/`live`
**do not seed** the snapshot (the venue's own positions are the truth), have no exemption, must
get real clearance, and must have a `trade_db_path`.
_Avoid_: reusing `trade_mode` to mean execution mode; silently connecting to a real broker by
default; pushing `venue_mode` into the strategy layer; writing `PaperBroker(...)` directly in
`src/` as a production venue, which removes this switch from that path

**execution cadence**:
Daily cross-sectional rebalancing goes through **reconcile-tick** (`LiveEngine`); minute/second/tick
goes through the Nautilus **`TradingNode`**. The daily path is kept with **new features frozen**
until the Node can carry daily paper + the parity golden sample, and **deprecated** after that:
the two event-driven OMS do not coexist forever (ADR-0008 2026-07-24 addendum). The research gate
is always `VectorEngine`, regardless of cadence.
_Avoid_: reading the cadence split as "two live engines forever"; adding a feed event loop to
`LiveHeartbeat` (route A, rejected); replacing ledger verdicts with TradingNode/Nautilus reports

**moment**:
The primitive for "when a book needs to re-decide": one of three shapes, `SessionMoment` (anchored
to open/close), `PeriodicMoment` (every fixed period, intraday or 24x7), `EventMoment` (triggered
by a market-data event, such as a trade tick / quote). It answers only WHEN; it does not answer at
which moment of knowledge the data slice seen by this decision is frozen (that is `asof`, an
orthogonal dimension, see ADR-0011). See ADR-0011.
_Avoid_: using a bar field (`"open"`/`"close"`) itself as the moment declaration: a field is one
engine's rendering of a moment, and a tick has no field to render

**cadence (frequency ladder step)**:
Coarse frequency labels such as `daily`/`minute`/`second`/`tick`; these are **constructors /
syntactic sugar for moment**, not a second time model parallel to moment: they expand into a set
of concrete moments (e.g. `minute` → one `PeriodicMoment` per minute). The `cadence:` declaration
on market yaml / `BookSpec` is the source of the default "when no moment is explicitly declared".
See ADR-0011; it is the same concept as the **execution cadence** entry above (where cadence
decides which live engine to use), seen from a different side, not two words.
_Avoid_: treating cadence as a field that can be declared on its own and drift away from moment

**decision sequence**:
The ordered sequence of `(moment, mark_field, target weights)` obtained by replaying a book's
moment declarations point by point over one panel. A refactor leaves behavior unchanged only if
the **decision sequence is identical entry by entry** before and after: equal returns can be two
errors cancelling each other, while equal decisions mean it really did not change. See §4 of the
lifecycle contract spec, and ADR-0011.
_Avoid_: using whether returns / the equity curve look similar, instead of an entry-by-entry
decision-sequence comparison, to judge whether a refactor changed behavior

**tradable token**:
A credential (`TradableToken`) minted by `certify_tradable()`, proving that a book passed the
"book/live contract" (it is in `BOOK_REGISTRY`, it takes real costs, and its moment can have a
clock attached). A spec that has not passed the contract cannot construct one, so it cannot be
accepted by a live node: this is not enforced at compile time but by a runtime identity check +
the import-linter `protected` contract. **It is an axis orthogonal to confirmed / deployable**: the
tradable token answers "can this book be safely given a clock and run on a live node", while
confirmed/deployable answer "has this book earned authorization for real money". A book can be
tradable (schedulable) and far from confirmed (never passed the dual gate); the two cannot
substitute for each other.
_Avoid_: treating the tradable token as a link in the confirmed/deployable seal chain; confusing
"can be scheduled" with "has authorization"

**live-arming**:
A **separate** safety precondition beyond `venue_mode="live"`: the real-money path requires
`live_armed=True` **and** that the venue has one recorded sandbox smoke test. Fail-closed: if
either is missing it is a hard refusal, and it never silently downgrades to paper.
_Avoid_: treating "a key is configured + venue_mode=live" as permission to place a real order

**boot-reconcile**:
Before a live engine sends its first order after a restart, pull the venue's real positions and
open orders and diff them against the local TradeDB (orphan open orders / missing open orders /
position mismatch); on drift, halt, and continue only with an explicit operator override. The
signature takes a `BrokerRouter`: the local ledger spans all venues, and reconciling broker by
broker would misjudge another venue's in-flight orders as missing.
_Avoid_: continuing to trade when local and venue state disagree (a restart doubles positions /
fights manual intervention)

**BootClearance**:
The **typed product** of boot-reconcile: it can only be minted by `require_aligned_boot()`, and
`LiveEngine` makes it a required field with no default. An "engine that never reconciled" is
therefore not a rule that review has to catch but a **state that cannot be constructed**. The only
legitimate bypass is the named exemption `BootClearance.for_simulated_venue(reason)` (an
in-process PaperBroker, with no external venue that could drift); it must state a reason and has
`reconciled is False`.
**Read it only through `require_reconciled(clearance, router)`** (qs-e1nu.8): `reconciled` alone
is not enough, because a **genuine** clearance can still be **the wrong one** (reconciled against
another venue / reconciled hours ago / rewritten via `replace`). The clearance is therefore bound
to the router's **object identity** (not a name fingerprint: two `PaperBroker`s have exactly the
same class name and `name`), carries a per-mint token (rewriting invalidates it), and has a
freshness limit (default 24h).
_Avoid_: making it an `Optional`/bool flag, which would make "not reconciled" the quiet default
again; writing `assert clearance.reconciled` in front of a real venue, which stops none of those
three "genuine but wrong" cases

**RiskManager vs ProtectionManager**:
Two orthogonal risk-control layers. **RiskManager** = per-order pre-trade gate (kill-switch /
reduce-only / fat-finger / exposure cap / rate limit / drawdown circuit breaker); every order goes
through `check()`. **ProtectionManager** = book/strategy-level entry-exit guard (freqtrade-style
locks), via `protected_tick`. One governs orders, the other governs the book; a single wiring each,
not two implementations of the same control.

**order lifecycle**:
A **monotonic state machine** persisted in TradeDB by `client_id` (the idempotency key): status
only moves forward (PENDING<SUBMITTED<OPEN<PARTIAL<terminal), `filled_qty` only grows, and a
terminal state is frozen. Out-of-order / duplicate venue messages **cannot move persisted state
backward**; this is the precondition for crash replay neither re-placing orders nor losing fills.
_Avoid_: letting a late-arriving OPEN turn FILLED back into unfilled

**construct**:
The signal → book construction hook (vol-target / turnover reduction), subject to the look-ahead
check inside the gate together with the signal.

**exit overlay**:
Position-level stop-loss / take-profit / trailing stop, applied to a cross-sectional book as a
weight transform (`research/xs_exits.py`, moved out of `quant.backtest` in qs-6yyk.10). It belongs
to the overlay layer.

**cost_profile**:
Three tiers of **measured** one-way cost per market (us 1/3/10, cn 10/20/45 bps), a hard
constraint that is not relaxed because capital is small. When measured cost drifts along the TCA
records, the **cost_drift** patrol raises an alert (report-only, never automatically changing the
tiers: changing tiers would break comparability of historical verdicts).

**breadth**:
The number of independent bets in a cross-section; `IR = IC × √Breadth`, and when the signal is
weak, breadth is the ceiling.

### Engineering idioms

**structural protocol decoupling**:
The standard fix when two top-level `quant.*` packages each need a concrete type from the other
but the import-linter acyclic-siblings contract (`.importlinter`) forbids the reverse import. It
is not to merge the two packages, and not to degrade to `Any`; instead, on the **consumer** side,
declare a `@runtime_checkable class _XxxLike(Protocol)` that lists only the fields/methods it
actually reads (structural typing, not nominal), which the real concrete type (usually a `frozen
dataclass`) satisfies naturally, with no explicit declaration of implementation and no import
needed. Fields are always `@property` (read-only), because in mypy's eyes the fields of a `frozen`
dataclass are read-only, and a writable attribute declaration would be structurally rejected
instead. Four places already use this same pattern (each docstring cites this entry rather than
repeating the argument):
`quant.strategy.contract.TradableBook` / `quant.strategy.book_strategy._TokenSpec` (avoiding
`quant.strategy` importing `quant.papertrack.spec.BookSpec` in reverse),
`quant.experiment.replay_decisions.ReplayableBook` (the same problem, on the `quant.experiment`
side), `quant.data.panel_view._MomentLike` (avoiding `quant.data` importing
`quant.strategy.contract.DecisionMoment` in reverse), `quant.backtest.book_engine.RiskGate`
(avoiding `quant.backtest` importing `quant.execution.risk.RiskManager` in reverse).
_Avoid_: switching to `Any` to avoid a cycle (loses type checking); forcing two protocols' field
sets into one "universal Protocol" (each consumer should declare only the fields it really
reads); using it as a general trick detached from the concrete reason "which edge is forbidden by
import-linter"

**module role and capability module (tool)**:
A classification vocabulary describing "who uses this `quant.*` module", registered in the module
map (`docs/architecture/module-map.md`, a generated artifact with a CI freshness gate): **entry**
(CLI/web/hook entry point), **wired** (has an out-of-package src consumer), **kernel**
(core/config/probes foundation), **tool** (zero cross-package importers, but with tests or a
responsibility statement: a **capability** that an agent `import`s ad hoc to get a result, with
nothing recorded; this is first-class usage in this repo), test-only, private. **A tool is not dead
code**: deleting or moving it out of the namespace must prove one of RETIRED / OUTDATED /
DUPLICATE (ADR-0013); "zero static importers" is not a reason.
_Avoid_: saying "nobody imports it" means "nobody uses it"; opening a deletion ticket straight
from a vulture/importer count; moving toolbox modules into `research/` (that moves them out of the
agent's reachable namespace)
