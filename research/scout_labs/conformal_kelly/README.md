# qs-g6ri · Conformal-interval-width-scaled fractional Kelly

**Status: isolated spike. No verdict, no ledger row, no `n_trials` charged.**
This container has no judgeable market data (fornax raw zone unreachable, `EODHD_API_KEY`
revoked). The spike therefore reports **zero** performance numbers; every number in its
tests is drawn from a distribution written down in the test itself.

## The claim (not tested here)

Split conformal prediction turns any point forecaster into an interval forecaster with a
**finite-sample** marginal coverage guarantee that assumes only *exchangeability* — no
model, no distribution, no asymptotics. The width of that interval is a model-free read on
how uncertain the forecaster currently is. The proposal is to use it as the scale of a
fractional Kelly bet: narrow interval → size up, wide interval → size down.

The scout verdict's reason for P1 was that this needs **no new data axis** — it wraps the
prediction output of any signal the repo has already gated.

## Where this sits in the stack — and why that matters for how it is judged

This is an **overlay**, not an alpha. Per `CONTEXT.md`: an overlay reshapes the return
distribution of an existing book and *does not manufacture edge*. Its PASS must be read
against the un-overlaid naked benchmark and it must never appear on the alpha leaderboard.
Concretely, a conformal-Kelly overlay that improves Sharpe purely by de-levering during
volatile periods is a **vol-target in disguise** — and vol-targeting is already in the repo.
The pre-registered rule below is built around exactly that trap.

## Mechanism

`conformal_kelly.py`:

| Function | What it does |
| --- | --- |
| `split_conformal_halfwidth(residuals, alpha)` | the `ceil((n+1)(1-alpha))`-th smallest absolute residual — the `+1` is the finite-sample correction that makes coverage exact |
| `conformal_interval(predictions, halfwidth)` | symmetric interval around each point forecast |
| `rolling_conformal_halfwidths(residuals, window, alpha)` | **causal** rolling calibration: entry `t` uses `residuals[t-window:t]` only |
| `kelly_fraction(mu, variance)` | `mu / sigma^2`, sign preserved |
| `growth_rate(f, mu, variance)` | `f*mu - f^2*sigma^2/2`, the quadratic proxy whose argmax *is* the Kelly fraction |
| `width_scale(w, w_ref, gamma, floor, cap)` | `clip((w_ref/w)^gamma, floor, cap)` |
| `conformal_kelly_fraction(...)` | `base_fraction * width_scale(...) * kelly_fraction(...)` |

Two design decisions worth naming because they are where this kind of overlay usually
cheats:

* **`cap` defaults to 1.0.** The overlay can only ever *cut* risk relative to the base
  fractional Kelly. Letting it lever up is a materially different claim and has to be asked
  for explicitly.
* **An unattainable coverage level yields `inf`, and `inf` maps to a flat position.** When
  the calibration set is too small for the level asked, the honest half-width is infinite;
  this module propagates that to *zero size*, never to a silently clipped one.

## Implemented vs stubbed

* **Implemented:** everything above, including the causal rolling calibration.
* **Stubbed / absent:**
  * **Adaptive conformal** (ACI / AgACI, Gibbs & Candès) — recalibrating `alpha` online when
    exchangeability breaks, which is precisely what a regime shift does to a market series.
    `tsbootstrap` 0.7.2 already ships `ACI`, `AgACI`, `NexCP` and `EnbPI` (see the qs-z5bn
    spike README), so this is a dependency decision rather than an implementation task.
  * **Normalised / locally-adaptive conformal scores** (dividing the residual by a predicted
    scale), which is what makes intervals asset-specific in a cross-section.
  * The multi-asset extension: `f* = Sigma^-1 mu` with per-asset widths. The scalar case is
    implemented; the matrix case needs a covariance estimator, which is the qs-i14g spike.
* **Not wired:** no `quant.*` import; nothing in `src/` imports this.

## What the tests actually prove

`tests/scout_labs/conformal_kelly/test_conformal_kelly.py` — 23 tests, ~0.8s, all synthetic:

1. **The conformal rank is exact.** `n=9, alpha=0.1` → rank 9 → the maximum; `alpha=0.2` →
   rank 8; `alpha=0.5` → the median. Hard-coded known answers, not a tolerance.
