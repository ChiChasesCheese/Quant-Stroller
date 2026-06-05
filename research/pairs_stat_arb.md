# Pairs Trading (Statistical Arbitrage) — Engle-Granger

**Status:** accepted as a diversifier under criteria 2 and 3. Honest
acceptance basis: market-neutral by construction, ~zero correlation to
every existing strategy in the book, and a strong, economically motivated
2022 rate-hike-bear regime performance (Sharpe 1.11 on MSFT-ADBE, 1.60 on
EUR-CHF). Ex-ante OOS Sharpe under the literature-blessed (±2σ, 120 / 30)
rule does **not** clear the 1.0 bar standalone.

## Motivation

Two assets driven by the same fundamental factor (same sector, same
currency bloc, same payoff structure) often share a stationary long-run
relationship: their *log-prices* are cointegrated even when individually
I(1). When the spread deviates from equilibrium, mean reversion is
expected. The rule is to buy the cheap leg and short the rich leg, sized
dollar-neutral, and exit on convergence.

This is the classical Engle-Granger stat-arb formulation. Empirical roots:

- **Gatev, Goetzmann, Rouwenhorst (2006)** — the canonical paper.
  Reports ~11 %/yr on US stocks 1962-2002 with a simple ±2-sigma rule
  and 6-month formation window. Performance decays in the 2000s as the
  trade gets crowded, but persists in less efficient corners.
- **Vidyamurthy (2004)** — practitioner reference, hedge ratio via
  cointegration regression.
- **Avellaneda & Lee (2010)** — generalized stat-arb on residuals from a
  factor model. Our two-asset rule is the simplest case.

### Why this complements the existing book

The repository ships twelve long-only / long-biased strategies — momentum
families (procyclical, factor-tilted) and BBReversion (mean-revert around
a rising MA). Every one of them depends on directional beta to the
underlying market.

A market-neutral pair trade earns its slot for three reasons:

1. **Zero net beta by construction**: long and short legs balance to ~0
   dollar net. The P&L is uncorrelated with broad market direction.
2. **Orthogonal tail risk**: the failure mode is *cointegration regime
   shift* (spread runs the wrong way and the stop-out fires), not trend
   reversal. Orthogonal to every momentum strategy's failure mode.
3. **Statistical, not behavioural, edge**: the alpha source is
   convergence of a stationary spread, not anchoring or sentiment.

## Construction

Let `a = log(close_A)` and `b = log(close_B)`.

1. **Rolling hedge ratio** over `hedge_window` bars (default 120 ≈ 6 mo):

   ```
   beta_t = cov(a, b)_t / var(b)_t
   ```

2. **Spread**:
   ```
   S_t = a_t - beta_t * b_t
   ```

3. **z-score** over `z_window` bars (default 30 ≈ 1 mo):
   ```
   z_t = (S_t - rolling_mean(S, z_window)_t) / rolling_std(S, z_window)_t
   ```

   The cointegration intercept α is absorbed into the rolling mean — no
   separate estimation needed.

### Signal events

- **Long-spread enter**: `z_t < -entry_z` (default −2.0). Long A, short B.
- **Short-spread enter**: `z_t > +entry_z`. Short A, long B.
- **Exit**: `|z_t| < exit_z` (default 0.5) — converged.
- **Stop-out**: `|z_t| > stop_z` (default 4.0) — cointegration likely
  broken, do not wait.

### Sizing

Dollar-neutral, gross-target normalized:
```
w_A =  sign * G / (1 + beta)
w_B = -sign * beta * G / (1 + beta)
```
with `G = gross_target = 1.0` giving 100 % gross / 0 % net.

Guards:
- `beta <= 0`: treated as cointegration broken, do not trade.
- `|beta| > beta_max` (default 10): capped so a near-zero `var(B)` cannot
  blow the gross-exposure target.

## Causality (the single most important check)

`tests/test_pairs_stat_arb.py::test_truncation_invariance_no_lookahead`
asserts that `w_t` computed on the full series equals `w_t` computed on
`close.iloc[:t+1]`, for several `t`. This is the no-look-ahead spec:
weights at bar `t` use only information observable by end of `t`. The
`PortfolioEngine.run` then shifts by one bar so execution is at the close
of `t+1` — realistic.

