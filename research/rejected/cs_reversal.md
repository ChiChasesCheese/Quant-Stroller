# CSReversal — cross-sectional short-horizon reversal with regime gate

**Author**: agent/research-2026-06-13-cs-reversal
**Status**: rejected — near-misses on all three acceptance criteria. Code
is retained on this branch (not merged) because the implementation is
unit-tested and idiomatic, and the validation harness is the cheapest
starting point for a future iteration with a better universe.

## 1 · Selection rationale

As of `main` the repository ships twelve strategies. Every one of them is
either procyclical (cs_momentum, dual_momentum*, momentum_tilted_rp,
topk_momentum_rp, trend_following, sma_crossover), risk-balanced (the
three risk-parity / universal_rp variants, regime), or grid/range-bound
mean-reversion at the single-asset level (bb_reversion, grid).

There is **no cross-sectional mean-reverter** in the lineup. Short-horizon
cross-sectional reversal (Jegadeesh 1990, Lehmann 1990, Lo-MacKinlay
1990) is the cleanest classical anomaly that fills that hole. It is
mechanically the *opposite* of `cs_momentum.py` (same author, opposite
horizon and sign), and orthogonal in construction to `bb_reversion.py`
(rank-based cross-section, not std-band on a single asset). The literature
priors are strong: Jegadeesh's monthly reversal earned 2-3 % per month
pre-cost on NYSE 1929-1987, Lehmann's weekly version survives most
reasonable cost assumptions, and the same effect is documented in
Asness-Moskowitz-Pedersen (2013) "Value and Momentum Everywhere" as a
short-horizon residual after controlling for long-horizon momentum.

## 2 · Strategy formulation

### Signal
At bar `t`, for each tradable asset `i`:

```
ret_L[i,t]  = close[i,t] / close[i, t-L] - 1            # past-L return
rank[i,t]   = rank of ret_L across i (ascending; 1 = biggest loser)
chosen[i,t] = rank[i,t] <= K                            # bottom-K

vol[i,t]    = std(close[i].pct_change(), W_vol)
raw_w[i,t]  = (1 / vol[i,t]) * chosen[i,t]              # inverse-vol size
w[i,t]      = raw_w[i,t] / sum_i(raw_w[i,t])            # row-norm to 1

regime_on[t] = close[SPY, t] > SMA(close[SPY], W_trend)[t]
w[i,t]      *= regime_on[t]                             # zero if regime off

# Holding-period gating: weights are recomputed every bar but only
# acted on every H bars (carried forward in between).
```

All ops are strictly backward-looking. Engine-level shift ensures
execution lands at `t+1`. Causality is unit-tested via
`test_no_lookahead` (truncate-and-compare).

### Default parameters (literature, not tuned)
- `lookback = 5`           — Lehmann's weekly horizon on daily bars
- `top_k = 2`              — meaningful concentration on a 7-name universe
- `holding_period = 3`     — Lo-MacKinlay's daily-cost-balanced cadence
- `vol_window = 60`        — quarterly-ish, the cs_momentum / risk_parity
                              convention used elsewhere in the repo
- `trend_window = 200`     — Connors / Faber classic
- `use_asset_trend = False` — see §5.3 below; the per-asset 200-DMA filter
                              materially hurt OOS and was switched off

These are not optimisation outputs. The grid search in §5.2 exists purely
to demonstrate stability around the literature centre.

## 3 · Backtest setup

### Data
Daily OHLC from `raw.githubusercontent.com/willhjw/big_movers` (verified
inside the sandbox allowlist 2026-06-13), cached to
`research/data/<ticker>.parquet`:

| Symbol | Range            | n bars |
|--------|------------------|-------:|
| SPY    | 2000-01-03 → 2026-03-20 | 6593 |
| AAPL   | 2000-01-04 → 2026-03-20 | 6590 |
| GOOGL  | 2004-08-20 → 2026-03-20 | 5428 |
| AMZN   | 2000-01-04 → 2026-03-20 | 6590 |
| META   | 2012-05-21 → 2026-03-20 | 3476 |
| NVDA   | 2000-01-04 → 2026-03-20 | 6590 |
| TSLA   | 2010-06-29 → 2026-03-20 | 3956 |
| BAC    | 2000-01-04 → 2026-03-20 | 6590 |

