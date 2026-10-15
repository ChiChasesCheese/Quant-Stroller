# pod AK — CA-leg liquidity diagnostics for the confirmed DM4 book (qs-2ytu.23)

Ticket `qs-2ytu.23` (fleet epic `qs-2ytu`), follow-up of `qs-2ytu.15` (podAD, #751). Family
**`pension_rebal`** stays at **k = 3**. This pod runs **0 alpha trials**: two report-only execution
diagnostics on podAD's confirmed book. It uses the same signal, weights, cost profile and capital.
It does not re-fit anything, adds no alpha arm and writes no ledger row.

> **This file is the pre-registration. It is committed before any real-data run of `eval.py`.**
> After the run only the "Run log" and "Results" sections are appended. Nothing above them
> changes: not the variants, the scaling rule, the windows, the thresholds, the capital or the cost.

## Why

podAD (#751) passed the execution gate, but only just: executed OOS SR was 0.657 against a
breakeven of 0.641. At $500k the OOS E2 gap was **−21.2 bps/yr**, and **20.2 bps** of that was
bar-volume fill slippage. **16.8 bps** of the slippage came from the two thin TSX legs: ZCN
(CA_EQ) 12.7 and XSB (CA_BOND) 4.1 (podAD README, "Where the −21 bps/yr goes"). podAD's
"Next 3" proposed two fill-only remedies. This pod measures both of them.

## Data check (step 1; from podAD's committed `results_instrument_study.json`)

| listing | first print | coverage of TSX sessions | median daily notional | headline leg / median day |
|---|---|---|---|---|
| TO/ZCN (podAD CA_EQ) | 2009-06-04 | 0.9995 | $0.80M | 0.16× |
| **TO/XIU** | 1999-10-04 | 1.000 | **$47.2M** | 0.003× |
| TO/XSB (podAD CA_BOND) | 2000-11-23 | 1.000 | $1.04M | 0.12× |
| **TO/XBB** | 2000-11-23 | 1.000 | **$1.74M** | 0.07× |

XIU and XBB are both in fornax's read-only EODHD archive (`cn_archive_root()/eodhd/eod/TO`). This
is podAD's declared opt-in source for the non-US legs. Both cover podAD's whole window. The dump
re-runs `audit_bars` (2009+) on every listing. An `audit_bars` FAIL on XIU or XBB voids variants
A and A′ (validity V1), and only B is then judged. XBB is only ~1.7× as deep as XSB, and in rate
risk it is less than that, since a duration-matched XBB position is ~0.4× XSB's notional. So any
CA_BOND saving from XBB comes mainly from a smaller ticket.

## Variants (fixed here; nothing else is run)

Every variant uses podAD's headline config **unchanged**: podAC's weight panel from podAD's dump
recipe (`breadth.pooled_weights(close, PRIMARY)`, with the receipt reproducing OOS net SR ≈ 0.746),
`BookNautilusEngine(leverage=2.0)` via `book_e2e_check(market="us.stock", fee_bps=2.8)`, $500k,
one USD account, union carry, `rebalance_on=None`, lot 1. The engine is the one on this branch
(main ≥ #755).

| id | CA_EQ | CA_BOND | weights fed to the engine |
|---|---|---|---|
| **B0** | TO/ZCN | TO/XSB | podAD's, unchanged. This is the baseline, **re-run on this engine**: #745/#755 landed after podAD's run, so podAD's published −21.2 is reported but not used as the comparison |
| **A** | **TO/XIU** | **TO/XBB**, notional × sₘ | CA_BOND column × sₘ (rule below); every other column unchanged |
| **A′** | **TO/XIU** | TO/XSB | unchanged (XIU-only fallback; also isolates the equity-leg effect) |
| **B** | TO/ZCN | TO/XSB | **2-session split** (rule below) on every column |

All other legs are podAD's (SPY, IEF, ISF, IGLS, DBXD, EXHC).

### A: the XBB duration-scaling rule (stated before any XBB return is computed)

XBB (the FTSE Canada Universe bond index, ~7y duration) carries roughly 2.5× XSB's rate risk
(short-term universe, ~2.7y). "Held exposure unchanged" therefore means XBB's notional must match
XSB's rate exposure (DV01), not its dollars. No duration series is on fornax, so the empirical
duration of each ETF is measured against the **same** rate factor: the CA 5y government CMT
total-return leg that the XSB position stands in for in podAC's research book.

* For calendar month *m*, `s_m = β̂_XSB / β̂_XBB`. Here β̂_X is the OLS slope (with intercept) of
  ETF X's weekly simple return on the weekly return of podAC's research `CA_BOND` leg
  (`research_close["CA_BOND"]`, CA 5y CMT TR).
* The returns are local CAD returns on adjusted closes, sampled at W-FRI (the last print in each
  week).
* The fit uses the **156 complete weeks** ending on the last Friday strictly before the first
  calendar day of month *m*, so it is point-in-time and several weeks stale by the time the
  window opens. It needs at least 104 valid weeks. With XSB and XBB printing from 2000-11, that
  holds for the whole 2009+ span.
* No clip and no smoothing. The weight is `w_XBB,t = s_{m(t)} · w_CA_BOND,t` for every row *t*
  in month *m*. podAC's CA window (rows k = 5..1, exit at k = 0 with weight 0) never spans two
  months, so sₘ is constant inside a window and **adds no trades**.
* The ratio of CMT betas is a duration ratio: both ETFs are priced against one yield factor.
  Matching it keeps the **XSB** leg's rate exposure. It does **not** move the book towards the
  research CMT leg; that would be podAD's "Next 2" instrument-basis arm (charged, k = 4), and it
  is not done here.
* **Known residual, not hedged.** In podAD the CA sleeve is FX-neutral because both legs are
  ¼ of NAV in CAD. With XBB at sₘ·¼ (sₘ ≈ 0.4), the sleeve carries a net CAD position of
  (1 − sₘ)·¼ of NAV while it is open. The engine has no FX instrument, so this is left in. It is a
  held-book change, and the TE checks below measure it like any other.

### B: the 2-session split rule

Each target change is split across two consecutive sessions **of the leg's own listing**: half
on the scheduled session (the engine fills at that bar, as now), half on the next session the
listing prints. On each leg's own print dates, `w′_t = ½(w_t + w_{t−prev})`, carried (ffill) onto
the union index. Entries and exits are both split.

Earlier execution is not possible without lookahead. The signal is the close of k = 6, and podAD
already fills on the first bar after it. So the split can only go later. The book then holds ½
of the target on the first entry day and ½ on the day after the exit. That changes the held book
on two days per window, and the TE pre-flight below decides whether B may run at all.

## Adoption (pre-registered; per variant; never selected by Sharpe)

All windows are podAC's scored OOS, **2011-05-10 → 2026-07-02**, at **$500k, 2.8 bp**.

**TE definition.** `TE_idx(book)` is the annualised (×√52) standard deviation of the weekly
(W-FRI, compounded) return difference between the book and podAD's **index targets**: podAC's
research vector book on the index/CMT legs (same weights `w`, same 2.8 bp). This is podAD's
"podAC research vector" row. The index target is the same for every variant.

**P0 — pre-flight held-book stop (run before any engine run of a variant).** Compute
`TE_idx` of the variant's **tradable vector** (the held book, no execution) minus the same for
B0's tradable vector. If the rise is **> 0.5 pp**, the variant changes the held book beyond
tolerance, so it would be a charged arm. **STOP**: it is not run through the engine and no
Sharpe or CAGR is computed for it. Only the TE numbers are reported.

A variant that clears P0 is **ADOPTED** only if all of these hold:

| # | check | threshold |
|---|---|---|
| G1 | OOS E2 gap shrinks: \|gap(B0)\| − \|gap(variant)\| on the engine runs; gap = e2e CAGR − vector CAGR of the variant's own held book on its own bars (podAD's E2) | **≥ 5 bps/yr** |
| G2 | executed tracking: `TE_idx(variant e2e NAV)` − `TE_idx(B0 e2e NAV)` | **≤ 0.5 pp** |
| G3 | podAD's gate still holds for the variant: E1/E2 \|gap\| ≤ 200, E3 OOS e2e SR ≥ 0.304 (a floor, not a selection), E4 zero denied/rejected/risk/lot skips, V1 no `audit_bars` FAIL on its listings (2009+), V2 stale-fill share ≤ 1% | all |

**Order.** A is the primary routing variant. A′ is adopted only if A is **not** adopted, whether A
was stopped at P0, failed G1–G3, or was voided by V1. B is judged independently of A/A′. If both
A (or A′) and B are adopted, the pod recommends both separately and does **not** combine them:
a combined variant was not pre-registered.

## Report-only

* Per-leg fill slippage against the day's close (podAD's `fills_by_leg`, bps of book per year)
  at **$100k / $500k / $10M**, OOS, for every variant that ran.
* **Per-fold** e2e SR and tradable-vector SR on podAC's five folds.
* **2× cost** (5.6 bp) at $500k: E2 gap and OOS e2e SR.
* Full span (E1), pinned to B0's full start **2009-06-04** for every variant.
* sₘ series stats (median, 5–95%, min/max), and P0's held-book TE numbers for every variant.
* `TE_idx` at daily frequency, and TE of the variant's e2e NAV against B0's e2e NAV (weekly).
* B0 re-run vs podAD's published −21.2 / 0.657 (the engine drift from #745/#755).

## Charge

**0 new alpha trials.** Family `pension_rebal` stays at k = 3, and no ledger row is written or
promoted. The weights, signal, markets, windows, cost and capital are podAC's and podAD's. The
variants change only which listing carries the CA leg and when the fills happen. A variant that
changes the held book beyond the TE tolerance is stopped at P0 and never run.

## Run

```bash
uv run python research/pods/podAK_dm4_ca_liquidity/eval.py --synthetic   # offline controls
FORNAX_DIR=workspace/zc/pods-run-podAK scripts/pod_fleet.sh deploy
FORNAX_DIR=workspace/zc/pods-run-podAK scripts/pod_fleet.sh run podAK_dm4_ca_liquidity   # dump
rsync -a chi-chenheng:workspace/zc/pods-run-podAK/research/pods/podAK_dm4_ca_liquidity/exec_inputs/ \
  research/pods/podAK_dm4_ca_liquidity/exec_inputs/
uv run python research/pods/podAK_dm4_ca_liquidity/eval.py --gate        # local engine runs
```

## Run log (appended after pre-registration)

## Results (`results_ca_liquidity.json`)
