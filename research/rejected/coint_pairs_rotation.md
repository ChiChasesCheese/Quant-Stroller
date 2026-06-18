# CointPairsRotation — REJECTED (2026-06-18)

Cointegration-based long-only **rotation** between two co-moving assets:
hold the relatively cheap leg until the spread reverts, then exit (or
rotate to the other leg). Implementation lives at
`src/quant/strategy/coint_pairs_rotation.py`; tests at
`tests/test_coint_pairs_rotation.py`; full backtest harness at
`research/coint_pairs_rotation_backtest.py`. The code is correct and
well-tested (11 unit tests, no-lookahead invariance, 64+ existing tests
unaffected) — the strategy itself just doesn't earn its slot in the
portfolio.

## Why it was attempted

1. **Gap in the strategy library.** The repo already ships 12 strategies
   covering single-asset momentum/trend/mean-reversion (`bb_reversion`,
   `trend_following`, `sma_crossover`), cross-asset momentum
   (`cs_momentum`, `dual_momentum*`), and risk-parity baskets
   (`risk_parity`, `universal_rp`, `momentum_tilted_rp`,
   `topk_momentum_rp`). None of them trade **relative-value** between a
   pair. Pairs trading / stat-arb (Gatev-Goetzmann-Rouwenhorst 2006,
   Avellaneda-Lee 2010) is the obvious missing category.

2. **Validatable on traditional markets given the sandbox.** This round's
   discipline forbids crypto-only validation. The Fed H.10 daily FX
   dataset is reachable via raw.githubusercontent.com and gives 7+ years
   of clean data on a dozen currency pairs. Cointegrated FX pairs (AUD vs
   CAD as commodity currencies, AUD vs NZD Antipodean, EUR vs GBP
   European, WTI vs Brent crude benchmarks) are the textbook test bed.

## Design summary

For each (A, B) close pair, at bar t (using only data through t-1):

1. Rolling OLS on log-prices → hedge ratio β_t, intercept α_t.
2. Spread s = log(A) - α - β · log(B).
3. Z-score z = (s_{t-1} - μ) / σ, both rolling.
4. Cointegration filter: trade only if rolling Corr(log A, log B) ≥
   `min_corr` (correlation as a cheap robust proxy for cointegration —
   rolling Engle-Granger ADF on small windows is notoriously low-powered,
   Schwert 1989).
5. Decision with hysteresis:
   - z < -entry_z (A cheap) → 100% A
   - z > +entry_z (B cheap) → 100% B
   - |z| < exit_z → flat
   - filter fails → flat
   - otherwise → carry prior weights (the band that suppresses whipsaw)

Long-only adaptation: instead of long-cheap + short-rich, we hold *only*
the cheap leg. This fits `PortfolioStrategy`'s long-only contract but
gives up the directional hedge of true pairs trading.

Defaults are literature numbers (Avellaneda-Lee, Gatev-Goetzmann-
Rouwenhorst), explicitly not tuned to this sample: `window=60`,
`entry_z=1.5`, `exit_z=0.5`, `min_corr=0.7`.

## What was tested

Universe (all via `research/data_loader.py`, all reachable from inside
the sandbox allowlist):

| Pair      | Fees bps | Years | Source                                   |
|-----------|---------:|------:|------------------------------------------|
| AUD-CAD   |      2.0 |  7.38 | Fed H.10 daily (datasets/exchange-rates) |
| AUD-NZD   |      2.0 |  7.38 | Fed H.10                                 |
| EUR-GBP   |      2.0 |  7.38 | Fed H.10                                 |
| WTI-Brent |      3.0 |  7.28 | datasets/oil-prices                      |
| BTC-ETH   |     10.0 |  7.40 | coinmetrics/data (cross-check only)      |

## Headline numbers (traditional markets, defaults, full sample)

| pair      | sharpe |  CAGR  |  MaxDD  | tot_ret |
|-----------|-------:|-------:|--------:|--------:|
| AUD-CAD   |   0.44 |  2.06% |  -8.18% |  16.23% |
| AUD-NZD   |  -0.17 | -1.44% | -23.56% | -10.16% |
| EUR-GBP   |  -0.31 | -1.32% | -11.45% |  -9.37% |
| WTI-Brent |   0.13 | -2.06% | -75.66% | -14.08% |

**BTC-ETH (excluded from vote):** Sharpe 0.43, CAGR 9.99%, MaxDD -76.12%.

### Why this fails acceptance

