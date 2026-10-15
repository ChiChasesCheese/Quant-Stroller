# pod AM — DM4 book currency accounting: is the FX P&L inside the confirmed numbers? (qs-2ytu.25)

Ticket `qs-2ytu.25` (fleet epic `qs-2ytu`), follow-up of `qs-2ytu.24` (podAL, #763, NO-ADOPT; the
deployable spec stays podAK's variant A). Family **`pension_rebal`** stays at **k = 3**. This pod
is a **0-alpha-trial measurement audit** of the confirmed DM4 book (podAC #748 research, podAD #751
execution, podAK #758 CA routing). It calls no `run_experiment`, adds no alpha arm and writes no
ledger row.

> **This file is the pre-registration. It is committed and pushed before any real-data number of
> this pod is computed.** After the run only the "Run log" and "Results" sections are appended.
> Nothing above them changes: not the question, the variants, the criteria, the windows, the
> capital or the cost.

## The question

podAL reported the unhedged CAD residual of podAK's variant A, `w_CA_EQ + s^CA·w_CA_BOND`
(≈ 15% NAV while the CA sleeve is open), and its FX P&L: OOS −8.4 bps/yr, vol 49.8 bps, own weekly
TE 0.49 pp. That is larger than the whole remaining fill gap (−2.3 bps/yr at $500k). podAL computed
it with a separate function (`fx_residual`), outside the engine run. So: do `BookNautilusEngine` /
`book_e2e_check` price the ISF/IGLS (GBP), XIU/XBB (CAD) and DBXD/EXHC (EUR) legs **translated into
the USD book**, or in local units? If local, the confirmed numbers leave out FX P&L. That would be a
measurement defect in a CONFIRMED book.

## Step 1: what the code does (read before writing this file)

**The engine is currency-naive. The pods translate into USD before the engine sees a bar.**

| where | what it does |
|---|---|
| `src/quant/backtest/nautilus_engine.py:465` (`_equity_from_spec`, reached from `:519` for `us.stock`) | every `us.stock` instrument is built with `currency=USD`. There is no per-market currency. |
| `src/quant/backtest/book_engine.py:648`, `:866-876` | `BookNautilusEngine` builds one such instrument per column and one venue account whose base currency is the instruments' quote currency (USD). It sizes and marks every leg at the bar prices it is given. It has no FX line and no FX conversion. |
| `src/quant/experiment/book_e2e.py:177-188` | `book_e2e_check`'s vector side is `vector_book_cagr` on the close of **the same bars**. Both paths see the same prices, so E1/E2 compare like with like whatever unit the bars are in. |
| `research/pods/podAD_pension_exec/instruments.py:56-61` | `VENUE_CCY`: LSE → `FOREX/USDGBP`, TO → `FOREX/USDCAD`, XETRA → `FOREX/USDEUR`, all "local units per USD" (the raw SOT series). |
| `research/pods/podAD_pension_exec/instruments.py:131-159` (`to_usd_bars`) | GBX ÷ 100 where it applies, then **O/H/L/C ÷ FX** carried to the listing's own date (`:151-153`). The result is a USD-priced bar. |
| `research/pods/podAD_pension_exec/eval.py:151`, `podAK_dm4_ca_liquidity/eval.py:136`, `podAL_dm4_de_bond/eval.py:157` | every dump of the lineage writes `to_usd_bars(raw, ex)` to `exec_inputs/bars.parquet`. That is the only bar set the engine runs on. |

A spot check on podAL's committed-run dump (fornax `pods-run-podAL/.../exec_inputs`, rsynced
read-only): for TO/XBB and XETRA/EXHC, `usd_close × FX(date) / local_close` is exactly 1.0 on every
row. USDCAD has a median of 1.236 and USDEUR 0.859, so the units are local per USD, as declared.

**Finding (to be pinned by the probe): FX is IN.** Each non-USD leg is a USD position, marked at
`local / FX`. Its USD P&L therefore includes the currency move on its full notional (long legs are
long the currency, short legs short). A sleeve's net FX exposure is the sum of its signed local
notionals. For the UK and DE sleeves that is 0 by weight, plus intra-window drift. For podAK's A
it is the `(1 − s^CA)·¼` CAD residual. podAL's `fx_residual` is therefore a **decomposition of P&L
that is already inside** the engine NAV, E1/E2 and executed SR. It is not a missing term.

Two consequences, stated before the numbers:

* The engine translates nothing. FX is in only because every pod in this lineage routes bars through
  `to_usd_bars`. A future pod that feeds local bars to `book_e2e_check` would silently drop FX, and
  nothing in `src/` would object. That is a latent footgun, but not a defect in the confirmed book.
  It is reported as a proposal, not as a `bug` ticket. ADR-0012 allows a bug ticket only once a
  probe is red, and the probe below is expected green.
* The engine's convention is the **net-converted** funding model: USD is converted at each trade,
  so every leg carries FX on its full notional. An IB-style account that leaves the CAD legs on a
  CAD balance (an auto CAD loan for the long, CAD proceeds from the short) would carry ~0 net CAD,
  which is economically a forward hedge. The "unhedged vs hedged" comparison below is therefore
  also a statement about how the account should be funded.

## Step 1 deliverable: the probe (ADR-0012)

`tests/probes/test_qs_2ytu_25.py`. A synthetic CA sleeve: long XIU-like at ¼ NAV, short XBB-like
at `s·¼` NAV (s = 0.4), with flat local prices and a step in USDCAD. Fees are 0.

* **Claim** (a regression guard, expected green, so **no xfail**): podAD's `to_usd_bars` followed by
  `book_e2e_check` / `BookNautilusEngine` books the residual's FX P&L. Both the e2e NAV and the vector
  return equal `net × r_CAD` within 2% of it.
* **Positive control**: the same comparator, given the **local** (untranslated) bars, must report
  that FX is out (booked ≈ 0). This shows that a green claim means "FX is booked", not "the
  comparator cannot see FX".

If the claim were red, that would be a measurement defect. The `bug` ticket would then be opened
citing the red probe, and step 2 would apply translation in this pod's data prep. Pre-registered
contingency: no engine refactor in this pod.

## Step 2: re-gate the deployable spec with FX in, and the hedge rule

**Book.** The deployable spec is podAL's A0 (= podAK's variant A). It uses podAC's weight panel
(receipt OOS net SR ≈ 0.746), podAD's listings with CA_EQ = TO/XIU and CA_BOND = TO/XBB × s^CA_m
(podAK's rule and code), DE_BOND = XETRA/EXHC unscaled, union carry, `rebalance_on=None`, lot 1 and
`BookNautilusEngine(leverage=2.0)` via `book_e2e_check(market="us.stock", fee_bps=2.8)`. The
headline is $500k with diagnostics at $100k and $10M. The OOS window is podAC's scored
**2011-05-10 → 2026-07-02** and the full span runs from **2009-06-04**. The code reuses podAL's
`build_variant` / podAK's `run_engine` unchanged.

**Inputs.** A fresh fornax dump made with podAL's dump recipe, unchanged, plus `FOREX/USDGBP` (the
translation series of the LSE legs, which podAL did not dump). It contains no other new series.

