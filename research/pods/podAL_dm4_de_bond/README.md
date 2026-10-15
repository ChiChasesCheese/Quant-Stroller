# pod AL — DE-bond leg depth routing for the confirmed DM4 book (qs-2ytu.24)

Ticket `qs-2ytu.24` (fleet epic `qs-2ytu`), follow-up of `qs-2ytu.23` (podAK, #758, variant A
adopted: XIU + XBB × sₘ). Family **`pension_rebal`** stays at **k = 3**. This pod runs **0 alpha
trials**: one report-only execution routing diagnostic on the confirmed DM4 book as podAK left
it. The signal, weights, cost profile and capital are unchanged. It does not re-fit anything,
adds no alpha arm, calls no `run_experiment` and writes no ledger row.

> **This file is the pre-registration. It is committed and pushed before any real-data run of
> `eval.py`.** After the run only the "Run log" and "Results" sections are appended. Nothing above
> them changes: not the selected listing, the scaling rule, the windows, the thresholds, the
> capital or the cost.

## Why

With podAK's variant A, the OOS E2 gap at $500k is **−2.3 bps/yr**. The largest remaining leg
cost is now **EXHC** (DE_BOND, iShares eb.rexx Government Germany 2.5–5.5yr): fill slippage of
**2.2 / 3.8 / 5.3 bps/yr** at $100k / $500k / $10M (podAK "Per-leg fill slippage"). At $500k a
¼-NAV leg is ~$125k, about **0.91×** EXHC's median Xetra day. podAK's "Next 1" proposed this
test: route DE_BOND to a deeper Xetra Bund listing chosen by depth alone, then apply the same
β-to-CMT duration scale and the same P0/G1/G2 checks.

## Selection rule (fixed here, from data already committed; no return is computed)

**Candidate pool.** podAD's `instruments.CANDIDATES["DE_BOND"]`, fixed at fe0b0911 before
podAD's instrument study: EXHB, EXHC, EXHD, EXHE, EXX6, DBXG (all XETRA).

**Eligibility.** The ticket asks for a replacement **Bund** ETF. A candidate is eligible if its
fund name in fornax's EODHD symbol list (`eodhd/meta/symbols/XETRA.parquet`, read 2026-10-15)
says it holds **German federal government bonds**. This is a fund-type filter on the name only.
It reads no price, return or tracking number.

**Ranking.** Among eligible candidates other than the incumbent EXHC, pick the one with the
highest **median daily on-exchange notional (USD)**. The source is podAD's committed
`results_instrument_study.json` field `median_daily_notional_usd_m`. It is the median of
close × volume ÷ USDEUR over podAD's window 2011-05-10 → 2026-07-02, from the fornax EODHD archive
(`cn_archive_root()/eodhd/eod/XETRA`). No other column of that file is used to choose. The
weekly TE, β, correlation and spread columns are shown below for context only.

| listing | fund name (EODHD symbol list) | Bund? | median daily notional | rank |
|---|---|---|---|---|
| XETRA/EXHE | iShares Pfandbriefe UCITS ETF (DE) | **no**: covered bonds | $0.532M | not eligible |
| **XETRA/EXHD** | iShares eb.rexx Government Germany 5.5-10.5yr | yes | **$0.281M** | **1 → selected** |
| XETRA/EXHB | iShares eb.rexx Government Germany 1.5-2.5yr | yes | $0.231M | 2 |
| XETRA/EXHC | iShares eb.rexx Government Germany 2.5-5.5yr | yes | $0.137M | incumbent |
| XETRA/EXX6 | iShares eb.rexx Government Germany 10.5+yr | yes | $0.107M | 3 |
| XETRA/DBXG | Xtrackers II Eurozone Government Bond 25+ | **no**: Eurozone | $0.066M | not eligible |

**Selected: XETRA/EXHD**, about 2.05× EXHC's median day. The EODHD API key is invalid (`qs-08h7`).
Nothing here is fetched: the selection uses podAD's committed numbers, and the run reads only
the fornax archive files podAD/podAK already used.

