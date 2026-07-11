# REJECTED — Term-structure-gated short-vol carry (`vol_carry_ts`)

**Date:** 2026-07-11  **Branch:** `claude/stoic-carson-46wd2y`
**Family:** `vol_carry_ts`  (Simon-Campasano 2014 "Long Volatility Strategies with VIX Futures")
**Scripts:** `research/vol_carry_ts_e2e.py`
**Code:** `src/quant/alpha/vol_carry.py` (Factors), `src/quant/strategy/vol_carry_ts.py` (Strategy), `tests/test_vol_carry_ts.py` (19 tests, all pass)
**Verdict:** REJECT — six parameter cells, all six ledger-REJECT with negative net Sharpe under any reasonable cost.

## What we tried

Scout inbox 2026-07-10 tier-1 (`research/backlog/strategy-research.md` line 121) proposed
lifting the naked short-vol-carry leg out of the already-PASS `vrp_term_structure` overlay
into its own limited-weight satellite (as a "严格限权卫星"). Data prerequisites (VIX,
VIX3M, VIX9D, VIX6M, VVIX) are committed 2006→today, so Feb-2018 (XIV blow-up) and 2020
(COVID crash) are both in-sample. This routine took the ticket.

### Vehicle

There is no VXX / SVXY OHLC in the local baseline, so we constructed a **synthetic
constant-30-day short-VIX-futures index** by linear interpolation of VIX and VIX3M:

```
F(t, τ=30) = VIX(t) · (33/63) + VIX3M(t) · (30/63)
long_vol_ret(t+1) = pct_change of F(t, 30)
short_vol_ret(t+1) = −long_vol_ret(t+1)     (bounded below at −0.95)
short_vol_index(t) = 100 · Π (1 + short_vol_ret_i)
```

The S&P VIX Short-Term Futures Index (which VXX tracks) uses exactly this
constant-maturity roll of the two nearest futures; VIX3M is itself a 93-cal-day
constant maturity contract, so 30/63 is the correct trading-day interpolant.
SVXY = −0.5x this real-world; XIV was −1x (delisted after Feb 2018).

### Strategy

`VolCarryTS(slope_threshold, vix_max)`: at each bar t we

  1. compute slope(t) = VIX3M(t) / VIX(t)  (>1 = contango; short-vol carry expected positive),
  2. enter a long position on the short-vol vehicle over t+1 when both
       slope(t) > `slope_threshold`  (contango strict enough), AND
       VIX(t)   < `vix_max`         (spot vol is *not* already elevated),
  3. exit otherwise. Never inverted (long/flat only), single-instrument.

Six cells swept: (`slope_threshold`, `vix_max`) ∈ {1.00, 1.02, 1.05} × {20, 25}.
Costs: 10 bps/side baseline (crypto scale, but SVXY-ETP + tight-spread VIX futures
land here for retail) plus a 20 bps/side "2x cost" stress on the base cell.

### Data window

Synthetic short-VIX index: 4 262 days, 2009-09-18 → 2026-07-10 (VIX3M's start-date is
the binding constraint). This covers 2018-02-05 (XIV blow-up), 2020-03 (COVID),
2022 rate-hike bear, 2025 tariff spike. It does *not* cover 2008 GFC — VIX3M did
not exist yet and we do not fabricate a substitute.

## Result — six-of-six REJECT, MaxDD −100%, worst fold −2.13

### Headline table (fee_bps=10, 5-fold OOS via the standard harness)

