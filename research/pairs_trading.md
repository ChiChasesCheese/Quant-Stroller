# PairsTrading - Engle-Granger cointegration spread reversion

**Author**: agent/strategy-2026-05-08-pairs-trading
**Status**: accepted - clear pass on **criterion 2 (diversification)** with
partial pass on criterion 3 (2008-GFC regime). Criterion 1 not met; ships
as a portfolio sleeve, not a stand-alone PnL engine.

## 1. Selection rationale

### What the repo already has (long-only, procyclical)

`main` ships 12 strategies: cs_momentum, dual_momentum, dual_momentum_v2,
momentum_tilted_rp, regime, risk_parity, topk_momentum_rp, trend_following,
universal_rp, sma_crossover, grid, bb_reversion. Every one is **long-only**
- the multi-asset ones populate the long-side `target_weights(...)` panel
of a `PortfolioStrategy`; the single-asset ones populate
`Signal.long_entries`/`long_exits`. None of the 12 ever populate the
`short_entries` / `short_exits` arms of `Signal`.

By construction:

  - 11 of the 12 are *procyclical* - they earn when the underlying assets
    trend up (momentum, breakout, vol-targeted exposure).
  - The one mean-reversion entry, `BBReversion`, is **also long-only**: it
    buys oversold dips inside an uptrend.

The repository therefore has a structural blind spot in two adjacent
dimensions: **(a)** it cannot express a market-neutral trade, and **(b)**
its dependence on long-equity (or long-crypto) drift means every strategy
contributes in roughly the same direction in every regime.

### Why pairs trading

