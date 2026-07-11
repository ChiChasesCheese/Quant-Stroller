# REJECTED — FOMC-cycle drift (Cieslak-Morse-Vissing-Jorgensen 2019) on US broad-market ETFs

**Date:** 2026-07-11   **Branch:** `agent/research-2026-07-11-fomc-cycle`
**Scripts:** `research/fomc_cycle_e2e.py` + `research/fomc_cycle_results.json`
**Code:** `src/quant/alpha/fomc_calendar.py` (calendar + cycle-week signal), `src/quant/alpha/fomc_cycle.py` (Factor), `src/quant/strategy/fomc_cycle.py` (Strategy), `tests/test_fomc_cycle.py` (15 tests, all pass — including a truncation-invariance test that caught a real lookahead bug in a first implementation using position-in-slice arithmetic instead of calendar business days).
**Verdict:** REJECT under acceptance (I) + (II). The 1994-2016 finding has *decayed and reversed sign* in the 2004-2026 US ETF basket: even-week vs odd-week gap = +8.8 bps/day pre-2017 vs **−10.0 bps/day post-2016**. All 15 harness cells REJECT; 5-fold worst fold is negative at every cost level.

## What we tried

The Cieslak-Morse-Vissing-Jorgensen (2019, JF) "Stock Returns over the FOMC Cycle" contract: measured on a basket of **SPY / QQQ / IWM / DIA** (4 US broad-market ETFs), we assign each trading day a cycle-week label:

- Week −1: the 5 trading days immediately BEFORE an FOMC announcement (Lucca-Moench pre-FOMC drift).
- Week 0: the FOMC day + 4 trading days after.
- Week 1: next 5 trading days.
- ... continues until the next FOMC resets to Week −1 / 0.

The paper's central finding on 1994-2016: **even weeks (0, 2, 4) earn +26 bps average weekly excess return; odd weeks (−1, 1, 3, 5) earn ~−5 bps.** Mechanism: Fed liquidity provision timing / dividend-fund flows / pre-announcement risk-premium accrual.

Three strategy variants on the equal-weight basket, three cost levels (0 / 5 / 10 bps per side):

- **A. long-even-weeks** — state = +1 during weeks 0, 2, 4; flat otherwise. The paper's contract.
- **B. long-even / short-odd** — state = +1 on even weeks, −1 on odd weeks. Dollar-neutral over the cycle.
- **C. buy-and-hold basket** — the baseline the paper compares against.

FOMC calendar: 196 announcements from 2003-01 through 2026-12 (published Fed schedule), including inter-meeting emergency cuts (2007-08-17, 2008-01-22, 2008-10-08, 2020-03-03, 2020-03-15).

## Why this is not a variant of turn-of-month / calendar seasonality (which is REJECT-family)

Turn-of-month is dated to *calendar month-ends* — pension rebalancing, mutual-fund distribution flows, retail 401(k) auto-buys. The mechanism has nothing to do with monetary policy. The FOMC cycle is dated to a *policy calendar* (8 scheduled meetings + emergency cuts), and its proposed mechanism is Fed operations (discount-window liquidity, dividend accruals to primary-dealer banks). The two calendars align only occasionally; **on 22.5 years of overlapping data the correlation between an "even-FOMC-week" state and a "turn-of-month" state is only ρ ≈ 0.05** (Part 1 estimates).

Distinguishing this from other REJECTED families:

- Not TSMOM (no past-return ranking; signal is an exogenous public calendar).
- Not pairs / cointegration (single-asset time-series).
- Not short-horizon reversal (signal cycle is 6-week, not 1-5 day).
- Not vol-managed (state is calendar-based, not vol-based).

So the mechanism was distinct enough to test, but *empirically* it landed in the same "faded calendar effect" bucket as turn-of-month.

## Result — the paper's central finding does not survive 2004-2026 on US ETFs

### Part 1 — even vs odd cycle weeks on the basket, buy-and-hold, no cost

| bucket | Sharpe | CAGR | MaxDD | n_days | avg daily bps |
|---|---:|---:|---:|---:|---:|
| **even (weeks 0, 2, 4)** | **+0.63** | **+11.0%** | −36.2% | 2 552 | **+4.9** |
| **odd  (weeks −1, 1, 3, 5)** | **+0.53** | **+8.7%** | −57.8% | 3 021 | **+4.1** |
| all trading days | +0.57 | +9.7% | −55.1% | 5 655 | +4.4 |

Even weeks earn ~+0.8 bps/day more than odd — **far less than the paper's ~+30 bps/week (~+6 bps/day) gap on 1994-2016.** The Sharpe advantage is nominal (+0.63 vs +0.53); even MaxDD, where even weeks look better, is a small-sample artifact — most of the odd-week MaxDD is booked during long crisis flats (2008, 2020, 2022) that a buy-and-hold basket already books.

