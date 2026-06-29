# VRP Timing — rejected at the strict 1.0-Sharpe bar (2026-06-29)

**Status:** honest fail of acceptance criterion (I.1). Real signal, real defensive
edge vs buy-and-hold, but standalone 5-fold OOS Sharpe lands at 0.76 — below the
1.0 cutoff — and the long-biased nature (≈73% time long) gives it a 0.84
correlation with B&H, so criterion (I.2) (low-correlation diversifier) also fails.
Pushing this note so the next agent doesn't redo the exact same experiment without
a meaningful change.

The code (`src/quant/alpha/vrp.py`, `src/quant/strategy/vrp_timing.py`, tests, and
the e2e harness `research/vrp_timing_e2e.py`) is left committed and tested — the
mechanism, primitives, and infrastructure are intact and reusable.

## Selection rationale

C2 (Variance Risk Premium timing) was the top P0 lead in `research/BACKLOG.md`:
clean mechanism (insurance premium: IV − RV is what option sellers harvest), data
100% reachable (VIX from `datasets/finance-vix` + SPY/QQQ via `YahooChartSource`),
and the repo had never traded VIX or the VRP signal before — a genuinely new
product category. References: Bollerslev-Tauchen-Zhou (2009 RFS), Bekaert-Hoerova
(2014 JoF), Carr-Wu (2009 RFS).

## What was implemented

- **`VRP` factor** (`src/quant/alpha/vrp.py`) — produces `iv² − annualized
  realized variance` from a bars frame that already has an `iv` column merged in.
- **`VRPTiming` strategy** (`src/quant/strategy/vrp_timing.py`) — long when
  z-scored VRP (rolling 252-day) sits above an entry threshold (default 0.0),
  flat when it drops below an exit threshold (default −1.0). Asymmetric thresholds
  give hysteresis; signal is lagged 1 bar (positions held during bar t+1 use only
  data through bar t close).
- **12 unit tests** (`tests/test_vrp.py`) including a strict truncation-invariance
  test for lookahead, against-hand-computed numerics, NaN handling, constructor
  validation, and a vbt smoke test. All pass; full repo suite (397 tests) still
  green; `mypy --strict` 0 issues; `ruff` clean.

## Acceptance evaluation (strict 2026-06 routine bar)

Headline configuration (literature defaults): `rv_window=21`, `z_window=252`,
`entry_z=0.0`, `exit_z=-1.0`. Universe: SPY + QQQ (two traditional-market
ETFs, 2007-01-03 → 2026-06-26 = 4901 trading days = 19.4 years). Cost: 5 bps
one-way, 10 bps for the 2× sensitivity.

### Criterion (I.1): independent alpha — **FAIL**

Spec: basket 5-fold OOS Sharpe ≥ 1.0; worst fold ≥ 0; MaxDD ≤ 30%; parameter stable (±30%).

| Fold | Window               | Sharpe | CAGR  | MaxDD   |
|-----:|----------------------|-------:|------:|--------:|
| 1    | 2009-01 → 2012-06   | 0.72   | 9.34% | -21.39% |
| 2    | 2012-06 → 2015-12   | 0.59   | 5.68% | -11.02% |
| 3    | 2015-12 → 2019-06   | 0.82   | 7.95% | -13.76% |
| 4    | 2019-06 → 2022-12   | 0.69   | 9.44% | -18.95% |
| 5    | 2022-12 → 2026-06   | 0.97   | 12.17%| -11.62% |
| **mean**  |                | **0.76** |    |         |
| **worst** |                | **0.59** |    |         |

- 5-fold mean Sharpe **0.76** — **misses the 1.0 bar.**
- Worst fold 0.59 (≥ 0 ✓), MaxDD per fold all well under 30% ✓.
- Parameter neighborhood 3×3×3 around centre: best 0.93, worst 0.63, spread of
  0.30 = **36% of |centre|** — marginally above the 30% stability spec.
  *Important*: no parameter cell in the entire neighborhood reaches 1.0 Sharpe.
  Cherry-picking the best (`entry_z=0.5, exit_z=-1.0, rv=14` → 0.93) would still
  miss, and `rules say no cherry-pick anyway`.

### Criterion (I.2): low-correlation diversifier — **FAIL**

Spec: basket OOS Sharpe ≥ 0.5 net of cost **AND** correlation < 0.4 vs existing
book.

- Basket OOS Sharpe 0.76 (1× cost) and 0.74 (2× cost) — **clears the 0.5 bar.**
- Correlation vs basket buy-and-hold returns: **0.84.**
- Correlation vs SMA-50/200 basket returns: **0.70.**

Both correlations are far above 0.4. VRPTiming is structurally long-biased
(72-74% time long, only the worst-VRP days are flat) so it inherits most of
B&H's variance — exactly the "mechanically high correlation = not really a
diversifier" trap the strict bar was raised to filter.

### Criterion (II)守门: mostly OK, but one is sensitive

