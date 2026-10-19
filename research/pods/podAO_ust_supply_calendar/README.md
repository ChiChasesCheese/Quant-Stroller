# pod AO — US Treasury supply-calendar price pressure (qs-2ytu.27)

Ticket `qs-2ytu.27` (fleet epic `qs-2ytu`). Family **`ust_supply_calendar`** (new; no auction or
Treasury month-end family exists in the ledger). Stack `alpha`.

> **This file is the pre-registration. It is committed before any real-data run of `eval.py`.**
> After the run only the "Run log" and "Results" sections are appended. Nothing above them
> changes: not the arms, the windows, the instruments, the cost, the gates or the trial charge.
> The 0-trial data gate (`data_gate.py` → `results_data_gate.json`) ran first, as the ticket
> requires. It built no book and no signal path, and it read only the two papers' own in-sample
> windows (LYZ 1980–2008, HS 1990–2018). Its results are summarised below and did not move
> any window: both windows are the papers' headline `t`.

## Mechanism: who pays, and why

Dealers have limited balance sheet, and two flows they must absorb are price-insensitive and
announced in advance.

1. **Auction supply** (Lou–Yan–Zhang, RFS 2013). Primary dealers have to take down each
   scheduled 2y / 5y / 10y note auction. To make room, they and the end-investors who will buy
   from them cheapen the existing notes in the days before the auction. Once the supply has been
   distributed, the price recovers. LYZ (1980–2008, on-the-run CRSP notes) report a 5-day
   before/after return differential `dRC(5)` of **8.89 / 22.54 / 23.84 bp** (t 2.69 / 3.67 /
   1.78). The Treasury is the payer: LYZ put the hidden issuance cost at 9–18 bp of auction size.
2. **Month-end index extension** (Hartley–Schwarz 2019 WP). Benchmark Treasury indices rebalance
   on the last trading day of the month. They add the month's new issues, so index duration
   extends. Benchmarked holders, life insurers above all, buy duration into the close of the
   month. HS (1990–2018, GSW zero curve, excess over GC repo) find the whole term premium earned
   in the last few days: 10y over the last 3 days earns **0.25 %/month**, with SR ≈ 1. The payers
   are index-tracking duration buyers.

**Calendar dummies are on the ledger's do-not-run list.** Both arms trade on a calendar, so the
pod has to show that the money comes from the *mechanism*: a **dose-response** (bigger supply or
extension ⇒ bigger effect) and a **same-count random-day placebo** are binding pass criteria,
not report-only.

## Data gate (0 trials, done; `results_data_gate.json`)

| check | CMT (this pod) | paper | verdict |
|---|---|---|---|
| LYZ `dRC(5)` 2y / 5y / 10y, 1980-01 → 2008-06 (336 / 223 / 137 events vs LYZ 332 / 210 / 132) | **8.5 / 22.5 / 12.3 bp** (NW t 2.33 / 3.05 / 1.03) | 8.89 / 22.54 / 23.84 | **VISIBLE**: all > 0, pooled standardised NW t **3.18**. Ratio CMT/paper 0.95 / 1.00 / 0.51 |
| H.15 yield into / out of the auction, `Y(0)-Y(-5)` / `Y(+5)-Y(0)` | 2y +2.0 / −2.5, 5y +1.8 / −3.7, 10y −0.4 / −2.3 bp | 2y +2.53 / −2.32, 5y +2.67 / −2.73, 10y +1.57 / −2.00 | 2y/5y match. 10y: the post-auction fall shows, the pre-auction rise does not |
| HS last-t-days excess return, 1990–2018 (%/month) | 10y t=3 **0.211** (t 5.0); 5y 0.144; 2y 0.061 | 10y 0.25; 5y 0.15; 2y 0.06 | **VISIBLE** |

The CMT smoothing does **not** erase the LYZ dip at 2y / 5y. The 10y magnitude is halved and
noisy, because the CMT 10y is a fitted par point and the on-the-run 10y was auctioned only
quarterly, which leaves few events. Both effects are therefore measurable on this instrument,
and a REJECT below would be a signal verdict, not a data verdict.

**PIT facts that shape arm 1.** Fiscal Data's announcement date is the PIT anchor (ticket). The
announcement-to-auction lead is short. 2y: median 4 sessions in 1980–2008 and **3** since 2008;
5y: 5 / 4; 10y: 5 / 4. A fixed `t = 5` pre-auction short would therefore often be entered before
the auction was announced. The arm uses `L = min(5, lead)` on **both** sides (a symmetric window,
so the term premium nets out). Since 2008, `L < 5` for 100 % / 98 % / 74 % of 2y / 5y / 10y events.
That is an honest cost of PIT, accepted before the run.

