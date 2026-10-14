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

# post-hoc supplement (per-fold + 2x-cost research gate, Nautilus fill anatomy) -> supplement_zz1000.json,
# merged into results_zz1000.json; run in the same fornax worktree with the env vars pod_fleet.sh run sets
python research/pods/podS_mincomm_band/eval.py --supplement
```

## Result (fornax, 2026-10-12) — **REJECT** (death: `B25 D1_drag_cut`)

Receipt: `results_zz1000.json` (panel 2100 x 2781 PIT zz1000 members, 2017-12-05 → 2026-07-31,
OOS = back half 2022-04-01 → 2026-07-31; capital CNY 3.6M; central cost 21.1 bps one-way, floor
CNY 5 on `fee_bps` 5 ⇒ binds on every ticket below CNY 10k). Synthetic smoke
(`results_synthetic.json`) was the positive control: there the band *did* cut the Nautilus drag
(cheap500 38.3 → 12.4 bps/yr at B25) — so the plumbing works; the real-data failure is a mechanism.

### Drag table (min-fee drag in bps/yr of mean NAV; Nautilus view is the judged one)

`VE` = VectorEngine-view drag; `drift` = drift-aware vector view (tickets / median CNY / share below
floor / drag); the rest are real `BookNautilusEngine` fills. `TE` = annualised tracking error of
daily net e2e returns vs the same book's B0; `gap` = book_e2e CAGR gap (e2e − vector).

**sleeve (headline)** — zz1000 top-10% EW, 21-session hold, ~CNY 34k per name

| arm | VE | drift: tickets / median / below / drag | fills | median fill CNY | below floor | **Nautilus drag** | e2e CAGR | net CAGR | net Sharpe | TE vs B0 | gap bps |
|---|---|---|---|---|---|---|---|---|---|---|---|
| B0 | 2.7 | 13,145 / 30,012 / 0.406 / 14.6 | 8,887 | 32,984 | 0.225 | **4.7** | +8.18% | +8.12% | 0.48 | 0.00% | +98 |
| B10 | 14.8 | 8,061 / 34,328 / 0.031 / 0.4 | 8,699 | 33,516 | 0.191 | **4.0** | +8.57% | +8.52% | 0.51 | 1.31% | +141 |
| B25 | 14.6 | 7,833 / 34,485 / 0.002 / 0.0 | 8,943 | 33,345 | 0.210 | **4.7** | +8.67% | +8.61% | 0.51 | 1.41% | +142 |
| B50 | 14.7 | 7,792 / 34,406 / 0.000 / 0.0 | 9,053 | 33,239 | 0.220 | **5.0** | +8.56% | +8.49% | 0.51 | 1.39% | +143 |

**cheap500** — podI2's 500 lowest-raw-price members, EW, monthly, ~CNY 7.2k per name

| arm | VE | drift: tickets / median / below / drag | fills | median fill CNY | below floor | **Nautilus drag** | e2e CAGR | net CAGR | net Sharpe | TE vs B0 | gap bps |
|---|---|---|---|---|---|---|---|---|---|---|---|
| B0 | 219.5 | 200,715 / 91 / 1.000 / 593.7 | 38,755 | 688 | 0.999 | **104.0** | +4.26% | +3.28% | 0.26 | 0.00% | −63 |
| B10 | 597.9 | 14,705 / 1,004 / 0.995 / 34.4 | 40,220 | 732 | 0.999 | **106.3** | +4.76% | +3.77% | 0.28 | 1.05% | +31 |
| B25 | 605.6 | 5,495 / 5,937 / 0.986 / 8.4 | 34,421 | 680 | 0.998 | **90.9** | +4.57% | +3.72% | 0.28 | 1.45% | +64 |
| B50 | 613.3 | 3,502 / 6,994 / 0.968 / 3.6 | 27,672 | 653 | 0.997 | **73.7** | +3.95% | +3.26% | 0.27 | 3.30% | +61 |

### Decision rule (Nautilus view vs B0)

| book / arm | D1 drag cut ≥ 50% | D2 net CAGR ≥ B0 | D3 TE ≤ 1%/yr | pass |
|---|---|---|---|---|
| sleeve B10 | 15.5% ✗ | +0.40pp ✓ | 1.31% ✗ | ✗ |
| sleeve B25 | 0.9% ✗ | +0.50pp ✓ | 1.41% ✗ | ✗ |
| sleeve B50 | −6.2% ✗ | +0.38pp ✓ | 1.39% ✗ | ✗ |
| cheap500 B10 | −2.3% ✗ | +0.49pp ✓ | 1.05% ✗ | ✗ |
| cheap500 B25 | 12.5% ✗ | +0.44pp ✓ | 1.45% ✗ | ✗ |
| cheap500 B50 | 29.1% ✗ | −0.02pp ✗ | 3.30% ✗ | ✗ |

No width passes on either book ⇒ **REJECT**, nothing adopted. The D2 "passes" are noise, not a
saving: a +0.4–0.5pp/yr net-CAGR difference against a 1.3–1.5%/yr tracking error over 4.3 years has
a standard error of ~0.7pp/yr — the band reshuffles the lot-rounded path, it does not save cost.

### Research-gate view (VectorEngine, sleeve, `run_experiment`, n_trials=14)

| arm | OOS Sharpe | per-fold Sharpe (5 purged folds) | worst fold | 2× cost Sharpe | 2× worst fold | verdict |
|---|---|---|---|---|---|---|
| B0 | 0.272 | 0.62 / −1.72 / 0.19 / 1.64 / 0.11 | f1 −1.72 | 0.103 | f1 −1.98 | REJECT (DSR) |
| B10 | 0.271 | 0.63 / −1.73 / 0.19 / 1.63 / 0.12 | f1 −1.73 | 0.100 | f1 −1.99 | REJECT (DSR) |
| B25 | 0.275 | 0.63 / −1.73 / 0.20 / 1.63 / 0.12 | f1 −1.73 | 0.103 | f1 −1.99 | REJECT (DSR) |
| B50 | 0.270 | 0.62 / −1.74 / 0.20 / 1.62 / 0.12 | f1 −1.74 | 0.098 | f1 −2.00 | REJECT (DSR) |

Fold 1 = 2023-02-15 → 2023-12-21 (the 2023 micro-cap drawdown regime) is the worst fold in every arm
at both cost levels; the band moves no fold Sharpe by more than 0.01. dsr_prob ≈ 0.12 everywhere. As
pre-registered, the research gate cannot see the band's saving (VE drag *rises* 2.7 → 14.7 bps/yr
with the band on the sleeve, 219 → 606 on cheap500: re-marked kept weights look like turnover).
**2× cost** (proportional 42.2 bps and floor CNY 10): research Sharpe falls to ~0.10 in every arm;
execution side, first-order (fills held fixed) the Nautilus drag doubles (sleeve 9.5 / cheap500
208 bps/yr at B0) and the D1 ratios are unchanged — the verdict does not depend on the cost level.

### Death cause, in plain words

The band can only remove an order that the **engine** would otherwise send, and it does not reach
the engine's orders. `no_trade_band` keeps a name at its *modelled* drifted weight (frictionless
close-to-close drift of the previous target). `BookNautilusEngine` then re-sizes **every** name on
every rebalance row from that weight (`nav × w / px`, lot-rounded) against the account's **real**
holding — which was itself lot-rounded at entry and pushed off the model by price-limit deferrals
and denied orders. The two differ by about one board lot, so the engine still sends a one-lot order
on most kept names. Measured (`fill_anatomy`, supplement run): on **cheap500/B25 87.7% of the
34,421 fills are on names the band kept, median 1 lot at a median raw price of CNY 6.2** (≈ CNY 620,
i.e. the CNY 680 median fill, a sixteenth of the CNY 10k level where the floor stops binding);
cheap500/B0 is the same shape (84.6% one-lot fills). The frictionless drift-aware view shows what
the band *would* save if the account matched the model (cheap500 594 → 8 bps/yr at B25) — the gap
between 8 and 91 bps/yr is entirely lot-rounding residual orders.

Underneath that sits the capital/breadth problem the band cannot fix in weight space: at CNY 3.6M
a 500-name book holds ~CNY 7.2k per name, a full position is ~11 lots of a CNY 6 stock, so every
residual is a sub-floor ticket, and with ≥ 99.7% of fills below the floor at every width the CNY 5
minimum is a per-*order* tax only an order-count rule can cut. On the **sleeve** there was nothing
to cut: B0 drag is already 4.7 bps/yr (median fill CNY 33k, a full position); its residual
22% sub-floor fills are the same one-lot drift corrections (34% of B25 fills are on kept names,
median 1 lot).

### Trial charge and ledger

`n_trials=14` (family `cn_zz1000_futures_hedge`: 11 inherited + B10/B25/B50), `use_ledger_trials=False`.
Rows `podS_sleeve_B{0,10,25,50}_zz1000` promoted to canonical by the PM and mirrored in
`research/ledger_snapshot.parquet`. The post-hoc supplement (`eval.py --supplement`, run after the
verdict; nothing re-decided) added per-fold/worst-fold Sharpe (deterministic central rerun into a
throwaway ledger — it reproduces the promoted Sharpe exactly) and **four 2×-cost rows
`podS_sleeve_B{0,10,25,50}_2x_zz1000`** in the fornax scratch ledger (re-evaluations of counted
configs, no new trials; for the PM to promote, podP pattern). cheap500 is execution-side only.

Also fixed in the supplement: the original run's `audit_bars` sample failed only on "ts is not
tz-aware" — a pod-side `_bars_frame` bug (naive index), not the data; re-audited with UTC ts in
`diagnostics.audit_bars_sample_utc` (remaining warn/fail = per-name `sample_size` on
PIT-membership spans, expected for single names).

### What to test next (mechanism changes, not re-rolled widths)

1. **Put the band in the execution layer, in share space** — a min-ticket / no-trade rule inside the
   book engine's order sizing (skip any order whose |Δshares × px| is below a ticket floor, or whose
   real holding is within ±b of target), measured against the account's actual lot-rounded holding.
   That is the only place the one-lot residuals can be suppressed. Pair it with **qs-qhxw** (charge
   `min_fee` in `BookNautilusEngine`) so the execution gate prices the floor itself instead of a
   post-hoc residual.
2. **Fewer, larger tickets by construction** — a breadth cap so every ticket clears CNY 10k at
   CNY 3.6M (≤ ~300 names), e.g. cheap500 → a cheap-150 basket; that changes holdings and must be
   charged to its book's family.

## Re-judgement (qs-2ytu.19, 2026-10-14) — verdict unchanged: REJECT (`B25 D1_drag_cut`)

The Nautilus arms above ran on a `BookNautilusEngine` that silently **denied** every order past
100/s (qs-m7rp, fixed in #745): 3,175–3,733 denied orders per sleeve arm and 3,085–29,502 per
cheap500 arm (B0 lost 43%). podAG re-ran only the pre-registered arms (same books, widths, window,
capital, and post-hoc floor accounting; 0 trials) on #745 + #755 (#755 = one NAV per rebalance).
**No width passes D1–D3 on either book, and the death cause is unchanged.** Flipped criteria: sleeve D3 at
every width (TE 1.3–1.4% → 0.4–0.5%), cheap500 B10 D3, and cheap500 B50 D1. D1 for sleeve B25 is
now a 40.9% cut (it was 0.9%), still below 50%. The decision above stands as pre-registered. Full
old-vs-new tables: `research/pods/podAG_rejudge/README.md`.
