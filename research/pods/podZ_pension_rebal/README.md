# pod Z — US pension/balanced-fund month-end rebalancing, drift-signed (qs-2ytu.5)

Ticket `qs-2ytu.5` (fleet epic `qs-2ytu`). Family **`pension_rebal`** (new; no rebalancing or
pension family exists in the ledger). Stack `alpha`.

> **This file is the pre-registration. It is committed before any real-data run of `eval.py`.**
> After the run only the "Run log" and "Results" sections are appended. Nothing above them
> changes: not the arm, not the window, not the gates, not the trial charge. The data-only
> validation (`validate_data.py` → `results_data_validation.json`) ran before this file was
> written. It builds no book and no signal.

## One line

Each month, read the month-to-date **equity-minus-bond total-return drift** at the close of the
7th-to-last session. If equities led, go **short equities / long bonds** (equal notional) over
the **last five sessions of the month**. If bonds led, do the reverse. Flat the rest of the
month.

## Mechanism: who pays, and why

Pensions, balanced funds and target-date funds hold **fixed equity/bond weights** and rebalance
on a calendar, in the **last week of the month** (Harvey–Mazzoleni–Melone 2025, NBER w33554:
"Calendar" rebalancers). After an equity-led month the fund is overweight equities, so it has
to **sell equities and buy bonds** into month end, and the size of that trade is known in
advance from public prices. The fund is price-insensitive: it trades to a weight, not to a
valuation. The liquidity provider who takes the other side earns a temporary price concession.
HMM report about −16/−17 bp on equities and +2/+4 bp on bonds per one-σ of their calendar
signal, over the next day, with the pressure reverting within about two weeks. This book is
that liquidity provider, positioned ahead of the flow. **The signal is the SIGN of the
relative drift, not the calendar.** A month-end dummy with no sign information is the null
this pod has to beat (check P5).

## Trial accounting (binding, from the PM's admission notes, ticks 2–4)

| item | value |
|---|---|
| family | `pension_rebal` (new) |
| admission k | **2**: trial 1 = this arm; trial 2 = FX 4pm-fix variant (pre-registered) |
| this pod runs | **trial 1 only**, charged as `n_trials = 2` (`use_ledger_trials=False`) |
| trial 2 (FX fix) | **NOT run.** No honest data path is built. It needs a month-to-date foreign-vs-US equity drift per currency plus the 15:55–16:05 London WM/R fix window from `raw/histdata` minute bars (≈2000+ ⇒ T_oos ≈ 13y). Its k slot stays charged. Running it later goes under this family at cumulative `n_trials = 2`, not 3. |
| admission bar | `breakeven_sharpe(2, 15y)` = **0.559**, floor **0.409** |
| actual scored OOS | panel 1988-01-04 → 2026-07-06 (9,698 sessions). The harness tiles 5 test folds over the **back half**, so OOS ≈ 2007-04 → 2026-07 ≈ **19.2y** ⇒ `breakeven_sharpe(2, 19.2y)` ≈ **0.494**. That is the binding DSR bar. T_oos ≥ 15y target **met**. |

The 2× cost rerun, the gross diagnostic, the calendar decomposition, the regime split and the
per-year table all **re-evaluate the same configuration**. None is a new trial. Changing the
window, the signal day, the leg ratio, sign→size, or the instrument after seeing results is a
new trial and gets charged.

## Pre-registered design (one configuration, no sweep)

### Data (fornax raw SOT, data layer only; validated in `results_data_validation.json`)

* **Equity leg `SPX_TR`**: `INDX/SP500TR` (S&P 500 total return, daily, 1988-01-04 →) via
  `quant.data.raw.raw_bars`. Nothing is spliced before 1988. vs `US/VFINX`: daily corr
  **0.997**, ann. return 11.49% vs 11.35% (the gap is the fund fee).
