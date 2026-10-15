# Pod AJ: denied-order sweep over every pre-#745 / pre-#755 book_e2e verdict

Ticket **qs-2ytu.22**, a follow-up of qs-2ytu.19 (podAG, #754). PM = Alpha Fleet. This is an
**audit with 0 alpha trials**: there is no `run_experiment` call, no ledger row and no new arm.

> **Pre-registration.** This file is committed before `rerun.py` touches any fornax input. The
> scope, the engine vintages, the re-run rule and the at-risk rule are fixed here. After the run,
> only the "Result" section is appended.

## Why

Two `BookNautilusEngine` defects changed what an execution-gate number means:

| fix | PR | merged (PDT) | main commit | what the engine did before |
|---|---|---|---|---|
| qs-m7rp + qs-qhxw | #745 | 2026-10-13 19:28 | `bcc520e9` | Nautilus's default `RiskEngine` throttle (100 orders/s) **denied** every order after the 100th on a rebalance bar, and nothing reported it. The CNY 5 / $1 per-order floor was not charged in-engine. |
| qs-2ytu.18 | #755 | 2026-10-14 06:47 | `28c88560` | `_BookReplay` sized each name off a **running per-bar NAV**, so names of one rebalance were sized off different NAVs. That added extra one-lot orders (podAF: cheap500 B0 +11.7%, sleeve +1.9%). |

The ticket asks which pod verdicts rest on numbers from an engine without one or both fixes, how
many orders those runs lost to denial, and whether any **confirmed** book's E-criteria are at risk.

## Engine vintages

* **V0, pre-#745**: any run on a tree without `bcc520e9`. Denials possible (> 100 orders on one
  bar), no in-engine floor, per-bar NAV.
* **V1, #745 only**: no denials, floor in-engine (yaml `fees.min_fee`), per-bar NAV.
* **V2, #745 + #755**: current main. No `src/` commit after `28c88560` (checked
  `git log 28c88560..8557c969 -- src`).

