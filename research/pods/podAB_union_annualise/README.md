# Pod AB — union-calendar annualisation in the sibling deep_* scripts (qs-2ytu.13, bug qs-p9ut)

**ZERO-TRIAL convention fix + re-judgement**, the follow-up podY (qs-5sph, #742) left open. Family
`xs_momentum`. No new trials: each affected exp_id is re-judged at the charge it was written with.
The data, signal, fills, folds and costs are unchanged. The **only** change is how returns are
annualised.

## Audit: who builds on `cross_market_close_panel`, and who is mis-annualised

podY listed three scripts. A grep adds one more (`research/pods/podV_carry_data/validate_sources.py`).
Each was checked against the realised bar rate of the window its canonical row scored
(`research/ledger_snapshot.parquet`: `oos_n_bars` over `oos_start..oos_end`, ACT/365.25):

| script | exp_id(s) | panel | scored window | bars/yr | recorded ppy | finding |
|---|---|---|---|---|---|---|
| `deep_country_xs_momentum_e2e.py` | `deep_country_xs_mom_12_1` | 11 INDX markets, union | 13,412 bars 1978-07-20 → 2026-07-06 | **279.6** | 252 | **defect** (qs-p9ut) |
| `deep_breadth_xs_momentum_e2e.py` | `deep_breadth_xs_mom_3block` | 9 country + BCOM + SP500 sectors, union | 13,381 bars 1978-06-14 → 2026-07-06 | **278.4** | 252 | **defect** (qs-p9ut) |
| `tradable_tsmom_true_monthly_e2e.py` | `tradable_tsmom_daily_drift`, `tradable_tsmom_true_monthly` | 12 ETFs, **one exchange** (`US`) | 4,207 bars 2009-10-09 → 2026-07-02 | 251.4 | 252 | **not affected** (negative result) |
| `pods/podV_carry_data/validate_sources.py` | none | INDX union | n/a | n/a | n/a | not affected: data validation only, computes no Sharpe |

`deep_macro_trend_e2e.py` was fixed by podY.

**Probes (ADR-0012), written and observed red before any fix:**

* `tests/probes/test_qs_p9ut.py` runs each INDX script's real `main()` on a synthetic Mon-Fri + Mon-Sat
  union panel (real panel builder, tmp raw root, tmp ledger). It asserts the ledger row's
  `periods_per_year` is within 1% of the realised rate of the window that row scored. On main it was
  red for both scripts: 252 against 313 bars/yr, a gap of 0.195. Its positive control fires on a
  known-bad row and stays quiet on a correct one. Bug **qs-p9ut** was filed only after that
  (discovered-from qs-2ytu.13).
* `tests/probes/test_qs_2ytu_13.py` is the **negative** for `tradable_tsmom`. Run on the real XNYS
  session calendar, both rows sit within 1% of their own rate, so no red probe could be written and
  no bug was filed. The same detector fires (>3%) when the identical script is fed a holiday-free
  Mon-Fri calendar (about 261 bars/yr), which shows the guard can answer. The tradable rows are not
  re-run. Correcting 252 → 251 would move their Sharpe by 0.1%.

## The fix (no new API)

Both scripts now follow podY's convention exactly. `periods_per_year` is the scored OOS window's
realised bar rate, from `quant.core.clock.realized_periods_per_year` (podY's helper, unchanged). A
first `precompute_experiment` pass at 252 is used **only** for its OOS index, because the fold
geometry does not depend on the annualisation. That one `ppy` then feeds `run_experiment` (headline
Sharpe, folds, DSR, ledger `periods_per_year`), the decade table, `compute_metrics`,
`breakeven_sharpe`, `minimum_gate_length` and a new report-only 2x-cost line. `--annualise 252`
survives only to reproduce the rows recorded before the fix. `--ledger` / `--out` let the pod write
to scratch. No `src/` change.

## Pre-registration (committed BEFORE the fornax rerun was run or seen)

### Convention (binding, inherited from qs-5sph)

`periods_per_year = round((n_bars − 1) / ((last − first) / 365.25 d))` over the OOS index the harness
scores. It is one number per exp_id, derived from the data, with no tuning. Expected values: **280**
(country) and **278** (breadth). If the run computes a different integer, that integer is used and
reported.

### What is held fixed (so the rerun is a re-judgement, not a new trial)

* **Same exp_ids, same data**: same universe or blocks, same signal, same 3 bps cost, same lookback,
  holding, 5 folds and embargo.
* **Same charge, pinned as of each row's write. 0 new trials.** `xs_momentum` has changed since these
  rows were written. Rerunning `use_ledger_trials=True` against today's canonical ledger gives prior
  = 19, not 11 / 12, because `full_report_e2e` (4) and `report_e2e` (4) entered the family on
  2026-10-12. That would change both k and the dispersion: a second change, not a re-judgement. So
  each run sees a **temporary canonical ledger holding exactly the family rows that existed when its
  row was written**, copied verbatim from fornax's canonical. The harness's own `family_history` then
  computes the charge from them:
  * `deep_country_xs_mom_12_1` (written 2026-07-30 07:22): `demo_xs_momentum_pit` (10) +
    `e2e_regime_benchmark` (1). That gives **k = 12**, and with only two rows there is no realised
    dispersion (analytic null).
  * `deep_breadth_xs_mom_3block` (written 09:05): the same two plus the **original** country row,
    giving **k = 13** with a 3-row realised dispersion (≈ 0.175).
  * Evidence for the reconstruction: canonical file mtimes (05:44 / 05:44 / 07:22 / 09:05; the two
    later rows are dated 10-12). Proof is the identity check below.
* **Data-identity check, in the same run.** Each exp_id is first rerun with `--annualise 252` into a
  throwaway ledger. It must reproduce the canonical row's Sharpe and DSR p to 1e-6, its `oos_n_bars`
  and its `n_trials_effective`. If it does not, that exp_id's comparison is **VOID** and is reported
  as such. Every Sharpe (headline and folds) must then scale by exactly `sqrt(ppy/252)`.

### What the arithmetic already predicts (stated so the result can contradict it)

* **Country: the DSR p should not move at all.** Its charge uses the analytic null, whose annual
  dispersion is `sqrt(ppy/n)`. In per-bar units both the Sharpe and the expected-max benchmark are
  invariant to `ppy`, so P(real) is identical (0.6703) while the headline Sharpe rises by
  `sqrt(280/252)` (0.287 → ~0.302). The "0.01 miss" that motivated the breadth study is a per-bar
  quantity and does not close.
* **Breadth: the DSR p rises somewhat.** The realised dispersion is an annual number held fixed, so
  its per-bar benchmark shrinks by `sqrt(252/278)`. A back-of-envelope with skew 0 and kurtosis 3
  gives about 0.08 → 0.10. Nowhere near 0.95.

### Decision rule (per exp_id)

* The verdict is the harness's ledger verdict at the realised rate, at the pinned charge.
* **Knife edge (PM):** a DSR p within **±0.005 of 0.95** gives **UNDECIDED (knife edge)**, never
  PASS or REJECT.
* A failed identity check gives **VOID**.
* Report-only: 2x cost (6 bps) at the same charge, fold Sharpes and worst fold, decades.

The scratch rows are written to `research/pods/podAB_union_annualise/ledger/` in the fornax run dir.
The PM supersedes the canonical rows. A research verdict here is not "confirmed": execution
(Nautilus / `book_e2e`) is a separate gate and is moot for a REJECT.

## Reproduce

```bash
FORNAX_DIR=workspace/zc/pods-run-podAB scripts/pod_fleet.sh deploy
FORNAX_DIR=workspace/zc/pods-run-podAB scripts/pod_fleet.sh run podAB_union_annualise
FORNAX_DIR=workspace/zc/pods-run-podAB scripts/pod_fleet.sh collect podAB_union_annualise
uv run python research/pods/podAB_union_annualise/eval.py --synthetic   # offline smoke
uv run pytest tests/probes/test_qs_p9ut.py tests/probes/test_qs_2ytu_13.py
```

## Result

_(filled in after the rerun. Nothing below this line existed when the pre-registration above was
committed.)_

### Verdict: both rows stay **REJECT**. No verdict flips, and neither row is near the knife edge

Fornax run dir `~/workspace/zc/pods-run-podAB` (tmux `pod_podAB_union_annualise`, finished in about
1 min), log `research/logs/pod_podAB_union_annualise.log`. Numbers are in `results_annualise.json`.
**Scratch ledger rows for the PM:** `~/workspace/zc/pods-run-podAB/research/pods/podAB_union_annualise/ledger/`
holds `deep_country_xs_mom_12_1.parquet` (ppy 280) and `deep_breadth_xs_mom_3block.parquet` (ppy 278).
Both are REJECT, with `n_trials_effective` 12 / 13 (`family-union`).

| exp_id | ppy (scored bars/yr) | Sharpe 252 → realised | DSR p 252 → realised | bar (required Sharpe) | k | verdict 252 → realised |
|---|---|---|---|---|---|---|
| `deep_country_xs_mom_12_1` | 252 → **280** (279.62) | 0.2870 → **0.3025** | 0.67033 → **0.67033** | 0.454 → 0.478 | 12 | REJECT → **REJECT** |
| `deep_breadth_xs_mom_3block` | 252 → **278** (278.40) | 0.1052 → **0.1105** | 0.08013 → **0.09677** | 0.460 → 0.483 | 13 | REJECT → **REJECT** |
| `tradable_tsmom_*` | 252 (251.4) | not re-run | n/a | n/a | n/a | not affected (negative) |

Both DSR p values are far outside the ±0.005 band around 0.95.

**Only the convention changed (checks run in the same job, both exp_ids):**

* `--annualise 252` reproduced the canonical row to 1e-6: Sharpe, DSR p, `oos_n_bars` 13,412 / 13,381
  and `n_trials_effective` 12 / 13. **This also proves the as-of charge reconstruction.**
  * country: prior 11, analytic null;
  * breadth: prior 12, realised SR std 0.174934 over {demo, e2e_regime, the original country row}.
* Charge identical between the two runs. 0 new trials.
* Headline and every fold Sharpe scale by exactly `sqrt(ppy/252)` (max relative deviation 2e-16).
  The OOS windows are identical.

**Both pre-registered predictions held:**

* Country's DSR p is exactly invariant (ratio 1.0). Its charge is the analytic null, and per bar
  both the Sharpe and the benchmark are independent of `ppy`. The bar rises in step with the
  Sharpe (0.454 → 0.478), so the "miss" is unchanged. Re-annualising does not rescue it.
* Breadth's p rises 0.080 → 0.097. The fixed annual realised dispersion now maps to a smaller per-bar
  benchmark. It is still nowhere near 0.95.

Report-only, at the realised rate:

| | country (280) | breadth (278) |
|---|---|---|
| folds | +0.207 / +0.407 / +0.537 / +0.201 / **+0.112 (worst, 2016-26)** | **−0.466 (worst, first)** / +0.710 / +0.578 / −0.019 / −0.340 |
| 2x cost (6 bps) Sharpe / p | 0.134 / 0.230 FAIL | −0.089 / 0.004 FAIL |
| decades | 70s −0.34 · 80s 0.53 · 90s 0.64 · 00s 0.12 · **10s −0.08** · 20s 0.35 | 70s −0.87 · 80s 0.11 · 90s 0.99 · 00s 0.06 · **10s −0.43** · 20s −0.03 |
| max DD | −22.4% | −30.3% |

**Trial charge:** 0 new trials. Each row is re-judged at the k it was written with: 12 and 13, via
the harness's own `family_history` over the as-of-write family rows.

### Read next to the verdict

* The ±5% Sharpe understatement was real and is fixed in code. A guard is in place
  (`tests/probes/test_qs_p9ut.py`). For these two rows, though, it was a **measurement** error, not
  the death cause. The death cause stands: effect size (country) and no edge plus decay (breadth).
* Today's `xs_momentum` charge is higher than the as-of charge (prior 19). It includes two rows
  dated 2026-10-12 (`full_report_e2e` 4, `report_e2e` 4) with no `source_script` and no
  `ledger_scope`. They look like test-fixture names on the canonical ledger. That is not judged
  here, and both rows would only fall further under it.

### Not done (next)

* Other research scripts that score a multi-calendar union panel **without** `cross_market_close_panel`
  (hand-built unions, or FX/crypto mixed with equities) can carry the same defect. This pod's grep
  scope was the panel builder only.
