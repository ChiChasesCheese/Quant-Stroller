# CSReversal — cross-sectional short-horizon reversal on G10 FX (REJECTED)

**Author**: `agent/research-2026-05-15-cs-reversal`
**Status**: **rejected**. The acceptance criteria from the task brief require
at least one of (criterion 1) OOS Sharpe ≥ 1.0 on a traditional-market
asset, (criterion 2) correlation < 0.4 vs the repo's existing strategies,
or (criterion 3) strong regime performance on traditional markets. None
of the three were met. Honest negative result documented below so future
agents do not re-tread the same path.

## 1 · Selection rationale

Existing repo lineup (as of `main`, May 2026): 12 strategies — almost all
procyclical (momentum-family). The only counter-trend strategy is
`bb_reversion`, a single-asset Bollinger-band reversion with a 200-day
trend filter. The structural gap I tried to fill was **cross-sectional
short-horizon reversal** (Lo-MacKinlay 1990; Lehmann 1990; Jegadeesh
1990) on a homogeneous multi-asset universe — explicitly listed in the
task brief as a candidate. The mechanism is mechanically opposite to
`cs_momentum` on the same statistic (past N-day return), so any modest
stand-alone alpha would have earned a diversification slot.

## 2 · Universe & data

Per the task brief, traditional markets had to be the primary
validation. Sandbox network policy (May 2026) still blocks every
hostname outside `raw.githubusercontent.com`; yfinance / ccxt / Yahoo /
Alpaca are unreachable. After probing roughly 30 public GitHub-hosted
datasets I found a clean redistributable source for traditional-market
data new since the bb_reversion run:

| Source | URL | Coverage |
|---|---|---|
| `datasets/exchange-rates` | `…/data/daily.csv` | 22 currencies vs USD, daily, **1971-2026** (current). Original convention: foreign-currency-per-USD; we invert to USD-per-foreign-currency so the strategy's "long the column" semantics give "long that currency vs USD". |
| `datasets/oil-prices` | `…/wti-daily.csv`, `…/brent-daily.csv` | WTI 1986-2026, Brent 1987-2026 (current). |
| `coinmetrics/data` (existing) | `…/<coin>.csv` | BTC/ETH/etc. daily, 2010-2026. Crypto cross-validation only. |

The FX panel is the **first traditional-market panel** the repo has had
validated end-to-end, and the data loader extension is the surviving
positive artefact of this round (see ``research/data_loader.py::fetch_fx_g10``).

## 3 · Strategy formulation

For a wide (ts × asset) close panel and rolling parameters
``lookback, bottom_k, holding_period, trend_window``:

```
ret_t = pct_change_lookback( close )                  # ranking statistic
elig_t = ( valid_history(t) ≥ min_valid_history )
       ∧ ( close_t > SMA_trend_window( close )_{t-1} ) # regime gate (literature default 200)
ranks_t = rank_ascending( ret_t  masked-where elig=False ) # worst = rank 1
chosen_t = ranks_t ≤ bottom_k
w_t = equal_weight( chosen_t )                          # sums to 1 (or 0)
w_t = w_t.ffill on non-rebalance bars                   # keep basket between rebalances
```

Strictly causal: ``pct_change(lookback)`` and ``SMA(trend_window).shift(1)``
both use information through ``t``; the engine applies an additional
``shift(1)`` so trades fill at ``t+1``. Verified by truncation
invariance in `cs_reversal_strategy_test.py::test_no_lookahead`.

Default parameters (literature, **not** tuned to backtest):
``lookback = 10`` (Lehmann 1990 short-horizon reversal),
``bottom_k = 3`` (top tercile of a 9-asset universe),
``holding_period = 5`` (weekly rebalance, Connors-Alvarez default),
``trend_window = 200`` (Connors-Alvarez 2009; same as BBReversion).

## 4 · Headline backtest — and why this is a rejection

G10 FX (9 currencies vs USD), 1999-01-04 → 2026-05-08, 7,135 weekday
bars. 2 bps round-trip cost. 70/30 IS/OOS split (IS = 1999-2018,
OOS = 2018-2026, 8 years OOS).

