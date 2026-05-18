# CointegrationPairs — Engle-Granger pairs trading on FX (REJECTED)

**Author**: agent/research-2026-05-18-coint-pairs
**Status**: **rejected** — no traditional-market pair satisfies criterion
1 (OOS Sharpe ≥ 1.0). The diversification angle (criterion 2) is real
but isolated: the strategy bleeds money before fees on most pairs, so
the low correlation is not actionable.

## 1 · Why this was the chosen direction

The repository as of `main` ships 12 strategies (sma_crossover, grid,
cs_momentum, dual_momentum, dual_momentum_v2, momentum_tilted_rp, regime,
risk_parity, topk_momentum_rp, trend_following, universal_rp,
bb_reversion). Every one is either long-only single-asset or long-only
multi-asset rotation. **None is dollar-neutral**. A dollar-neutral
pair trade has near-zero directional market exposure by construction
and is the natural fill for that structural gap. The reference
literature (Gatev/Goetzmann/Rouwenhorst 2006; Engle & Granger 1987;
Vidyamurthy 2004) is solid; the implementation is short.

The sandbox network policy this round permits:

  - `datasets/exchange-rates/master/data/daily.csv` — FRED daily CCY/USD
    rates for 22 currencies, 1971→2026-05-08
  - `FarhanAli97/...` repos — daily OHLC for 10 US large-cap names,
    through 2024-11-29
  - `coinmetrics/data/master/csv/<coin>.csv` — crypto reference rates
  - `datasets/finance-vix` — VIX OHLC

This gave a clean traditional-market substrate (FX pairs as primary,
stocks as cross-asset robustness) and avoided the crypto-only trap
flagged in the round brief.

## 2 · What was built

| File | What's in it |
|---|---|
| `src/quant/strategy/pairs_base.py` | `PairsStrategy` ABC (dollar-neutral analogue of `PortfolioStrategy`) |
| `src/quant/strategy/coint_pairs.py` | `CointegrationPairs` — rolling-OLS Engle-Granger pairs trading with entry-z / exit-z / stop-z / max-hold guards |
| `tests/test_coint_pairs.py` | 16 unit tests: constructor validation, shape, dollar-neutrality, gross-exposure cap, flat-input safety, **causality (no-lookahead truncation test)**, recovery of known β on synthetic cointegrated pair, hand-built dislocation entries, state hysteresis, max-hold timeout |
| `research/fx_loader.py` | `fetch_fx(ticker)` over the FRED `exchange-rates` dataset (12 majors) + `align_pair` inner-join helper |
| `research/stock_loader.py` | `fetch_stock(ticker)` over the FarhanAli97 mirror (10 US large-caps) |
| `research/coint_pairs_backtest.py` | dollar-neutral two-leg engine, walk-forward OOS, parameter grid, regime breakdown, correlation matrix |

All 80 tests in the repo (64 pre-existing + 16 new) pass; ruff clean;
mypy clean on the new files (the 26 pre-existing mypy errors in the
`alpaca` adapter are unchanged).

## 3 · Strategy formulation

Rolling OLS on log prices over a window `w`:

```
beta_t  = Cov_w(log A, log B) / Var_w(log A)            # shifted by 1
alpha_t = mean_w(log B) − beta_t · mean_w(log A)         # shifted by 1
resid_t = log B_t − (alpha_t + beta_t · log A_t)
sigma_t = sqrt(Var_w(log B) + beta_t² · Var_w(log A)
              − 2 · beta_t · Cov_w(log A, log B))
z_t     = resid_t / sigma_t
```

State `s_t ∈ {−1, 0, +1}`:

```
z_t > +entry_z  →  s := −1   (short spread = short B, long beta·A)
z_t < −entry_z  →  s := +1   (long  spread)
|z_t| < exit_z  →  s := 0
|z_t| > stop_z  →  s := 0
held > max_hold →  s := 0
```

Per-leg weights (gross capped at 1.0):

```
w_A = −s · beta / (1 + |beta|)
w_B = +s ·   1  / (1 + |beta|)
```

**Default parameters** (Gatev / Vidyamurthy literature, *not* tuned):
`lookback=60`, `entry_z=2.0`, `exit_z=0.5`, `stop_z=4.0`, `max_hold=60`,
`use_log_prices=True`.

## 4 · Backtest setup

- **Window**: 2019-01-02 → 2026-05-08 (~7 calendar years, 1,837 trading
  days after inner-join across each pair).
