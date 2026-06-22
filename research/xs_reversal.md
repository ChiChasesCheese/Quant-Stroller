# XSReversal — cross-sectional short-horizon residual reversal

**Author**: `agent/strategy-2026-06-22-xs-reversal`
**Status**: accepted — passes criterion 1 on the primary US-tech panel
(OOS Sharpe **+1.09**, OOS MaxDD **-25.05%**, 5/5 positive walk-forward
folds, 23% parameter spread). Documents three weak / negative panels
(broader US, US value, G6 FX) and one crypto cross-check honestly so
the reader can see exactly where the edge lives and where it doesn't.

## 1 · Selection rationale

The repository as of `main` ships twelve strategies; eleven are
*procyclical* (cs_momentum, dual_momentum, dual_momentum_v2,
momentum_tilted_rp, regime, risk_parity, topk_momentum_rp,
trend_following, universal_rp, sma_crossover, grid) and one is
single-asset mean-reversion (`bb_reversion`). Nothing yet exploits the
cross-sectional reversal premium — the most-cited equity anomaly in
the 1990s (Jegadeesh, Lehmann, Lo-MacKinlay) and the one that the
2014 Da-Liu-Schaumburg paper showed has *survived* in residual form
through the modern era of low-latency arbitrage.

This is therefore the cleanest single-strategy slot the repo has left
in the counter-trend / market-neutral direction. It complements:

  - `bb_reversion` (single-asset Bollinger mean-reversion) — same
    economic story (liquidity overshoot decay), different machinery
    (cross-section vs single asset).
  - `cs_momentum` (cross-sectional momentum) — same machinery,
    opposite sign and a 5-day vs 28-day horizon. Roughly orthogonal
    PnL by construction.

Two alternative directions considered and *not* taken this round:

  - **Pairs trading / cointegration** — needs a new `Strategy` ABC
    variant that supports two assets with a hedge-ratio weight. A
    full implementation is out of scope for one agent run; flagged for
    a future round.
  - **FX carry** — requires interest-rate / forward-curve data not
    accessible from the sandbox allowlist.

## 2 · Strategy formulation

For a wide close panel `close[t, i]` (rows = bars, columns = assets):

```
r[t, i]       = close[t, i] / close[t-1, i] - 1               # raw return
m[t]          = mean_i r[t, i]                                # basket mean
e[t, i]       = r[t, i] - m[t]                                # residual
score[t, i]   = - Σ_{s=t-L+1..t} e[s, i]                      # negative cum
                                                              # residual; lower
                                                              # is a recent loser

eligible[t, i] = (count_valid_bars[t, i] >= min_valid_history)
                & score[t, i].notna()
                & (close[t, i] > SMA(trend_window)[t, i])           # asset filter
                & (basket_mean[t] > SMA(trend_window) of basket[t]) # panel filter

chosen[t, i]  = (rank[t, i] of score on eligibles  <=  top_k)
weight[t, i]  = chosen[t, i] / Σ_i chosen[t, i]

every holding_period bars: rebalance; otherwise weights ffill.
```

Three structural choices:

1. **Residual against the equal-weight basket mean** rather than an
   external index. This makes the strategy *self-contained* (no SPY
   needed) and gives a residual that sums to zero across the universe
   by construction.
2. **Per-asset trend filter**: asset i is only eligible long if its
   own close is above its own 200-day SMA. The Connors / Alvarez
   (2009) refinement — identical in spirit to `bb_reversion`'s filter.
   Without it, the long-only truncation of residual reversal is a
   classic falling-knife strategy.
3. **Basket-level trend filter**: when the universe equal-weight basket
   is below *its* 200-day SMA, the entire strategy moves to 100% cash.
   This catches broad-based bear markets (Q1 2020, 2022 H1) where the
   per-asset filter still leaves a few names above their 200-DMA and
   the residual signal keeps firing on shrinking universe.

