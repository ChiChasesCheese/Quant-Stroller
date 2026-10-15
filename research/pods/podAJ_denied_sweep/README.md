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

## Run log (appended after pre-registration)

* Before the pre-registration commit, the two fornax dumps were copied read-only and only their
  shapes were read: podX weights 2,746 × 57 contracts, with at most 1 non-zero per row; podAD
  weights 7,825 × 8 legs. No gate ran. The md5 of each copied `weights.parquet` matches the
  fornax file. Pre-registration was committed at `09597d16` and pushed.
* `rerun.py --all` (local, repo-pinned nautilus-trader). There are 9 runs of a few seconds each.
  In every child run, the `quant` package was imported from the intended tree (`v0`/`v1` from a
  `git archive` export, `v2` from the checkout), and the child asserted this.
* The receipts were then regenerated with two bookkeeping changes. The tree is now recorded as
  an identifier instead of an absolute path. The old `src` exports were moved out of the repo
  to `$TMPDIR`, because repo-wide probes such as `test_qs_q3dn` scan gitignored files too and
  flagged a second `quant/` under `research/`. Every number was bit-identical, because the
  engine is deterministic.

## Result: **no confirmed book is at risk**. 0 trials.

Receipts: `results_sweep.json` (the sweep and the at-risk computation) and
`results_rerun_<pod>_<v0|v1|v2>.json` (each pod's own receipt format, plus a `podAJ_rerun` block
that names the engine tree).

### 1. Sweep: every committed receipt with a BookNautilusEngine arm

"Runs" is the number of engine runs found in the receipt (book × arm × capital × window). "Share"
is denied / (fills + denied) over all of a receipt's runs. "Worst run" is the highest share of any
single run. Every receipt stored the full skip-reason counts, so no denied count is **unknown**.
The vintage check compares the commit that added each file with the two fixes. For receipts run
inside a fixing PR, the README's run commit decides.

| pod · receipt | PR | engine | max orders / bar | runs | fills | **denied** | share | worst run | verdict on it | status |
|---|---|---|---|---|---|---|---|---|---|---|
| podI2 · `results_zz1000.json` | #729 | **V0** | 500 | 2 | 101,271 | **108,816** | 51.8% | 52.0% | REJECT (R1 DSR); exec E2 FAIL | re-judged on V2 by **podAG #754**: REJECT unchanged, E2 FAIL → PASS |
| podS · `results_zz1000.json` | #732 | **V0** | ~100 / 500 | 8 | 176,650 | **63,810** | 26.5% | 43.2% | REJECT (B25 D1) | re-judged on V2 by **podAG #754**: REJECT unchanged (sleeve D3 now passes, D1 still fails) |
| podAA · `results_zz1000_confounded.json` | #745 | **V0** | ~100 / 500 | 6 | 77,126 | **40,955** | 34.7% | 42.4% | none (superseded in-PR) | evidence only |
| podAA · `results_zz1000.json` | #745 | V1 | ~100 / 500 | 6 | 89,701 | 0 | 0 | 0 | FAIL (L1 cheap500 P3) | **pre-#755**: podAF #755 shows P3 now holds; re-judge = **qs-2ytu.21** (open) |
| podR · `results_exec_e2e.json` | #736 | **V0** | 2 | 6 | 409 | 0 | 0 | 0 | exec PASS ⇒ confirmed, **withdrawn** tick 4 (E2 −224.7) | superseded by podX; re-measured below |
| podW · `results_exec_mixed.json` | #739 | **V0** | 3 | 8 | 373 | 0 | 0 | 0 | FAIL W1 | **re-run below** |
| podX · `results_exec_regate.json` | #741 | **V0** | 3 | 12 | 745 | 0 | 0 | 0 | exec PASS ⇒ **qs-2ytu.4 CONFIRMED** (deployable book) | **re-run below** |
| podAD · `results_exec_gate.json` | #751 | **V0** | 8 | 8 | 33,947 | 0 | 0 | 0 | exec PASS ⇒ **qs-2ytu.14 CONFIRMED** (DM4 ETF book) | **re-run below** |
| podAF · `results_zz1000.json` | #755 | V2 | ~100 / 500 | 6 | 83,875 orders | 0 | 0 | 0 | PASS (engine fix) | current |
| podAG · `results_zz1000_pre755.json` | #754 | V1 | ~100 / 500 | 12 | 464,173 | 0 | 0 | 0 | not judged (PM rule) | receipt |
| podAG · `results_zz1000.json` | #754 | V2 | ~100 / 500 | 12 | 400,943 | 0 | 0 | 0 | podS / podI2 re-judgement | current |