### Variants (fixed here; nothing else is run)

| id | bars | weights | role |
|---|---|---|---|
| **FXIN** | USD bars (`to_usd_bars`), as confirmed | A0 | the spec, re-gated. It is the same measurement as podAL's A0, so it must reproduce podAL's A0 receipt (E2 −2.31, E1 +0.43, OOS e2e SR 0.703) |
| **FXOUT** | **local-unit** bars: every non-US listing's USD OHLC × the same FX on the listing's own date (an exact inverse of `to_usd_bars`), then union carry | A0 | the counterfactual "FX out", for report and criterion T only. It is what the engine would have measured if FX had been left out |
| **H** | FXIN's bars + one hedge line `CADH` | A0, plus `w_CADH,t = −(w_CA_EQ,t + w_CA_BOND,t)` (after s^CA) | the residual, forward-hedged |

**The hedge line `CADH` (fixed here).** It is a USD-priced line whose price is the USD value of
1,000 CAD, `1000 / USDCAD`. USDCAD is carried to each union date (the last print at or before it),
and OHLC = that close. It sits on A0's union index, so the union, the annualisation and every other
leg's bars stay exactly A0's. Volume is set to 1e9 units, because FX depth is not modelled: a ≤ $1.5M
FX ticket does not move G10 spot. It pays the book's 2.8 bp one-way like every other leg.
`book_e2e_check` takes one rate, and a real CAD forward costs ~0.1–0.5 bp, so this is conservative.
Its weight changes only on rows where the CA sleeve changes, so it adds no trade dates. The hedge
covers the residual **at entry**. Drift inside the 5-session window is not re-hedged, as for every
other leg (`rebalance_on=None`). **Not modelled**: forward points (the USD−CAD short-rate
differential). The book models cash yield 0 everywhere, so the carry is left out on both sides. It is
bounded in the report from time-averaged |net CAD| × a stated rate-differential range, as an
estimate, not a measured number.

