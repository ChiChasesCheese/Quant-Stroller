# VRP-conditioned long/flat timing on S&P 500 + AUD/USD — REJECTED

Branch: `claude/stoic-carson-7lycms` · Date: 2026-06-26 · Selection source:
`research/BACKLOG.md` TODO P0 candidate **C2 · VRP timing** (carried over
from `research/SCOUT_INBOX.md`).

## TL;DR — fails the new strict acceptance bar

The economic mechanism is real, but the long-only daily-rebalance variant
spends ~65% of its time fully invested in equities, which mechanically
correlates it with the existing book and prevents it from clearing either
arm of the acceptance criteria:

| Criterion | Target | Measured | Verdict |
|---|---|---|---|
| (I)(1) basket 5-fold OOS Sharpe | ≥ 1.0 | **+0.459** | fail |
| (I)(1) worst fold Sharpe | ≥ 0 | **−0.062** | fail |
| (I)(1) basket MaxDD | ≤ 30% | −14% (passes) | pass |
| (I)(2) basket OOS Sharpe (70/30) | ≥ 0.5 | **+0.540** | pass |
| (I)(2) corr vs SmaCrossover | < 0.4 | **+0.516** | fail |
| (I)(2) corr vs SPX buy-hold | < 0.4 | **+0.710** | fail |
| (II) 2x cost survives | margin > 0 | +0.511 | pass |
| (II) 2008 GFC positive contribution | ΔSh > 0 | **+0.504** | pass |
| (II) 2000-2002 bear positive contribution | ΔSh > 0 | −0.094 | fail |
| (II) headline = basket, no single-asset cherry-pick | yes | yes | pass |
| (II) no blacklisted anchors | yes | SPX + AUD | pass |

Since neither (I)(1) nor (I)(2) is satisfied in full, the strategy does
not earn a slot under the post-rewrite verification standard. The brief
explicitly says: *"诚实判 fail 比硬凑一个'分散器'PR 更有价值"* — so this
goes to `research/rejected/` rather than being shimmed past the bar.

## What was tried

- **Signal**: VRP_t = (VIX_t / 100)² − trailing-21d annualised realised
  variance of S&P 500 close-to-close returns, smoothed by a 5-day rolling
  mean. Both legs strictly causal (RV uses returns up to bar *t*; IV uses
  same-day VIX close).
- **Strategy**: long-flat hysteresis on the trailing 252-day z-score of
  VRP. Long when *z_{t-1}* > 0; flat when *z_{t-1}* < −0.75; carry the
  prior state in between. One-bar execution lag on top of that.
- **Defaults** were chosen from the literature (Bollerslev-Tauchen-Zhou,
  Bekaert-Hoerova) before looking at any backtest output — not tuned on
  the test set.
- **Validation universe**: S&P 500 1990-01 → 2018-12 (vijinho/sp500 daily
  OHLC, the only reachable equity OHLC mirror in this sandbox; the
  2018-12 cut-off was inherited from the data, not chosen) and AUD/USD
  on the same window (datasets/exchange-rates daily close, inverted from
  AUD-per-USD to USD-per-AUD). Both anchors are traditional markets;
  crypto (ETH/LTC) was only used for robustness, not in the headline.
- **Engines**: a single-asset close-to-close vectorised harness in
  `research/vrp_backtest.py`. Costs 5 bps round-trip US, 2 bps FX, 10
  bps crypto.

## Why it fails — diagnosis

1. **Long share too high.** The signal triggers a flat state only when
   VRP collapses below the −0.75 z-band. Most of the time VRP sits in
   the (−0.75, 0) "hysteresis" band, so the strategy carries its prior
   state — which is overwhelmingly *long*. Full-sample long share is
   65%; OOS long share is 70%. With ~⅔ time invested in SPX, the strat
   correlates 0.71 with SPX buy-and-hold, killing the diversifier
   criterion.

2. **Asymmetric regime help, asymmetric regime hurt.** VRP is most
   informative in *episodic* vol-spike crises (2008 GFC ΔSh +0.50, 2015-16
   China ΔSh +0.73). But it is *not* informative in the long slow-bleed
   bear of 2000-2002 (ΔSh −0.09) — the dot-com bust didn't produce the
   sharp implied-vs-realised gap that VRP keys on. It also gives up
   meaningful upside in calm bull regimes (mid-2000s ΔSh −0.42) because
   the flat-trigger occasionally clips the start of a recovery rally.

