# ADR-0010 · Make Nautilus a hard dependency and retire parallel abstractions one by one

**Status** Accepted · **Date** 2026-07-28 · **Follows** ADR-0008 (live goes through Nautilus, not LEAN)

## Context

ADR-0008 chose Nautilus as the live/event-driven route but left it in the `[nautilus]` extra, on
the grounds of "keep the core install light". Wiring up IBKR on 2026-07-27/28 put that decision
to a real test.

**The cost of "optional", with three pieces of evidence:**

- `broker_exec_client._client_class()`: a lazy class factory, **only to avoid importing at module
  top level** (evidence correction, qs-jao4: this line originally read `ib_source._client_class()`,
  but `ib_source.py` has no such function; the real location is
  `execution/broker_exec_client.py:129`);
- `overnight_etf.build_strategy_class()`: the same trick, a second time;
- `ib_node.py` is `-> Any` throughout: Nautilus types cannot appear in signatures, so **mypy is
  largely blind in the execution layer**, which is the layer that most needs checking.

None of the three is a design; they are **workarounds**.

**What "optional" bought:** CI already installs `--extra nautilus`; the actual users are fornax
and one mac. The light core install has **no consumers**.

## Decision

1. **`nautilus_trader` is promoted from an extra to a hard dependency.** The lazy factories go
   back to ordinary classes and signatures, and mypy covers the execution layer again.
2. **Audit the parallel abstractions one by one**, with the criterion "**if we delete it, can
   Nautilus do it natively, and at what cost**", not "it looks duplicated".

## Parallel-abstraction inventory and initial verdicts

| Abstraction | Verdict | Basis |
|---|---|---|
| `VectorEngine` | **Keep** | Measured 5.6ms (20 symbols × 5-fold purged-CV) vs NautilusEngine 417ms (**1** symbol) = **74x**. The research gate must be cheap enough to run honestly thousands of times, otherwise `n_trials` starts lying, **which is far worse than being slow** |
| `BookSpec` | **Keep** | Declarative, drives all three engines; it is the carrier of "one definition, many executions" |
| `Symbol` | **Keep** | Nautilus does not model market taxonomies like `cn.stock` |
| `core.types.Order` + state mapping | **Keep** (qs-df69 ruling, 2026-07-28) | The mapping table is a **one-way narrowing translation** (1 production call site + a completeness test as backstop), not "the same thing with two models"; the 2026-07-28 addendum below corrects the basis of this row's original judgment |
| `BaseBroker` + Nautilus bridge | **Keep, and first-class** | See the next section: not a transitional artifact |
| `LiveEngine` | **Narrow (not retire), coexisting long-term with `BookStrategy`** (qs-df69 ruling, 2026-07-28) | Partially overlaps with the Nautilus execution engine in responsibility (`rejected` visibility has a native counterpart), but payability trimming / Protections / fail-closed boot reconcile are a native vacuum in Nautilus; slim it down to a "`BaseBroker` venue-specific execution shell", forking by venue capability from the `BookStrategy` path that uses Nautilus native adapters, not converging into one. Details in `docs/superpowers/specs/2026-07-28-parallel-abstraction-audit.md` |
| `order_state.py` state-transition machine | **Keep its mechanism, do not merge into Nautilus's state machine** (qs-df69 ruling, 2026-07-28) | An in-domain rule gate (judging "is this transition legal within our 7 states") is not isomorphic in semantics to Nautilus's cross-system aggregate state machine; the rejection-style concurrency control of `InFlightBarrierError` is a deliberately kept feature of this repo, not a legacy leftover. The `EXPIRED` omission in the same spec (qs-2c17) is ruled "add"; `PENDING_CANCEL`/`PENDING_REPLACE` are not added for now because they have zero producers |

## Final verdict on `BaseBroker` (added 2026-07-28)

The initial verdict listed it as "suspected retire", reasoning that the bridge looked like the
same symptom as the state mapping table. **That judgment was wrong.** The correct structure is:

```
              Strategy (knows only BookSpec)
                      │
              Nautilus execution layer
            ┌─────────┴─────────┐
   native adapters          BaseBroker + bridge (#550)
  IB / OKX / Binance        Deribit / Alpaca / future ones
```

**It is exactly the same to the strategy.** If Nautilus has a native adapter, use it; if not,
implement with `BaseBroker` and turn it into a Nautilus venue through the bridge. This is not
expediency: **Nautilus will never cover every venue**, and what we need happens to include ones
it does not cover:
~~Deribit has no native adapter, and the crypto options sell-vol pod (qs-y1na) must go through
it~~ **this verdict has been falsified; see the qs-lwdv addendum below. The Deribit native
adapter has existed since 1.222.0, and options coverage is not zero.**