### Criteria for the spec re-gate (FXIN, $500k): a "flip" is any of these failing

These are re-applied unchanged from podAD's pre-registration (the confirmed gate). Only **T** is added
for the FX question, and it reuses the lineage's 0.5 pp TE tolerance (podAK P0/G2, podAL P0/G2).

| # | check | threshold | source |
|---|---|---|---|
| E1 | \|e2e CAGR − vector CAGR\| on the same tradable bars, full span (2009-06-04 →) | ≤ 200 bps/yr | podAD |
| E2 | the same, OOS 2011-05-10 → 2026-07-02 | ≤ 200 bps/yr | podAD |
| E3 | OOS e2e net Sharpe (engine NAV, realised annualisation) | ≥ 0.304 | podAD |
| E4 | denied/rejected orders, risk denials, `lot` skips (full + OOS) | all 0 | podAD |
| V1 | no `audit_bars` FAIL on any listing (2009+) | no FAIL | podAD |
| V2 | fills on a carried (stale) bar | ≤ 1% | podAD |
| **T** | `TE_idx(FXIN e2e) − TE_idx(FXOUT e2e)`, weekly, OOS. `TE_idx` is podAK's: annualised (×√52) std of the weekly W-FRI return difference to the index targets (podAC's research vector on the local-currency index/CMT legs, same weights, 2.8 bp) | ≤ **+0.5 pp** | lineage tolerance |

T asks whether the FX layer alone (translation plus the CAD residual) moves executed tracking to the
FX-free index targets by more than every held-book change in this lineage was allowed to. podAK's
G2 measured A against B0 with both FX-in, so it never isolated FX.

**Adoption.** If E1–E4, V1, V2 and T all hold, **PASS-unchanged**: the spec stands and the confirmed
status is untouched. If any of them fails, **FLIP ⇒ DM4 confirmation re-opened**: the PM decides. If
the dump cannot read USDGBP / USDCAD / USDEUR for the window, the verdict is **DATA-BLOCKED**.

### The execution rule: unhedged vs forward-hedged residual (H vs FXIN, $500k OOS)

This is judged separately from the re-gate. It recommends how to hold the residual. It never
changes the confirmed status, and it is never selected on Sharpe or CAGR.

