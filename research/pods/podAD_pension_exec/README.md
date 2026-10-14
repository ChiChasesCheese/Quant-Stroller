# pod AD — execution gate for podAC's pooled DM4 month-end equity/bond book (qs-2ytu.15)

Ticket `qs-2ytu.15` (fleet epic `qs-2ytu`), follow-up of `qs-2ytu.14` (podAC, #748). Family
**`pension_rebal`**, which stays at **k = 3**. This pod is an **execution measurement with 0 alpha
trials** (charter exemption). It does not re-fit anything, adds no arm and writes no ledger row.

> **This file is the pre-registration. It is committed before any real-data run of `eval.py`.**
> The instrument study (`instrument_study.py` → `results_instrument_study.json`) ran first and read
> prices only: no weight, signal or P&L was built. After the run only the "Run log" and "Results"
> sections are appended. Nothing above them changes: not the instruments, the windows, the
> thresholds, the capital or the cost.

## What is measured

podAC passed the research gate on research legs that cannot be traded: total-return indices and
constant-maturity bond returns rebuilt from yields. Its verdict was research PASS, NOT confirmed
(OOS net SR 0.745, DSR p 0.981 at k = 3, 15.2y; folds 1.45/0.85/0.56/0.27/0.45). This pod runs
podAC's **exact weight panel** (`breadth.pooled_weights(close, PRIMARY)` on podAC's own research
panel) whole through `BookNautilusEngine` with `quant.experiment.book_e2e.book_e2e_check`, on real
listings, in one USD account. A label note from the ticket: this is a month-end eq/bond
**reversal** book. podAC's "rebalancing" mechanism is unproven, and a live book should be sized to
the late-fold SR (~0.4), not 0.745.

## Data check (step 1, done; also in the ticket notes)

| question | answer |
|---|---|
| index futures + govt bond futures (ES/ZN, Z/Gilt, SXF/CGB, FDAX/Bund) | **None on fornax.** The raw SOT eod zone holds only `US`, `INDX`, `FOREX`, `GBOND`, `CC`, and the only futures under `~/dataset` are `cn_futures`. The futures implementation cannot be tested. |
| US-listed ETFs in the raw SOT | SPY, IEF, IEI, SHY, TLT, EWU, EWC, EWG, … No UK, CA or DE **government bond** ETF is US-listed with history (BWX and IGOV are multi-country; BUNL has 4 rows). |
| local-venue ETFs (LSE / TO / XETRA) | Only in fornax's read-only **EODHD archive** `cn_archive_root()/eodhd/eod`, not in the raw SOT. |
| FX | raw SOT `FOREX/USDGBP`, `USDCAD`, `USDEUR` (local per USD), as in podAC. |

**Declared deviation from the data plane.** The UK, CA and DE legs read the opt-in EODHD archive,
not the raw SOT, because the raw SOT has no local-venue listing and no US-listed single-country
bond ETF exists. Every chosen listing goes through `audit_bars` (validity V1). All eight legs have a
tradable instrument, so this is a **full 8-leg book, not a partial one**.

## Instrument selection (rule fixed before the study ran, commit fe0b0911)

The rule lives in `instruments.CANDIDATES`' docstring. Both legs of a sleeve list on the sleeve's
**own venue**: the venue whose exchange calendar already drives that sleeve's signal day and
window, so a sleeve trades only on days its own market is open. Candidates must be domestic and
have continuous daily prices from before the scored window. Per leg, among candidates with a first
print ≤ 2011-05-10 and ≥ 95% coverage of the research market's sessions, the study picks the
**lowest annualised weekly tracking error to the research leg, in local currency**. Weekly is used
because the book holds five sessions.

| leg | research leg (podAC) | chosen listing | weekly TE | weekly β | median daily notional | headline leg / median day |
|---|---|---|---|---|---|---|
| US_EQ | `INDX/SP500TR` | **US/SPY** | 0.5% | 1.00 | $21.6bn | 0.00× |
| US_BOND | FRED DGS10 CMT 10y | **US/IEF** | 1.4% | 0.88 | $279M | 0.00× |
| UK_EQ | `US/EWU` × USDGBP | **LSE/ISF** (FTSE 100, GBX→GBP) | 4.8% | 0.92 | $29.5M | 0.00× |
| UK_BOND | `GBOND/UK5Y` CMT | **LSE/IGLS** (gilts 0–5y) | 2.4% | 0.42 | $3.7M | 0.03× |
| CA_EQ | `INDX/TRGSPTSE` | **TO/ZCN** (S&P/TSX capped composite) | 1.1% | 1.00 | $0.80M | 0.16× |
| CA_BOND | `GBOND/CA5Y` CMT | **TO/XSB** (short-term universe) | 2.3% | 0.51 | $1.04M | 0.12× |
| DE_EQ | `INDX/GDAXI` | **XETRA/DBXD** (Xtrackers DAX) | 0.6% | 1.00 | $12.7M | 0.01× |
| DE_BOND | `GBOND/DE5Y` CMT | **XETRA/EXHC** (eb.rexx Govt Germany 2.5–5.5y) | 1.1% | 0.72 | **$0.14M** | **0.91×** |