**Disclosed judgement call.** On the unfiltered pool, depth alone would pick EXHE (Pfandbriefe,
$0.532M). EXHE is excluded because it is a covered-bond fund, not a Bund fund. That makes the
held DE_BOND leg a credit-spread instrument, and the ticket asks for a Bund ETF. The exclusion
comes from the fund name, before any EXHE return is seen. EXHE is **not run**. The PM may admit
it as a separate ticket.

Context only (podAD's study, not used to choose): weekly β to the DE 5y CMT is 0.72 for EXHC and
1.42 for EXHD. So the scale below is expected near 0.5, and EXHD's ticket is then ~0.5 × $125k
≈ $63k ≈ 0.22× its median day (EXHC 0.91×).

## Variants (fixed here; nothing else is run)

Every variant is podAK's adopted variant A: podAC's weight panel from podAD's dump recipe
(`breadth.pooled_weights(close, PRIMARY)`, receipt OOS net SR ≈ 0.746) and
`BookNautilusEngine(leverage=2.0)` via `book_e2e_check(market="us.stock", fee_bps=2.8)`. The
headline is $500k in one USD account, with union carry, `rebalance_on=None` and lot 1. CA_EQ =
TO/XIU and CA_BOND = TO/XBB × s^CA_m, with podAK's rule and code (`podAK eval.bond_scale`, XSB → XBB
vs the CA 5y CMT). The engine is the one on this branch (main ≥ #755, which includes #745).

| id | DE_BOND | weights fed to the engine |
|---|---|---|
| **A0** | XETRA/EXHC | podAK's A, **re-run on this engine** (baseline). podAK's −2.3 is reported, not used as the comparison |
| **D** | **XETRA/EXHD**, notional × s^DE_m | A0's weights with the DE_BOND column × s^DE_m. Every other column is unchanged |

All other legs: SPY, IEF, ISF, IGLS, DBXD (podAD), XIU, XBB × s^CA (podAK).

### D: the EXHD duration-scaling rule (podAK's rule, same code)

For calendar month *m*, **s^DE_m = β̂_EXHC / β̂_EXHD**. Here β̂_X is the OLS slope (with intercept) of
ETF X's weekly simple return on the weekly return of podAC's research `DE_BOND` leg
(`research_close["DE_BOND"]`, DE 5y government CMT TR):

* local EUR returns on adjusted closes, sampled at W-FRI (last print in the week);
* the fit uses the **156 complete weeks** ending on the last Friday strictly before the first
  calendar day of *m* (point-in-time), and needs **≥ 104 valid weeks**. EXHC and EXHD print from
  2003-07, so this holds for the whole 2009+ span;
* no clip and no smoothing. `w_EXHD,t = s^DE_{m(t)} · w_DE_BOND,t`. podAC's DE window never spans
  two months (podAK), so the scale is constant inside a window and **adds no trades**;
* matching the β ratio keeps the **EXHC** leg's rate exposure (DV01). It does not move the book
  towards the research CMT leg. That would be podAD's "Next 2" instrument-basis arm (charged).
* **Known residual, not hedged.** With s^DE ≈ 0.5 the DE sleeve carries a net EUR position of
  about (1 − s^DE)·¼ NAV while it is open, like the CAD residual podAK left in. The engine has
  no FX line. The TE checks measure it like any other held-book change.

## Adoption (pre-registered; never selected by Sharpe)

The OOS window is podAC's scored **2011-05-10 → 2026-07-02**, at **$500k and 2.8 bp**. `TE_idx` is
podAK's: the annualised (×√52) std of the weekly (W-FRI, compounded) return difference between
the book and podAD's **index targets** (podAC's research vector on the index/CMT legs, same
weights, same 2.8 bp).