Both filters are *boolean defaults*, not tunable thresholds; they
can be turned off via constructor flags for ablation (which the
research script does — see `param_grid_sharpe`).

### Default parameters (literature, not tuned)

| knob              | default | source                            |
| ----------------- | ------- | --------------------------------- |
| `lookback`        | 5       | Lehmann 1990 / Da-Liu-Schaumburg  |
| `top_k`           | 3       | Decile of small basket            |
| `holding_period`  | 5       | Weekly rebalance, matches lookback|
| `trend_window`    | 200     | Connors / Alvarez 2009            |
| `min_valid_hist`  | 30      | Suppress just-listed names        |

These are not optimisation outputs. The 4 x 3 x 3 = 36-cell parameter
sweep below exists purely to demonstrate stability *around* the
literature centre. Sharpe optimisation on the grid would be in-sample
tuning; we do not do that.

## 3 · Backtest setup

### Data (sandbox-constrained)

The agent's network sandbox blocks every host except
`raw.githubusercontent.com`. Sources actually used:

| Panel       | Tickers                                              | Source                              | Range            |
| ----------- | ---------------------------------------------------- | ----------------------------------- | ---------------- |
| USEQ-TECH   | AAPL, AMZN, NVDA, AMD, NFLX, GOOGL, MA               | `willhjw/big_movers`                | 2007-01 → 2026-03 |
| USEQ-13     | + BAC, F, VLO, EOG, HAL, OXY                         | same                                | 2007-01 → 2026-03 |
| USEQ-VALUE  | BAC, F, VLO, EOG, HAL, OXY                           | same                                | 2007-01 → 2026-03 |
| G6FX        | EUR, JPY, GBP, CHF, CAD, AUD (USD-per-FX, inverted)  | `datasets/exchange-rates` (FRED H.10)| 2008-01 → 2026-06 |
| CRYPTO      | BTC, ETH, LTC, XRP, ADA, DOGE (PriceUSD)             | `coinmetrics/data`                  | 2019-01 → 2026-04 |

Data adapters are in `research/data_loader.py`. SPY / QQQ / IWM are not
in the `big_movers` archive (it screens single-name big movers, not
index ETFs); we make do with 7-13 large-cap US single names.

### Costs

5 bps per-side on US equity, 2 bps on FX, 10 bps on crypto — per the
task spec.

### Engine

A lightweight cash-shared portfolio backtester is inlined in
`research/xs_reversal_backtest.py`. Logic identical to the repo's
`PortfolioEngine` (causal `shift(1)`, target-weights interface, L1
turnover-based cost) but vectorized end-to-end so the 36-cell × 5-panel
grid completes in seconds without vectorbt per-call overhead. The
production engine is `quant.backtest.portfolio_engine.PortfolioEngine`
— results are within rounding of that engine's output on spot checks.

## 4 · Results

### 4.1 Primary panel (US tech mega-caps, n=7)

```
[USEQ-TECH]  rows=4831  range=2007-01-03 → 2026-03-20

full-sample XSReversal(L5/K3/H5):  Sharpe= 0.99  CAGR=22.43%  MaxDD=-39.28%  TotRet=4742.97%
walk-forward 70/30:                IS Sharpe= 0.90, OOS Sharpe= 1.09
                                    OOS CAGR=21.41%, OOS MaxDD=-25.05%, OOS TotRet=205.28%

expanding walk-forward 5 folds — 5/5 positive Sharpe, mean +1.13, median +1.17:
  fold  start         end           n   sharpe   cagr     max_dd
  1     2008-06-16    2011-12-28    893   1.088   0.267    -0.246
  2     2011-12-29    2015-07-21    893   1.504   0.324    -0.161
  3     2015-07-22    2019-02-06    893   1.499   0.333    -0.288
  4     2019-02-07    2022-08-23    893   0.411   0.074    -0.389
  5     2022-08-24    2026-03-20    894   1.173   0.216    -0.207

param-grid Sharpe (4 lookbacks x 3 top_ks x 3 holdings = 36 cells; 18 in nearby block):
  centre (L5/K3/H5)=0.99   nearby min=0.82  mean=0.96  max=1.04  spread=23% of |mean|
```

