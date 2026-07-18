# cross-modal alpha mining — let the formula miner reach past OHLCV

_2026-07-18. Status: IMPLEMENTED (qs-sr1..sr6 merged; parent `qs-srx` plumbing DoD hermetic;
live CN fornax smoke remains an ops follow-up). Parent ticket `qs-srx`; phase tickets `qs-sr1`..`qs-sr6`.
Handoff target: **weak model** (Cursor Auto/Composer) for the fenced phases; two phases
carry a **frontier checkpoint** (marked ⚑) because they touch PIT / the data contract._

## Why

The recurring idea "symbolic regression to mine factors" (WeChat: *symbol regression* /
"cc+sr") is, in its modern form, exactly what we already built: `quant.alpha.jungle` is our
implementation of *Navigating the Alpha Jungle* (AAAI 2026, arXiv:2505.11122) — an **LLM
proposes a formula string → MCTS searches → backtest scores → our gates dispose**. "cc+sr"
= Claude Code (the proposer) + symbolic search (MCTS/mutation over formula space). The engine
exists; `research/aj_mine_*.json` shows it has run.

The problem is **what it is allowed to search over**. Two independent findings pin this down:

1. Our public price-volume libraries are already tested and **rejected**. Alpha101 + GTJA191
   (301 formulas, all pure OHLCV) went through the honest funnel twice
   (`research/backlog/done-and-rejected.md`): US top-300 → IC≈0, REJECT; CN hs300+zz500 →
   passed full-sample but **died on sub-sample decay** (pre-2017 Sharpe +2.27, 2017+ −0.38).
   Verdict on record: the daily price-volume formula space is mined out on liquid names.

2. The jungle miner can only *express* price-volume formulas. `jungle/dsl.py:44` hardcodes
   the field allowlist to `DATA_FIELDS = ("open","open_","high","low","close","volume",
   "vwap","amount")`, and `_validate` (`dsl.py:107`) rejects any other name. So no matter how
   good the proposer is, it re-searches the same exhausted space with a more expensive drill.

Meanwhile the repo **already has the seam for other data axes** and it is unused by the miner:
`quant.alpha.providers` (`DataProvider` protocol + `resolve_bundle`, `providers.py:245`) maps
requirement keys (`"ohlcv"`, `"fundamental"`, …) to named `(dates × tickers)` panels;
`AlphaDef.data_requirements` (`spec.py`) already lets an alpha declare non-price data;
`FundamentalProvider` (`providers.py`) already serves `pe/pb/ps/roe/npgrowth/mcap/turnover`
for CN, with **"US via EDGAR `pit.as_of_panel` is a follow-up"** written in its own docstring.
PIT alignment is a solved primitive: `fundamentals/pit.py::as_of_panel` returns a no-lookahead
`(dates × tickers)` panel (`a value is never visible before its filed_date`).

**This spec connects the two.** It routes the jungle miner through the existing provider seam
so a mined formula may combine price with fundamentals / short interest / macro, and it fills
the follow-ups the code already flags. The differentiator SR has over hand-written expressions
is precisely the cross-modal term a human rarely writes by intuition (`rank(pe) * ts_std(ret,
20)`); giving the miner nothing but OHLCV throws that advantage away.

Nothing about the gates changes. Jungle still **proposes**; `run_experiment` (purged-CV / DSR
/ PBO / sub-sample decay) still **disposes**, and `n_trials` is still counted honestly against
the search size. A bigger search space is a bigger multiple-testing bill, not a looser gate.

## Non-negotiables

1. **Additive, seam-respecting.** Extend the four existing objects — `DataProvider`,
   `resolve_bundle`, `jungle.dsl`, `jungle.proposer` — never a parallel API. No new panel
   materialization: providers are schema-on-read over existing `raw`, per the
   `raw → bars → panel` contract (CLAUDE.md data plane; ADR-0002).
