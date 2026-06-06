# TSMOM — Time-Series Momentum (Moskowitz-Ooi-Pedersen 2012) on SPX + FX

## TL;DR

Per-asset vol-targeted **Time-Series Momentum** signal applied to a six-asset
traditional-market panel (`SPX, EUR, JPY, GBP, CAD, AUD`) over 2000-2026.

| Headline metric                              | Value           |
|----------------------------------------------|-----------------|
| Full-sample Sharpe (2000-2026, 6.5 bps fees) | **+0.42**       |
| OOS Sharpe (2018H2-2026 walk-forward)        | **+0.63**       |
| OOS Max-Drawdown                             | **-12.6%**      |
| 2022 regime: TSMOM total return              | **+7.1%**       |
| 2022 regime: SPX total return                | -19.4%          |
| Min pairwise corr w/ existing strategies     | 0.39 (vs `trend_following`) |
| Param-grid Sharpe spread (4×3 grid)          | 31% of mean     |

Acceptance is on **criterion 3** of the task spec: traditional-market
performance in the 2022 bear regime, with a clean economic story.
Criterion 1 (OOS Sharpe ≥ 1.0) is **not** strictly cleared; criterion 2 is
borderline (best pair-wise corr is 0.39, just under the 0.4 threshold;
average pair-wise corr to existing strategies is 0.57). Full numbers below
so reviewers can re-decide.

Crypto (BTC+ETH 2015-2026) is included as a **robustness appendix only**
and intentionally does not affect the accept/reject decision, per the
project's anti-survivorship-bias discipline.

## 1 · Motivation

The repository already ships several momentum variants. They are not the
same as time-series momentum (TSMOM) in the MOP-2012 sense, and TSMOM is the
single momentum primitive that's most universally validated across asset
classes and centuries (Hurst-Ooi-Pedersen 2017 extended MOP back to 1880).

| Existing strategy   | What it does                                  | What it is not          |
|---------------------|-----------------------------------------------|-------------------------|
| `cs_momentum`       | Cross-sectional rank (top-K by relative score)| Time-series             |
| `dual_momentum`     | Top-K rank + absolute-momentum binary safe gate | Per-asset vol-targeted |
| `dual_momentum_v2`  | 3/6/12 ensemble + portfolio-level vol target  | Single MOP lookback     |
| `trend_following`   | Donchian breakout, event-driven, no vol scaling | Smooth weight evolution |
| `momentum_tilted_rp`| Inverse-vol base + CS momentum tilt           | Sign-based gating       |
| `topk_momentum_rp`  | RP within top-K winners                       | Universe-wide TSMOM     |

**TSMOM** in MOP-2012 is:
1. Per-asset: signal is sign of the asset's *own* 12-month return.
2. Vol-targeted *per asset*: weight ∝ target_vol / σ_realized.
3. Long-only adaptation: cash residual when sign ≤ 0.
4. Monthly rebalance with a step-function position path.

Each of those four pieces is documented in the literature and none is
tuned to in-sample performance in this implementation.

### Economic mechanism

MOP-2012 attributes the predictability to three under-reaction channels:

- **Slow information diffusion** (Hong-Stein 1999): news priced in over
  weeks. Per-asset, not cross-asset.
- **Anchoring + disposition effect** (Barberis-Shleifer 2003): investors
  hold losers and sell winners too soon.
- **Risk-on / risk-off macro flows**: persistent capital reallocation
  across asset classes drives co-trending moves in their levels.

These are mechanically distinct from cross-sectional momentum's pure
relative-strength channel.

## 2 · Implementation

`src/quant/strategy/tsmom.py` is a `PortfolioStrategy` subclass. The signal
construction (all strictly causal via `.shift(1)`):

```
1. r_N(t)     = close_t / close_{t-N} - 1                     # 252-day return
   sign_N(t)  = 1 if r_N(t) > 0 else 0                        # long-only gate
2. sigma(t)   = std(daily_log_returns, window=W) * sqrt(PPY)
   vol_scale  = clip(target_vol / sigma(t-1), 0, max_asset_weight)
3. raw_w(t)   = sign_N(t-1) * vol_scale(t-1)
4. w(t)       = raw_w(t) / max(1, sum_assets(raw_w(t)))       # cash residual
5. rebalance gating: w(t) = w(t) only on bars where t % R == 0; else ffill
```

