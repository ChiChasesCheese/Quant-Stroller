# PairsZScore — rejected (2026-05-08)

**Verdict**: rejected on the available traditional-market data. The
implementation is sound, the tests cover the contract, the strategy
behaves correctly under hand-constructed inputs — but the only US-equity
tickers reachable from the sandbox in this round (AAPL / MSFT / NVDA,
2018-2024) are structurally hostile to a textbook pairs-trading rule.

## What was tried

A canonical Engle-Granger / Avellaneda-Lee z-score pairs-trading rule:

1. Rolling OLS of `log(A) ~ β · log(B)` over a 252-day window → causal
   hedge ratio β at every bar.
2. Rolling 60-day mean and stdev of the residual `log(A) − β · log(B)` →
   z-score.
3. Long the spread (long A, short β·B) when z < −2; short the spread
   when z > +2; exit at |z| < 0.5; stop-out at |z| > 4; force-exit any
   position older than 60 bars.
4. Dollar-neutral target weights `(+0.5, −0.5β)` / `(−0.5, +0.5β)`,
   executed via a dedicated long-short backtester (``PairBacktestEngine``,
   added in this branch) at 5 bps per leg per trade.

Pairs evaluated, all on **2018-01-02 → 2024-11-27 daily bars
(1739 rows ≈ 6.9 years)**:

| Pair | Engle-Granger β (IS 60%) | EG-ADF t-stat | Significance |
|---|---|---|---|
| AAPL/MSFT | +1.16 | −2.39 | not significant at 10% |
| MSFT/NVDA | +0.60 | −2.01 | not significant at 10% |
| AAPL/NVDA | +0.75 | −2.05 | not significant at 10% |

(EG-ADF critical values: −3.34 / −3.66 / −3.96 at 10 / 5 / 1% — none of
the candidate pairs clear even the loosest threshold inside the in-sample
60% window.)

## Why it failed

### 1. The candidate pairs are not cointegrated in this regime

The mega-cap-tech complex underwent a structural decoupling 2020-2024:
NVDA went from ~$3 to ~$140 on the AI-accelerator narrative, while AAPL
and MSFT each grew at very different rates from their respective product
cycles (services / cloud) and from NVDA. An EG-ADF t-stat of −2.4 means
the residual is *almost a random walk* — the spread does not mean-revert
at any usable horizon. A pairs trader sells short on z = +2 expecting
mean reversion; if there is none, the loss is unbounded until the
stop-out trips at z = +4.

### 2. The strategy bleeds at literature defaults

Full-sample (2018-2024) Sharpe at the textbook config (252/60/2.0/0.5/4.0/60):

| Pair | Sharpe | CAGR | Max DD |
|---|---|---|---|
| AAPL/MSFT | −0.44 | −3.68% | −34.83% |
| MSFT/NVDA | +0.05 |  +0.13% | −16.41% |
| AAPL/NVDA | −0.22 | −2.13% | −28.60% |

70/30 walk-forward (warm-up included so the rolling lookbacks have valid
state crossing the IS→OOS boundary):

| Pair | IS Sharpe | OOS Sharpe | OOS CAGR | OOS Max DD |
|---|---|---|---|---|
| AAPL/MSFT | −0.61 | −0.05 | −0.77% | −16.29% |
| MSFT/NVDA | +0.31 | −0.33 | −3.27% | −16.41% |
| AAPL/NVDA | −0.27 | −0.11 | −1.27% | −10.27% |

The OOS Sharpes are floating around zero, in the worst case noticeably
negative. This is the textbook signature of "the cointegration broke and
the residual became drift, not noise" — the strategy keeps fading moves
that don't fade.

### 3. A rolling cointegration gate doesn't rescue it

Adding an Augmented Dickey-Fuller gate (only enter when the rolling
EG-ADF t-stat on the most recent 252 days is below `−2.0`, `−2.5`,
`−3.0`, or `−3.34`) reduces the trade count and the magnitude of the
loss but does not flip the sign of the Sharpe:

| Pair | no gate | gate <−2.0 | gate <−2.5 | gate <−3.0 | gate <−3.34 |
|---|---|---|---|---|---|
| AAPL/MSFT | −0.44 | −0.31 | −0.44 | −0.27 | −0.37 |
| MSFT/NVDA | +0.05 | +0.01 | +0.02 | +0.29 | −0.35 |
| AAPL/NVDA | −0.22 | −0.56 | −0.08 | −0.42 | −0.65 |

The gate trims the worst losing trades on AAPL/MSFT but the tiny number
of remaining trade days (24 in the strictest gate) makes the resulting
Sharpe statistically meaningless.

### 4. Parameter robustness is also weak

A 4×3 grid over (entry_z ∈ {1.5, 1.8, 2.0, 2.5}) × (z_lookback ∈ {40,
60, 90}) shows individual cells reaching Sharpe +0.44 (AAPL/MSFT entry
2.5 / lookback 40) but the grid mean is −0.27 and the spread is 392% of
the mean. By the task's "≤ 30% spread" stability rule, this is a fail —
any positive Sharpe in the grid is *cell-cherry-picking*, not a stable
neighborhood.

### 5. Crypto cross-check (BTC/ETH) is also negative

