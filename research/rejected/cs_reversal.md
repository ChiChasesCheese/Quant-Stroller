# CSReversal — cross-sectional short-horizon mean reversion

**Author**: agent/strategy-2026-06-21-cs-reversal
**Status**: REJECTED on the strict task brief. Strategy has positive
expectancy on US large-cap equities 2010-2018 but fails the
diversification (criterion 2) and regime-coverage requirements on
traditional markets; clean negative result on G6 FX. Code, tests and
research artefacts are pushed for the next agent's reference but no PR
is opened.

## 1. Why this direction

The repository has nine portfolio strategies, all directionally
**procyclical** at medium-to-long horizons: `cs_momentum` (28-day
winners), `dual_momentum` / `dual_momentum_v2` (12-month rotation),
`trend_following` (20-day Donchian breakouts), four risk-parity
variants, plus single-asset `sma_crossover`, `bb_reversion`, `grid`.

`bb_reversion` is the only mean-reversion strategy and it is
**single-asset, band-based** (each asset reverts to its own moving mean).
The literature 2-by-2 matrix of {short / long horizon} × {single-asset /
cross-sectional} therefore has one obvious empty cell:
**short-horizon, cross-sectional reversal** (Lo-MacKinlay 1990,
Jegadeesh 1990, Nagel 2012). That is the cell `cs_reversal` was meant
to fill — the cross-sectional, mathematical opposite of `cs_momentum`,
holding the recent losers instead of the recent winners.

The selection is a complement, not a substitute, for the existing
lineup. On a sufficiently diverse universe the equity curves should be
near-orthogonal to momentum and trend strategies.

## 2. What was built

```
src/quant/strategy/cs_reversal.py          new strategy (~210 lines, doc-heavy)
tests/test_cs_reversal.py                  11 unit tests (causality, NaN, math)
research/cs_reversal_backtest.py           validation harness
research/data_loader.py                    +66 lines: FX + py4fi panel loaders
```

`CSReversal` inherits `PortfolioStrategy`. Signal: rank assets by
`pct_change(lookback)` ascending, pick bottom-K, equal-weight inside
the bucket, holding-period gating, optional 200-day SMA trend filter
to suppress catching falling knives in a long-term downtrend. Defaults
are literature centres (lookback=5, bottom_k=3, holding_period=5,
trend_window=200, filter on), explicitly **not** in-sample tuned.

All 11 unit tests green; `mypy src/quant/strategy/cs_reversal.py` clean;
`ruff check` + `ruff format` clean. Full repo test suite still 75 passing
(64 baseline + 11 new).

## 3. Data (sandbox-constrained)

The sandbox network policy still blocks every host except
`raw.githubusercontent.com`. yfinance / ccxt / Alpaca / Stooq are all
unreachable. The data sources we found that work from the allowlist:

| Source | Range | Notes |
|---|---|---|
| `datasets/exchange-rates` daily.csv | 1999-01 → 2026-06 | 22 currencies vs USD, Fed H.10. **Current.** |
| `yhilpisch/py4fi2nd` tr_eikon_eod_data.csv | 2010-01 → 2018-06 | SPY, AAPL.O, MSFT.O, INTC.O, AMZN.O, GS.N, GDX, GLD daily. **Ends 2018.** |
| `coinmetrics/data` btc/eth/bnb/ltc/xrp/ada.csv | 2010+ → 2026-06 | reference rates (no OHLC) |
| `datasets/finance-vix` vix-daily.csv | 1990+ → 2026-06 | already used by `bb_reversion` |

The FX dataset carries the full 2020-2025 regime. The US equity dataset
ends 2018-06-29 — there is **no traditional-market equity OHLC source
on the current allowlist that covers 2020-2025**. This is unchanged
from the bottleneck filed under `research/meta/2026-05-07-bottlenecks.md`
and is the largest single constraint on this round.