So `BaseBroker` is an **extension point**, of the same nature as the four ABC seams; the bridge
is its adapter into Nautilus, not debt. But whether the Deribit slot specifically goes through
the bridge or the native adapter is now a trade-off to weigh, not a case of having no choice.

~~What truly should retire is still the state mapping table kind: the same concept with two
models.~~ **This sentence itself was also refuted (qs-df69, added 2026-07-28, see the next
section)**: the bridge and the mapping table are **both** translations, not duplicates; the
initial verdict conflated "translation" with "duplication" more than once.

## Final verdict on `core.types.Order` + state mapping (added 2026-07-28, qs-df69)

The original judgment in the row above, "the very existence of the mapping table is the evidence
of 'the same thing with two models'", **has been refuted**. Re-check in
`docs/superpowers/specs/2026-07-28-parallel-abstraction-audit.md` §1b/§4:

1. `to_nautilus_order_status` has only **1 production call site** (`broker_exec_client.py`) and
   is a **one-way narrowing translation** (our 7 states → a subset of Nautilus's 14), not "the
   same thing" maintained by two models.
2. It is a **fully explicit table + a `NotImplementedError` backstop** (the completeness test
   `test_every_broker_order_status_maps_to_nautilus_with_no_silent_default` iterates the enum),
   not a silent `dict.get` default: adding a state and forgetting to extend the table blows up on
   the spot instead of quietly mis-reconciling a live book. This design was validated by the
   `EXPIRED` omission fix (qs-2c17) ruled in the same spec: without a row added to the table, the
   test fails immediately.
3. Nautilus's official docs never state that its `OrderStatus` derives from FIX `OrdStatus`
   (tag 39); they only state that `OrderType` maps to FIX `OrdType<40>`. The three layers (the
   FIX wire protocol / Nautilus's internal aggregate state machine / our internal aggregate) are
   naturally non-isomorphic, and non-isomorphic does not mean wrong, so it gives no basis for
   "should be unified".

**Conclusion: `core.types.Order` itself + the state mapping table = keep.** The transition
mechanism of `order_state.py` is likewise kept: it is an **in-domain rule gate** (judging "is
this transition legal within our 7 states"), not isomorphic in semantics to Nautilus's
cross-system aggregate state machine, and the rejection-style concurrency control of
`InFlightBarrierError` is a deliberately kept feature of this repo. The only substantive defect
is the missing `EXPIRED` member (three adapters collapse "expired" and "we actively cancelled"
into one value; the information loss is empirical and not a parallel-abstraction problem). The
ruling is to add it, execution ticket qs-2c17. Extending states with
`PENDING_CANCEL`/`PENDING_REPLACE` is not done for now because they have **zero producers** (all
cancel paths are synchronous, with no async ack window); the trigger condition is written in the
spec.

The ruling on `LiveEngine` (narrow, coexist long-term with qs-wnok's `BookStrategy`, forking by
venue capability) is likewise detailed in §5 of that spec and not repeated here.

## Deribit verdict correction + upgrade assessment (added 2026-07-29, qs-lwdv, as-of nautilus_trader==1.230.0)

The line above, "`Deribit has no native adapter`", was already out of date the day it was
written: `nautilus_trader` has shipped a native Deribit adapter since 1.222.0 (released in
2026). We installed 1.230.0 (2026-06-29, PyPI latest) in an isolated py3.12 venv and did source
inspection + runtime measurement, rather than relaying a changelog:

**Options coverage is not zero.** `nautilus_trader.core.nautilus_pyo3.DeribitProductType` has
five variants `FUTURE`/`FUTURE_COMBO`/`OPTION`/`OPTION_COMBO`/`SPOT`;
`DeribitInstrumentProvider.load_all_async` requests instruments by `product_type`;
`model/instruments/base.pyx` has an explicit `elif isinstance(pyo3_instrument, nautilus_pyo3.
CryptoOption): CryptoOption.from_pyo3_c(...)` (and a `CryptoOptionSpread` branch), so option
instruments can be loaded natively. `adapters/deribit/data.py` has option-specific
`_subscribe_option_greeks`/`_unsubscribe_option_greeks` (streaming Greeks); order-book/quote/
trade subscriptions and `execution.py`'s `_submit_order`/`_submit_order_list` are generic paths
that do not filter by product class. The module docstring says verbatim: "Instrument definitions
for futures, options, spot, and combo instruments."

**But the upgrade itself is not done now. It is not a question of "can we"; there are three
independent thresholds, and if any one is unmet we should not move:**

1. **Python floor**: since `nautilus_trader==1.222.0` (the first version with the Deribit
   adapter), `requires-python` is `>=3.12,<3.15` (verified version by version with
   `uv pip install --dry-run`: 1.222/1.223/1.224/1.230 all reject py3.11). Upgrading past 1.222 =
   the project's `requires-python` is forced from `>=3.11` to `>=3.12`, dragging in the local
   pyenv 3.11.5 dev machine + the CI matrix (`.github/workflows/ci.yml` hardcodes `"3.11"`).
   This is a project-level decision and should not be a side effect of "just upgrading nautilus".
2. **A real regression**: in the same isolated py3.12 venv, comparing 1.221→1.224→1.230 (changing
   only the nautilus package, with pandas/numpy versions identical to `uv.lock`),
   `nautilus_time_bars()` (`src/quant/data/tick/nautilus_bars.py`, wrapping Nautilus
   `BarAggregator`/`TestClock`) and the `aggregated_N` path of `panel_view` are all green on 1.221
   and fail byte-identically on 1.224 and 1.230: `TestClock.advance_time_c` raises
   `ValueError: to_time_ns was < time_ns (not monotonic)`, and the drop_partial scenario yields 0
   bars (reference: 2 bars). Nautilus's own bar-aggregator/clock internals changed between 1.221
   and 1.224, which is real work to investigate and fix first, not "just run the tests".
3. **No urgency**: the coverage existing is only an input for "could consider migrating later";
   the `BaseBroker` bridge for qs-y1na is already built, already in use, and not blocked.

`nautilus_trader.model.enums.OrderStatus` and `nautilus_pyo3.OrderStatus` were verified in 1.230.0
to still have 14 members each (a wheel content scan finds no "voided" string): the risk window
for the `VOIDED` enum divergence recorded by jao4 has not opened, so there is no need to extend
the mapping table of `broker_exec_client.to_nautilus_order_status` now.

**Verdict: do not upgrade (wait for X)**: X = qs-eiy0 (the team separately decides whether to
raise the project's python floor to 3.12, consolidating py3.12-only blockers such as
prefect/anyio, replay golden cp312 ULP, and the CI matrix) + qs-bwsq (find the root cause of the
bar-aggregator/`TestClock` regression between 1.221→1.224, deciding whether it is an upstream bug
or our driving method depends on uncommitted behavior). Until both tickets pass, keep pinned at
1.221.0. The detailed three-tier comparison data, failure classification, and Deribit source
evidence are in the `bd show qs-lwdv` notes.

## Consequences

**Positive**
- The execution layer regains type checking; the three lazy factories disappear.
- Every parallel abstraction retired removes one "must be changed twice when adding a venue /
  upgrading the Nautilus version" burden.

**Negative / risks**
- Nautilus is a heavy dependency (with a Rust extension), so the core install grows and CI
  installs get slower. **Accepted**: there are no consumers of a light install.
- The blast radius of upgrading Nautilus grows: it used to affect only `[nautilus]` users, and
  now affects the whole repo. Mitigation: the version floor is pinned in pyproject, and upgrades
  go through a separate PR and run the decision-sequence replay.
- **Retiring a parallel abstraction changes a path that leads to real money.** Every step must
  first prove unchanged behavior by **decision-by-decision sequence comparison** (see §4 of
  `docs/superpowers/specs/2026-07-28-strategy-lifecycle-contract-design.md`).

## Explicitly not doing

- **No third engine** (vectorbt / backtrader were already retired during engine convergence). One
  more engine = one more implementation to keep consistent, the opposite of this ADR's direction.
- **Do not fold the research gate into Nautilus.** The measured 74x gap shows this is not "a bit
  slower" but that **nobody will run the full set again**, and so the honest `n_trials` falls.
  The independence of the dual gates (research/execution) is a feature, not redundancy.

## References
- ADR-0008 · `docs/superpowers/specs/2026-07-28-strategy-lifecycle-contract-design.md`
- Industry comparison: the front-line practice is **the same trading binary with a swapped
  venue**, with simulation plugging a fake exchange replaying raw data, so differences are
  structurally impossible. The version reachable in this repo is "the same BookSpec", which is
  weaker but feasible.