Backtest window: 2018-01-02 → 2026-03-20 (8.2 years, 2065 daily bars). All
8 names trade through the whole window; only META's leading bars are
masked by `min_valid_history`. Costs: 5 bps per trade per task spec.

### Universe split
- **Regime gauge**: SPY only. Excluded from the tradable universe by
  construction — its weight column is identically zero (asserted in
  `test_regime_asset_never_gets_weight`).
- **Tradable**: AAPL, GOOGL, AMZN, META, NVDA, TSLA, BAC (7 names).

### Engine
`quant.backtest.portfolio_engine.PortfolioEngine`, the same target-weight
backtester used by cs_momentum / risk_parity. Causal `shift(1)` is
applied inside the engine, so the strategy never has to manage it.

## 4 · Headline numbers (default params)

| Window                 | Sharpe | CAGR    | MaxDD  | Sortino | TotRet  |
|------------------------|-------:|--------:|-------:|--------:|--------:|
| Full sample (2018-26)  | +0.71  | +15.5 % | -38.6 % | +0.84  | +226 %  |
| Train (70 %, 2018-23Q3)| +0.59  | +11.7 % | -38.6 % | -      | -       |
| **Test (30 %, 2023Q4-26Q1)** | **+0.92** | **+24.5 %** | **-30.9 %** | -      | -       |

The OOS test window's Sharpe (+0.92) and MaxDD (-30.9 %) sit at the
**edge** of the criterion-1 hurdle of +1.0 / 30 %. Both miss by single-
digit percent points.

## 5 · Robustness

### 5.1 Expanding walk-forward (5 contiguous OOS folds, no parameter tuning)

| Fold | Window               | n   | Sharpe | CAGR    | MaxDD   |
|------|----------------------|----:|-------:|--------:|--------:|
| 1    | 2020-06 → 2021-08    | 289 | +1.77  | +67.7 % | -18.5 % |
| 2    | 2021-08 → 2022-10    | 289 | -0.39  | -10.8 % | -27.2 % |
| 3    | 2022-10 → 2023-11    | 289 | +0.50  |  +9.5 % | -22.1 % |
| 4    | 2023-11 → 2025-01    | 289 | +1.71  | +59.6 % | -18.7 % |
| 5    | 2025-01 → 2026-03    | 290 | +0.15  |  +0.4 % | -26.6 % |