**Fidelity caveats, written before the run.**

* The bond ETFs carry less duration than the research CMT legs (weekly β 0.42–0.88). The tradable
  book therefore takes less bond risk than podAC's book did, and the gap between the research
  vector and the tradable vector (the "instrument basis") can be large. It is reported separately
  and is not execution.
* XSB holds ~30% corporates (Canadian short-term universe). Lowest TE won under the rule; ZFM
  (federal mid) and XGB tracked worse.
* UK_EQ is asynchronous: the research leg is EWU at the NY close, and ISF closes at 16:30 London.
* **Capacity flag.** At $0.5M a leg is $125k. EXHC's median on-exchange Xetra turnover is
  $0.14M a day, so one leg is ~0.9× a median day. ETF primary-market and RFQ liquidity are not in
  EODHD volume. This is reported as a capacity upper bound (F4), not a kill gate (CLAUDE.md).

## The book (inherited, unchanged)

* Weights: podAC's `pooled_weights(close, PRIMARY)` on `build_panel(PRIMARY, "1996-03-01")`, the
  same function and panel as its gate run. **Receipt**: the dump recomputes the research OOS net
  Sharpe from these weights and must reproduce podAC's 0.745.
* Columns are podAC's legs. On the engine each leg is a USD-priced `us.stock` instrument: local
  OHLC ÷ (local per USD) FX on the listing's date, adjusted close (total return), GBX ÷ 100. Each
  sleeve holds both legs in one currency, so it is FX-neutral to first order. FX conversion cost
  is not modelled.
* **Union carry**: every leg is put on the union of all listings' print dates. On a date a
  listing did not print, the bar is carried (OHLC = last close, volume 0) and books 0. podAC's
  union panel does the same, and without it the vector side would drop the return across another
  venue's holiday. A fill on a carried bar would be a fill at a stale price on a closed venue, so
  those fills are counted (V2).
