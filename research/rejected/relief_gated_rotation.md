# REJECTED — Relief-gated relative rotation (QQQ vs DIA)

**Date:** 2026-07-18   **Ticket:** qs-i2c (US, QQQ/DIA)
**Code:** `src/quant/strategy/relief_gated_rotation.py`
**Script:** `research/pods/podC_relief_rotation/eval.py` (+ `results.json`); pod runner in alpha-fleet batch.
**Verdict:** REJECT under the routine's strict acceptance (I)+(II). The gate is **pure noise**: it does
not beat its own un-gated twin baseline, and the ~0.79 Sharpe it appears to have is entirely tech beta,
not alpha. This **falsifies the hypothesis that this macro/relief gate adds edge** over naive momentum.

## What we tried

A **relief-gated relative rotation** between QQQ (growth) and DIA (value): rather than naive relative
momentum (which is crowded and dies after costs), *condition* the growth-vs-defensive tilt on a
macro/volatility/credit "relief vs stress" regime score. When financial conditions ease, tilt growth;
when they tighten, tilt defensive.

- **Regime score:** average of three lagged gauges from the committed macro store — **VIX** (option-
  implied fear), **credit** (`log(LQD/HYG)`, an ETF proxy for spreads), and the **term spread** (long
  minus short UST yield). All inputs lagged one day; leakage guarded by a truncation-invariance test.
- **The decisive control:** the whole pitch is *incremental* edge, so the gated strategy must beat its
  **un-gated twin** (`gate_weight = 0`, identical code path = naive relative momentum). If it can't
  beat its own baseline, the gate is noise.
- **Data:** QQQ / DIA daily 2005→2025 + committed macro series (VIX / UST / HYG / LQD).

## Result — the gate is noise; the level is tech beta

| metric | value |
|---|---|
| **gated Sharpe** | **0.788** |
| **un-gated twin baseline Sharpe** | **0.789** |
| **Δ (gated − baseline)** | **−0.0007** |
| **correlation, gated vs baseline** | **0.9955** |
| 5-fold OOS Sharpe (per fold) | [0.97, 0.66, 1.06, 0.36, 0.94] |
| worst fold | 0.36 |
| Sharpe @ 2× cost | 0.733 |
| correlation vs QQQ buy-and-hold | **0.957** |
| GFC 2008 Sharpe | **−0.55** |
| universe size | 2 symbols (audit **WARN**: not a basket) |
| n_trials (pre-registered) | 10 (1 baseline + 3×3 grid; DSR haircut applied for the search) |

## Why — the two headline numbers kill it, in two different ways

1. **The gate adds nothing (the core finding).** Gated 0.788 vs un-gated 0.789 → **Δ = −0.0007**, and
   the two equity curves are **0.9955 correlated**. The conditioning layer is *statistically
   indistinguishable from doing nothing*. If it were signal, gating on regime would move the curve;
   it doesn't. **The gate is noise.**
2. **The level is beta, not alpha.** The ~0.79 Sharpe both versions share is **0.957 correlated with
   just holding QQQ** — it's the payoff of a 20-year tech bull market, i.e. tech beta. Strip that and
   there is no alpha. The GFC 2008 Sharpe of **−0.55** confirms it: no defense when it mattered.
3. **Not even a real basket.** Universe = 2 symbols (audit WARN); this is a single relative-value
   pair dressed as a rotation, with no cross-sectional breadth.

**Economic reading — the honest lesson:** *not all conditioning is useful.* The intuition "gate
momentum on macro relief and you'll beat naive momentum" is appealing, but **this gate design is pure
noise** — it fails to beat its own un-gated twin, and what looks like performance is 20 years of tech
beta. This is a clean **falsification of the "conditioning/gating is the frontier" assumption**, at
least for this gate.

## When it would be worth revisiting

- **A gate that actually moves the curve.** The pre-registered kill criterion did its job: any future
  gate must beat its un-gated twin by a *real* margin (not Δ ≈ 0, not ρ ≈ 0.996). A different regime
  variable (e.g. a genuine OAS spread, funding-liquidity, or a cross-asset stress index) *might*, but
  the burden of proof is the twin-baseline test.
- **A real basket, beta-hedged.** Two ETFs cannot carry a rotation claim. A broader growth/defensive
  cross-section, beta-hedged so the 0.957 QQQ correlation is removed, would at least isolate whatever
  conditional alpha exists — but only if the twin-baseline gate test passes first.
- Do **not** re-quote the 0.79 Sharpe as a strategy result — it is tech beta shared by the un-gated
  baseline, and the gate contributes **−0.0007**.
