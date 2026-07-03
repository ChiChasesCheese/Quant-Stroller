# REJECTED — Idiosyncratic-Vol (IVOL) low-vol on US mega-caps: real anomaly, wrong universe

**Date:** 2026-07-03  **Script:** `research/ivol_lowvol_e2e.py`  **Branch:** `agent/research-2026-07-03-ivol-lowvol`
**Verdict:** REJECT as a standalone lead AND as a diversifier. The Ang-Hodrick-Xing-Zhang
(2006) anomaly is real in the academic literature; the committed 89-name US mega-cap
universe just does not have enough cross-sectional dispersion to express it net of cost,
and even the long leg it does produce is +0.95 correlated with SPY.

## What was tried

The pre-registered hypothesis was AHXZ 2006: stocks with LOW residual (after removing
market beta) volatility earn positive risk-adjusted returns. It is distinct from BAB
(which sorts on beta itself) and from raw-total-vol low-vol (which loads mostly on low
beta, making it a BAB dressing). The pure-idiosyncratic-vol piece has its own literature
and had never been gated standalone in this repo — only inside the multistrat5 book
(monthly wide universe, `research/multistrat5_book_e2e.py`), where it scored −0.14 and was
absorbed into the sleeve verdict.

Signal / universe / cost stayed on canonical values so `n_trials` counted honestly:
- **Panel:** the 89 US names committed under `market_data/us/stock/*/1d` (2004-01 → 2026-06).
- **Feature:** rolling 60-day residual std vs the equal-weight cross-sectional market
  proxy, computed vectorially from `var(r_i) − beta² · var(r_m)` (population moments,
  ddof=0 throughout, so the analytical identity holds).
- **Weight rule:** equal-weight top-quintile (frac=0.2) of LOWEST IVOL, rebalanced on the
  first trading day of each month via `monthly_long`.
- **Frictions:** 5 bps per unit turnover; ran the standard 5-fold purged/embargoed OOS
  through `run_experiment`.
- **Cross-check:** dollar-neutral long-low − short-high IVOL, same universe.

Feature-side sanity tests (see `tests/test_cross_section.py`): shape/dtype, zero-market
identity (all names = market ⇒ IVOL = 0), beta-only names (B = 2·A ⇒ IVOL(A) = IVOL(B) = 0
even though total vol differs 2×), truncation invariance (no lookahead), all-NaN / empty
panels.

## Result — under tight-standards, both criteria fail

```
[1] HEADLINE long-only low-IVOL basket        OOS Sharpe +0.70   MaxDD −33.3%
    gate: deflated_sharpe FAIL (P=0.86 vs 0.95 threshold, n_trials=6)
[2] Per-fold Sharpe    +0.59  +0.73  +0.75  +0.39  +1.17          worst +0.39 (OK)
[3] 2× cost robustness   Sharpe +0.69                             cost-robust (OK)
[4] Parameter stability  Sharpe range +0.64…+0.72                 8% deviation (OK)
[5] Regime breakdown:
        rally_2020_21    Sharpe +1.85   total +48.5%
        recovery_2023_25 Sharpe +1.24   total +54.3%
        hike_2022        Sharpe −0.51   total −11.2%              defensive claim FAILS
        covid_2020       Sharpe −0.33   total  −8.6%
[6] Correlation with SPY (proxy for existing book equity leg)  ρ = +0.95
[7] Long-short dollar-neutral cross-check          OOS Sharpe −1.05   MaxDD −80.7%
[BENCH] SPY raw Sharpe +0.54 (CAGR 8.7%, MaxDD −56.5%),  QQQ raw Sharpe +0.72.
```

Against the routine's tight-standards spec:
- **(I)/1 (standalone alpha, headline OOS ≥ 1.0):** FAIL — long-only 0.70, long-short −1.05.
- **(I)/2 (real diversifier, OOS ≥ 0.5 AND |corr with book| < 0.4):** FAIL — 0.70 clears
  the 0.5 magnitude, but +0.95 correlation with SPY means it is *not* a diversifier; it is
  a slightly-quieter SPY. The routine's guarding language ("mechanical dollar-neutral low
  corr does NOT count") applies in reverse here: this is mechanical HIGH corr because a
  long-only basket of mega-caps IS the S&P.
- **(II) defensive-claim gate:** FAIL — hike_2022 Sharpe −0.51 and covid_2020 Sharpe −0.33
  contradict any "low idio-vol is a downside cushion" argument. It was a slightly-quieter
  SPY on the way up and just as bad as SPY when the tape actually turned.

## Why — universe is the issue, not the mechanism

Two orthogonal explanations, both consistent with the −1.05 long-short:

1. **Mega-cap survivorship compresses idio-vol dispersion.** The committed 89 names are the
   ~top of the S&P 100 as of today. Cross-sectional idio-vol here is a tiny band; the
   quintile split doesn't produce meaningfully different portfolios. AHXZ 2006's original
   effect is strongest in the tails of a broad universe (mid- and small-cap especially),
   which this panel doesn't cover.
2. **Long-short is doing a short-lottery leg the universe can't provide.** In a mega-cap
   panel, the "high IVOL" quintile is names like NVDA/META/AMD — which are also the mega-
   cap winners of the last decade. Shorting the top-IVOL quintile is effectively shorting
   the growth-tech winners. Consistent with the multistrat5 book's −0.14 on a wider monthly
   panel (the sign is negative there too, just less catastrophic because of monthly damping).

Neither is a defect of the anomaly — it's a defect of the test bed. The committed 89
mega-caps was never going to give this factor a fair chance; it needed the PIT S&P 500
universe (`quant.data.universe.SP500Universe`) at minimum, ideally deeper into mid/small
cap. That path is already flagged in BACKLOG under "PIT universe: BAB/residual-momentum/
52w-high must be re-run here" — IVOL joins that list.

## When it would be worth revisiting

- **PIT S&P 500 universe** with on-demand `load_bars` fetches — the BACKLOG's C7/C8
  unlock condition also unlocks this. Cross-sectional dispersion in idio-vol widens by
  roughly 2× versus mega-caps.
- **Wider mid/small-cap universe** (Russell 3000 or R2000 equivalents) — AHXZ 2006 loads
  most heavily in the deciles that don't exist in the S&P 100.
- **Combine with a beta hedge** (long low-IVOL / short SPY) rather than a within-panel
  short leg — this addresses the +0.95 SPY correlation but exposes a different, weaker
  edge (essentially "lower-vol tilt to SPY"). Not obviously worth the extra complexity
  when the wider-universe long-short is the theoretically correct expression.

## What this settles in BACKLOG

- The IVOL question on the *committed universe* is closed; do not re-run this variant.
- The C7/C8-style PIT-universe re-test remains open (BACKLOG P2, data-gated on the ~1200-
  name price archive). This note attaches to that line: add IVOL to the list of factors
  to re-test once the PIT universe is on tap.
- The multistrat5 monthly-wide finding (−0.14) is corroborated by this daily-narrow
  finding (−1.05 L/S, +0.95-corr long-only) — sign is consistently unhelpful on the
  large-cap tail, mechanism-wise consistent with "high-IVOL mega-caps are the tech
  winners you don't want to short."