- ✓ Headline is basket, not single-asset (SPY 0.70, QQQ 0.91 individually).
- ✓ 2× cost edge survives clearly (mean 0.74, worst 0.57).
- ✓ No blacklisted symbols/windows.
- ✓ Worst fold not catastrophically negative (0.59).
- ✗/⚠ "Defense" claim: in 2008 GFC the timing basket made +0.18 total-return
  (Sharpe 0.53) while SPY B&H lost −0.34 (Sharpe −0.52) — strong **relative**
  saving (50 pct of MaxDD avoided), positive absolute. In 2022 bear, basket
  did −0.07 (Sharpe −0.25) vs B&H −0.19 (Sharpe −0.74) — *less* bad than B&H
  but **still absolute-negative**. If we were *selling* this as a defensive
  overlay, 2022 fails the "must be absolute-positive contribution" rule. We
  were not selling it as defense — but it's a relevant honesty disclosure.

### Big-picture comparison vs buy-and-hold (informational, not acceptance)

|              | Sharpe | CAGR    | MaxDD    |
|:-------------|-------:|--------:|---------:|
| VRP basket   | **0.84** | 13.3%  | **−23.6%** |
| SPY+QQQ B&H  | 0.73   | 13.7%   | −53.7%   |

Risk-adjusted improvement is real and not subtle (+0.11 Sharpe, half the MaxDD).
But Sharpe in absolute units is 0.84 over the full sample / 0.76 5-fold OOS —
unambiguously below the post-tightening 1.0 bar that we set after seeing 50+
agents pass under the looser rule by leaning on either correlation or cherry-pick.

## Why this happened — mechanism is real, just not strong enough on indices daily

The variance risk premium **is** a real predictor of forward index returns —
the literature has been replicated many times and our point estimate (positive
Sharpe across all 5 walk-forward folds without any in-sample tuning) is
consistent with it. The reasons it doesn't clear the strict bar here:

1. **VRP daily is most of the time small/positive**, and IV² and RV² move
   together when vol changes. Most of the time, the signal says "stay long" —
   exactly when B&H is also long. So the strategy is effectively "be long
   equity, except for the worst couple of weeks per year". That's defensive but
   structurally not a diversifier.
2. **Binary on/off discards information.** The Bollerslev et al. predictive
   regressions use VRP as a continuous covariate. A binary state machine — the
   only thing the single-asset `Strategy` ABC supports — throws out the
   linear-response part of the signal.
3. **At daily frequency, transition costs eat the small-VRP nuance.** The
   signal is most informative at the monthly horizon (VIX is a 30-day
   forecast); applying it as a daily threshold creates churn at the
   z-score = 0 boundary that the strategy "wastes" round-trips on. The
   `entry_z > 0.5` cells in the param grid show slightly higher Sharpe because
   they trade less, but still don't hit 1.0.
4. **Index-level is the wrong granularity to extract pure VRP α.** The classical
   trade is *selling* variance — short straddle, short variance swap, short VIX
   futures — which directly harvests the premium without the equity beta
   drag. Buying SPY when VRP is high is a downstream consequence and most of
   the return is just inherited equity beta.

## What's worth retrying (real new mechanism required, not parameter tweaks)

Any of these would warrant a new attempt under the strict bar; pure parameter
re-sweeps on the same indicator-binary structure will not change the answer:

1. **VRP-scaled continuous exposure**, not on/off. Requires either a
   `Portfolio`-level wrapper (the existing `apply_vol_target` style) or
   extending the single-asset Strategy ABC. Bekaert-Hoerova use linear
   exposure scaling — the cleanest faithful implementation of the literature.
2. **Direct VIX futures selling** (front-month or constant-maturity VIX
   future). Captures the premium directly without equity-beta dilution.
   *Data-gated*: VIX futures term structure is not in the current cache;
   need to add a source (Cboe `VX` futures, Yahoo `^VIX9D`/`^VIX1M`, or
   the `^VIX3M`/`^VIX` ratio as a contango proxy).
3. **Cross-sectional VRP across sector ETFs** (XLF/XLK/XLE/XLY/XLU/...) —
   needs per-sector implied vol; only the broad VIX is in the cache today.
   Without per-sector IV, cross-sectional VRP collapses back to single-asset.
4. **VRP × macro / rates filter** (VRP signal only acts when the term
   structure isn't inverted, or when realized > some threshold). Adds a
   regime gate; risk of overfitting the gate parameters.
5. **Combine with the existing book at the portfolio layer.** The 0.84 corr
   with B&H rules out diversifier status, but a half-weight overlay (B&H +
   VRP timing) might still improve the book's MaxDD-adjusted return — that
   is a portfolio-construction question, not a new-strategy question, and
   belongs in a capstone study rather than another `agent/strategy-` branch.

## Cost of doing this experiment

- 2 hours of agent time
- ~30 backtests over 4901 days each
- No regression in repo state (all 397 tests + mypy + ruff still green)
- New `VRP` factor + `VRPTiming` strategy + tests left in repo as **dormant
  primitives** — future continuous-exposure or VIX-futures attempts can re-use
  the factor instead of rebuilding from scratch.

## Files touched

- `src/quant/alpha/vrp.py` (new)
- `src/quant/strategy/vrp_timing.py` (new)
- `tests/test_vrp.py` (new)
- `research/vrp_timing_e2e.py` (new, this validation harness)
- `research/rejected/vrp_timing.md` (this note)
- `research/BACKLOG.md` (C2 moved TODO → REJECTED with cross-reference here)
