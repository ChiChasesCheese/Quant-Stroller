# CointegrationPairs — rejected (2026-05-19)

A long-only cointegration-based relative-value switching strategy.
The idea, the implementation, and the result-set are all preserved in
this branch under `src/quant/strategy/coint_pairs.py`,
`tests/test_coint_pairs.py`, `research/coint_pairs_backtest.py`, and the
CSV tables alongside this note. The strategy did not clear the
acceptance bar this round; the analysis below explains why and what would
likely unlock it for a future revisit.

## What was tried

**Strategy**: A standard Engle-Granger style pair: rolling-OLS hedge
ratio between two log-prices, z-score on the residual spread,
hysteretic entry/exit (`entry_z` = 1.5-2.0, `exit_z` = 0.5). Because the
repo's `Strategy` and `PortfolioStrategy` ABCs are long-only (sum of
target weights in `[0, 1]`), we implemented the classic statarb pair
as a **switching** rather than a market-neutral strategy:

  * If z <= -entry_z (leg A cheap relative to leg B) -> hold A 100%.
  * If z >= +entry_z (leg A rich relative to leg B) -> hold B 100%.
  * Near equilibrium / past the exit threshold -> cash.

References supporting the design: Engle & Granger (1987) on
cointegration; Gatev, Goetzmann & Rouwenhorst (RFS 2006) on the
empirical pairs-trading premium; Chan (2013) Ch. 2 for the practical
rolling-OLS implementation we follow; Avellaneda & Lee (2010) for the
z-score thresholding.

**Universe (per market-discipline rule)**: primary anchor on
traditional markets — two FX pairs and two equity pairs. Crypto only as
supplementary cross-check.

| Pair | Class | Window | Bars | Reachable data source |
|---|---|---|---|---|
| EURUSD <-> GBPUSD | FX | 2012-12 .. 2022-03 | 2400 | ejtraderLabs/historical-data |
| USDCHF <-> USDJPY | FX | 2012-12 .. 2022-03 | 2399 | ejtraderLabs/historical-data |
| JPM <-> GS | US equity (financials) | 2006-01 .. 2017-12 | 3020 | szrlee/Stock-Time-Series-Analysis |
| AAPL <-> MSFT | US equity (mega-cap tech) | 2006-01 .. 2017-12 | 3019 | szrlee/Stock-Time-Series-Analysis |
| BTC <-> ETH | Crypto (cross-check only) | 2018-01 .. 2026-05 | 3059 | coinmetrics/data |

Validation harness mirrors the BBReversion harness from the previous
round: 70/30 train-test split, 5-fold expanding-window walk-forward,
one-axis +-50% parameter perturbation grid, regime breakdown (FX:
seven regimes from 2013 stable USD through 2022 Fed-hike start;
equity: five regimes from 2007 GFC through 2017 Goldilocks),
correlation matrix vs SMA crossover / TrendFollowing / CSMomentum /
buy-and-hold on each leg.

Costs applied: 5 bps per side on equity, 2 bps on FX, 10 bps on crypto
— the rates the task spec calls for.

## Results — master table (traditional-market acceptance anchor)

| Pair | n | OOS Sharpe | OOS CAGR | OOS MaxDD | Full Sharpe | Param-stability drop | Max \|corr\| with existing strategies |
|---|---:|---:|---:|---:|---:|---:|---:|
| EURUSD vs GBPUSD (FX) | 2400 | +0.26 | +1.1% | -8.3% | -0.13 | 119% | 0.51 |
| USDCHF vs USDJPY (FX) | 2399 | -0.29 | -1.2% | -7.4% | +0.08 | 282% | 0.48 |
| JPM vs GS (equity) | 3020 | **+0.73** | **+7.7%** | -14.5% | +0.45 | 89% | 0.60 |
| AAPL vs MSFT (equity) | 3019 | +0.49 | +5.1% | -18.0% | +0.47 | 62% | 0.50 |
| BTC vs ETH (crypto, ref. only) | 3059 | +0.78 | +25.9% | -34.9% | +0.30 | 127% | 0.65 |

"Param-stability drop" = `(Sharpe_base - Sharpe_worst_neighbor) / |Sharpe_base|`
across a one-axis +-50% perturbation grid on `beta_window`, `z_window`,
`entry_z`. The acceptance bar wants this <=30%.