* **Bond leg `UST10_CMT`**: a 10-year constant-maturity Treasury **total return**, rebuilt from
  FRED `DGS10` (H.15 CMT yield, archived vendor-verbatim in `raw/fred/DGS10.csv`, sha256 in the
  manifest) by `quant.data.raw_carry.cmt_total_return`. Each day it buys the par bond at
  `y[t-1]`, reprices it at `y[t]`, and adds ACT/365.25 coupon accrual. vs `US/IEF` (2002+):
  daily corr **0.960**, weekly 0.984, β 0.85 (IEF's 7–10y duration is shorter). vs the same
  construction on EODHD `GBOND/US10Y`: daily 0.87, weekly 0.976. FRED is used because the
  EODHD print has 1987–1990 gaps and a 1998 count anomaly.
* **Calendar**: equity sessions. On the 80 equity sessions with no bond print (bond-market
  holidays) the bond level is carried and returns 0. Its accrual lands on the next print.
* Month positions (`k` = sessions left in the month, 0 = month end) come from the **XNYS
  exchange calendar** (`exchange_calendars`), which is known in advance. They are never taken
  from the data index, so the rule is truncation-invariant. Caveat: XNYS also lists unscheduled
  closures (9/11, Sandy, state funerals). Where one falls in the last 7 sessions it moves the
  window by one day.

### Signal (causal)

* `drift_m = [ln SPX_TR − ln UST10_CMT](close of k = 6) − [same](last close of month m−1)`.
* Weight rows `k = 5..1`: `w[SPX_TR] = −sign(drift_m)`, `w[UST10_CMT] = +sign(drift_m)`.
  Everything else is 0.
* The engine lags weights one bar. The book is therefore **entered at the close of k = 5**
  (one session after the drift is read) and **exited at the close of k = 0** (month end). It
  earns the returns of sessions k = 4..0, the last five sessions. Gross 2, net 0:
  self-financing. With both legs in total return, financing cancels exactly as in the futures
  implementation.

### Instrument and cost (full, not relaxed)

* Tradable over the whole window: S&P 500 futures (SP 1982→, ES 1997→) vs 10-year T-note
  futures (TY/ZN 1982→). SPY (1993) / IEF (2002) do not span 1988–2002.
* Cost: the **`us.stock` `central` profile = 2.8 bp one-way** (0.2 fee + 2.0 spread + 0.6
  impact), charged on every leg's |Δw| by the harness (`market="us.stock"`,
  `cost_scenario="central"`). That is ~4 notional-sides a month ≈ 48/yr. It is **conservative**
  for ES/ZN, whose all-in one-way cost is ≈0.5–1 bp. **2× cost = 5.6 bp.**
* `construct=None`: US has no price limits, lot 1 and allows shorting. The harness appends
  `us.stock`'s own `MarketStructure` enforcement after any caller construct. The CN
  `limit_aware_construct` has no venue limit panel to apply here.

### Pass criteria: all must hold for research PASS

| # | check | threshold |
|---|---|---|
| P1 | `run_experiment` verdict (incl. `deflated_sharpe` at `n_trials = 2` on the ≈19.2y OOS) | `PASS` |
| P2 | 5-fold OOS net Sharpe | ≥ **0.559** (admission breakeven at 15y) |
| P3 | worst OOS fold net Sharpe | ≥ **−0.5** |
| P4 | 2× cost (5.6 bp) OOS net Sharpe | ≥ **0.409** (admission floor) |
| P5 | **sign, not calendar** (full path, gross, per-month events): with `s = −sign(drift)`, `x` = window equity-minus-bond return, `mean(s·x) = mean(s)·mean(x) + cov(s,x)` | `cov(s,x) > 0` **and** `cov / mean(s·x) ≥ 0.5` |
| P6 | regime split, full-path net Sharpe (same fixed rule, report-only path) | 1988-01 → 2007-12 **> 0** **and** 2008-01 → end **> 0** |

Why P3 is −0.5 and not 0: each fold is ≈3.9y of ≈46 monthly events, so a fold Sharpe has a
standard error of ≈0.5. Even a true-0.6 strategy gets ≥1 negative fold out of 5 about half the
time. −0.5 is one SE below zero. It catches a fold that is genuinely broken without killing
on noise. (This is fixed before the run, not tuned.)

