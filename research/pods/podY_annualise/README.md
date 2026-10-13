# Pod Y — annualise `deep_macro_trend_mop2012` at its own bar rate (qs-5sph)

**ZERO-TRIAL convention fix + re-judgement.** Same exp_id `deep_macro_trend_mop2012`, family
`multiasset_tsmom`, **k = 6** (5 prior + this specification, inherited; no new trial). Same data, same
fills and same held book as podV (#738, qs-2ytu.7). The **only** change is how returns are annualised.

## The bug (qs-5sph)

`research/deep_macro_trend_e2e.py` scores an eleven-market panel whose index is the **union** of every
market's sessions (`quant.data.panel.cross_market_close_panel`). Other markets' holidays become bars,
and so do the Saturday sessions that TWII / KS11 / N225 / HSI traded until 1989-2001. podV measured
**13,412 OOS bars over 47.96 calendar years = 279.6 bars/yr**, yet the script hard-coded
`periods_per_year=252` in the harness kwargs (`COMMON`), in its own `_sharpe`, in the DSR arms, in the
net-exposure financing accrual and in the decade table. As a result:

* every Sharpe it reports is understated by `sqrt(252/279.6) = 0.949`;
* the family's realised annual trial-SR dispersion (0.242) is converted to a per-bar DSR benchmark with
  the wrong factor, so the gate is too strict;
* the net-exposure arms accrue `rate/252` per bar on a ~280-bar year, which over-charges financing by
  ~11%. These are report-only arms. The per-leg carry decision arms already accrue on ACT/365.25 and
  are unaffected.

Red probe on main: `tests/probes/test_qs_5sph.py` (strict xfail; positive control green).

## Where the fix lands

`run_experiment` / `precompute_experiment` already accept an explicit `periods_per_year` that "wins"
over any market default. It feeds `compute_metrics`, the fold Sharpes, `deflated_sharpe_gate`, the
tearsheet, turnover and the ledger's `periods_per_year` column. All of these take an **int**. The DSR
code (`_dsr_prob_detail` → `probabilistic_sharpe_ratio`) de-annualises both the Sharpe and the
benchmark by that same number, which is why one consistent value is all it needs. So the harness API
is right and the defect is in the caller's choice. The fix is:

* `src/quant/core/clock.py`: add **`realized_periods_per_year(index) -> int`** next to
  `daily_periods_per_year`. It returns bar intervals per ACT/365.25 calendar year over `index`,
  rounded to the integer the harness and ledger carry. This extends the existing calendar API and is
  not a parallel path.
* `research/deep_macro_trend_e2e.py`: one `ppy = annualisation(oos_index, "realised")` is passed to
  every Sharpe, every DSR call, the headline `run_experiment`, the 2x-cost precompute, the
  net-exposure financing accrual, `breakeven_sharpe`, `minimum_gate_length` and the decade table.
  `--annualise 252` survives only to reproduce the runs recorded before the fix.

## Pre-registration (committed BEFORE the rerun was run or seen)

### Convention (PM decision, binding)

**`periods_per_year` = the scored OOS window's realised bar rate:
`round((n_bars − 1) / ((last − first) / 365.25 days))` over the OOS index the harness scores.** It is
one number, derived from the data, with no tuning. The same number is applied to the headline Sharpe,
the DSR benchmark conversion, every fold, every carry arm, the regime split, the decade table and the
2x-cost rerun. The OOS index is identical to podV's (same panel, same folds, same embargo). The
expected value is therefore round(279.6) = **280**. If the run computes a different integer, the
number it computes is the one used, and it is reported.

Rounding to an integer is forced by the existing contract (`PrecomputedExperiment.periods_per_year:
int`, ledger column `periods_per_year` int). Its effect on Sharpe is `sqrt(280/279.6) − 1 = 0.07%`.

### What is held fixed (so the rerun is a re-judgement, not a new trial)

* **Same exp_id** `deep_macro_trend_mop2012`, **same data** (`--data qs-2ytu.7`: per-leg carry,
  UST3M spliced with FRED DTB3 on the bond-equivalent basis, Shiller / French / `INDX/HSIDV` dividend
  history fills), same universe, signal, parameters, 3 bps cost, 5 folds and embargo.
* **0 new trials. Honest cumulative k = 6.** This deliberately differs from the brief's
  `use_ledger_trials=False` wording. podV charged k = 6 through `use_ledger_trials=True` on a
  **scratch** root: `family_history` then also reads the canonical fornax ledger (never lenient,
  qs-ldg). That yields 5 prior trials **and their realised SR dispersion 0.242**, which sets the DSR
  benchmark. `use_ledger_trials=False` with `n_trials=6` would charge the same count but drop that
  dispersion. The harness would then use the analytic null `sqrt(280/13412) = 0.144`, which is a
  looser gate and a second change. Keeping podV's charging path is the only way "only the convention
  changed" holds. The eval asserts `n_trials_effective == 6` and that the dispersion equals podV's
  0.24248907. A mismatch is reported as charge drift.
* **Data-identity check, in the same run.** The eval first reruns the script with
  `--annualise 252` into a throwaway ledger. That output must reproduce podV's committed headline
  (Sharpe 0.541430, DSR p 0.949521) to 1e-6, or the old-vs-new comparison is void. Every per-leg
  Sharpe must then scale by exactly `sqrt(ppy/252)`, because per-leg carry accrues on calendar time
  and the returns themselves do not change. The DSR p moves non-linearly and is what gets
  re-judged.

### Headline

podV's headline fill: **per-leg carry @ UST3M+DTB3(BEY), history fills on, residual unmeasured
equity credit (KS11 / TWII pre-2001, GSPTSE pre-1980) = 0%**. This is the ledger row, written to this
pod's **scratch** ledger only (`research/pods/podY_annualise/ledger/` in the fornax run dir). The PM
promotes or supersedes the canonical row.

### Decision rule (podV's, verbatim, plus the PM's knife-edge clause)

**PASS** needs all of the following. Headline net Sharpe ≥ **0.46**. `gate_deflated_sharpe == ok` at
k = 6. `ts_alpha_sharpe > 0`. Neither the ≥ 0.46 call nor the DSR ≥ 0.95 call may flip across the
three decision arms (residual 0 / 2 / 4%).

* If either call flips across the arms → **UNDECIDED pending KS11/TWII pre-2001 dividend yields**.
* **Knife edge (new, PM):** if the DSR p of the headline or of any decision arm lands within
  **0.005 of 0.95** (0.945 < p < 0.955), the verdict is **UNDECIDED (knife edge)**, never PASS.
* Gate fails on all three arms with p ≤ 0.945 → **REJECT (research gate)**.
* Below 0.46 on all three → **BELOW_DEPLOY_BAR**.

Report-only (not in the decision, inherited from podV): the 2x cost (6 bps) rerun, the regime split
(pre-1990 / 1990+), decades, the NYICDX ±2% arms and every qs-kuuy.9 arm. A research PASS here is
**not** "confirmed": execution (Nautilus / `book_e2e`) is a separate gate. The family stays retired
for decay (2010s ≈ 0) whatever this row says.

## Reproduce

```bash
FORNAX_DIR=workspace/zc/pods-run-podY_annualise scripts/pod_fleet.sh deploy
FORNAX_DIR=workspace/zc/pods-run-podY_annualise scripts/pod_fleet.sh run podY_annualise
FORNAX_DIR=workspace/zc/pods-run-podY_annualise scripts/pod_fleet.sh collect podY_annualise
uv run python research/pods/podY_annualise/eval.py --synthetic   # offline smoke
```

## Result

_(filled in after the rerun. Nothing below this line existed when the pre-registration above was
committed.)_