| Variant | Full Sharpe | OOS Sharpe | OOS MaxDD | OOS CAGR |
|---|---:|---:|---:|---:|
| Default (trend filter ON, lit. params) | -0.130 | **-0.568** | -38.4 % | -3.7 % |
| Ablation (trend filter OFF, same params) | +0.085 | **-0.158** | -25.7 % | -1.6 % |

Both variants miss the criterion-1 hurdle (OOS Sharpe ≥ 1.0) by a wide
margin. The trend filter, which **rescued** BBReversion on the same
mechanical pathology, makes the strategy **worse** here — see §6 for the
mechanism analysis.

Five-fold expanding walk-forward (default params, OOS starting 2012):

| Fold | Window | Sharpe | CAGR |
|---|---|---:|---:|
| 1 | 2012-09 → 2015-05 | -0.64 | -4.0 % |
| 2 | 2015-06 → 2018-02 | +0.06 | +0.2 % |
| 3 | 2018-02 → 2020-11 | -1.08 | -5.9 % |
| 4 | 2020-11 → 2023-08 | -0.72 | -4.6 % |
| 5 | 2023-08 → 2026-05 | -0.03 | -0.4 % |
| **Mean / Median** | | **-0.48** / **-0.64** | |
| **Positive folds** | | **1 / 5** | |

One marginally positive fold out of five over 14 years. The strategy
does not generalize across regimes.

## 5 · Parameter grid (27 cells: 3 lookbacks × 3 bottom_k × 3 holding)

OOS Sharpe distribution (trend filter ON):

```
max  -0.461   min  -0.674   mean  -0.564   std  +0.063   positive  0/27
```

OOS Sharpe distribution (trend filter OFF):

```
max  +0.008   min  -0.363   mean  -0.118   std  +0.105   positive  2/27
```

Every cell is negative-or-zero OOS with the filter on. Without the
filter, the best cell is +0.008. No cell clears any reasonable alpha
hurdle. The grid is also stable (std ≤ 0.11 OOS), so this is not an
"unlucky parameter" failure; it is a genuinely flat alpha surface.

Universe-trim sensitivity (lookback=21, bottom_k=2, holding=5; same FX,
varying universe):

| Universe | filter | Full | OOS |
|---|---:|---:|---:|
| Full G9 | OFF | +0.13 | -0.005 |
| Majors (EUR/JPY/GBP/AUD/CAD/CHF) | OFF | +0.16 | -0.025 |
| Euro-block (EUR/GBP/CHF/NOK/SEK) | OFF | +0.14 | +0.042 |
| Commodity (AUD/NZD/CAD/NOK) | OFF | +0.03 | -0.065 |

The best universe-tightened OOS Sharpe is +0.04 — still zero in
practical terms — at the cost of -27 % drawdown. No universe trick
salvages the alpha.

## 6 · Regime breakdown — the diagnostic story

Default-parameter equity, broken out by regime:

| Regime | n_days | TotRet | Sharpe | MaxDD |
|---|---:|---:|---:|---:|
| 2020 COVID | 262 | -0.1 % | +0.02 | -10 % |
| 2021 USD-weak | 261 | -8.4 % | -1.40 | -9 % |
| 2022 Fed-hike / USD-strong | 260 | -6.8 % | -1.40 | -10 % |
| 2023 recovery | 260 | -3.1 % | -0.35 | -9 % |
| 2024 carry-on | 262 | -12.5 % | -1.94 | -13 % |
| **2025-2026 latest** | 353 | **+16.2 %** | **+1.50** | -6 % |

The strategy works **only** in the 2025-2026 regime, where the
multi-year USD trend has clearly reversed and cross-currency dispersion
is high. Every other year in the OOS region is a losing year.

**Per-currency cumulative contribution** under default params confirms
the mechanism:

```
EUR: +0.058   CHF: +0.021   GBP: +0.016   NZD: +0.014   AUD: +0.011
SEK: -0.056   JPY: -0.067   NOK: -0.089   CAD: -0.103
```

The four secularly-weak-vs-USD currencies (JPY, SEK, NOK, CAD)
**cumulatively lose money for 25 years**. The strategy sits long these
"recent losers" precisely because they keep being losers. This is the
classic dollar-bull trap.

**Why the trend filter does not rescue it (unlike BBReversion).** The
200-day SMA filter on USD-per-foreign-currency requires the foreign
currency to be in a long-term uptrend vs USD before it can be
selected. In multi-year USD-bull regimes (2014-2016, 2018-2019,
2021-2024), almost no foreign currency clears the filter, so the
strategy is mostly flat — but the few trades that fire are stale
"uptrend currency in a momentary dip" picks that themselves get
trampled when the broader USD trend resumes. The net effect is
**worse** Sharpe with the filter on (-0.57) than off (-0.16) because
fees on a near-flat portfolio bleed faster than the random walk of
the no-filter version.

Compare BBReversion's success: on a **single asset** with positive
drift (BTC, ETH), the filter cleanly separates "dip in an uptrend"
(buy) from "dip in a downtrend" (skip). On a **cross-section of FX**,
the entire universe shares one secular regime (the dollar) and the
filter just toggles in and out together with the dollar trend. There
is no residual cross-sectional alpha left to capture.

## 7 · Correlation matrix — diversification check (also fails)

Daily-return correlation of CSReversal (default params, FX) vs every
existing repository strategy run on the same FX panel:

```
                        CSReversal  CSMom_fast  CSMom_slow  TrendF  RP_60  DualMom_JPY  BuyHoldEW
CSReversal_default          1.000       0.571       0.714   0.599  0.649        0.610      0.638
CSMomentum_lb10_k3_h5       0.571       1.000       0.802   0.688  0.874        0.598      0.876
CSMomentum_lb60_k3_h21      0.714       0.802       1.000   0.632  0.866        0.718      0.862
TrendFollowing_d20_d10      0.599       0.688       0.632   1.000  0.598        0.462      0.590
RiskParity_60d              0.649       0.874       0.866   0.598  1.000        0.651      0.995
DualMomentum_JPY            0.610       0.598       0.718   0.462  0.651        1.000      0.656
BuyHoldEqualWeight          0.638       0.876       0.862   0.590  0.995        0.656      1.000
```

CSReversal vs existing strategies: max |corr| **0.71**, mean |corr|
**0.63**. Criterion-2 hurdle is < 0.4. Fails.

The intuition: when every strategy on the same FX panel ends up long
the same handful of currencies whose 200-day SMA is met, they all share
exposure to "broad foreign-currency strength vs USD" — the dollar index
factor dominates. The "anti-momentum" claim of cross-sectional reversal
turns out to be a rank-only statement; in dollar-units it loads heavily
on the same dollar factor as everything else.

(For comparison, BBReversion on the **single-asset** crypto basket
achieved 0.04 mean |corr| because each strategy traded different assets.
On a shared FX universe everything correlates with the dollar.)

## 8 · Crypto cross-validation (corroboration only)

Per task brief, crypto is corroboration not acceptance-bearing. On a
7-coin daily panel 2019-2026 with 10 bps fees:

| Window | Sharpe | CAGR | MaxDD |
|---|---:|---:|---:|
| Full | +0.52 | +15.3 % | -80.8 % |
| OOS (last 30 %) | +0.11 | -11.9 % | -54.3 % |

Sharp ratio collapses to zero OOS and the drawdown is unacceptable for
production. The crypto result reinforces, not rescues, the FX
verdict: cross-sectional reversal **is not a robust alpha on either
asset class** at these horizons.

## 9 · What would be required to revive the idea

1. **A genuinely tradable basis**. The current cross-section is "FX vs
   USD"; the dollar is one factor and dominates. A multi-currency
   *cross-rate* basis (EUR/GBP, AUD/NZD, …) would express residual
   cross-sectional dispersion *after* netting the dollar. Builds on
   triangular-arbitrage data we don't currently have.