2. **The coverage theorem holds.** 4000 replications × 3 levels of exchangeable synthetic
   draws: empirical coverage is at least `1 - alpha` (within 3 MC standard errors) and not
   absurdly conservative. Repeated under a **scale mixture** — heteroskedastic but still
   exchangeable — which is the assumption the theorem actually needs.
3. **Unattainability is honest.** Too few calibration points ⇒ `inf` ⇒ zero position, and
   `floor` is respected if the caller insists on a minimum.
4. **No look-ahead.** Corrupting the residual series from index `t` onward (including
   `residuals[t]` itself) leaves entries `0..t` bit-identical and changes everything after.
   An overlay that peeks at its own realised error is exactly how this idea would fake a
   result; the test forbids it structurally.
5. **The Kelly closed form.** `mu/sigma^2` is the argmax of the growth proxy over a
   20 001-point grid; half-Kelly keeps exactly 3/4 of the growth; sign preserved; zero edge
   gives zero size; non-positive variance raises instead of returning infinite leverage.
6. **Overlay algebra.** Scale is 1 at the reference width, strictly monotone decreasing in
   width, respects floor/cap at three `gamma` values, and the composition equals
   `base * scale * kelly` exactly.

None of this is evidence that the overlay helps. It is evidence that if it appears to help,
the reason will not be a look-ahead, a mis-ranked quantile, or an uncapped lever.

## What data would be needed to reach a verdict

| Requirement | Detail |
| --- | --- |
| A gated base book | the overlay is meaningless without something to overlay. Needs an existing PASS/`confirmed` row from `research/ledger/*.parquet` **and its `oos_returns` plus per-period point forecasts** — the forecasts are not in the committed ledger snapshot, so the harness must be rerun |
| Forecast residuals | out-of-sample, strictly causal, at the book's own rebalance cadence. Purged/embargoed CV residuals, not in-sample fit residuals |
| Benchmark arm | the same book with (a) no overlay, and (b) `portfolio.construction.vol_target` — the vol-target arm is mandatory, see the decision rule |
| Costs | `cost_profile` for the book's market, charged on the *extra* turnover the overlay creates by moving size around |
| Reachable? | **No.** Needs the fornax raw zone to rerun the base book |

## Pre-registered decision rule (write this down before touching data)

* **Family:** `conformal_kelly_overlay` — one family for this direction. Every variant
  (`alpha` ∈ {0.1, 0.25}, `gamma` ∈ {0.5, 1, 2}, calibration window ∈ {60, 120, 250}) shares
  it and the cumulative `n_trials` accumulates on it.
* **Honest `n_trials`:** the declared grid is 2 × 3 × 3 = **18**, charged whether or not any
  cell is reported. If the grid is widened, `n_trials` is widened with it.
* **Stack:** `overlay`. Judged against the **un-overlaid** book, per `CONTEXT.md`. It may
  never be entered on the alpha leaderboard.
* **The discriminating test — this is the whole point.** The overlay must beat **both**:
  1. the naked book, and
  2. the same book under `portfolio.construction.vol_target` calibrated to the *same*
     realised volatility.

  Beating (1) but not (2) means the conformal width was acting as a volatility proxy and the
  correct verdict is **REJECT (duplicate of vol-target)**. This is the most likely outcome
  and naming it in advance is what stops it being explained away afterwards.
* **Primary criterion:** net-of-cost `overlay_net_gain_gate` PASS against arm (2), with the
  repo's DSR threshold applied at the honest `n_trials` of 18.
* **Secondary (must also hold):** the width series must have a rank correlation with
  trailing realised volatility **below 0.7**. Above that, the overlay is mechanically a
  vol-target and criterion (2) is not independent evidence.
* **REJECT** if either fails, or if the result survives in only one `gamma` or only one
  calibration window. A clean REJECT retires a P1 direction and is a full deliverable.
* **Never** promotable on research gate alone: an overlay reaching a live book needs the
  execution gate too (`book_e2e`), because it changes turnover.

## Seam this would plug into if it survives

`quant.portfolio.kelly` (a width-scaled sibling of `kelly_fraction` / `kelly_weights`) fed by
a new conformal calibrator, consumed through `run_experiment(construct=...)` so the
truncation gate verifies its causality automatically. **No `src/quant` change is proposed by
this spike.** One dependency proposal is shared with qs-z5bn: `tsbootstrap` would supply the
adaptive-conformal (`ACI`/`AgACI`) piece listed as stubbed above.
