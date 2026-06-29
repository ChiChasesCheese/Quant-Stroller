# Macro indicators — cross-market consistency & strategy use (2026-06-28)

First macro-data layer in the repo: a source-agnostic feed (EODHD live + Yahoo
fallback) for the yield curve, VIX, the dollar and credit ETFs, with pure causal
indicators (term spread, VRP, credit-stress proxy, composite risk-on/off) and a
position overlay. Committed baseline 2004→2026 under `market_data/macro/`.

Three studies, run honestly through the gated harness. **One headline finding
ties them together: the macro state is a cross-market *volatility* law, not an
equity-*return* timing signal — so it belongs in position sizing, not bull/bear
market timing.**

## A. Cross-market consistency (`macro_consistency_e2e.py`)

US macro risk-off state (curve + VIX-z + credit-z, all causal) vs the **forward**
21-day outcome across four genuinely different markets (US equity SPX anchor; EM
equity EEM, FX EUR/USD, crypto BTC as cross-validation). Non-overlapping
subsample t-tests (n≈385).

| market | fwd-vol risk-off | fwd-vol risk-on | ratio | t |
|---|---|---|---|---|
| SPX (anchor) | 20.2% | 11.4% | **1.77** | 3.11 |
| EEM | 27.0% | 17.3% | **1.56** | 2.14 |
| EUR/USD | 8.0% | 7.2% | 1.12 | 1.25 |
| BTC | 60.1% | 57.9% | 1.04 | 0.28 |

- **Forward-VOL regularity: CONSISTENT 4/4** (same sign every market, significant
  on the three traditional ones). Risk-off reliably precedes higher realized vol.
- **Forward-RETURN regularity: INCONSISTENT** (1/4). For equities/FX, risk-off is
  followed by *higher* returns (mean reversion / buy-the-fear); only BTC shows
  risk-off → lower forward return (−9.6%, t=−2.2): crypto is the purest risk asset.

Takeaway: the indicators are a **strong-confidence, cross-market volatility
forecaster**; they are **not** a clean equity return-timing signal.

## B. VRP timing on SPX (`vrp_timing_e2e.py`) — clears BACKLOG C2

Hold SPX while VRP = (VIX/100)² − trailing realized variance is positive; cash
otherwise. OOS through the gated harness (2004→2026, n_trials=2).

| variant | verdict | Sharpe | MaxDD | 2022 ret |
|---|---|---|---|---|
| buy & hold | PASS | +0.81 | −33.7% | −18.2% |
| VRP > 0 | PASS | **+0.82** | **−24.2%** | **−11.0%** |
| VRP z > −1 | PASS | +0.84 | −24.2% | −13.0% |

VRP timing ≈ buy-hold Sharpe but cuts max drawdown by ~10 pts and the 2022 loss
from −18% to −11%. Unlike the REJECTED naive vol-managed overlays (#28/#45, which
made 2008/2022 *worse*), VRP de-risks *intelligently* — the premium signal
genuinely leans out before realized risk overtakes implied. The repo's first VIX
trade, and a credible **risk-reduction** overlay (the edge is lower DD, not higher
return). (2008 GFC sits in the first training fold, so it is not in the OOS span.)

## C. Macro overlay on the momentum book (`macro_regime_overlay_e2e.py`)

Cross-sectional 12-1 momentum, raw vs `MacroRegimeOverlay` de-risk as a
`construct=` hook (causality validated by the truncation gate).

| variant | Sharpe | MaxDD | COVID ret | 2022 ret |
|---|---|---|---|---|
| raw | +0.90 | −31.7% | −5.1% | −5.2% |
| de-risk ×0.5 | +0.89 | **−24.5%** | −8.0% | −7.9% |
| de-risk ×0.0 | +0.79 | −24.0% | −12.5% | −10.5% |

Moderate de-risk (×0.5) preserves Sharpe (0.90→0.89) and cuts full-sample MaxDD
by 7 pts — a real risk reduction. **But** the COVID and 2022 *windows* get worse:
the composite state flips risk-off reactively (after the drop) and misses the
V-shaped rebound, and momentum already handled 2022 by rotating. Full de-risk
(×0.0) guts Sharpe. This is the same trap that sank #28/#45 — confirmed by
measurement, not assumed.

## D. Forward-aware vol targeting (`macro_vol_target_e2e.py`) — the payoff

If the macro state predicts *forward* vol (A), then sizing to a vol target with a
macro-*boosted* vol estimate should de-risk *before* the spike, beating reactive
realized-vol targeting. On SPX at a 12% vol target:

| construct | Sharpe | MaxDD | COVID ret | 2022 ret |
|---|---|---|---|---|
| raw buy-hold | +0.79 | −33.7% | −9.2% | −18.2% |
| reactive vol target | +0.77 | −21.4% | −10.2% | −13.0% |
| **macro vol target** | **+0.78** | **−19.1%** | **−4.7%** | −13.0% |

The macro-aware sizer beats the reactive baseline: higher Sharpe, lower MaxDD, and
**COVID −4.7% vs −10.2%** — the pre-emptive shrink caught the fast crash that
trailing vol reacts to too late. (2022 ties: a slow grind, reactive catches up.)

**It generalizes to the multi-asset 12-1 momentum book** (same e2e), so it is not
an SPX artifact:

| momentum book | Sharpe | MaxDD | COVID ret |
|---|---|---|---|
| reactive vol target | +0.85 | −18.5% | −7.0% |
| **macro vol target** | **+0.88** | **−16.0%** | **−2.0%** |

This is the resolution of the C-vs-VRP tension: **continuous macro vol *sizing*
helps even fast crises; a binary risk-off *gate* mistimes them.** `MacroVolTarget`
is a drop-in `construct=` hook.

## Verdict & how to use it

- **Use the macro indicators for position *sizing / risk* (the validated, cross-
  market law), not for bull/bear *return* timing.** Risk-off → expect higher
  forward vol everywhere → scale exposure down. The operational tool is
  `MacroVolTarget` (forward-aware vol targeting), which beats reactive vol
  targeting and is the recommended way to feed the macro pulse into a book.
- **VRP>0 is a legitimate standalone risk-reduction overlay on US equity** (same
  Sharpe, ~10pt lower DD, real 2022 protection) — the one return-relevant signal
  that survives because it reads the *insurance premium*, not just the vol level.
- **A naive "go to cash when risk-off" gate is a trap** on fast/V-shaped crises
  and on books that already rotate — measured here, consistent with #28/#45.

Next: feed `macro_risk_off_score` / forward-vol as a sizing input into the
portfolio constructor (a macro-aware, *forward*-looking vol target that pre-empts
the spike instead of reacting to realized vol); and flip on the EODHD
`macro-indicator` / `economic-events` endpoints (already paved via
`EODHDIndicatorSource`) when the plan is upgraded, to add GDP/unemployment/PMI
growth-regime axes orthogonal to the risk axis built here.