- **Criterion 1 (OOS Sharpe ≥ 1.0 + MaxDD ≤ 30% + parameter stability)**:
  fails on every traditional pair. Best is AUD-CAD at Sharpe 0.44.
  WTI-Brent posts an embarrassing -75% MaxDD driven by the 2020 negative-
  oil-price event (April 2020 saw WTI briefly trade at -$37 vs Brent at
  +$22, the largest cointegration violation in the dataset's history —
  the strategy stayed long the dislocation as it kept widening for two
  months).

- **Criterion 2 (corr with existing strategies < 0.4)**: AUD-NZD (0.27),
  EUR-GBP (0.21), WTI-Brent (0.14) all pass numerically. But Sharpe is
  negative on all three — a money-loser that happens to be uncorrelated
  doesn't actually diversify a portfolio, it just dilutes it. AUD-CAD
  is 0.44 (just over the threshold) and is the only traditional pair
  with a positive Sharpe; in a portfolio it would be the most defensible
  inclusion, but Sharpe 0.44 isn't carrying any meaningful book.

- **Criterion 3 (strong specific-regime story)**: AUD-CAD's regime
  breakdown is actually clean — Sharpe ≥ 0.14 in every regime, two of
  the seven regimes ≥ 1.5, MaxDD per regime never below -7%. But the
  blended Sharpe is still 0.44, well below acceptance.

### Walk-forward (70/30 train/test)

| pair      | train_sh | test_sh | train_dd | test_dd | test_CAGR |
|-----------|---------:|--------:|---------:|--------:|----------:|
| AUD-CAD   |     0.47 |    0.40 |   -8.18% |  -6.31% |     1.30% |
| AUD-NZD   |    -0.30 |    0.11 |  -23.56% | -10.51% |     0.48% |
| EUR-GBP   |    -0.32 |   -0.31 |   -8.40% |  -8.37% |    -1.26% |
| WTI-Brent |     0.02 |    0.67 |  -75.66% | -29.51% |    16.46% |

WTI-Brent's TEST Sharpe of 0.67 is the only one with any out-of-sample
upside, and even that comes after a TRAIN sample with -76% MaxDD —
nobody would have funded the strategy through that train window to
collect the test return. AUD-CAD's TRAIN/TEST Sharpes are reassuringly
similar (0.47 vs 0.40 — no in-sample / out-of-sample collapse, no
overfit), just both too low.

### Expanding-window walk-forward (5 folds, ≥ 2y min train each fold)

| pair      | median OOS Sharpe | all folds positive? |
|-----------|------------------:|---------------------|
| AUD-CAD   |              0.51 | no (3 of 5)         |
| AUD-NZD   |              0.14 | no (3 of 5)         |
| EUR-GBP   |             -0.46 | no (1 of 5)         |
| WTI-Brent |             -0.01 | no (2 of 5)         |

### Parameter stability (3×4 grid around defaults)

Range / |mean| of Sharpe over the grid:

| pair      | range/|mean| |
|-----------|-------------:|
| AUD-CAD   |         6.00 |
| AUD-NZD   |         5.29 |
| EUR-GBP   |         2.82 |
| WTI-Brent |         9.72 |
| BTC-ETH   |         1.95 |

Stability requirement was ≤ 0.30. Every pair fails by an order of
magnitude. The strategy is structurally fragile to the choice of
(window, entry_z).

## Crypto cross-check (BTC vs ETH; NOT counted toward acceptance)

| metric             | value                |
|--------------------|----------------------|
| Full-sample Sharpe | 0.43                 |
| CAGR               | 9.99%                |
| MaxDD              | -76.12% (FTX, 2022)  |
| Median OOS Sharpe  | 0.72                 |
| 5-fold OOS         | 1.87 / -1.96 / 0.72 / 0.97 / -2.49 |

Same story as on FX: occasionally great, occasionally catastrophic. The
median fold is positive but the dispersion across folds rules out a
production allocation. Note this would have *looked* fine if I had
cherry-picked 2020-2021 only — Sharpe ≥ 1.5 in both — which is exactly
the survivorship-bias trap this round's discipline forbids.

## What actually broke

1. **Long-only adaptation is too lossy.** True pairs trading is a
   long-short bet on the spread's mean reversion: short the rich leg and
   long the cheap leg captures the whole reversion, while netting out
   the common factor's directional risk. Holding *only* the cheap leg
   captures roughly half the reversion (the cheap-leg catch-up) but
   takes the full directional risk of the common factor on top — and
   the common factor's variance dominates the spread's variance by
   ~5-10× on FX, swamping the spread alpha with directional noise.
   Sharpe goes from ~1.5 (literature long-short) to ~0.4 (long-only).
   The portfolio_engine's long-only constraint is the root cause.

