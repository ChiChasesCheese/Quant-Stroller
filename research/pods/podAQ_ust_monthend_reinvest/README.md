# pod AQ — UST month-end premium: reinvestment-flow dose (qs-2ytu.29)

Ticket `qs-2ytu.29` (fleet epic `qs-2ytu`), follow-up of podAO (`qs-2ytu.27`, #776). Family
**`ust_supply_calendar`** (continued; no new family). Stack `alpha`.

> **This file is the pre-registration. It is committed before any real-data run of `eval.py`.**
> After the run only the "Run log" and "Results" sections are appended. Nothing above them
> changes: not the dose, the test, the book, the cost, the gates or the trial charge.
> The dose definition was committed in `cashflow.py` (81c1a3d4) before the 0-trial data gate
> ran. The gate read no return.

## Why this pod exists

podAO's `month_end_extension` book (long the 10y CMT excess return over the last 3 sessions of
every month) makes money: OOS 2003-05 → 2026-10 net Sharpe 0.523, DSR p 0.977 at k = 2, 2× cost
0.37, folds −0.13 / 0.83 / 1.02 / 0.92 / 0.12, pre/post-2019 0.54 / 0.56, random-window placebo
p 0.001. It still failed its pre-registered mechanism dose: more new-issue duration joining the
month-end index did not mean a bigger premium (t −1.23, wrong sign). Under the ledger rule that
leaves it a **calendar dummy**, and calendar dummies are on the do-not-run list.

This pod tests **one** different, pre-registered mechanism on the **same book**. Nothing about
the book is re-tuned.

## Mechanism: who pays, and why

Treasury coupons and maturing principal are paid on fixed dates. Since the 1990s the 2y (and,
in most eras, the 5y; since 2009 the 7y) notes mature on the **last calendar day of the month**,
and every month-end-dated note pays its coupon on a month-end. That cash lands in holders'
accounts on the last session of the month. Index-benchmarked managers and money managers who
want to stay invested have to put it back into duration at once: they are price-insensitive
buyers, and the counterparty dealer is paid for supplying the bonds. If this is where the
month-end premium comes from, then **more cash landing in the window ⇒ a bigger premium**.

The schedule gives a sharp natural experiment. When the month's last calendar day is not a
session (a weekend or a holiday), Treasury pays on the **next** session, which is in the next
month. The month-end cash then lands *after* the window. About 30 % of months are like that
(data gate E), in every era. If reinvestment cash drives the premium, those months should earn
less.

## Data gate (0 trials, done; `results_data_gate.json`, verdict `SCHEDULE_OK`)

The gate reads the auction table and the bond-session calendar only. It reads **no return**.

| check | result | verdict |
|---|---|---|
| A. maturity clustering (issues dated 2009→) | 2y / 5y / 7y mature on a month-end **100 %**; 3y / 10y / 20y / 30y on the 15th **100 %** | ✓ (≥ 95 %) |
| A. schedule history | 1979–89: 2y and 4y month-end, 5y2m / 7y / 3y on the 15th. 1990–97: 5y moves to month-end (96 %). 1998–2008: 5y split (46 % month-end, the rest on the 15th cycle). 2009→: 2y / 5y / 7y month-end, 3y monthly on the 15th | matches Treasury's published cycle changes |
| B. first generated coupon vs vendor `first_int_payment_date` | **96.0 %** match (reopenings 99.8 %). The 94 misses are 1980s long first coupons, 181–366 days later than generated | ✓ (≥ 90 %); the misses are 15th-cycle bonds, so they never enter the window |
| C. per-CUSIP outstanding vs vendor `currently_outstanding` (347 reopenings, 2008→) | `total_accepted`: ratio **1.000** (100 % within 1 %). `offering_amt`: 0.893 | the gap is SOMA add-ons. The dose uses `offering_amt` (pre-committed: the Fed rolls its maturing holdings at auction, that cash never reaches the market) |
| D. maturing principal vs vendor `est_pub_held_mat_by_type_amt` (223 month-end issue dates, matched on the payment session) | median ratio **1.000**, IQR 0.94–1.15, corr 0.84 | ✓ the month-end principal is rebuilt right |
| E. dose series 1990-01 → 2026-09 (441 months) | median 0.82 % of outstanding; **29.7 % of months are 0** (month-end not a session). Era means 0.74 / 0.85 / 0.58 %. Window cash is ≈ 90 % principal, 10 % coupons. 2009→ split 2y 40 % / 5y 36 % / 7y 25 % | the dose is mostly "does the month's cash land on its last session" times an era level |