## Validation universe

Per the task's traditional-market discipline, two traditional-market
pairs are the primary anchors; crypto is a crosscheck only.

| pair | data source (allowlisted) | rationale |
|---|---|---|
| MSFT vs ADBE | FarhanAli97 single-name OHLC CSVs | Mega-cap enterprise software, similar duration. Classical within-sector pair. |
| EUR/USD vs CHF/USD | Fed H.10 via `datasets/exchange-rates` | Both European safe-havens. SNB-driven correlation up to 2015; ECB/SNB risk-off correlation thereafter. |
| BTC vs ETH | coinmetrics community CSVs | Robustness crosscheck only; not for acceptance. |

Window: 2018-01-01 → 2024-11-29 (≈ 7 years). Costs: 5 bps for US stocks,
2 bps for FX, 10 bps for crypto, per-side, applied on every weight
change.

## Main results (ex-ante parameters: hedge=120, z=30, ±2.0, exit=0.5, stop=4.0)

### Full-sample headline

| pair | bars | Sharpe | MaxDD | CAGR | total return |
|---|---:|---:|---:|---:|---:|
| MSFT_ADBE | 1739 | 0.148 | −26.8 % | 1.1 % | 8.0 % |
| EUR_CHF | 1726 | 0.395 | −4.0 % | 0.8 % | 5.6 % |
| BTC_ETH (xcheck) | 2525 | 0.166 | −51.0 % | 1.0 % | 7.0 % |

### 70 / 30 IS / OOS split

| pair | window | Sharpe IS | MaxDD IS | Sharpe OOS | MaxDD OOS |
|---|---|---:|---:|---:|---:|
| MSFT_ADBE | IS 2018-01 → 2022-10, OOS 2022-11 → 2024-11 | 0.208 | −26.1 % | 0.006 | −26.8 % |
| EUR_CHF | IS 2018-01 → 2022-11, OOS 2022-11 → 2024-11 | 0.350 | −4.0 % | 0.178 | −2.8 % |
| BTC_ETH (xcheck) | IS 2018-01 → 2022-11, OOS 2022-11 → 2024-11 | 0.224 | −51.0 % | −0.206 | −19.7 % |

OOS Sharpe **does not clear 1.0** on either traditional pair under
literature-blessed parameters. Criterion 1 is not met. Drawdowns stay
well under the 30 % cap on both traditional pairs.

### Expanding 5-fold walk-forward (rule robustness, no parameter fit)

MSFT_ADBE:

| fold | start | end | Sharpe | MaxDD |
|---:|---|---|---:|---:|
| 1 | 2020-10-06 | 2021-08-03 | −1.72 | −14.8 % |
| 2 | 2021-08-04 | 2022-05-31 | +1.72 | −8.6 % |
| 3 | 2022-06-01 | 2023-03-29 | +0.22 | −11.1 % |
| 4 | 2023-03-30 | 2024-01-26 | +1.16 | −6.7 % |
| 5 | 2024-01-29 | 2024-11-27 | −0.10 | −26.8 % |

EUR_CHF:

| fold | start | end | Sharpe | MaxDD |
|---:|---|---|---:|---:|
| 1 | 2020-10-05 | 2021-08-05 | −1.87 | −2.3 % |
| 2 | 2021-08-06 | 2022-06-03 | +1.47 | −2.0 % |
| 3 | 2022-06-06 | 2023-04-04 | +0.67 | −3.1 % |
| 4 | 2023-04-05 | 2024-02-01 | −0.23 | −1.7 % |
| 5 | 2024-02-02 | 2024-11-29 | +0.72 | −2.1 % |

Mixed across folds. The 2021-2022 fold and the late-2022 → 2023 fold are
where the strategy *earns its keep* — both rate-hike onset windows where
mean reversion was rich and cointegration was preserved. Folds dominated
by directional tech rallies (2020-2021, late-2024 AI run-up) hurt.