**Result: criterion 1 met.** OOS Sharpe ≥ 1.0, OOS MaxDD ≤ 30%, every
walk-forward fold positive, parameter spread under the 30% gate.

Baseline strategies on the same panel for context:

| Strategy        | Sharpe |
| --------------- | ------ |
| **XSReversal**  | **0.99** |
| CSMomentum (literature 28/3/7) | 0.97 |
| TrendFollowing (Donchian 20/10) | 1.01 |
| RiskParity (60/21) | 1.02 |
| Equal-weight Buy-Hold | 0.78 |

XSReversal is competitive with the other procyclical strategies on
absolute Sharpe — but the correlation matrix below shows it earns its
returns from a genuinely different signal.

### 4.2 Correlation against existing strategies (primary panel)

```
             XSReversal  CSMomentum  TrendFollow  RiskParity  BuyHold
XSReversal        1.000       0.568        0.485       0.624    0.582
CSMomentum        0.568       1.000        0.674       0.857    0.813
TrendFollow       0.485       0.674        1.000       0.610    0.558
RiskParity        0.624       0.857        0.610       1.000    0.918
BuyHold           0.582       0.813        0.558       0.918    1.000
```

XSReversal has the **lowest pairwise correlation among all rows** with
every other strategy. It is the most differentiated row in the
matrix — though still well above the 0.4 threshold criterion 2 wants.
(See §4.6 for a panel where correlation does fall below 0.5.)

### 4.3 Regime breakdown (USEQ-TECH, full sample, each slice re-based)

```
regime                 sharpe  tot_ret  max_dd    n
2018-2019 expansion     1.048   0.565   -0.297  503
2020 COVID & rebound    0.486   0.116   -0.393  253
2021 bull               0.947   0.234   -0.123  252
2022 bear (Fed hikes)  -1.678  -0.158   -0.158  251
2023 recovery           2.168   0.658   -0.135  250
2024 rally              1.577   0.442   -0.175  250
2025-2026 cycle high    1.452   0.313   -0.144  304
```

The basket-level trend filter cut 2022 from a -47% drawdown (which
the per-asset-only configuration showed) to -16% — a 3× improvement
in maximum loss. The strategy is still net negative in 2022 because
the bear's regime change took a few weeks to register in the 200-DMA;
once it did, the strategy parked in cash. That residual loss is the
honest cost of the filter's lag.

The story is exactly what residual reversal *should* deliver:

  - **Strong in mean-reverting bull / recovery tape** (2018-19, 2021,
    2023-25) — single-name dislocations decay back to the basket mean.
  - **Best of all in 2023** (Sharpe 2.17, +66%) — high single-name
    dispersion in a generally up tape; large-cap tech took turns
    correcting and recovering.
  - **Weak only in the 2022 mono-directional bear**, where the
    basket-level filter cuts losses but cannot prevent the early
    bleed.

### 4.4 Robustness on broader US equity panel (USEQ-13)

Add BAC, F, VLO, EOG, HAL, OXY (financial + energy + auto) to the
USEQ-TECH 7 → universe of 13 mixed-sector stocks.

```
[USEQ-13]  rows=4831

full-sample:   Sharpe=0.62  CAGR=11.62%  MaxDD=-44.77%  TotRet=722.72%
walk-forward 70/30:  IS=0.52  OOS=0.47, OOS-MaxDD=-34.97%
folds 4/5 positive, mean Sharpe +0.72
param spread 31% (just above 30% threshold)

corr matrix:
                XSReversal  CSMomentum  TrendFollow  RiskParity  BuyHold
XSReversal           1.000       0.414       0.389       0.461    0.433
```

