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