A receipt's vintage is taken from the PR that committed it (merge order on main). For receipts
produced inside the fixing PR itself (podAA's two runs in #745, podAF in #755, podAG's two runs
in #754), the vintage comes from that pod's README, which names the commit each run used.
`sweep.py` checks the merge-order part with `git merge-base --is-ancestor`.

## Scope

1. Every committed `research/pods/*/results_*.json` that contains a `BookNautilusEngine` /
   `book_e2e_check` arm. Found by searching for `book_e2e`, `Nautilus`, `skipped`, `denied`,
   `e2e_cagr` and `gap_bps`, then reading each hit. Synthetic receipts are listed but never judged.
2. Fornax run dirs `~/workspace/zc/pods-run-*` (read only): every uncommitted
   `research/pods/*/results.json`, cross-checked against the committed receipts.
3. Outside `research/pods` (pre-fleet research scripts that call `book_e2e_check`): listed with
   their verdict status, but not swept in depth (see "Out of scope").

## Measurement

* **Denied** = rows of `BookBacktestResult.skipped` with reason `denied`, plus `rejected` and
  `risk_denied`. The engine has recorded Nautilus `OrderDenied` / `OrderRejected` as skip rows
  since #188 (2026-07-10), so the counts are exact wherever a receipt stored the skip
  value-counts. A receipt that stored the **full** reason value-counts but has no `denied` key
  therefore recorded **0**. A receipt that stored no skip counts at all is reported as
  **unknown**, together with how to obtain the count.
* **Denied share** = denied / (fills + denied). This is podAG's definition. It is approximate,
  because one order can produce more than one fill.
* **Structural bound.** A book that never submits more than 100 orders on one bar cannot hit the
  throttle. Its maximum orders per bar is the number of names it can trade on one rebalance,
  read from the weight panel.

## Re-run rule (the ticket's own)

A verdict is re-run iff **denied share > 1%**, or **a criterion margin < the #755 order shift**.

* Verdicts that already have a V2 re-judgement on main are not re-run again. They are cited:
  podS and podI2 (podAG #754), and podAA's sleeve/cheap500 engine agreement (podAF #755). podAA's
  L1 verdict itself is qs-2ytu.21, which the PM has already filed.
* For the few-instrument books (podR, podW, podX, podAD), the #755 shift is **not in any
  committed receipt**. The only way to learn it is to run the book's own gate on V2, so the rule
  cannot be evaluated without that run. These gates run locally in seconds on the original fornax
  input dumps. They are therefore re-run as the **measurement that decides the rule**:
  * **podX** (`qs-2ytu.4` CONFIRMED, deployable IC + 510500 book). Its run also re-measures
    podR's futures-only book (the "before" column).
  * **podAD** (`qs-2ytu.14` CONFIRMED, DM4 ETF book).
  * **podW** (FAIL W1). Its inputs are podR's dump plus raw EODHD 510500 rows. Both are in
    podX's dump. Whether they are byte-identical to podW's inputs is decided by the V0 control
    below, not assumed.

**Protocol** (`rerun.py`). Each pod's own script is imported unmodified and its own `main()` is
called on the original fornax dump: podX `exec_inputs` @41fc8072 and podAD `exec_inputs`
@32ab5550, both copied read-only. The run is repeated on three `quant` source trees:

| run | tree | role |
|---|---|---|
| V0 | `c3d96d5e` (#751 merged, last main commit before #745) | **positive control**: must reproduce the pod's committed receipt (judged numbers to ≤ 0.01 bps / 1e-6 Sharpe, identical fill and skip counts). If it does not, that pod's re-run is **void** and the row stays "unknown". |
| V1 | `bcc520e9` (#745) | decomposition only: the denial and floor fixes without #755 |
| V2 | current checkout (#745 + #755) | **judged** |

The judged run is the identical call on current main. podAG used the same convention for podI2,
so the engine charges the yaml floor (cn.stock CNY 5, us.stock $1). podX and podW also top the
ETF floor up post hoc, as pre-registered. On V1/V2 the floor is therefore counted twice. The
size of that double count is bounded by the committed top-up (podX: CNY 5.31 over 11.3 years,
< 0.02 bps/yr). It is reported, not removed.

## At-risk rule (fixed)

A **confirmed** book's verdict is **at risk** iff, on V2, any of the pod's own pre-registered
E-criteria flips, judged by the pod's own `judge()`. A criterion whose V2 − V0 shift is at
least half of its V0 margin is flagged **thin**: it is reported, but not judged. For podAD, the
PM's tick-6 note compared executed SR 0.657 with breakeven 0.641. That comparison is **reported**
on V2. It is not one of podAD's pre-registered criteria (E3's floor is 0.304), so it cannot put
the verdict at risk under this rule.

Any at-risk or thin row becomes a **proposed** re-judgement ticket in the hand-back. This pod
files no bd ticket.

## Trial charge

**0.** Every re-run re-evaluates configurations that were already charged, on a fixed engine.
The receipts declare `n_trials_new_this_pod: 0`.

## Run

```bash
uv run python research/pods/podAJ_denied_sweep/sweep.py            # offline: committed receipts only

# re-runs: copy the original dumps read-only from fornax (gitignored), then 3 pods x 3 vintages
rsync -a chi-chenheng:workspace/zc/pods-run-podX_ic_regate/research/pods/podX_ic_regate/exec_inputs/ \
  research/pods/podAJ_denied_sweep/exec_inputs/podX/
rsync -a chi-chenheng:workspace/zc/pods-run-podAD/research/pods/podAD_pension_exec/exec_inputs/ \
  research/pods/podAJ_denied_sweep/exec_inputs/podAD/
uv run python research/pods/podAJ_denied_sweep/rerun.py --all
uv run python research/pods/podAJ_denied_sweep/sweep.py            # now folds the re-runs in
```
