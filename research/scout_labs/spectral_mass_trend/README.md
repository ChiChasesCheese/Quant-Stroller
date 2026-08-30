# qs-9m4h · Spectral-mass trend signal + cost-optimal span

**Status: isolated spike. No verdict, no ledger row, no `n_trials` charged.** No Sharpe of
any traded series appears anywhere. The AR(1) paths in the tests have a `phi` we chose
ourselves; they exist to check algebra.

## The claim (not tested here)

A trend follower is a **linear filter on past returns**, so its expected PnL is the overlap
between the filter's transfer function and the return spectrum — "excess spectral mass at
low frequency *is* trend-following alpha". If that framing is right, the design problem
(which span? how does cost move it?) collapses to a closed form, and that closed form is
falsifiable against a measured span/cost curve rather than argued about.

## Mechanism

`spectral_mass.py`. The rule is `s_t = sum_k h_k r_{t-k}` — a position from past returns
only. The identity, stated exactly:

```
E[s_t r_{t+1}]  =  sum_k h_k gamma(k+1)  =  (1/2pi) INT H(w)* e^{iw} S(w) dw
```

Same number, lag domain and frequency domain (Wiener-Khinchin). The right-hand side is the
"spectral mass" statement made precise.

| Function | What it does |
| --- | --- |
| `ewma_weights` / `crossover_weights` | impulse responses; a crossover's weights sum to 0, so it is blind to a constant drift |
| `ewma_position` | the **causal** recursion, aligned so `s[:-1] * r[1:]` is the PnL |
| `transfer_function` / `spectral_mass` / `low_frequency_mass_share` | `H(w)`, `sum h_k^2`, and the low-band concentration |
| `expected_pnl_from_acf` / `expected_pnl_from_spectrum` | the two sides of the identity |
| `ar1_gross_pnl` / `ar1_position_variance` / `ar1_turnover` / `ar1_gross_sharpe` / `ar1_net_sharpe` | the AR(1) instance, all elementary |
| `cost_optimal_span` | argmax of the net-Sharpe closed form |

### The result worth staring at

For AR(1) returns and an EWMA position, the **gross** Sharpe is

```
SR(lam) = phi * sqrt( (1 - lam^2) / (1 - phi^2 lam^2) )
```

which is maximised at `lam = 0` — span 1 — for **every** `|phi| < 1`, where it equals
exactly `phi`. So under this model:

> **Filter length is never earned from the spectrum; it is bought with costs.**

Every span longer than one bar is a cost concession, not an alpha choice. `cost_optimal_span`
therefore returns exactly 1.0 at zero cost and rises monotonically with cost (1.04 at
c=0.005, 1.19 at 0.02, 1.56 at 0.05, 2.61 at 0.10 for `phi = 0.15`). That is a **testable,
pre-registered prediction** about the shape of the real span/cost curve — which is exactly
what makes this ticket cheap to judge later.

## Implemented vs stubbed

* **Implemented:** everything above, exactly as the closed forms define it.
* **Stubbed / absent, and each would change the numbers:**
  * **Only AR(1) is closed-form.** Real trend returns are closer to a slowly-varying
    long-memory process; the identity is general but the four moment formulas are not.
    The general path is `expected_pnl_from_acf` with a *measured* autocovariance, which is
    implemented and needs no new algebra.
  * **Gaussian turnover.** `E|ds| = sqrt(2/pi) sd(ds)` assumes normality. Fat tails make
    real turnover larger, so the formula is optimistic about net Sharpe.
  * **Cost variance ignored.** The cost term is modelled as a drag on the mean only. The
    Monte-Carlo test bounds the resulting error at under 8% for the settings tried.
  * **No vol targeting, no position limits, no multi-asset.** Adding vol targeting makes
    the filter non-linear and voids the identity — that is a separate spike, not a knob.
* **Not wired:** no `quant.*` import; nothing in `src/` imports this.

## What the tests actually prove

`tests/scout_labs/spectral_mass_trend/test_spectral_mass.py` — 41 tests, ~4s:

1. **Parseval, three spans.** `sum h_k^2` equals `(1/2pi) INT |H|^2 dw` by numerical
   integration, and equals its algebraic value `(1-lam)/(1+lam)`. This is what licenses
   calling `|H|^2` a *mass* at all.