Reconstructed outstanding (public offering, nominal notes + bonds): $1.45tn (1990), $1.90tn
(2000), $2.78tn (2007), $11.56tn (2019), $19.13tn (2025). It sits below MSPD (end-2019 ≈ $12.2tn
from memory, incl. SOMA) as expected: no SOMA add-ons, and the pre-1979-10 bonds that were
still outstanding until 2009 are missing.

## Trial accounting (binding)

| item | value |
|---|---|
| family | `ust_supply_calendar` (continued) |
| inherited | k = 2 (podAO: `auction_dip`, `month_end_extension`) |
| this pod | **one** trial, `month_end_reinvest`, charged **n_trials = 3** (cumulative), `use_ledger_trials=False` (podL pattern) |
| admission bar | `breakeven_sharpe(3, 46.4y)` = **0.368**, floor **0.22** |
| scored OOS | the harness's 5 test folds over the panel's back half: 2003-05 → 2026-10, 23.2y. `breakeven_sharpe(3, 23.2y)` = **0.519**, the binding DSR bar inside P1 (podAO's OOS net was 0.523: knife-edge) |
| data gate | 0 trials (schedule only) |

The 2× cost rerun, the dose test, the placebo, the regime split and every report-only number
re-evaluate this one configuration, so none of them is a trial. Any other dose window, a
whole-month or net-of-new-issue dose, another instrument or another hold window would be a
**new, charged** trial (k = 4, …). The ticket rules that out: if this dose fails, the family's
month-end line is closed. **No third story.**

## Pre-registered design (one configuration, no sweep)

### The book (podAO `month_end_extension`, unchanged, imported from podAO's code)

* Instrument: `UST10`, the 10y CMT excess return (FRED `DGS10` → `cmt_total_return` − `DTB3`
  accrual), session calendar = DGS10 print dates, panel 1980-01-02 → 2026-10-08. All from
  `research/pods/podAO_ust_supply_calendar/supply.py`.
* Weight **+1 `UST10`** on rows `k = 3, 2, 1` (sessions still to come in the month), so the book
  enters at the close of `k = 3` and earns the returns of `k = 2, 1, 0`. Flat otherwise.
* `run_experiment(..., lookback=5, holding=3, n_folds=5, cost_scenario="central",
  market="us.stock", construct=None)`: podAO's call, only `n_trials = 3` and the `exp_id`
  differ. The research numbers (Sharpe, folds, 2× cost, regimes, placebo) are therefore
  podAO's by construction. This pod adds the **dose test**, and P1 / P2 / P4 against the k = 3
  bars.

### Cost (full, not relaxed)

`us.stock` `central` = **2.8 bp one-way** per leg on `|Δw|`; 2 sides a month = 5.6 bp. **2× cost
= 5.6 bp one-way.** Same as podAO.

### The dose (exact; `cashflow.py`)

* **Universe**: podAO's `nominal_coupon_auctions` (nominal fixed-coupon notes and bonds, every
  term, no TIPS, no FRN), one row per tranche (original issue or reopening), amount =
  `offering_amt`.
* **Schedule**: principal = amount on `maturity_date`. Coupons = `amount × int_rate / 200` on
  every date `maturity − 6j months` (month-end maturities keep the month-end convention) strictly
  after `issue_date`. A date that is not a bond session is paid on the next session.
* **Window cash** `C_M` = every coupon + principal whose payment session is one of month M's
  last 4 sessions (`k ≤ 3`: the entry session and the three held sessions). In practice this is
  the month-end cycle paid on `k = 0`. The 15th-of-month cycle never lands in the window.
* **Outstanding** `O_M` = par outstanding (same amount, issued on/before, maturing after) at
  the last session of month M − 1.
* **Dose** `D_M = C_M / O_M`. Every input is fixed at issue, years ahead: PIT by construction.

### The dose test (P5, binding)

* Sample: months **1990-01 → 2026-09** (441). 1990-01 is the first month in which every
  outstanding note ≤ 10y was issued inside the table (it starts 1979-10). The calendar's final,
  incomplete month is always dropped.
* `y_M` = the book's **gross** window return in month M (podAO's `month_window_returns`: the sum
  of the 10y excess returns of `k = 2, 1, 0`), in bp.
* OLS `y_M = a + b · z(D_M)`, `z` = dose standardised over the sample. Standard error
  **Newey–West, 12 lags** (Bartlett). The dose has era levels, so serial correlation in the
  residuals is plausible. NW is the conservative choice; HC0 is reported too.
* **Pass: `b > 0` and NW `t ≥ 1.65`** (one-sided 5 %).

### Pass criteria: all must hold for research PASS

