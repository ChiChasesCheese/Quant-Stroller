# Pod AS — threshold-rebalancing 60/40 signal vs calendar arm + equity MTD reversal: prior (qs-2ytu.31)

**ZERO-TRIAL prior measurement, holdout-separated.** No `run_experiment`, no ledger rows,
**0 trials charged**, no PASS/REJECT claimed. Sample = **1988-01-04 → 2007-12-31 only.** 2008+ is
reserved for a future gate pod; no return after 2007-12-31 is computed, printed, plotted or
inspected. Mirrors podAR (qs-2ytu.30): one script, one committed JSON, no verdict. The JSON states
whether the pre-registered rule was met and nothing more; **the PM decides admission.**

**The one question:** does the Harvey-Mazzoleni-Melone *Threshold* signal carry information beyond
the month-end calendar arm (`eqbond_me5_sign`, podZ) and equity month-to-date reversal (podAC's
control)?

## Pre-registration (committed before any real-data run)

### Mechanism: who pays and why

Balanced funds and pensions that hold a fixed 60/40 policy and rebalance on a band sell the
overweight asset when the drifted weight leaves the band, on any day of the month. The trade is
predictable from public prices, and a liquidity provider earns a temporary concession for taking
the other side through S&P vs the 10-year note. Source: Harvey, Mazzoleni, Melone, *The Unintended
Consequences of Rebalancing* (NBER w33554; Fisher WP version 2026-01-14), section 1.2, section 4
and Appendix B. **The live risk is confound:** podAC found the bond leg adds nothing over
equity-only MTD reversal, so a threshold signal built from trailing equity-minus-bond drift may
simply be the same reversal seen through a different lens. That is what this pod measures.

### Disclosure: this prior is not fully blind

* **1997-09-10 → 2007-12-31 overlaps the paper's own sample** (1997-09-10 → 2023-03-17). The
  1988-01 → 1997-09 part precedes it. The per-subperiod diagnostic below separates the two.
* The paper's δ range was calibrated on its full sample, though footnote 10 reports qualitatively
  similar results on the first half.
* The calendar control is known: podZ published `eqbond_me5_sign` net Sharpe 0.16 on 1988–2007.
* The paper publishes the combined Threshold+Calendar book only (gross SR 1.11, skew 5.23); it has
  no standalone Threshold SR. The PM's ticket note estimates net 0.40–0.55 (assumed, not measured).

### Signal (paper's exact pooled spec; no grid is searched)

All constants come from the paper, fixed here and not varied.

1. **Target and drift.** 60/40 equity/bond. Weight update (paper section 1.2, Appendix B):
   `f(w, Re, Rb) = w(1+Re) / (w(1+Re) + (1-w)(1+Rb))`.
2. **Rebalance rule for one band δ** (Appendix B). With state `W^δ`:
   `W^δ_t = 60%` if `|W^δ_{t-1} - 60%| >= δ`, otherwise `W^δ_t = f(W^δ_{t-1}, Re_t, Rb_t)`.
   A breach measured at close t−1 is rebalanced on day t (next-day rebalance, any day of month).
   At δ = 0 this rebalances every day.
3. **Signal for one band** (B.1): `S^δ_t = f(W^δ_{t-1}, Re_t, Rb_t) - 60%`. It is the *drifted*
   weight, before the rebalance state reset. Literal reading of B.1, not varied.
4. **Pooled signal** (paper eq. 2, "in the remainder of this paper"): the simple mean of `S^δ_t`
   over **δ ∈ {0.0%, 0.1%, …, 2.5%}, 26 values**. The paper pools these bands and so does this pod;
   no single δ is selected and no other range is run. This is the "single band" of the ticket:
   the paper's headline spec is the pool.
5. **Initial state.** `W^δ = 60%` on the first sample date (1988-01-04), no burn-in. The paper does
   not specify this; simplest reading, not varied.
6. **Position, threshold arm** (paper section 4, modified Threshold signal):
   `w_t = -S_t / 1.5%` units of equity-minus-bond notional: `weight[EQ] = -S_t/1.5%`,
   `weight[BOND] = +S_t/1.5%`. The position is re-set daily and can be non-zero on any day. **The
   holding horizon is one day** (`R^Strategy_{t+1} = (R^SP_{t+1} - R^10Y_{t+1}) x w_t`). The paper's
   combined book averages this with a Calendar signal; only the Threshold half is the arm here, at
   its full scale. The 1.5% scale affects neither Sharpe nor t.

**Causal timing.** `S_t` uses data through the close of t only. The position `w_t` earns the return
of t+1 onward (one-bar lag, `weights.shift(1)`, same as podZ/podAC `_full_path`). `prior.py` has a
truncation test: the signal through a cut date t must be identical whether the input ends at t or
continues; `causal_truncation_check` runs on the synthetic and the real data, for the threshold arm
and for both control arms, and the result is written into the JSON.

### Data (podZ's legs, truncated first)

* Equity leg `SPX_TR`: `INDX/SP500TR` via `quant.data.raw.raw_bars(..., basis="adjusted")`,
  1988-01-04 start (first print; nothing spliced before it).
* Bond leg `UST10_CMT`: 10-year constant-maturity total return from FRED `DGS10`,
  `quant.data.raw_carry.cmt_total_return(y, maturity_years=10.0)`, level carried onto equity sessions
  (podZ convention: a bond-holiday equity session books 0 for the bond leg, its accrual lands on the
  next print).
