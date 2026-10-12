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
was committed in 583bb390)_

### Verdict: **UNDECIDED pending KS11/TWII pre-2001 dividend yields** (knife edge)

The bracket narrowed from 0.514–0.612 to **0.541–0.546**. Net Sharpe is ≥ 0.46 in every decision
arm, but the DSR call still flips inside the residual bracket. At residual 0% (the ledger row)
P(real | 6) = **0.94952**, so the gate fails by 0.0005; at 2% and 4% it passes (0.95115, 0.95274).
By the pre-registered rule that is UNDECIDED, not PASS. Linear interpolation puts the flip at
≈ **0.6%/yr** of residual KS11/TWII credit, pre-2001.

Fornax run dir `~/workspace/zc/pods-run-podV_carry_data` (tmux `pod_podV_carry_data`, finished),
log `research/logs/pod_podV_carry_data.log`. Numbers are in `results_dtb3_history.json`.
**Scratch ledger row for the PM:**
`~/workspace/zc/pods-run-podV_carry_data/research/pods/podV_carry_data/ledger/deep_macro_trend_mop2012.parquet`.
The row's own `verdict` is `REJECT` (gate fail at p 0.9495), `n_trials_effective` = 6, and the
family charge read 5 prior trials (SR std 0.242) from `~/workspace/zc/.quant/ledger`.

| arm (same held book, DSR at k = 6) | net Sharpe | P(real) | pre-1990 | 1990+ |
|---|---|---|---|---|
| qs-kuuy.9 ledger row: per-leg × UST3M+IRX, missing div = 0 | 0.514 | 0.926 | 0.833 | 0.446 |
| per-leg × UST3M+**DTB3(BEY)**, no dividend fills (rate effect only) | 0.511 | 0.922 | 0.815 | 0.446 |
| **decide: DTB3 + history fills, residual 0% (headline / ledger row)** | **0.541** | **0.9495** | 0.916 | 0.460 |
| decide: residual 2% | 0.544 | 0.9512 | 0.930 | 0.459 |
| decide: residual 4% | 0.546 | 0.9527 | 0.943 | 0.459 |
| report: residual 0%, NYICDX unmeasured −2% / +2% | 0.542 / 0.541 | 0.9501 / 0.9490 | | |
| report: **2× cost (6 bps)**, headline convention | **0.486** | **0.892** | 0.847 | 0.406 |

Headline gates: `deflated_sharpe` **fail** (0.9495 < 0.95), `truncation_invariance` ok,
`data_quality` ok, `report_beta_dominated` ok (alpha Sharpe +0.574), realized beta +0.24,
MaxDD −43.4%. Financing ran 1.45%/yr against 0.92%/yr of credit, a net drag of 0.52%/yr.
Per-leg credit coverage of held time: GSPC / N225 / HSI / AORD / AEX 100%, GSPTSE 99.98%,
SPGSCI 96%, KS11 57%, TWII 49%, NYICDX 63%.

| fold (harness geometry) | net Sharpe |
|---|---|
| 1978-07-20 → 1987-02-27 | +1.087 |
| 1987-02-28 → 1996-05-31 | +0.599 |
| 1996-06-01 → 2006-03-23 | +1.112 |
| **2006-03-24 → 2016-06-16 (worst)** | **+0.090** |
| 2016-06-17 → 2026-07-06 | +0.331 |

Decades: 1980s 1.09 / 1990s 0.96 / 2000s 0.58 / **2010s −0.01** / 2020s 0.35.

**What moved, and why.**
* **Rate.** DTB3 on a bond-equivalent basis averages 9.25% before 1990, against 8.90% for the
  IRX splice. That alone costs −0.004 of Sharpe (0.514 → 0.511). The rate question is closed, and
  it went against the book.
* **Dividends.** The fills add +0.031 (0.511 → 0.541). The pre-1990 segment moves the most
  (0.815 → 0.916). Ledger credit per leg rose for GSPC (0.10 → 0.14%/yr of book), AORD
  (0.09 → 0.16), AEX (0.06 → 0.10), N225 (0.00 → 0.05) and HSI (0.02 → 0.07). French Japan's
  fill level is only 1.1%/yr.
* **Trial charge.** The admission note's `breakeven_sharpe(6, 24y) = 0.601` does not describe
  this run. Scored OOS is 13,412 bars over 48.0 calendar years, so the breakeven against
  theoretical dispersion is 0.404. Against the family's realized dispersion the gate sits at
  Sharpe ≈ 0.542, and the headline lands exactly there.

**Death cause / what is left.** The cause is still data, but now a single named gap: KS11 and
TWII dividends before 2001, which together are about 13% of gross weight. They need only
≈ 0.6%/yr of credit to flip the call. Two facts sit next to this verdict, and neither belongs
inside it:
1. At **2× cost the research gate fails clearly** (0.486, p 0.892). Even a PASS here would be
   cost-fragile.
2. The script annualises at 252 on a calendar that runs **279.6 bars/yr**. That understates the
   Sharpe by about 5% and mis-scales the DSR benchmark. The red probe is
   `tests/probes/test_qs_5sph.py`, filed as bug **qs-5sph**. Fixing it is a separate convention
   change that would likely move this row over 0.95. It needs a PM decision and a same-exp_id
   rerun, so it is not done here.

`multiasset_tsmom` stays retired for decay; the worst fold is 2006-2016.

### Not done (next)

* **Re-score the ~139 `ts_net_exposure` ledger rows under the per-leg convention** (report-only,
  no new trials). Not started. Each row needs its own book re-run and a carry class per leg. Most
  rows are not INDX books, so `indx_carry_convention` does not cover them, and a per-market
  registry (US ETFs = `total_return`, futures = `excess_return`, ...) has to be decided first.
* KS11 / TWII pre-2001 dividends: KRX / TWSE annual market dividend-yield statistics are the
  candidate sources. Per this pre-registration they would be a **new** pod, not a re-fill here.