2. **PIT or it does not ship.** Every non-price panel is `as_of_panel`-aligned (value visible
   only on/after its `filed_date`); a cross-modal formula that peeks is a correctness bug, not
   a weak signal. The two phases that add PIT panels (`qs-sr3`, `qs-sr4`) are **⚑ frontier
   checkpoint**: frontier authors the no-lookahead contract test, the weak model makes it green.
3. **Search score ≠ verdict.** Survivors leave jungle as candidates only. Honest `n_trials`
   over the whole search; REJECT stays the expected outcome.
4. **Weak-model executable.** Each phase below is one vertical slice with: exact files, a
   mirror-test target, one acceptance command, and an explicit forbidden-files fence.

## Open-source resources (proposer priors & optional baselines)

Reference material for `qs-sr5` (semantic cards + seed catalog) — public **formula
definitions only**, no data pulls required:

| Resource | License | Use here |
| --- | --- | --- |
| Chen & Zimmermann, *Open Source Asset Pricing* (openassetpricing.com) | open | ~200 cross-sectional predictors with published formulas → few-shot priors for the proposer's non-price fields |
| JKP `bkelly-lab/ReplicationCrisis` | open | 153 factor construction recipes; jkpfactors.com free factor returns |
| `gplearn` (BSD) / `AlphaGen` (KDD'23) | open | optional GP / RL baselines to A/B against the LLM proposer (the paper's own "GP" comparison = our `MutationProposer`, `proposer.py`) |

Already vendored and price-only (do **not** re-mine): qlib Alpha158/360, `ta_cn` 101+191.

## Architecture

```
AlphaDef.data_requirements = ("ohlcv","fundamental","short",…)   ← declaration
        │
        ▼
resolve_bundle(reqs, market, [OHLCVProvider, FundamentalProvider, ShortProvider, MacroProvider])
        │   providers.py:245  — fail-loud on an unmet requirement
        ▼
bundle: {open,high,low,close,volume, pe,pb,roe,…, short_ratio,…, fed_funds,…}   (all dates×tickers, PIT)
        │
        ▼
jungle.mine(bundle, fwd, …)  ─── dsl.evaluate(formula, bundle, allowed_fields=bundle.keys())
        │   formula may now reference any panel the bundle carries
        ▼
AlphaScore (5 dims) → MCTS search → survivors
        │
        ▼
run_experiment (purged-CV / DSR / PBO / sub-sample decay)   ← UNCHANGED. gates dispose.
```

The single load-bearing change is `dsl.evaluate`/`_validate` taking the allowed-field set from
the **bundle keys** instead of the module-level `DATA_FIELDS` constant. Everything downstream
(operators, score, MCTS, FSA, proposer) is already panel-generic.

## Phases (each = one weak-model ticket)

Ordering: `qs-sr1` unblocks everything; `qs-sr2` makes it runnable; `qs-sr3/sr4` add data
axes (⚑); `qs-sr5/sr6` improve proposal quality. Do them in id order.

### qs-sr1 — DSL: dynamic field allowlist  · weak-safe · keystone

**Goal.** `evaluate` and `_validate` accept the allowed field set from the actual bundle, so a
formula referencing a non-OHLCV panel present in the bundle validates and evaluates; a truly
unknown name still raises.

**Files (edit only):** `src/quant/alpha/jungle/dsl.py`.
- `_validate(tree, allowed_fields: frozenset[str])` — replace the `node.id not in DATA_FIELDS`
  check (`dsl.py:118`) with `node.id not in allowed_fields`.
- `evaluate(formula, panels)` — derive `allowed = frozenset(resolved) | frozenset(OPERATORS)`
  after `with_vwap`; pass field part to `_validate`; build the namespace from `resolved`
  (all keys), not the `DATA_FIELDS` filter (`dsl.py:170`). Keep `DATA_FIELDS` as the default
  base OHLCV set (back-compat: OHLCV-only bundles behave identically).

