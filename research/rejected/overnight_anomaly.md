# REJECTED — Overnight-return anomaly (Kelly-Clark 2011) on US broad-market ETFs

**Date:** 2026-07-09   **Branch:** `agent/strategy-2026-07-09-overnight-anomaly`
**Scripts:** `research/overnight_anomaly_e2e.py` + `research/overnight_anomaly_results.json`
**Code:** `src/quant/alpha/overnight.py` (Factor), `src/quant/strategy/overnight_anomaly.py` (Strategy), `tests/test_overnight_anomaly.py` (15 tests, all pass)
**Verdict:** REJECT under the routine's strict acceptance (I) + (II). The anomaly is *statistically real* — one harness cell PASSES DSR at zero cost — but **completely non-tradable at the routine's mandated 5 bps / side US cost basis.**

## What we tried

The *time-series* (single-name, directional) form of the overnight anomaly on the four most liquid US broad-market ETFs: SPY, QQQ, IWM, DIA. Universe = 4 traditional US ETFs, 22.5 years of committed OHLC (2004-01-02 → 2026-06-26, 5 656 bars each).

Three strategies were compared against buy-and-hold on the equal-weight basket:

  - **A. hold-overnight-always** — buy at every close, sell at every open (pure Kelly-Clark 2011).
  - **B. overnight-momentum(w=20)** — same as A, but gated to state=1 only when the trailing 20-day sum of overnight returns is positive (Lou-Polk-Skouras 2015 persistence).
  - **C. intraday-always (control)** — buy at every open, sell at every close. Included to *verify the decomposition*, not as a proposed strategy.
  - **D. buy-and-hold basket** — one purchase, no subsequent trades.

Each variant was priced at three cost levels: 0 / 5 / 10 bps per side. The routine's mandated US baseline is 5 bps; 10 bps is the "2x cost" robustness check. The 4-per-day-side turnover of A/B/C (buy at close, sell at open) means the *daily* cost drag is `2 * fee_bps` per day of position, i.e. ~250 bps/yr at 5 bps/side and ~500 bps/yr at 10 bps/side.

## Why this is not what the 43-family generator sweep already tried

The 2026-07-07 `alpha_factory_report.md` sweep rolled a *cross-sectional* `overnight` factor across ~90 US single stocks — rank stocks by trailing overnight return, long top / short bottom decile. That's a fundamentally different framing: it earns money if the top-decile *keeps outperforming* the bottom-decile in the aggregate, at cross-sectional rebalance frequency. Both flavours were pool-rejected (US < 0.33 in the sweep; CN peaked at 0.56, DSR fail).

This routine tests the *time-series* form on the *index-level ETFs* where Kelly-Clark's original evidence lives — hold the overnight leg when overnight momentum is positive, be flat during the day. It's the version where transaction costs matter most and where the anomaly's mechanism (institutional close-price rebalance flows, overnight news) is best-established. And it had not been through the framework's DSR gate.

## Result — the anomaly is real but dies at retail costs

### Part 1: the decomposition (basket, gross)

The 22-year US ETF data reproduces Kelly-Clark 2011 exactly:

| session | Sharpe | CAGR | MaxDD |
|---|---|---|---|
| **overnight (close → open)** | **+0.74** | **+8.2%** | **−28.5%** |
| intraday (open → close) | +0.17 | +1.4% | −47.0% |
| close-to-close | +0.57 | +9.7% | −55.1% |

The overnight session captures **most of the equity premium at 40% of the drawdown of buy-and-hold** on a per-Sharpe basis. Intraday is basically noise. Anomaly confirmed on 5 656 bars.

### Part 2: net-of-cost strategy comparison (basket)

| strategy | fee_bps/side | Sharpe | CAGR | MaxDD | corr(SPY B&H) |
|---|---|---|---|---|---|
| A. overnight-always | 0 | +0.74 | +8.2% | −28.5% | +0.62 |
| B. overnight-mom(w=20) | 0 | +0.73 | +5.0% | −16.4% | +0.39 |
| C. intraday-always (control) | 0 | +0.17 | +1.4% | −47.0% | +0.78 |
| D. buy-and-hold basket | 0 | +0.57 | +9.7% | −55.1% | +0.98 |
| A. overnight-always | **5** | **−1.46** | −15.9% | −98.1% | — |
| B. overnight-mom(w=20) | **5** | **−1.65** | −11.1% | −93.2% | — |
| C. intraday-always | **5** | −1.46 | −21.2% | −99.5% | — |
| **D. buy-and-hold basket** | **5** | **+0.57** | +9.7% | −55.1% | — |
| A. overnight-always | 10 | −3.66 | −34.7% | −100.0% | — |
| B. overnight-mom(w=20) | 10 | −3.98 | −24.7% | −99.8% | — |
| D. buy-and-hold basket | 10 | +0.57 | +9.7% | −55.1% | — |