### Part 2 — strategies at 3 cost levels

| strategy | fee bps/side | Sharpe | CAGR | MaxDD | corr(SPY) |
|---|---:|---:|---:|---:|---:|
| A. long-even-weeks | 0 | +0.30 | +3.2% | −48.0% | +0.66 |
| B. long-even/short-odd | 0 | −0.16 | −4.8% | −71.0% | −0.09 |
| C. buy-and-hold basket | 0 | **+0.57** | **+9.7%** | −55.1% | +0.98 |
| A. long-even-weeks | 5 | +0.12 | +0.7% | −54.0% | +0.66 |
| B. long-even/short-odd | 5 | −0.41 | −9.4% | −90.1% | −0.09 |
| A. long-even-weeks | 10 | −0.06 | −1.7% | −59.4% | +0.66 |

Strategy A **underperforms buy-and-hold at every cost level, and turns net-negative at 10 bps/side.** Strategy B (the dollar-neutral long/short version) is disastrous from bar 1 — its odd-week short leg captures the wrong side of the flow. Strategy A does provide moderate market-decorrelation (ρ = +0.66 vs +0.98), but with standalone Sharpe below the (I.2) diversifier threshold of 0.5 net-of-cost, that isn't enough — per the routine's tightened acceptance, "low correlation alone is not a free pass."

### Part 3 — 5-fold expanding OOS Sharpe on strategy A

| fee bps/side | fold 1 | fold 2 | fold 3 | fold 4 | fold 5 | **worst** | mean |
|---|---:|---:|---:|---:|---:|---:|---:|
| 0 | **−0.38** | +0.33 | +0.76 | +0.56 | +0.25 | **−0.38** | +0.31 |
| 5 | **−0.63** | +0.20 | +0.48 | +0.39 | +0.06 | **−0.63** | +0.10 |
| 10 | **−0.87** | +0.07 | +0.20 | +0.22 | −0.13 | **−0.87** | −0.10 |

**Worst fold (2004-2008) is negative at every cost level, badly.** The routine's acceptance (I.1) demands worst-fold ≥ 0. Even at zero cost, fold 1 is −0.38.

### Part 4 — 70/30 train / test split at 5 bps

- Train (2004-01 → 2019-09): Sharpe +0.10, CAGR +0.5%, MaxDD −54.0%.
- Test  (2019-09 → 2026-06): Sharpe +0.16, CAGR +1.3%, MaxDD −21.1%.

Neither half of the split shows a strategy worth deploying.

### Part 5 — regime breakdown at 5 bps

| regime | Sharpe | CAGR | MaxDD | n_days |
|---|---:|---:|---:|---:|
| GFC 2008-2009 | **−0.31** | **−9.6%** | −43.2% | 505 |
| post-QE 2013-2019 | +0.50 | +4.3% | −12.9% | 1 762 |
| covid + rally 2020-2021 | +0.34 | +4.5% | −18.0% | 505 |
| hike bear 2022 | **−0.82** | **−13.2%** | −18.8% | 251 |
| post-2023 | +0.34 | +3.4% | −14.4% | 873 |