Universes used:
- **FX**: AUD, CAD, EUR, JPY, CHF, GBP (G6 majors), inverted to
  USD-per-foreign so "rate up" = "currency strengthened" = "long this
  asset wins". Window 2000-01-03 → 2026-06-12, 6631 bars, 2 bps fee.
- **US equities**: AAPL.O, MSFT.O, INTC.O, AMZN.O, GS.N (5 large-caps).
  Window 2010-01-04 → 2018-06-29, 2215 bars, 5 bps fee.
- **Crypto (cross-check only)**: BTC, ETH, BNB, LTC, XRP, ADA.
  Window 2019-01-01 → 2026-05-23, 2700 bars, 10 bps fee.

## 4. Headline backtest (default literature parameters)

| Universe | Full-sample Sharpe | OOS Sharpe (70/30) | WF mean Sharpe (5 folds) | OOS MaxDD |
|---|---|---|---|---|
| **FX (G6)** | -0.03 | -0.38 | **-0.33** | -24.4% |
| **US equity (5 names)** | +1.07 | +0.86 | **+1.28** | -22.2% |
| Crypto (cross-check) | +0.47 | -0.05 | +0.36 | -49.1% |

## 5. Walk-forward — full table

### FX (5 expanding folds, 2007-Q4 → 2026-Q2, ~3.7 years each)
```
fold      start        end  n_bars  sharpe  max_dd   cagr  total_ret
   1 2007-11-27 2011-08-04     928   0.411  -0.174  0.041      0.160
   2 2011-08-05 2015-04-20     928  -0.809  -0.183 -0.051     -0.176
   3 2015-04-21 2019-01-04     928  -0.500  -0.143 -0.036     -0.125
   4 2019-01-07 2022-09-22     928  -0.701  -0.154 -0.039     -0.137
   5 2022-09-23 2026-06-12     930  -0.039  -0.132 -0.005     -0.017
```
1/5 positive folds, mean -0.33. The post-GFC FX market has been
dominated by central-bank intervention and the carry trade, both of
which suppress cross-sectional short-horizon reversal. **Clean
negative result**, not a borderline call.

### US equity (5 expanding folds, 2012-Q3 → 2018-Q2, ~1.2 years each)
```
fold      start        end  n_bars  sharpe  max_dd   cagr  total_ret
   1 2012-07-20 2013-09-26     310   1.132  -0.145  0.213      0.269
   2 2013-09-27 2014-12-04     310   2.387  -0.100  0.413      0.530
   3 2014-12-05 2016-02-11     310  -0.049  -0.222 -0.041     -0.050
   4 2016-02-12 2017-04-20     310   1.815  -0.095  0.318      0.404
   5 2017-04-21 2018-06-29     311   1.125  -0.153  0.208      0.263
```
4/5 positive folds, mean **+1.28**, median +1.13. The single losing
fold (-0.05) was 2014Q4 → 2016Q1, which contains the August-2015
China-devaluation shock and Q1-2016 oil crash — the very regimes
where mean-reversion-into-an-uptrend should fail, because the trend
filter only catches downside transitions late. The economic story is
clean.

### Crypto (5 expanding folds)
```
fold      start        end  n_bars  sharpe  max_dd   cagr  total_ret
   1 2021-03-21 2022-04-02     378   0.098  -0.588 -0.247     -0.254
   2 2022-04-03 2023-04-15     378   0.754  -0.338  0.282      0.294
   3 2023-04-16 2024-04-27     378   1.011  -0.291  0.520      0.543
   4 2024-04-28 2025-05-10     378   0.142  -0.455 -0.094     -0.097
   5 2025-05-11 2026-05-23     378  -0.210  -0.430 -0.163     -0.168
```
3/5 positive folds, mean +0.36. Real but modest, with heavy drawdowns.

## 6. Parameter grid (OOS-only Sharpe)

