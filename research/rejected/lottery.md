# REJECTED — MAX / lottery-preference cross-sectional L/S (Bali-Cakici-Whitelaw 2011) on US large-cap survivor basket

**Date:** 2026-07-10   **Branch:** `agent/research-2026-07-10-lottery`
**Scripts:** `research/lottery_e2e.py`
**Code:** `src/quant/alpha/lottery.py` (`MaxLottery` Factor + `max_lottery_ls_weights` cross-sectional builder), `src/quant/strategy/lottery_anomaly.py` (`LotteryAnomaly` strategy), `tests/test_lottery.py` (19 tests, all pass; strict lookahead-truncation invariance covered at both single-name and panel level)
**Verdict:** REJECT under the routine's strict acceptance (I) + (II). Not a marginal miss — the L/S is *catastrophically negative* on the tested universe (basket 5-fold OOS Sharpe **−0.725**, worst-fold **−1.188**, MaxDD **−78.9%**), and the failure mode is diagnostic rather than statistical noise.

## What we tried

The cross-sectional MAX-lottery anomaly of Bali-Cakici-Whitelaw (2011 JFE): sort stocks each month by ``MAX_20 = max daily simple return over the trailing 20 trading days``, long the bottom-quintile MAX names, short the top-quintile MAX names, dollar-neutral, monthly rebalance. Universe = the 74 US large-cap individual stocks in the committed `market_data/us/stock` baseline (ETFs excluded); date range 2005-01-02 → 2026-06-24 (21.5 y, 5 401 bars); costs 5 bps / side base, 10 bps / side robustness. Signal derivation, causality invariants and rebalance gating are unit-tested (`tests/test_lottery.py`, 19 tests).

## Why this is not a repeat of the three cross-sectional factors already REJECTED on the PIT panel

The 2026-07-09 `research/rerun_cross_sectional.py` rejected BAB (β-ranked), residual momentum (12-1 net of market β), and 52-week high (George-Hwang) on the clean PIT `sp500_pit_adjusted` panel. MAX is *not* any of those:

* BAB uses systematic risk β; MAX uses the single most extreme return in the past month.
* Residual momentum uses the *level* of 12-1 return net of β; MAX ignores the sum entirely, keying on tail.
* 52-week high uses close relative to trailing max *price*; MAX uses trailing max *daily return*.

Bali-Cakici-Whitelaw's Fama-MacBeth regressions show MAX has independent predictive power after controlling for β, σ, size, B/M and 12-1 momentum. The intended mechanism (idiosyncratic-skewness preference, Kumar 2009; Boyer-Mitton-Vorkink 2010) is distinct.

So this is a legitimately new cross-sectional factor to test in this repo. It had not been through the framework's DSR gate before.

## The three-way failure

### 1. Basket-level 5-fold OOS: catastrophic

| fold | window | Sharpe |
|---|---|---|
| fold 1 | 2015-09-25 → 2017-11-14 | **−1.164** |
| fold 2 | 2017-11-15 → 2020-01-09 | **−1.188** |
| fold 3 | 2020-01-10 → 2022-03-02 | +0.180 |
| fold 4 | 2022-03-03 → 2024-04-25 | −0.709 |
| fold 5 | 2024-04-26 → 2026-06-24 | **−1.136** |
| **mean** | — | **−0.803** |
| **worst** | — | **−1.188** |

Full-basket OOS (all folds concatenated): Sharpe **−0.725**, CAGR **−12.4%**, MaxDD **−78.9%**.
Gated `run_experiment` (family `lottery_max20`, `n_trials=8`, US 5 bps): **REJECT**, `deflated_sharpe` FAIL.

### 2. 70/30 walk-forward: no in-sample vs out-of-sample gap that could rescue a re-tuning

* Train Sharpe (2005-01-02 → 2020-01-10) = **−0.719**
* Test  Sharpe (2020-01-10 → 2026-06-24) = **−0.524**

Both halves are decidedly negative; there is no in-sample over-fit story that could save this by better regularisation.

### 3. Cost sensitivity + parameter stability

* At 2 × cost (10 bps / side) full-OOS Sharpe = **−0.820**, worst fold **−1.298**. II gate FAIL.
* Parameter sweep MAX-N ∈ {10, 20, 30, 40}: Sharpe {−0.65, −0.73, −0.92, −0.91}. Best-vs-worst relative gap **42.9%** (> the 30% stability requirement) *and* every point is negative — this is not a stability failure hiding a workable configuration, it is a stability failure around a *stable loss*.
* Quantile-width robustness q ∈ {0.1, 0.2, 0.3}: Sharpes {−0.66, −0.73, −0.62}. No workable slice.

### Regime decomposition (base, 5 bps)

| regime | n_days | Sharpe | total_ret | MaxDD |
|---|---|---|---|---|
| 2005-2009 (incl GFC) | 0 | — | — | — (basket had insufficient full-coverage bars pre-2012 for the L/S) |
| 2010-2019 (recovery + QE) | 1074 | **−1.170** | **−50.1%** | −52.1% |
| 2020-2021 (Covid + tech boom) | 505 | +0.202 | +4.2% | −17.1% |
| 2022 (Fed hike bear) | 251 | +0.320 | +4.7% | −19.7% |
| 2023-2025 (AI rally) | 752 | **−1.313** | **−48.8%** | −50.5% |

There *is* a mildly positive regime (2020-2022, +0.20/+0.32) — but it is bracketed by two disastrous decade-scale losses (2010s +2020s recoveries). This is not a defensive book: the 2022 positive is tiny, and the strategy loses **half its capital in each of the two large-cap growth regimes** (2010s and 2023-25).