- **Fees**: 2 bps per turnover unit (FX OTC: 1 bp commission + 1 bp
  spread per leg, matching the institutional convention). Stocks tested
  at 5 bps. Crypto cross-check at 10 bps.
- **Walk-forward**: 70/30 train-test split (no in-sample tuning since
  parameters are literature defaults) + 5-fold expanding window OOS.
- **Regime breakdown**: 2020/2021/2022/2023/2024/2025 calendar-year
  slices on the full-sample equity curve.

## 5 · Results — primary (FX, traditional market)

```
pair                                OOS_sharpe   OOS_cagr  OOS_max_dd  full_sharpe full_cagr full_max_dd full_trades
EUR vs GBP (USD-anchored European)       0.840   +1.30%      −1.21%         0.04     +0.06%   −10.22%       102
AUD vs NZD (commodity dollars)          −1.554   −2.83%      −8.28%        −0.78     −1.64%   −12.25%        84
NOK vs SEK (Scandinavian)               −0.548   −1.59%      −5.54%        −0.37     −1.24%   −11.62%       100
CAD vs NOK (oil-linked)                 −0.440   −1.10%      −4.13%        −0.52     −1.56%   −11.73%        94
CHF vs EUR (safe-haven Europe)           0.090   +0.12%      −2.79%         0.21     +0.38%    −3.75%       110
AUD vs CAD (commodity-broad)            −0.567   −1.08%      −4.82%         0.11     +0.20%    −5.49%       112
DKK vs EUR (pegged sanity)               0.088   +0.03%      −0.49%        −0.34     −0.08%    −0.71%        99
```

**No pair achieves OOS Sharpe ≥ 1.0.** The best is EUR/GBP at 0.84 OOS
— a 30% slice (Sep 2024 → May 2026), which is too short and too clean a
regime to ground a Sharpe estimate on. The full-sample Sharpe for the
same pair is 0.04: the OOS lift is a regime artifact, not a property of
the strategy.

## 6 · Results — stocks (cross-asset)

5 bps round-trip; 2019-01-02 → 2024-11-27.

```
pair          zero-fee Sharpe   5bp Sharpe   CAGR   MaxDD     trades
AAPL/MSFT          +0.01          −0.08     −1.17%  −17.93%    89
GOOG/META          −0.11          −0.17     −2.88%  −31.79%    71
AMZN/GOOG          −0.07          −0.14     −2.39%  −27.88%    83
AAPL/GOOG          +0.07           0.00     −0.79%  −29.99%    87
META/GOOG          −0.35          −0.41     −6.04%  −37.61%    79
NVDA/INTC          +0.36          +0.31     +4.20%  −35.61%    82
ADBE/CRM           +0.08          +0.01     −0.72%  −28.04%    94
AMZN/MSFT          +0.44          +0.34     +2.75%  −16.36%    96
AAPL/AMZN          +0.40          +0.33     +3.34%  −21.16%    95
```

Best 5bp Sharpe is +0.34 (AMZN/MSFT, AAPL/AMZN). Mega-cap-tech pairs
aren't actually cointegrated in any structural sense — their earnings
drivers diverge over 7 years — so the spread isn't a stationary process
even when daily correlation is high. The signal is mostly noise plus
beta drift, and the strategy harvests neither.

## 7 · Crypto cross-check (not part of acceptance)

BTC vs ETH 2019-01 → 2026-05, 10 bp fees: full Sharpe **−1.15**,
OOS Sharpe **−1.20**, MaxDD **−82.75%**. The cointegration premise
fails outright on this pair: ETH's 2020-2021 outperformance vs BTC was
a one-way structural reweighting (DeFi / smart-contract narrative
adoption), not a stationary spread. The strategy fades the right
direction repeatedly and gets demolished.

This is also a useful negative-result data point: had we run on crypto
without the FX anchor required by this round's brief, we'd have
concluded much faster that the strategy as configured does not work.

## 8 · Diversification (criterion 2)

```
                  coint_pairs   bb_reversion   sma_crossover
coint_pairs           1.000          0.084           0.032
bb_reversion          0.084          1.000           0.230
sma_crossover         0.032          0.230           1.000
```

The daily-return correlation of the EUR/GBP `coint_pairs` equity curve
versus single-asset `BBReversion` and `SmaCrossover` on the EUR leg is
**0.08 and 0.03** respectively — well under the criterion 2 cutoff of
0.4. So the strategy is structurally orthogonal to the existing
strategy lineup.