**Test (write first — mirror `tests/test_jungle_dsl.py`):** add cases — (a) `evaluate("rank(pe)",
{...ohlcv, "pe": panel})` returns a same-shaped panel; (b) `evaluate("rank(pe)", ohlcv_only)`
raises `AlphaJungleError`; (c) existing OHLCV formulas unchanged; (d) `Subscript`/`Attribute`/
unknown-name rejections still hold.

**Accept:** `uv run pytest tests/test_jungle_dsl.py -q && uv run ruff check src/quant/alpha/jungle/dsl.py && uv run mypy src/quant/alpha/jungle/dsl.py`

**Forbidden:** any file outside `dsl.py` + its test. Do not touch `operators.py`, `mcts.py`, the gates.

### qs-sr2 — wire `mine()` to a resolved provider bundle  · weak-safe

**Goal.** A caller can go declaration → bundle → search without hand-building panels: a small
helper resolves `data_requirements` via `resolve_bundle` and hands the bundle to `mine`.

**Files:** `src/quant/alpha/jungle/mcts.py` (or a new `jungle/run.py` if cleaner) — add
`mine_from_requirements(reqs, market, providers, fwd, **mine_kwargs)` that calls
`resolve_bundle` then `mine`. `mine` itself (`mcts.py:140`) is unchanged except it must not
re-assume OHLCV-only (it already takes `panels`; `with_vwap` is a no-op superset).

**Test (mirror `tests/test_jungle_mcts.py`):** stub two `DataProvider`s (ohlcv + a fake
`fundamental`), assert `mine_from_requirements(("ohlcv","fundamental"), …)` runs the offline
`MutationProposer` search and returns candidates; assert `LookupError` when a requirement has
no provider (delegated to `resolve_bundle`).

**Accept:** `uv run pytest tests/test_jungle_mcts.py -q && uv run ruff check src/quant/alpha/jungle && uv run mypy src/quant/alpha/jungle`

