# qs-i14g · RMT / Marchenko-Pastur correlation denoising

**Status: isolated spike. No verdict, no ledger row, no `n_trials` charged.**
This container has no judgeable market data (fornax raw zone unreachable, `EODHD_API_KEY`
revoked), so this spike deliberately produces **zero** performance numbers. Everything
measured here is measured on data we generated ourselves, to prove the code is correct.

## The claim (not tested here)

A sample correlation matrix of `N` assets over `T` observations has, under the null of
independent assets, an eigenvalue spectrum converging to the Marchenko-Pastur law with
aspect ratio `q = N / T`. Eigenvalues inside that bulk carry no information about the
population correlation — they are the fingerprint of estimation noise. Replacing them with
their common average ("eigenvalue clipping", Laloux et al. 1999; Potters & Bouchaud) keeps
the signal eigenpairs, preserves the trace, and should give a better-conditioned covariance
for portfolio construction than the raw sample matrix.

The ticket's own framing: `src/quant/risk/optimize.py` and `src/quant/portfolio/covariance.py`
do shrinkage (Ledoit-Wolf) but **no explicit RMT eigenvalue cleaning**. This is a risk-layer
engineering gap, not an alpha claim.

## Mechanism

`rmt.py`:

| Function | What it does |
| --- | --- |
| `mp_bulk_edges(q, sigma2)` | closed-form `l_pm = sigma2 (1 +/- sqrt q)^2` |
| `mp_density(x, q, sigma2)` | the MP density itself (used only to verify the edges) |
| `fit_bulk_variance(eigenvalues, q)` | Laloux residual rule, iterated to a fixed point |
| `denoise_correlation(corr, q)` | clip the bulk to its average, rescale to unit diagonal |
| `denoise_covariance(returns)` | correlation denoised, sample vols re-applied unchanged |

Pure functions of the rows handed in — a trailing slice keeps a backtest causal, the same
discipline `quant.portfolio.covariance` states for its estimators.

## Implemented vs stubbed

* **Implemented:** everything above, plus the `DenoisedSpectrum` receipt (`n_signal`,
  `bulk_edge`, fitted `sigma2`, both spectra) so a gate can assert on the fit.
* **Not implemented:** the *targeted-shrinkage* variant (clip, then shrink the cleaned
  matrix toward a constant-correlation target), the detoning step (removing the market
  eigenpair before clipping), and any missing-data handling. Each is a small addition once
  a real panel exists; none changes the closed forms above.
* **Not wired:** nothing imports `quant.*`, nothing in `src/` imports this.

## What the tests actually prove

`tests/scout_labs/rmt_denoise/test_rmt.py` — 25 tests, ~1s, all synthetic:

1. **Closed forms.** The MP density integrates to 1 and has mean `sigma2`, variance
   `q sigma2^2` — numerically integrated, four aspect ratios.
2. **The null holds.** On an iid Gaussian panel the sample eigenvalues land inside the
   predicted bulk, and denoising collapses the matrix to within 5% of the identity it was
   drawn from (`n_signal == 0`).
3. **Structural invariants.** Trace preserved exactly, diagonal exactly 1, symmetric,
   positive definite, marginal variances of the covariance exactly equal to the sample
   variances.
4. **Known-answer recovery.** With a planted one-factor population, the top eigenvalue is
   untouched and the top eigenvector is preserved to cosine > 0.999; and across **ten
   consecutive seeds** (not a chosen one) the denoised correlation is strictly closer in
   Frobenius norm to the population correlation than the sample matrix is.
5. **A pinned weakness.** The residual rule *leaks*: one dominant factor drags the fitted
   edge below 1, so noise eigenvalues just above 1 are retained. `n_signal` is an upper
   bound on the factor count, not an estimate. Pinned by its own test rather than buried.
6. **Invariance / causality.** Denoising commutes with asset permutation; appending future
   rows (even 50x-scaled ones) cannot change the estimate on a past slice.

None of these is evidence that RMT denoising improves a real book. They are evidence that
if it does, this code will be the reason and not an artifact.

## What data would be needed to reach a verdict

| Requirement | Detail |
| --- | --- |
| Panel | `ohlcv_panels("us.stock")` / `load_artifact("sp500_pit_adjusted", ...)` — **PIT membership mandatory**; a today's-constituents backfill makes the whole exercise survivorship-flavoured noise |
| Depth | >= 10y daily, `N` ~ 400-500 names, so `q = N/T` spans the interesting range as the estimation window moves (252d -> `q ~ 1.9`, 756d -> `q ~ 0.6`) |
| Adjustment | `adjusted` basis only (dividend + split), robust-cleaned artifact — a single unadjusted split tick has previously manufactured +0.67 Sharpe in this repo |
| Costs | `cost_profile` us 1/3/10 bps, applied to the turnover the cleaner *adds* |
| Reachable? | **No, not from this container.** `RawUnavailableError` off fornax |

## Pre-registered decision rule (write this down before touching data)

This is a **risk-model** claim, not an alpha claim, so it must not be judged on Sharpe of a
new strategy. Judge it on out-of-sample risk-forecast quality and on the *incremental*
effect of swapping the estimator inside an already-gated book.

* **Family:** `rmt_denoised_covariance` — one family for this direction, all variants
  (clip / clip+detone / clip+shrink, three estimation windows) share it.
* **Honest `n_trials`:** the full grid actually run, declared up front. The intended grid is
  3 variants x 3 windows = **9**, and it is charged whether or not any variant is reported.
* **Primary criterion (out-of-sample, purged CV):** the minimum-variance portfolio built on
  the denoised covariance must have a *realised* out-of-sample volatility at least **10%
  below** the same portfolio built on `sample_cov`, and no worse than `ledoit_wolf_cov`, on
  the same PIT panel and the same rebalance dates. Realised vol, not forecast vol — the
  forecast is what is under test.
* **Secondary (must also hold):** the ratio realised-vol / forecast-vol lies in `[0.9, 1.1]`
  (calibration), and turnover added versus `ledoit_wolf_cov` costs less than the volatility
  reduction is worth at the `us` `cost_profile`.
* **REJECT** if the denoised estimator does not beat *both* `sample_cov` and `ledoit_wolf_cov`
  on the primary criterion, or if it wins only inside one estimation window. A REJECT here
  is a complete deliverable: it retires an open engineering gap.
* **Escalation to a book claim requires the double gate** (VectorEngine research gate AND
  Nautilus / `book_e2e` execution gate). A covariance estimator alone can never be
  `confirmed`.

## Seam this would plug into if it survives

`quant.portfolio.covariance` (a peer of `sample_cov` / `ledoit_wolf_cov` /
`factor_model_covariance`) and `quant.risk.optimize`. **No `src/quant` change is proposed
by this spike** — the module is deliberately standalone until a verdict exists.
