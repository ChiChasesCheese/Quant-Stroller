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