## Root cause: this L/S is a levered short of the survivor bias

The correlation of the strategy's OOS daily returns with SPY buy-and-hold is **−0.517**. On a survivor-biased large-cap panel this is diagnostic: past-month lottery names (high MAX_20) in this universe *are* the names that ended up with the highest cumulative returns — NVDA, META, AMD, MSFT, TSLA-adjacent — and shorting them systematically means shorting the very cap-weighted engine of the survivor basket. The low-MAX bucket ends up dominated by staples / utilities / value (KO, PG, JNJ, XOM), which structurally lagged growth in 2010-2019 and 2023-2025. The strategy is not a lottery-preference anomaly here, it is *cross-sectional low-vol growth-avoidance*, and low-vol has been REJECTED on the clean PIT panel already.

The long-only variant (drop the short leg, keep only the low-MAX bucket) confirms the diagnosis:

* Long-only full-OOS Sharpe = **0.684**, CAGR 9.6%, MaxDD −30.9%.
* All 5 OOS folds positive (worst-fold 0.329).
* But correlation with SPY = **+0.819**.

Long-only survives every single gate *except* the diversifier one (corr < 0.4) and the standalone Sharpe (0.684 < 1.0 for I.1, ≥ 0.5 for I.2 but fails corr). It looks like a value tilt on SPY, priced accordingly. Given (a) BAB / residual-momentum / 52wh have already been REJECTED on the clean PIT panel, and (b) low-MAX in this survivor sample is degenerate with low-vol, the long-only version does not clear the bar either — it fails criterion I.1 (Sharpe < 1.0) *and* I.2 (corr with SPY > 0.4).

## Failure taxonomy

| criterion | required | measured | verdict |
|---|---|---|---|
| I.1 basket OOS Sharpe ≥ 1.0 (5 bps) | ≥ 1.0 | **−0.725** | FAIL by 1.7 σ |
| I.1 worst-fold ≥ 0 | ≥ 0 | **−1.188** | FAIL by more than the target |
| I.1 MaxDD ≤ 30% | ≤ 30% | **78.9%** | FAIL by ~50 percentage points |
| I.2 basket OOS Sharpe ≥ 0.5 (5 bps) | ≥ 0.5 | **−0.725** | FAIL |
| I.2 corr with SPY < 0.4 | < 0.4 | −0.517 (abs 0.517) | FAIL (magnitude, not sign) |
| II survives 2× cost | Sharpe > 0 at 10 bps | **−0.820** | FAIL |
| II basket headline (not single-name) | — | basket used | PASS |
| II regime 2022 positive if defensive | — | +0.320 (defensive claim not made) | N/A |

## What would rescue the mechanism (conditions for a legitimate re-visit)

None of these are cheap; a re-visit should have at least (a).

* (a) **True PIT SP500 universe.** The survivor-biased large-cap panel is the culprit for the strategy being an inverse-beta bet. On the survivorship-free panel used by `research/rerun_cross_sectional.py`, delisted names (real bankruptcies with genuine +30% pre-collapse lottery prints) would dominate the short leg, and the mechanism could show through — the LEH / ENRN / MF pattern. BAB/residual-mom/52wh all failed there too, so any test needs a proper `n_trials` haircut in the same family lineage.
* (b) **Neutralization to β and σ before ranking.** Bali-Cakici-Whitelaw's canonical evidence needs β/σ controls; on a small-N survivor basket the raw MAX ranking is heavily contaminated by β. A residualized MAX (regress MAX on β + σ, use the residual) may separate the lottery-preference channel from the beta/vol channel. On this dataset it will still lose to the survivor bias, but it removes the confound.
* (c) **Include mid- and small-caps.** The classic MAX evidence is strongest in the smaller half of the market — retail lottery preference is a mid/small-cap phenomenon. A large-cap-only test undermines the mechanism. Would require the PIT SP600 or Russell 2000 constituent panel we do not have committed.

## What we learnt without needing to re-do it

* Cross-sectional MAX / lottery / idiosyncratic-skewness anomalies on **large-cap surviving US stocks are dominated by their inverse loading on the tech-growth winners** that drove those survivors' cumulative returns. This is a specific instance of the more general finding already in the BACKLOG: static cross-sectional factors on the sp500-pit universe (BAB / residual-mom / 52wh) do not survive DSR — and MAX joins them.
* The L/S dollar-neutral construction sign-flipped the strategy's SPY correlation to −0.517 — still a magnitude-based FAIL of the corr < 0.4 diversifier gate. **"Dollar-neutral" is not "market-neutral": the L/S loaded net-short growth beta, which is a direction, not a lack of one.** File this under the same lesson as the BACKLOG's "corr < 0.4 is not a free pass" — corr < 0 with |corr| ≥ 0.4 is still directional.
* The framework's gates function as advertised on a clean REJECT: `run_experiment` REJECT-ed both cost variants; per-fold expanding OOS made the worst-fold (−1.19) visible instead of hidden in an average; the parameter-stability sweep exposed that the negative sign is stable, not the value. This is the "nothing here" case working correctly.

## Reusable artifacts (kept in source tree despite REJECT)

* `quant.alpha.MaxLottery(window)` — single-name Factor; publishable through the alpha catalog for downstream mining pipelines (qlib_lab, alpha_zoo).
* `quant.alpha.max_lottery_ls_weights(...)` and `quant.strategy.LotteryAnomaly(...)` — parameterized cross-sectional L/S builder; may be re-used if / when a true PIT SP500 panel is committed and the (a)/(b)/(c) preconditions above are met.
* `tests/test_lottery.py` — 19 tests including the truncation-invariance gate; keep as spec for the factor's contract.