2. **A carry-adjusted return signal**. Menkhoff et al. (2012) show the
   gross momentum/reversal signal in FX is mostly the carry component.
   Subtracting the per-currency short-rate differential each day strips
   that out; the residual reversal effect is robust academically.
   Implementing it requires a per-currency rate panel which the
   ``datasets/exchange-rates`` source does not include.
3. **An explicit USD-regime conditioning gate**. Pre-trade test:
   "is the dollar index trending strongly today?" If yes, sit out; if
   no, trade. This is *regime conditioning at the basket level* rather
   than per-asset (the current 200-SMA filter). Risk: data-snooping
   the regime threshold.
4. **A long/short dollar-neutral construction**. The current contract
   forces long-only weights summing to 1. Going long bottom-K AND short
   top-K (sum to 0) is dollar-neutral by construction and the
   theoretical optimum form of the strategy. This requires a
   ``PortfolioStrategy``-equivalent ABC that supports signed weights and
   a backtest engine that handles short fills, which the current
   ``PortfolioEngine`` (vectorbt with `targetpercent`) does not handle
   cleanly. Building that infrastructure is a separate task — see
   ``research/meta/2026-05-07-bottlenecks.md`` for related gaps.
5. **A different universe entirely.** Cross-sectional **equity**
   reversal (US S&P 500 stocks; daily 5-21 day horizon) is the most
   robust short-term reversal effect documented in the literature
   (Heston-Sadka 2008). Doing it requires daily updated single-stock
   OHLC, which the sandbox does not currently expose. If a future round
   gains access to e.g. ``Tiingo`` or daily-updated
   ``mlfinlab/stock_prices`` (which currently stops in 2016), this
   strategy direction should be re-attempted on the equity cross-section
   before FX.

## 10 · Artefacts preserved for future agents

```
research/cs_reversal_strategy.py        — clean, typed implementation of the strategy class
research/cs_reversal_strategy_test.py   — 17 unit tests (all pass)
research/cs_reversal_backtest.py        — end-to-end validation harness
research/data_loader.py                 — extended with fetch_fx_g10()  (USEFUL)
research/data/FX_G10.parquet            — cached G10 FX panel, 1971-2026
research/rejected/cs_reversal.md        — this note
```

To reproduce:

```bash
uv sync --extra dev --extra backtest --extra app
cd research && uv run pytest cs_reversal_strategy_test.py -q
uv run python research/cs_reversal_backtest.py
```

## 11 · Honest accounting of the round

What worked:
  - The first FX panel ever wired into the repo's research toolchain.
    ``fetch_fx_g10`` covers 9 G10 currencies, daily, 1971-2026. This
    survives the rejection and unblocks every future FX-based agent.
  - A clean, typed, 17-test ``CSReversal`` reference implementation that
    inherits ``PortfolioStrategy`` and runs through the existing
    ``PortfolioEngine`` end-to-end.

What didn't:
  - The alpha hypothesis. Short-horizon cross-sectional reversal on
    spot FX vs USD is not a robust effect in the 1999-2026 window I
    tested, with or without a long-term trend filter, across four
    sub-universes and a 27-cell parameter grid. The economic mechanism
    behind the failure (dollar-factor dominance of cross-sectional
    return dispersion) is structural; a small re-tune is not enough.

Acceptance criteria scorecard:

| # | Criterion | Result |
|---|---|---|
| 1 | OOS Sharpe ≥ 1.0 and MaxDD ≤ 30 % on a traditional-market asset | FAIL (-0.57 OOS, -38 % DD) |
| 2 | Correlation < 0.4 vs existing strategies on traditional markets | FAIL (mean 0.63) |
| 3 | Strong regime performance + clear economic story | PARTIAL (2025-26 +1.5 Sharpe only; story is "regime collapse to single factor") |

Strategy rejected. Pushed to ``agent/research-2026-05-15-cs-reversal``
without a PR per the round's rules.