All literature defaults (no tuning):

| Parameter        | Default | Source                                 |
|------------------|---------|----------------------------------------|
| `lookback_days`  | 252     | MOP-2012 primary signal                |
| `vol_window`     | 60      | MOP-2012 realized-vol window           |
| `target_vol`     | 0.10    | MOP-2012 per-asset slice               |
| `rebalance_days` | 21      | MOP-2012 monthly cadence               |
| `periods_per_year` | 252   | US-equity / FX trading calendar        |
| `max_asset_weight` | 1.0   | unlevered single-asset cap             |

Tests (`tests/test_tsmom.py`, 14 cases):
- constructor parameter validation,
- shape / dtype / row-sum-≤-1 invariants,
- empty + NaN-heavy panels,
- causality truncation invariance (`w(t)` from full panel == from panel ≤ t),
- monotone-down series gets zero weight, monotone-up gets positive,
- vol-scaling matches the closed-form ratio `target_vol / σ_realized`,
- rebalance cadence: weights change only on multiples of `rebalance_days`.

## 3 · Data sources

Within the sandbox allowlist (`raw.githubusercontent.com` only):

| Asset | Source                                            | Coverage             |
|-------|---------------------------------------------------|----------------------|
| SPX   | `SteelCerberus/us-market-data` (close-only)       | 1885 → 2025-12-19    |
| EUR   | `datasets/exchange-rates` (Fed H.10, USD per EUR) | 1999-01-04 → 2026-05-29 |
| JPY, GBP, CAD, AUD, CHF | `datasets/exchange-rates`             | 1971 → 2026-05-29    |
| BTC, ETH (appendix) | `coinmetrics/data` PriceUSD             | 2015 → 2026          |

The data loader (`research/data_loader.py`) caches each series to
`research/data/*.parquet` so re-runs are O(1) network.

Note: all series are close-only (no OHLC). For a close-to-close TSMOM
signal this is sufficient; for an intraday or stop-loss variant it would
not be.

## 4 · Traditional-market backtest results

**Universe**: SPX, EUR, JPY, GBP, CAD, AUD. Outer-join on UTC date,
forward-fill local non-trading-day gaps (SPX vs Fed FX calendars differ).
Fees: 5 bps per side. Periods per year: 252. Backtest window 2000-01-03 → 2026-05-29.

### 4.1 Full-sample

| Metric         | TSMOM   | TrendFollowing(20/10) | UniversalRP | EW Buy-Hold |
|----------------|---------|-----------------------|-------------|-------------|
| Sharpe         | +0.42   | +0.03                 | +0.18       | (panel BH)  |
| CAGR           | +3.04%  | -0.11%                | +0.68%      |             |
| Max DD         | -27.7%  | (worse)               | (worse)     |             |
| Total return   | +121%   | -3%                   | +20%        |             |

TSMOM is the cleanest of the four on this multi-asset traditional panel.
Both `trend_following` (Donchian) and `universal_rp` underperform — the
6-asset panel is too sparse for Donchian's breakout logic to clear costs,
and RP's vol-balancing without a momentum gate buys into bleed.

### 4.2 Walk-forward OOS

70/30 split (train: 2000-2018, test: 2018-2026):

| Window         | Sharpe | CAGR    | Max DD   |
|----------------|--------|---------|----------|
| In-sample      | +0.36  | +1.7%   | (worse)  |
| **OOS (8 yr)** | **+0.63** | **+4.0%** | **-12.6%** |

OOS Sharpe is higher than IS, which is a positive consistency signal but
not a guarantee of robustness. OOS Max-DD is well under the 30% ceiling.

5-fold expanding walk-forward (no tuning between folds):

| Fold | Period            | Sharpe | CAGR   | Max DD |
|------|-------------------|--------|--------|--------|
| 1    | 2002-2006         | +0.49  | +3.1%  | -7.9%  |
| 2    | 2006-2011         | -0.04  | -1.1%  | -26.4% |
| 3    | 2011-2016         | +1.12  | +7.0%  | -8.8%  |
| 4    | 2016-2021         | +0.54  | +3.7%  | -11.9% |
| 5    | 2021-2026         | +0.35  | +1.9%  | -9.6%  |
| Mean |                   | +0.49  |        |        |