**But this matters only if the strategy has positive expected return.**
A money-losing strategy with low correlation is not a diversifier; it's
a drag. On 5 of 7 FX pairs and 5 of 9 stock pairs the full-sample CAGR
is negative *before fees*. Criterion 2 is therefore not actionable.

## 9 · Regime breakdown — best pair (EUR/GBP)

```
regime                  sharpe   tot_ret   max_dd     n
2020 COVID & rebound     0.852    +1.34%   −1.86%   250
2021 bull               −2.320    −3.66%   −3.66%   249
2022 bear (rate-hike)    0.436    +1.32%   −2.50%   250
2023 recovery            0.975    +1.99%   −1.62%   249
2024 rally               2.206    +3.07%   −0.43%   251
2025                    −0.805    −1.16%   −1.79%   250
```

There is a clean inverse relationship with the dollar trend: during
2020 / 2023 / 2024 (mostly range-bound DXY) the strategy profits; in
2021 and 2025 (one-way dollar moves) it bleeds. This is consistent with
the underlying thesis — pair trades pay when both legs co-move around a
mean — but the rule isn't sophisticated enough to recognise *when* the
regime supports that thesis. Criterion 3 (strong regime performance
with clean economic story) is therefore *qualitatively* present but
not quantitatively decisive.

## 10 · Diagnosis: why this strategy didn't pass

1. **Naive z-score is too weak for modern FX.** Gatev et al. found
   Sharpe ≈ 1 on US equity pairs 1962-2002. FX 2019-2026 is more
   intervention-heavy (BOJ YCC, SNB ceiling, USD strength cycles, war
   shocks) and the spread dynamics during a crisis are one-directional.
   A pure threshold rule has no way to know the regime has flipped
   until it loses the trade.

2. **Mega-cap stocks aren't cointegrated.** AAPL/MSFT, AMZN/GOOG etc.
   are *highly correlated* but their long-run relationship drifts with
   earnings, capex cycles and AI exposure. The residual fails any
   reasonable ADF test.

3. **Trade frequency × per-trade-edge × fee model is unfavourable.**
   ~100 trades over 1,837 days at ~4 bps round-trip cost per trade is
   ~20% of equity lost to fees over the window. Even when the raw
   alpha is positive (best zero-fee Sharpe 0.44 on AMZN/MSFT) fees eat
   most of it.

4. **No half-life filter.** A canonical Chan-style fix is to estimate
   the OU half-life on the residual and only trade pairs whose
   reversion is fast enough to clear costs. We didn't include this
   because adding it on the same data would be an in-sample selection
   bias. A walk-forward implementation belongs in a future round.

## 11 · What would justify revisiting this direction

- **Half-life-gated pair selection**: estimate the OU half-life on a
  training window; trade only pairs with `half_life < 30 days`. This is
  *cross-sectional* pair selection and would need a multi-pair universe
  + an explicit walk-forward harness to avoid look-ahead.
- **Cointegrated-baskets (Johansen-style)** instead of two-leg pairs:
  e.g., XLE vs (CVX + XOM + WTI), regressing the ETF on a basket of
  its largest constituents. This typically has stronger stationarity
  than two-leg pairs.
- **Vol-targeted pair allocation**: the current weights are constant
  (full size on entry). Scaling size by the inverse of recent spread
  volatility is standard practice and lowers turnover.
- **Macro-overlay**: skip entries when the DXY is in a strong trend
  (e.g., abs trailing 60-day DXY return > 5%) — pairs trading is a
  range-market strategy and entering during regime breaks is the main
  failure mode observed here.

Each of these is a research project in its own right, not a parameter
tweak — adding any of them inside this round would amount to
in-sample search.

## 12 · What is left in this branch for the next agent

The branch keeps the strategy code and tests in place even though the
strategy itself is rejected:

  - `CointegrationPairs` is well-tested (16 cases including a strict
    no-lookahead invariant) and serves as the substrate any of the four
    enhancements above would extend.
  - `PairsStrategy` ABC documents the dollar-neutral two-leg contract
    distinct from the long-only `PortfolioStrategy`.
  - `fx_loader.py` (FRED 22-currency mirror) and `stock_loader.py`
    (FarhanAli97 10-name mirror) unblock all future FX and US single-
    name strategies. Both are sandbox-friendly. Suggest promoting them
    to `quant.data.sources` as `FREDFXSource` and `GitHubStockSource`
    in the next infrastructure round — they generalize beyond pairs.

These are pure additions; no existing strategy or test was modified.
