# REJECTED — cross-sectional overnight momentum on US ETFs (BACKLOG C4)

**Date:** 2026-07-04   **Script:** `research/overnight_momentum_e2e.py`
**Module:** `quant.alpha.overnight` (Factor + panel helpers, 17 tests, causal-invariance verified)
**Verdict:** REJECT on all three pre-registered forms. Fails both criterion (I) and (II).

## Hypotheses tested

The backlog C4 item asks: does the overnight/intraday return decomposition (Kelly-Lustig-VanNieuwerburgh 2020,
Bogousslavsky 2021, Lou-Polk-Skouras 2019) show up as tradeable cross-sectional structure on the US
sector-ETF cross-section?

Three pre-registered forms, all long/short dollar-neutral on the 14 committed US ETF universe (SPY,
QQQ, IWM, TLT, GLD + 9 sector ETFs) over 2004-01-02 → 2026-06-26:

1. **Primary — 20d overnight-momentum, close-to-close capture, monthly reb.** Rank sectors by trailing
   20-day cumulative overnight (close→open) return; long top 3, short bottom 3; hold to next month.
2. **Secondary — 5d overnight-reversal, weekly reb.** Bogousslavsky's short-horizon-reversal branch;
   sign flipped, 5-day lookback, weekly rebalance.
3. **Tertiary — overnight-LEG-only capture, weekly reb.** Same 20d signal but capture only the
   close→open leg (not close-to-close), the exact channel the signal claims to predict, avoiding
   intraday noise.

## Result — flat to negative on every axis

Universe: 14 ETFs, 5656 daily bars, 2004-01-02 → 2026-06-26. 5 bps per-turnover fee (2× stressed).

| form | full Sharpe | worst OOS fold | 2× cost | 2022 regime | DSR (n_trials) |
|---|---|---|---|---|---|
| overnight-momentum c2c (primary) | **−0.28** | −0.71 | −0.37 | −0.36 | FAIL P=0.00 (12) |
| overnight-reversal 5d (secondary) | **−0.27** | −0.70 | — | −0.96 | FAIL P=0.00 (13) |
| overnight-LEG-only (tertiary) | **+0.37** | −0.53 | +0.15 | +0.59 | **FAIL P=0.50** (14) |
| intraday-momentum (negative control) | −0.13 | — | — | — | FAIL P=0.01 (12) |
| SPY buy-and-hold (reference) | +0.54 | — | — | — | — |

Parameter stability sweep (lookback ∈ {10, 20, 40} × N ∈ {2, 3, 4}, primary form): every combination
is negative-Sharpe, ranging from −0.23 (best) to −0.42 (worst) — the primary hypothesis fails
cleanly across the grid, not on a knife's edge.

Sub-sample decay check on the primary form: pre-2015 Sharpe −0.28, 2015+ −0.29 — the signal is
not "old alpha decayed", it was never there.

## Verdict against acceptance standard

**Criterion (I) — independent alpha** requires basket 5-fold OOS Sharpe ≥ 1.0 and worst fold ≥ 0.
No form clears: the tertiary (leg-only, closest to positive) is 0.37 full-sample with a −0.53 worst
fold and DSR P=0.50 vs the 0.95 gate.

**Criterion (II) — diversifier** requires Sharpe ≥ 0.5 net-of-cost AND correlation with the existing
book < 0.4. Correlations vs SPY/QQQ/TLT/GLD are all |ρ| < 0.20 (dollar-neutrality works), but no
form clears 0.5 net Sharpe. The tertiary form's 0.37 becomes 0.15 at 2× cost — the "2× cost survives"
guard also fails.

**Explicit non-acceptance:** the tertiary form's post-2019 regime uplift (2020-2022 +0.59, 2023-2026
+0.85) is real in-sample but does not survive DSR haircut and disappears in-sample pre-2020 (−0.16
in 2005-2011). Cherry-picking the recent regime as the headline is what the discipline in this
routine explicitly forbids.

## Why — the ETF cross-section arbitrages the signal that individual-stock studies find

Kelly-Lustig 2020 / Bogousslavsky 2021 document the overnight vs intraday split on *individual
stocks*, where a specialist / market-maker keeps positions overnight and the observed opening
auction incorporates overnight information at a lag. Sector ETFs open on a designated market-maker
auction that is priced off the underlying constituent NBBOs, which are themselves priced off the
overnight-adjusted futures curve — the ETF open is the arbitraged consensus, so the residual
cross-sectional predictability at the ETF level is small enough that transaction costs eat it.

The intraday negative-control's ~zero Sharpe reinforces this: on this universe at monthly
rebalance, sector momentum (regardless of which leg it ranks by) is not a viable signal — echoing
the BACKLOG's "post-2010 TSMOM decay" finding for the same asset class.

## When to revisit

The overnight signal on **individual stocks** (Bogousslavsky's original universe) is a different
question. It would require:
- A cross-sectional individual-stock universe (S&P 500 PIT via `SP500Universe`, or a broader liquid
  micro-cap universe) — the pre-req is data infrastructure, not signal design.
- Short-horizon (≤5 day) rebalance with realistic transaction costs — the ETF study's 2× cost
  collapse (0.37 → 0.15) is a warning that the individual-stock version will be more cost-sensitive,
  not less.

The current REJECT does **not** rule out an intraday-vs-overnight regime layer built as a
*sizing* input (à la VRP, per the macro findings), only the tradeable cross-sectional rotation
form. That is a separate hypothesis and not tested here.

## Framework contribution kept

`quant.alpha.overnight` ships with the study and stays useful:
- `overnight_return` / `intraday_return` — single-symbol series (open_t/close_{t-1}−1 and
  close_t/open_t−1) with the non-positive-prior-close guard.
- `OvernightReturn` / `IntradayReturn` / `OvernightMomentum` / `IntradayMomentum` — Factor
  implementations for use anywhere the `Factor` seam expects them.
- `panel_overnight_returns` / `panel_intraday_returns` / `panel_overnight_momentum` /
  `panel_intraday_momentum` — vectorized (date × asset) panel versions for cross-sectional
  research scripts.
- 17 unit tests including a strict truncation-invariance test (chopping future bars must not
  change past values), which any future overnight-based study should reuse before running its
  own e2e.

Any future overnight-based hypothesis can now be built without re-implementing the return-leg math.