**P0: pre-flight held-book stop (before any engine run of D).** If `TE_idx(D tradable vector)`
− `TE_idx(A0 tradable vector)` is **> 0.5 pp**, D is a held-book change beyond tolerance, so it
would be a charged arm. **STOP**: D is not run through the engine, and no Sharpe or CAGR is
computed. Verdict **STOPPED**.

D is **ADOPTED** only if all of these hold:

| # | check | threshold |
|---|---|---|
| G1 | OOS E2 gap shrinks: \|gap(A0)\| − \|gap(D)\| at $500k. gap = e2e CAGR − vector CAGR of the variant's own held book on its own bars (podAD's E2) | **≥ 2 bps/yr** (ticket) |
| G2 | executed tracking: `TE_idx(D e2e NAV)` − `TE_idx(A0 e2e NAV)`, $500k OOS | **≤ 0.5 pp** |
| G3 | podAD's gate still holds for D: E1/E2 \|gap\| ≤ 200, E3 OOS e2e SR ≥ 0.304 (a floor, not a selection), E4 zero denied/rejected/risk/lot skips, V1 no `audit_bars` FAIL on EXHD (2009+), V2 stale-fill share ≤ 1% | all |

Verdicts: **ADOPT** (P0 cleared, G1–G3 hold), **NO-ADOPT** (P0 cleared, any G fails),
**STOPPED** (P0 breached), **DATA-BLOCKED** (EXHD or EXHC bars, or the FX series, unreadable on
fornax).

## Report-only (no change to the book)

* **CAD residual of podAK's variant A** (identical in A0 and D). The net CAD weight is
  `w_CA_EQ,t + s^CA_m · w_CA_BOND,t`, ≈ (1 − s^CA)·¼ NAV while the CA sleeve is open. The residual
  FX P&L is `net_{t−1} × r^CAD/USD_t` (the research convention: positions at *t* decided at
  *t − 1*), on the union index with USDCAD carried. Reported for OOS and the full span:
  open-row share, median / mean / max |net| when open, annualised P&L (bps/yr), annualised vol
  (bps), cumulative P&L, and the USD size of the residual at $100k / $500k / $10M. The same
  numbers are given for D's **EUR** residual.
* Per-leg fill slippage against the day's close (podAD's `fills_by_leg`) at $100k / $500k /
  $10M, OOS.
* E1 (full span, pinned to 2009-06-04) and E2 gap plus `TE_idx` at **every** capital tier.
* Per-fold e2e SR and tradable-vector SR on podAC's five folds. 2× cost (5.6 bp) at $500k.
* s^DE_m series stats (median, 5–95%, min/max, median betas), and D's held-book TE (P0).
* **The deployable spec in one table** for the decay watch: leg → listing, scale rule, typical
  ticket (USD) at each tier, and the listing's median daily notional over OOS.

## Charge

**0 new alpha trials.** Family `pension_rebal` stays at k = 3, and no ledger row is written or
promoted. The weights, signal, markets, windows, cost and capital are podAC's, podAD's and
podAK's. D changes only which Xetra listing carries DE_BOND, at a rate-matched notional. If the
held book drifts beyond the TE tolerance, D is stopped at P0 and never run.

## Run

```bash
uv run python research/pods/podAL_dm4_de_bond/eval.py --synthetic   # offline controls
FORNAX_DIR=workspace/zc/pods-run-podAL scripts/pod_fleet.sh deploy
FORNAX_DIR=workspace/zc/pods-run-podAL scripts/pod_fleet.sh run podAL_dm4_de_bond   # dump
rsync -a chi-chenheng:workspace/zc/pods-run-podAL/research/pods/podAL_dm4_de_bond/exec_inputs/ \
  research/pods/podAL_dm4_de_bond/exec_inputs/
uv run python research/pods/podAL_dm4_de_bond/eval.py --gate        # local engine runs
```

## Run log (appended after pre-registration)