## Trial accounting (binding)

| item | value |
|---|---|
| family | `ust_supply_calendar` (new) |
| admission k | **2**: trial 1 = `auction_dip`, trial 2 = `month_end_extension` |
| this pod runs | **both**, each charged `n_trials = 2` (`use_ledger_trials=False`) |
| admission bar | `breakeven_sharpe(2, 46y)` = **0.319**, floor **0.17** |
| scored OOS | panel 1980-01-02 → 2026-10-08 (11,694 sessions, 46.4y). The harness tiles 5 test folds over the back half, so OOS ≈ 2003 → 2026 ≈ **23y**, where `breakeven_sharpe(2, 23y)` ≈ **0.45** is the binding DSR bar inside P1 |
| data gate | 0 trials (event study in the papers' own windows; no book, no signal path) |

The 2× cost rerun, gross diagnostics, dose-response, placebo, regime split, per-year table,
month-end overlap and correlations all re-evaluate the same two configurations, so none of them
is a new trial. Any other window, tenor subset, sizing by auction size, a hedged (curve) version
of arm 1, or another instrument is a **new, charged** trial (k = 3, …), cumulative in this
family.

## Pre-registered design (two configurations, no sweep)

### Instruments (research)

* `UST2`, `UST5`, `UST10`: constant-maturity Treasury **excess** returns. FRED `DGS2` /
  `DGS5` / `DGS10` (H.15, archived vendor-verbatim in `raw/fred/`, sha256 in its manifest) are
  turned into a par-bond total return by `quant.data.raw_carry.cmt_total_return`. From that we
  subtract the 3-month bill accrual (`DTB3`, bond-equivalent, ACT/365.25 over the same gap). That
  is the return of a repo- or futures-financed position, so neither arm gets carry for free.
* Session calendar: the DGS10 print dates (H.15 business days). It is used as a closure that is
  known in advance, so event offsets and month positions never depend on the data index the
  harness hands the signal (truncation-invariant). A tenor with no print on a session books 0,
  and its accrual lands on its next print.
* Auction events: `raw/fiscaldata/auctions_query_notes_bonds.csv` (Fiscal Data
  `auctions_query`, 1979-10 →, sha256 in manifest), read by
  `quant.data.raw_carry.treasury_auctions`. Nominal fixed-coupon only (no TIPS, no FRN). The
  tenor comes from the **original** security term: 2-Year → `UST2`; 5-Year (incl. 5y2m) →
  `UST5`; 10-Year (incl. 9y10m / 9y11m reopenings) → `UST10`.

### Arm 1 `auction_dip` (LYZ Table III / V, headline `t = 5`)

* Day 0 is the auction session (the next session if the auction date is not one). The
  announcement session is the first session on or after the announcement date; announcements
  come out ≈ 11:00 ET, so that session's close already knows about the auction.
  `L = min(5, i0 − ia)`. Events with `L ≤ 0` are dropped.
* Per tenor sleeve: weight **−1** on rows `i0−L … i0−1`, which after the engine's 1-bar lag means
  short over the returns of `i0−L+1 … i0` (into the auction-day close). Weight **+1** on rows
  `i0 … i0+L−1`, i.e. long over `i0+1 … i0+L`. Overlapping events in a sleeve are summed and
  clipped to [−1, 1]. **Book = (UST2 + UST5 + UST10 sleeves) / 3**, equal notional per sleeve.
* The windows are symmetric, so the book is short and long duration for the same number of
  sessions per event, and the term premium nets out to first order.

### Arm 2 `month_end_extension` (HS Table 1 headline: 10y, last `t = 3` days)

* `k` = sessions still to come in the month on the bond calendar (0 = last session). Weight
  **+1 `UST10`** on rows `k = 3, 2, 1`, so the book enters at the close of `k = 3` and earns the
  returns of `k = 2, 1, 0`. Flat otherwise. Long-only, but in excess return, so it is financed.

### Cost (full, not relaxed)

* The **`us.stock` `central` profile = 2.8 bp one-way** per leg on `|Δw|` (harness
  `market="us.stock"`, `cost_scenario="central"`), the podZ / podAD basis for UST legs. Arm 1
  pays 4 sides per event per sleeve ≈ 11.2 bp of sleeve notional per event (LYZ's 2y gross
  `dRC(5)` is only 8.9 bp, so the 2y sleeve is expected to lose money net, and it is kept
  because the ticket's arm is 2/5/10). Arm 2 pays 2 sides a month = 5.6 bp. This is conservative
  against UST futures (≈0.5–1 bp) and close to SHY/IEI/IEF's real ≈1–2 bp spread. **2× cost =
  5.6 bp one-way.**
* `construct=None`. US rates have no price limit, lot 1 and are shortable. The harness appends
  `us.stock`'s own `MarketStructure`. There is no venue limit panel, so the CN
  `limit_aware_construct` has nothing to do here (podZ precedent).

### Pass criteria: per arm, all must hold for research PASS

| # | check | threshold |
|---|---|---|
| P1 | `run_experiment` verdict (incl. `deflated_sharpe` at `n_trials = 2` on the ≈23y OOS) | `PASS` |
| P2 | 5-fold OOS net Sharpe | ≥ **0.319** (admission breakeven, 46y) |
| P3 | worst OOS fold net Sharpe | ≥ **−0.5** (a 4.6y fold has SE ≈ 0.47) |
| P4 | 2× cost (5.6 bp) OOS net Sharpe | ≥ **0.17** (admission floor) |
| P5 | **dose-response** (full path, gross). Arm 1: per-event P&L (`post − pre`, PIT `L`) standardised within tenor, regressed on `log(offering / mean of the prior 6 same-tenor offerings)` demeaned within tenor (tenor fixed effects). Arm 2: per-month window return regressed on `log(ext / mean of prior 12 months' ext)`, where `ext` = Σ offering × par-duration(term at issue, 5 % flat) over nominal coupon issues that **settle** in the month (and so join that month-end index rebalance) **and were announced by the entry close** (k = 3) | slope **> 0** and HC0 **t ≥ 1.65** |
| P6 | **same-count random-day placebo** (gross full-path Sharpe, 1,000 draws, seed fixed). Arm 1: each event keeps its tenor and `L`, and its auction session is drawn uniformly over the calendar. Arm 2: each month keeps one 3-session window, placed uniformly inside the month | p ≤ **0.05** |
| P7 | regime split, full-path net Sharpe (same fixed rule): before / after publication. Arm 1 split **2013-08-01** (RFS 26(8)); arm 2 split **2019-08-01** (first WP version) | both **> 0** |

A research PASS on an arm ⇒ "research PASS — NOT confirmed" until the execution gate passes.

### Execution gate (only if an arm passes research; 0 extra trials)

The same fixed rule is re-run on the XNYS sessions of the ETF listings: `UST2→SHY`,
`UST5→IEI`, `UST10→IEF`. IEI starts 2007-01, so the window is 2007-02 → end of the EODHD ETF
data. Bars are adjusted (total return); cash yield is 0 on both paths. The run uses
`quant.experiment.book_e2e.book_e2e_check(market="us.stock", fee_bps=2.8,
starting_balance=$500k)` with `BookNautilusEngine` (default leverage). Execution PASS needs:
E1 `|e2e CAGR − vector CAGR|` ≤ **200 bps/yr**; E2 e2e net Sharpe ≥ **0.17**; E3 0
denied / rejected / risk-denied / lot-skipped orders. Only research PASS **and** execution PASS
= confirmed.

### Report-only (no verdict weight)

Gross OOS Sharpe; per-tenor event P&L, pre and post legs and NW t; P&L by size / extension
tercile; refunding vs other months; arm 1's **overlap with the month-end window**: the share of
event P&L from events whose post-window touches the last 3 sessions. Since ≈1990 the 2y / 5y
auctions are late in the month, so the two arms can share the same days, and arm 1 is reported
excluding them. Also reported: per-year Sharpe, turnover, exposure, the correlation between the
arms, and the correlation to the confirmed **pension_rebal DM4** book (podAC weights, research
net at 2.8 bp).

### Controls (`--synthetic`, committed `results_synthetic.json`, `controls_ok = true`)

* `positive_control`: planted LYZ dip ∝ auction size, and a month-end 10y drift ∝ extension².
  Both arms PASS.
* `negative_control_noise`: no effect. Both arms REJECT.
* `negative_control_calendar_only`: a constant month-end drift with **no** extension
  information. Arm 2 makes money (gross and net) and **beats the placebo**, but **fails P5
  dose-response** ⇒ REJECT. This is the calendar-dummy case the ledger forbids, and P5 is what
  catches it.

All controls run the real `run_experiment` path.

## Run

```bash
uv run python research/pods/podAO_ust_supply_calendar/eval.py --synthetic          # offline controls
# data (fornax, once): DGS2 / DGS5 / Fiscal Data auctions into the raw zone
~/miniconda3/envs/zc/bin/python scripts/carry_raw_archive.py
PYTHONPATH=src ~/miniconda3/envs/zc/bin/python research/pods/podAO_ust_supply_calendar/data_gate.py
FORNAX_DIR=workspace/zc/pods-run-podAO scripts/pod_fleet.sh deploy
FORNAX_DIR=workspace/zc/pods-run-podAO scripts/pod_fleet.sh run podAO_ust_supply_calendar
FORNAX_DIR=workspace/zc/pods-run-podAO scripts/pod_fleet.sh collect podAO_ust_supply_calendar
```

## Run log (appended after pre-registration)

- **Data gate** (fornax, 2026-10-19, @7c551b9f → `results_data_gate.json`): 0 trials, before
  this file was written. Raw archive written first (`scripts/carry_raw_archive.py`): `fred/DGS2.csv`
  sha256 `48529b32…`, `fred/DGS5.csv` `01d7360c…`, `fiscaldata/auctions_query_notes_bonds.csv`
  `2b0312ff…` (2,793 rows, 1979-10-31 → 2026-10-22).
- **Pre-registration** committed at 872ba48a (README + eval.py + `results_synthetic.json`,
  `controls_ok = true`). The only real run came after it.
- **Run 1** (fornax @c404dff5 = pre-registration + a module-map regen, tmux
  `pod_podAO_ust_supply_calendar`, run dir `~/workspace/zc/pods-run-podAO`, log
  `research/logs/pod_podAO_ust_supply_calendar.log`, ≈1 min, finished). Panel 1980-01-02 →
  2026-10-08, 11,694 sessions. Two scratch-ledger rows in
  `research/pods/podAO_ust_supply_calendar/ledger/`, both family `ust_supply_calendar` and
  `n_trials = n_trials_effective = 2`: `podAO_auction_dip_ust_cmt` (harness REJECT) and
  `podAO_month_end_extension_ust_cmt`. The second row's own `verdict` is the **harness** verdict,
  `PASS`, while the **pod** verdict is REJECT on P5. No parameter was touched after seeing the run,
  and there was no re-run.

## Results (run 1, `results_ust_cmt.json`)

**Verdict: both arms REJECT. The family is charged k = 2. The execution gate was not run because
no arm reached research PASS.**

| # | check | `auction_dip` | `month_end_extension` |
|---|---|---|---|
| P1 | harness (DSR @ k=2, OOS 2003-05-28 → 2026-10-08, 23.2y, breakeven 0.449) | ✗ REJECT, DSR p 0.43 | ✓ PASS, DSR p **0.977** |
| P2 | OOS net Sharpe ≥ 0.319 | ✗ **0.072** | ✓ **0.523** (1.5 %/yr at 2.9 % vol) |
| P3 | worst fold ≥ −0.5 | ✗ −0.80 | ✓ −0.13 |
| P4 | 2× cost ≥ 0.17 | ✗ −0.63 | ✓ 0.374 |
| P5 | dose-response slope > 0, t ≥ 1.65 | ✗ t **+0.27** | ✗ t **−1.23** (wrong sign) |
| P6 | random-day placebo p ≤ 0.05 | ✓ p 0.001 (gross SR 0.69 vs placebo p95 0.26) | ✓ p 0.001 (gross SR 0.77 vs p95 0.32) |
| P7 | regime split > 0 / > 0 | ✗ pre-2013 0.25 / 2013+ **−0.39** | ✓ pre-2019 0.54 / 2019+ 0.56 |

OOS folds (net): auction_dip 0.03 / 0.81 / −0.01 / 0.30 / **−0.80**; month_end_extension
**−0.13** / 0.83 / 1.02 / 0.92 / 0.12. Gross OOS: 0.77 / 0.85.

### Arm 1 `auction_dip`: the price pressure exists, but costs eat it and size does not explain it

* **The effect is real gross.** Over the full path the gross Sharpe is 0.69, and the placebo with
  the same event count and random dates gives 0.00 ± (p95 0.26), p = 0.001. Per event (PIT `L`,
  gross): 2y **+4.4 bp** (t 1.9), 5y **+17.2 bp** (t 3.7), 10y **+16.0 bp** (t 2.2).
* **Almost all of it is the post-auction recovery, not the pre-auction dip.** The pre leg (the
  short) earns only 0.3 / 2.4 / 5.2 bp, against 4.1 / 14.7 / 10.7 bp for the post leg. Under PIT
  the short can start only at the announcement, a median 3–4 sessions out, so most of the dip
  has already happened by then (the data gate's fixed −5 window saw more of it).
* **Cost kills it.** Four sides per event at 2.8 bp is 11.2 bp of sleeve notional, more than the
  2y sleeve's entire gross and most of the 5y / 10y gross: OOS goes from 0.77 gross to **0.07**
  net, and 2× cost gives −0.63. Turnover is 46 sides a year.
* **No dose-response.** Event P&L does not rise with auction size relative to recent same-tenor
  auctions: pooled t +0.27; per tenor 2y +0.80, 5y +0.03, 10y +0.18. LYZ's own size coefficient
  was only marginal (t 1.71 with year fixed effects).
* **Decay after publication.** Net Sharpe 0.25 before 2013-08 and **−0.39** after. The last fold
  (2022–26) is −0.80.
* **Month-end overlap** (report-only): 61 % of events have a post window that touches the last 3
  sessions of the month, and they carry 50 % of the gross P&L. The other events still earn
  +15.9 bp (t 2.9), so the auction effect is not only month-end.

**Death cause (arm 1):** transaction cost against a small gross edge (gross OOS 0.77 → net 0.07,
below the DSR breakeven 0.45), together with no auction-size dose-response and a negative
post-publication regime.

### Arm 2 `month_end_extension`: the month-end premium is real; the index-extension mechanism is not supported

* By every money test this is a good book. Harness PASS at k = 2 (DSR p 0.977). OOS net **0.523**,
  4 of 5 folds > 0.1, 2× cost 0.37, both regimes ≈ 0.55, 2019+ (post-HS) net **0.56**. The last 3
  sessions are special: placebo p = 0.001, gross 0.77 against random 3-day windows' p95 of 0.32.
  It is uncorrelated with the confirmed pension_rebal DM4 book (daily −0.03, weekly +0.05).
* **But the dose goes the wrong way.** Months with more new-issue duration settling into the
  month-end index rebalance earn **less**, not more. Slope −5.5 bp per log-unit, t **−1.23**.
  Window return by extension tercile: low **24.5** / mid 14.3 / high 15.3 bp. Refunding months
  (Feb/May/Aug/Nov, when the new 10y/30y enter) earn **12.0 bp** against **21.1 bp** in the other
  months. Every issue counted was announced before the entry close (0 % unannounced).
* So the pre-registered P5 fails. The book earns a month-end premium, but the evidence does not
  tie it to index duration extension. By the ledger's rule that makes it a **calendar dummy**
  until a mechanism-dose is shown, and calendar dummies are on the do-not-run list. Read
  honestly, the HS effect replicates (data gate: 0.21 %/month on the last 3 days, 1990–2018) and
  survives out of sample, but its *cause* is something other than the extension size this pod
  could measure.

**Death cause (arm 2):** pre-registered P5. Dose-response t −1.23 (needs ≥ +1.65), with
P1–P4, P6 and P7 all passing. This is a mechanism REJECT, not a money REJECT.

### Correlations (full-path net, report-only)

auction_dip vs month_end_extension: daily +0.11. vs pension_rebal DM4 (1996-03 → 2026-07):
auction_dip +0.01 daily / +0.04 weekly; month_end_extension −0.03 / +0.05.

### Next (each a NEW, charged trial in `ust_supply_calendar`, cumulative k = 3, …)

1. **Month-end with a different, pre-registered mechanism-dose** (most informative). The money is
   there; what is missing is the dose. Candidates: (a) month-end **coupon and principal
   reinvestment** (mid-month and month-end coupon dates, and maturing notes' cash returned to
   holders who reinvest by month end), measurable from the same auction table; (b) **index
   aging** (duration lost by the index over the month, including bonds rolling below 1y). The
   new-issue measure tested here ignores both. A dose that passes would turn arm 2 into a
   mechanism book. If none does, it stays a calendar effect, which the ledger does not admit.
2. **Auction arm, cost-light form**: post-auction long only (`i0+1 … i0+L`) on 5y / 10y, which
   carries ~85 % of the gross at half the sides. It must carry its own term-premium control,
   because it is long duration. Without a size dose, P5 would still fail, so this only makes
   sense alongside (3).
3. **Auction dose measured as dealer take-down** (`primary_dealer_accepted / total_accepted`,
   2008-06+ in the same file, ≈18y) rather than size, which is closer to the LYZ "dealers absorb supply"
   mechanism.
