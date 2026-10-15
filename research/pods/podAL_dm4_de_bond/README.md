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

## Results
