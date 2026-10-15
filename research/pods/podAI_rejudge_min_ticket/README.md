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
