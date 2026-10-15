# Pod AI — re-judging podAA's min-ticket `OrderRule` on the fixed engine (#745 + #755)

Ticket **qs-2ytu.21** · follow-up of **qs-2ytu.10** (podAA, #745 FAIL) and **qs-2ytu.18** (podAF,
#755 PASS) · books = podAA's (podS's) two CN books · family **`cn_zz1000_futures_hedge`** (sleeve)
/ **`cn_ew_bench`** (cheap500, execution side only) · PM = Alpha Fleet. **Zero-trial
re-judgement**: no new arms, no new params, no `run_experiment`, no ledger rows.

> **Pre-registration.** This file and `eval.py` are committed before `eval.py` touches fornax data.
> The books, arms, criteria and decision rule are **podAA's own, verbatim**
> (`research/pods/podAA_min_ticket/README.md`). Nothing is re-tuned. The verdict flips only if one
> of podAA's pre-registered criteria flips. After the run only the "Result" section is appended.

## Why

podAA (#745) failed **only** on P3: on the cheap500 `B0` control, the `share_ledger` twin and
`BookNautilusEngine` disagreed on min-fee drag by 15.1 bps/yr (tolerance 10). `L1` itself passed
P1 (−80.9% drag) and P2 (TE 0.48%/yr). podAF (#755) traced the gap to the replay sizing each name
off a per-bar running NAV and fixed it (one NAV per rebalance timestamp). On the fixed engine
podAF measured every cell's gap at 0.00 bps/yr and the cheap500 `B0` Nautilus drag at 117.4 (was
132.5), so `L1`'s cut becomes 79.6%. **P2 (TE vs B0) was not re-measured** — #755 changes the
Nautilus path of `B0` and `L1` differently (B0 lost 5,049 orders, L1 lost 523), so the TE has to be
measured, not assumed.

## What is re-run (unchanged)

`eval.py` imports `podAA_min_ticket/eval.py` (which imports podS's builders) and calls its
`twin_view`, `nautilus_view`, `judge_book` and `verdict`. Nothing is re-implemented:

* books: `cheap500` (headline; 500 lowest-raw-price PIT zz1000 members, EW, monthly) and the frozen
  zz1000 `sleeve` (top 10%, EW × 0.95, 21-session hold), then `limit_aware_construct("cn.stock")`,
  OOS = back half of the panel (2022-04-01 → 2026-07-31);
* arms: `B0` = `OrderRule()`, `L1` = `OrderRule(band_lots=1)`, `T10k` = `OrderRule(min_ticket=10_000)`;
* capital CNY 3.6M; cost = `cost_profile("cn.stock").central`: fee leg 5 bps **with the CNY 5
  per-order floor charged in-engine** (`min_fee` from yaml), spread + impact (16.1 bps,
  proportional) charged on every fill's notional when building the net NAV; 100-share lots,
  ±10% limit, T+1.

**Accounting (podS rule from #754).** The floor is charged **once**, by the engine. podAA's
`_net_equity` subtracts only the spread + impact legs, and its "min-fee drag" is a reported
statistic (Σ over orders of `max(0, 5 − 5 bps × notional)`), never subtracted again. podAA was
already pre-registered this way, so nothing changes here.

## Criteria (podAA's, verbatim)

On a book, an arm **passes** iff, vs that book's `B0`:

* **P1** Nautilus-view min-fee drag cut by **≥ 50%** (judged on cheap500 only);
* **P2** tracking error of daily net e2e returns vs `B0` **≤ 1.0%/yr**;
* **P3** `|drag_twin − drag_nautilus| ≤ 10 bps/yr` for the arm **and** for `B0`.

**ADOPT** = the first arm in the order `L1`, `T10k` that passes P1–P3 on **cheap500** and P2 + P3
on the **sleeve** (podAA's `verdict`, unchanged; podAA called it PASS). Otherwise **NOT ADOPT**,
death cause = the first failing criterion of `L1` on cheap500 (or "sleeve P2/P3").

**Reported, not judged** (declared now, so they cannot be picked afterwards):

* old (podAA clean run, fornax `3c61d89d`) vs new value of every criterion, per book × arm;
* **2× cost**, execution side: net e2e CAGR / Sharpe and TE vs `B0` with every cost leg doubled —
  the fee leg incl. the CNY 5 floor charged once more per order on top of the engine's, and
  spread + impact at 2 × 16.1 bps. Computed from the same fills; no extra engine run.
* **Research gate** (sleeve DSR): carried over from podAA's receipt, unchanged by construction —
  #755 only touched `_BookReplay` (the Nautilus replay); `share_ledger_construct` and the
  VectorEngine path `run_experiment` uses are untouched. Every sleeve arm was REJECT on DSR
  (n_trials 16): the sleeve is not new alpha, and P1–P3 do not depend on it.

## Trial charge

**0.** Re-evaluation of podAA's already-charged arms (`L1`, `T10k` were charged in the family's
k=16) on a fixed engine. No `run_experiment` call, no ledger rows; the receipt declares
`n_trials: 0`.

## Run

```bash
uv run python research/pods/podAI_rejudge_min_ticket/eval.py --synthetic   # offline smoke

# fornax (zz1000 score cache symlinked into the run worktree's research/data_cache, as podAA/podAF)
FORNAX_DIR=workspace/zc/pods-run-podAI scripts/pod_fleet.sh deploy
FORNAX_DIR=workspace/zc/pods-run-podAI scripts/pod_fleet.sh run podAI_rejudge_min_ticket
FORNAX_DIR=workspace/zc/pods-run-podAI scripts/pod_fleet.sh collect podAI_rejudge_min_ticket
```

## Result — **ADOPT `L1`** (podAA rule: PASS; podAA was FAIL on P3)

Receipt: `results_zz1000.json` (fornax commit `0ddbd206` = origin/main `8557c969` with #745 + #755,
plus this pod's pre-registration; 2026-10-15). There were **0 denied orders** on every book and arm.
The only skips were price-limit (cheap500 5,658; sleeve 1,355) and 8–10 sleeve sub-lot orders. The
criteria are applied as written. Each cell shows **old (podAA clean run, pre-#755) → new**.

### Verdict table (OOS 2022-04-01 → 2026-07-31, central cost, CNY 3.6M)

| book | arm | drag Nautilus / twin (bps/yr) | orders N | net CAGR | P1 cut ≥ 50% | P2 TE ≤ 1% | P3 arm gap · B0 gap ≤ 10 | pass |
|---|---|---|---|---|---|---|---|---|
| cheap500 | B0 | 132.5/117.4 → **117.4/117.4** | 48,100 → 43,051 | 3.43 → 3.58% | — | — | — · 15.1 → **0.0** | control |
| cheap500 | **L1** | 25.3/23.9 → **23.9/23.9** | 11,632 → 11,109 | 4.76 → 4.73% | 80.9 → **79.6% ✓** | 0.48 → **0.49% ✓** | 1.4 → 0.0 · 15.1 → **0.0 ✓** (was ✗) | ✗ → **✓** |
| cheap500 | T10k | 2.9/2.9 → 2.9/2.9 | 3,022 → 3,023 | 3.49 → 3.50% | 97.8 → 97.5% ✓ | 2.96 → **2.95% ✗** | 0.0 → 0.0 · 15.1 → 0.0 ✓ | ✗ → ✗ |
| sleeve | B0 | 6.0/5.6 → 5.6/5.6 | 10,413 → 10,219 | 8.01 → 7.90% | — | — | — · 0.4 → 0.0 | control |
| sleeve | L1 | 1.9/1.8 → 1.8/1.8 | 8,714 → 8,656 | 8.21 → 7.84% | (68.7 → 68.3%, not judged) | 0.24 → 0.17% ✓ | 0.1 → 0.0 · 0.4 → 0.0 ✓ | ✓ → ✓ |
| sleeve | T10k | 0.0/0.0 → 0.0/0.0 | 7,820 → 7,817 | 8.06 → 7.86% | (100%, not judged) | 0.36 → 0.33% ✓ | 0.0 · 0.4 → 0.0 ✓ | ✓ → ✓ |

**Flipped criterion: P3 only.** The cheap500 B0 engine gap went from 15.1 to 0.0 bps/yr, which is
podAF's fix reproduced cell for cell. P1 and P2 hold on the fixed engine: the L1 cut is 79.6%
(podAF's predicted figure) and the TE is 0.49%/yr (it moved by 0.01 pp). `L1` is the first arm in
the pre-specified order, and it passes P1–P3 on cheap500 and P2 + P3 on the sleeve. **ADOPT
`L1`.** T10k still fails P2 (TE 2.95%/yr), but the tie-break never reaches it.

Reading:

* The twin's numbers are bit-identical to podAA's. The Nautilus side now lands on the twin order
  for order in every cell, so P3 is exact rather than merely within tolerance.
* On cheap500, L1 adds **+1.14 pp net CAGR** over B0 (4.73% vs 3.58%) and raises net Sharpe from
  0.27 to 0.33. With #755 the B0 control itself is 15 bps/yr cheaper than podAA measured it, so
  the edge over B0 is a little smaller than podAA's +1.34 pp.
* On the sleeve, L1 is cost-neutral to slightly negative at central cost (−0.05 pp net CAGR, Sharpe
  0.456 vs 0.458). The sleeve's B0 floor drag is only 5.6 bps/yr, so there is almost nothing to
  cut, and the 1-lot residue the rule leaves behind drifts the book. The sleeve was pre-registered
  for non-regression on P2 + P3 only, and it passes both. podAA showed +0.20 pp here, but that
  figure did not survive the engine fix. It was the same per-bar-NAV artefact.

### 2× cost (reported, not judged; every cost leg doubled, from the same fills)

| book | arm | net CAGR 1× → 2× | net Sharpe 1× → 2× | TE vs B0 at 2× |
|---|---|---|---|---|
| cheap500 | B0 | 3.58 → 1.89% | 0.272 → 0.197 | — |
| cheap500 | L1 | 4.73 → **4.18%** | 0.325 → 0.299 | **1.08%** |
| cheap500 | T10k | 3.50 → 3.27% | 0.277 → 0.265 | 3.73% |
| sleeve | B0 | 7.90 → 4.64% | 0.458 → 0.310 | — |
| sleeve | L1 | 7.84 → 4.65% | 0.456 → 0.310 | 0.20% |
| sleeve | T10k | 7.86 → 4.73% | 0.458 → 0.314 | 0.40% |

At 2× cost, L1's advantage on cheap500 roughly triples (+2.29 pp vs B0), because doubling costs
doubles the floor B0 pays on ~43k one-lot orders. The TE vs B0 rises to 1.08%/yr, just above P2's
1% bar. That is expected: at 2× cost the two arms differ by a larger cost wedge, and TE is
measured on net returns. P2 is judged at central cost as pre-registered, so this does not change
the verdict. It is still a caveat: under stressed costs, L1 departs from B0 *because* it saves
more.

### Research gate (carried over from podAA, not re-run)

Sleeve, family `cn_zz1000_futures_hedge`, n_trials 16: every arm is REJECT on deflated Sharpe
(central OOS Sharpe B0 0.083 / L1 0.083 / T10k 0.079; at 2× cost −0.090 / −0.091 / −0.096). This
is unchanged by construction, because #755 did not touch the VectorEngine or
`share_ledger_construct`. The ADOPT is for an **execution rule** (`OrderRule(band_lots=1)`), not
for an alpha. The sleeve's alpha verdict stays REJECT.

### Trial charge

**0.** There was no `run_experiment` call and no ledger rows; the receipt declares `n_trials: 0`.
There are no fornax scratch ledger rows to promote from this pod. podAA's own rows
(`~/workspace/zc/pods-run-podAA/research/pods/podAA_min_ticket/ledger/`,
`podAA_sleeve_{B0,L1,T10k}_zz1000[_2x]`) are unaffected by this re-judgement.

### What to test next

1. **Make `OrderRule(band_lots=1)` the default for wide, cheap CN books in the execution path**
   (`BookNautilusEngine` / `LiveEngine` callers that run ≥ 100-name A-share books at < CNY 10k per
   name). That is an engineering ticket, not a research one, and it changes no signal. It needs a
   PM decision on where the default lives (market yaml vs. book config).
2. **podI2 / `cn_lockup_supply` A1 cheap500 under `L1`.** podAG showed its execution gate now
   passes, with the CNY 5 floor costing about 0.85%/yr on both books. L1 should recover most of
   that. The research gate is still the binding constraint (DSR at 86 trials), so this is low
   priority unless a research-side lift appears first.
3. **Other books that ran before #745 / #755** should be checked for floor drag on one-lot residue
   (wide CN books at small per-name tickets). L1 is now a measured, zero-trial remedy for them.
