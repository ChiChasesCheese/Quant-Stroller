# REJECTED — Bond Term-Premium + Trend (BondCarryTrend duration-timing sleeve)

**Date:** 2026-07-06 **Script:** `research/bond_carry_trend_e2e.py`
**Verdict:** REJECT. Fails (I.1) alpha, (I.2) diversifier, and the (II) 2022-adversarial guardrail. Honest fail — the trend filter did *not* rescue the naive slope carry from the 2022 rate-hike cycle.

## What we tried

A duration-timing sleeve on `{TLT, GLD}` — long each asset when
```
(UST10Y - UST3M) > slope_threshold  AND  close > SMA(trend_window)
```
both hold, cash otherwise. The economic thesis (`src/quant/alpha/bond_carry_trend.py`): the yield-curve slope is the term-premium payment for holding duration risk (Fama-Bliss 1987; Cochrane-Piazzesi 2005), but a *carry-only* rule blows up in fast rate-hike cycles because the market reprices the level, not the slope. A trend confirmation was supposed to catch that pathology — go flat when TLT breaks its 200-day SMA even while the curve is still steep. Basket = TLT (pure Treasury duration) + GLD (real-yield / inflation channel).

- Data: `market_data/us/stock/{TLT,GLD}/1d` (Yahoo-adjusted, 2004-01-02 → 2026-06-26) + committed macro `market_data/macro/UST{10Y,3M}.csv`.
- Framework: `run_experiment` gated (data-quality, truncation, DSR, crowding), 5-fold expanding walk-forward, 3x3 param sweep with n_trials=9 fed to DSR, US 5bps fee (2x stress at 10 / 20bps).

## Result — the 2022 hike bear killed it and the trend filter was too slow

Headline (slope_threshold=0, trend_window=200, 5bps, gated):

| metric | value | threshold |
|---|---|---|
| headline OOS Sharpe (gated) | **+0.12** | ≥ 1.0 for (I.1) |
| full-sample Sharpe (post-warmup) | +0.41 | — |
| MaxDD | **-30.6%** | ≤ 30% (right at ceiling) |
| net-of-2x-cost Sharpe | +0.35 | ≥ 0.5 for (I.2) diversifier |
| worst-fold Sharpe (5-fold expanding) | **-0.53** (2015-03-30 → 2018-12-21) | ≥ 0 |
| correlation vs equity_book | -0.15 | < 0.4 (this piece would pass) |
| 2022 hike-bear total return | **-7.4%** | ≥ 0 for defensive claim |
| DSR gate | **FAIL** (P(real)=0.13 for Sharpe 0.12 across 9 trials) | — |

Per-fold Sharpe:

```
fold_1_[2007-10-01 -> 2011-06-27]  +0.85
fold_2_[2011-06-28 -> 2015-03-27]  +0.24
fold_3_[2015-03-30 -> 2018-12-21]  -0.53   ← worst
fold_4_[2018-12-24 -> 2022-09-21]  +0.04
fold_5_[2022-09-22 -> 2026-06-26]  +0.60
```

Regime breakdown:
- 2007-10 → 2009-03 (GFC): total_return **+15.8%**, Sharpe +0.62 — the strategy did what it was supposed to do here (curve steep + trend up in TLT during the flight-to-quality).
- 2020-02 → 2020-04 (COVID): +13.8%, Sharpe +2.08 — same story.
- 2022-01 → 2022-12 (Fed hike bear): **-7.4%**, Sharpe -0.71 — the failure mode.

Parameter stability (3x3 grid, 5bps): Sharpe ranged 0.16 - 0.41. 5/9 configs within 30% of the best — moderately stable but the entire surface sits below the (I.1) / (I.2) bars.

## Why the trend filter didn't save 2022