3. **5-fold mean is below 0.5 even before correlation matters.** Fold 1
   (1994-99, dot-com run-up) is great at +0.965 basket Sharpe. Fold 4
   (2009-14, post-GFC recovery) is great at +0.979. But folds 2 and 3
   spanning 1999-2009 hit −0.06 and −0.01, dragging the mean to 0.46.
   The strategy is *positively* skewed in fold count (3 good, 2 flat)
   but the magnitudes don't compound to clear 1.0.

4. **Parameter stability is acceptable but the absolute level is the
   binding constraint.** Of 11 perturbations around the literature
   defaults, eight stay within ±20% of the base Sharpe; the worst
   (smoothing=3) drops 26%. That meets the ±30% spec — the problem
   isn't fragility, it's that the height itself is short of the bar.

5. **Crypto cross-validation is positive but irrelevant under the new
   rules.** ETH OOS Sharpe +0.78, LTC +0.23. Per project policy these
   don't bear on the verdict; recorded for completeness only.

## Honest signal value — for the next iteration

This is not "VRP doesn't work" — it is "the *long-only single-asset overlay*
variant of VRP doesn't clear the new bar." Two things would change that
verdict in a future round:

- **Add a short leg.** A long-short version (long SPX when VRP-z is high,
  *short* SPX when VRP-z is low) would mechanically de-correlate from
  buy-and-hold and would harvest the documented negative-VRP→negative-
  return half of the signal. This needs the `long_short_engine`
  infrastructure already flagged in the BACKLOG "Infrastructure TODO"
  section. After that lands, VRP is worth a re-attempt with full
  long-short exposure.
- **Lengthen the rebalance horizon.** The BTZ 2009 result is on a
  *monthly* horizon, not daily. A monthly-rebalance long-short VRP
  variant might both decorrelate (turnover dominates noise) and improve
  Sharpe (the signal compounds over the academic horizon). This is a
  cleaner refit, not a parameter mine.

Neither is implementable without infra changes, so the rational move is
to mark VRP as REJECTED for the current single-asset long-only verification
regime and wait for the long-short engine work flagged in
`research/BACKLOG.md` "基础设施 TODO".

## Artifacts left behind (still valuable as primitives)

- `src/quant/alpha/vrp.py` — `RealizedVariance`, `ImpliedVariance`,
  `VRPFactor`, `vrp_zscore`. All under strict mypy + tests + ruff,
  reusable by any future VRP variant.
- `src/quant/strategy/vrp_timing.py` — `VRPTiming`. The specific
  long/flat hysteresis rule that didn't clear the bar; future
  long-short / monthly-rebalance variants can subclass and replace the
  `signals()` method.
- `tests/test_vrp.py` — 19 tests including the lookahead-reversal
  (truncation invariance) test on both factor and strategy.
- `research/vrp_data_loader.py` — fetchers for S&P 500 daily OHLC, VIX
  daily OHLC, and `datasets/exchange-rates` per-country daily series,
  with a curl fallback for the urllib IncompleteRead bug on the FX CSV.
- `research/vrp_backtest.py` — the full validation harness.
- `research/rejected/vrp_run.txt` — verbatim run output.

## Full result tables

### 70/30 IS/OOS

| Asset | IS Sharpe | IS MaxDD | OOS Sharpe | OOS MaxDD |
|---|---|---|---|---|
| S&P 500 | +0.428 | −49.3% | **+0.592** | **−19.7%** |
| AUD/USD | +0.044 | −36.0% | +0.195 | −17.3% |
| **Basket OOS (headline)** | — | — | **+0.540** | **−14.2%** |

### 5-fold expanding window (basket)

| Fold | Window | SP Sh | SP DD | AUD Sh | AUD DD | **Basket Sh** | Basket DD |
|---|---|---|---|---|---|---|---|
| 1 | 1994-10 → 1999-08 | +1.254 | −16.8% | −0.177 | −31.3% | **+0.965** | −15.1% |
| 2 | 1999-08 → 2004-06 | −0.103 | −49.3% | +0.079 | −16.0% | **−0.062** ← worst | −29.9% |
| 3 | 2004-06 → 2009-04 | −0.057 | −39.1% | +0.043 | −32.3% | **−0.010** | −29.5% |
| 4 | 2009-04 → 2014-02 | +0.884 | −19.7% | +0.664 | −14.3% | **+0.979** | −14.2% |
| 5 | 2014-02 → 2018-12 | +0.637 | −10.2% | −0.117 | −15.4% | **+0.425** | −10.8% |
| | mean / worst | | | | | **+0.459** / **−0.062** | |

### 2× cost stress