* Engine: `book_e2e_check(market="us.stock", fee_bps=2.8, starting_balance=capital,
  periods_per_year=realised union rate)` with `BookNautilusEngine(leverage=2.0)`, the engine
  default (= Reg-T 50% initial margin; the book's gross is 2.0, net 0). `rebalance_on=None`: the
  engine trades on the rows where the panel changes. Lot 1, shortable, no price limit.
* **Cost: 2.8 bp one-way per leg on both paths**, podAC's research basis (`us.stock` `central`).
  It is not the yaml's 1.0 bp taker fee, so E1/E2 isolate execution, not a cost disagreement. A
  2× (5.6 bp) run is a diagnostic. The $1 IB minimum fee never binds: the smallest leg ticket at
  the headline is ~$125k × 2.8 bp ≈ $35.
* Cash yield 0 on both paths. Short rebate and borrow are not modelled. All eight are large,
  general-collateral ETFs.

## Pass criteria (execution PASS needs all of them)

| # | check | window | threshold |
|---|---|---|---|
| E1 | headline $0.5M, `\|gap\|` = \|e2e CAGR − vector CAGR\| on the same tradable bars | full tradable span (first date all 8 listings print → 2026-07-02) | ≤ **200 bps/yr** (podX / `book_e2e_check` default) |
| E2 | the same | podAC's scored OOS **2011-05-10 → 2026-07-02** | ≤ **200 bps/yr** |
| E3 | the executed book still clears the bar: OOS e2e net Sharpe (engine NAV, realised annualisation) | OOS | ≥ **0.304** (podAC's admission floor, its P4 bar) |
| E4 | the account can hold the book: 0 denied/rejected orders, 0 risk denials, 0 `lot` skips | full + OOS, headline | all 0 |

**Validity** (if either fails the measurement is void, with no verdict): V1 no chosen listing has
an `audit_bars` FAIL (2009+); V2 at most 1% of headline fills land on a carried (stale) bar.

E3 is what makes 200 bps meaningful for a book that earns ~4.6%/yr. A tradable book can pass
E1/E2 (clean execution) yet fail E3 (the listings do not carry the effect). The verdict then names
the instrument basis, not execution, as the cause. The `--synthetic` negative control shows the gate
separates these two cases.

**Report-only**: $100k and $10M diagnostics (granularity), the 2× cost run, the research vector
on the index legs over the same windows, the instrument-basis gap (tradable vector − research
vector), e2e/vector Sharpe, TE, fills/yr, the fill notional, skipped reasons, stale fills and
the e2e max drawdown.

Execution PASS together with podAC's research PASS ⇒ this pod **recommends** confirmed. The PM
decides. The confirmed object would be the ETF implementation above, sized to late-fold SR ~0.4.

## Controls (`--synthetic`, committed `results_synthetic.json`, `controls_ok = true`)

* `positive_control_same`: podAC's synthetic `rebal` world, with each leg's research series as
  its listing on its own market's sessions (the union carry is exercised) ⇒ PASS
  (gap ≈ +1 bp, e2e SR ≈ 2.0).
* `negative_control_noise`: the same weights on independent random-walk listings ⇒ E1/E2 pass,
  **E3 fails alone** ⇒ FAIL.

## Charge

0 new alpha trials. The weights, signal, markets, window and cost are all podAC's. The
instruments were chosen by a price-only rule fixed before the study. No ledger row.

## Run

```bash
uv run python research/pods/podAD_pension_exec/eval.py --synthetic        # offline controls
PYTHONPATH=src ~/miniconda3/envs/zc/bin/python research/pods/podAD_pension_exec/instrument_study.py  # fornax, done
FORNAX_DIR=workspace/zc/pods-run-podAD scripts/pod_fleet.sh deploy
FORNAX_DIR=workspace/zc/pods-run-podAD scripts/pod_fleet.sh run podAD_pension_exec    # fornax dump -> exec_inputs/
rsync -a chi-chenheng:workspace/zc/pods-run-podAD/research/pods/podAD_pension_exec/exec_inputs/ \
  research/pods/podAD_pension_exec/exec_inputs/
uv run python research/pods/podAD_pension_exec/eval.py --gate             # local, repo-pinned nautilus
```

## Run log (appended after pre-registration)

- **Pre-registration** committed at 32ab5550 and pushed (fornax private ref + origin) before the
  dump ran. The instrument study ran at fe0b0911 (prices only).
- **Dump** (fornax, 2026-10-14 01:40 UTC, `pod_fleet.sh run`, @32ab5550, under a minute):
  research panel 7,825 rows, 1996-03-18 → 2026-07-02. **Weight receipt**: research OOS net SR
  from the dumped weights is **0.7459**, against podAC's 0.7452. The 0.0007 difference is
  between a straight slice of the full-path series here and the harness's fold-stitched OOS
  series there, so the weights are podAC's.
- **Gate** (local, repo-pinned nautilus-trader 1.221.0, ~1 s per engine run). It ran once on the
  pre-registered code. After run 1, two report-only fields were added: `fills_by_leg`, the
  per-leg fill slippage against the day's close, to explain where the gap comes from, and
  `per_fold_sharpe_on_podac_folds`. The script was re-run, and every gate number was
  bit-identical (the engine is deterministic). No threshold, instrument, window, capital or cost
  was touched.

## Results (`results_exec_gate.json`)

**Verdict: execution PASS.** E1, E2, E3 and E4 all pass, and so do validity checks V1 and V2.
With podAC's research PASS (#748), this pod **recommends that the PM mark qs-2ytu.14
confirmed**. The confirmed object is the ETF book below, not podAC's index book. The charge
stays at k = 3 (0 new trials), and no ledger row was written.

| # | measured | threshold | result |
|---|---|---|---|
| E1 | full span 2009-06-04 → 2026-07-02 (17.1y), headline $0.5M: vector +4.10% → e2e +3.86%, gap **−24.3 bps/yr** | ≤ 200 | ✓ |
| E2 | OOS 2011-05-10 → 2026-07-02 (15.2y): vector +3.90% → e2e +3.69%, gap **−21.2 bps/yr** | ≤ 200 | ✓ |
| E3 | OOS e2e net Sharpe **0.657** (vol 5.8%, max DD −10.4%) | ≥ 0.304 | ✓ |
| E4 | denied/rejected orders **0**, risk denials 0, `lot` skips 0 (full + OOS) | all 0 | ✓ |
| V1 | `audit_bars` (2009+): no FAIL. WARN `quote_bounce` on SPY (−0.10), XSB (−0.07), EXHC (−0.07) | no FAIL | ✓ |
| V2 | fills on a carried (stale) bar: 12 / 4,339 full (0.28%), 5 / 3,799 OOS (0.13%) | ≤ 1% | ✓ |

### From research book to executed book (OOS, 2.8 bp, $0.5M)

| step | CAGR | net Sharpe | Δ CAGR |
|---|---|---|---|
| podAC research vector (index TR + CMT legs) | +4.50% | 0.746 | — |
| same weights, tradable ETFs, vector | +3.90% | 0.691 | **−60 bps/yr instrument basis** |
| same, through `BookNautilusEngine` | +3.69% | **0.657** | **−21 bps/yr execution** |

The bigger loss is the instrument basis (−60 bps/yr), not execution. The bond ETFs carry less
duration than the 5y/10y CMT legs (pre-registered caveat), and ISF is not EWU. Full span:
research +4.76% / 0.769 → ETF e2e +3.86% / 0.673.

### Where the −21 bps/yr goes (report-only `fills_by_leg`)

Nautilus fills a bar-driven market order against the bar split into O/H/L/C levels at a
quarter of the bar's volume each. An order larger than that walks off the close. Summed over
legs, the fill slippage against the day's close is **20.2 of the 21.2 bps/yr** OOS gap:

| capital | gap (OOS) | slippage sum | ZCN (CA eq) | XSB (CA bond) | EXHC (DE bond) | other 5 legs |
|---|---|---|---|---|---|---|
| $100k | −4.6 | 4.3 | 2.6 | −0.1 | 2.2 | −0.4 |
| **$500k** | **−21.2** | **20.2** | **12.7** | **4.1** | **3.8** | −0.4 |
| $10M | −82.8 | 80.0 | 40.0 | 30.0 | 5.3 | 4.8 |

The gap is therefore a **bar-volume liquidity cost on the thin TSX and Xetra listings**, and it
scales with size. It matches the capacity flag written before the run. EODHD on-exchange volume
leaves out ETF market-maker, RFQ and creation liquidity, so this is conservative. The US, UK and
DE-equity legs cost ~0. Each leg turns over ~6× NAV a year.

### Diagnostics (report-only)

| run | E1 gap | E2 gap | OOS e2e SR | fills/yr |
|---|---|---|---|---|
| $100k | −5.7 | −4.6 | 0.686 | 224 |
| **$500k (headline)** | **−24.3** | **−21.2** | **0.657** | 250 |
| $10M | −83.4 | −82.8 | 0.553 | 324 |
| $500k, 2× cost (5.6 bp) | −21.9 | −19.2 | 0.426 | 249 |

No run had a denied, rejected or lot-skipped order. The engine leverage stayed at the default
2.0, and the gross-2.0 book never hit a margin denial. Median headline fill is $171k, the
smallest $19 (a drift re-size).

### The caveat for sizing: per-fold e2e Sharpe (podAC's folds, headline)

| fold | podAC research | ETF vector | **ETF e2e** | ETF e2e at 2× cost |
|---|---|---|---|---|
| 2011-05 → 2014-05 | 1.45 | 1.46 | **1.44** | 1.25 |
| 2014-05 → 2017-05 | 0.85 | 0.79 | **0.73** | 0.48 |
| 2017-05 → 2020-06 | 0.56 | 0.52 | **0.45** | 0.26 |
| 2020-06 → 2023-06 | 0.27 | 0.22 | **0.21** | −0.03 |
| 2023-06 → 2026-07 | 0.45 | 0.27 | **0.25** | −0.15 |

The decay podAC flagged survives execution, and the instrument basis makes it worse in the
last fold (0.45 → 0.25). **On the deployable book, the late-fold Sharpe is ~0.23, not ~0.4.** At
2× cost the last two folds are ≤ 0. A live book should be sized to ~0.2 and kept on decay watch.
It is not a 0.66 book.

### Death cause / status

Death cause: none (execution PASS). Status: research PASS (#748) + execution PASS ⇒
**recommend confirmed (PM decides)**, as a small, decaying sleeve.

### Next (each a NEW, charged trial in `pension_rebal` unless noted)

1. **Decay monitor** (not a trial): put the ETF book on the papertrack decay watch with a kill
   line at the late-fold SR, since the last two folds are 0.21 / 0.25.
2. **Instrument basis** (−60 bps/yr): duration-match the bond legs (scale bond notional by CMT
   duration / ETF duration, or use IGLT/XGB/EXHD). That changes the held book, so it is a new
   charged arm (k = 4).
3. **Liquidity**: route the CA sleeve through XIU/XBB (deeper TSX books) or split entries over 2
   sessions. Both change fills only and can be measured as 0-trial execution diagnostics.
4. **Futures implementation**: needs international futures data (ES/Z/SXF/FDAX + ZN/Gilt/CGB/Bund),
   which fornax does not have.