| cell            | verdict | Sharpe |  MaxDD  | covid_2020 sharpe / total | hike_2022 sharpe / total |
|-----------------|---------|--------|---------|---------------------------|--------------------------|
| s1.00_v20       | REJECT  | −1.59  | −100.0% | −1.70 / −35.8%            | −1.95 / −49.4%           |
| s1.02_v20       | REJECT  | −1.69  | −100.0% | −2.23 / −41.1%            | −1.95 / −49.4%           |
| s1.05_v20       | REJECT  | −1.62  | −100.0% | −1.59 / −12.2%            | −1.95 / −49.4%           |
| s1.00_v25       | REJECT  | **−1.22** | −100.0% | −1.70 / −35.8%            | −1.87 / −74.2%           |
| s1.02_v25       | REJECT  | −1.44  | −100.0% | −2.23 / −41.1%            | −1.87 / −74.2%           |
| s1.05_v25       | REJECT  | −1.42  | −100.0% | −1.59 / −12.2%            | −1.87 / −74.2%           |
| s1.00_v20 (**2x cost**, 20bps) | REJECT | −1.61 | −100.0% | — | — |
| buy-hold short-vol index (benchmark) | — | −0.49 | −100.0% | — | — |

The strategy's headline (**best cell**: s1.00_v25) is Sharpe −1.22. **Buy-and-hold**
the short-vol vehicle is already Sharpe −0.49 with a full drawdown — meaning **the
underlying vehicle is a terminal instrument** (this is what actually happened to
XIV: liquidated Feb 2018 after a single-day −95% loss).

### 5-fold OOS per-fold Sharpe (routine mandate: worst-fold reported)

Base cell s1.00_v20 at fee_bps=10:

  fold 1: **−1.50**   fold 2: **−1.54**   fold 3: **−2.13**   fold 4: **−1.01**   fold 5: **−1.95**
  worst fold: **−2.13**   mean: **−1.63**

No fold is positive. This is not a case where the mean masks a wobbly
distribution — every one of the five OOS chunks bled money. The strategy has
zero worst-fold headroom under any reasonable positioning.

### Parameter stability

Six cells span Sharpe −1.22 to −1.69, i.e. a **~40% relative spread from best
to worst**. Per the routine's rule (≤30% best-vs-neighbour), stability is
formally FAIL on the two most extreme cells — but they're all uniformly bad,
so this is stability-of-badness, not a hidden-good-region signal.

### 2x-cost robustness

  base cell @10bps:  Sharpe −1.59
  base cell @20bps:  Sharpe −1.61

Cost doubling changes the Sharpe by 0.02. **The pathology is not cost, it is
the strategy itself** — its return distribution has enormous left-tail exposure
(short gamma / short variance) that a wider spread barely moves. This
distinguishes it from, e.g., the overnight-anomaly REJECT where 5→10 bps
alone destroyed a positive-gross strategy: `vol_carry_ts` is *negative* gross
already (i.e. even at zero cost the direction bleeds).

### Regime break-down (routine mandate)

  * **gfc_2008** — n/a; VIX3M starts 2009-09-18. Reported honestly, not filled.
  * **covid_2020** — Sharpe −1.70 to −2.71, total return −12.2% to −47.5% across cells.
      All cells lose. The tight vix_max=20 filter blocks entry on the worst days
      (Feb-2020 spike from VIX 14 → 82 in three weeks) but not before the position
      is already open in early Feb, so a substantial slice of the crash is booked.
  * **hike_2022** — Sharpe −1.87 to −2.04, total return **−49.4% to −76.4%** across
      cells. This is the crushing regime: 2022 was a slow-boil bear where realised
      volatility rose steadily while vix_max stayed intermittently below the filter,
      opening the short leg into a losing structural regime for months.

### Correlation with the closest known-PASS neighbour

vs `vrp_timing` (SPX-long under VRP>0, the closest ledgered PASS), corr(OOS returns) = **+0.50**.
This is above the routine's ≤ 0.4 diversifier threshold, so even if `vol_carry_ts`
were Sharpe-positive it *would not* qualify under criterion (I.2) "真分散器".

### Multiple-testing haircut

Six genuine parameter cells shipped to the ledger this run. The deflated-Sharpe
gate correctly REJECTs all six; the local n_trials of 6 (plus any prior family
history, which is 0 for a fresh family) is applied via the harness's cumulative
DSR mechanism.