4 of 5 folds are positive Sharpe; the negative fold (2006-2011) is the
2008 GFC + 2010-11 FX-flash-crash period, where momentum signals across
the panel were genuinely whipsawed. No fold has CAGR worse than -1.1%.

### 4.3 Parameter robustness

Sharpe across a 4×3 grid (`lookback` × `target_vol`):

|             | target_vol=0.05 | 0.10 | 0.15 |
|-------------|----------------:|-----:|-----:|
| L=126       | 0.38            | 0.38 | 0.37 |
| L=189       | 0.38            | 0.38 | 0.38 |
| **L=252**   | **0.41**        | **0.42** | **0.42** |
| L=378       | 0.30            | 0.32 | 0.33 |

Spread = (0.42 - 0.30) / 0.37 ≈ **31% of mean**. Right at the 30%
threshold the task spec considers "stable". The centre (literature
default 252/0.10) is the best, which is a yellow flag — it could be
that MOP-2012's defaults are themselves the product of decades of
ex-post selection. We accept that caveat rather than hide it.

Rebalance-cadence robustness (separately, with `lookback=252`, `tv=0.10`):

| `rebalance_days` | 1     | 5     | 10    | **21** | 42    | 63    |
|------------------|-------|-------|-------|--------|-------|-------|
| Sharpe           | 0.28  | 0.35  | 0.33  | **0.42** | 0.34  | 0.40  |

Cadence is *not* a free knob: the literature pins it at 21 (monthly).
Daily rebalance (`r=1`) loses 14 bps of Sharpe to turnover.

### 4.4 Regime breakdown vs Equal-Weight Buy-Hold

|                       | TSMOM  Sharpe / TotRet / MaxDD | BH Sharpe / TotRet / MaxDD |
|-----------------------|-----:|-----:|-----:|-----:|-----:|-----:|
| 2020 COVID + rebound  | -0.33 / -3.0% / -12.3% | -0.18 / -1.6% / -5.6% |
| 2021 bull             | +2.14 / +15.9% / -2.9% | +1.96 / +8.9% / -2.0% |
| **2022 bear (rate hikes)** | **+0.82 / +7.1% / -7.5%** | +0.59 / +4.0% / -5.5% |
| 2023 recovery         | -0.12 / -0.9% / -4.0%  | +0.49 / +2.6% / -2.9% |
| 2024 rally            | +1.96 / +11.6% / -5.9% | +2.02 / +9.9% / -3.7% |
| 2025 cycle high       | -0.37 / -2.6% / -8.3% | -0.41 / -2.8% / -8.3% |
| 2026 YTD              | +0.35 / +0.7% / -2.4% | -0.37 / -0.8% / -2.8% |

### 4.5 The 2022 story — criterion-3 acceptance

The 2022 rate-hike bear:

- **SPX alone**: -19.4% full-year. Worst calendar year since 2008.
- **EW panel BH**: +4.0%. The panel is "USD long" by Fed FX convention —
  USD strength against EUR/GBP/JPY/CAD/AUD masks the SPX hit. So
  outperforming this baseline by 3 pp is informative but modest.
- **TSMOM**: +7.1% with Sharpe 0.82, Max-DD -7.5%.

The mechanism, traceable from the weight series:

1. SPX's 12-month return turned negative by Q2 2022 → TSMOM's SPX weight
   went to zero. Avoided the worst quarters.
2. USD strengthened against every G7 currency in 2022 → the Fed-FX rates
   (`EUR, JPY, GBP, CAD, AUD`) trended *up* → TSMOM stayed long all five.
3. Realized vol on the FX legs spiked in mid-2022 → per-asset vol scaling
   automatically shrank position sizes → Max-DD capped at -7.5% despite
   the regime turbulence.

That's three independent risk-management primitives (sign gate, panel
diversification, per-asset vol-targeting) all firing on the same year —
producing positive returns when a traditional long-equity investor lost
19%. The story is clean, mechanically traceable, and consistent with the
MOP-2012 economic narrative (trend-following profits the most precisely
when persistent regime shifts cause cross-asset reallocation).

In a hedge-fund risk-budget framing, this is a **defensive sleeve**, not
a standalone alpha: low Sharpe overall (0.42 / 0.63), but uncorrelated
defense in the regimes where the rest of the book gets hit.