- **Pre-registration**: this README was committed at 4d22022f and pushed to origin before any
  code that touches a return existed. `eval.py` and `results_synthetic.json` (`controls_ok =
  true`) followed at 8978ef5b and were pushed (origin + fornax private ref) before the dump. The
  synthetic controls check four things:
  - The DE scale rule recovers a planted s = 0.5 (median 0.499).
  - The residual P&L unit check: a net +0.1 position on a currency rising 1 bp/day books 26.1
    against 26.2 bps/yr expected.
  - The deep-bar pipeline runs A0 and D end to end.
  - On thin synthetic EXHC bars, D cuts the DE_BOND slippage from 4.07 to 0.00 bps. Before the
    real run, the thin control's `ok` had also required the synthetic verdict to be ADOPT. That
    requirement was dropped to match podAK's control, which checks only the mechanism. It changes
    nothing in the gate.
- **Dump** (fornax, 2026-10-15 13:16 UTC, `pod_fleet.sh run`, @8978ef5b, under a minute). Weight
  receipt: research OOS net SR **0.7459**, the same as podAD's and podAK's receipts. `audit_bars`
  (2009+) found no FAIL. The usual WARN `quote_bounce` appeared on SPY, XIU, XBB, XSB, EXHC and
  **EXHD**. FX had 0 missing rows. So V1 holds for both variants.
- **Gate** (local, repo-pinned nautilus-trader, ~1 s per engine run). It ran **once** on the
  pre-registered code. After that run, one report-only label was fixed. The deployable-spec table
  had labelled A0's EXHC row "× sₘ" because it looked at the scale dictionary, not at the
  variant's scaled columns. The script was re-run, and every gate number was bit-identical (only
  the wall-clock `seconds` field differs).

## Results (`results_de_bond.json`)

**Verdict: NO-ADOPT.** D cleared P0 (+0.19 pp) and G2 (+0.19 pp), and podAD's gate still holds
(G3). It failed **G1**: the OOS E2 \|gap\| at $500k shrank by **+1.6 bps/yr** against the
pre-registered **≥ 2**. The deployable book stays podAK's variant A (A0).