**Forbidden:** `providers.py` (consume it, don't edit), gates, data readers.

### qs-sr3 — ⚑ FundamentalProvider: US via EDGAR  · frontier checkpoint

**Goal.** Fill the follow-up in `FundamentalProvider`'s own docstring: US `market == "us.stock"`
returns the same stable names (`pe/pb/ps/roe/npgrowth/mcap/turnover`) built from
`fundamentals/edgar.py` records through `pit.as_of_panel`.

**Files:** `src/quant/alpha/providers.py` (add a `_us_panel` branch mirroring `_cn_panel`);
map stable name → EDGAR concept.

**⚑ Frontier authors first:** the no-lookahead contract test — construct records with known
`filed_date`s, assert the panel value on date `d` equals the last value filed **on or before**
`d` and never a later filing (the `pit.py` invariant). Weak model then fills the concept map to
green.

**Test:** `tests/test_alpha_providers.py` (mirror the CN provider test; add US PIT case).

**Accept:** `uv run pytest tests/test_alpha_providers.py -q && uv run ruff check src/quant/alpha/providers.py && uv run mypy src/quant/alpha/providers.py`

**Forbidden:** `pit.py` (use it, don't change the invariant), `dsl.py`, gates. No network in tests.

### qs-sr4 — ⚑ new providers: short interest & macro  · frontier checkpoint

**Goal.** Two more data axes, each a `DataProvider` mirroring `FundamentalProvider`:
`ShortInterestProvider` (`provides=("short",)`, from `data/shortdata`) and `MacroProvider`
(`provides=("macro",)`, from `data/macro`; a macro series is broadcast across all tickers on
the panel's date grid). "Adding a data axis = registering a provider, the queue is untouched"
(CONTEXT.md `DataProvider`).

**Files:** `src/quant/alpha/providers.py` (+ register in the default provider list wherever
`OHLCVProvider`/`FundamentalProvider` are assembled — grep `resolve_bundle(` call sites).

**⚑ Frontier authors first:** PIT alignment test per axis — short interest carries a
settlement/publication lag; macro carries a release lag. Assert no value is visible before its
publication date (reuse the `as_of_panel` pattern). Weak model fills field mappings to green.

**Test:** `tests/test_alpha_providers.py` (extend).

**Accept:** `uv run pytest tests/test_alpha_providers.py -q && uv run ruff check src/quant/alpha/providers.py && uv run mypy src/quant/alpha/providers.py`

**Forbidden:** data-source internals under `data/shortdata`,`data/macro` (read via their public
accessors), gates. No network in tests.

### qs-sr5 — proposer semantic cards + open-source seed catalog  · weak-safe

**Goal.** Teach the proposer what the new fields mean and seed it with public cross-modal
formulas. (a) In `jungle/proposer.py`, extend the system prompt with a per-field semantic card
(name, unit, update frequency, sign convention, one-line economic meaning) for each non-price
field. (b) Add a starter set of cross-modal `AlphaDef`/jungle seeds transcribed from the
public formula definitions in the resource table above (attribution + license in a header
comment, like `alpha101.py`).

**Files:** `src/quant/alpha/jungle/proposer.py`; a new seed module e.g.
`src/quant/alpha/jungle/seeds_crossmodal.py`.

**Test (mirror `tests/test_jungle_proposer.py`):** golden-file the system prompt contains each
field's card; assert every seed formula `evaluate`s against a bundle carrying its declared
fields (proves they parse under the qs-sr1 allowlist).

**Accept:** `uv run pytest tests/test_jungle_proposer.py -q && uv run ruff check src/quant/alpha/jungle && uv run mypy src/quant/alpha/jungle`

**Forbidden:** MCTS/score internals; no live LLM calls in tests (offline proposer only).

### qs-sr6 — cross-modal-safe operators  · weak-safe

**Goal.** Slow-varying panels (fundamentals update quarterly → stair-step) make naive
`correlation(pe, volume, 6)` compute noise. Add guarded atoms: `days_since_update(x)` (bars
since the panel value last changed) and a staircase-aware fill/guard so time-series ops over a
stale panel degrade cleanly. Register them in `OPERATORS` so formulas (and the proposer) can
use them.

**Files:** `src/quant/alpha/operators.py` (new atoms), `src/quant/alpha/jungle/dsl.py`
(`OPERATORS` registration).

**Test (mirror `tests/test_operators*.py` + `tests/test_jungle_dsl.py`):** unit-test each atom
on a hand-built stair-step panel; assert causality (row `d` uses ≤ `d` only).

**Accept:** `uv run pytest tests/test_operators.py tests/test_jungle_dsl.py -q && uv run ruff check src/quant/alpha && uv run mypy src/quant/alpha`

**Forbidden:** gates, providers, MCTS search logic.

## Definition of done (parent qs-srx)

All six phases merged. **Plumbing DoD (hermetic, CI):** `mine_from_requirements` widens
proposer vocab to bundle keys; `evaluate("Rank(pe)", bundle)` legal on resolved
`(ohlcv,fundamental)`; panel key `short_interest` (US) ≠ `short_ratio` (CN); clash /
unmet requirement fail loud. **Live ops DoD (fornax):** one
`mine_from_requirements(("ohlcv","fundamental"), "cn.stock", …)` on a real panel, survivors
through `run_experiment` with honest `n_trials` = search size, ledger family
`crossmodal_jungle`. The point is not a PASS — it is that the miner searches the non-price
space alpha-zoo's REJECT pointed at. Live smoke is host-bound (fornax raw); tracked outside
the merged eng phases.

## Weak-model handoff protocol

Per AGENTS.md model routing: load skill `weak-model-maintenance`; **one phase per chat**;
state allowed/forbidden files up front (copied from the phase above); TDD (write/keep the
mirror test first); finish with a `handoff` block. Phases `qs-sr3` and `qs-sr4` require a
frontier session to author the PIT contract test **before** the weak model implements — do not
start them weak-first.