Why P5 exists: the classic turn-of-month effect (equities up around T−1…T+3) overlaps the
window. Equity-led months are the majority, so the book is net short the spread on average. A
book can then make or lose money through `mean(s)·mean(x)` with no sign information at all.
The admission note asks for the **unconditional month-end mean ≈ 0**. It is reported as
`unconditional_window_spread_mean_bp` with its t-stat. P5 is the binding version: at least
half of the P&L must come from the sign. The synthetic `negative_control_calendar_only` is a
pure calendar-dummy book that passes P1–P4 and P6. P5 must reject it, and it does
(`results_synthetic.json`).

Research PASS ≠ confirmed. Confirmed also needs the execution gate (`book_e2e` on ES/ZN
contracts), which is not part of this pod. A PASS would be written "research PASS — NOT
confirmed".

### Report-only (no verdict weight)

Gross OOS Sharpe; OOS calendar decomposition; per-regime calendar decomposition; equity-leg vs
bond-leg contribution (HMM: the equity leg should carry most of it); window spread by
drift-quintile (monotone ⇒ size could matter, which would be a *future, charged* trial);
per-year full-path Sharpe; corr to SPX TR; turnover; exposure share.

### Controls (`--synthetic`, committed `results_synthetic.json`)

* `positive_control`: a planted 20 bp/day spread move against the drift in the window ⇒ PASS.
* `negative_control_calendar_only`: no sign information, a pure calendar dummy ⇒ makes money
  gross, P5 FAILS ⇒ REJECT.
* `negative_control_noise`: no effect ⇒ REJECT.
* All three run the real `run_experiment` path (truncation gate etc.); `controls_ok = true`.

## Run

```bash
uv run python research/pods/podZ_pension_rebal/eval.py --synthetic          # offline controls
# data validation (fornax, data only)
PYTHONPATH=src ~/miniconda3/envs/zc/bin/python research/pods/podZ_pension_rebal/validate_data.py
FORNAX_DIR=workspace/zc/pods-run-podZ_pension_rebal scripts/pod_fleet.sh deploy
FORNAX_DIR=workspace/zc/pods-run-podZ_pension_rebal scripts/pod_fleet.sh run podZ_pension_rebal
FORNAX_DIR=workspace/zc/pods-run-podZ_pension_rebal scripts/pod_fleet.sh collect podZ_pension_rebal
```

## Run log (appended after pre-registration)

- **run 1 (2026-10-13, fornax @c164e501, tmux `pod_podZ_pension_rebal`, finished)**. This is
  the only run, and it came after the pre-registration commit c164e501. The run dir is
  `~/workspace/zc/pods-run-podZ_pension_rebal` and the log is
  `research/logs/pod_podZ_pension_rebal.log`. Panel: 9,698 sessions, 1988-01-04 → 2026-07-06.
  One scratch-ledger row,
  `research/pods/podZ_pension_rebal/ledger/podZ_eqbond_me5_sign_us_index.parquet` (family
  `pension_rebal`, `n_trials = n_trials_effective = 2`). The row's own `verdict` is the
  **harness** verdict, `PASS`. The pod verdict below is REJECT on P2. No parameter was touched
  after seeing the run, and there was no re-run.

## Results (run 1, `results_us_index.json`)

**Verdict: REJECT, on a knife edge.** The death cause is **P2**: OOS net Sharpe **0.5495**
against the pre-registered admission bar **0.559**, a miss of **0.0095**. Every other check
passes, and the research gate itself passes. `deflated_sharpe` is ok, P(real | k=2) =
**0.974** over the 19.2y OOS (breakeven there = 0.494). By the rule written above, a P2 miss is
a REJECT. It is reported as such and is not reinterpreted.

| # | check | value | pass |
|---|---|---|---|
| P1 | harness verdict (DSR @ k=2, OOS 2007-03-27 → 2026-07-06, 4,849 bars) | **PASS**, DSR p 0.974 | ✓ |
| P2 | OOS net Sharpe ≥ 0.559 | **0.5495** (5.9%/yr at 10.7% vol) | **✗ (−0.0095)** |
| P3 | worst fold ≥ −0.5 | **+0.376** (all 5 folds > 0) | ✓ |
| P4 | 2× cost (5.6 bp) ≥ 0.409 | **0.423** | ✓ |
| P5 | sign, not calendar: cov > 0 and cov share ≥ 0.5 | cov **+42.4 bp**/month, share **1.06** | ✓ |
| P6 | full-path net: 1988–2007 > 0 and 2008–end > 0 | **0.16 / 0.54** | ✓ |