* **Truncation order.** `raw_bars(end="2007-12-31")`, and the yield series is cut at 2007-12-31
  **before** `cmt_total_return` is called; the merged frame carries an assertion that its max date
  is ≤ 2007-12-31. podZ's `load_real()` is **not** reused as written, because its diagnostics compute
  a full-sample bond return (`cmt_ann_return_full`) over post-2007 data, which this pod must not
  compute. The same legs are rebuilt with truncation first.
* The paper trades ES/TY futures. This pod uses the cash TR index and CMT total return, as podZ did.
  Equal-notional long/short is self-financing, so both legs earn the spread.

### Controls (reused unchanged)

* **Calendar arm**: `eqbond_me5_sign`, `rebal_signal()` in `research/pods/podZ_pension_rebal/eval.py`
  (short the spread after an equity-led month, last five sessions, flat otherwise).
* **Equity MTD reversal**: podAC's control, `breadth.market_weights(close, "US", control=True)` in
  `research/pods/podAC_pension_breadth/breadth.py` (same book, keyed on the equity-only MTD sign).
  Implementation note, added before the first real-data run: `breadth.calendar_sessions` starts in
  1994 (podAC's panel begins in 1996), which would silently drop 1988–1993 from this control, so
  `prior.py` widens `breadth.CAL_START` to podZ's 1985 before the first call. The control's
  definition is unchanged; `prior.py` asserts no calendar gap.

### Costs

`cost_bps("us.stock", "central")` = **2.8 bp one-way per leg on notional turnover**, 2× = **5.6 bp**.
Same treatment as podZ / podAC `_full_path`: one-bar-lag weights, cost on `sum(|Δw|)` across both
legs, no financing (self-financing long/short). Applied to the threshold arm and to both controls.

### Pre-registered rule (from the ticket, unchanged)

Quoted; the PM applies it, not this pod.

* **(a)** OLS of threshold-arm **daily net returns** (2.8 bp) on the calendar arm and the equity MTD
  reversal **daily net returns** (2.8 bp), intercept **HAC t ≥ 2.0** (signed).
* **(b)** threshold-arm **net Sharpe at 2× cost (5.6 bp) > 0**.
* Both on 1988–2007. Newey-West with Bartlett kernel, **lags = floor(4 (T/100)^(2/9))** (T = the
  number of regression days), the one standard default, no lag grid.

"Net" for the controls is the choice made here for the headline spanning regression: the alternative
a threshold book must beat is the tradable control net of its own costs. The gross-control version
is a declared diagnostic (below), not a second rule.

### Reported numbers (all pre-registered, one script)

* Threshold arm, 1988–2007: **net SR at central cost, gross SR, net SR at 2× cost**, annual mean and
  vol, daily skew, max one-month contribution; **SR excluding the single best calendar month** (the
  month with the largest sum of daily net returns is dropped from the daily series).
* **Correlation** of the threshold-arm daily net return with each control's daily net return.
* **Trades per year**: reported as `position_change_days_per_year` (days the position differs from
  the prior day; nearly every day, since the position is continuous) and
  `gross_turnover_per_year_both_legs` (sum of `|Δw|` over both legs). Also, per δ, the number of
  simulated rebalances per year (paper check: δ = 0 → 252; 1.1% ≈ 12; 2.5% ≈ 4).
* **Per-year table** within the window: net and gross SR by calendar year.
* Regression coefficients and t on both controls; R²; lag count.

Declared diagnostics, none of which changes the rule:

* Rule (a) repeated with **gross** control returns.
* **Subperiods**: net SR, 2× SR and the intercept t on 1988-01-04 → 1997-09-09 (before the paper's
  sample) and 1997-09-10 → 2007-12-31 (overlap).
* The calendar arm's and the equity-MTD arm's net SR on the same window.

### Synthetic controls (`--synthetic`, offline)

A positive control with a planted next-day reversal on the pooled signal; a null control (iid
returns); and a spanned negative control where the planted effect is the equity-MTD month-end
reversal, the case rule (a) exists to catch. `results_synthetic.json` records them. Code path equals
the real run.

Known limit of the spanned control, recorded before the first real-data run: at podAC's planted
amplitude the threshold arm earns almost nothing from a month-end effect keyed on the equity-MTD
sign (its gross Sharpe stays negative and its correlation with the controls is about 0.15), so the
control passes without demonstrating that the regression *removes* a shared return. It confirms the
code path and the absence of false positives only; it is not evidence of spanning power.

## Run

```bash
uv run python research/pods/podAS_threshold_rebal/prior.py --synthetic   # offline controls
FORNAX_DIR=workspace/zc/pods-run-podAS scripts/pod_fleet.sh deploy       # commit first
# then on fornax (tmux session pod_podAS_threshold_rebal, log research/logs/pod_podAS_threshold_rebal.log):
FORNAX_DATASET=~/dataset PYTHONPATH=src ~/miniconda3/envs/zc/bin/python \
    research/pods/podAS_threshold_rebal/prior.py   # writes results_prior.json
```

`pod_fleet.sh run` launches `eval.py`, which this measurement pod does not have (same as podAR); the
tmux command above is its equivalent, with the same session and log names so `status` and `wait`
work.
