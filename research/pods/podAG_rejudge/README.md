# Pod AG — re-judging podS and podI2 under the qs-m7rp / qs-qhxw engine fixes

Ticket **qs-2ytu.19** · follow-up of qs-2ytu.10 (#745) · re-judges **podS** (qs-2ytu.9, #732,
family `cn_zz1000_futures_hedge`) and **podI2** (qs-2ytu.1, #729, family `cn_lockup_supply`) · PM =
Alpha Fleet. **0 new alpha trials**: no new arms, no new params, no `run_experiment`, no ledger rows.

> **Pre-registration.** Committed before `eval.py` touches fornax data. The arms, criteria, and
> accounting below are the original pods' own. Nothing here is re-tuned. A verdict flips only if
> one of the original pre-registered criteria flips.

## Why

Two `BookNautilusEngine` defects were fixed in #745 (podAA):

* **qs-m7rp**: the engine used Nautilus's default `RiskEngine` limit
  (`max_order_submit_rate=100/s`). A rebalance submits every order on one bar, so every order after
  the 100th was **denied** and never traded. Nothing reported it.
* **qs-qhxw**: the engine charged only `commission_bps` on each fill and never applied the CNY 5
  per-order minimum commission.

podS and podI2 both ran their Nautilus execution arms before #745.

## Step 1 — denied orders in the ORIGINAL runs

These counts come from the committed `results_zz1000.json` of each pod (`skipped_by_reason.denied`).
They were cross-checked against the fornax run dirs `~/workspace/zc/pods-run-podS_mincomm_band`
(commit `921c68f4`) and `~/workspace/zc/pods-run-podI2_lockup_v2` (commit `d112cf2a`), which were
read only. The two sources match exactly. "Denied share" = denied / (fills + denied). This is
approximate, because one order can produce more than one fill.

**podS** (OOS 2022-04-01 → 2026-07-31, CNY 3.6M)

| book | arm | fills | **denied** | denied share | price-limit skips | lot skips |
|---|---|---|---|---|---|---|
| sleeve | B0 | 8,887 | **3,733** | 29.6% | 1,355 | 16 |
| sleeve | B10 | 8,699 | **3,312** | 27.6% | 1,543 | 20 |
| sleeve | B25 | 8,943 | **3,214** | 26.4% | 1,618 | 21 |
| sleeve | B50 | 9,053 | **3,175** | 26.0% | 1,642 | 22 |
| cheap500 | B0 | 38,755 | **29,502** | 43.2% | 5,658 | 0 |
| cheap500 | B10 | 40,220 | **12,203** | 23.3% | 7,038 | 0 |
| cheap500 | B25 | 34,421 | **5,586** | 14.0% | 7,589 | 0 |
| cheap500 | B50 | 27,672 | **3,085** | 10.0% | 7,589 | 0 |

**podI2** (A1 cheap500, OOS 2020-09-08 → 2026-07-31, CNY 3.6M, fee 23.04 bps floored central)

| book | fills | **denied** | denied share | price-limit skips |
|---|---|---|---|---|
| screen | 51,204 | **54,526** | 51.6% | 9,234 |
| basket | 50,067 | **54,290** | 52.0% | 9,097 |

The denials are **not neutral across arms**. On cheap500, the B0 control lost 43% of its orders and
B50 lost 10%. All of podS's D-criteria compare an arm against B0, so the denials distorted every
judged ratio. The direction of the distortion is not obvious ahead of time. Fewer B0 orders
understate B0's drag, which biases D1 against the band. But the denied orders were also never
traded, so the B0 path itself was off-model, which affects D2 and D3. podI2 lost about half of
every order, symmetrically across screen and basket, on both books of its paired E2 comparison.

## Step 2 — re-run (pre-registered)

`eval.py` imports `podS_mincomm_band/eval.py` and `podI2_lockup_v2/eval.py` (it does not edit
them). It rebuilds the same books from the same loaders and windows and calls the pods' own
Nautilus and judging functions on current main (#745 + #755; see the caveat below):

* **podS** (run first; headline): both books (`sleeve` headline, `cheap500` reported under the same
  rule) × `B0/B10/B25/B50` through `podS.nautilus_view`, then TE vs B0, then `podS.judge_book`.
  Same capital (CNY 3.6M), same cost (21.1 bps proportional in-engine, CNY 5 floor charged
  **post hoc per fill** on `fee_bps` 5), same OOS start, same 100-share lots. podS's
  pre-registered accounting charged the floor outside the engine, so the engine runs with
  **`min_fee=0`**. Otherwise the floor would be charged twice. The qs-qhxw fix therefore does not
  change podS's numbers. Only the qs-m7rp fix (no denials) does.
* **podI2**: `podI2.execution_gate(arm="cheap500", ...)` (screen + basket, OOS half, CNY 3.6M,
  `fee_bps` = floored central 23.04 bps). **Judged run = the identical call on current main**
  (yaml `min_fee` 5 CNY charged in-engine and no denials). This is "the pre-registered execution
  gate under both fixes". A second `min_fee=0` run isolates the denial fix. It is
  **reported, not judged**.

Criteria (verbatim from the original pre-registrations):

| pod | criterion | threshold | judged on |
|---|---|---|---|
| podS | D1 | Nautilus-view min-fee drag cut ≥ 50% vs B0 | sleeve headline (cheap500 reported) |
| podS | D2 | net e2e CAGR (after min-fee residual) ≥ B0's | same |
| podS | D3 | TE of daily net e2e returns vs B0 ≤ 1.0%/yr | same |
| podS | verdict | ADOPT = narrowest width passing D1–D3; else REJECT, death = first failing D of B25 | sleeve |
| podI2 | E1 | `book_e2e_check` on A1 screen: \|gap\| ≤ 200 bps/yr | screen book |
| podI2 | E2 | e2e CAGR(screen) − e2e CAGR(basket) > 0 | paired |
| podI2 | verdict | CONFIRMED needs R1–R5 **and** E1–E2 | — |

**Research gate is unchanged by construction.** podS's sleeve DSR verdicts (REJECT, n_trials 14)
and podI2's R1–R5 (research gate FAIL, death `R1_dsr_excess`, n_trials 86) are carried over from
their committed results. podI2's overall verdict therefore **cannot** flip to CONFIRMED whatever
E1/E2 show. Only its execution-gate status can change.

**Trial charge: 0.** These are re-evaluations of configs that were already charged, on a fixed
engine. `run_experiment` is not invoked, and no rows are written to a ledger.

### Caveat — podAF (qs-2ytu.18, #755)

Sibling pod podAF changes `_BookReplay`'s sizing. Instead of a running per-bar NAV, it takes **one
NAV snapshot per rebalance timestamp**. That was the source of podAA's +11.7% B0 order-count gap vs
the `share_ledger` twin. podAF measured that the change moves Nautilus order counts and drag, and
that the effect does **not** cancel between arms (cheap500 B0 orders 48,100 → 43,051; sleeve B0
+1.9%). **PM rule (added 2026-10-14, before any decision numbers were seen):** decision numbers
must come from an engine with **both** #745 (qs-m7rp + qs-qhxw) **and** #755.

* `results_zz1000.json` is the **judged** run: current main with #745 + #755.
* `results_zz1000_pre755.json` is the first run (#745 only, launched before #755 merged; fornax
  commit `e4762962` = origin/main `f9f0258d` + this pod's pre-registration). It is kept as a
  receipt and as a decomposition: the denial fix alone vs the denial fix plus the sizing fix. It is
  **not judged**.

The arms, criteria, accounting and windows are identical in both runs. Only the engine commit
differs.

## Run

```bash
# local synthetic smoke (both pods' own offline panels) -> results_synthetic.json
uv run python research/pods/podAG_rejudge/eval.py --synthetic

# fornax (podS and podI2 run as two parallel subprocesses; zz1000 score cache symlinked into the
# run worktree's research/data_cache, as for podS / podAA)
FORNAX_DIR=workspace/zc/pods-run-podAG scripts/pod_fleet.sh deploy
FORNAX_DIR=workspace/zc/pods-run-podAG scripts/pod_fleet.sh run podAG_rejudge
FORNAX_DIR=workspace/zc/pods-run-podAG scripts/pod_fleet.sh collect podAG_rejudge
```

**Synthetic positive control.** The small synthetic books have no denials. On the #745-only engine,
podS (`min_fee=0`) and podI2's `min_fee=0` run reproduced the old engine **bit-for-bit**. That shows
the wrapper changes nothing except the engine. On #745 + #755 the numbers move, because of the
sizing fix alone (cheap500 B0 912 → 903 fills, drag 38.3 → 37.8 bps/yr). The band still cuts the
synthetic drag (cheap500 B25 9.3 bps/yr). Both pods' synthetic verdicts are unchanged (podS ADOPT,
podI2 CONFIRMED on the planted drag).

## Result (fornax, 2026-10-14) — **verdicts UNCHANGED** (podS REJECT, podI2 REJECT)

Judged receipt: `results_zz1000.json` (fornax commit `4ac859ca` = origin/main `28c88560` with #745
and #755, plus this pod). Non-judged receipt: `results_zz1000_pre755.json` (#745 only). Both runs
had **0 denied orders on every book and arm**. Every Nautilus number below is three values
separated by "/": **original (pre-#745) / #745 only / judged (#745 + #755)**.

### podS — REJECT unchanged (death: `B25 D1_drag_cut`, unchanged)

Min-fee drag is in bps/yr of mean NAV (post-hoc floor per fill, as pre-registered). TE = annualised
tracking error of daily net e2e returns vs the same book's B0. ✓/✗ = judged run.

| book | arm | fills | drag | net CAGR | TE vs B0 | D1 cut ≥ 50% | D2 ΔnetCAGR ≥ 0 | D3 TE ≤ 1% | pass |
|---|---|---|---|---|---|---|---|---|---|
| sleeve | B0 | 8,887 / 10,365 / 10,147 | 4.7 / 6.3 / 5.7 | 8.12 / 7.41 / 7.40% | — | — | — | — | control |
| sleeve | B10 | 8,699 / 9,588 / 9,031 | 4.0 / 4.4 / 3.0 | 8.52 / 7.62 / 7.57% | 1.31 / 0.37 / 0.39% | 15.5 / 29.7 / **48.5% ✗** | +0.17pp ✓ | **0.39% ✓** (was ✗) | ✗ |
| sleeve | B25 | 8,943 / 9,696 / 9,110 | 4.7 / 4.9 / 3.4 | 8.61 / 7.75 / 7.74% | 1.41 / 0.47 / 0.49% | 0.9 / 21.7 / **40.9% ✗** | +0.34pp ✓ | **0.49% ✓** (was ✗) | ✗ |
| sleeve | B50 | 9,053 / 9,809 / 9,215 | 5.0 / 5.3 / 3.7 | 8.49 / 7.67 / 7.73% | 1.39 / 0.50 / 0.52% | −6.2 / 15.9 / **34.7% ✗** | +0.33pp ✓ | **0.52% ✓** (was ✗) | ✗ |
| cheap500 | B0 | 38,755 / 49,019 / 44,037 | 104.0 / 132.5 / 118.3 | 3.28 / 3.51 / 3.67% | — | — | — | — | control |
| cheap500 | B10 | 40,220 / 43,553 / 30,797 | 106.3 / 116.8 / 79.9 | 3.77 / 3.57 / 4.11% | 1.05 / 0.49 / 0.56% | −2.3 / 11.8 / **32.5% ✗** | +0.44pp ✓ | **0.56% ✓** (was ✗) | ✗ |
| cheap500 | B25 | 34,421 / 36,357 / 23,771 | 90.9 / 97.5 / 60.9 | 3.72 / 3.44 / 3.92% | 1.45 / 1.60 / 1.68% | 12.5 / 26.4 / **48.5% ✗** | +0.25pp ✓ | 1.68% ✗ | ✗ |
| cheap500 | B50 | 27,672 / 28,181 / 19,113 | 73.7 / 75.7 / 49.1 | 3.26 / 3.11 / 3.46% | 3.30 / 3.84 / 3.86% | 29.1 / 42.8 / **58.5% ✓** (was ✗) | −0.21pp ✗ | 3.86% ✗ | ✗ |

**Flipped criteria:** sleeve D3 at all three widths (✗ → ✓), cheap500 B10 D3 (✗ → ✓), and
cheap500 B50 D1 (✗ → ✓). **No width passes all of D1–D3 on either book, so the verdict stays
REJECT.** The death cause (first failing D of sleeve B25) is still D1.

Reading:

* **The denials caused podS's sleeve D3 failures.** Sleeve TE vs B0 was 1.3–1.4%/yr, when each arm
  lost a different set of orders (B0 lost 3,733 orders, B50 lost 3,175). With every order executed
  (#745 alone gives the same picture), the band's sleeve TE is 0.4–0.5%/yr.
* **The denials also suppressed the band's measured saving.** On the #745 + #755 engine, the band
  cuts cheap500 drag by 33–59% (it was −2% to 29%). The sleeve cut is 35–49%, against a B0 drag of
  only 5.7 bps/yr. Sleeve B10 misses D1 by 1.5 points, on a 2.7 bps/yr absolute saving, which is
  below podAA's own 10 bps engine-agreement tolerance. It is a miss as written, not a near-pass to
  re-litigate.
* **#755 (one NAV per rebalance) matters as much as the denial fix for D1.** With #745 alone, B25's
  cut was 21.7% sleeve and 26.4% cheap500. With #755 as well, it is 40.9% and 48.5%. The running
  per-bar NAV had been generating one-lot residue orders on names the band kept, which is podS's
  stated death mechanism. Part of that mechanism was therefore an engine artefact.
* podS's own "what next" was podAA's share-space `OrderRule(band_lots=1)`. That rule got 81% cut at
  0.48% TE on cheap500 (pre-#755), which is still the better mechanism.

The research gate (sleeve DSR, n_trials 14) is unchanged by construction: REJECT, dsr_prob ≈ 0.12.

### podI2 — REJECT unchanged (death: `R1_dsr_excess`); execution gate **FAIL → PASS**

A1 cheap500, OOS 2020-09-08 → 2026-07-31, CNY 3.6M, `fee_bps` 23.04 (floored central). The judged
run is the identical `execution_gate` call on current main, with the yaml `min_fee` charged
in-engine.

| | original (pre-#745) | #745 only, judged call | **#745 + #755, judged** | #745 + #755, `min_fee=0` (not judged) |
|---|---|---|---|---|
| screen fills / denied | 51,204 / 54,526 | 66,443 / 0 | **61,224 / 0** | 62,200 / 0 |
| basket fills / denied | 50,067 / 54,290 | 65,943 / 0 | **60,621 / 0** | 61,677 / 0 |
| screen e2e CAGR (vector 4.93%) | 4.53% | 3.61% | **3.77%** | 4.62% |
| basket e2e CAGR (vector 4.72%) | 4.57% | 3.47% | **3.63%** | 4.45% |
| **E1** screen gap (≤ 200 bps) | −39.5 ✓ | −131.5 ✓ | **−115.8 ✓** (provisional) | −30.5 |
| **E2** paired e2e excess (> 0) | **−0.038% ✗** | +0.144% ✓ | **+0.144% ✓** | +0.171% |
| e2e excess Sharpe / retention vs vector +0.204% | −0.02 / −18% | 0.53 / 70% | **0.60 / 71%** | 0.70 / 84% |

**E2 flips ✗ → ✓.** The original "the screen dies in execution" result was a product of qs-m7rp:
both books lost about 52% of their orders, and the e2e CAGR difference was noise from which orders
survived. With every order executed, the paired e2e excess is **+0.14%/yr**, which keeps 71% of the
vector excess. The in-engine CNY 5 floor costs about 0.85%/yr on **both** books (the e2e CAGR falls
from 4.6% to 3.8%), so it costs about 0.03%/yr of the excess. E1 still passes, but its headroom
shrinks from 160 to 84 bps/yr. That shrinkage is the floor, now priced in-engine. E1 is
vector-vs-Nautilus and is provisional.

**The overall verdict cannot flip:** the research gate failed on R1 (excess Sharpe 0.84, DSR P =
0.35 at 86 trials, breakeven 1.71) and on R2 (2× cost Sharpe 0.67). The finding is that
`cn_lockup_supply`'s 500-name screen **survives execution**. Its binding constraint is
**statistical**, not execution. (`min_fee_residual` in the podI2 receipts is podI2's post-hoc
estimate. On the judged run the engine already charges the floor, so that field is
informational only.)

### Trial charge

**0.** There was no `run_experiment` call and no ledger rows. Both receipts declare
`n_trials: 0`.

### What to test next

1. **podI2 / `cn_lockup_supply`:** the execution gate is no longer the blocker, so any next round is
   a research-side question. The edge (excess Sharpe 0.84, final regime 2025–26 Sharpe 0.12)
   would need about 2× more Sharpe to clear 86 trials. Without a new mechanism that is not worth
   another trial. Low priority.
2. **podS:** do not reopen the weight-space band. The share-space `OrderRule` (podAA) is the right
   seam. Its P3 failure (B0 engine gap 15.1 bps) was what #755 fixed (podAF: gap 15.1 → 0.0). So
   **re-judge podAA's L1 on #745 + #755**. That is a zero-trial re-judgement of the same kind as
   this one, and it is the one most likely to flip (L1 already passed P1 and P2).
3. **Book-level hygiene:** any other pod whose Nautilus arm ran before #745 (denials past 100
   orders/bar) should have its denied count checked from its committed `skipped_by_reason`. Wide
   CN books (≥ 100 names) are the exposed ones.
