# pod AP — US dividend-month premium on PIT S&P 500 payers (qs-2ytu.28)

Ticket `qs-2ytu.28` (fleet epic `qs-2ytu`). Family **`dividend_month_premium`** (new; absent from
the ledger). Stack `alpha`. Market `us.stock`.

> **This file is the pre-registration. It is committed before any real-data run of `eval.py`.**
> After the run only the "Run log" and "Results" sections are appended. Nothing above them
> changes: not the arm, not the window, not the gates, not the trial charge. The data gate
> (`data_gate.py` → `results_data_gate.json`) ran first. It builds no book and computes no
> strategy return.

## One line

At each month-end, among PIT S&P 500 members that paid a regular dividend in the last 12 months,
go **long the names that went ex-dividend in the same calendar month one year ago** (their
*predicted* dividend month is next month) and **short the other payers**, equal-weight,
dollar-neutral, held for the month.

## Mechanism: who pays, and why

Hartzmark & Solomon (2013, JFE 109(3), "The dividend month premium"). Dividend-seeking investors
(income funds that must distribute income, retail holders who treat a dividend as "free money"
rather than a transfer out of the share price) buy predictable payers **ahead of the ex-date,
regardless of price**. That demand is concentrated in the month a dividend is expected, and the
expectation is public a year ahead because firms keep their payment calendar. The cum-dividend
price is pushed up; the liquidity provider who sells to them into the dividend month, and buys
back elsewhere, earns the premium. HS (CRSP 1927–2009): predicted-dividend-month stocks earn
**+37 bp/month** over payers outside their dividend month (+53 bp over all stocks), larger for
bigger dividends, and the premium does not come from the dividend itself (it is in total return
on the long side and the short side alike). Replications are mixed: Nordics / FR / DE / SG yes,
Japan no, and taxes matter.

## Trial accounting (binding)

| item | value |
|---|---|
| family | `dividend_month_premium` (new) |
| arms | **1** (`pred12_ls_ew`): 12-month-lag predicted month, EW, dollar-neutral |
| charged | **`n_trials = 1`** (`use_ledger_trials=False`, explicit) |
| not run | the 3-month-lag variant (predicted from the ex-date 3 months earlier). It is NOT pre-registered here, so it is not charged; running it later is trial **2** in this family |
| admission bar | `breakeven_sharpe(1, 25y)` = **0.43**, floor **0.28** |
| actual scored OOS | panel 2000-01-03 → 2026-07-24, first book month 2001-01. The harness tiles 5 test folds over the **back half**, so OOS ≈ 2013-07 → 2026-07 ≈ **13y**, entirely **post-publication**. `breakeven_sharpe(1, 13y)` ≈ **0.60**; that is the binding DSR bar inside P1 |

The 2× cost rerun, gross diagnostics, regime split, dose-response, beta / factor-share and
long-only tilt all **re-evaluate the same configuration**. None is a new trial. Changing the lag,
the universe, the weighting, the special-dividend filter, the window or the leg definitions
after seeing results is a new trial and gets charged.

## Data gate (0 trials; `results_data_gate.json`, run on fornax 2026-10-19)

Universe `SP500Universe` (PIT, 1,200 tickers 1996→2026). Archive `raw/eodhd/div/US` read via
`quant.data.raw.raw_dividends` (a file exists only for names with ≥1 distribution; none are
empty).

* **Coverage of PIT member-months (1996-01 → 2026-06, 182,403):** priced (EOD bar within 5 days
  of month-end) **87.7%**; with a dividend record **86.7%**; 12-month payers among priced
  **77.1%**. Priced share by year: 47% (1996), 72% (1998), **77% (2000)**, 85% (2005), 91%
  (2010), 99%+ (2019→). Missing prices are the EODHD delisted-history hole, which every
  `ohlcv_panels("us.stock")` study shares; it removes names from **both** legs alike and is not
  conditioned on the dividend calendar.
* **Delisted / exited names (697 former members, 73,002 member-months):** priced 72.1%, dividend
  record 76.7%, payers among priced 63.7% (vs current members 98.1% / 93.4% / 83.7%).
* **`adjusted_close` is total return:** on 60,612 recorded ex-dates (split ±3 sessions excluded)
  the vendor `adjusted_close/close` scale steps by `1 − D/C₍t−1₎` (D as declared, C raw close)
  within 10% in **95.1%** of cases, median relative error **0.0** (p5/p95 −0.6% / +0.3%).