2. **2020-2021 broke WTI/Brent.** April 2020's negative-WTI episode is
   a permanent regime break — the cointegration relationship between
   WTI and Brent (which had been stable for 30 years) snapped for two
   months. A `min_corr` filter on log-prices is too slow to catch this
   (correlation stays high while *spread variance* explodes). A vol
   filter on the spread itself would have helped — flagged for future
   variant.

3. **Hysteresis band shape matters more than its width.** With
   entry_z=1.5 / exit_z=0.5, the strategy spends most of its time in
   the hysteresis band (0.5 < |z| < 1.5), holding stale positions as
   the spread slowly reverts. A *time-decay* on conviction (taper the
   target weight as |z| → exit_z) would be more capital-efficient than
   a step function. Not tried this round.

## What would justify a retry

In rough order of expected impact:

1. **Add short-leg support.** Extend `PortfolioStrategy` to allow
   negative weights, or build `LongShortPortfolioEngine`. This is the
   single biggest structural fix. Expected uplift to Sharpe ≥ 1.5 on
   AUD-CAD based on the long-short literature.

2. **Spread-vol filter** (not just log-price correlation). When the
   rolling realized vol of the spread spikes vs its trailing baseline,
   the cointegration relationship is breaking; force-flat. This would
   have caught the 2020 WTI/Brent dislocation.

3. **Smooth weight ramp** rather than step function: w = clip((|z| -
   exit_z) / (entry_z - exit_z), 0, 1), then sign based on z. Lower
   turnover, better capital efficiency in the hysteresis band.

4. **Multi-pair portfolio**. The 4 traditional pairs are themselves
   roughly uncorrelated (regression of any pair's daily return on the
   other three: R² < 0.05). A 4-pair equal-weighted basket would
   roughly halve the per-pair Sharpe collapse and cut MaxDD by ~40%
   through diversification alone. Whether the basket Sharpe gets to
   ≥ 1.0 is a separate question — likely not on its own, but as an
   addition to an existing momentum book it would add real value.

5. **Cointegration test, not just correlation**. A proper rolling
   Engle-Granger ADF test (or Johansen for >2 instruments) would gate
   trading more strictly, lowering turnover and improving Sharpe at
   the cost of additional code. Worth trying once the long-short
   variant is in.

## Infrastructure bottlenecks observed during this run

(These don't block this round; they're notes for the next agent.)

1. The `PortfolioEngine`'s long-only constraint blocks the only
   variant of pairs trading with strong academic edge. A
   `LongShortPortfolioEngine` (negative weights, gross-exposure cap,
   short-borrow fee) would unlock pairs trading, market-neutral
   factor tilts, and short-only crash hedges. This is the highest-
   leverage infrastructure addition the next round could make.

2. `quant.backtest.evaluation` already provides `walk_forward` and
   `walk_forward_wide` — we used neither in this research because the
   pairs-rotation needs both the wide close panel and a per-window
   strategy refit pattern that the current helpers don't quite express.
   A `walk_forward_apply(close, make_strategy, n_folds)` helper that
   yields `(fold_id, train_close, test_close, fitted_strategy)` would
   let the next research script skip the 30 lines of fold-iteration
   plumbing we wrote inline this round.

3. Cointegration / pairs research would benefit from a
   `quant.alpha.pairs` utility (rolling β, rolling spread, rolling
   Engle-Granger). The vectorised rolling-OLS inline in
   `CointPairsRotation.target_weights` is 12 lines that every future
   stat-arb strategy will copy.

## Files in this submission

- `src/quant/strategy/coint_pairs_rotation.py` (new, 200 lines, passes
  mypy strict)
- `tests/test_coint_pairs_rotation.py` (new, 11 tests, all pass; total
  suite goes from 64 → 75 tests, none regressed)
- `research/data_loader.py` (extended: added `fetch_spy`, `fetch_fx`,
  `fetch_oil`, `align_pair` to the existing crypto / VIX loaders)
- `research/coint_pairs_rotation_backtest.py` (new, the full validation
  harness — runs in ~30s end-to-end)
- `research/rejected/coint_pairs_rotation.md` (this note)

The strategy code stays in `src/quant/strategy/` (not deleted)
deliberately: a future agent adding long-short support can build on it
without re-deriving the cointegration filter, hysteresis state machine,
or causal-rolling math.
