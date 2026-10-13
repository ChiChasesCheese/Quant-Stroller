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

### Verdict: **PASS (research gate)** — no longer a knife edge

Annualised at the scored window's realised rate (**ppy = 280**; measured 279.62 bars/yr over the 13,412
OOS bars), the headline clears the DSR gate at k = 6 with **P(real) = 0.9606**. That is 0.0106 above
0.95, outside the pre-registered ±0.005 band. All three decision arms pass (0.9606 / 0.9619 / 0.9632),
net Sharpe is ≥ 0.46 in every arm, and `ts_alpha_sharpe` is +0.605. By the pre-registered rule that is
PASS. The KS11/TWII pre-2001 dividend gap no longer decides the call.

Fornax run dir `~/workspace/zc/pods-run-podY_annualise` (tmux `pod_podY_annualise`, finished), log
`research/logs/pod_podY_annualise.log`. Numbers are in `results_annualise.json`.
**Scratch ledger row for the PM:**
`~/workspace/zc/pods-run-podY_annualise/research/pods/podY_annualise/ledger/deep_macro_trend_mop2012.parquet`.
The row reads verdict `PASS`, Sharpe 0.5707, `dsr_prob` 0.96055, `n_trials_effective` 6
(`family-union`), `periods_per_year` 280, `oos_n_bars` 13412.

**Only the convention changed (checks run in the same job):**

* `--annualise 252` into a throwaway ledger reproduced podV's committed headline to 1e-6
  (Sharpe 0.541430, p 0.949521, 13,412 bars).
* The charge is identical to podV's: 5 prior trials, realised SR std 0.24248907, effective k = 6.
* Every per-leg Sharpe (headline, residual arms, NYICDX arms, 2x cost, folds, regime split, decades)
  scales by exactly `sqrt(280/252) = 1.05409` (max relative deviation 2e-16). The returns are
  untouched. Only the DSR p, and the net-exposure arms whose per-bar accrual was over-charged, move
  non-linearly.

| arm (same held book, P(real \| 6)) | 252 (podV) Sharpe / p | 280 (realised) Sharpe / p |
|---|---|---|
| **decide: residual 0% (headline / ledger row)** | 0.541 / **0.9495 fail** | **0.571 / 0.9606 ok** |
| decide: residual 2% | 0.544 / 0.9512 | 0.573 / 0.9619 |
| decide: residual 4% | 0.546 / 0.9527 | 0.575 / 0.9632 |
| report: NYICDX −2% / +2% | 0.542 / 0.541 · 0.9501 / 0.9490 | 0.572 / 0.570 · 0.9610 / 0.9601 |
| report: **2x cost (6 bps)** | 0.486 / 0.892 | **0.512 / 0.912 fail** |
| report: gross, no carry (first ledger row) | 0.606 / 0.982 | 0.639 / 0.987 |
| report: net exposure @ DTB3 (accrual fixed too) | 0.386 / 0.697 | 0.430 / 0.786 |
| regime: pre-1990 / 1990+ (headline) | 0.916 / 0.460 | 0.966 / 0.484 |

| fold (harness geometry) | 252 | 280 |
|---|---|---|
| 1978-07-20 → 1987-02-27 | +1.087 | +1.146 |
| 1987-02-28 → 1996-05-31 | +0.599 | +0.631 |
| 1996-06-01 → 2006-03-23 | +1.112 | +1.172 |
| **2006-03-24 → 2016-06-16 (worst)** | **+0.090** | **+0.094** |
| 2016-06-17 → 2026-07-06 | +0.331 | +0.349 |

Decades (280): 1980s 1.15 / 1990s 1.01 / 2000s 0.61 / **2010s −0.01** / 2020s 0.37. Breakeven against
the analytic null at k = 6 over 13,412 bars: 0.426 (the realised dispersion is what binds). Gate-required
length at Sharpe 0.571: 26.6 y.

**Read next to the PASS:**

1. **2x cost still fails the research gate** (0.512, p 0.912). The PASS is cost-fragile.
2. This is the **research** gate only. Execution (Nautilus / `book_e2e`) has not been run, so the row is
   not "confirmed".
3. The family verdict is unchanged. `multiasset_tsmom` stays retired for decay: the worst fold is
   2006-2016 at +0.09, and the 2010s decade is ≈ 0.

**Trial charge:** 0 new trials. The row is the same exp_id at k = 6, with `use_ledger_trials=True` on a
scratch root, exactly podV's charging path (rationale in the pre-registration).

### Not done (next)

* Three other research scripts build on `cross_market_close_panel` and may annualise at 252 on a union
  calendar too: `research/deep_country_xs_momentum_e2e.py`, `research/deep_breadth_xs_momentum_e2e.py`
  and `research/tradable_tsmom_true_monthly_e2e.py`. Each needs a red probe of the qs-5sph shape before
  its ledger rows are trusted. This is out of this ticket's scope and has not been checked.
* The execution gate (`book_e2e`) on this book, if the PM wants the row "confirmed" despite the decay
  retirement.
