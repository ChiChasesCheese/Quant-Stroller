# REJECTED — Credit-Conditioned Defensive Sector Rotation

**Date:** 2026-07-05
**Branch:** `claude/stoic-carson-gy5uwr`
**Code:** `src/quant/strategy/credit_sector_rotation.py`, `tests/test_credit_sector_rotation.py`
**Backtest:** `research/credit_sector_rotation_e2e.py`
**Verdict:** REJECT under the strict acceptance criteria (I) + (II). The credit-stress signal
does have a real, isolated 2022-style defensive effect, but as a standalone strategy it delivers
neither the ≥1.0 basket OOS Sharpe (I.1) nor the <0.4 SPY correlation with ≥0.5 Sharpe
diversifier profile (I.2). No cherry-picking; parameters are pre-registered and results are
reported as-is.

## What we tried

Long-only US sector rotation on the 9 SPDR sector ETFs
`{XLB, XLE, XLF, XLI, XLK, XLP, XLU, XLV, XLY}`, gated by a **credit-stress signal** derived
from `log(LQD / HYG)` (widening = risk-off). The signal, at every month-start:

- **HIGH stress** (63-day credit z-score ≥ +1σ, shift(1)): universe = defensives
  `{XLU, XLP, XLV}` only. Hold top-3 by 12-1 momentum, equal-weight.
- **LOW stress** (z ≤ −1σ): universe = cyclicals `{XLK, XLY, XLI, XLF, XLB, XLE}`. Hold top-3.
- **NEUTRAL** (in between): universe = all 9 sectors, hold top-3 by momentum.

Pre-registered defaults (Jegadeesh-Titman 12-1, standard 3M credit windows, top-3 equal-weight
for concentration control): `mom_lookback=126`, `mom_skip=21`, `credit_z_window=63`,
`credit_z_threshold=1.0`, `top_k=3`. Rebalance monthly.

Effective backtest window: **2007-04-11 → 2026-06-26** (~19 years). Covers 2008 GFC, 2020 COVID,
2022 rate-hike bear, 2023-25 recovery. Costs: 5 bps single-leg standard, 10 bps for the 2×
robustness pass.

## Results — headline

| variant | Sharpe | CAGR | MaxDD | Vol | Skew |
|---|---|---|---|---|---|
| **Strategy @ 5 bps** | **+0.43** | +6.3% | −50.2% | 17.8% | −0.15 |
| Strategy @ 10 bps (2×) | +0.39 | +5.5% | −50.6% | 17.8% | −0.15 |
| Equal-weight 9-sector baseline | +0.50 | +8.0% | −53.9% | 19.0% | −0.27 |
| SPY buy-and-hold | +0.53 | +8.8% | −56.5% | 19.8% | +0.01 |

The strategy **underperforms both benchmarks on Sharpe** while being highly correlated with them.
2× cost survives (Sharpe stays positive), and parameter neighbors are all within ±30% of default
Sharpe — so this is not a fragile point.

## 5-fold expanding-window CV (per-fold Sharpe)

| fold | window | Sharpe | n |
|---|---|---|---|
| 1 | 2010-04 → 2013-07 | +0.66 | 815 |
| 2 | 2013-07 → 2016-09 | +0.68 | 815 |
| 3 | 2016-09 → 2019-12 | +0.50 | 815 |
| 4 | 2019-12 → 2023-03 | +0.65 | 815 |
| 5 | 2023-03 → 2026-06 | +0.65 | 818 |

**Worst fold: +0.50, mean: +0.63.** Every fold is positive — good stability — but no fold, and
certainly no mean, reaches the ≥1.0 required by criterion (I.1). The full-sample number (0.43)
is dragged down by 2008-09, which the folds skip (they start after the 3-year train warmup).

## Regime decomposition — where the credit tilt actually helps

| regime | strategy Sharpe / CAGR | SPY Sharpe / CAGR | delta |
|---|---|---|---|
| 2008-09 GFC | −0.41 / −13.6% | −0.20 / −12.3% | ✗ strategy worse |
| 2010-15 recovery | +0.68 / +9.5% | +0.70 / +10.3% | ≈ tied |
| 2016-19 | +0.56 / +6.6% | +0.98 / +12.5% | ✗ missed the QE grind |
| 2020-21 COVID | +1.01 / +25.1% | +0.87 / +20.9% | ✓ small edge |
| **2022 rate-hike bear** | **+0.19 / +1.8%** | **−0.80 / −20.0%** | ✓✓ **+22% swing** |
| 2023-25 recovery | +0.62 / +8.3% | +1.35 / +21.6% | ✗ missed the AI rally |

The **2022 result is the one genuinely bright spot**: the strategy printed +1.8% while SPY lost
20%, because credit widened in early 2022 and the strategy tilted into `{XLU, XLP, XLV}` while
tech was collapsing. That is a real signal, not a fluke — credit LED equities in 2022 by weeks,
exactly as the economic thesis (Longstaff-Neis 2007, Adrian-Boyarchenko-Giannone 2019) predicts.