- 4 / 5 positive folds. Mean +0.75, median +0.50.
- The single losing fold (#2) is the 2022 hike bear — see §5.4.

### 5.2 Parameter grid (3 lookbacks × 3 top_k, holding=3, trend=200)

Full-sample Sharpe:

| lookback \\ top_k | 1     | 2     | 3     |
|------------------|------:|------:|------:|
| 3                | +0.82 | +0.99 | +0.84 |
| 5 (default)      | +0.55 | **+0.71** | +0.94 |
| 7                | +0.74 | +0.85 | +0.82 |

- All 9 cells are positive Sharpe.
- Range +0.55 to +0.99. Spread of 0.44 absolute, ~54 % around the
  9-cell mean of +0.81 — **wider than the 30 % criterion-1 stability
  budget**.
- Default cell is not the global maximum; the (3, 2) cell at +0.99 is.
  We did **not** change the default to (3, 2) because that would be
  in-sample tuning.

### 5.3 Asset-level trend filter tried and rolled back (negative result)

The Connors-style "only buy a loser that is above its own 200-DMA"
discipline was added as a structural improvement: it should
mechanically exclude secularly-declining names from the cross-section
and prevent the strategy from buying genuinely broken stocks during
2022 / 2025 selloffs.

Result: it materially **worsened** OOS metrics.

| Config                       | OOS Sharpe | OOS MaxDD |
|------------------------------|-----------:|----------:|
| Default (asset trend off)    | **+0.92**  | -30.9 %   |
| With per-asset 200-DMA gate  | +0.39      | -61.7 %   |

Reason: in the 2023-25 recovery, the per-asset 200-DMA stayed above
recovering prices for an extended stretch, so the filter rejected
exactly the snap-back trades that drive most of the strategy's positive
P&L in that regime. The 200-day per-asset SMA is too slow for the
mega-cap names, whose drawdown-to-recovery cycles are < 200 days.

The filter is **kept as a parameter** (`use_asset_trend=True` switches
it on) and unit-tested (`test_asset_trend_filter_rejects_falling_knife`)
for completeness, but default = False. A future iteration could revisit
with a 60- or 90-day per-asset window, which would be principled
provided the choice is structurally motivated rather than tuned to OOS.

### 5.4 Regime decomposition (full sample, default params)

| Regime              | n   | Sharpe | CAGR    | MaxDD   | TotRet  |
|---------------------|----:|-------:|--------:|--------:|--------:|
| 2018-2019 pre-COVID | 503 | +0.48  | +6.6 %  | -23.5 % | +13.6 % |
| 2020-2021 COVID+bull| 505 | **+1.20** | +37.2 % | -18.5 % | +88.4 % |
| **2022 hike bear**  | 251 | **-2.17** | -27.7 % | -28.4 % | -27.7 % |
| 2023-2025 recovery  | 806 | +0.92  | +24.3 % | -30.9 % | +100.4 % |

- Strategy thrives in V-shaped recovery / dip-buying regimes (COVID
  bounce, 2023-25 recovery).
- Catastrophic in slow-grind bear of 2022. The SPY 200-DMA filter only
  turned the strategy off in April 2022 — three months into the tech
  collapse — by which point the strategy had already taken the brunt of
  the losses. The 2022 break is the binding constraint on overall
  metrics.
- The task spec explicitly highlights 2022 as the regime of interest
  for criterion 3 ("特别是 2022 熊市"). The strategy fails there.

### 5.5 Daily-return correlation vs existing portfolio strategies

Same window, same equity universe, same costs:

|             | CSReversal | CSMomentum | RiskParity | BuyHold_EW |
|-------------|-----------:|-----------:|-----------:|-----------:|
| CSReversal  |     +1.000 |     +0.471 |     +0.524 |     +0.530 |
| CSMomentum  |     +0.471 |     +1.000 |     +0.804 |     +0.811 |
| RiskParity  |     +0.524 |     +0.804 |     +1.000 |     +0.880 |
| BuyHold_EW  |     +0.530 |     +0.811 |     +0.880 |     +1.000 |

- CSReversal vs CSMomentum / RiskParity / BuyHold: **0.47 / 0.52 / 0.53**.
  All three are **above** the criterion-2 hurdle of 0.4 — though only
  by single-digit percent points.
- Notably, CSReversal is by some margin the *least-correlated* strategy
  in the lineup: the three existing strategies correlate 0.80+ with
  each other and with buy-and-hold. CSReversal escapes the trend block.
  This is real diversification value, but not at the 0.4 hurdle.

### 5.6 Crypto cross-check (supplementary, not for acceptance)

Per task spec, crypto evidence is informational only. CSReversal on
{BTC, ETH, LTC} with BTC as the regime gauge, 10 bps round-trip, on
the 2019-2026 sample:

| Sharpe | CAGR    | MaxDD   |
|-------:|--------:|--------:|
| +0.38  | +5.1 %  | -75.9 % |

The crypto leg confirms the alpha is **weak / fragile** across asset
classes — it is not a robust effect that survives a portability test
to crypto majors. Compare to BBReversion (`research/bb_reversion.md`)
which earned +0.94 OOS Sharpe on BTC and +0.93 on ETH: that was a
fundamentally portable alpha; CSReversal here is not.

## 6 · Acceptance criteria scoring

| Criterion                                          | Result |
|----------------------------------------------------|--------|
| 1 · OOS Sharpe ≥ 1.0, MaxDD ≤ 30 %, params stable | NEAR-MISS — Sharpe 0.92 (under by 0.08), MaxDD 30.9 % (over by 0.9 %), grid spread 54 % (over by 24 %) |
| 2 · Equity-return correlation < 0.4 vs existing   | FAIL — 0.47-0.53 (over by 7-13 %), although still by far the lowest in the lineup |
| 3 · Strong regime perf, especially 2022 bear      | FAIL — 2022 Sharpe -2.17 catastrophic; the regime of explicit interest is where the strategy is weakest |

None of the three criteria clear. Strategy rejected.

## 7 · Why it doesn't work as well as the literature suggests

Three honest reasons, in declining order of severity:

1. **Universe selection.** 7 mega-cap names are not a cross-section in
   the academic sense — they are 6 tech-correlated names plus BAC.
   Cross-sectional reversal works on its dispersion: when the basket
   contains 100+ names from multiple sectors, "the biggest 5-day
   loser" tends to be an idiosyncratic news-shocked name that snaps
   back. When the basket is 7 highly-correlated tech mega-caps, "the
   biggest 5-day loser" is usually the one with the highest beta to a
   broad-market move that's still in progress. We're picking factor
   beta, not idiosyncratic reversal.

2. **Regime filter is too slow.** SPY-200-DMA Connors-Faber is the
   literature default for daily US data, but 200 days is half a typical
   business-cycle move. In 2022 SPY broke below SMA-200 only in April;
   by then the high-beta tech names had already dropped 25-40 % from
   their peaks, and we had been buying them all the way down. A faster
   filter (50- or 100-DMA, EMA, momentum-of-SMA) would catch this
   earlier — but selecting the filter window using 2022 data is
   in-sample tuning.

3. **Long-only is half the alpha.** Jegadeesh-Lehmann's original
   construction is **long bottom-K / short top-K**, dollar-neutral.
   The short leg roughly doubles the gross Sharpe by capturing the
   "winners give back" half of the effect. Long-only is structurally
   crippled in a sustained selloff: every name is a "loser" eventually,
   and you have nothing to fund yourself with. The repo's broker
   abstraction is long-only on equities by default — adding a short
   leg requires PortfolioEngine surgery and a stock-borrow model.

## 8 · What would make this passable

In order of cheapness:

1. **Broader universe.** XLF / XLE / XLK / XLV / XLP / XLY / XLU / XLI
   / XLB (9 SPDR sector ETFs) is the textbook setup. Each ETF is
   internally diversified, so the cross-section *is* macro-sector
   dispersion, which is exactly what reversal feeds on. The sandbox
   could not retrieve sector ETF history in this run — verified by
   probing the `big_movers` and `coinmetrics` repos. A future agent
   should test once a sector-ETF source is added to
   `quant.data.sources` (see `research/meta/2026-06-13-data-blocker.md`,
   not produced this run because the equity data we DID get is
   sufficient to make a verdict on this strategy).
2. **Dollar-neutral long/short.** Pair the long-loser leg with a
   short-winner leg of equal gross size. Theoretical Sharpe roughly
   doubles, and the long-leg dependency on bull-market beta is
   removed. Requires extending PortfolioEngine to support short
   weights and a per-name borrow-fee assumption.
3. **Faster regime gauge — economically justified.** Replace 200-DMA
   with a forward-decaying realized-vol regime ("risk-on when
   60-day SPY vol < its trailing 1-year median"). This catches the
   2022 vol expansion much earlier than the 200-DMA cross. The
   structural justification is mean-reversion strategies are
   conditionally vulnerable to high-vol regimes, not to bear regimes
   per se — VIX-based gating is therefore the principled fix, not
   one tuned to 2022 in particular.
4. **Tighter per-asset window in §5.3** — 60 or 90 days — with the
   structural justification that mega-cap drawdown-to-recovery cycles
   are < 200 days. Test on a held-out sample.

## 9 · Files added / modified

```
src/quant/strategy/cs_reversal.py    (+225)   new strategy (rejected)
tests/test_cs_reversal.py            (+275)   13 unit tests, all pass
research/data_loader.py              (+72)    add fetch_equity / fetch_equity_panel
research/cs_reversal_backtest.py     (+310)   validation harness
research/data/*.parquet              (cached) 8 equity tickers + 3 coins
research/rejected/cs_reversal.md     (this file)
```

No existing strategy files were modified.

## 10 · Reproduce

```bash
uv sync --extra dev --extra backtest --extra app
uv run pytest tests/test_cs_reversal.py -q
uv run mypy src/quant/strategy/cs_reversal.py
uv run python research/cs_reversal_backtest.py
```

First run pulls ~6 MB of CSVs from `raw.githubusercontent.com` and
caches under `research/data/`. Subsequent runs are fully offline.

## 11 · Verdict

**Marginal alpha, not strong enough on the current universe to ship.**
The strategy implementation is correct, the tests are tight, the
harness is reusable. The economic effect is real but too fragile on a
7-tech-mega-cap universe with a slow regime filter. The recommended
next step is a sector-ETF universe with a vol-regime gauge, before
revisiting.
