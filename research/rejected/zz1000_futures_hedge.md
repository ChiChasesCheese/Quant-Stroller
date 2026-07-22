# REJECTED — zz1000 microcap sleeve + REAL IF/IC/IM index-futures hedge (market-neutral book)

**Date:** 2026-07-22   **Ticket:** qs-9zt
**Script:** `research/zz1000_futures_hedge_e2e.py` (+ `research/paper_track/zz1000_futures_hedge/results.json`)
**Ledger family:** `cn_zz1000_futures_hedge` (`research/ledger/`)
**Verdict:** REJECT (research gate) on all four hedge instruments, cumulative n_trials=5. Execution
gate (`book_e2e_check`) run to completion on the stock leg (gap −165bps/yr, verdict=ok); does not
change the final call since the research gate already rejects. **NOT CONFIRMED.**

## What we tried

The only route to a deployable market-neutral A-share book off the zz1000 microcap sleeve
(`paper_track_zz1000.py`, frac=0.1, monthly, MarketStructure-enforced — `cn.stock` bans single-name
shorting) is an index-futures short leg. `research/zz1000_hedged.py` took a first pass at this with
a SYNTHETIC cap-weighted CSI1000 proxy and a *guessed* annual basis drag (0/3/6/9%/yr), because at
the time this repo had no real futures price wired through the data layer. This round replaces the
proxy + guess with the REAL continuous-contract close for all three A-share stock-index futures
(`quant.data.crossasset.cn_futures_continuous`, roll + basis/贴水 already embedded in the series —
no more guessing), and routes the result through the project's formal dual-gate machinery instead
of a standalone metric dump:

- **Research gate**: `run_experiment(market="cn.stock", hedge_cols=(MARKET_HEDGE_COL,))` per
  instrument — purged-CV OOS, honest cumulative DSR (real ledger, not a temp dir), and **both**
  CSCV (`probability_of_backtest_overfitting`) and CPCV (`cpcv_pbo`) PBO across the
  `{long_only, IF8888, IC8888, IM8888, synth_eqwt}` sweep. The gated hedge is DOLLAR-NEUTRAL
  (`hedge_book` — short one unit of futures notional per unit gross long, no fitted ratio, no
  peeking — the same pre-registered convention as the confirmed PR #245 guidance-PEAD/IF8888
  precedent).
- **Causal rolling-beta diagnostic**: the deployability-relevant hedge sizing (`rolling_beta_overlay`
  / `beta_decompose`, both pre-existing/unmodified) — beta at day *t* uses only the trailing
  120-day window ending at *t*-1, report-only, never fed into the gated sweep.
- **Execution gate**: `book_e2e_check(market="cn.stock")` on the STOCK LEG through
  `BookNautilusEngine` — this sleeve's stock leg had never run through the *current* whole-book
  e2e gate (only the now-retired `sampled_e2e`, deleted 2026-07-10).

## Result — research gate REJECTs across every instrument, and the sweep itself is ~pure noise

Sample: 2017-12-05 → 2026-06-26 (2075 trading days — this is the first day the frozen sleeve holds
a real book; the score cache runs back to 2014-11 but coverage before ~2017-12 does not clear a
month with a nonzero position).

| book | sharpe (net, absolute) | verdict | dsr_prob (n_trials_eff=5, real ledger) | net exposure | dollar-neutral realized beta | rolling-beta hedged Sharpe (diagnostic) | rolling-beta residual beta | instrument history |
|---|--:|---|--:|--:|--:|--:|--:|---|
| long_only | 0.659 | REJECT | 0.480 | 0.95 | n/a | n/a | n/a | n/a |
| IF8888 (CSI300) | 0.560 | REJECT | 0.420 | 0.00 | −0.089 | 0.783 | +0.000 | 2017-12-06 → 2074d |
| IC8888 (CSI500) | 0.283 | REJECT | 0.217 | 0.00 | −0.161 | 1.124 | −0.007 | 2017-12-06 → 2074d |
| IM8888 (CSI1000) | 0.564 | REJECT | 0.295 | 0.00 | −0.198 | 1.173 | +0.008 | **2022-07-26 → 949d only** |
| synth_eqwt | 0.707 | REJECT | 0.462 | 0.00 | −0.067 | 1.696 | −0.000 | 2017-12-06 → 2074d |