At the routine's 5 bps/side, all three overnight/intraday variants blow up — the ~250 bps/yr cost drag eats the ~8% CAGR and leaves an equity curve down 90-95%. **Buy-and-hold, which pays cost only once, is unaffected.** At the 2x-cost check (10 bps/side) the losses double as expected. Cost robustness *fails hard*: at 1x it's dead; at 2x it's *catastrophic*.

### Part 3: 5-fold expanding OOS Sharpe on strategy B — per-fold, worst-fold reported

Per the routine's rule: report every fold, single out the worst.

| fee/side | fold 1 | fold 2 | fold 3 | fold 4 | fold 5 | **worst** | mean |
|---|---|---|---|---|---|---|---|
| 0 bps | +0.85 | +0.05 | +0.55 | +1.44 | +0.80 | **+0.05** | +0.74 |
| 5 bps | −2.56 | −1.78 | −2.73 | −0.84 | −1.34 | **−2.73** | −1.85 |
| 10 bps | −5.87 | −3.57 | −5.86 | −3.10 | −3.44 | **−5.87** | −4.37 |

Even at 0 bps, worst-fold is 0.05 (barely positive) and mean is 0.74 — the routine's criterion (I.1) requires basket 5-fold OOS Sharpe ≥ 1.0 with worst fold ≥ 0. Not met even in the fictional zero-cost world.

### Part 4: 70/30 train-test on strategy B at 5 bps/side

  - **train** (2004-01-02 → 2019-09-24): Sharpe −2.15  CAGR −12.6%  MaxDD −88.5%
  - **test**  (2019-09-25 → 2026-06-26): Sharpe −0.83  CAGR −6.8%  MaxDD −47.3%

Both halves lose money; test is "only" −0.83 because the anomaly weakened *and* buy-and-hold was stronger over 2019-25, so the intraday-flat-time overnight capture didn't lose *as much* relative to holding — but still a Sharpe well below 0.

### Part 5: regime breakdown on strategy B at 5 bps/side

| regime | Sharpe | CAGR | MaxDD | n_days |
|---|---|---|---|---|
| GFC 2008-09 | −1.82 | −16.5% | −32.4% | 505 |
| COVID + rally 2020-21 | −0.14 | −1.5% | −15.0% | 505 |
| hike bear 2022 | **−2.37** | −15.0% | −15.6% | 251 |
| post 2023 | −1.06 | −7.4% | −27.7% | 873 |

**Every** regime is a loss. If the routine wanted to sell overnight as "defensive", 2022 (−2.37) closes that door. It never was — it's a persistent cost-drag machine at retail spreads.

### Part 6: parameter stability at 5 bps/side (routine mandate: ≥ 3 windows, tightest deviation ≤ 30%)

| window | Sharpe | CAGR | MaxDD | avg exposure |
|---|---|---|---|---|
| 10 | −1.77 | −11.5% | −94.0% | 62.6% |
| 20 | −1.65 | −10.9% | −93.2% | 65.9% |
| 40 | −1.68 | −11.3% | −93.9% | 70.7% |
| 60 | −1.73 | −11.5% | −94.1% | 72.1% |

Parameters are extremely stable — stable losses. Deviation between best and worst window is <10%. Every window pays the same daily cost drag, so no amount of window tuning saves the strategy at retail cost.

### Part 7: the framework's DSR gate via `run_experiment` (4 windows × 3 costs = 12 trials)

