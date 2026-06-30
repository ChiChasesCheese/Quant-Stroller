# Covariance-estimator bake-off for a global minimum-variance portfolio

**Question.** For a fully-invested global minimum-variance (GMV) book on the committed US
large-cap universe, which covariance estimator delivers the **lowest realized out-of-sample
volatility** (and best OOS Sharpe): the **sample** covariance, **Ledoit-Wolf** shrinkage, or a
single-factor **structured** (DIA market-model) covariance?

**Why it matters / theory.** GMV (`w ∝ Σ⁻¹1`) needs *no* return forecast — only `Σ` — so it is the
clean test bed for a covariance estimator. The optimizer inverts `Σ`, and the sample covariance is
noisy and ill-conditioned when the number of names `N` approaches the window length `T`
(here `N=27`, `T=252`, ratio ~0.11 — not the worst regime, but enough for estimation error to
bite). Markowitz "error maximization" says the inverse amplifies that noise, so the **shrunk /
structured** estimators should win *out-of-sample* even though the sample covariance minimizes
*in-sample* variance by construction. We test it on real committed data — no network.

## Method (strictly causal, walk-forward)

- **Data:** committed daily closes via `CsvBarStore`, 2008-01 → 2022-12. Universe = 27 liquid US
  large-caps under `market_data/us/stock/` (the `citadel_book_e2e.py` set); **DIA** is the single
  market factor for the structured estimator.
- **Walk-forward:** monthly (21-bar) rebalance. At each rebalance `t`, estimate `Σ` from the
  trailing **252 days through `t-1`** three ways — `sample_cov`, `ledoit_wolf_cov`,
  `factor_model_covariance(assets, DIA)` (factor column renamed `MKT` so it is disjoint from the
  asset names) — then `minimum_variance(Σ)` for each. Weights are **held forward** until the next
  rebalance and only earn **future** returns (the weight row at date `i` is built from data through
  `i-1`, so `(weights · asset-returns)` at `i` is strictly causal — no look-ahead).
- **Compare:** realized **annualized OOS volatility** (the GMV objective — *lower is better*, the
  headline), OOS **Sharpe**, **max drawdown**, plus `experiment.stats.honesty_report`
  (PSR / Harvey-Liu haircut at `n_trials=3`) for the Sharpe verdict. All three series are aligned to
  a common OOS window (2008-12-31 → 2022-12-30, 3525 days).

Run: `uv run python -m research.covariance_bakeoff_research`

## Result (committed data, 2008-12-31 → 2022-12-30)

| estimator    | OOS ann. vol | OOS Sharpe | max DD  | PSR  | signif |
|--------------|-------------:|-----------:|--------:|-----:|:------:|
| sample       |      15.44%  |    **+0.67** | −33.7% | 0.99 | yes |
| **ledoit_wolf** | **14.97%** |    +0.48   | −35.5% | 0.97 | yes |
| factor       |      15.96%  |    +0.42   | −31.3% | 0.94 | no  |

**Winner on the headline metric (lowest realized OOS volatility): Ledoit-Wolf shrinkage, 14.97%.**
It beats the worst (the single-factor structured model, 15.96%) by **1.0 vol-point = 6.3% relative**,
and edges the sample covariance (15.44%) by **0.47 vol-points = 3.0% relative**.

## Honest verdict

- **Ledoit-Wolf does win the stated objective** — it produces the lowest realized OOS volatility,
  consistent with the shrinkage thesis. But the margin is **small** (3% relative over the sample
  covariance), and the win is **only on vol**.
- **The textbook "sample covariance is worst" prediction does *not* hold cleanly here.** The sample
  covariance ranks **#2 of 3** on vol — it actually *beats* the structured single-factor model — and
  it carries the **best Sharpe by a clear margin** (+0.67 vs +0.48 / +0.42) and a middling drawdown.
  At `N/T ≈ 0.11` with 27 well-behaved large-caps, the sample covariance is not pathologically
  ill-conditioned, so the shrinkage edge is modest rather than decisive.
- **The single-factor structured model is the laggard** on both vol (highest, 15.96%) and Sharpe
  (lowest, +0.42). One market factor (DIA) is too coarse to capture the cross-sectional co-movement
  of a 27-name single-sector-spanning book; collapsing all residual covariance to a diagonal throws
  away real diversifiable structure here. It would likely improve with more factors
  (size / value / sector), but as a *single*-factor model it under-performs even the raw sample cov.
- **Statistical caveat — treat the three as broadly indistinguishable.** A ~0.5 vol-point spread on
  ~14 years of daily data is well inside the noise band for a realized-vol comparison; the Sharpe
  differences likewise sit within sampling error (GMV targets *low vol, not return*, so a weak/edge
  Sharpe verdict is expected and honest — only 2 of 3 even clear the significance battery, and that
  is the *return* battery, not the vol objective). **The defensible read: Ledoit-Wolf is the best
  single choice for minimizing realized OOS vol, but the practical gap over the plain sample
  covariance on this universe is small and may not survive a different window, universe, or sample.**

**Bottom line.** Shrinkage (Ledoit-Wolf) delivers the lowest realized OOS volatility, as theory
predicts — but only marginally, the sample covariance is far from the disaster the textbook warns of
on this well-conditioned 27-name universe (it even keeps the best Sharpe), and the single-factor
structured model is the weakest. The honest verdict is *Ledoit-Wolf wins by a hair; all three are
close to indistinguishable*.