Folds (OOS, net): 2007-03→2011-01 **0.38** · 2011-01→2014-12 **1.06** · 2014-12→2018-10
**0.40** · 2018-10→2022-08 **0.61** · 2022-08→2026-07 **0.45**. Gross OOS 0.68. OOS max DD
−24.8%. Corr to SPX TR +0.10, realized β +0.03, alpha Sharpe +0.46. Turnover 48 sides/yr.
Exposure 23.8% of sessions. Full path 1988→2026: net 0.36, gross 0.50.

**Unconditional month-end mean ≈ 0, as the admission required.** Over 461 months the window
(last 5 sessions) equity-minus-bond spread averages **+9.7 bp, t = 0.83**. Equities alone
average +39 bp in the window (the turn-of-month effect) and bonds +29 bp, so the spread nets
most of it out. Equity-led months are 62.5%, so the book is net short the spread on average
(mean s = −0.25). The calendar term therefore *costs* it −2.4 bp/month, and the sign term
earns +42.4 bp/month (gross t = 3.47). All of the P&L comes from the sign.

| decomposition (gross, bp/month) | full path | OOS 2007+ | pre-2008 | 2008+ |
|---|---|---|---|---|
| strategy mean (t) | 39.9 (3.47) | 60.2 (3.46) | 22.3 (1.52) | 59.0 (3.29) |
| calendar term `mean(s)·mean(x)` | −2.4 | −1.9 | −2.1 | −2.6 |
| sign term `cov(s,x)` | +42.4 | +62.1 | +24.4 | +61.6 |
| equity leg / bond leg | 33.5 / 6.4 | 44.6 / 15.7 | 24.6 / −2.4 | 43.1 / 15.8 |

The legs split as HMM report: the **equity leg carries ~80%** of the P&L.

**Where the edge sits: the bond-led tail (report-only).** Window spread by drift quintile, OOS:
q0 (the most bond-led months, i.e. equities fell hard month-to-date) **+184 bp**, q1–q4
−42 / −34 / −35 / −44 bp. The book is long the spread in q0 and short it in the equity-led
quintiles, so all five pay. The q0 payoff is about 4× the others, which makes the P&L
convex in |drift|. On the flow logic that is what a **size** signal would exploit: a big drift
means a big rebalance. It is also exactly what **one-month equity reversal** after a sell-off
would look like. This pod does not separate the two (see Next).

**Regimes.** Pre-2008 is weak: full-path net 0.16, gross sign term +24 bp, t 1.5. 2008+ is
clearly stronger: 0.54, +62 bp, t 3.3. That fits the growth of fixed-weight balanced and
target-date AUM, and the negative stock–bond correlation since 2000, which makes month-end
drifts larger. It also means the edge is concentrated in the scored half. Per-year full-path
net Sharpe is in `results_us_index.json`. It is negative in 17 of 39 years (2026 is a partial
year), including 9 of the 11 years 1989–1999.

**Death cause (one line):** pre-registered P2. OOS net Sharpe 0.5495 vs admission bar 0.559,
with harness PASS (DSR p 0.974 @ k=2, 19.2y OOS), worst fold +0.38, 2× cost 0.42, and the edge
being the drift sign, not the calendar.

### Not run / next (each a NEW, charged trial in `pension_rebal`)

* **FX 4pm-fix variant** (pre-registered trial 2, charge already counted at k=2). Not run: it
  needs a foreign-vs-US equity drift per currency plus a WM/R fix window from `raw/histdata`
  minute bars (~2000+).
* **Reversal control** (most informative): add the month-to-date **equity-only** return as a
  competing signal, or residualise the drift on it. If the bond leg of the drift adds nothing,
  the book is a month-end equity-reversal trade, not a rebalancing trade. HMM say their
  result survives a reversal control; this panel has not shown it.
* **Size instead of sign** (`w ∝ drift / σ`, capped): the quintile table suggests convexity.
  It is a new trial (k = 3).
* **Execution gate**: `book_e2e` on ES/ZN contracts, if the PM wants to re-adjudicate the P2
  knife edge (that call is the PM's, not this pod's).
