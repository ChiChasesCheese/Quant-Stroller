# Pod AA — order-level min-ticket rule at the execution seam (+ qs-qhxw min_fee fix)

Ticket **qs-2ytu.10** (fixes **qs-qhxw** first) · books = podS's two CN books · family
**`cn_zz1000_futures_hedge`** (sleeve, k=14 after podS) · PM = Alpha Fleet. Execution-side
measurement, 0 alpha trials.

> **Pre-registration.** Committed before `eval.py` touches fornax data. Arms, the measurement,
> the decision rule and the trial charge are fixed here and in `eval.py`'s constants; nothing is
> added after seeing results without being charged and flagged in the PR.

## Why (podS death cause)

podS (qs-2ytu.9, #732) REJECTed a weight-space no-trade band: on cheap500 at CNY 3.6M,
87.7% of the B25 fills were **one-lot residue orders on names the band meant to keep**
(median ~CNY 620, under the CNY 5 commission floor). The band compared targets to a
*frictionless drift model*; `BookNautilusEngine` re-sized every name from weights against the
account's *real*, lot-rounded holding, which differs from the model by about a lot. The
frictionless view said the same idea would cut cheap500 drag 594 → 8 bps/yr. Mechanism change:
decide the order **in shares, against the account's actual holding, at order-sizing time**.

## Step 1 — qs-qhxw (done, in this PR, before any measurement)

`BookNautilusEngine` now charges every order `max(min_fee, rate × order notional)`
(`fill_commission`, per order — a Nautilus-split order pays the floor once), identically in
`on_order_filled` and `reconstruct_book_equity`; `min_fee` defaults to the market yaml
(`market_min_fee`: cn.stock 5 CNY). Probe `tests/probes/test_qs_qhxw.py` XPASSed → xfail removed.
So the execution gate prices the floor itself; this pod no longer back-fills it post hoc.

## The rule (src, the order-sizing seam)

`quant.portfolio.sizing.OrderRule(min_ticket, band_lots)` — next to `target_shares`, the one
shares-level sizing function `BookNautilusEngine` (and `LiveEngine`) already share. A **resize**
(name held on both sides, same sign) is skipped when `|target − held| ≤ band_lots × lot` or
`|target − held| × px < min_ticket`; entries, full exits and flips always go through;
`OrderRule()` is the identity. Consumers (one rule, no parallel API):

* `BookNautilusEngine(order_rule=...)` — the execution gate (event engine, real fills);
* `book_engine.share_ledger(...)` — its **close-fill twin** (same rebalance rows, `target_shares`,
  `OrderRule`, price-limit block, `fill_commission`; every order fills whole at the close) —
  the vectorised side of the engine-agreement check;
* `book_engine.share_ledger_construct(...)` — the same ledger as a `construct=` hook, so the
  research gate (VectorEngine via `run_experiment`) sees the share-space holdings the account
  actually holds under the rule.

## Books and arms (pre-registered)

| book | construction | per-name ticket |
|---|---|---|
| **`cheap500` (headline)** | podI2's A1 basket: 500 lowest-raw-price PIT zz1000 members, EW, monthly | ~CNY 7.2k |
| `sleeve` | frozen zz1000 sleeve (podP `sleeve_weights`, top 10%, EW × 0.95, 21-session hold) | ~CNY 34k |

Both exactly as podS built them (`podS_mincomm_band/eval.py` imported, not copied), then
`limit_aware_construct("cn.stock")`, OOS = back half of the panel (podS/podI2's window).

Arms — **fixed now (2 + control)**, ordered by how much they intervene:

| arm | rule | why this value |
|---|---|---|
| `B0` | `OrderRule()` | control: today's behaviour, now with the in-engine floor |
| `L1` | `OrderRule(band_lots=1)` | skip resizes of ≤ 1 board lot — exactly podS's measured residue |
| `T10k` | `OrderRule(min_ticket=10_000)` | skip resizes below the floor break-even ticket at central cost (CNY 5 / 5 bps = CNY 10k) |

Headline book is **cheap500** because that is where the drag lives (podS B0: 104 bps/yr); the
sleeve's B0 drag (podS: 4.7 bps/yr) is below the agreement tolerance itself, so a "cut" there is
not measurable — the sleeve is judged for non-regression only.

## Measurement (per book × arm, OOS window, capital CNY 3.6M = $0.5M × 7.2)

Cost: `cost_profile("cn.stock").central` — fee leg `fee_bps` 5.0 **with the CNY 5 per-order
floor charged in-engine** (`commission_bps=5.0`, `min_fee` from yaml); the spread+impact legs
(16.1 bps, proportional) are charged on every fill's notional when building the net NAV.
100-share lots, ±10% limit, T+1, all from `config/markets/cn_stock.yaml`.

* **Nautilus view** (judged): `book_e2e_check(..., engine=BookNautilusEngine(order_rule=arm))`.
  **Min-fee drag** = Σ over orders of `max(0, 5 − 5 bps × order notional)` (the part of the fee
  the floor adds; orders grouped by Nautilus order id), as bps/yr of mean NAV — the same
  definition podS used, so B0 is comparable to podS's 104.0 / 4.7 bps/yr.
* **Twin view**: `share_ledger(...)` on the same weights, the same e2e close panel, same rule and
  costs → the same drag statistic.
* Also reported: fills, median order CNY, share of orders below the floor, e2e CAGR, net CAGR /
  Sharpe (fee incl. floor + spread/impact), tracking error vs B0, lot-truncation, skips.
* **Research gate (sleeve only)**: `run_experiment(construct=[limit_aware_construct("cn.stock"),
  share_ledger_construct(arm, capital=3.6M, market="cn.stock", price_key="lot_px")])`, 5 purged
  folds, central cost, plus a 2× proportional-cost rerun of each arm (re-evaluation, no new
  trial). `lot_px` = back-adjusted close re-based to each name's first raw price.

## Decision rule (fixed)

On a book, an arm **passes** iff, vs that book's `B0`:

* **P1** Nautilus-view min-fee drag cut by **≥ 50%**;
* **P2** tracking error of daily net e2e returns vs `B0` **≤ 1.0%/yr**;
* **P3** engines agree: `|drag_twin − drag_nautilus| ≤ 10 bps/yr` for the arm **and** for `B0`.

**PASS** = the first arm in the order `L1`, `T10k` that passes P1–P3 on **cheap500** *and* P2 + P3
on the **sleeve** (P1 not judged there — nothing measurable to cut). Pre-specified tie-break is
the arm order (least intervention first), never the best number. No arm passes → **FAIL**, death
cause = the first failing criterion of `L1` on cheap500 (or "sleeve P2/P3" if cheap500 passed).

## Trial charge

The rule is an execution filter: it moves holdings only by skipping small resizes, never by a
signal. Still, `L1` and `T10k` change holdings and could be picked by outcome, so they are
charged: **sleeve → family `cn_zz1000_futures_hedge`, inherited k=14 (after podS) + 2 = `n_trials=16`,
`use_ledger_trials=False`** (podL/podP/podS pattern); `B0` is a re-evaluation of the family's
existing `long_only` config (no new trial); 2× cost reruns add none. **cheap500** is podI2's
benchmark basket (family `cn_ew_bench`, 1-trial benchmark convention); it is measured on the
execution side only (no `run_experiment`, no ledger rows), and its two arms are declared in
`results_zz1000.json` as `cn_ew_bench` execution variants for the PM.

## Run

```bash
# local synthetic smoke (random-walk panel; positive control: B0 shows floor drag that L1 cuts,
# and the twin agrees with Nautilus)
uv run python research/pods/podAA_min_ticket/eval.py --synthetic

# fornax (data lives there; zz1000 score cache symlinked into the run worktree's research/data_cache)
FORNAX_DIR=workspace/zc/pods-run-podAA scripts/pod_fleet.sh deploy
FORNAX_DIR=workspace/zc/pods-run-podAA scripts/pod_fleet.sh run podAA_min_ticket
FORNAX_DIR=workspace/zc/pods-run-podAA scripts/pod_fleet.sh collect podAA_min_ticket
```

## Result — FAIL (death: `L1 cheap500 P3_engine_agreement`)

Receipts: `results_zz1000.json` (clean run, fornax commit `3c61d89d`, 2026-10-14) and
`results_zz1000_confounded.json` (first run, kept as evidence; see below). The pre-registered rule
above is applied as written. Nothing was re-adjudicated, and no arms or trials were added between
the two runs.

**Why there are two runs.** The first run hit bug **qs-m7rp**: `BookNautilusEngine` used Nautilus's
default `RiskEngine` (`max_order_submit_rate=100/00:00:01`). A rebalance submits every order on one
bar, so every order past the 100th was **denied** and never traded. The first run had 28,389 / 1,601
/ 1,152 denied orders on cheap500 B0/L1/T10k and 3,756 / 3,274 / 2,783 on the sleeve. That run's
death cause (`L1 cheap500 P2_te_vs_B0`, TE 1.30%) came from the denials. qs-m7rp is fixed in this
PR. The re-run used the same pre-registration and has **0 denied orders on every book and arm**.
The only orders still skipped are price-limit orders (cheap500 5,658; sleeve 1,355) and 12 sleeve
sub-lot orders, which is expected.

### Verdict table (clean run, OOS 2022-04-01 → 2026-07-31, central cost, CNY 3.6M)

Min-fee drag is in bps/yr of mean NAV. P1 = Nautilus drag cut ≥ 50% vs B0. P2 = TE of daily net
e2e returns vs B0 ≤ 1%/yr. P3 = |twin − Nautilus drag| ≤ 10 bps/yr for the arm **and** for B0.

| book | arm | drag Nautilus / twin | orders N / twin | net CAGR | P1 cut | P2 TE | P3 arm gap · B0 gap | arm |
|---|---|---|---|---|---|---|---|---|
| cheap500 | B0 | 132.5 / 117.4 | 48,100 / 43,051 | 3.43% | — | — | — · **15.1** | control |
| cheap500 | L1 | 25.3 / 23.9 | 11,632 / 11,109 | 4.76% | 80.9% ✓ | 0.48% ✓ | 1.4 · **15.1 ✗** | **FAIL (P3)** |
| cheap500 | T10k | 2.9 / 2.9 | 3,022 / 3,023 | 3.49% | 97.8% ✓ | 2.96% ✗ | 0.0 · **15.1 ✗** | FAIL (P2, P3) |
| sleeve | B0 | 6.0 / 5.6 | 10,413 / 10,219 | 8.01% | — | — | — · 0.4 | control |
| sleeve | L1 | 1.9 / 1.8 | 8,714 / 8,656 | 8.21% | (68.7%, not judged) | 0.24% ✓ | 0.1 · 0.4 ✓ | pass |
| sleeve | T10k | 0.0 / 0.0 | 7,820 / 7,817 | 8.06% | (100%, not judged) | 0.36% ✓ | 0.0 · 0.4 ✓ | pass |

No arm passes cheap500, so the result is **FAIL**. The death cause is the first failing criterion
of `L1` on cheap500, which is **P3: the B0 control's engine gap is 15.1 bps/yr, above the 10 bps
tolerance.** L1 itself passes P1 (−81% drag) and P2 (TE 0.48%), and its own twin gap is 1.4 bps.

**Confounded → clean, cheap500:**

| arm | drag N/twin | TE vs B0 | denied |
|---|---|---|---|
| B0 | 104.8/117.4 → 132.5/117.4 | — | 28,389 → 0 |
| L1 | 25.0/23.9 → 25.3/23.9 | 1.30% → 0.48% | 1,601 → 0 |
| T10k | 2.8/2.9 → 2.9/2.9 | 2.93% → 2.96% | 1,152 → 0 |

In the confounded run, the denials suppressed B0's floor drag on the Nautilus side (104.8 bps).
Once B0 can actually trade, Nautilus now sends **more** orders than the twin rather than fewer, and
the B0 gap changes sign: −12.6 → +15.1 bps/yr.

### What the B0 engine gap is

The gap is Nautilus min-fee drag minus `share_ledger` twin drag on the no-rule control. It comes
entirely from **order count**. Nautilus sends 48,100 orders and the twin sends 43,051 (+11.7%).
The median ticket (677 vs 695 CNY) and the share of orders below the floor (99.9% in both) match.
So the drag ratio (132.5/117.4 = 1.13) is just the order ratio (1.12). Any rule that suppresses
1-lot resizes removes the gap: L1's gap is 1.4 bps and T10k's is 0.0. The sleeve (34k CNY tickets,
23% below the floor) has a B0 gap of 0.4 bps.

From reading the code (not yet confirmed with a probe), the mechanism is a **twin-model fidelity
gap, not a Nautilus matching or fee bug**. The twin sizes every name on a rebalance row off **one**
NAV marked at that row's closes. `BookNautilusEngine`'s replay sizes each name inside `on_bar` off
a running NAV (`cash + Σ pos × last_close`) where names whose bar has not arrived yet are still
marked at the **previous** close, and fills land at Nautilus's bar-fill price. Under B0 every
1-lot rounding flip becomes an order. So a NAV that differs by a fraction of a percent from name
to name turns into about 5k extra 1-lot orders over 4.3 years. Arguably the engine's per-bar NAV
snapshot is the less realistic of the two, because a real account sizes a rebalance off one NAV.
That would be an engine-side replay detail (`_BookReplay.on_bar`), not a Nautilus fee or matching
defect. Either way, this pod does not adjudicate it: P3 was pre-registered on B0 as well, so it
fails as written.

### Research gate (sleeve, family `cn_zz1000_futures_hedge`, n_trials 16)

Every arm is **REJECT** on deflated Sharpe (the family's sleeve is not new alpha). Central-cost
OOS Sharpe is B0 0.083 / L1 0.083 / T10k 0.079, with dsr_prob ≈ 0.05. At 2× cost the OOS Sharpe
is −0.090 / −0.091 / −0.096. The rule leaves the sleeve's research picture unchanged, as P2
already showed. Scratch ledger rows (fornax
`~/workspace/zc/pods-run-podAA/research/pods/podAA_min_ticket/ledger/`, for PM promotion):
`podAA_sleeve_{B0,L1,T10k}_zz1000` and `podAA_sleeve_{B0,L1,T10k}_zz1000_2x`. cheap500 has no ledger
rows (`cn_ew_bench` execution-side only).

### Takeaways

* The share-space rule **does** what podS's weight-space band could not. On cheap500, L1 cuts the
  CNY 5 floor drag by 81% (132 → 25 bps/yr) at 0.48% TE and +1.3 pp net CAGR. T10k cuts it by 98%
  but drifts too far from B0 (TE 2.96%).
* The pre-registered verdict is still FAIL, because the twin used to cross-check Nautilus does
  not agree with it on the unruled control at the 10 bps tolerance. Before a rule like L1 can be
  promoted, that ~12% order-count disagreement on 1-lot-residue books has to be explained or fixed
  (one NAV per rebalance in the replay, or a twin that reproduces the engine's sizing).