But every other regime except 2020-21 either underperforms SPY or is roughly tied. In particular
**2008-09 is a clean loss** (−0.41 vs SPY's −0.20): the credit z-score's warmup was still
maturing when Lehman hit, and defensives fell along with cyclicals in the panic. And in
2016-19 / 2023-25 the strategy misses the cyclical rally because it tilted defensive on
every mild credit blip.

## Correlations

| | strategy | SPY | TLT | EW9 |
|---|---|---|---|---|
| strategy | 1.000 | **0.868** | −0.276 | 0.880 |
| SPY | 0.868 | 1.000 | −0.310 | 0.973 |
| TLT | −0.276 | −0.310 | 1.000 | −0.320 |
| EW9 | 0.880 | 0.973 | −0.320 | 1.000 |

Corr(strategy, SPY) = 0.87 — far above the 0.4 threshold. This is inevitable for a fully-
invested long-only equity strategy, and it kills the diversifier path (I.2).

## Long-short / market-neutral variant — also fails

We tested two long-short variants as a diversifier candidate:

1. **Momentum L/S + credit-tilt overlay** — long top-3 momentum, short bottom-3 momentum, plus
   a credit-conditioned defensive/cyclical spread. Result: Sharpe **−0.21**, corr(SPY) −0.19.
2. **Pure credit tilt** — no momentum, just long-defensive / short-cyclical when stressed and
   the mirror when unstressed. Result: Sharpe **−0.11**, corr(SPY) −0.10.

Both give the low correlation the diversifier criterion asks for, but with **negative Sharpe**.
The 2020-21 window is +0.7 / +1.0 (defensive tilt paid off in Q1-20), but 2023-25 is −0.75 to
−0.11 because the credit signal repeatedly told the strategy to go defensive during the recovery
rally. That is the exact "0.4 corr but 0 Sharpe" trap the strict criteria was written to reject.

## Multiple-testing self-audit

Parameter sensitivity grid: `mom_lookback ∈ {63, 126, 189}` × `credit_z_threshold ∈ {0.75, 1.0,
1.25}` × `top_k ∈ {2, 3}` = **18 combinations**. Best-of-grid Sharpe = 0.54 (mom=189, z=0.75,
k=3). Deflated Sharpe:

| n_trials | prob(real) | verdict |
|---|---|---|
| 1 (pre-registered single test) | 0.91 | FAIL @ 0.95 gate |
| 3 (conservative multi-family haircut) | 0.85 | FAIL |
| 18 (full grid, most honest) | 0.52 | FAIL |

At every honesty level the DSR gate rejects; no reasonable haircut saves this.

## Why it failed — mechanism analysis

The credit signal has a **real, isolated 2022-style protective effect**, but three headwinds
dominate the overall record:

1. **2008 GFC coincided with credit z-score warmup.** HYG only started trading April 2007, so
   by September 2008 the 63-day z-score had ~15 months of history — enough to compute but not
   enough to have seen a full crisis distribution. The signal fired *during* the collapse
   rather than ahead of it, and defensives fell 30-40% too.
2. **Defensives lag in rallies.** Every extended cyclical bull (2016-19, 2023-25) had mild
   credit blips that tilted the strategy defensive at exactly the wrong time. The signal is
   too noisy at the "borderline stress" level where it does the most rebalancing.
3. **Long-only fully-invested has no way to be a diversifier.** Corr(SPY) = 0.87 is a floor,
   not something the strategy can trade away — it holds 9 sector ETFs, which ARE the market.
   The only paths to (I.2) go through shorting, and the L/S versions above show the credit
   spread does not produce a cross-sectionally profitable long-short spread on sectors.

## What survives the failure

* **The 2022 result IS real.** +2% vs SPY −20% in 2022 alone is a 22-point swing driven by
  credit signal leading the equity drawdown. This is corroboration, not evidence, of the
  Longstaff-Neis / Adrian-Boyarchenko-Giannone finding that HY credit widening precedes
  equity weakness — but at monthly rebalance and in a full-invested long-only wrapper, the
  effect is not standalone-tradeable at the required significance.
* **Robustness passed** — parameter neighborhoods, 2× cost, all five CV folds positive. The
  weakness is not fragility; it is that the signal genuinely doesn't clear the bar.

## When it would be worth revisiting

* If added as a **conditional exposure overlay** on top of an already-passing multi-asset book
  (e.g. the 5-sleeve book that hit Sharpe ~1.0 with DSR borderline), the 2022 defensive tilt
  might materially reduce the negative skew that is currently blocking DSR at 0.85 → 0.95. But
  that is a book-level integration story, not a standalone strategy.
* If the universe expanded beyond 9 SPDR sectors to include **country ETFs, style factors, or
  a bond-vs-equity switch** (still using the credit signal as the tilt driver), the signal
  might have more room to make an idiosyncratic play. That is a different design.
* If we had a **more forward-looking credit signal** (implied HY-IG spread rather than the
  price-based proxy — needs an options / vol-of-vol source not currently in the free tier),
  the 2008 warmup issue disappears.

## What we did NOT do (discipline)

* Did NOT cherry-pick the backtest start to skip 2008 (the strategy's worst period).
* Did NOT tune parameters after seeing the OOS results.
* Did NOT report a single-sector cherry-pick as headline.
* Did NOT retry with different credit windows / thresholds until Sharpe crossed 0.5.

## References

* Longstaff & Neis (2007), *Corporate Yield Spreads*, Journal of Finance
* Adrian, Boyarchenko & Giannone (2019), *Vulnerable Growth*, AER
* Jegadeesh & Titman (1993), *Returns to Buying Winners*, Journal of Finance
* Repo prior: `research/multi_asset_book_e2e.py` — the 5-sleeve book that this was intended
  to complement as a "positive-skew, credit-aware" leg.