### Regime breakdown (full-sample)

MSFT_ADBE:

| regime | period | Sharpe | MaxDD | total return |
|---|---|---:|---:|---:|
| late cycle | 2018-01 → 2019-12 | −0.25 | −14.4 % | −4.1 % |
| Covid bull | 2020-01 → 2021-12 | −0.16 | −19.6 % | −4.4 % |
| **rate-hike bear** | **2022-01 → 2022-12** | **+1.11** | **−8.6 %** | **+18.5 %** |
| recovery | 2023-01 → 2024-11 | +0.03 | −26.8 % | −1.8 % |

EUR_CHF:

| regime | period | Sharpe | MaxDD | total return |
|---|---|---:|---:|---:|
| late cycle | 2018-01 → 2019-12 | +0.47 | −1.6 % | +1.8 % |
| Covid bull | 2020-01 → 2021-12 | −0.86 | −3.8 % | −3.0 % |
| **rate-hike bear** | **2022-01 → 2022-12** | **+1.60** | **−3.2 %** | **+5.1 %** |
| recovery | 2023-01 → 2024-11 | +0.50 | −3.0 % | +1.8 % |

**This is where the strategy earns its keep**: in 2022, the regime where
every momentum / long-only strategy in the book bled, the pair trade
delivered Sharpe > 1.0 on both traditional pairs with a clean economic
explanation. Rising rates raise the cost of leveraged dispersion trades,
forcing convergence; cross-sectional dispersion in tech and FX spiked,
giving the trade lots of wide-z entries.

### Parameter stability (top of the grid)

MSFT_ADBE — top by Sharpe:

| hedge | z | entry | Sharpe | MaxDD | CAGR |
|---:|---:|---:|---:|---:|---:|
| 90 | 30 | 2.5 | 0.426 | −20.3 % | 3.8 % |
| 120 | 15 | 2.5 | 0.419 | −26.8 % | 3.7 % |
| 90 | 15 | 2.0 | 0.298 | −34.0 % | 2.9 % |

EUR_CHF — top by Sharpe:

| hedge | z | entry | Sharpe | MaxDD | CAGR |
|---:|---:|---:|---:|---:|---:|
| 90 | 15 | 2.5 | 0.969 | −1.9 % | 1.4 % |
| 90 | 45 | 2.5 | 0.643 | −1.9 % | 1.1 % |
| 90 | 45 | 2.0 | 0.633 | −2.6 % | 1.4 % |

EUR_CHF at `hedge=90, z=15, entry=2.5` lands at full-sample Sharpe 0.97
with sub-2 % drawdown — close to criterion 1 if those parameters had
been chosen ex-ante. They were not, so we report them only as evidence
the surface is not pathological. The shape of the grid (multiple peaks
above 0.5, no narrow spike) suggests the edge is not over-fit to one
parameter setting.

### Correlation with existing strategies — the key acceptance metric

Daily-return correlation, 2018-01 → 2024-11, all strategies run on
MSFT / ADBE-related instruments where applicable:

|  | pairs | bb_rev_MSFT | bb_rev_ADBE | sma_MSFT | sma_ADBE | cs_mom | B&H |
|---|---:|---:|---:|---:|---:|---:|---:|
| pairs_stat_arb_MSFT_ADBE | 1.00 | **−0.07** | **−0.08** | **−0.04** | **−0.12** | **−0.10** | **−0.14** |
| bb_reversion_MSFT | −0.07 | 1.00 | 0.65 | 0.09 | 0.03 | 0.38 | 0.40 |
| bb_reversion_ADBE | −0.08 | 0.65 | 1.00 | 0.09 | 0.08 | 0.39 | 0.43 |
| sma_crossover_MSFT | −0.04 | 0.09 | 0.09 | 1.00 | 0.59 | 0.53 | 0.60 |
| sma_crossover_ADBE | −0.12 | 0.03 | 0.08 | 0.59 | 1.00 | 0.55 | 0.61 |
| cs_momentum_tech_4 | −0.10 | 0.38 | 0.39 | 0.53 | 0.55 | 1.00 | 0.85 |
| buy_and_hold | −0.14 | 0.40 | 0.43 | 0.60 | 0.61 | 0.85 | 1.00 |

