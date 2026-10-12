# Pod S — CN wide-book minimum-commission drag: a no-trade band on the construct seam

Ticket **qs-2ytu.9** · family **`cn_zz1000_futures_hedge`** (the zz1000 sleeve's own family, k=11
after podP) · PM = Alpha Fleet. Execution-side measurement, not an alpha hypothesis.

> **Pre-registration.** Committed before `eval.py` touches fornax data. Arms, band widths, the
> measurement, the decision rule and the trial charge are fixed here and in `eval.py`'s constants;
> nothing is added after seeing results without being charged and flagged in the PR.

## The question

podI2 (qs-2ytu.1, #729) found, as a side result, that in the Nautilus book e2e of a 500-name
equal-weight A-share basket at $0.5M (CNY 3.6M) **99.6% of fills were below the CNY 5 per-order
minimum-commission threshold** (median fill CNY 686) ⇒ ~**88 bps/yr** of NAV drag the flat-bps
cost could not see. The fills are mostly *drift corrections*: on every rebalance the book engine
trades every held name back to its target, and for an unchanged name that is a few hundred CNY.

Does a **no-trade band** — leave a held name alone when its drifted weight is within ±b of its
target — remove most of that drag without costing tracking, on (a) the existing zz1000 sleeve and
(b) podI2's cheap500 basket, under full `cost_profile("cn.stock")` central cost + 100-share lots?

## Step 1 — is the min commission modelled identically in VectorEngine and Nautilus? (done first)

**Answer: identically — neither engine charges it.** `cost_profile("cn.stock")` stamps
`min_fee=5` on every scenario, but

* `VectorEngine` is weight-based and capital-agnostic: it charges `turnover x bps` only. The floor
  enters only if the caller pre-floors a scalar via `resolve_fee_bps(..., notional=<ticket>)`;
  `run_experiment(market="cn.stock", cost_scenario=...)` passes no notional, so a wide CN book
  that does not floor by hand gets **no** floor in the research gate. It also holds constant
  weights between rows (free implicit rebalancing), so it never sees drift-correction trades.
* `BookNautilusEngine` (the `book_e2e` execution gate) knows capital and every fill's notional,
  yet charges only `commission_bps` per fill. That is a defect of the execution-realism engine:
  probe-first per ADR-0012 → **`tests/probes/test_qs_qhxw.py`** (xfail-strict claim: a 1,000 CNY
  fill is charged ≥ 5 CNY — today 0.25 CNY; positive control: the same measurement reads 10 CNY at
  100 bps) and bug ticket **qs-qhxw**. Not fixed in this pod (out of scope).

So this pod measures the floor **post hoc on the trades each engine implies**, the same way
podI2 did (`max(min_fee, fee_bps x N) − fee_bps x N` per ticket), never inside the engines.

## The rule (src, construct seam)

`quant.core.market_structure.no_trade_band(b)` — a `construct=` hook composed after
`limit_aware_construct("cn.stock")` (podI) with `compose_constructs` / `run_experiment(construct=[...])`.
On a rebalance row, a name held on both sides whose drifted weight is within `b x target` of
target keeps its drifted weight (no order); entries, exits and out-of-band names go to target;
kept names can never lever the book (traded names absorb any overshoot). Causal; `b=0` = identity.
No parallel API: same seam as MarketStructure enforcement, hermetic tests in
`tests/core/test_market_structure.py`.

## Books and arms (pre-registered)

| book | construction | per-name ticket |
|---|---|---|
| **`sleeve` (headline)** | the frozen zz1000 sleeve (`podP_predicted_st/predicted_st.py::sleeve_weights`: top 10% by `cn_zoo_score_zz1000`, EW x 0.95, every 21 sessions, lot-floored at CNY 3.6M) | ~CNY 34k |
| `cheap500` | podI2's A1 basket: 500 lowest-raw-price PIT zz1000 members, EW, monthly (`podI2_lockup_v2/eval.py::cheap_basket` + podI `_hold`) | CNY 7.2k |

Arms per book — **band widths fixed now (3)**: `B0` (b=0, today's behaviour, control),
`B10` (b=0.10), `B25` (b=0.25), `B50` (b=0.50), relative to each name's target weight.

## Measurement (per book x arm, OOS half = podI2's window: back half of the panel)

Capital CNY 3.6M ($0.5M x 7.2), cost = `cost_profile("cn.stock").central` (proportional
total_bps for the engines; `min_fee=5` applied per ticket post hoc on `fee_bps`, as
`CostScenario.effective_fee_bps`), 100-share lots, `book_e2e_check(market="cn.stock")`.

Three views of the min-commission drag, bps/yr of mean NAV:

1. **VectorEngine view** — tickets = `|Δw|` between consecutive rows of the constructed panel x NAV
   (what VectorEngine's turnover charges): what the research gate *could* see if it knew capital.
2. **drift-aware vector view** — tickets = `|w_t − drift(w_{t−1})|` on each rebalance row: the
   trades a real account sends before lot rounding.
3. **Nautilus view** — the real fills of `BookNautilusEngine` (lots, limit skips, T+1).

Also per arm: e2e CAGR (proportional cost) and **net CAGR** (equity minus the cumulative min-fee
residual), fills, median fill CNY, share of fills below the floor, annualised tracking error of
daily net e2e returns vs the same book's `B0`, and (sleeve only) the research-gate VectorEngine
OOS Sharpe / ann. return / turnover from `run_experiment`.

## Decision rule (fixed; judged on the `sleeve` headline, `cheap500` reported under the same rule)

A band width **passes** iff, in the Nautilus view, vs `B0`:

* **D1** min-fee drag reduced by ≥ 50%;
* **D2** net e2e CAGR (after the min-fee residual) ≥ `B0`'s;
* **D3** tracking error of daily net e2e returns vs `B0` ≤ 1.0%/yr.

**ADOPT** = the *narrowest* passing width (pre-specified tie-break — never the best Sharpe).
No width passes → **REJECT** (death cause = first failing D for `B25`). Reported, not judged:
VectorEngine OOS Sharpe per arm (a band cannot help VectorEngine by construction — it charges the
kept names' re-marked weight as turnover and has no drift trades to save).

## Trial charge

The band is an execution rule, not a forecast: it moves holdings by price drift, not by a signal.
But the three widths are evaluated through `run_experiment` on the sleeve and *could* be picked by
outcome, so they are charged conservatively: **family `cn_zz1000_futures_hedge`, inherited k=11
(podP) + 3 band widths = `n_trials=14`, `use_ledger_trials=False`** (podL/podP pattern). `B0` is
the family's existing `long_only` sleeve config (a re-evaluation, no new trial). The cheap500
basket is measured on the execution side only (no `run_experiment`, no ledger rows, no trials).

## Run

```bash
# local synthetic smoke (random-walk panel; a positive control: B0 must show floor drag that B25 cuts)
uv run python research/pods/podS_mincomm_band/eval.py --synthetic

# fornax (data lives there; zz1000 score cache symlinked into the run worktree's research/data_cache)
FORNAX_DIR=workspace/zc/pods-run-podS_mincomm_band scripts/pod_fleet.sh deploy
FORNAX_DIR=workspace/zc/pods-run-podS_mincomm_band scripts/pod_fleet.sh run podS_mincomm_band
FORNAX_DIR=workspace/zc/pods-run-podS_mincomm_band scripts/pod_fleet.sh collect podS_mincomm_band
```
