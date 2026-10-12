# Pod V — pre-1990 DTB3 + per-leg dividend history → `multiasset_tsmom` carry re-judgement (qs-2ytu.7)

**ZERO-TRIAL data + re-judgement.** Same exp_id `deep_macro_trend_mop2012`, family
`multiasset_tsmom`, **k = 6** (5 prior + this one, inherited). No new arm, no new trial. Universe,
window, signal, parameters and the 3 bps cost of `research/deep_macro_trend_e2e.py` are untouched.
Follow-up of qs-kuuy.9 (#730), whose verdict was **UNDECIDED** because the per-leg net Sharpe spanned
0.514–0.612 (DSR p 0.926–0.984) across 3 pre-1990 rate fills × 3 missing-dividend fills, and the
DSR call flipped inside that range.

## Pre-registration (committed BEFORE the rerun was run or seen)

### Mechanism (unchanged from qs-kuuy.9)

Cross-asset time-series momentum (Moskowitz-Ooi-Pedersen 2012) pays because trend-following
liquidity providers absorb the slow-moving flows of hedgers and under-reacting investors. The
question this pod settles is not the signal but the **carry convention's missing data**: a long
index future earns `price + dividend − financing`; qs-kuuy.9 measured that per leg but had to
bracket two inputs it did not hold.

### Which source fills each gap (fixed now; no alternative fill will be tried afterwards)

All sources are archived vendor-verbatim in the fornax raw zone by `scripts/carry_raw_archive.py`
(sha256 in each `raw/<vendor>/manifest.jsonl`) and read by `quant.data.raw_carry`.

| gap (qs-kuuy.9) | fill | rule |
|---|---|---|
| financing rate before UST3M (1978-07-20 → 1990-01-08, 26.6% of OOS bars) | **FRED `DTB3`**, converted discount → **bond-equivalent** `365·d/(360−91·d)` | the only rate arm in the decision |
| GSPC dividend before `SP500TR` (1978 → 1987, 22% of bars) | **Shiller S&P Composite `D/P`**, monthly | fill-only |
| N225 dividend before `EWJ` yield (42%) | **French `Japan`** local-ccy market, with − without dividends | fill-only |
| HSI dividend before `EWH` yield (42%) | **`INDX/HSIDV`** (Hang Seng TR index, 1990→, per bar), then **French `HongKong`** before 1990 | fill-only, that order |
| AORD dividend before `AXJOA−AXJO` (51%) | **French `Austrlia`** | fill-only |
| AEX dividend before `EWN` yield (42%) | **French `Nethrlnd`** | fill-only |
| KS11 / TWII dividend before 2001 (~50%) | **none found** — French covers developed markets only; MSCI's public endpoint refuses dates before 1997-01-01 | **stays bracketed** 0 / 2 / 4% |
| GSPTSE first months before `TRGSPTSE` (3%) | none | stays in the same residual bracket |
| SPGSCI `TR−spot` (96% covered), NYICDX rate differential (63% covered, nothing before 1995) | none (not dividends; out of this ticket's scope) | unmeasured = 0, as in qs-kuuy.9; NYICDX ±2% shown **report-only** |

**Fill-only** means the qs-kuuy.9 primary source keeps every date it measured; a fill is applied
only where that source is `NaN`, in the order listed. This is the conservative direction: the
`EWx` distribution yields are lower bounds (net of the fund fee), and French's yields sit
+9 to +33 bp above them where both exist (below), so letting French override them would raise the
credit — a choice we decline to make after the fact.

Source validation (data only — no weights, no book returns; `validate_sources.py`,
`results_source_validation.json`, run on fornax before the rerun):

* **Rate.** Over the 1990-2026 overlap `UST3M − BEY(DTB3)` = **−1.4 bp**, while `UST3M − DTB3`
  (discount) = +5.8 bp and `UST3M − IRX` = +6.9 bp, the discount gap growing with the rate level
  exactly as the BEY formula predicts. So the committed UST3M is bond-equivalent, and
  qs-kuuy.9's `IRX` splice (also a discount yield) under-charged 1978-89: pre-1990 mean
  **9.25% (BEY DTB3)** vs 8.90% (IRX) vs 4% (default). DTB3 covers 100% of pre-1990 bars.
* **Shiller vs SP500TR** (1988-2023, 36 y): mean −5 bp, MAD 8 bp, corr **0.99**.
* **French Australia vs AXJOA−AXJO** (2002-25): −7 bp, corr 0.81. **French HK vs HSIDV**
  (1990-2025): −7 bp, corr 0.53. **HSIDV vs EWH** +40 bp (EWH is net of fee).
* **French vs EWx (lower bounds)**: Japan +33 bp, Netherlands +9 bp, HK +33 bp (1998-2025).
* Fill levels in the windows they fill: Shiller 4.56% (1978-87), French Japan 1.11% (1978-96),
  French HK 4.66% (1982-89), HSIDV 3.97% (1990-96), French NL 4.18% (1983-96), French AU 4.06%
  (1982-2000).
* Index coverage after fills (OOS bars): GSPC / N225 / HSI / AORD / AEX **100%**; KS11 49%,
  TWII 49%, GSPTSE 97% unchanged.

### Arms (all on the SAME held book; none is a trial)

* **Decision arms**: per-leg @ UST3M+DTB3(BEY), history fills on, residual unmeasured equity
  credit (KS11 / TWII pre-2001, GSPTSE pre-1980) at **0% / 2% / 4%**.
* **Headline ledger row** (scratch ledger only): the 0% arm — unmeasured is charged as zero and its
  coverage reported, never imputed (the qs-kuuy.9 convention).
* Report-only (not in the decision): every qs-kuuy.9 arm reproduced; per-leg @ DTB3 without
  fills (isolates the rate effect); NYICDX unmeasured differential at ±2%; 2× cost (6 bps) on the
  headline convention.

### Pass criteria (inherited verbatim from qs-kuuy.9, with the rate bracket closed by DTB3)

**PASS** needs all of: headline net Sharpe ≥ **0.46**, `gate_deflated_sharpe == ok` at the honest
cumulative family charge (expected `n_trials_effective` = 6), and `ts_alpha_sharpe > 0` — and
neither the ≥ 0.46 call nor the DSR ≥ 0.95 call may flip across the three decision arms.
If either flips → **UNDECIDED pending KS11/TWII pre-2001 dividend yields**. Gate fails robustly →
**REJECT (research gate)**. Below 0.46 on all three → **BELOW_DEPLOY_BAR**.

The admission note quotes `breakeven_sharpe(6, 24y) = 0.601`. The scored OOS is in fact 13,412
union-calendar bars = 48.0 calendar years (`breakeven_sharpe(6, 13412)` = 0.404 against the
theoretical trial dispersion). The binding bar is the DSR gate at the family's **realized** SR
dispersion (0.242), which qs-kuuy.9's arms place at ≈ 0.54. Both are reported; the gate decides.

Not part of this verdict: the 252-vs-~279 bars/yr annualisation question (separate probe,
`tests/probes/test_qs_2ytu_7.py`); changing it here would be a second convention change.

Family verdict is not reopened: `multiasset_tsmom` stays retired for decay (2010s ≈ 0).

## Reproduce

```bash
# raw (once; append-only)
python scripts/carry_raw_archive.py --root /new/empty/dir && rsync it into fornax raw/
# source validation (fornax)
PYTHONPATH=src ~/miniconda3/envs/zc/bin/python research/pods/podV_carry_data/validate_sources.py
# rerun (fornax, scratch ledger in the run dir; family charge reads the canonical ledger)
FORNAX_DIR=workspace/zc/pods-run-podV_carry_data scripts/pod_fleet.sh deploy
FORNAX_DIR=workspace/zc/pods-run-podV_carry_data scripts/pod_fleet.sh run podV_carry_data
FORNAX_DIR=workspace/zc/pods-run-podV_carry_data scripts/pod_fleet.sh collect podV_carry_data
# offline smoke
uv run python research/pods/podV_carry_data/eval.py --synthetic
```

## Result

_(filled in after the rerun — nothing below this line existed when the pre-registration above
was committed)_