**A0 re-run on this engine** (podAK's A): E2 −2.31 (published −2.3), E1 +0.43 (+0.4), OOS e2e SR
0.703 (0.703). There is no engine drift.

| check | A0 (XIU, XBB×s^CA, EXHC) | D (… EXHD×s^DE) | Δ | threshold | |
|---|---|---|---|---|---|
| P0 held-book TE_idx (weekly, OOS) | 0.89% | 1.08% | **+0.19 pp** | ≤ +0.5 pp | ✓ |
| G1 OOS E2 gap @ $500k | −2.3 | **+0.7** | \|·\| shrink **+1.6** | ≥ 2 bps/yr | **✗** |
| G2 e2e TE_idx @ $500k | 0.96% | 1.15% | **+0.19 pp** | ≤ +0.5 pp | ✓ |
| G3 E1/E2 \|gap\| / E3 SR / E4 / V1 / V2 | ✓ | +3.2 / +0.7 / 0.711 / 0 denials / no FAIL / ≤ 0.18% stale | — | podAD's | ✓ |

**Why G1 fails.** EXHD did remove most of the DE_BOND fill cost: 3.8 → 0.8 bps at $500k, and the
slippage sum went 3.3 → 0.3. The signed gap moved by +3.0 bps (−2.3 → +0.7). The pre-registered
G1, however, is podAK's **absolute** rule, \|gap(A0)\| − \|gap(D)\|. It counts D's +0.7 overshoot
(e2e slightly beating its own vector) as distance, so the shrink is 1.6. The rule was fixed
before the run and is applied as written. Economically, the trade-off also does not favour D:
about 3 bps/yr of execution saved, against a new unhedged EUR residual whose own P&L has
~51 bps/yr of vol (below).

**DE scale s^DE_m** (250 months; 0 held DE_BOND rows lacked an s^DE_m in the span): median
**0.526**, 5–95% 0.365–0.618, min/max 0.344/0.636. Median betas to the DE 5y CMT: EXHC 0.64,
EXHD 1.38. The CA scale is unchanged from podAK (median 0.427).

### E1 / E2 gap and TE_idx per capital tier (bps/yr; TE weekly vs index targets)

| capital | A0 E1 (full) | A0 E2 (OOS) | A0 TE_idx | D E1 | D E2 | D TE_idx | DE_BOND slip A0 → D |
|---|---|---|---|---|---|---|---|
| $100k | +0.7 | −2.0 | 0.96% | +2.4 | +0.2 | 1.15% | 2.2 → 0.3 |
| **$500k** | **+0.4** | **−2.3** | **0.96%** | **+3.2** | **+0.7** | **1.15%** | **3.8 → 0.8** |
| $10M | −18.1 | −18.7 | 0.96% | −14.7 | −15.1 | 1.15% | 5.3 → 1.7 |
| $500k, 2× cost | +0.7 | −2.1 | 0.95% | +3.4 | +0.9 | 1.15% | 3.7 → 0.7 |

The full-span TE_idx is 0.97% for A0 and 1.16% for D. TE_idx is the same at every tier because
the held book does not change with capital. At $10M the \|gap\| shrink would be 3.6 bps. That is
report-only: the headline is $500k. The TE of D's e2e NAV against A0's e2e NAV is 0.48%
(weekly).

### Per-fold e2e Sharpe (podAC's folds, $500k)

| fold | A0 e2e | A0 vector | A0 2× cost | D e2e | D vector | D 2× cost |
|---|---|---|---|---|---|---|
| 2011-05 → 2014-05 | 1.52 | 1.51 | 1.35 | 1.50 | 1.48 | 1.34 |
| 2014-05 → 2017-05 | 0.78 | 0.78 | 0.56 | 0.84 | 0.83 | 0.65 |
| 2017-05 → 2020-06 | 0.42 | 0.46 | 0.25 | 0.42 | 0.45 | 0.26 |
| 2020-06 → 2023-06 | 0.30 | 0.29 | 0.09 | 0.25 | 0.23 | 0.05 |
| 2023-06 → 2026-07 | 0.29 | 0.30 | −0.08 | 0.36 | 0.35 | 0.01 |

| OOS, $500k | A0 | D |
|---|---|---|
| e2e SR (2.8 bp / 5.6 bp) | 0.703 / 0.497 | 0.711 / 0.520 |
| tradable vector CAGR | 4.16% | 4.20% |
| max DD (e2e) | −9.6% | −10.5% |
| stale fills (V2), OOS / full | 7 / 3,513 · 8 / 3,965 | 3 / 3,421 · 7 / 3,876 |

D's +0.008 SR and +4 bps vector CAGR are instrument basis plus the EUR residual, not edge. They
played no part in the verdict.

### Unhedged FX residuals (report-only; no change)

The **CAD residual of podAK's variant A** is identical in A0 and D. It is the net CAD weight
`w_CA_EQ + s^CA·w_CA_BOND`:

| | OOS 2011-05 → 2026-07 | full 2009-06 → 2026-07 |
|---|---|---|
| rows with the CA sleeve open | 23.7% | 23.8% |
| \|net CAD\| when open: median / mean / max (NAV) | **15.0%** / 14.8% / 16.6% | 14.8% / 14.1% / 16.6% |
| size when open (median): $100k / $500k / $10M | $15k / **$75k** / $1.50M | $15k / $74k / $1.48M |
| time-averaged \|net CAD\| | 3.5% NAV | 3.3% NAV |
| residual FX P&L | **−8.4 bps/yr** (vol 49.8 bps, cum −1.28%) | −8.8 bps/yr (vol 49.5, cum −1.51%) |
| by podAC fold (bps/yr) | +21.5 / −15.3 / −55.3 / +13.3 / −5.9 | — |
| weekly TE of the residual alone | 0.49 pp | 0.48 pp |

The residual's mean is noise (t ≈ −0.65 over 15.2y). Its volatility, however, is ~3× the whole
remaining execution gap. On its own it would use almost the entire 0.5 pp TE tolerance. Part of
it offsets the XIU/XBB basis, which is why podAK measured a TE rise of only +0.05 pp. For
comparison, **D's EUR residual** (D only, not adopted) is open on 23.8% of rows, median 14.1%
NAV ($71k at $500k), −8.5 bps/yr OOS with 51.3 bps vol and 0.47 pp standalone TE. A0 has no
EUR residual: EXHC is unscaled, so the DE sleeve is FX-neutral.

### The deployable spec for the decay watch (A0 = podAK's variant A; one table)

One USD account (IB-style Reg-T, `BookNautilusEngine(leverage=2.0)`). The book's gross is 2.0
and its net is ~0. **Headline capital is $500k.** The cost is 2.8 bp one-way per leg, with lot
1. Signal: podAC's `pooled_weights(close, PRIMARY)` (month-end eq/bond, close of k = 6). The book
fills on the first bar after the signal and trades only on rows where the weight panel changes.
Each sleeve trades on its own venue's sessions.

| sleeve | leg | listing | scale rule | ticket $100k / **$500k** / $10M | median day (OOS, USD) | $500k ticket / day |
|---|---|---|---|---|---|---|
| US | US_EQ | US/SPY | ±¼ NAV | $25k / **$125k** / $2.5M | $21.6bn | 0.00× |
| US | US_BOND | US/IEF | ±¼ NAV | $25k / **$125k** / $2.5M | $279M | 0.00× |
| UK | UK_EQ | LSE/ISF (GBX→GBP) | ±¼ NAV | $25k / **$125k** / $2.5M | $29.5M | 0.00× |
| UK | UK_BOND | LSE/IGLS | ±¼ NAV | $25k / **$125k** / $2.5M | $3.69M | 0.03× |
| CA | CA_EQ | TO/XIU | ±¼ NAV | $25k / **$125k** / $2.5M | $47.2M | 0.00× |
| CA | CA_BOND | TO/XBB | ±¼ NAV × **s^CA_m** = β(XSB)/β(XBB) vs CA 5y CMT TR, weekly local, 156 W-FRI weeks before month *m* (≥ 104), no clip; median 0.427 | $10k / **$50k** / $1.0M | $1.74M | 0.03× |
| DE | DE_EQ | XETRA/DBXD | ±¼ NAV | $25k / **$125k** / $2.5M | $12.7M | 0.01× |
| DE | DE_BOND | XETRA/EXHC | ±¼ NAV (unscaled) | $25k / **$125k** / $2.5M | $0.137M | **0.91×** |
| — | CAD residual | (none, unhedged) | net (1 − s^CA)·¼ ≈ 15% NAV while the CA sleeve is open | $15k / **$75k** / $1.5M | — | — |

Decay watch numbers for this spec (OOS, $500k): e2e SR 0.703, late folds **0.30 / 0.29** (2×
cost 0.09 / −0.08), E2 gap −2.3 bps/yr, TE_idx 0.96%. Breakeven 0.641 and k = 3 are unchanged.

### Death cause / status

D is NO-ADOPT on G1 (+1.6 < 2 bps/yr). There is no alpha claim and no ledger row (0 trials).
Execution routing is now exhausted at the headline: the whole remaining E2 gap is −2.3 bps/yr,
and the largest leg cost (EXHC, 3.8 bps) is smaller than the noise of the unhedged CAD residual
(~50 bps/yr vol). **Status: the deployable spec is unchanged (podAK's variant A)**, as tabled
above. The PM decides.

### Next

1. **The FX residual, not execution, is the next lever.** The CAD residual (≈ 15% NAV while open,
   0.49 pp standalone TE) needs an FX line in `BookNautilusEngine`, or the residual held as CAD
   cash. This is an engine change (src), not a pod.
2. If the book scales towards $10M, EXHD (or the unscreened full-curve EXHA, which is outside
   podAD's list) is worth re-judging at that tier. That would be a new pre-registered ticket.
