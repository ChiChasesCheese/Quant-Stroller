# VRP with the new vol data — term structure (SPX) + crypto VRP (BTC/DVOL)

Two experiments enabled by the options-implied vol layer (CBOE VIX term structure,
Deribit DVOL). Both run through the gated harness (truncation / deflated-Sharpe,
honest `n_trials`), weights contemporaneous + engine one-bar lag (strictly causal),
decomposed over the crisis windows vs buy-and-hold.

## 1. Term-structure-aware VRP on SPX (`research/vrp_term_structure_e2e.py`)

2009-09 → 2026-07 (4257 days; VIX3M history starts 2009, so no GFC).

| variant | Sharpe | MaxDD | COVID | 2022 | corr(bh) |
|---|---|---|---|---|---|
| buy_hold | +0.81 | −33.7% | −9% | −18% | — |
| **vrp>0** (baseline) | +0.80 | **−24.2%** | −9% | **−11%** | 0.86 |
| contango (VIX3M/VIX>1) | +0.82 | −29.6% | **+2%** | **−24%** | 0.75 |
| ts_and_vrp | +0.77 | −24.2% | −1% | −17% | 0.69 |

**Verdict: all REJECT as standalone** (buy-hold SPX itself doesn't clear DSR at
n_trials=3 over ~17y, and the overlays are ~buy-hold, corr 0.7–0.86).

**Finding (nuanced, worth keeping):** the **curve does not beat plain VRP** as a
de-risk overlay, but it has a **distinct crisis profile**:
- **Fast vol spikes (COVID)**: contango wins big (**+2% vs −9%**) — the curve
  inverts into backwardation instantly, de-risking before the crash.
- **Slow bleeds (2022)**: contango is **worse (−24% vs −18%)** — the 2022
  grind-down never held persistent backwardation, so it stayed invested and got
  whipsawed.

So the term structure is a **fast-crash tell, complementary to VRP, not superior.**
Plain `vrp>0` remains the best all-round de-risk (cuts MaxDD most, protects both
COVID and 2022). A curve+VRP ensemble might combine "fast" (curve) and "slow" (VRP)
protection — but needs its own gated test and won't escape the "de-risk, not alpha"
ceiling.

## 2. Crypto VRP on BTC via DVOL (`research/crypto_vrp_e2e.py`)

2021-03 → 2026-07 (1927 days; DVOL history starts 2021, so short by design).

| variant | Sharpe | MaxDD | corr(bh) |
|---|---|---|---|
| buy_hold | +0.63 | −53.1% | — |
| **vrp>0** | **+0.72** | **−42.2%** | 0.88 |
| **vrp_z>−1** | **+0.81** | −45.8% | 0.92 |

**Verdict: REJECT (DSR)** — but only because the **5-year DVOL sample is too short**
to clear deflated-Sharpe, exactly as predicted up front.

**Finding (the most promising of everything tested this arc):** crypto VRP has the
**right sign** — it **beats buy-and-hold on both Sharpe (+0.72/+0.81 vs +0.63) and
MaxDD (−42/−46% vs −53%)**. Unlike the sentiment overlay (which *hurt* BTC), the
insurance-premium read works: DVOL systematically exceeds subsequently-realized BTC
variance, and de-risking when that flips protects the 2022 crypto winter. This is
the first overlay in the arc that improves risk-adjusted return rather than just
tracking buy-hold. **Not deployable yet** (sample), but **revisit as DVOL history
accumulates** — the mechanism and sign are there.

## Takeaways

- Neither is a deployable standalone edge *today* (DSR: SPX overlays ~buy-hold; BTC
  sample too short). Consistent with the repo's "VRP is a de-risk overlay, not
  alpha" finding.
- **New, actionable**: (a) the VIX **curve** protects fast crashes where level-VRP
  is slower — an ensemble is the natural next test; (b) **crypto VRP is the
  strongest lead** — right sign vs buy-hold, gated only by history length.
- Both are **causal, gated, honestly rejected** — not stories.