* **The denials hit only wide CN books**: podI2, podS and podAA's first run. Their verdicts were
  re-judged on V2 by podAG (#754), or are being re-judged by qs-2ytu.21 (podAA L1). This sweep
  found **no other receipt with a single denied order**. That is structural, not luck: every
  other book submits at most 8 orders on a bar, far below the 100-per-bar throttle.
* **Fornax run dirs** (read only): the only uncommitted receipts with denial counts are
  `pods-run-podS_mincomm_band/.../results.json` (3,733 / 3,312 / 3,214 / 3,175 / 29,502 / 12,203 /
  5,586 / 3,085) and `pods-run-podI2_lockup_v2/.../results.json` (54,526 / 54,290). Both are
  identical to the committed receipts. podAG's run dir has 0 everywhere. No other run dir holds
  a book_e2e receipt that is not committed.
* **podI** (`podI_lockup_supply`) has no engine arm: its execution evidence is a lot-feasibility
  count. podAC, podZ and podY declare "execution gate not run". Nothing to sweep there.
* Every merge-order vintage check agrees with the table (`results_sweep.json` → `vintage_check`).

### 2. The #755 order shift and the re-run rule

* Wide books, from receipts already on main: cheap500 B0 orders −10.5% (48,100 → 43,051), sleeve
  B0 −1.9%, cheap500 L1 −4.5% (podAF). These verdicts are already on V2 or in qs-2ytu.21.
* Few-instrument books: no receipt carried this number, so it was measured (protocol above). The
  **V0 positive control reproduced all three committed receipts exactly** (podX, podW and
  podAD: every judged number to 1e-6, and identical fill, skip and mismatch counts). This also
  shows that podW's inputs are byte-identical to podX's dump.

| book | fills V0 → V2 | denied V0 → V2 | what #755 changed |
|---|---|---|---|
| podR futures-only (inside podX's run) | 113 → 113 | 0 → 0 | nothing: one instrument, so there is only one NAV. E1 −123.8 and E2 **−224.7** are bit-identical. E2 still fails, so the "withdrawn" ruling stands. |
| podW mixed (EODHD 510500) | 170 → 170 full · 53 → 53 OOS | 0 → 0 | the full-sample pre-pass vs engine contract mismatch goes 1 → 0 (report-only; W3 is judged OOS, where it was already 0) |
| podX mixed (NAV-TR 510500) | 170 → 170 full · 53 → 53 OOS | 0 → 0 | same mismatch 1 → 0; full-sample TE 1.67% → 1.61% |
| podAD DM4 ETF | 4,339 → 4,335 full · 3,799 → 3,794 OOS | 0 → 0 | −0.1% of fills (small drift re-sizes) |

The full-sample "pre-pass vs engine contract mismatch" that podW and podX both reported
("全样本 1 次") was a **#755 artefact**. On the per-bar NAV, the engine sized one IC roll off a
NAV that differed from the deterministic pre-pass by enough to cross a lot boundary. With one
NAV per rebalance, the engine lands on the pre-pass every time.

### 3. Criteria, V0 → V1 → V2 (each pod's own pre-registered thresholds)

| pod | criterion | threshold | V0 (committed) | V1 (#745) | **V2 (#745 + #755)** | shift V2 − V0 | margin V0 → V2 | flips? |
|---|---|---|---|---|---|---|---|---|
| **podX** (confirmed) | E1 full gap | \|·\| ≤ 200 bps | −132.36 | −132.36 | **−135.54** | −3.18 | 67.6 → 64.5 | no |
| | E2 OOS gap | \|·\| ≤ 200 bps | −94.07 | −94.07 | **−93.97** | +0.10 | 105.9 → 106.0 | no |
| | E3 lots / IC lot skips | ≥ 1 lot, 0 skips | 2 / 0 | 2 / 0 | **2 / 0** | 0 | — | no |
| **podAD** (confirmed) | E1 full gap | \|·\| ≤ 200 bps | −24.31 | −24.49 | **−24.52** | −0.21 | 175.7 → 175.5 | no |
| | E2 OOS gap | \|·\| ≤ 200 bps | −21.21 | −21.37 | **−21.40** | −0.18 | 178.8 → 178.6 | no |
| | E3 OOS e2e Sharpe | ≥ 0.304 | 0.6570 | 0.6567 | **0.6566** | −0.0004 | 0.353 → 0.353 | no |
| | E4 denied / rejected / risk / lot | all 0 | 0 | 0 | **0** | 0 | — | no |
| | *PM breakeven (report only)* | *≥ 0.641* | *0.6570* | *0.6567* | ***0.6566*** | *−0.0004* | *0.0160 → 0.0156* | *no* |
| podW (FAIL) | W1 OOS gap | \|·\| ≤ 30 bps | −92.80 | −92.80 | **−92.76** | +0.05 | −62.8 → −62.8 | no (still fails) |
| | W2 OOS TE | ≤ 1.0% | 0.68% | 0.68% | **0.68%** | 0 | 0.32 pp | no |
| | W3 OOS mismatches | 0 | 0 | 0 | **0** | 0 | — | no |

No criterion flips. None is thin (the largest shift is podX E1's −3.2 bps against a 67.6 bps
margin). All three pods' own `judge()` return the same verdict on V2 (podX PASS, podAD PASS,
podW FAIL).

Reading:

* **podX / qs-2ytu.4 (confirmed, deployable IC + 510500 book): not at risk.** It never lost an
  order, because it trades at most 3 per bar. The #755 shift is −3.2 bps/yr on E1 (full sample)
  and +0.1 on E2 (OOS). The shift sits in the pre-OOS years, where the one mis-sized roll was.
  With that roll now sized like the pre-pass, the full-sample book is 3 bps/yr further from the
  pure-IC target. The in-engine CNY 5 floor (V1) moves E1 by 0.0005 bps. The pod still applies
  its post-hoc top-up as well, so on V1/V2 the floor is counted twice, which is negligible
  (CNY 5.31 over 11.3 years).
* **podAD / qs-2ytu.14 (confirmed, DM4 ETF book): not at risk.** E1–E4 move by ≤ 0.21 bps and
  0.0004 Sharpe. The PM's knife-edge reading (executed SR vs breakeven 0.641) goes from 0.0160
  to 0.0156. It is still a knife edge, but #745 and #755 did not create it and do not change it.
  The $1 IB floor charged in-engine (V1) costs 0.18 bps/yr of E1.
* **podW (FAIL W1)** and **podR futures-only (confirmed withdrawn on E2)**: both verdicts
  unchanged, with numbers within 0.05 bps.

### 4. Out of scope (outside `research/pods`; listed, not swept)

Three pre-fleet scripts call `book_e2e_check`. **None backs a confirmed verdict:**

* `research/zz1000_futures_hedge_e2e.py`: its stock-leg book_e2e "passes" (−165 bps/yr). It is
  the same zz1000 top-10% sleeve on which podS lost 26–30% of its orders, so that −165 very
  likely rests on denied orders. The count is **unknown**, because the result was not stored
  with skip reasons. Getting it means re-running the script on V0 and V2 on fornax and reading
  the `denied` rows in `book.skipped`. The family is REJECTed on research grounds
  (`research/rejected/zz1000_futures_hedge.md`), so the verdict cannot move. Do not cite the
  −165 as execution evidence.
* `research/xs_news_sentiment_e2e.py` (qs-b4b): 8/8 REJECT on research. The execution gate was
  never opened (`docs/ideas/xs-news-sentiment.md`).
* `research/crisis/crisis_book_e2e.py`: 25 names, so it cannot hit the throttle. The book is
  "not confirmed" by its own report.

### Trial charge

**0.** There was no `run_experiment` call and no ledger row. The re-run receipts declare
`podAJ_rerun.n_trials_new_this_pod: 0`.

### Proposed follow-ups (for the PM; this pod files no ticket)

1. **No re-judgement ticket is needed for any confirmed book.** podX and podAD now stand on V2
   numbers committed here.
2. Optional docs hygiene, 0 trials: mark the "book_e2e passes, −165 bps" line in
   `research/rejected/zz1000_futures_hedge.md` as a V0 (pre-#745, denied-orders) number.
3. Already filed: qs-2ytu.21 (podAA L1 on V2) is the only remaining judged verdict that rests on
   a pre-#755 engine.