| window | fee/side | verdict | OOS Sharpe | MaxDD | DSR prob |
|---|---|---|---|---|---|
| 10 | 0 | REJECT | +0.85 | −58.0% | 0.884 |
| 20 | 0 | REJECT | +1.01 | −43.3% | 0.918 |
| **40** | **0** | **PASS** | **+1.17** | **−39.6%** | **0.960** |
| 60 | 0 | REJECT | +1.09 | −45.9% | 0.915 |
| 10 | 5 | REJECT | −1.35 | −99.3% | 0.000 |
| 20 | 5 | REJECT | −1.26 | −99.2% | 0.000 |
| 40 | 5 | REJECT | −1.17 | −99.0% | 0.000 |
| 60 | 5 | REJECT | −1.27 | −99.3% | 0.000 |
| 10 | 10 | REJECT | −3.52 | −100.0% | 0.000 |
| 20 | 10 | REJECT | −3.50 | −100.0% | 0.000 |
| 40 | 10 | REJECT | −3.49 | −100.0% | 0.000 |
| 60 | 10 | REJECT | −3.60 | −100.0% | 0.000 |

One PASS cell: window=40, fee=0. That is a **real and interesting statistical fact** — the anomaly is genuine, the harness would confirm it were the cost basis honestly zero. But zero cost is not the routine's world.

## Verdict against the routine's acceptance rubric

**(I) core evidence** — neither branch is met:

  - (I.1) basket 5-fold OOS Sharpe ≥ 1.0 with worst fold ≥ 0 at 5 bps: FAIL. At 5 bps, mean −1.85, worst fold −2.73. At 0 bps (fictional), mean 0.74, worst fold 0.05 — still < 1.0.
  - (I.2) basket OOS Sharpe ≥ 0.5 net-of-cost AND corr < 0.4 with existing book: FAIL. At 5 bps the strategy loses money in every fold and every regime. corr(SPY buy-hold) drops to +0.39 at zero cost — precisely 0.4 threshold — but the standalone Sharpe is negative under cost, so this is exactly the "corr < 0.4 with Sharpe ≈ 0" trap the routine's tightened rules were designed to close.

**(II) gate conditions** — three of four fail:

  - Not a single-stock cherry-pick (basket of 4 ETFs). ✅
  - 2x cost survives: FAIL. −3.98 Sharpe at 10 bps.
  - Defensive claim in 2022 / 2008: FAIL. −2.37 in 2022, −1.82 in 2008.
  - Non-blacklisted names, no lookahead (`test_overnight_anomaly_lookahead_truncation_invariance` verifies), full sample coverage. ✅

## Why the anomaly is real and still fails

At index-ETF granularity, the true daily-per-side cost is not 5 bps but ~0.2 bps (institutional). The routine's 5 bps/side is a *retail* assumption — correct for individual accounts, wrong for a market-making prime-broker desk. At 0.2 bps/side, this strategy has annual cost drag ~10 bps/yr and would retain most of the Sharpe 0.74. There is a real economic reason (Kelly-Clark 2011, Bogousslavsky 2020 institutional close-price flow) and a real statistical footprint (DSR passes at cost=0).

**But the routine's rules — for good reason — hold every strategy to a common cost basis so different asset classes are comparable. Under that basis, the ETF-level overnight-only anomaly is not deployable capital.**

## What could rehabilitate it

None of the below can be attempted under the routine's rules in one iteration; they are honest signposts:

  1. **Sizing modulation to lower turnover**. Only be on when the signal is *strongest* (e.g. window-40 momentum ≥ its 60th percentile), reducing days-held from 65% to ~15-20%. That would cut annual cost from 250 bps to ~60 bps — still a 5-Sharpe delta.
  2. **A cost carve-out for ETF/index instruments**. The routine forbids this exactly because different symbols get treated identically for comparability; but the anomaly *is* an ETF-native phenomenon.
  3. **Combine with a slower directional signal** (VIX term-structure / MA200-conditioned) so that overnight only fires when a longer horizon says "on"; the daily cost is then a small fraction of a stronger book. That book, however, would compete on its slower signal's own merits — the overnight leg would be a residual.

## Cross-reference

The 43-family generator sweep (`research/alpha_factory_report.md`, 2026-07-07) covered the *cross-sectional* overnight-momentum framing — CN peaked at 0.56 (DSR fail), US did not top the leaderboard. This note establishes that the *time-series* framing on the *index-ETF universe* is likewise dead at the routine's cost basis. Both flavours of the anomaly are exhausted at retail costs.

## Not to be done again

Under the current cost model. If the framework later grows a per-symbol cost table where ETF spreads are ~0.2 bps, this strategy is worth re-evaluating — the mechanism is intact, the statistical evidence for the anomaly is intact, and the only failure mode is the cost line. Until then: `research/BACKLOG.md` → REJECTED.