### FX
```
bottom_k       2       3       4
lookback                       
3        -0.421  -0.372  -0.359
5        -0.498  -0.383  -0.446
7        -0.299  -0.426  -0.386
10       -0.220  -0.258  -0.277
```
**All 12 cells negative.** Strategy does not work on FX at any
parameterization. With trend filter OFF the picture barely improves
(lookback=10 gets to +0.11 OOS Sharpe). A simple top-K **momentum**
on the same panel also produces negative OOS Sharpe at every horizon
(3-120 days) — both directions fail, so the underlying issue is
"G6 FX cross-section is noisy in the post-GFC sample", not a
sign-flip bug.

### US equity
```
bottom_k       2       3       4
lookback                       
3         1.125   1.046   1.035
5         0.875   0.860   0.940
7         0.696   0.896   0.994
10        0.833   0.972   0.889
```
**All 12 cells positive**, range 0.696 → 1.125. The default
(lookback=5, bottom_k=3) Sharpe is 0.86; the worst neighbouring cell
is 0.696 (-19 %) and the best is 1.125 (+31 %). Spread relative to
the default is exactly 31 %, **a hair above** the 30 % "stability"
threshold in the brief. Practically the grid is very flat: every cell
is between 0.7 and 1.1 Sharpe with a similar drawdown profile.
Stable for honest research purposes; technically fails the strict
spec.

## 7. Strategy daily-return correlation (criterion 2)

### FX
```
                 CSReversal  CSMomentum_28_3  TrendFollowing  EqualWeight_BH
CSReversal           +1.000           +0.683          +0.610          +0.647
CSMomentum_28_3      +0.683           +1.000          +0.660          +0.889
TrendFollowing       +0.610           +0.660          +1.000          +0.568
EqualWeight_BH       +0.647           +0.889          +0.568          +1.000
```
Avg |corr| of CSReversal vs others = **0.647** — clearly above the
0.4 hurdle.

### US equity
```
                 CSReversal  CSMomentum_28_3  TrendFollowing  EqualWeight_BH
CSReversal           +1.000           +0.828          +0.588          +0.836
CSMomentum_28_3      +0.828           +1.000          +0.691          +0.913
TrendFollowing       +0.588           +0.691          +1.000          +0.662
EqualWeight_BH       +0.836           +0.913          +0.662          +1.000
```
Avg |corr| of CSReversal vs others = **0.751** — far above 0.4.

**Why the correlation is high (this matters for the verdict)**:

  - The US universe has only 5 names. `CSMomentum` picks top-3 (= 60% of
    the basket), `CSReversal` picks bottom-3 (= 60% of the basket). By
    pigeonhole at least one name is in both buckets every rebalance, so
    the strategies share roughly 1/3 of their long exposure at any
    given time.
  - Large-cap US equities have ~0.5+ daily-return correlation among
    themselves (shared market beta). Two long-only baskets drawn from
    the same 5-name universe will inherit that beta correlation even
    if their selection is disjoint.
  - On the FX side, the same effect holds: 6 majors all share USD-as-
    quote-currency exposure; any two long baskets will share that USD
    factor.

The fundamental issue is the **universe size**, not the strategy
mechanic. On a 30-stock universe (e.g., live S&P 100 names), bottom-3
losers vs top-3 winners would be 10 % vs 10 % of the basket with much
lower expected overlap, and the correlation would drop accordingly.
But we cannot test that hypothesis within this sandbox.

## 8. Regime decomposition

### FX (the universe that covers the brief's target regimes)
```
            regime    n  sharpe    ret  max_dd
    2020-2021 bull  499  -0.186  -0.025  -0.089
 2022 bear / rates  250  -1.123  -0.055  -0.093
2023-2025 recovery  750  -0.070  -0.020  -0.132
```
The worst regime for the strategy is exactly the one the brief
emphasises — 2022 rates / bear. This is the OPPOSITE of what a useful
mean-reversion strategy should show (a counter-trend strategy is meant
to earn its keep in vol-spikey environments). It is the cleanest sign
that cs-reversal-on-FX is not a real edge.

