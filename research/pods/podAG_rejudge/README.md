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