* **Reverse check (is a payer's history missing?):** of 35,163 dividend-sized (0.2%–20%)
  unexplained scale steps on member days, **3.3%** have no dividend record within ±3 days, and
  ~90% of those sit in five names (WFT, RRD, SXCL, CBE, FE — noisy scales / ticker re-use).
  Elsewhere the archive is effectively complete.
* **`period` census on members:** Quarterly 55,400 · None 2,551 (mostly 1990s regular
  quarterlies) · Monthly 1,479 · **Other 1,179** · Semi-annual 591 · Annual 396 · Weekly 60 ·
  **Special 1**. Fixed filter: drop `Other` and `Special` as non-recurring; keep everything else.
* **Cross-section sizes** (target months 1997→): median 454 priced members, 355 payers, 109
  predicted-month names; 2000: ~275 payers / ~83 predicted.
* **PIT:** the ex-date (`date`) is the observation stamp. The predicted flag for month M uses
  only ex-dates in month M−12, the payer flag only M−12..M−1; both are fixed on the last session
  of M−1. No forward ex-date, no declaration date, no pay date is read.

## Pre-registered design (one configuration, no sweep)

* **Window:** `ohlcv_panels("us.stock", 2000-01-03, 2026-07-25)` (EODHD raw ends 2026-07-25):
  adjusted (total-return) closes, PIT S&P 500 mask, `repair_adjustment_artifacts` + `clean_panel`
  + `audit_panels`. The admission window. Dividend events are counted inside the panel only
  (`in_window`), so the first month with a 12-month payer history is **2001-01**.
  * **Amendment A1 (2026-10-19, before any signal or return was computed; 0 trials):** run 0
    (@1329558a) died inside `ohlcv_panels` — the canonical panel FAILs its own unwaivable
    `panel_field_basis_consistency` check (*"5 of 953 columns disagree on open/close adjustment
    basis"*). The pod now loads through the dispatcher's own us.stock builder
    `us_ohlcv_panels(..., audit=False)` (the dispatcher `ohlcv_panels` does not forward
    `audit=`, so run 1 died the same way), drops exactly the columns that check names
    (an outcome-blind data-quality exclusion; the list is written to
    `diagnostics.dropped_open_close_basis_inconsistent`), and then runs the **full**
    `audit_panels(...).raise_if_failed()` on the remaining panel. Nothing else changed.
* **Events:** regular ex-dividend events = `raw_dividends(code)` minus `period ∈ {Other,
  Special}`, stamped on the first XNYS session ≥ ex-date. Not membership-masked (a dividend paid
  before a name joined the index is public information).
* **Signal / book** (`divmonth.book_weights`), decided on the **last XNYS session of month M−1**
  (from the exchange calendar, not the data index — truncation-invariant):
  * eligible = PIT member priced that day **and** payer (≥1 regular ex-date in M−12..M−1);
  * **long** eligible names with a regular ex-date in **M−12** (predicted ex-month = M),
    **+0.5 gross, equal weight**;
  * **short** the other eligible names, **−0.5 gross, equal weight**;
  * stand down (flat) if either leg has < 10 names;
  * held through month M with fixed weights; a name that stops printing (index exit / delisting)
    goes to cash, not re-normalised. The engine's one-bar lag means the book earns sessions
    1..last of month M.
* **Cost:** full `us.stock` `central` profile (2.8 bp one-way) on every |Δw|; **2× = 5.6 bp**.
  `market="us.stock"`, `construct=limit_aware_construct("us.stock")` (us.stock: no price limit,
  shortable, lot 1 — the construct reduces to `MarketStructure.enforce`).
* `lookback = 260` (12 months of ex-dates), `holding = 21`, `n_folds = 5`, `periods_per_year = 252`.

### Pass criteria: all must hold for research PASS

| # | check | threshold |
|---|---|---|
| P1 | `run_experiment` verdict (incl. `deflated_sharpe` at `n_trials = 1` on the ≈13y OOS) | `PASS` |
| P2 | 5-fold OOS net Sharpe | ≥ **0.43** (admission breakeven, 25y) |
| P3 | worst OOS fold net Sharpe | ≥ **−0.5** (a 2.6y fold has SE ≈ 0.6) |
| P4 | 2× cost (5.6 bp) OOS net Sharpe | ≥ **0.28** (admission floor) |
| P5 | regime split, full-path net Sharpe (same fixed rule, report-only path) | 2001-01 → 2012-12 **> 0** **and** 2013-01 → end **> 0** (HS published 2013) |
| P6 | **dose-response** (full sample, gross, per-month): predicted-minus-non-predicted spread in the **top** trailing-12m-yield tercile of payers **>** the spread in the **bottom** tercile | `high − low > 0` |

Trailing yield = sum over regular ex-dates in M−12..M−1 of `D / C₍ex−1₎` (as-declared dividend
over the raw close before the ex-date; same window as the payer flag). Report-only, never in the
book.

Research PASS ≠ confirmed. Confirmed also needs the execution gate
(`quant.experiment.book_e2e.book_e2e_check`, $0.5M, USD), 0 extra trials.

### Report-only (no verdict weight)

Gross OOS Sharpe; per-month gross spread and t-stat (full / pre-2013 / 2013+ / OOS window),
comparable to HS's +37 bp; dose-response on the OOS window; realized beta, correlation and R²
("factor share") vs the EW PIT member basket, and alpha Sharpe after beta; turnover; per-year
full-path Sharpe; **long-only tilt** (long leg alone, re-normalised to 100% long, net of cost,
and its excess over the EW member basket) — reported, **not charged**, never through
`run_experiment`.

### Controls (`--synthetic`, committed `results_synthetic.json`)

300 synthetic names on XNYS 2000–2026, 80% quarterly payers on three staggered cycles.
* `positive_control`: +40 bp/month × (yield / median yield) planted in each payer's ex-month ⇒
  PASS (incl. P6).
* `negative_control_noise`: no effect ⇒ REJECT.
Both run the real `run_experiment` path (truncation gate etc.); `controls_ok = true`.

## Run

```bash
uv run python research/pods/podAP_dividend_month/eval.py --synthetic            # offline controls
# data gate (fornax, data only)
PYTHONPATH=src ~/miniconda3/envs/zc/bin/python research/pods/podAP_dividend_month/data_gate.py
FORNAX_DIR=workspace/zc/pods-run-podAP scripts/pod_fleet.sh deploy
FORNAX_DIR=workspace/zc/pods-run-podAP scripts/pod_fleet.sh run podAP_dividend_month
FORNAX_DIR=workspace/zc/pods-run-podAP scripts/pod_fleet.sh collect podAP_dividend_month
```

## Run log (appended after pre-registration)

All runs on fornax, run dir `~/workspace/zc/pods-run-podAP`, tmux `pod_podAP_dividend_month`,
log `research/logs/pod_podAP_dividend_month.log`. Pre-registration commit **1329558a**.

- **run 0 (@1329558a)** and **run 1 (@81408f14)**: died while loading the panel
  (`panel_field_basis_consistency` FAIL; run 1 because the dispatcher ignores `audit=`). No
  signal, no return, no ledger row. Amendment A1.
- **run 2 (@f9ec2968)**: the scored run. Panel 6,665 × 948 (2000-01-03 → 2026-07-02; dropped
  for open/close basis: COHR, OWENQ, SGID, SNDK, VRT), 751 names with a regular dividend,
  51,028 regular ex-events. One scratch-ledger row
  `ledger/podAP_pred12_ls_ew_us_sp500.parquet` (family `dividend_month_premium`,
  `n_trials = n_trials_effective = 1`, harness verdict REJECT).
- The scratch ledger was then wiped by a redeploy (`pod_fleet.sh deploy` recreates the
  worktree, gitignored files included) before the PM could promote it. **run 3 (@3f4bd82b,
  identical `eval.py`/`divmonth.py`)** re-executed the same deterministic config only to restore
  that row: `results_us_sp500.json` is byte-identical in content to run 2's. Same `exp_id`, same
  config ⇒ **not a new trial**; k stays 1. Backup of the row + JSON:
  `~/workspace/zc/pods-ledger-backup/podAP/`.
- **post-hoc (`posthoc.py` → `results_posthoc.json`, 0 trials, report-only)**: see "monthly
  table" below. It changes no book and no verdict.

## Results (run 2, `results_us_sp500.json`)

**Verdict: REJECT.** Death cause: **no dividend-month premium in the scored (post-publication)
window.** OOS net Sharpe **−0.25** (gross +0.12) against a DSR breakeven of 0.60 at k = 1 over
13.2y (DSR p **0.08**). Five of six pre-registered checks fail.

| # | check | value | pass |
|---|---|---|---|
| P1 | harness verdict (DSR @ k=1, OOS 2013-04-04 → 2026-07-02, 13.2y) | **REJECT** on `deflated_sharpe`, p 0.077 | ✗ |
| P2 | OOS net Sharpe ≥ 0.43 | **−0.25** (−0.35%/yr at 1.4% vol) | ✗ |
| P3 | worst fold ≥ −0.5 | **−0.89** | ✗ |
| P4 | 2× cost (5.6 bp) ≥ 0.28 | **−0.61** | ✗ |
| P5 | full-path net: 2001–2012 > 0 and 2013– > 0 | **+0.10 / −0.26** | ✗ |
| P6 | dose: high-yield spread > low-yield spread | +453 bp (run-2 table; artifact-driven) · **+37.6 bp, t 2.97** (engine-consistent, post-hoc) | ✓ |

Folds (OOS, net): 2013-04→2015-11 **−0.56** · 2015-11→2018-07 **−0.66** · 2018-07→2021-03
**+0.37** · 2021-03→2023-11 **+0.31** · 2023-11→2026-07 **−0.89**. Max DD −5.6%. Turnover 18.5
one-way sides/yr (≈ 0.52%/yr at 2.8 bp). Full path 2001→2026: net −0.05, gross +0.23
(+0.41%/yr). Realized β vs the EW PIT member basket **−0.004**, R² **0.003**, alpha Sharpe −0.21:
the book is market-neutral as designed, there is just no alpha in it. All harness gates other
than DSR are ok (truncation invariance, data quality, trade mode, realized beta, financing).

**Monthly table (gross; engine-consistent, `results_posthoc.json`).** Run 2's
`monthly_spread_gross_*` and `dose_response_*` fields priced a month as month-end ÷ prior
month-end. That ratio jumps over cells `clean_panel` NaN'd, and 101 of 109,397 name-months
differ from the engine's compounded daily return by > 1%; two are vendor artifacts of
+45,328% (RRD 2001-12) and +30,287% (FBF 2002-12), both in the short leg's low-yield tercile.
The daily engine never books them (NaN return → 0), so the Sharpe/fold/cost numbers above are
unaffected. The run-2 monthly fields (−133 bp full, −285 bp pre-2013) are therefore wrong and
superseded by:

| predicted − non-predicted payers, bp/month (t) | full 2001– | pre-2013 | 2013– | OOS window |
|---|---|---|---|---|
| spread (HS: +37) | **+6.5 (1.29)** | +10.1 (1.19) | +3.2 (0.56) | +3.6 (0.62) |
| long-only tilt vs all payers | +3.7 (1.07) | +6.2 (1.06) | +1.6 (0.39) | +1.8 (0.44) |

| dose-response, spread by trailing-yield tercile | low (≈0.8%) | mid (≈2.0%) | high (≈3.7%) | high − low |
|---|---|---|---|---|
| full 2001– | −14.3 (−1.52) | +5.4 (0.67) | **+23.3 (2.67)** | **+37.6 (2.97)** |
| OOS 2013-04– | −5.6 (−0.51) | +12.9 (1.40) | +1.3 (0.13) | +6.9 (0.47) |

So the HS shape is present before publication: a positive spread that scales with dividend size,
significant in the high-yield tercile. Its size is a quarter to a sixth of HS's 1927–2009
number even then, and after 2013 it is gone (high-yield tercile +1.3 bp). P6 passes on both
tables, so the correction does not change any criterion.

**Long-only tilt (report-only, not charged):** the long leg alone, re-normalised to 100% long,
OOS net Sharpe 0.76; excess over the EW member basket Sharpe **−0.12** (−0.33%/yr). It is
payer beta, not a dividend-month edge.

**Execution gate:** not run (research REJECT; `book_e2e_check` only applies to a research PASS).

**Death cause (one line):** pre-registered P1–P5. OOS (2013-04 → 2026-07, entirely
post-publication) net Sharpe −0.25, DSR p 0.08 @ k=1, worst fold −0.89, 2× cost −0.61; the
OOS gross spread is +3.6 bp/month (t 0.6) vs HS's +37; the ±0.5 book earns half of it (~+1.8
bp/month gross) against ~4.3 bp/month of turnover cost.

### Next (each a NEW, charged trial in `dividend_month_premium`)

* **High-yield-only arm** (k = 2): restrict both legs to the top trailing-yield tercile, the only
  cell with a t > 2 effect (+23 bp/month full sample). Prior is weak: that cell is +1.3 bp in the
  OOS window, so the effect looks published-away rather than diluted.
* **Broader / smaller universe** (k = 2 or 3): HS's effect is on all CRSP payers; S&P 500 names
  are the most arbitraged. A small/mid-cap payer universe (`BroadUSUniverse`) might keep more of
  the premium, but costs and the delisted-history hole are both worse there.
* Not recommended: the 3-month-lag variant. Same mechanism and the same post-2013 decay.

### Data-layer findings for the PM (not this pod's scope)

* `ohlcv_panels("us.stock", 2000-01-03, 2026-07-25)` FAILs its own unwaivable
  `panel_field_basis_consistency` check (COHR, OWENQ, SGID, SNDK, VRT). Every full-window
  us.stock caller dies at load.
* The dispatcher `ohlcv_panels(..., audit=...)` does not forward `audit=` to `us_ohlcv_panels`
  (nor to `cn_ohlcv_panels`); only the basket path honours it.
* `pod_fleet.sh deploy` recreates the run worktree, wiping the gitignored pod scratch ledger.
  Promoting rows before any redeploy, or keeping the scratch ledger outside the worktree,
  would avoid the run-3 re-execution.