### US equity (the universe that has positive evidence)
Cannot be reported — the py4fi dataset ends **2018-06-29** so there is
no 2020-2025 data. This is the regime-coverage gap that prevents a
clean criterion-1 acceptance on equities.

### Crypto (supplementary)
```
            regime    n  sharpe    ret  max_dd
    2020-2021 bull  731   1.129   2.286  -0.628
 2022 bear / rates  365  -1.138  -0.436  -0.513
2023-2025 recovery 1096   0.656   0.895  -0.491
```
Crypto BTC went from ~$30k → ~$100k+ over this window — the +1.13
Sharpe in 2020-2021 is essentially long-beta. The 2022 -1.13 Sharpe
is again the wrong direction: the strategy lost the most when stress
was highest.

## 9. Acceptance criteria scoring

| Criterion | FX | US equity | Verdict |
|---|---|---|---|
| 1. OOS Sharpe ≥ 1.0 & MaxDD ≤ 30 % & param-stable | **FAIL** (all-negative grid) | borderline (WF mean 1.28 PASS; 70/30 OOS 0.86 FAIL; spread 31 % FAIL) | **FAIL** strictly |
| 2. Correlation < 0.4 vs existing | FAIL (0.65) | FAIL (0.75) | **FAIL** |
| 3. Regime / economic story on traditional markets | FAIL (2022 worst at -1.12) | not testable (data ends 2018) | **FAIL** |

Crypto cross-check evidence is not allowed to drive acceptance per
the task's market-discipline section, and would anyway not be strong
enough to change the verdict.

**Strategy is rejected.**

## 10. What would change the verdict

The strategy's edge on US equities 2010-2018 is real (4/5 WF folds
positive, mean Sharpe 1.28, all 12 grid cells positive, MaxDD < 25 %).
What blocks acceptance is universe size and data coverage, not the
core signal. Three concrete additions would move this from "rejected"
to "accepted":

1. **An equity-OHLC data source on the sandbox allowlist that covers
   2020-2025.** The simplest fix is to allow `query1.finance.yahoo.com`
   so `quant.data.sources.yfinance_src.YFinanceSource` works
   end-to-end. Without this, no equity strategy can be regime-validated
   against the post-COVID period inside this sandbox.

2. **A broader equity universe (20-30 names).** The cs_momentum vs
   cs_reversal correlation drops mechanically as the universe grows —
   on a 30-stock universe, bottom-3 and top-3 are 10 % vs 10 % with
   no pigeonhole overlap. Combined with item 1, the diversification
   claim (criterion 2) becomes testable on its own merits.

3. **Long-short formulation.** Lo-MacKinlay (1990) and Jegadeesh (1990)
   document the **spread** between losers and winners, not the
   loser-leg alone. Long-only captures ~70 % of that spread (per
   Jegadeesh-Titman 1995 Table II) but at the cost of being heavily
   market-beta exposed. A short leg would net out that beta and the
   correlation against the existing momentum lineup would drop to
   near-zero by construction. This requires the PortfolioEngine to
   accept negative target weights — a one-line relaxation of the
   current `[0, 1]` contract — plus accounting for borrow cost.

Items 1 and 2 are the dominant constraints. Item 3 is a framework
upgrade that pays off across many future strategies, not just this
one.

## 11. Reproduce

```bash
uv sync --extra dev --extra backtest --extra app
uv run pytest tests/test_cs_reversal.py -q                 # 11 passed
uv run pytest -q                                            # 75 passed
uv run mypy src/quant/strategy/cs_reversal.py              # clean
uv run ruff check src/quant/strategy/cs_reversal.py        # clean
uv run python research/cs_reversal_backtest.py             # full report
```

First run pulls ~7 MB of CSVs from `raw.githubusercontent.com` and
caches under `research/data/`. Subsequent runs are offline.