Required as cross-validation: BTC/ETH OOS Sharpe = −1.27 (worse than any
equity pair). Crypto pairs have their own cointegration story (BTC/ETH
share a beta to global crypto risk) but are dominated by the BTC-led
beta in 2021-2024 — same divergent-regime problem.

### 6. Regime breakdown does suggest *when* the strategy would work

| Regime (AAPL/MSFT) | Sharpe | Max DD |
|---|---|---|
| 2019 calm | **+2.07** | −2.1% |
| 2020 COVID & rebound | −0.95 | −18.0% |
| 2021 bull | −2.14 | −20.5% |
| 2022 bear (rate hikes) | −0.73 | −11.3% |
| 2023 recovery | **+1.55** | −4.1% |
| 2024 rally (NVDA boom) | −0.54 | −16.3% |

The strategy *does* work in calm, intra-sector regimes (2019, 2023). It
loses badly when an exogenous narrative (COVID, AI boom) decouples one
leg of the pair from the other — and 2020-2022 + 2024 dominate this
sample.

This is consistent with the academic literature: pairs trading worked
brilliantly 1962-2002 (Gatev-Goetzmann-Rouwenhorst), then declined as
HFTs ran the same trade more efficiently, and now requires either
careful pair selection (sector-mate value pairs) or a regime-detection
overlay that we did not build.

## What we kept on the branch

The implementation is reusable and production-quality:

- ``src/quant/strategy/pairs_zscore.py`` — strategy class with full
  state machine, ABC-conforming, dollar-neutral target weights.
- ``src/quant/backtest/pair_engine.py`` — long-short backtester with
  per-leg fee accounting (the existing ``PortfolioEngine`` only does
  long-only baskets).
- ``tests/test_pairs_zscore.py`` — 17 tests covering arg validation,
  empty / NaN / short inputs, causality (no-lookahead), state-machine
  invariants, dollar neutrality, max-hold, stop-z priority, engine
  shape validation, fee math, and end-to-end smoke.
- ``research/data_loader.py`` — extended with ``fetch_equity()`` and the
  ``EQUITY_URLS`` map for AAPL / MSFT / NVDA. **Reusable by future
  agents**: the same loader replaces the per-script inline data fetcher
  the previous round had to write.
- ``research/pairs_zscore_backtest.py`` — full validation harness
  (Engle-Granger, walk-forward, expanding folds, parameter grid,
  regime breakdown, cross-strategy correlation).

## What conditions would make this strategy worth retrying

1. **Better pair candidates.** The strategy is built for *cointegrated*
   pairs, of which mega-cap tech is the worst possible class. Genuine
   pairs in our literature toolkit:
   - Sector-mate value pairs: KO/PEP, HD/LOW, MA/V, GS/MS, JPM/BAC.
   - ETF / constituent pairs: SPY/AAPL, XLF/JPM, XLE/XOM.
   - Hedge pairs: GLD/GDX (gold ETF vs gold miners), USO/XOM (oil vs
     oil-major), TLT/IEF (long bond vs intermediate bond).

   None of these tickers are reachable from the sandbox today. Adding
   `KO`, `PEP`, `HD`, `LOW`, `GLD`, `GDX`, `XLF`, `XLE`, `JPM` as
   ``EQUITY_URLS`` entries (sourced wherever public OHLC parquet/CSV
   exists for them) and rerunning ``research/pairs_zscore_backtest.py``
   would give the strategy its first fair test.

2. **A regime-detection overlay.** The strategy works in calm regimes
   (2019, 2023 Sharpes > 1.5 on AAPL/MSFT) and loses in narrative-driven
   ones (2020-2022, 2024). A regime classifier — trade only when
   realized-vol percentile and rolling EG-ADF t-stat are both in the
   "stationary" bucket — could plausibly turn the 2-year good periods
   into the dominant equity-curve story. We would need to build this
   carefully to avoid in-sample regime fitting.

3. **A pre-trade cointegration screener over a universe.** Instead of
   trading a fixed pair, scan a universe (S&P 100 sector mates) every
   month and select the top-K pairs by EG-ADF t-stat in a recent window,
   then apply the strategy. This is the standard hedge-fund construction
   (Gatev et al. and most stat-arb shops) and would yield a strategy
   whose expected Sharpe is the *average* over good pairs, not the
   single-pair number.

4. **Universe ≥ 30 candidate pairs.** Pairs trading is fundamentally a
   diversification trade — one pair's signal at any moment is a noisy
   draw from a fat-tailed distribution. The literature-defended numbers
   (Sharpe 1.0-1.5 at the strategy level) all assume 20-50 simultaneous
   pairs, not three.

## Path forward

This rejection is data-bound, not concept-bound. Concretely:

- **Highest-leverage next step**: extend ``EQUITY_URLS`` to cover
  KO, PEP, HD, LOW, JPM, BAC, GS, MS, SPY, XLF, XLE, GLD, GDX. This
  alone would make the strategy testable on actual cointegrated pairs.
- **Second-highest**: build the universe-screener and run the same
  validation harness over the top-K ADF-significant pairs each month.
- **Don't bother with the regime overlay** until step 1 and 2 are done
  — it's a finer optimization on a base case that doesn't yet work.
