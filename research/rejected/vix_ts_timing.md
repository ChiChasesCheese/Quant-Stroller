# VIX term-structure timing on a US-ETF basket — REJECTED

**Date**: 2026-07-02
**Branch**: `claude/stoic-carson-7cdlvd` (research)
**Code**: `src/quant/alpha/vol_term_timing.py` + `research/vix_ts_timing_e2e.py` + `tests/test_vol_term_timing.py`
**Reason from BACKLOG**: This is the first strategy off the freshly-committed VIX term-structure
data (P2 → data landed 2026-07-02). The BACKLOG explicitly asked for either a term-structure-aware
VRP overlay OR a vol-carry play; this note documents the term-structure-aware overlay attempt.

## Thesis

Ratio `TS = VIX3M / VIX` reads the option-implied risk expectation at two maturities. Contango
(`TS > 1`) is calm; backwardation (`TS < 1`) is a well-documented stress tell that historically
precedes the deepest equity drawdowns. Hypothesis: a strictly-causal, binary long/flat rule on
this ratio produces a **positive-skew defensive overlay** — precisely what the multi-asset book
(`research/multi_asset_book_e2e.py`) diagnosed as missing at DSR 0.85.

Mechanism distinct from what's already been tried in the repo:
- Not Moreira-Muir vol targeting (rejected PR #45): MM reads REALIZED vol, we read implied.
- Not the VRP overlay (accepted): VRP is implied-minus-realized, we're far-minus-near implied.

## Setup

- **Signal**: `TS = VIX3M / VIX` (via `quant.macro.indicators.vol_term_structure`), engine adds one-bar shift.
- **Position rule**: `TS >= threshold` (default 1.0) → equal-weight long SPY+QQQ+IWM (basket gross = 1.0); else 0.
- **Basket**: SPY + QQQ + IWM — three US-ETF traditional-market anchors, all handed the SAME market-wide signal (so the basket confirms the mechanism generalizes across large / tech / small caps rather than hiding a single-name winner).
- **Sample**: 2009-09-18 → 2026-06-26 = 4218 trading days (VIX3M starts 2009-09).
- **Backtest**: `run_experiment` 5-fold expanding + a manual 70/30 split; costs 5bps default with a 2.5 / 10 (2×) / 20 bps sweep; threshold and smoothing sweeps.
- **Regimes measured**: 2018 vol-shock, 2020 COVID, 2022 hike bear, 2023 SVB.

## Result (basket, threshold=1.0, smooth=1, 5bps)

| Metric | VIX-TS timing | Buy-and-hold (same basket) |
|---|---|---|
| OOS Sharpe | +0.64 | +0.72 |
| Sortino | +0.83 | — |
| CAGR | +9.8% | — |
| MaxDD | -36.8% | -34.4% |
| Skew of daily returns | **-0.37** (target: positive) | — |

**Standalone Sharpe is LOWER than pure buy-and-hold.** The overlay bleeds cost + whipsaw against
being long a well-behaved decade of equities.

### Cost sensitivity — survives 2×, but that's not enough

| Fee | Sharpe | CAGR |
|---|---|---|
| 2.5 bps | +0.66 | +10.14% |
| 5.0 bps (headline) | +0.64 | +9.79% |
| **10.0 bps (2× cost)** | **+0.60** | **+9.07%** |
| 20.0 bps | +0.52 | +7.66% |

Guard-condition (II) `2× cost still positive` PASSES — but is empty comfort when the standalone (I) fails.

### 5-fold OOS — huge dispersion

Fold Sharpes: `-0.46, +2.10, -0.44, +1.37, +0.92`. Best-worst gap +2.56, **worst fold -0.46** —
inside the "not disastrous" sanity floor but negative, and the pattern is characteristic of a
signal that mostly rides beta with occasional big lucky wins on the few backwardation exits.

### 70/30 split

Train Sharpe +0.47, test Sharpe +1.12 — the test happens to include a good backwardation-signal
run in 2023. Not evidence of edge: the 5-fold breakdown shows this is one of many similarly
sized swings.

### Parameter stability — too wide

| Threshold | Sharpe | MaxDD |
|---|---|---|
| 0.95 | +0.86 | -29.8% |
| **1.00 (headline)** | **+0.64** | **-36.8%** |
| 1.02 | +0.46 | -37.4% |
| 1.05 | +0.50 | -34.6% |

Neighbor variance ≈ 35–65% off the headline — outside the ≤30% guardrail. The 0.95-threshold
"best" is a small in-sample re-fit, not a robust improvement.

### Smoothing sweep — modest robustness, no rescue

| Smooth window | Sharpe | MaxDD |
|---|---|---|
| 1 (raw) | +0.64 | -36.8% |
| 3 | +0.70 | -31.2% |
| 5 | +0.71 | -28.3% |
| 10 | +0.55 | -31.4% |

Smoothing 3–5 bars nudges Sharpe by ~10% and cuts MaxDD by ~8 pts — real but nowhere near what's
needed to clear (I).

### Regime breakdown — 2022 negative, disqualifies the defensive claim

| Regime | Window | Total return | Sharpe | MaxDD |
|---|---|---|---|---|
| vol_2018 | 2018-02→04 | **-5%** | -1.48 | -10% |
| covid_2020 | 2020-02→04 | +3% | +1.08 | -5% |
| **hike_2022** | 2022 full year | **-31%** | -1.27 | **-35%** |
| svb_2023 | 2023-03→05 | +5% | +1.24 | -6% |
| full | 2018-02→2026-06 | +118% | +0.64 | -37% |

**2022 catastrophically negative** — the flagship defensive test. The mechanism failed exactly
where a defensive overlay must succeed. Root cause: the 2022 bear was slow and grinding; VIX
stayed in the mid-20s while VIX3M mostly held above it, so the term-structure was in contango
essentially the whole way down. The strategy stayed fully long the basket through -31%. The
handful of intra-year backwardation blips got whipsawed.

### Correlation with buy-and-hold — 0.79

Way too high to count as a diversifier (need < 0.4). Since the strategy is long ~92% of trading
days (backwardation is 7.7% of the sample), returns essentially track the basket.

### DSR gate — FAIL

`deflated_sharpe: Sharpe 0.64, P(real|5 trials)=0.74 (need 0.95)`.

### Acceptance verdict

| Criterion | Result |
|---|---|
| (I) Independent alpha: basket OOS Sharpe ≥ 1.0, worst fold ≥ 0, DD ≤ 30% | **FAIL** (0.64, -0.46, 36.8%) |
| (I) Real diversifier: basket OOS Sharpe ≥ 0.5 AND corr < 0.4 vs BH | **FAIL** (corr 0.79) |
| (II) 2× cost survives | PASS (0.60) |
| (II) Crisis positive: 2022 total return > 0 | **FAIL** (-31%) |
| (II) Worst fold not disastrous (> -0.5) | PASS (-0.46, borderline) |

**Overall: REJECT** — fails (I) both ways AND fails (II) crisis-positive.

## Why the mechanism failed (honest post-mortem)

1. **Contango is the default state (92% of days)** — a binary long/flat rule on a signal that
   fires 8% of the time is mostly cost drag + whipsaws + rare wins on true-positive
   backwardations. That regime imbalance makes it structurally hard for the rule to add material
   value on the base rate.
2. **Backwardation is a coincident signal for tail events, not a leading one for slow bears.**
   The 2022 hike bear was a slow grind driven by rate re-pricing, not a vol shock; VIX3M/VIX
   stayed in contango most of the year while stocks slid. The overlay had no way to see rate
   risk with an option-implied vol signal.
3. **Whipsaws in benign regimes.** Brief backwardation dips (a few days) followed by quick snap-
   backs cost turnover without avoiding meaningful drawdowns.
4. **Basket dilution but no true cross-market test.** SPY / QQQ / IWM are all US equity — the
   basket confirmed the mechanism was uniform, not that it generalized to different return
   sources. A truly orthogonal test (FX, bonds, gold) would need a different mapping from the
   signal to positions and wasn't attempted here.

Overall the term-structure ratio is a rich data source, but as a DAILY BINARY OVERLAY on a
long-equity basket it doesn't add material value. This lines up with the BACKLOG's meta-finding:
"任何朴素、公开数据、单因子,在任何市场都不是可部署 edge" (line 233).

## What would be worth trying next (NOT in this session)

- **Regime-conditional MAGNITUDE, not binary flag** — treat `TS - 1` as a continuous vol-scaling
  input instead of a hard flip. But this collapses into a Moreira-Muir-lookalike and PR #45
  ruled that family out already.
- **Term-structure-signal on VOL-CARRY (VXX/SVXY roll)** — the other half of the BACKLOG C9 note.
  That's a short-vol harvest with NEGATIVE skew, so it would worsen (not help) the book's
  diagnosed problem — a strategic dead-end from the perspective of the current book gap.
- **Cross-market rotation instead of long/flat**: contango → SPY basket, backwardation → TLT
  or GLD (a true crisis-convex asset). This might actually add positive skew — but it needs a
  proper study with all three legs modeled and dedicated data-quality checks on TLT/GLD's
  behavior across the 2022 rate regime (where TLT itself crashed -30%). It's also a genuinely
  different strategy, not a tweak of this one.
- **Combine the ratio with credit stress** — `macro_risk_off_score` composite. But that's what
  `MacroRegimeOverlay` already tries, and per line 264 that overlay HURT the book skew. Same
  dead-end.

The honest read: the option-implied term-structure alone doesn't beat buy-and-hold on daily US
equity. Rerun conditions: a genuinely different mechanism (event-conditional, cross-asset
rotation, or as one input in a wider multi-factor model), not a threshold tweak.

## BACKLOG update

Move under REJECTED: "VIX term-structure timing (binary long/flat) — 2026-07-02, one more single-
factor / single-signal REJECT. See `research/rejected/vix_ts_timing.md`. Signal itself is real
(backwardation IS a stress tell) but a daily binary overlay on US equity doesn't clear (I) —
Sharpe 0.64 < buy-hold 0.72, corr 0.79, 2022 -31%, DSR P=0.74. Cross-asset rotation variant
remains untried."