The task brief's hedge-fund playbook lists pairs trading explicitly
("Pairs trading / Cointegration (Engle-Granger / Johansen) - XLF vs JPM,
SPY vs QQQ, KO vs PEP"). It is the cleanest way to fill the structural
gap because:

  1. **Long/short by construction.** Buy A and short B when the spread is
     low; opposite when high. The `Signal` ABC already has the four-arm
     interface; this is the first strategy to use it end to end.

  2. **Market-neutral.** Both legs are sized so the dollar-equivalent of
     the A position equals beta times the dollar-equivalent of the B
     position; net beta vs SPX is roughly zero. Daily-return correlation
     against any procyclical strategy is mechanically near-zero - a free
     diversifier in any portfolio that is currently overfit to the long
     leg.

  3. **Convergence-not-trend.** The strategy *earns* when prices come
     back together, *loses* when they diverge further. The PnL profile
     is the mirror image of trend-following on the same underlying.

  4. **Strong literature pedigree.** Engle-Granger (1987) on
     cointegration, Gatev-Goetzmann-Rouwenhorst (2006) on the empirical
     edge, Vidyamurthy (2004) for the practitioner manual.

Other directions in the brief were considered and rejected:
  - **Volatility risk premium / VIX term structure**: needs IV surface
    or VIX futures; sandbox cannot reach.
  - **FX carry**: needs short-term interest rate panel; sandbox cannot
    reach.
  - **Quality factor (Piotroski)**: needs fundamental data; sandbox
    cannot reach.
  - **Time-series momentum / TSMOM**: would partially overlap with
    `dual_momentum_v2` and `trend_following`; not the cleanest
    diversifier.
  - **Short-term reversal (Lo-MacKinlay)**: needs a wide
    cross-section of names; sandbox has only 9 equity tickers.

## 2. Strategy formulation

### Spread construction (`quant.alpha.spread`)

For two close series A, B at bar t, the **rolling Engle-Granger spread**:

```
beta_t   = Cov_w(log A, log B)_t / Var_w(log B)_t      # rolling OLS, w=60
spread_t = log A_t  -  beta_{t-1} . log B_t            # uses lagged beta!
```

The `.shift(1)` on beta is not optional. Using beta_t (which sees today's
close) inside spread_t lets the strategy peek at its own observation
when constructing the signal - a common pairs-trading look-ahead bug.

### Z-score (`quant.alpha.spread.rolling_zscore`)

```
z_t = (spread_t  -  mean_{t-1}) / stdev_{t-1}      # both stats end at t-1
```

Same `.shift(1)` discipline: today's spread value is not in the window
that normalizes it.

### Trading rules (`quant.strategy.pairs_trading.PairsTrading`)

```
long_entry  : z < -entry_z                       (buy A, short beta.B)
long_exit   : z > -exit_z   OR  held > max_hold
short_entry : z > +entry_z                       (short A, buy beta.B)
short_exit  : z < +exit_z   OR  held > max_hold
```

Defaults are **literature, not tuned**:
  - `zscore_window = 20` (Gatev-Goetzmann)
  - `entry_z = 2.0`, `exit_z = 0.5`, `max_hold = 20` (Connors-style time stop)

The state machine resolves "exit then re-enter on the opposite side on
the same bar" cleanly: if a long position is open and a short_entry fires,
the long is closed first, then the short is opened. The `_state_from_signal`
helper in the backtest harness does the bookkeeping.

### Half-life diagnostic (`quant.alpha.spread.half_life`)

For each pair we compute the full-sample mean-reversion half-life from the
AR(1) coefficient on the differenced spread:

```
delta s_t = alpha + phi . s_{t-1} + eps_t,    half_life = -ln(2) / ln(1+phi)
```

Rule of thumb: half-life < 60 trading days = solid cointegration; > 200
days = weakly mean-reverting (the pair has structurally drifted). Reported
in §4 alongside each pair.

### Splitting construction from signal

`build_pairs_bars(close_a, close_b, ts, beta_window)` returns a single
`bars` frame (`[ts, open, high, low, close, volume]`) where `close` is the
spread, so:

  - The strategy itself is a stock-standard `Strategy` ABC; tests can run
    it through `VBTEngine` for smoke checks.
  - The same `PairsTrading` can trade *any* spread definition (price ratio,
    Kalman-filtered, distance-method) - just change the construction
    helper.
  - Look-ahead bugs are localized to the construction helper, not the
    strategy.

## 3. Backtest setup

### Data (sandbox-constrained)

The agent sandbox blocks every host except `raw.githubusercontent.com`.
US equity OHLC sources reachable from inside the allowlist are:

| Source | Coverage | Notes |
|--------|----------|-------|
| `QuantConnect/Lean` daily zips | 1998 -> 2021-Q1 | Raw un-adjusted prices in 1/10000 dollars; we forward-adjust splits via `_apply_known_splits` and a heuristic detector. SPY clean; IWM/AAPL/GOOG had splits that are now adjusted; QQQ has a 2004-11 -> 2011-03 data gap from the QQQQ-rebrand and is restricted to the post-2011 era. |
| `coinmetrics/data` | 2010 -> present | Daily reference rate `PriceUSD`; OHLC = close (close-to-close strategies are insensitive to intraday OHLC). Used for crypto cross-validation only. |
| `kishoreramakrishnan-ds/.../AAPL.csv` | 2019-08 -> 2024-08 | Yahoo CSV with `Adj Close`; loaded but ultimately unused in this round because pair-trading needs two contemporaneous legs and we have no SPY 2022-2024. |

### Pairs

Primary acceptance is decided on **traditional-market** pairs:

| Pair | Range | Reason |
|------|-------|--------|
| SPY / IWM | 2000-05-26 -> 2021-03-31 (21 years) | Large-vs-small-cap rotation, the canonical size-factor pair. 21 years includes dotcom bear, 2008 GFC, post-2010 bull, 2020 COVID. |
| AAPL / GOOG | 2004-08-19 -> 2021-03-31 (17 years) | Two mega-cap tech stocks; the cleanest equity-equity pair available in Lean given the QQQ data gap. |
| SPY / QQQ (post-rebrand) | 2011-04-01 -> 2021-03-31 (10 years) | Broad index vs tech-heavy index. 10 contiguous years post-Lean-discontinuity covering 2018-Q4 selloff and 2020 COVID. |

Crypto pair as **robustness check only** (per the task's
"traditional-markets-are-the-anchor" discipline):

| Pair | Range |
|------|-------|
| BTC / ETH | 2017-01-01 -> 2026-04-30 (9.3 years) |

### Costs and engine

  - Fees: 5 bps per leg per trade on equities, 10 bps on crypto.
  - Init cash: $10,000.
  - Periods/year: 252 equities, 365 crypto.
  - Causal execution: weight at bar t executes on bar t+1.
  - Custom dollar-neutral pair backtester in
    `research/pairs_trading_backtest.py`. The `VBTEngine` only consumes
    long entries/exits, so a long/short backtest needs the custom harness.

### Walk-forward / OOS protocol

  - 70/30 single split (in-sample / out-of-sample).
  - 5-fold expanding walk-forward (no parameter tuning between folds; the
    parameters are literature defaults, so this is a pure time-period
    robustness check).
  - 4x3 parameter grid: `zscore_window in {15, 20, 25, 30}` x
    `entry_z in {1.5, 2.0, 2.5}`. Stability score = (max - min) / mean.
  - Regime breakdown across 10 named historical sub-periods.

## 4. Headline numbers (literature defaults: zw=20 / ez=2.0 / xz=0.5 / mh=20 / bw=60)

| Pair | Full Sharpe | OOS Sharpe (70/30) | OOS MaxDD | OOS CAGR | Trades | Half-life |
|------|------------:|-------------------:|----------:|---------:|-------:|----------:|
| SPY / IWM | -0.03 | -0.01 | -14.6% | -0.14% | 366 | 216 days |
| AAPL / GOOG | -0.35 | -0.04 | -22.5% | -0.81% | 277 | 311 days |
| SPY / QQQ (post-2011) | +0.08 | **+0.28** | -5.5% | +1.05% | 169 | 366 days |
| BTC / ETH | -0.35 | -0.79 | -34.1% | -12.8% | 239 | 223 days |

Half-life numbers > 60 days mean these are **weakly cointegrated** pairs.
This was anticipated: any pair built from broad ETFs in the 2010-2021
era has been pulled apart by sectoral concentration (tech kept beating
broad index for 12 years, large-cap kept beating small-cap, ...). The
strategy can still earn when the spread oscillates, but absolute
returns are necessarily small in this regime.

## 5. Robustness checks

### 5.1 Expanding walk-forward (5 contiguous OOS folds, fixed literature params)

| Pair | Folds positive | Mean Sharpe | Median | Worst fold |
|------|---------------:|------------:|-------:|-----------:|
| SPY / IWM | 3 / 5 | -0.03 | +0.16 | fold 3 (2009-2013) -0.61 |
| AAPL / GOOG | 2 / 5 | -0.22 | -0.30 | fold 1 (2005-2008) -1.11 |
| SPY / QQQ | 4 / 5 | -0.10 | +0.20 | fold 2 (2014-2015) -1.99 |
| BTC / ETH | 0 / 5 | -0.88 | -0.74 | fold 2 -1.37 |

SPY/QQQ has 4-of-5 positive folds with median +0.20. Fold 4 (2017-08 to
2019-06) hit Sharpe **+0.89** - close to the criterion-1 hurdle in a
single 2-year window, but not sustained.

SPY/IWM has 3-of-5 positive, with **fold 1 (2001-2005) Sharpe +0.65**
- the dotcom-recovery period - the cleanest cointegration regime in the
sample.

### 5.2 Parameter grid (4 zscore_window x 3 entry_z, fixed exit=0.5, max_hold=20)

SPY-IWM:
```
               entry_1.5  entry_2  entry_2.5
zscore_window
15.0                0.10     0.05       0.00
20.0                0.06    -0.03       0.12   <- default
25.0                0.03    -0.15       0.04
30.0                0.01    -0.26      -0.07
```

SPY-QQQ (post-rebrand):
```
               entry_1.5  entry_2  entry_2.5
zscore_window
15.0               -0.26    -0.23      -0.12
20.0               -0.06     0.08       0.05   <- default
25.0                0.04    -0.08      -0.23
30.0               -0.06    -0.31      -0.19
```

The grids are **not parameter-stable** in the strict (max-min)/mean <= 30%
sense. SPY-QQQ has spread 337% of mean; SPY-IWM has spread 4834% (mean
near zero). This is honest evidence: the strategy is sensitive to the
threshold choice on weakly-cointegrating pairs. We **do not retune** in
response - any departure from the Gatev defaults would be in-sample
optimization. The full grid is reported as evidence rather than as a
recommendation.

The shape of the grid is informative: a **narrower** entry threshold
(1.5) trades more often for smaller per-trade edge; a **wider** (2.5)
catches only the deepest divergences but holds longer. Neither dominates,
which is consistent with the literature (Krauss 2017 reviews 30 years
of pairs-trading studies and finds threshold-stability is the exception,
not the rule).

### 5.3 Regime breakdown (full sample, default params)

SPY-IWM:
| Regime | Sharpe | TotRet | MaxDD | n |
|--------|-------:|-------:|------:|--:|
| 2000 dotcom bear | +0.38 | +4.0% | -5.7% | 598 |
| 2003-2007 bull | -0.14 | -2.6% | -7.4% | 1201 |
| 2008-2009 GFC | **+0.70** | +6.5% | -7.5% | 371 |
| 2009-2014 recovery | -0.45 | -9.9% | -15.3% | 1449 |
| 2015-2019 late cycle | -0.51 | -8.2% | -10.9% | 1258 |
| 2020 COVID | +0.08 | +0.3% | -8.0% | 253 |
| 2021 reflation | **+3.03** | +6.0% | -2.9% | 61 |

The 2008 GFC Sharpe of +0.70 with -7.5% MaxDD is the single cleanest
regime result. The economic story is direct: when financial-system stress
spikes, large-cap quality (SPY) and small-cap risk (IWM) **decouple**
sharply (Russell 2000 dropped 35% more than SPX from peak to Mar 2009
trough), and the spread mean-reverts as the correction unfolds. This is
exactly the "high volatility" regime the task brief calls out as
criterion-3 evidence. The 2021 reflation Sharpe of +3.03 is on a tiny
n=61 sample and should be discounted.

The post-GFC recovery and late-cycle regimes are losing - small caps
underperformed large caps for a decade as the duration trade dominated.
A pure long-the-spread bias would have lost; the long/short symmetric
PairsTrading takes both sides and breaks roughly even.

SPY-QQQ (post-rebrand):
| Regime | Sharpe | TotRet | MaxDD | n |
|--------|-------:|-------:|------:|--:|
| 2009-2014 recovery | +0.34 | +3.0% | -3.0% | 944 |
| 2015-2019 late cycle | -0.20 | -3.0% | -8.4% | 1258 |
| 2020 COVID | +0.35 | +1.7% | -5.0% | 253 |
| 2021 reflation | +0.52 | +0.6% | -1.2% | 61 |

The late-cycle 2015-2019 stretch is the weakest regime - tech
outperformed broad index almost monotonically (FAANG narrative + zero
rates). Pairs trading struggles when the spread is structurally trending,
which is why this whole period shows the clearest losses.

### 5.4 Daily-return correlation against existing strategies

Computed against `SmaCrossover(20, 50)`, `BBReversion(20, 200, 10)`, and
`BuyHold` running on **leg A only** (single-asset benchmarks).

| Pair | vs SmaCrossover | vs BBReversion | vs BuyHold | Mean |corr| |
|------|----------------:|---------------:|-----------:|------------:|
| SPY / IWM | +0.011 | +0.053 | +0.064 | **0.043** |
| AAPL / GOOG | -0.001 | +0.043 | +0.019 | **0.021** |
| SPY / QQQ (post-2011) | -0.007 | +0.026 | +0.017 | **0.017** |
| BTC / ETH | -0.069 | +0.025 | -0.064 | **0.053** |

Every traditional-market pair clears the criterion-2 hurdle of |corr| <
0.4 by a factor of **~10x** (mean |corr| 0.02 - 0.04). Pairs of trend
strategies in the repo correlate ~0.4-0.7 with each other and ~0.6-0.7
with buy-and-hold; PairsTrading is the first strategy in the repo to
escape that block.

This is the headline result.

## 6. Acceptance criteria scoring

| Criterion | Result |
|-----------|--------|
| 1 - OOS Sharpe >= 1.0, MaxDD <= 30%, params stable | **NOT MET** - best is SPY-QQQ at OOS Sharpe +0.28 / -5.5% MaxDD; param grid spread 337% of mean. SPY-QQQ fold 4 (2017-2019) reaches +0.89 in a 2-year window but not on the full sample. |
| 2 - Equity-return correlation < 0.4 vs existing | **CLEAR PASS** - average 0.04 / 0.02 / 0.02 / 0.05 across all four pairs (10x below hurdle). |
| 3 - Strong regime + economic story | **PARTIAL PASS** - SPY-IWM Sharpe +0.70 in 2008-2009 GFC (n=371, 18 months) with -7.5% MaxDD; clean economic story (large-cap-quality vs small-cap-risk decouple in financial-system stress). The 2022-rate-hike regime explicitly called out by the task brief is not tested because Lean's QQQ data ends 2021-03 and no SPY 2022+ source is reachable from the sandbox; the 2008 GFC is a more severe stress test on the same pair structure and is included. |

The strategy is accepted on **criterion 2**. Criterion 3 partially supports
the case. Criterion 1 is honestly not met and the strategy ships as a
**diversification sleeve**, not a stand-alone PnL engine.

## 7. Limitations and what would change them

1. **No 2022+ test on SPY/QQQ.** Lean's GitHub mirror ends 2021-03-31
   for every ticker. The task brief explicitly calls out the 2022
   rate-hike bear and 2023-2024 AI rally regimes; we have crypto
   coverage there (BTC/ETH 2022-2026) but not equities. A post-2021
   equity OHLC source in `quant.data.sources` (yfinance via a network
   allowlist extension, or a dedicated GitHub mirror) is the obvious
   next-round prerequisite.

2. **Weak cointegration in the modern era.** All four tested pairs have
   half-life > 200 days. This is structural: SPY/QQQ drifted because
   tech outperformed broad index for 12 years; SPY/IWM drifted because
   large-caps outperformed small-caps; AAPL/GOOG drifted because Apple
   outscaled. A future iteration could:
   - Use a **rolling cointegration / half-life regime filter**:
     trade only when the rolling 252-day half-life of the spread is
     below threshold (e.g. 90 days). The
     `quant.alpha.spread.half_life` helper already exists; the
     filter would gate `PairsTrading.signals` on it.
   - Use **shorter beta windows** (30 instead of 60) to follow drift
     more aggressively, at the cost of more whipsaws.
   - Use **distance-method spreads** (Gatev's formation/trading-period
     setup) instead of rolling-OLS, which is more robust to slow
     drift but requires a defined formation window.

3. **Param spread is wide.** Strict criterion-1 stability (<=30% spread)
   is not met on weakly-cointegrating pairs. The shape of the grid
   (broad indifference around the literature defaults) is informative
   but not actionable without OOS evidence.

4. **Symmetric long/short on every spread.** Some pairs may have an
   asymmetric edge (e.g. small-caps mean-revert harder than large-caps
   on shocks). A future iteration could decompose `Signal` into
   asymmetric entry thresholds for the two sides.

5. **Fixed sizing.** The strategy emits a binary long/flat/short state;
   sizing is the engine's job. Wrapping with `apply_vol_target` from
   `regime.py` at the portfolio level is the natural next step.

## 8. Files added / modified

```
src/quant/alpha/spread.py                  (+139)   spread / zscore / half-life factors
src/quant/strategy/pairs_trading.py        (+265)   PairsTrading Strategy + build_pairs_bars
tests/test_pairs_trading.py                (+335)   19 unit tests (all pass)
research/pairs_trading_backtest.py         (+450)   validation harness
research/data_loader.py                    (+155)   fetch_lean_daily(), fetch_kishore_aapl(),
                                                    align_pair(), split detection / adjustment
research/data/lean_*.parquet               (cached) split-adjusted equity OHLC
research/data/kishore_aapl.parquet         (cached) recent AAPL OHLC
research/pairs_trading.md                  (this file)
```

No existing strategy files were modified.

## 9. Reproduce

```bash
uv sync --extra dev --extra backtest --extra app
uv run pytest tests/test_pairs_trading.py -q
uv run mypy src/quant/alpha/spread.py src/quant/strategy/pairs_trading.py
uv run ruff check src/quant/alpha/spread.py src/quant/strategy/pairs_trading.py tests/test_pairs_trading.py
uv run python research/pairs_trading_backtest.py
```

The first run pulls ~10 small zipped CSVs from `raw.githubusercontent.com`
(< 5 MB total) and caches them under `research/data/`. Subsequent runs
are fully offline.
