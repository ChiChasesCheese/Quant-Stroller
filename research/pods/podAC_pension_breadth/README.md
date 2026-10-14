# pod AC — pension rebalancing BREADTH: drift-signed month-end equity/bond, pooled over US/UK/CA/DE (qs-2ytu.14)

Ticket `qs-2ytu.14` (fleet epic `qs-2ytu`). Family **`pension_rebal`** (continuing podZ #743).
Stack `alpha`. Parent: podZ `research/pods/podZ_pension_rebal/` (US only, REJECT on a knife
edge: OOS net 0.5495 against a 0.559 bar).

> **This file is the pre-registration. It is committed before any real-data run of `eval.py`.**
> After the run only the "Run log" and "Results" sections are appended. Nothing above them
> changes: not the markets, not the window, not the gates, not the trial charge. The admission
> study (`correlation_study.py` → `results_correlation_study.json`) ran before this file was
> written. It computed **correlations only**. No international Sharpe, mean or P&L level was
> computed or printed before the gate run.

## One line

podZ's rule, unchanged, run in four markets at once. In each market, read the month-to-date
**local equity-minus-local-govt-bond total-return drift** at the close of the 7th-to-last
session of that market's month. If equities led, go short equities / long bonds over the last
five sessions; if bonds led, the reverse. Each market is ¼ of the book. Flat the rest of the
month.

## Mechanism: who pays, and why

The same as podZ (Harvey–Mazzoleni–Melone 2025, NBER w33554). Fixed-weight holders rebalance
on a calendar in the last week of the month. After an equity-led month they are overweight
equities and must sell them into month end; the trade size is known from public prices, and
the liquidity provider earns a temporary concession. These holders exist in every developed
market: UK DB/DC schemes and balanced funds, Canadian public pensions, German insurers and
Spezialfonds. Each market's drift is its own, so pooling N markets should cut the variance of
the book. **That √N is the whole point of this pod: podZ died of power on one market.**

## Admission (step 1, done; numbers in `results_correlation_study.json`)

| item | value |
|---|---|
| drift level ρ (mean of 6 pairs) | **0.83**. Global equity moves dominate every market's drift. |
| drift **sign** ρ (mean) | **0.615**; pairwise sign agreement 80–86% |
| monthly gross window-P&L ρ | US-UK .51 · US-CA .69 · US-DE .55 · UK-CA .48 · UK-DE .51 · CA-DE .41 ⇒ **ρ̄ = 0.524** (daily 0.45) |
| breadth multiplier | √(4 / (1 + 3·0.524)) = **1.247** (unequal-vol version 1.246). √4 would be 2. |
| JP (2007+, study only) | adding JP: ρ̄ 0.564, multiplier 1.24 for 5 markets. JP adds nothing and has no daily JGB yields before 2007, so it is **out**. |
| control overlap | sign(drift) = sign(equity-only MTD) in **91 / 93 / 94 / 95%** of months (US/UK/CA/DE); ρ(drift, equity MTD) 0.94–0.99; P&L ρ of drift book vs equity-only book 0.81–0.92; **99** pooled disagreement months in 30y |

SR_single (fixed in the script before its first run; all US numbers podZ already published):

| SR_single | value | pooled prior (×1.247) |
|---|---|---|
| **central**: US full-path net 1988–2026 | 0.363 | **0.452** |
| optimistic: US OOS net 2007–2026 | 0.550 | 0.685 |
| pessimistic: US pre-2008 net | 0.161 | 0.200 |

Bars (`quant.experiment.stats`, verified): `breakeven_sharpe(3, 30.3y)` = **0.454** (floor
**0.304**); `breakeven_sharpe(3, 15.8y)` = 0.629 (floor 0.479). Decision: central prior
**0.452 ≥ 0.304** ⇒ **ADMIT**, by the PM's rule.

**Flag, written before the run.** The harness scores only the back half of the panel
(`purged_embargo_split` sets `test_starts = linspace(n//2, n)`). On this 30.3y panel the
scored OOS is ≈ **15.2y (2011-05 → 2026-06)**. P1 (the DSR gate) therefore binds at
`breakeven_sharpe(3, ~15.2y)` ≈ **0.64**, not 0.454. The central prior (0.452) sits **below**
the matching floor (≈0.49); only the optimistic prior (0.685) clears it. **Expected verdict:
REJECT on P1**, unless the post-2008 US strength carries over to the other three markets. The
alternative 2010+ / 10y-tenor design is strictly worse: OOS 7.9y ⇒ breakeven 0.889.

## Trial accounting (binding)

| item | value |
|---|---|
| family | `pension_rebal` (1 ledger row: podZ `podZ_eqbond_me5_sign_us_index`) |
| k | **3** = podZ trial 1 + the pre-registered FX 4pm-fix slot (charged, never run) + **this pooled book** |
| this pod runs | **one** arm, `run_experiment(n_trials=3, use_ledger_trials=False)` |
| control | the equity-only MTD book is a **falsification check**, not a candidate. It never gets a ledger row and can never be promoted. If it wins, the verdict is REJECT. |

Everything else in `eval.py` re-evaluates the same configuration: the 2× cost rerun, gross,
the control, ex-US, per-market, regime split, per-year, and the calendar decomposition. None
of them is a new trial. Changing markets, window, tenor, signal day, leg ratio, weights, or
going from sign to size after seeing results is a new trial and gets charged.

## Pre-registered design (one configuration, no sweep)

### Data (fornax raw SOT, data layer only — `breadth.py`)

| market | calendar | equity leg (local ccy TR) | bond leg (constant-maturity TR from yield, `cmt_total_return`) |
|---|---|---|---|
| US | XNYS | `INDX/SP500TR` | FRED `DGS10`, 10y (podZ's exact leg) |
| UK | XLON | `US/EWU` adjusted × `FOREX/USDGBP` | `GBOND/UK5Y`, 5y |
| CA | XTSE | `INDX/TRGSPTSE` (S&P/TSX TR) | `GBOND/CA5Y`, 5y |
| DE | XETR | `INDX/GDAXI` (DAX is a performance index) | `GBOND/DE5Y`, 5y |

* **Why 5y abroad.** It is the only intl tenor with continuous daily prints from 1996 in all
  three markets. UK10Y/CA10Y/DE10Y start 2006–2010. UK30Y has a 1,560-day hole (2012–2017),
  and DE30Y a 235-day hole to 1996-01. This choice was made from data coverage alone.
* **UK equity.** No local UK TR index is archived before 2010. EWU (iShares MSCI UK, NYSE,
  from 1996-03-18) converted to GBP is the only daily UK TR series from 1996. It closes about
  4.5h after the gilt print, a known asynchrony.
* **GBOND cleaning** (`clean_yields`, a data rule fixed before any signal was computed):
  drop weekend rows (UK5Y 823, DE5Y 521, CA5Y 178); drop exact-0.000 holiday runs whose
  neighbours are both > 0.10pp (CA5Y 12); drop one-day spike-reversals > 0.5pp that return
  within 0.25pp (CA5Y 1997-08-07, 1999-05-26; DE5Y 1997-07-08). Genuine near-zero and negative
  yields (DE/JP 2015–2021) are kept.
* **Panel.** The union of the four calendars, **1996-03-18 → 2026-07-02** (30.3y, 7,825
  rows). The start is bound by EWU and the end by the earliest series end. All available data
  is used, and no window is chosen. On a market's holiday its levels are carried, so it books
  0 there and generates no turnover. Annualisation = the realised bar rate of the union
  index (`realized_periods_per_year`, 258), not 252.
* Month positions `k` come from each market's **own exchange calendar** (`exchange_calendars`),
  which is known in advance. The rule is therefore truncation-invariant.

### Signal (causal, per market `m`, then pooled)

* `drift_m = [ln EQ − ln BOND](close of k = 6) − [same](last close of month m−1)`.
* Weight rows `k = 5..1` of market `m`'s calendar: `w[EQ] = −sign(drift)/4`,
  `w[BOND] = +sign(drift)/4`. The engine lags one bar, so the book enters at the close of
  `k = 5` and exits at the close of `k = 0`. Gross ≤ 2, net 0, self-financing.
* **CONTROL**: identical, with `drift` replaced by the equity-only MTD log return.

### Instrument and cost (full, not relaxed)

* Implementable with index futures vs 5y/10y govt-bond futures (ES/ZN, FTSE/Gilt short-medium,
  SXF/CGF, FDAX/FGBM). Cost: the **`us.stock` `central` profile, 2.8 bp one-way on every leg**
  (`market="us.stock"`, `cost_scenario="central"`). That is conservative for these futures
  (≈0.5–1.5 bp all-in). **2× cost = 5.6 bp.** `construct=None` (no limits, lot 1, shortable;
  the harness appends us.stock's MarketStructure).

### Pass criteria: all must hold for research PASS

| # | check | threshold |
|---|---|---|
| P1 | `run_experiment` verdict, incl. `deflated_sharpe` at `n_trials = 3` on the ≈15.2y OOS (≈0.64 binding) | `PASS` |
| P2 | 5-fold OOS net Sharpe | ≥ **0.454** (admission breakeven, 30.3y) |
| P3 | worst OOS fold net Sharpe | ≥ **−0.5** |
| P4 | 2× cost (5.6 bp) OOS net Sharpe | ≥ **0.304** (admission floor) |
| P5 | **sign, not calendar** (stacked market-month events, full path, gross): `cov(s,x) > 0` and `cov / mean(s·x) ≥ 0.5` | both |
| P6 | regime split, full-path net Sharpe | 1996-03 → 2007-12 **> 0** and 2008-01 → end **> 0** |
| P7a | **rebalancing, not reversal**: on the market-months where sign(drift) ≠ sign(equity MTD) the two books are opposite. The drift book's mean gross P&L there (full path) | **> 0** |
| P7b | **rebalancing, not reversal**: OOS net Sharpe of the drift book vs the equity-only control book (same engine, folds, cost) | drift **>** control |
| P8 | **breadth is real**: OOS net Sharpe of the pool without the (already-seen) US sleeve (UK/CA/DE, ⅓ each) | **> 0** |

P3 is −0.5 for the same reason as in podZ: a ≈3y fold has a Sharpe SE ≈ 0.5. P7 is
low-powered: there are only ≈99 disagreement market-months. A P7 pass is therefore **not**
proof of rebalancing. It is a falsification check: a P7 fail means the bond leg adds nothing
the equity-only reversal does not already have, and the pod closes "reversal, not
rebalancing". P8 exists because the US is seen. If the three new markets add nothing, pooling
only dilutes the US and is not breadth.

Research PASS ≠ confirmed. Confirmed also needs the execution gate (`book_e2e` on the futures
legs), which is outside this pod.

### Report-only (no verdict weight)

Gross OOS Sharpe; per-market OOS / full-path / pre- and post-2008 net Sharpe; OOS calendar
decomposition; equity vs bond leg contribution; window spread by drift quintile; control book
full path; per-year full-path Sharpe; correlation to EW equities; turnover; exposure.

### Controls (`--synthetic`, committed `results_synthetic.json`, `controls_ok = true`)

* `positive_control`: a planted 20 bp/day spread move against the **equity-minus-bond** drift
  in every market's window ⇒ PASS.
* `negative_control_reversal_only`: the same move keyed on the **equity-only** MTD sign. The
  drift book makes money (OOS 1.42), but P7a and P7b fail it ⇒ REJECT.
* `negative_control_calendar_only`: no sign information, a pure calendar dummy. It makes
  money gross, but P5 fails it ⇒ REJECT.
* `negative_control_noise`: no effect ⇒ REJECT.

## Run

```bash
uv run python research/pods/podAC_pension_breadth/eval.py --synthetic       # offline controls
PYTHONPATH=src ~/miniconda3/envs/zc/bin/python research/pods/podAC_pension_breadth/correlation_study.py
FORNAX_DIR=workspace/zc/pods-run-podAC scripts/pod_fleet.sh deploy
FORNAX_DIR=workspace/zc/pods-run-podAC scripts/pod_fleet.sh run podAC_pension_breadth
FORNAX_DIR=workspace/zc/pods-run-podAC scripts/pod_fleet.sh collect podAC_pension_breadth
```

## Run log (appended after pre-registration)

## Results