Basket OOS Sharpe at 10 bps US + 4 bps FX = **+0.511** (vs +0.540 at 1×).
The marginal still survives a cost doubling.

### Parameter stability (basket OOS Sharpe, ±20%)

| Knob | Value | Sharpe | Δ % |
|---|---|---|---|
| rv_window | 17 | +0.613 | +13.5% |
| rv_window | 21 (default) | +0.540 | 0.0% |
| rv_window | 25 | +0.452 | −16.3% |
| smoothing | 3 | +0.399 | −26.2% |
| smoothing | 7 | +0.519 | −3.8% |
| zscore_window | 200 | +0.408 | −24.4% |
| zscore_window | 300 | +0.481 | −11.0% |
| long_threshold | −0.25 | +0.450 | −16.7% |
| long_threshold | +0.25 | +0.508 | −5.9% |
| flat_threshold | −0.50 | +0.451 | −16.4% |
| flat_threshold | −1.00 | +0.489 | −9.5% |

Within ±30% on every perturbation. **Stability is not the problem;
absolute level is.**

### Regime breakdown (full-sample basket vs equal-weight buy-and-hold)

| Window | VRP Sh | VRP MaxDD | BH Sh | BH MaxDD | ΔSh |
|---|---|---|---|---|---|
| 1990s | +0.753 | −15.1% | +0.779 | −14.5% | −0.026 |
| 2000-2002 bear | −0.777 | −29.5% | −0.683 | −32.1% | −0.094 |
| mid-2000s bull | +0.902 | −10.1% | +1.321 | −10.1% | −0.420 |
| 2008 GFC | −0.015 | −29.4% | −0.519 | −46.3% | **+0.504** |
| 2010-2014 | +0.601 | −14.2% | +0.477 | −15.4% | +0.124 |
| 2015-16 China | +0.715 | −5.7% | −0.019 | −13.4% | **+0.734** |
| 2017-2018 | +0.162 | −10.9% | +0.274 | −13.3% | −0.112 |

The strategy *adds* value in the two episodes the literature highlights
(2008 GFC, 2015-16 China stress) and is approximately neutral elsewhere
— consistent with VRP as an *event-driven* risk-pricing signal rather
than a constant return-engine.

### Correlation matrix (daily net returns, full sample)

|  | VRP_SPX | VRP_basket | BB_rev_SPX | SMAxover_SPX | SPX_BH |
|---|---|---|---|---|---|
| VRP_SPX | 1.000 | 0.854 | 0.395 | 0.598 | 0.791 |
| VRP_basket | 0.854 | 1.000 | 0.342 | 0.516 | 0.710 |
| BB_rev_SPX | 0.395 | 0.342 | 1.000 | 0.269 | 0.383 |
| SMAxover_SPX | 0.598 | 0.516 | 0.269 | 1.000 | 0.629 |
| SPX_BH | 0.791 | 0.710 | 0.383 | 0.629 | 1.000 |

### Multiple-testing self-audit

Only one signal was implemented (z-score-thresholded VRP) and the
defaults were the literature-fixed values *before* looking at any
backtest. The parameter table in §5 was generated *after* the headline
to demonstrate stability, not searched over to pick a winner — note that
the literature default (z-window=252, long=0, flat=−0.75) is **not** the
best perturbation (rv_window=17 would have given +0.613, but it was not
selected). The deflated-Sharpe correction is therefore not material at
this scale.

## What would justify re-opening this direction

1. The `LongShortEngine` work flagged in BACKLOG infra TODO lands. Then
   a long-short VRPTiming variant becomes both: (a) genuinely
   uncorrelated with the procyclical book, and (b) able to harvest the
   negative-VRP half of the signal that this version throws away.
2. A monthly-rebalance horizon variant becomes implementable cleanly
   (the current daily harness can do this with `weight = weight.shift()`
   on a monthly clock, but the academic horizon needs care to avoid
   overlap bias).

Until then, leave in REJECTED.

## References

- Bollerslev, T., Tauchen, G., Zhou, H. (2009). *Expected stock returns
  and variance risk premia.* RFS 22(11), 4463-4492.
- Bekaert, G., Hoerova, M. (2014). *The VIX, the variance premium and
  stock market volatility.* J. Econometrics 183, 181-192.
- Carr, P., Wu, L. (2009). *Variance risk premiums.* RFS 22(3),
  1311-1341.
- Lustig, H., Roussanov, N., Verdelhan, A. (2011). *Common risk factors
  in currency markets.* RFS 24(11), 3731-3777 (on the VRP-FX link).