The pitch was: "when rates rise fast enough to break the trend even from a still-steep curve, stand down." Empirically that's not what happened. In early 2022, the 10y-3m spread was still ~+0.8pp (positive, above threshold). TLT was above its 200-day SMA into February. The strategy remained long-duration into the drawdown. By the time TLT dropped through the 200-day SMA (late March 2022), it had already lost ~12% from the highs, and the strategy then flipped to cash — locking in most of the pain. The 200-day SMA is a *slow* filter; a *fast* rate-hike surprise punishes it. A shorter trend window (150-day) at slope_threshold=0 gave Sharpe +0.40 with MaxDD -26.5% — better DD but not a change in the ranking of what does / doesn't get held during a hiking cycle.

GLD partially cushioned this — the strategy has +0.62 correlation to GLD buy-hold and only +0.42 to TLT buy-hold — but GLD's own 2022 was choppy (+0.4% full year), so it doesn't rescue the TLT leg.

## The diversifier route is close but doesn't clear either

Correlation vs an equal-weight equity basket (SPY+QQQ+IWM+DIA) is **-0.15** — the *low* half of (I.2) would pass. But at 2x cost the Sharpe is +0.35, below the 0.5 floor, and the worst fold is -0.53, both violations of (II). And 2022 being materially negative (-7.4%) fails the guardrail "if the pitch is defensive, 2022 must be measured-positive".

## Why this is not just a knob-tuning problem

Every plausible knob was mapped (`section [5]` of the e2e output):

- Tighter slope threshold (0.25 / 0.5pp) reduces exposure but Sharpe drops to 0.22-0.30 — you trade less, you win less, the deteriorating carry regime still catches you.
- Shorter trend windows (150) trim MaxDD to -26.5% but do not lift Sharpe above 0.40.
- The whole grid sits between 0.16 and 0.41 Sharpe. The best-of-9 is +0.41; DSR haircuts this by the 9 trials, and even the pre-haircut best does not clear (I.1) or (I.2).

The structural issue is **the 2022 pathology + a slow trend filter is a fundamental mismatch**. A faster trend filter would over-fit to whipsaws; a slower one keeps holding into the drawdown. The 200-day SMA is the natural choice for a duration sleeve (bond regimes shift on months-quarters, not days), so there's no free-lunch parameter change here.

## When it would be worth revisiting

- **A short-duration proxy in the basket** (SHY / IEI / IEF — none of which are in the committed baseline). At the short end the term-premium signal decays gracefully with hikes rather than exploding; the sleeve becomes duration-scaled rather than binary. Blocked on adding these ETFs to `market_data/`.
- **A rate-of-change guardrail on the spread itself**: stand down when the spread's own 60-day change is sharply negative (curve *flattening fast* = Fed hike surprise). This is a genuinely different mechanism, not a re-parameterization of the trend filter.
- **A macro-VIX cross-check**: only take duration risk when equity implied vol is *not* backwardated (equity stress alone is a poor timer of duration crashes). The macro layer has VIX3M/VIX committed 2006 -> now (`macro.indicators.vol_term_structure`); would need to combine with the slope.

All three are new mechanisms, not new parameters. The naive conjunctive "slope AND trend" is a genuinely dead formulation on this data.

## Reproducibility

- Strategy: `src/quant/strategy/bond_carry_trend.py`
- Factor: `src/quant/alpha/bond_carry_trend.py`
- Tests: `tests/test_bond_carry_trend.py` (16 tests, all pass — covers dtype/shape, empty/NaN, math, and truncation invariance)
- Validation script: `research/bond_carry_trend_e2e.py`
- Ledger entry: `research/ledger/bond_carry_trend.parquet` (exp_id=`bond_carry_trend_headline`, verdict=REJECT, DSR fail)

Under the tightened acceptance criteria (routine 2026-07-06):
- **(I.1) independent alpha:** NO. Sharpe 0.12 gated (0.41 full-sample) ≪ 1.0.
- **(I.2) real diversifier:** NO. corr -0.15 passes, but Sharpe at 2x cost = 0.35 < 0.5.
- **(II) guardrails:** worst fold -0.53 < 0; 2022 = -7.4% (defensive claim broken); MaxDD 30.6% at ceiling.

Honest reject.