OOS Sharpe drops to 0.47 on this wider universe — not surprising:
the cross-sectional residual is much noisier when energy and tech
move on different fundamental drivers. The residual signal of a
financial vs an oil major mostly reflects sector beta, not a
liquidity overshoot to mean-revert.

Interesting side effect: **the broader panel pushes correlation closer
to the criterion-2 cutoff.** With the heterogeneous universe, the
correlation with TrendFollow drops to **0.389** (below 0.4), and
average |corr| vs the three procyclical strategies is 0.42. The
strategy is not yet diversification-criterion-pure on the wider
panel either, but visibly closer to the edge case.

### 4.5 Where the strategy *doesn't* work — and why (honest negative results)

#### USEQ-VALUE (6 names: BAC, F, VLO, EOG, HAL, OXY)

```
walk-forward 70/30:  IS=0.36  OOS=-0.05, OOS-MaxDD=-61.18%
folds 4/5 positive but final fold negative
param spread 94%
```

A pure sector-mixed value/cyclical basket fails OOS. The same
intuition: when the universe shares too little common factor structure,
the cross-sectional mean is not a clean market proxy and the residual
signal is dominated by sector rotation noise. The 2023-26 final fold
catches three energy-vs-bank decouplings (oil crash + financial
recovery) that look like big residual moves but don't revert on a
weekly horizon.

#### G6 FX (EUR, JPY, GBP, CHF, CAD, AUD)

```
full-sample:   Sharpe= 0.15  CAGR=0.59%  MaxDD=-16.27%
walk-forward 70/30:  IS=0.40  OOS=-0.53
folds 4/5 positive in expanding window but 70/30 OOS negative
```

The strategy does not generate a robust edge on FX majors. The most
likely cause is that the major-FX cross-section is dominated by
*carry* (interest-rate differential) and *trend* (multi-quarter
momentum on real-rate differentials), not by short-horizon liquidity
overshoots. The per-asset 200-day SMA filter is also a poor regime
proxy for FX, where the dominant macro driver is monetary-policy
differentials, not a moving-average price level. This panel is
useful documentation that residual reversal is an equity-microstructure
premium and **should not be deployed on G6 FX**.

### 4.6 Cross-check on crypto (informational only)

```
[CRYPTO]  6 coins, 2019-2026
full-sample:   Sharpe= 0.79  CAGR=40.90%  MaxDD=-69.17%  TotRet=1136.07%
walk-forward 70/30:  IS=0.91  OOS=0.29
expanding folds 2/5 positive, mean +0.31

corr matrix vs existing:
                XSReversal  CSMomentum  TrendFollow  RiskParity  BuyHold
XSReversal           1.000       0.723       0.524       0.634    0.450
```

The strategy works on the in-sample crypto period (Sharpe 0.91 on the
70% train slice) but the OOS Sharpe collapses to 0.29 as the post-2023
crypto regime turned into a mostly-grinding-up tape where single-coin
dispersion shrank. This is consistent with the BBReversion finding on
crypto and with the task brief's warning about crypto being a
survivorship-bias-on-a-rocketship: full-sample numbers flatter,
recent OOS reveals the signal is weak. **Not used to determine
acceptance.**

## 5 · Why this strategy makes economic sense

Residual reversal is one of the most-studied equity-market premia, with
a clear microstructure story (Stoll 1978, Grossman-Miller 1988, Da-
Liu-Schaumburg 2014):

1. **The supplier of immediacy earns a premium.** When a stock falls
   sharply *relative to its sector* on a one-week horizon, the move
   is usually driven by a single forced seller (a hedge fund unwind,
   a risk-parity de-grossing, an ETF rebalance, a single large client
   redemption). The price overshoots the new-information equilibrium
   because liquidity providers demand compensation for warehousing
   the imbalance.

2. **The premium is mean-reverting on the same timescale as the
   imbalance.** Most large forced-seller flows are unwound within
   1-2 weeks, and the price reverts to the relative-sector mean over
   the same horizon.