2. **Wiener-Khinchin.** Lag-domain and frequency-domain PnL agree to 1e-8 relative. The
   identity the whole framing rests on is verified, not asserted.
3. **Filter facts.** Span 1 is a pure passthrough of the last return; a crossover's `H(0)`
   is 0 to 1e-9; longer spans concentrate more mass below `w = 0.2`.
4. **All four AR(1) closed forms checked against something else.** Gross PnL against a
   4000-term convolution with the true autocovariance (3 spans x 3 `phi`, including a
   negative one); position variance against an explicit 600x600 double sum; turnover
   against a 200 000-step simulated run; and the **net Sharpe against a Monte-Carlo of the
   actual rule** (300 000 steps, four span/cost settings, 8% tolerance).
5. **The headline consequence.** `SR(span=1) == phi` exactly; gross Sharpe strictly
   decreasing in span; zero-cost optimum is span 1 for three values of `phi`; the optimal
   span is monotone in cost and beats a 4000-point grid search of the closed form.
6. **The no-free-lunch case.** White-noise returns give exactly zero gross PnL and zero
   gross Sharpe, and a strictly negative net Sharpe once costs are on.
7. **Causality, twice.** Corrupting the return path from index `t` onward leaves every
   position before `t` bit-identical; and the recursion equals the impulse-response
   convolution it claims to be, so the object simulated and the object analysed are the same.

## What data would be needed to reach a verdict

| Requirement | Detail |
| --- | --- |
| Instruments | liquid futures / ETFs where trend is a real strategy — the ticket says so and the repo's `us.stock` panel is the wrong universe for it |
| History | >= 15y daily bars, `adjusted` basis. Trend Sharpes are small; a 5y window cannot separate `phi = 0.02` from zero |
| Costs | measured, per instrument, from `cost_profile` / TCA — the *whole* prediction is about the cost/span trade-off, so a guessed cost invalidates the test |
| Autocovariance | estimated causally in each fold, never full-sample: `gamma` is the input to the prediction, so a full-sample `gamma` is look-ahead |
| Reachable? | **No.** `RawUnavailableError` off fornax; the baseline cache needs the revoked `EODHD_API_KEY` |

## Pre-registered decision rule

The interesting test is **not** "does trend following work" — the repo already lists `tsmom`
as a crowded family. It is whether **the closed form predicts the span/cost curve**. That is
a much cheaper and much more falsifiable question, and it is the one registered here.

* **Family:** `spectral_mass_trend` — one family, shared by every span and instrument tried.
* **Honest `n_trials`:** the grid is `spans {1,2,4,8,16,32,64,128} x instruments {8}` =
  **64**, charged in full. No instrument may be dropped after seeing its result.
* **Primary criterion — a prediction, not a search.** For each instrument, estimate `phi`
  (or the full causal `gamma`) on the first half of the sample and use the closed form to
  *predict* the cost-optimal span. Then measure realised net Sharpe across the span grid on
  the second half. The claim PASSes only if the predicted argmax lands within **one grid
  step** of the realised argmax for at least **6 of 8** instruments.
* **Secondary (must also hold):** the *level* prediction is not absurd — realised net Sharpe
  at the predicted span within a factor of 2 of the closed-form value, sign correct.
* **REJECT** if the predicted and realised optima disagree, and REJECT specifically if the
  realised optimum is span 1 with costs on (that would mean the cost model, not the
  spectrum, is wrong). **REJECT is the expected outcome and is a full deliverable**: it
  retires "spectral mass" as a design tool, which is worth knowing before anyone tunes a
  trend book with it.
* **Explicitly forbidden:** reporting the best span per instrument as if it had been
  predicted. The prediction must be written down from the first half before the second half
  is scored — that is the entire content of the test.
* Any live claim additionally needs the execution gate (`book_e2e`); a trend rule's PnL is
  dominated by fills, and this spike's cost model is deliberately crude.

## Seam this would plug into if it survives

`quant.alpha` (the filter as a `Factor`) plus `quant.backtest.costs` for the measured cost
input, driven through `run_experiment(construct=...)` so the truncation gate verifies the
causality automatically. **No `src/quant` change is proposed by this spike.**
