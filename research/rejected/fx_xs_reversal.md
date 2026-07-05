# REJECTED — G10 FX cross-sectional short-horizon reversal

**Date:** 2026-07-05  **Script:** `research/fx_xs_reversal_e2e.py`
**Verdict:** REJECT. Every acceptance-criterion check fails; the signal is a weak, cost-fragile
partial-mean-reversion that DSR correctly refuses to endorse.

## What we tried (mechanism-clear, pre-registered)

BACKLOG C5 (P1). Mechanism: over-reaction to news / order-flow shocks in developed FX partially
reverts within 5–10 days. Rank G10 currencies by trailing 5-day log return, LONG the biggest
losers, SHORT the biggest winners, dollar-neutral, **weekly** rebalance (daily rebalance was
already flagged in BACKLOG as fragile — reversal is cost-sensitive).

Why this angle was worth a proper test:
- **BACKLOG cross-sectional reversal REJECT (#9,25,51,56)** was on equities, where the long side
  was a beta-drenched "buy the dip on a decade of winners" tilt (SPY corr 0.71, 2022 −0.58).
  Developed FX has no market-beta drift long-run, so a dollar-neutral L/S cannot smuggle in a
  beta bet.
- Majors trade at ~2bps one side (yaml: `fx_spot.yaml → taker_bps: 2`) vs equity ~5bps → the
  same reversal signal has a much lower cost wall in FX.
- The BACKLOG carry/value verdicts were on *macro* factors; short-horizon reversal is a *flow*
  factor. Distinct mechanism.

Discipline collar (all pre-registered before running):
- **Panel:** Fed H.10 daily via `raw.githubusercontent.com/datasets/exchange-rates`, 1971→2026,
  10 developed floaters (AUD, CAD, DKK, EUR, JPY, NZD, NOK, SEK, CHF, GBP). No managed / pegged
  / EM currencies. CHF masked 2011-09-01 → 2015-02-28 (SNB EUR/CHF floor + un-peg jump).
- **Headline params:** `lookback=5, frac=0.3, rebalance="weekly", fee=2bps` — pre-registered,
  no cell-selection.
- **Multiple-testing:** the (lookback × frac) grid was 12 cells; DSR was booked with n_trials=12.
- **Basket-only headline:** no single-currency cherry-picking.

## Result — five collar hits, five REJECTs

| check | headline result | criterion | verdict |
|---|---|---|---|
| **run_experiment (5-fold, purged, embargo=10)** | Sharpe **+0.125**, DSR prob **0.16**, gate **FAIL** | DSR ≥ 0.95 | FAIL |
| **5-fold OOS Sharpe per fold** | fold 1 +0.45, **fold 2 −0.23**, fold 3 +0.16, fold 4 +0.41, fold 5 +0.01 | worst-fold ≥ 0 | FAIL |
| **70/30 forward split** | train Sharpe **−0.32**, test Sharpe +0.18 | train and test both positive & consistent | FAIL |
| **2× cost stress (2 → 4bps)** | Sharpe collapses **+0.12 → −0.02** | edge survives 2× cost | FAIL |
| **2022 hike-bear regime** | cum_ret **−12.0%**, Sharpe **−0.55** | if defensive claim, 2022 ≥ 0 | FAIL (any "flow" story predicting positive risk-off performance falsified) |
| parameter-neighbour dispersion | best cell (3d/20%) Sharpe 0.29, mean of ±2-lookback / ±0.1-frac neighbours 0.19 → **rel-dev 33%** | ≤ 30% | FAIL (borderline) |

Baseline sanity:
- **SPY correlation ρ = −0.07** over 475 joint days — so `criterion 2` (real diversifier at
  Sharpe ≥ 0.5) is also out of reach: standalone Sharpe is a rounding-error-away-from-zero
  and BACKLOG's new discipline explicitly rejects "low-corr + Sharpe ≈ 0" as pseudo-alpha.

## Why it fails — the mechanism is directionally right but tiny

Four of five OOS folds are positive and COVID (2020–2021) Sharpe +0.56 is real — the
over-reaction / partial-mean-reversion effect **does exist** in developed FX. But:

1. **Signal-to-noise is too weak for weekly rebalance.** The full-sample Sharpe (net of 2bps)
   is +0.12 — below any deployment threshold. The DSR benchmark is 0.31 for n=12 trials, and
   we're well under it.
2. **2022 tape kills it.** Aggressive Fed hikes drove persistent JPY / EUR losses (not
   reversals) — the "biggest loser" bet became a "sell to the well-informed macro flow" bet.
   The mechanism (retail order-flow over-reaction) is dominated by macro-driven trend in
   regimes where the news is real, not noise.
3. **The cost wall is the real ceiling.** At 4bps (two majors × 2bps, still generous) the
   edge is negative. FX cost is 3–4bps in retail reality, not the 2bps ECN quote — so this is
   negative net of realistic cost even in the median regime.
4. **Best-neighbour cluster is not stable.** The parameter grid finds its best at (3d, 20%),
   not the pre-registered (5d, 30%), and the neighbour spread is > 30%. Classic sign of the
   surface being flat / noisy rather than a stable ridge.

## When to reconsider

- If someone finds **intraday** FX data with realistic ECN fills. This is a short-horizon
  effect and daily bars average away the actual over-reaction. `IntradayStore` exists but FX
  intraday is not yet ingested — BACKLOG's R2 line is the enabler.
- If the retail-flow story can be replaced with a **cleaner over-reaction proxy** — e.g.
  reversal only after specific event surfaces (central bank surprise, CPI print). That's a
  data-gated event-driven variant, not a naive daily-bar reversal.

## What this closes

BACKLOG `## TODO / P1 · C5` → **REJECTED**. No further work on naive cross-sectional
short-horizon FX reversal — a decade of failed reversal PRs (#9, #25, #51, #56 on equities;
CN monthly #cn_factors_e2e) plus this developed-FX confirm the family verdict: cross-sectional
reversal without a specific event trigger is a cost-eaten null. Any future "reversal" idea must
tie to a specific catalyst.