| # | check | threshold |
|---|---|---|
| H1 | hedging reduces executed tracking: `TE_idx(H e2e) − TE_idx(FXIN e2e)` | ≤ **−0.05 pp** (the smallest TE move this lineage reported as a held-book change: podAK's A, +0.05 pp) |
| H2 | the hedge does not cost execution: \|E2 gap(H)\| − \|E2 gap(FXIN)\| | ≤ **+2 bps/yr** (podAL's G1 materiality scale) |
| H3 | podAD's gate holds for H: E1/E2 ≤ 200, E3 ≥ 0.304, E4 all 0, V2 ≤ 1% | all |

If all hold, **HEDGE**: forward-hedge (or CAD-fund) the residual. Otherwise **HOLD-UNHEDGED**, with
the failed check named.

## Report-only

* FXIN vs FXOUT at $100k / $500k / $10M plus 2× cost at $500k, for full and OOS: E1/E2 gap, e2e and
  vector CAGR and SR, TE_idx, max DD. **The FX P&L inside the engine** is e2e CAGR(FXIN) −
  e2e CAGR(FXOUT), split into the CAD residual (podAL's `fx_residual`, recomputed) and the rest
  (GBP/EUR translation of the FX-neutral sleeves' drift and P&L).
* H at every tier: the gap, SR, TE_idx, the hedge line's fills and turnover, and
  e2e CAGR(FXIN) − e2e CAGR(H) against podAL's residual P&L (a consistency check).
* Per-fold e2e SR (podAC's folds) for FXIN, FXOUT and H.
* The forward-points bound for H.

## Charge

**0 new alpha trials.** Family `pension_rebal` stays at k = 3, and no ledger row is written or
promoted. FXIN is the confirmed spec re-measured. FXOUT is a counterfactual measurement. H changes
only the currency exposure, moving it towards the FX-free research targets. It is an execution rule,
not an alpha arm.

## Run

```bash
uv run python research/pods/podAM_dm4_fx/eval.py --synthetic   # offline controls
FORNAX_DIR=workspace/zc/pods-run-podAM scripts/pod_fleet.sh deploy
FORNAX_DIR=workspace/zc/pods-run-podAM scripts/pod_fleet.sh run podAM_dm4_fx   # dump
rsync -a chi-chenheng:workspace/zc/pods-run-podAM/research/pods/podAM_dm4_fx/exec_inputs/ \
  research/pods/podAM_dm4_fx/exec_inputs/
uv run python research/pods/podAM_dm4_fx/eval.py --gate        # local engine runs
```

## Run log (appended after pre-registration)

- **Pre-registration**: this README was committed at 66425ea5 and pushed to origin before any
  real-data number of this pod existed. The probe, `eval.py` and `results_synthetic.json`
  (`controls_ok = true`) followed at d051f1fb. They were pushed to origin and deployed to the
  fornax private ref before the dump. The synthetic controls checked three things:
  - **Hedge unit**: on the probe's sleeve, the unhedged NAV books −0.9375% (exactly net × r_CAD).
    `CADH` at −net cuts that to −0.0025%, which is lot rounding.
  - `to_local_bars` inverts `to_usd_bars` to within 2e-16.
  - The FXIN / FXOUT / H pipeline runs end to end.
- **Probe**: `tests/probes/test_qs_2ytu_25.py` is **green** on main. On translated bars the e2e
  NAV books 1.000 of net × r_CAD, and |e2e − vector| is 0.0 bps. The positive control, on local
  bars, books 0.000. FX is in, so no `bug` ticket was opened (ADR-0012).
- **Dump** (fornax, 2026-10-15 13:36 UTC, `pod_fleet.sh run`, @d051f1fb, under a minute). It
  used podAL's recipe unchanged, plus `FOREX/USDGBP`. The weight receipt was research OOS net SR
  **0.7459**, the same as every receipt in the lineage. `audit_bars` (2009+) found no FAIL; the
  usual WARN `quote_bounce` showed up on SPY, XIU, XBB, XSB, EXHC and EXHD. All three FX series
  were present, with 0 missing rows on any listing.
- **Gate** (local, repo-pinned nautilus-trader, about 1 s per engine run, 24 runs). It ran
  **once** on the pre-registered code, and nothing was changed afterwards.

## Results (`results_fx_audit.json`)

**Verdict: PASS-unchanged.** FX is **in** the confirmed numbers. The engine itself does no
currency conversion. Every bar the lineage fed it was already USD (`to_usd_bars`), and so every
non-USD leg's USD P&L includes its currency move. No criterion flips, so the spec stands and DM4
stays confirmed. **Execution rule: HEDGE.** Forward-hedge, or CAD-fund, the CAD residual. All of
H1–H3 pass. The trial charge is 0 and k stays 3.

**Receipts.** FXIN reproduces podAL's A0 exactly: E2 −2.31, E1 +0.43, OOS e2e SR 0.703. The FXOUT
reconstruction reproduces the dumped local closes of XBB, XSB, EXHC and EXHD to within 2e-16.

### The re-gate (FXIN, $500k) — the confirmed criteria with FX in

| # | measured | threshold | |
|---|---|---|---|
| E1 | full 2009-06-04 → 2026-07-02: gap **+0.4** bps/yr | ≤ 200 | ✓ |
| E2 | OOS 2011-05-10 → 2026-07-02: gap **−2.3** bps/yr | ≤ 200 | ✓ |
| E3 | OOS e2e SR **0.703** | ≥ 0.304 | ✓ |
| E4 | denied, rejected, risk and lot skips: 0 (full + OOS) | all 0 | ✓ |
| V1 | `audit_bars` 2009+: no FAIL | no FAIL | ✓ |
| V2 | stale fills 8 / 3,965 full (0.20%), 7 / 3,513 OOS | ≤ 1% | ✓ |
| **T** | TE_idx FXIN 0.956% − FXOUT 0.886% = **+0.07 pp** | ≤ +0.5 pp | ✓ |

### FX in vs FX out, per capital tier

FX in is the confirmed measurement. FX out is the counterfactual "the engine priced local units".
All values are bps/yr, OOS unless marked; TE is weekly TE_idx.

| tier | FXIN E2 / E1 | FXIN SR | FXIN TE | FXOUT E2 / E1 | FXOUT SR | FXOUT TE | e2e CAGR FXIN − FXOUT |
|---|---|---|---|---|---|---|---|
| $100k | −2.0 / +0.7 | 0.704 | 0.96% | −4.5 / −1.2 | 0.739 | 0.89% | −7.4 |
| **$500k** | **−2.3 / +0.4** | **0.703** | **0.96%** | −5.1 / −2.0 | 0.737 | 0.89% | **−7.0** |
| $10M | −18.7 / −18.1 | 0.677 | 0.96% | −26.0 / −26.6 | 0.703 | 0.89% | −2.5 |
| $500k, 2× cost | −2.1 / +0.7 | 0.497 | 0.95% | −4.7 / −1.6 | 0.524 | 0.88% | −7.1 |

**The FX P&L inside the engine.** On the held book (vector), FX costs **−9.8 bps/yr** OOS
(−10.8 full). Of that, **−8.4** is the CAD residual: podAL's `fx_residual`, recomputed here and
identical (vol 49.8 bps, own TE 0.49 pp, folds +21.5 / −15.3 / −55.3 / +13.3 / −5.9). The other
~−1.5 is GBP and EUR translation of the FX-neutral sleeves' intra-window drift and P&L. Their net
weight is exactly 0 on every row. The e2e difference (−7.0 at $500k) is smaller than the vector
one, because local-unit bars also change fill granularity: FXOUT's own E2 gap is −5.1. **If the
engine had priced local units, the confirmed SR would have read ~0.03 higher (0.737 against
0.703).** It never did. Per-fold e2e SR at $500k, FXIN against FXOUT: 1.52/1.52, 0.78/0.83,
0.42/0.51, 0.30/0.29, 0.29/0.32.

### Unhedged vs forward-hedged CAD residual (execution rule, $500k OOS)

| # | measured | threshold | |
|---|---|---|---|
| H1 | TE_idx H 0.893% − FXIN 0.956% = **−0.063 pp** | ≤ −0.05 pp | ✓ |
| H2 | \|E2 gap\| H 2.32 − FXIN 2.31 = **+0.01** bps/yr | ≤ +2 | ✓ |
| H3 | H: E1 +0.2, E2 −2.3, E3 SR 0.723, E4 0, V2 6 / 3,896 | podAD's | ✓ |

| run | FXIN (unhedged) | H (hedged) |
|---|---|---|
| OOS e2e SR, 2.8 / 5.6 bp | 0.703 / 0.497 | 0.723 / 0.493 |
| e2e CAGR | 4.13% | 4.13% (−0.5 bps/yr) |
| E2 gap at $100k / $500k / $10M | −2.0 / −2.3 / −18.7 | −1.6 / −2.3 / −18.7 |
| TE_idx (weekly) | 0.96% | 0.89% |
| max DD (e2e) | −9.6% | −9.2% |
| per-fold e2e SR | 1.52 / 0.78 / 0.42 / 0.30 / 0.29 | 1.52 / 0.82 / 0.49 / 0.27 / 0.29 |
| per-fold e2e SR at 2× cost | 1.35 / 0.56 / 0.25 / 0.09 / −0.08 | 1.33 / 0.57 / 0.30 / 0.03 / −0.12 |

**Reading it honestly.**

* The hedge removes the residual's −8.4 bps/yr. At the pre-registered 2.8 bp it then pays about
  the same back in fees: `CADH` turns over 3.55× NAV a year, because the CA sleeve opens and
  closes every month. Net CAGR is flat (−0.5 bps/yr), and at 2× cost the hedge loses 10.6 bps/yr.
  2.8 bp is an equity-ETF rate. A real CAD forward or spot costs ~0.1–0.5 bp, i.e. 0.4–1.8 bps/yr
  on that turnover. The economic cost of the hedge is therefore small.
* The +0.02 SR is **not edge**. It comes from removing a residual whose mean is noise (t ≈ −0.65)
  and whose vol is ~50 bps. The breakeven (0.641) and k = 3 are unchanged, and the sizing guidance
  (late folds ~0.3, 2× cost ≤ 0.1) does not move.
* **The cheapest way to hedge is account funding, not a trade.** In an IB-style USD account, do
  not convert USD to buy XIU. Let the long run a CAD debit, and let the XBB short's CAD proceeds
  offset it. The net CAD exposure is then ~0 with no FX ticket. Its cost is the CAD-vs-USD
  financing carry, which this book does not model (cash yield 0 throughout). Bound: the
  time-averaged |net CAD| of 3.5% NAV × an assumed |rate differential| ≤ 1.75 pp gives **≤ 6.1
  bps/yr**, of either sign. This is an estimate, not a measured series.

### Death cause / status

None. This is a measurement audit with 0 trials and no ledger row. **The spec is unchanged:**
podAK's variant A, as tabled in podAL, stays confirmed, and its numbers already include FX. Added
to the spec is an **execution rule**: hold the CAD residual `(1 − s^CA)·¼` NAV hedged, by CAD
funding or a rolled forward, while the CA sleeve is open. Decay-watch numbers with the rule: OOS
e2e SR 0.723, E2 −2.3, TE_idx 0.89%. The headline number to watch stays the unhedged 0.703, until
the live account actually funds in CAD.

No `bug` ticket was filed: the probe is green.

### Next

1. **Footgun (src, proposal only, not filed as a bug).** `BookNautilusEngine` and `book_e2e_check`
   are currency-naive. A non-US listing fed in local units drops FX silently. The guard would be a
   `currency` field on `instrument_spec` / market yaml, plus a check in `book_e2e_check` that
   every column's quote currency equals the account currency. Until then, the pattern to copy is
   podAD's `to_usd_bars`.
2. Measuring the hedge at a realistic FX cost needs a per-column fee override. Today
   `book_e2e_check(fee_bps=…)` applies one explicit rate to every column, and per-column rates
   only come from per-market yaml fees, which a `us.stock` FX line does not have.
   `BookNautilusEngine` here takes one `commission_bps`, although the share ledger beneath it
   already accepts a mapping. The change is small, but it is a src change. Report-only: it would
   not move any criterion.