| # | check | threshold |
|---|---|---|
| P1 | `run_experiment` verdict (incl. `deflated_sharpe` at `n_trials = 3` on the 23.2y OOS) | `PASS` |
| P2 | 5-fold OOS net Sharpe | ≥ **0.368** |
| P3 | worst OOS fold net Sharpe | ≥ **−0.5** |
| P4 | 2× cost (5.6 bp) OOS net Sharpe | ≥ **0.22** |
| P5 | dose test above | `b > 0`, NW `t ≥ 1.65` |
| P6 | same-count random-window placebo (podAO's: each month keeps one 3-session window placed uniformly inside the month; gross full-path Sharpe; 1,000 draws; seed 20261019) | p ≤ **0.05** |
| P7 | regime split, full-path net Sharpe, before / after **2019-08-01** (HS first WP) | both **> 0** |

A research PASS ⇒ "research PASS — NOT confirmed" until the execution gate passes.

### Execution gate (only if research PASS; 0 extra trials)

The same rule on the XNYS sessions of **IEF** (the single instrument of the book): long IEF on
the last 3 sessions of each month, 2002-08 → the end of the EODHD ETF data, adjusted (total
return) bars, cash yield 0 on both paths.
`quant.experiment.book_e2e.book_e2e_check(market="us.stock", fee_bps=2.8,
starting_balance=$500k)` with `BookNautilusEngine` (default leverage). Execution PASS needs:
E1 `|e2e CAGR − vector CAGR|` ≤ **200 bps/yr**; E2 e2e net Sharpe ≥ **0.22**; E3 0 denied /
rejected / risk-denied / lot-skipped orders. Only research PASS **and** execution PASS =
confirmed.

### Report-only (no verdict weight)

HC0 t; the same regression with **year fixed effects** (within-year variation only: mostly the
weekend roll); mean window return in zero-dose vs positive-dose months, overall and by era
(1990–97 / 1998–2008 / 2009→); dose terciles among positive months; the **whole-month** cash
dose (15th + month-end cycle, flagged: podAO already showed refunding months earn less, so this
variant is not blind); the UST10 return on the **first session of the next month** in rolled vs
non-rolled months (where the cash actually lands); the correlation of the dose with podAO's
`ext_ratio`; per-year Sharpe; correlation to the confirmed pension_rebal DM4 book.

### What I knew before writing this

All of podAO's published numbers (above, and its README: refunding months 12.0 bp vs 21.1 bp
other, extension terciles 24.5 / 14.3 / 15.3 bp). I have **not** looked at any return split by
this dose, by month-end weekday, or by era beyond podAO's fold table. The dose window (the last
`k ≤ 3` sessions) is the ticket's "paid in the window" read literally. It is not chosen to dodge
the refunding-month result, but it does exclude the 15th cycle, and the whole-month variant is
reported for that reason.

### Controls (`--synthetic`, committed `results_synthetic.json`, `controls_ok = true`)

podAO's synthetic world (business-day calendar, a regular 2y / 5y month-end and 10y / 30y
refunding auction schedule, noise returns) with a coupon rate added:

* `positive_control`: month-end 10y drift ∝ the dose. PASS.
* `negative_control_noise`: no effect. REJECT.
* `negative_control_calendar_only`: a constant month-end drift with **no** dose information.
  Makes money and beats the placebo, but **fails P5** ⇒ REJECT. This is the calendar-dummy case
  P5 exists to catch.

All controls run the real `run_experiment` path.

## Run

```bash
uv run python research/pods/podAQ_ust_monthend_reinvest/eval.py --synthetic         # offline controls
PYTHONPATH=src ~/miniconda3/envs/zc/bin/python research/pods/podAQ_ust_monthend_reinvest/data_gate.py
FORNAX_DIR=workspace/zc/pods-run-podAQ scripts/pod_fleet.sh deploy
FORNAX_DIR=workspace/zc/pods-run-podAQ scripts/pod_fleet.sh run podAQ_ust_monthend_reinvest
FORNAX_DIR=workspace/zc/pods-run-podAQ scripts/pod_fleet.sh collect podAQ_ust_monthend_reinvest
```

## Run log (appended after pre-registration)

- **Dose definition** committed in `cashflow.py` at 81c1a3d4, before the data gate ran.
- **Data gate** (fornax @d0333bfb, 0 trials, no return read → `results_data_gate.json`,
  `SCHEDULE_OK`). An earlier gate pass (@3ab0f13b) crashed in check D, and the first one
  (@e1442911) matched check D on the raw maturity date, so weekend month-ends showed as 0. Both
  were bugs in a report-only check, fixed before this file was written. Nothing in the dose
  changed.
- **Pre-registration** committed at c9a51c6f (this README + `eval.py` + `results_synthetic.json`,
  `controls_ok = true`).