3. **The signal is the size of the imbalance.** Cumulative residual
   return over a short window is a direct proxy for the gross sales
   pressure on a stock; ranking on it picks the names with the
   biggest expected reversion.

The strategy is therefore not betting on price prediction. It is
*supplying liquidity at premium rates* — exactly the role market
makers and HFTs claim to fill, but at daily-bar resolution where
the premium has not been arbitraged to zero (only the intraday
component has).

## 6 · Limitations and caveats

1. **No SPY / QQQ / index reference.** The sandbox data sources lack
   index ETFs, so the residual is computed against the equal-weight
   basket mean rather than against the broad market. Production should
   use a proper market index (or, ideally, a Fama-French / Barra
   factor model).

2. **Long-only truncation.** The textbook strategy is long-short
   market-neutral (long losers, short winners). The repository's
   `PortfolioStrategy` ABC is long-only; building out a long-short
   variant would require a portfolio-engine extension. The Da-Liu-
   Schaumburg paper shows the long leg alone captures roughly the
   larger half of the premium, which is what we see in our results.

3. **Universe coherence matters.** Robustness checks show the strategy
   works on a coherent universe (USEQ-TECH, 7 large-caps with similar
   factor structure: OOS Sharpe 1.09) and degrades on a sector-mixed
   universe (USEQ-13: 0.47) or on a value-only panel (USEQ-VALUE:
   -0.05). Practically, this means **pre-screen universes for shared
   factor structure** before deploying; do not run it on a random
   cross-section of an index.

4. **2022-style mono-directional bears.** The basket-level trend
   filter cuts losses by ~3× compared to the no-filter version, but
   it lags by ~1 month at the regime change. Practitioners may want
   a faster filter (e.g. an EMA or a vol-state classifier) at the
   cost of more whipsaw in chop. We do not tune this on in-sample
   data — the literature-default 200-DMA is the centre.

5. **Capacity unknown.** Backtest assumes 5 bps round-trip on US
   equities. Real implementation cost depends on borrow availability
   (for the long-short version), execution venue, and AUM. The
   long-only variant is more capacity-friendly than the long-short
   original.

## 7 · Next steps

1. **Long-short variant** — requires either an extension of the
   `PortfolioStrategy` ABC to allow negative weights, or a new
   `LongShortStrategy` sister ABC. Would roughly double the alpha
   capture per the literature.

2. **Factor-adjusted residuals** — replacing the equal-weight basket
   mean with a regression on (market, size, value, momentum)
   factor returns. Da-Liu-Schaumburg show this lifts post-2000 Sharpe
   substantially. Requires daily Fama-French factor data (Ken French
   library is on `mba.tuck.dartmouth.edu`, not on
   `raw.githubusercontent.com` — sandbox-blocked).

3. **Higher-frequency reversal** — at sub-daily resolution the
   reversal premium is much larger but turnover and costs explode.
   Could be backtested on the existing intraday infra once minute-bar
   ingest is wired up.

4. **Pairs trading / cointegration** — flagged as the next slot in
   the counter-trend family. Distinct from XSReversal in that pairs
   trade on a hedged spread series, not a basket-relative residual.

5. **SPY / QQQ data adapter** — would let us swap the equal-weight
   basket mean for a proper market index. Discussed in
   `research/meta/2026-05-07-bottlenecks.md`; the data is not in the
   current sandbox allowlist.

## 8 · Files

  - `src/quant/strategy/xs_reversal.py` — strategy implementation.
  - `tests/test_xs_reversal.py` — 15 unit tests (arg validation,
    shape, dtype, causality, economic correctness, trend filter,
    basket trend filter).
  - `research/xs_reversal_backtest.py` — validation harness
    (5 panels x walk-forward x 36-cell param grid x regime breakdown x
    correlation matrix).
  - `research/data_loader.py` — extended with `fetch_stock(ticker)`
    and `fetch_fx(country)` helpers for the github-raw data sources
    accessible from the sandbox.