## Why (I.1)+(I.2)+(II) all fail

  * **(I.1) independent alpha ≥ 1.0 with worst fold ≥ 0** — FAIL. Best cell is −1.22,
      worst fold −2.13, no fold positive.
  * **(I.2) genuine diversifier (OOS ≥ 0.5 net AND corr < 0.4)** — FAIL on both
      legs: Sharpe negative *and* correlation +0.50.
  * **(II)守门 — basket, cost-robust, 2022 positive if pitched as defensive** —
      partially satisfied (basket = single vehicle; cost-robustness is technically
      "yes" only in the trivial sense that 2x-cost doesn't change the answer
      because everything's negative), and completely violated on 2022 (−49% to
      −76%). The strategy is *premium-harvest*, not "抗跌", so this clause
      doesn't strictly demand positive 2022 — but the numbers make it moot.

## Positioning within the repo record

  * The **only** VIX / VIX3M edge in the ledger continues to be **`vrp_term_structure`
      as a de-risking overlay** — long SPX under (VRP>0 ∧ contango), reduces
      DD with roughly-flat total-return contribution. That is a *risk overlay*
      (edge = drawdown reduction). The *harvest side* — take the actual short-vol leg
      to earn the premium *as return* — is exactly what this routine tested and
      what falls apart under real regime transitions.
  * `vol_carry_ts` therefore joins `overnight_anom_ts_etf`, `bab`, `residual_momentum`
      and `high52w` in "mechanism-real, deployable-alpha-negative under honest gating".
  * The generalisation is the repo's already-well-established finding: **VIX
      information is a VOLATILITY / SIZING law, not a directional-return alpha**.
      VRP was the exception because it *degrades to flat* under stress (its Sharpe
      contribution is via avoided losses, not accrued gains). A strategy that
      *actively takes the short-vol leg* under contango converts VIX information
      back into directional return exposure and then eats the associated tail
      distribution.

## What would have to change to revisit

Any future revisit needs at least one of these to be actually true and empirically
verifiable, not merely posited:

  1. A **crisis-defense overlay** that reliably closes / inverts the position before
     large losses accumulate — not a static `vix_max` filter (which we already
     tested at both 20 and 25 and both fail). E.g., a **stop-loss on the OOS
     equity curve at the −5%/−10%/−20% intraday level** with hard-lock exit; this
     is more of an execution / risk-manager layer than a strategy signal.
  2. A **VRP filter** on top of contango (short-vol only when *both* VRP>0 and
     contango>1) — mechanically kills fewer entries but drops more into obviously
     bad regimes. This is a natural next test if we ever put the framework's
     drawdown-controller into the strategy layer.
  3. A **maker-side execution model** (Nautilus / limit orders) that captures the
     bid-ask + spread differently from the naive 10 bps used here — but the
     result above shows costs are not the binding constraint, so unlikely to move
     the verdict.
  4. **True futures-curve data** (not the two constant-maturity index proxies) with
     real front-vs-back roll costs. This is a data-gate item (long-open Q1 on
     `research/backlog/data.md`).

None of these are on today's stack, so per BACKLOG discipline this direction
returns to REJECTED with the conditions above documented as the entry gate for a
future revisit.

## Files

  * `src/quant/alpha/vol_carry.py`      — Factors: `VixTermStructureSlope`, `VixRollYield`
  * `src/quant/strategy/vol_carry_ts.py` — Strategy: `VolCarryTS(slope_threshold, vix_max)`
  * `tests/test_vol_carry_ts.py`        — 19 tests (factor semantics, strategy filter semantics,
                                          truncation invariance, extremes, NaN safety, empty frame)
  * `research/vol_carry_ts_e2e.py`      — gated e2e; 6 cells + 2x-cost stress + buy-hold + per-fold
                                          Sharpe + parameter-stability + correlation vs `vrp_timing`
  * `research/ledger/vol_carry_ts.parquet` — 7 experiment rows (6 cells at 10bps + 1 at 20bps),
                                             all REJECT