- **Run 1** (fornax @1eb77df2 = pre-registration + a module-map regen, tmux
  `pod_podAQ_ust_monthend_reinvest`, run dir `~/workspace/zc/pods-run-podAQ`, log
  `research/logs/pod_podAQ_ust_monthend_reinvest.log`, < 1 min, finished). One scratch-ledger row
  in `research/pods/podAQ_ust_monthend_reinvest/ledger/`: `podAQ_month_end_reinvest_ust_cmt`,
  family `ust_supply_calendar`, `n_trials = n_trials_effective = 3`. Its own `verdict` is the
  **harness** verdict, `PASS`. The **pod** verdict is REJECT on P5. A backup of the ledger is at
  fornax `~/workspace/zc/pod_ledger_backups/podAQ_ust_monthend_reinvest_ledger_202610190200`.
  No parameter was touched after the run, and there was no re-run.

## Results (run 1, `results_ust_cmt.json`)

**Verdict: REJECT (mechanism).** The family is charged cumulative **k = 3**. The execution gate
was not run, because research did not pass.

| # | check | result | |
|---|---|---|---|
| P1 | harness at k = 3 (OOS 2003-05-28 → 2026-10-08, 23.2y, DSR breakeven 0.519) | PASS, DSR p **0.952** | ✓ |
| P2 | OOS net Sharpe ≥ 0.368 | **0.523** (1.5 %/yr at 2.9 % vol, max DD −8.5 %) | ✓ |
| P3 | worst fold ≥ −0.5 | −0.13 | ✓ |
| P4 | 2× cost ≥ 0.22 | 0.374 | ✓ |
| P5 | reinvestment dose: slope > 0 and NW(12) t ≥ 1.65 | slope **+2.7 bp per sd**, NW t **0.68** (HC0 0.70), 441 months | ✗ |
| P6 | random-window placebo p ≤ 0.05 | p 0.001 (gross SR 0.77 vs placebo p95 0.32) | ✓ |
| P7 | pre / post 2019-08 > 0 | 0.54 / 0.56 | ✓ |

OOS folds (net): −0.13 / 0.83 / 1.02 / 0.92 / 0.12. Gross OOS 0.85. Turnover 24 sides a year.
These are podAO's numbers to the third decimal, as they must be: same book, same call, only the
DSR is re-scored at k = 3 (0.977 → 0.952). Daily correlation to the pension_rebal DM4 book −0.03
(weekly +0.05).

### The dose does not explain the premium

* **Binding test:** a 1-sd higher dose goes with +2.7 bp more window return, against a mean of
  ≈ 20 bp. NW t 0.68. The sign is right this time, but it is noise.
* **The weekend natural experiment** (report-only). In the 131 months whose month-end cash is
  paid on the next month's first session, the window still earns **17.1 bp**, against 22.0 bp
  when the cash lands in the window (diff +4.9 bp, Welch t 0.58). By era the difference flips
  sign: 1990–97 **−19.2** bp (t −1.14), 1998–2008 +20.4 (t 1.18), 2009→ +6.1 (t 0.54).
* **Among months that do get the cash**, more cash goes with *less* return: dose terciles 25.6 /
  22.2 / 18.2 bp.
* **Where the cash actually lands** (report-only). When the month-end cash rolls into the next
  month, the 10y return on that next-month first session is **−12.0 bp**, against +2.3 bp
  otherwise (t −2.48). That is the opposite of reinvestment buying pressure on the day the cash
  arrives.
* Within-year (year fixed effects): t 0.53. Whole-month cash dose (15th + month-end cycle,
  podAO-contaminated): t 0.56. Correlation of the dose with podAO's `ext_ratio`: 0.30.

**Death cause:** pre-registered P5. The reinvestment-flow dose has NW t **0.68** (needs ≥ 1.65).
P1–P4, P6 and P7 all pass. As with podAO, this is a mechanism REJECT, not a money REJECT. The
last-3-sessions 10y premium is real and stable (placebo p 0.001, both regimes ≈ 0.55), but
neither index extension (podAO) nor month-end coupon / principal reinvestment (this pod)
explains its size. By the ticket's rule, **the family's month-end line is now closed.** It
stays a calendar effect, and the ledger does not admit calendar dummies.

### Next

Nothing more on the month-end line inside `ust_supply_calendar`: that was the pre-commitment.
What the two pods leave open lies outside this family, and each would need its own admission:

1. A **cross-asset** test of the same calendar: if month-end strength also shows up in IG
   credit or agency MBS of matched duration, it is a broad window-dressing / balance-sheet
   effect (dealer quarter- and month-end balance-sheet constraints), not a Treasury-specific
   flow. The dose would be measurable: GSIB / dealer balance-sheet window intensity, e.g.
   quarter-ends vs other month-ends (with the cash-flow schedule fixed by this pod as a control).
2. The `auction_dip` arm (podAO) in its cost-light, dealer-take-down form (podAO "Next" 2–3).