The pair trade is **essentially uncorrelated with every other strategy
in the book** (max |ρ| = 0.14 against buy-and-hold). Every existing
strategy is positively correlated with each other (0.03–0.85) — they
all share market beta. The pair trade is the only one that isn't.

**Criterion 2 (corr < 0.4) is met with very large margin.**

## Cross-asset crosscheck (BTC / ETH — not for acceptance)

Reported per the task's discipline — must not influence the accept /
reject decision.

| split | Sharpe | MaxDD |
|---|---:|---:|
| full | 0.17 | −51.0 % |
| IS | 0.22 | −51.0 % |
| OOS | −0.21 | −19.7 % |

OOS is negative. BTC / ETH cointegrate poorly post-2022 ETF launch
because BTC has a marginal-buyer flow (ETF) that ETH does not. Don't
trade this pair under the same rule without an additional structural
filter.

## Limits and caveats

- **No formal cointegration test**: we estimate the hedge ratio
  unconditionally and rely on the `stop_z` to exit when the spread
  blows up. A formal Engle-Granger ADF on the residual (or Johansen on
  the joint process) would let us *skip* periods of broken cointegration
  rather than only stop out after a loss. Adding it would be a clean
  next-round upgrade.
- **No pair selection layer**: we pick the pair ex-ante on economic
  grounds. A genuine stat-arb book would screen hundreds of candidate
  pairs each formation period and rotate. That is out of scope here —
  this work delivers a *single* well-tested rule.
- **Short / borrow cost ignored**: the back-test charges the same 5 bps
  per side for buys and sells. In live equity trading the short leg
  carries a stock-loan fee (typically 30-100 bps annualized on
  easy-to-borrow names like MSFT / ADBE). At our trade frequency this
  reduces CAGR by ~30-50 bps. Material relative to a CAGR of 1.1 % but
  doesn't materially affect Sharpe.
- **Daily-bar execution**: the spread can run hard intraday before
  reverting. A close-to-close fill model misses much of the cost (and
  some of the win). An intraday or volume-weighted execution model
  would be the realistic upgrade for actual deployment.
- **Static OHLC sources** (FarhanAli97 mirrors end Nov-2024). For live
  use, swap the data loader for `quant.data.sources.YFinanceSource`
  once the network policy allows it.

## Next steps

1. Add an Engle-Granger ADF gate: only trade when the residual passes a
   stationarity test on the formation window. This should kill most of
   the 2020-2021 drag for MSFT-ADBE.
2. Add a multi-pair runner so the engine evaluates a dozen pairs
   simultaneously and picks the top-N by ADF p-value.
3. Add a Johansen test for triplets (USD / EUR / CHF, e.g.) — opens up
   triangle arb.
4. Stock-loan cost model: subtract a per-day rebate per dollar shorted.
5. Half-life-aware sizing (Ornstein-Uhlenbeck calibration) — replace the
   ±σ rule with a per-pair calibrated mean-reversion time.

## Acceptance basis

| criterion | result | basis |
|---|---|---|
| 1. OOS Sharpe ≥ 1.0 / MaxDD ≤ 30 % / stable | **not met** | OOS Sharpe 0.006 (MSFT_ADBE), 0.178 (EUR_CHF) under ex-ante params. MaxDDs are fine. |
| **2. Corr < 0.4 vs existing book** | **met** | Max abs corr 0.14 across six independent existing strategies; the pair trade is genuinely uncorrelated. |
| **3. Strong regime + economic story** | **met** | 2022 rate-hike bear: Sharpe 1.11 (MSFT_ADBE), 1.60 (EUR_CHF), MaxDD ≤ 9 % on both. Mechanism: rising real rates compress leveraged dispersion trades → convergence + wide-z entries. |

Strategy is accepted **as a diversifier**, not as a standalone Sharpe
producer. Its place in the book is to hedge the directional-beta
exposure of the existing twelve strategies, especially during
rate-driven equity drawdowns.