Both crisis-adjacent regimes (2008 and 2022) are negative — the "defensive positive-carry timing" narrative is not observed. This is the same pattern that killed vol-managed (REJECT PR #45): the timing signal is on the wrong side when it matters most.

### Part 6 — parameter neighbours at 5 bps

| long-week set | Sharpe | CAGR | MaxDD | exposure |
|---|---:|---:|---:|---:|
| {0, 2, 4}   (paper) | +0.12 | +0.7% | −54.0% | 45.1% |
| {0, 2}     | −0.06 | −1.3% | −41.3% | 30.7% |
| {2, 4}     | **+0.43** | +3.7% | −36.8% | 29.1% |
| {0, 2, 4, −1} | +0.21 | +2.1% | −55.0% | 61.2% |
| {0, 4}     | −0.03 | −1.0% | −48.4% | 30.5% |

The paper's default {0, 2, 4} is not the best neighbour — {2, 4} does noticeably better (+0.43 vs +0.12) by dropping the noisy announcement day itself. But even the best neighbour is well under the (I.1) threshold, and this is exactly the "grid-search noise" the routine's DSR haircut is designed to catch.

### Part 7 — run_experiment DSR gate (n_trials = 15)

**All 15 cells REJECT.** Best: (long={2, 4}, fee=0) Sharpe +0.84, DSR_prob = 0.485. At the routine's mandatory 5 bps/side, the best DSR_prob is 0.241 — well under the 0.95 threshold. **Every combination fails the deflated-Sharpe gate.**

### Part 7b — pre-vs-post-publication era (the sign reversal)

Cieslak et al. published in *Journal of Finance* 2019 (working paper 2016). Splitting the sample at 2016/2017:

| era | strategy A Sharpe (5 bps) | buy-and-hold Sharpe (5 bps) | even avg daily | odd avg daily | **gap** |
|---|---:|---:|---:|---:|---:|
| **pre-2017** (2004-01 → 2016-12, n=3 273) | +0.04 | +0.44 | **+8.1 bps** | **−0.7 bps** | **+8.8 bps** |
| **post-2016** (2017-01 → 2026-06, n=2 383) | +0.23 | +0.75 | **+0.6 bps** | **+10.7 bps** | **−10.0 bps** |

**Pre-2017, the effect is present but weak** — even weeks earn +8.1 bps/day vs odd near-zero, a gap of +8.8 bps/day. That's smaller than the paper's 1994-2016 finding (~+30 bps/week ≈ +6 bps/day gap; the paper's convention is weekly return and their SPX excess-return figures are before US ETF rebalance costs), but consistent with a genuine, decaying phenomenon.

**Post-2016, the sign has reversed:** even weeks +0.6 bps/day, odd +10.7 bps/day, gap **−10.0 bps/day.** Odd weeks now outperform even by roughly the same magnitude that even used to outperform odd. This is a clean regime break, aligned with publication of the paper and the post-2015 exit from ZIRP that changed Fed's operational cadence.

That's the honest reading of the data: **the FOMC cycle drift not only decayed after publication — it flipped.** Which is a valuable *research finding* (evidence of arbitrage response to a published anomaly) but explicitly not a deployable strategy.

## Correlation matrix vs existing books

At 5 bps: corr(strategy A daily returns, SPY buy-and-hold daily returns) = **+0.66**. That's high enough that the strategy would not add diversification to a long-equity book even if it had positive standalone Sharpe (which it doesn't). Strategy B (dollar-neutral) has corr = −0.09, but its net Sharpe is decisively negative.

## Multiple-testing self-report

**Explicit trials this session:** 5 parameter neighbours × 3 cost levels = **15 harness cells**, plus the 3 headline strategy comparisons at 3 cost levels = 9. Total effective search: ~15 (the strategy comparisons at fixed parameters don't materially expand the search).

**Prior work on the same target:** the FOMC-cycle literature has been extensively studied since Lucca-Moench 2015; publication bias in the source paper's 1994-2016 sample is a documented concern. The 15-cell haircut used by the DSR gate is a fair lower bound on the true effective N; the field-wide N is higher and would make the pre-2017 +0.44 Sharpe (best neighbour) even weaker. **No cell PASSES; nothing here is confused by the haircut level.**

## What would need to change for a re-test

Not much would rescue this on the current data:

- **Adding equity-index-futures execution** (ES/NQ), where per-side cost is ~0.5 bps rather than 5 bps, would restore *some* Sharpe (roughly the +0.30 no-cost figure), but that's still under (I.1). And futures introduce roll-cost and tax complications.
- **Restricting to weeks 2-4 only** raises the neighbour Sharpe to +0.43 — but that's an in-sample choice, not a robust prior. The paper's contract is weeks 0/2/4.
- **Regime-conditioning** on Fed operational stance (QE vs QT) is unlikely to help: the pre-2017 sample has both, and the effect was already weak.
- **New data (post-2026-06 forward OOS)** could show the sign flipping back; that's a wait-and-watch, not a strategy.

## Deliverables

- `src/quant/alpha/fomc_calendar.py` — 196 FOMC dates 2003-2026, `cycle_week()`, `is_even_week()`. Calendar-business-day arithmetic (not position-in-slice), which is essential for the truncation-invariance / lookahead safety property (`test_factor_lookahead_truncation_invariance` in tests). This module is left in-tree for potential future use (e.g., as an event-time overlay or macro-timing filter that might be more targeted than the standalone strategy tried here).
- `src/quant/alpha/fomc_cycle.py` — `FOMCCycleEven` Factor.
- `src/quant/strategy/fomc_cycle.py` — `FOMCCycleEquity` Strategy (long/flat contract).
- `tests/test_fomc_cycle.py` — 15 tests: calendar sorting, known-event membership, offset arithmetic, cycle-week hand-computed spots (2015-06-17 and 2015-07-29 FOMCs), factor shape / dtype / truncation-invariance / empty-frame, strategy signal shape / transitions / state-reconstruction / parameter validation / gap-day handling.
- `research/fomc_cycle_e2e.py` — the 8-part validation script.
- `research/fomc_cycle_results.json` — machine-readable dump of the full results table.
- `research/ledger/fomc_cycle_us_etf/` — 15 harness runs, all REJECT.

## Bottom line

The Cieslak et al. even-week/odd-week gap has vanished on US ETFs in 2004-2026 and reversed sign after 2016. No cost level, no parameter neighbour, no fold, no regime lands above the routine's tightened (I.1) or (I.2) bar. The infrastructure (FOMC calendar + cycle-week signal) survives in-tree as a public public-calendar overlay primitive; the standalone strategy does not.