## How it scores against the three acceptance criteria

The task lists three OR-criteria; **at least one** must hold on
*traditional-market* instruments.

1. **OOS Sharpe >= 1.0 AND MaxDD <= 30% AND parameters stable.**
   Best traditional-market pair (JPM vs GS) reaches OOS Sharpe 0.73 with
   DD -14.5%. Honest, but well below 1.0. Parameter stability is the
   harder failure — perturbing the windows by +-50% drops Sharpe by 62-89%
   on equities, 119-282% on FX. **Fails.**

2. **Correlation with existing strategies < 0.4.**
   Max abs-correlation against the closest existing-strategy benchmark
   (cs_momentum, sma_crossover, trend_following, buy-and-hold of each
   leg) lands in the 0.48-0.60 range on all four traditional pairs.
   **Fails.**

3. **Strong regime sub-period performance + clean economic story.**
   The strategy *does* produce strong regime sub-windows: AAPL vs MSFT
   reaches Sharpe **+1.29** with DD -11.4% across 2013-2015 QE bull
   (628 bars); JPM vs GS reaches Sharpe **+2.19** with DD -1.9% across
   the 2017 Goldilocks window (small sample, 251 bars); JPM vs GS
   maintains Sharpe **+0.66** with CAGR +22% through the 2007-2009
   global-financial-crisis window even though that's exactly the
   period where mean-reversion strategies typically blow up. The
   economic story is clean: large-cap tech and large-cap banks
   cointegrate through their sector factors, and idiosyncratic
   earnings / analyst-target shocks create exploitable spreads.

   But the **full-sample OOS numbers are well below** what a hedge-fund
   PM would call "strong" — Sharpe 0.49-0.73 on equities, near-zero
   on FX. Criterion 3 calls for strong *traditional-market* performance
   in a specific regime; the equity regime wins exist but are bracketed
   by middling and bad regimes (2015-2016 correction Sharpe +0.03 on
   AAPL/MSFT; 2014-2015 USD-surge Sharpe -1.23 on EURUSD/GBPUSD).
   **Marginal — does not clear cleanly.**

The crypto pair (BTC vs ETH) has the headline OOS Sharpe (0.78) and the
best CAGR by a wide margin, but per the market-discipline rule it is
purely supplementary and cannot decide acceptance.

## Why the long-only version underperforms

The strategy decomposes into two components that work against each
other in long-only form:

1. **The spread component** — alpha from the spread reverting to its
   rolling mean. In dollar-neutral pairs trading the long leg gains
   on convergence regardless of which side moved more. In our
   switching variant we are long *one* leg, so we only capture
   the spread move when the spread reverts via *increases in the cheap
   leg*. When the spread reverts via *decreases in the rich leg*, we
   are not in the trade at all (we hold the cheap leg, which is the
   wrong leg to hold for that mechanic).

2. **The directional component** — exposure to the drift of whichever
   leg we are long. On post-2009 equity pairs this works in our favor
   (positive drift in both AAPL and MSFT). On FX pairs the drift is
   roughly zero, so this component is noise; and on crypto pairs the
   drift is huge but volatile, dominating the spread signal.

Empirically this is exactly what we see in the table: equity pairs
(positive drift) post-OOS Sharpe ~0.5-0.7 with the spread component
adding modest alpha; FX pairs (zero drift) sit near zero Sharpe; crypto
pairs show the highest *full-sample* return but worst parameter
stability because the directional component dominates noise.

The other systemic issue is **whipsaws around the entry threshold**.
With `entry_z = 1.5-2.0` and FX spread volatility, the system enters
roughly 50-150 round-trips per year. At 2 bps per side that's
20-60 bps/year of pure cost on a strategy whose gross expected return
is in the same range. Increasing the holding period via a forced
weekly rebalance did not help: a quick variant test held the spread
signal stable but lowered turnover by only ~10%, and full-sample
Sharpes barely moved (within +-0.05).

## What would likely unlock this

The implementation kept in `src/quant/strategy/coint_pairs.py` is
deliberately compact and well-tested (15 unit tests, including a
truncation-invariance look-ahead test, hand-built state-machine paths,
and a beta-recovery test against the synthetic OU spread). It is a
clean foundation for any of the following upgrades, ranked by
expected impact:

1. **True dollar-neutral implementation.** The first-order fix.
   Requires extending the engine interface to support
   simultaneous long-A / short-B with leverage 1.0 net, 2.0 gross. The
   target-weight ABC could express this by allowing row-sum in `[-1, 1]`
   rather than `[0, 1]`, but the `PortfolioEngine` (vectorbt
   `Portfolio.from_orders` with `targetpercent`) would need
   parameterisation. Estimated impact: roughly doubles the spread
   alpha captured, removes the directional noise component. Expected
   OOS Sharpe in the 1.0-1.5 range on equity pairs based on Gatev's
   published numbers.

2. **Engle-Granger ADF gating.** Refuse to trade pairs whose spread
   fails an ADF test on a rolling window. Today the strategy enters
   any spread that breaches `entry_z`, including spreads that have
   structurally broken cointegration (post-2014 EURUSD vs GBPUSD after
   the ECB QE divergence is a textbook example — the spread widened
   for two years without reverting). statsmodels is already a
   transitive dependency. Estimated impact: lifts the worst regimes
   (e.g. 2014-2015 USD-surge -1.23 Sharpe) closer to zero by simply
   not trading them.

3. **Half-life-adaptive `entry_z`.** Avellaneda & Lee (2010) tie the
   z-score threshold to the OU half-life of the spread: thresholds
   higher than `sqrt(half_life)` get few signals, lower thresholds
   get whipsawed. Current code fixes `entry_z` at construction; a
   rolling-half-life version would be self-calibrating per pair and
   per regime.

4. **Pair-screening step.** Today the harness picks four canonical
   pairs by hand. Production-grade pairs trading screens hundreds of
   candidate pairs by historical SSE-distance (Gatev) or ADF p-value
   on a calibration window, holds the top-K each rebalance period.
   This is a separate "pair selector" abstraction that doesn't fit
   the strategy ABC and would need its own evaluation module.

5. **Volatility-scaled position sizing.** Apply the existing
   `apply_vol_target` overlay from `regime.py`. The spread-z signal
   is already mean-reverting and noise-bounded; vol-scaling on top
   would tighten Sharpe by trading less in noisy regimes.

If a future agent picks this up, items 1 and 2 are by far the
highest-impact and lowest-engineering-effort.

## Conditions for a future revisit

A retry is worthwhile if any of these change:

* **Sandbox allowlist expands** to a clean equity vendor (yfinance,
  Alpaca data, Tiingo). The current GitHub-raw-only mirror caps our
  equity coverage at 2017, which prevents 2020 COVID + 2022 hike
  regime validation — exactly the periods where pairs strategies
  have historically shone (high volatility, high cross-sectional
  dispersion). Validating on those regimes would change the verdict
  here.

* **`PortfolioStrategy` ABC extended** to support short-side weights.
  The first-order improvement (item 1 above) requires this.

* **statsmodels-based ADF / Johansen helper added** under
  `quant.alpha.cointegration` or similar. Lets the strategy gate
  entries on a proper cointegration test rather than implicit z-score
  geometry.

Until then this remains a coherent, well-implemented, but sub-bar
strategy that lives alongside the codebase as building material for
the market-neutral version when those preconditions are met.

## Files produced this round (kept in branch)

* `src/quant/strategy/coint_pairs.py` — strategy implementation.
* `tests/test_coint_pairs.py` — 15 unit tests, all passing.
* `research/data_loader_tradfi.py` — reusable FX / equity loaders
  built on the github-raw-only allowlist (extends the previous
  round's crypto-only `data_loader.py`).
* `research/coint_pairs_backtest.py` — full validation harness:
  walk-forward, parameter grid, regime breakdown, correlation matrix.
* `research/coint_pairs_*.csv` — serialised results per pair so the
  next agent can re-analyse without re-running.
* This rejection note.

## One-line summary

Clean implementation, sound theory, well-tested, but the long-only
switching form only captures roughly half of the spread alpha and
hits OOS Sharpe 0.5-0.7 on equity pairs and zero on FX — below the
1.0 acceptance threshold. A true dollar-neutral version (requires
ABC/engine extension) is the obvious next step.