`dsr_prob` is the FINAL, honest cumulative figure: every config's DSR is charged against
`n_trials_effective=5` (itself + the other four, summed from the real, committed
`research/ledger/cn_zz1000_futures_hedge_*.parquet` — not a temp dir; family_history sums every
row's `n_trials` for the family, so all five configs converge on the same honest count once all
five are on record). `net_exposure` is dollar exposure by construction: 0.95 gross long, unhedged,
for the baseline; exactly 0.00 for every dollar-neutral hedge (`hedge_book` shorts exactly the
book's own gross long each date).

**CSCV PBO = 0.913** (n_splits=12) · **CPCV PBO = 0.867** (n_splits=15, n_paths=5) — both far above
the ~0.5 "pure luck" line. The sweep cannot honestly claim ANY instrument is "the best hedge" —
whichever one looks best in-sample is overwhelmingly likely to reverse out-of-sample. This is the
same trap the ticket named up front ("never full-sample, this is the exact trap the v0.4 audit
flagged") showing up one level higher: not just the hedge *ratio*, but the hedge *instrument choice*
itself is not statistically distinguishable from noise on this sample.

Absolute Sharpes here (0.28–0.71) are the raw net-of-cost book return, not the "excess vs
equal-weight" framing used elsewhere for this sleeve — the vectorized research-gate engine only
knows weights × price returns, it has no benchmark-relative concept unless one is explicitly built
in. Do not directly compare these numbers to the "1.39 @ 10bps excess" figure quoted elsewhere; see
the honesty note below on what that figure actually means today.

## The causal rolling-beta hedge does hit its own acceptance bar — but that isn't the gated number

The ticket's actual ask — "size the hedge by the book's causal rolling beta, target realized net
beta ≈ 0" — **is met by construction**: residual beta after the rolling-beta overlay is
+0.000 / −0.007 / +0.008 / −0.000 across the four instruments, essentially zero, vs. −0.067 to
−0.198 for the naive 1:1 dollar-neutral hedge (which systematically over-hedges — the book's true
beta to every index tested is measurably below 1, consistent with this being a microcap sleeve).
The rolling-beta hedged Sharpes are also visibly higher (0.78–1.70) than the dollar-neutral hedged
Sharpes (0.28–0.71).

**This number is not gated.** It is computed post-hoc on realized returns exactly as
`rolling_beta_overlay`'s docstring describes ("report-only") — it never passed through
`run_experiment`'s purged-CV/DSR/PBO battery on its own return stream. Quoting the 1.696
(synth_eqwt) figure as "the real result" would be exactly the kind of un-gated cherry-pick this
project's honesty discipline exists to prevent. It is reported here as a **methodology
confirmation** (the causal-rolling-beta hedge machinery works and is well-sized), not as a
confirmed Sharpe.

## Execution gate (book_e2e, stock leg only) — passes, but cannot rescue the verdict

`book_e2e_check(market="cn.stock")` run to completion on all 1951 distinct codes the sleeve ever
held (2017-12 → 2026-06, all 1951/1951 priced), against `BookNautilusEngine` at the propshop's
$0.5M starting balance:

| metric | value |
|---|--:|
| vectorized book CAGR | +5.48% |
| whole-book e2e CAGR | +3.83% |
| gap | **−165 bps/yr** |
| verdict | **ok** (within the 200bps/yr warn threshold) |

This is the first time this sleeve's stock leg has cleared the *current* whole-book e2e gate — only
the now-retired `sampled_e2e` (deleted 2026-07-10) had run it before. −165bps/yr is a real,
moderate execution cost (integer-share/board-lot truncation + real fills at $0.5M AUM on ~100-name
monthly rebalances), well inside the tolerance band.

The futures leg is a single, deep-liquidity continuous contract with basis/roll already embedded in
its close series; it is **not** itself replayed through `BookNautilusEngine` — no `cn.futures`
`instrument_spec` / cost model exists in this repo yet — so its P&L is charged as a realized-return
overlay on the e2e-verified stock stream (causal rolling-beta hedge, IM8888 — the best-available
history ≥250d instrument):

| | Sharpe |
|---|--:|
| combined book, no futures commission | 0.820 |
| combined book, +1bp/roll CFFEX-scale futures commission | 0.803 |

This 0.82 number looks respectable on its face, but it is built from the SAME un-gated,
report-only rolling-beta overlay flagged above — it never passed its own DSR/PBO battery, and it
sits on top of a book_e2e path that itself only covers the stock leg. It is evidence the *pipeline
runs correctly end to end*, not a confirmed Sharpe.

**This gate cannot rescue the verdict.** The research gate already REJECTs every dollar-neutral
hedge configuration (the pre-registered, honestly-gated comparison) before execution realism is
even considered; a clean execution gate on a rejected research candidate stays rejected.

## Why — consistent with, and reinforcing, the project's own prior finding

This is not a new discovery in isolation. `docs/research-log.md`'s "zz1000 的诚实更正"
(2026-07-04) already found that a *synthetic-proxy* market-neutral version of this same sleeve
"被 IM 贴水杀" — Sharpe 0.75 at an assumed 0% basis collapsing to negative under a realistic ~6%/yr
basis assumption. This round replaces the guessed basis with the REAL futures price (which already
embeds the true roll/basis, no assumption needed) and routes through the formal PBO/DSR machinery
instead of a standalone script, and lands on the same conclusion from independent evidence: the
hedge does not produce a statistically defensible market-neutral edge. It is also consistent with
the later, more decisive finding (`docs/research-log.md`, 2026-07-12) that the zz1000 sleeve's
long-only edge is itself almost entirely a size-premium risk exposure, not stock-selection skill —
hedging out the market factor from a book that is mostly a *different*, un-hedged risk factor
(size) was never likely to leave much behind.

## Honesty note on the "1.39 @ 10bps excess" figure quoted in project memory

The MEMORY.md note `project_alpha_zoo_cn` ("zz1000 微盘月频 sleeve 两闸 confirmed(1.39@10bps 超额)")
predates two corrections already on record in `docs/research-log.md`: (1) 2026-07-04, the 1.39
figure is a **window artifact** avoiding the 2015 microcap crash (full-sample excess ≈ 0); (2)
2026-07-12, the sleeve's edge is attributed almost entirely to a **non-linear size risk premium**,
not stock-picking skill. Both predate this ticket and are the authoritative current state — this
REJECT is consistent with, not in tension with, that record.

## When it would be worth revisiting

- **Not with this sleeve.** The zz1000 microcap long leg itself is regime-dependent and largely a
  size bet (see above); hedging its market beta does not fix that.
- **A genuinely idiosyncratic (non-size) A-share cross-sectional signal**, hedged the same way
  (real IF/IC/IM continuous contracts + causal rolling beta — the machinery built here is reusable
  as-is), is the shape worth re-testing this pipeline against.
- **IM8888 (the economically "right" match for a zz1000/CSI1000 book) only has ~4 years of real
  futures history (2022-07-25+, 949 observations)** — any future test using it alone will be
  MinTRL-constrained for years yet; IF/IC have much deeper history (2010-04 / 2015-04) but are a
  mismatched hedge for a microcap book (large/mid-cap indices).