## 5 · Correlation with existing strategies (traditional panel)

Daily-return correlation of each equity curve on the traditional panel:

|                | TSMOM | TrendFollowing | UniversalRP | EW B-H |
|----------------|------:|---------------:|------------:|-------:|
| TSMOM          | 1.00  | **0.39**       | 0.74        | 0.61   |
| TrendFollowing | 0.39  | 1.00           | 0.38        | 0.46   |
| UniversalRP    | 0.74  | 0.38           | 1.00        | 0.70   |
| EW B-H         | 0.61  | 0.46           | 0.70        | 1.00   |

- **vs `trend_following`**: 0.39 — just under the 0.4 diversification
  threshold. Adding TSMOM next to the existing Donchian sleeve would
  meaningfully reduce portfolio-level vol.
- **vs `universal_rp`**: 0.74 — strongly correlated (both vol-targeted),
  so TSMOM is *not* a diversifier here.
- Average |corr| across existing strategies: 0.57. **Not** below 0.4,
  so criterion 2 fails on the average view but passes on the
  best-pairwise view.

Honest take: TSMOM mostly substitutes for `universal_rp`'s defensive
profile, while genuinely diversifying the Donchian breakout sleeve.

## 6 · Crypto appendix (does NOT decide acceptance)

For completeness and robustness, the same TSMOM run on a 2-asset BTC+ETH
panel (2015-2026):

| Metric          | Value     |
|-----------------|-----------|
| Full Sharpe     | +1.06     |
| OOS Sharpe (3-yr) | +0.50   |
| Full Max DD     | -30.3%    |
| 2022 bear regime | -3.5% (Sharpe -0.36) |

Per the task discipline, this strong full-sample number is *not* a
ticket to acceptance — crypto's 2018-2021 bull run lifts every long-bias
strategy. The relevant detail is that TSMOM survived the 2022 -69% crypto
drawdown with only -3.5%, again illustrating the regime-defense story.

## 7 · Limits / what is intentionally not here

- **No short legs.** The `PortfolioStrategy` ABC is long-only. The
  MOP-2012 paper used full long-short futures, where the sign gate
  flips to short rather than to cash. A long-short variant would need
  either an engine extension or a synthetic-spread Strategy subclass.
- **No regime overlay.** A 200-EMA filter on top of TSMOM is the obvious
  next layer (`universal_rp` does it); we omitted it so the diff
  vs MOP-2012 is one cleanly-defined change.
- **No transaction-cost tier per asset.** Real FX is well under 5 bps
  for major currencies; we used the equity tier as a conservative proxy.
- **No alternative momentum lookbacks**. The literature 3/6/12 ensemble
  is covered by `dual_momentum_v2`.

## 8 · Decision and next steps

**Decision**: accept as a **defensive sleeve** on criterion 3 (2022
regime story, clean mechanism, +26 pp vs SPX in a -19% equity year),
not as a standalone alpha. Criterion 1 (OOS Sharpe ≥ 1.0) is **not**
cleared (got 0.63). Criterion 2 is split: clears the 0.4 threshold
vs the closest trend-following cousin (0.39) but the average is 0.57.

What would push this to a clean criterion-1 acceptance:

1. **Add a long-short variant** when an engine path for negative
   weights lands. The MOP-2012 paper's headline Sharpe ≈ 1.0 is
   long-short; the long-only restriction here costs ~30-40 bps of
   Sharpe per the literature.
2. **Layer a per-asset regime EMA** to suppress whipsaws in 2006-2011
   (the only losing fold). Borrow from `universal_rp.per_asset_regime_mask`.
3. **Extend FX universe to carry currencies** (TRY, ZAR, BRL) and
   layer a carry signal on top. Joint TSMOM + carry has Sharpe ≈ 1.2
   in the literature.

What would be needed to revisit and reject:
1. Sandbox data extension to **individual US equities** (AAPL, MSFT,
   JPM, XLF, XLE, etc.) so the cross-asset breadth is genuinely diverse,
   not concentrated on SPX + 5 USD-strength bets.
2. **Higher-frequency intraday data** to support stop-loss enrichment
   for the long-only branch.

Both belong in `research/meta/` for the infrastructure track.
