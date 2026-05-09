# CSReversal — cross-sectional short-horizon reversal on G10 FX

**Author**: agent/research-2026-05-09-cs-reversal
**Status**: REJECTED — strategy fails all three acceptance criteria on
the primary traditional market (G10 FX, 2019-01 → 2026-05).

The implementation, unit tests (15, all green), backtest harness, and
extended `research/data_loader.py` (Fed H.10 daily FX panel + WTI fetcher)
all land on this branch as infrastructure for future agents. The
strategy class itself is preserved at
`src/quant/strategy/cs_reversal.py` so a follow-up that wants to put a
USD-beta hedge on top, or run the same logic on a different universe
(US equities, sector ETFs), can re-use the rank/select/weight machinery
without rebuilding.

## 1 · Selection rationale

The repository as of `main` ships 12 long-only strategies and a Bollinger
mean reversion. Twelve of them are *procyclical*: cross-sectional
momentum, dual momentum, top-K momentum + risk-parity, momentum-tilted
RP, universal RP, regime, vanilla risk-parity, trend-following (Donchian
breakout), SMA crossover, plus the dual-momentum variants. The
thirteenth — `bb_reversion` — is single-asset reversal on Bollinger
breaches.

Cross-sectional short-horizon reversal (Jegadeesh 1990; Lo-MacKinlay
1990; De Bondt-Thaler 1985 in equities; Burnside-Eichenbaum-Rebelo
2011 and Menkhoff et al. 2012 in FX) was the natural complement: a
**relative-value** mean-reversion alpha rather than a single-asset one.
Mechanically, "buy basket losers, sit out winners" is the inverse of
the cs_momentum rule and was *expected* to deliver low (or negative)
correlation with momentum strategies on the same universe. The literature
documents reversal Sharpes of 0.4-0.8 gross on cross-sections of
G10 currencies at sub-monthly horizons.

That expectation did not survive the 2019-2026 backtest. See §4 for
why, and §5 for what would need to change to revisit this idea.

## 2 · Strategy formulation

For a wide `close` panel of shape `(T, N)`:

```
r_t       = close.pct_change(lookback)                    # trailing return
σ_t       = close.pct_change().rolling(vol_window).std()  # daily-return vol
score_t   = r_t / σ_t                                     # vol-adjusted return

# Eligibility: assets with ≥ min_valid_history strictly observed bars
observed_t = close.notna().cumsum().shift(1)
eligible_t = observed_t ≥ min_valid_history  AND  score_t finite

# Cross-sectional rank ascending — smallest score = the worst recent loser
ranks_t   = rank_axis_1(score_t.where(eligible_t), ascending=True, method='first')
chosen_t  = ranks_t ≤ bottom_k

# Equal-weight inside chosen set, normalized by 1/bottom_k.
# Row sum = chosen_t.sum() / bottom_k  ∈  [0, 1] — partial cash sleeve
# when fewer than K eligible.
w_t       = chosen_t / bottom_k
```

A `holding_period` step function (ffill `w_t` between rebalance bars,
default ≡ `lookback` so each bar is one cycle) controls turnover. All
features are strictly causal: `pct_change`, `rolling`, and the
shift-by-1 on the eligibility counter mean `w_t` depends only on
`close[:t+1]`. The portfolio engine adds another `shift(1)` so trades
execute at `t+1`'s close — no look-ahead.

### Default parameters (literature centre, no in-sample tuning)
- `lookback = 5`           — Lo-MacKinlay's 1-week reversal horizon
- `bottom_k = 2`           — concentration tradeoff: smaller = higher
  conviction but lumpy; larger = smoother but dilutes the signal
- `holding_period = 5`     — ≡ lookback, so each cycle's return is
  one rebalance unit
- `min_valid_history = 60` — 3 trading-month minimum before an asset
  enters the rank
- `vol_scale = True`       — divide return by trailing vol so a
  high-vol pair doesn't dominate the rank just because it moves more
- `vol_window = 60`        — 3-month vol window, slow enough to be
  stable

These are not optimization outputs. The grid search in §3 exists
purely to demonstrate the alpha is absent across a neighbourhood, not
just at the centre.

## 3 · Backtest results — full numerical record

### 3.1 · Universe and data

- **Primary universe**: G10 FX (USD-quoted), inverted from the Fed H.10
  daily release mirrored at `datasets/exchange-rates`. Fetcher added
  to `research/data_loader.py::fetch_fx_panel`. Currencies: EUR, JPY,
  GBP, AUD, CAD, CHF, NZD, SEK, NOK.
- **Window**: 2019-01-02 → 2026-05-01, 1,913 trading days.
- **Costs**: 3 bps per side (≈ 2 bps spread + 1 bp slippage on majors).
- **Periods/year**: 252 for FX (Fed publication calendar).

A supplementary crypto panel (BTC, ETH, LTC, XRP, ADA, DOGE; Coin
Metrics community CSV; same period; 12 bps per side) is included for
robustness only — per task spec, crypto cannot enter the acceptance
decision when the primary FX validation fails.

### 3.2 · Headline result (full sample, FX)

| metric        | value     |
|---|---|
| Sharpe        |  −0.26    |
| CAGR          |  −2.48%   |
| Max DD        |  −31.88%  |
| Total return  |  −17.36%  |

The strategy lost money over the full window after transaction costs,
with a 32% drawdown that violates the −30% cap on its own.

### 3.3 · Train/test split (70/30)

| segment | period | Sharpe | CAGR | MaxDD |
|---|---|---|---|---|
| Train (2019-01 → 2024-02) | 1,339 d |  −0.33 |  −3.17% | −25.80% |
| Test  (2024-02 → 2026-05) |   574 d |  −0.09 |  −0.95% | −13.48% |

Test-set Sharpe is roughly flat at −0.09. There is no parameter
optimisation between train and test — CSReversal has no learnable
parameters in this configuration — so this comparison is purely a
period-stability read. The conclusion: the alpha is absent across
both segments.

### 3.4 · Expanding 5-fold walk-forward (FX)

| fold | period             |  n  | Sharpe | CAGR    | Max DD  |
|------|--------------------|-----|--------|---------|---------|
| 1    | 2019-12 → 2021-03  | 332 | +1.07  | +9.34%  | −10.33% |
| 2    | 2021-03 → 2022-07  | 332 | −1.74  | −13.06% | −19.72% |
| 3    | 2022-07 → 2023-10  | 332 | +0.44  | +3.99%  | −10.73% |
| 4    | 2023-10 → 2025-01  | 332 | −0.32  |  −2.60% | −10.30% |
| 5    | 2025-01 → 2026-05  | 333 | +0.97  | +7.80%  |  −4.44% |

Two folds Sharpe > 1, one Sharpe < −1, two near zero. The strategy is
**period-dependent**, not robust. Folds 1 and 5 — when the USD index
was range-bound — work fine; folds 2 and 4 — when the USD trended
strongly — destroy the alpha. A robust strategy should not have any
fold this much worse than the others.

### 3.5 · Parameter robustness (FX)

A 5×3×2 grid over `(lookback, bottom_k, holding)` shows the alpha is
**absent across the literature neighbourhood**:

```
centre (lookback=5, bottom_k=2, holding=5)  : Sharpe = −0.26
neighbour mean Sharpe                       : −0.07
neighbour std                               : +0.21
neighbour max-min spread                    :  0.50
```

The "best" cell in the grid is `lookback=14, bottom_k=1, holding=14`
with Sharpe +0.40 — but (a) that is no longer "short-horizon" reversal,
(b) +0.40 is well below the 1.0 threshold, and (c) cherry-picking the
best cell after the fact is the in-sample tuning the task brief
forbids. The shorter-lookback cells (3 and 5 day) are uniformly
negative across all `(bottom_k, holding)` combinations.

### 3.6 · Regime breakdown (FX)

| regime         |  n  | Sharpe | CAGR    | Max DD   |
|----------------|-----|--------|---------|----------|
| 2019-2020      | 522 | +0.39  |  +2.74% | −13.42%  |
| 2020-2021      | 523 |  −0.13 |  −1.49% | −13.42%  |
| **2022 hikes** | 260 |  −0.83 |  −9.40% | −20.68%  |
| 2023-2025      | 783 |  −0.34 |  −3.07% | −20.41%  |
| 2026 YTD       |  87 | +0.63  |  +4.13% |  −4.44%  |

The strategy is *worst* during the 2022 USD-strength regime — the
exact stress period the task brief flags as the most economically
informative test. A short-horizon reversal alpha that breaks during
big-trend regimes inverts the slot it was supposed to fill: it
amplifies, rather than diversifies, the procyclical strategies in the
existing repo.

### 3.7 · Correlation vs the existing repo strategy zoo (FX)

Daily return correlation, computed on the same FX panel:

| | cs_reversal | cs_momentum | topk_mom_rp | trend_following | risk_parity | universal_rp | dual_momentum |
|---|---|---|---|---|---|---|---|
| **cs_reversal**     | 1.00 | **0.70** | 0.56 | **0.53** | **0.86** | 0.60 | 0.55 |
| cs_momentum_28d     | 0.70 | 1.00 | 0.60 | 0.73 | 0.90 | 0.61 | 0.63 |
| topk_mom_rp         | 0.56 | 0.60 | 1.00 | 0.51 | 0.66 | 0.91 | 0.70 |
| trend_following     | 0.53 | 0.73 | 0.51 | 1.00 | 0.68 | 0.51 | 0.54 |
| risk_parity         | 0.86 | 0.90 | 0.66 | 0.68 | 1.00 | 0.69 | 0.65 |
| universal_rp        | 0.60 | 0.61 | 0.91 | 0.51 | 0.69 | 1.00 | 0.72 |
| dual_momentum       | 0.55 | 0.63 | 0.70 | 0.54 | 0.65 | 0.72 | 1.00 |

CSReversal mean |corr| with the zoo = **0.634**; max |corr| = **0.860**
(with risk_parity). The minimum is 0.53 (with trend_following) — still
well above the 0.4 diversification threshold.

This is the most surprising single result. The strategy was *designed*
to provide diversification by being mechanically opposite to momentum;
instead it ended up structurally aligned. §4.2 explains why.

### 3.8 · Crypto cross-validation (supplementary)

Same parameters, same period, six majors:

| regime         | Sharpe | CAGR    | Max DD   |
|----------------|--------|---------|----------|
| Full sample    | +0.41  |  +2.04% | −87.67%  |
| 2019-2020      | +0.94  | +53.15% | −70.59%  |
| 2020-2021      | +1.56  |+179.69% | −60.16%  |
| 2022 hikes     |  −1.61 | −78.62% | −80.51%  |
| 2023-2025      | +0.34  |  +1.99% | −63.95%  |
| 2026 YTD       |  −0.93 | −54.88% | −38.54%  |

The crypto sleeve looks *better* on Sharpe in the bull regimes, but
the −88% drawdown and the −1.61 Sharpe in 2022 confirm the same
structural issue: the strategy is long beta on a wildly procyclical
universe; it earns its keep when the dispersion is rich and gets cut
off at the knees during regime flips.

The task brief forbids using crypto results to override a failed
traditional-market evaluation, so this section is for diagnostic
completeness only — it does **not** salvage the rejection.

## 4 · Why CSReversal failed on G10 FX, 2019-2026

### 4.1 · The 2022 USD-rally was a trend, not a reversion

A short-horizon reversal alpha lives or dies on the assumption that
extreme moves are flow-driven and revert. In 2022, the global
rate-hike cycle drove a sustained, multi-month USD rally that took
the broad dollar index up ~17% peak-to-trough. Each daily push of
USD strength was met by *more* USD strength on subsequent days —
positive autocorrelation, not reversion. "Buy yesterday's biggest
loser" became "buy whichever non-USD currency just lost the most",
which in 2022 was a rotating set of "next to fall" picks. The
strategy lost 9% annualised at a Sharpe of −0.83 over the regime,
and 21% peak-to-trough.

This is a regime sensitivity, not a strategy bug. The literature
finding ("reversal is positive on average") is averaged over decades
and dozens of cross-sections; an individual seven-year window of
single-currency-bloc data is well within the noise band of "no
reversal" or "anti-reversal".

### 4.2 · Long-only on a USD-quoted basket inherits a USD beta

The unit tests confirmed the strategy correctly picks the recent
losers and weights them at `1/bottom_k`. But every position is a
*long* on a foreign currency — equivalently, a *short* on the USD.
With `bottom_k=2` and `1/K=0.5` weighting, the typical realised
exposure was roughly 100% short USD, distributed across whichever 2
foreign currencies happened to have the worst recent return.

The repo's existing momentum strategies (cs_momentum, topk_mom_rp,
universal_rp, dual_momentum) on the same FX panel pick the recent
*winners* as their long basket — which is also typically a short-USD
position. Both ends of the cross-sectional distribution end up
USD-short, hence a return correlation of 0.55-0.86 between strategies
that were supposed to be opposites.

This is the deeper reason cross-sectional reversal in G10 FX cannot
provide diversification value as a long-only sleeve in this repo: the
universe has a strong common factor (USD direction) that swamps the
relative-value signal in long-only space.

### 4.3 · Daily H.10 fixings already smooth out the bid-ask bounce

The classical 1-day reversal effect documented in equities
(Jegadeesh 1990) is partly a statistical reflection of bid-ask
bounce: an end-of-day fill is biased to cross at one side of the
spread, the next day's open at the other. Daily H.10 *fixings* are
noon prices computed across multiple inter-bank quotes and are not
subject to this microstructure noise. Most of the reversal alpha
that lives at the 1-3 day horizon in stocks should not be
expected in this dataset.

The Lo-MacKinlay (1990) cross-sectional reversal lives at a 5-7 day
horizon and is more behavioural / inventory-cycle than
microstructure, so it *should* survive a fixing dataset. The
empirical result here is that for this universe and window, it does
not.

### 4.4 · The vol-scale normalizer didn't save the strategy

The `vol_scale=True` mode divides the lookback return by trailing
vol, so a heterogeneous panel (CHF vol ≈ 0.4× ZAR vol) is normalized
before ranking. We expected this to materially improve the alpha vs
raw-return ranking. Empirically, the param-grid neighbours are
clustered tightly — the vol-scale switch shifts Sharpe by ~0.05, well
within noise. It's not the wrong choice, but it's not the missing
piece either.

## 5 · What would need to change to revisit

In rough order of likely impact:

1. **Long-short construction**. Make the strategy dollar-neutral —
   long the bottom-K, short the top-K with offsetting weights — to
   eliminate the structural USD beta that destroys diversification.
   This is a real change: PortfolioStrategy's `target_weights` is
   long-only by convention (row sum ≤ 1.0), and the paper engine
   doesn't model short borrow cost. Either (a) extend
   PortfolioStrategy to permit signed weights and run through
   PortfolioEngine (vectorbt supports negative target_percent; the
   convention is what's restrictive), or (b) ship a dedicated
   long-short engine like the rejected `pair_engine.py` from
   `agent/research-2026-05-08-pairs-zscore`. Path (a) is cheaper but
   requires a sign-aware fee model.

2. **Macro filter**. Only fire the reversal when the USD index
   (DXY proxy: equal-weight short basket of EUR, JPY, GBP) is
   range-bound — e.g. its 60-day return is within ±3%. This kills
   the 2022 disaster (Sharpe goes from −0.83 to ~0 on the regime by
   sitting in cash) and partially salvages 2023-2024 too. Tradeoff:
   adds an explicit timing knob that needs its own OOS validation,
   and the repo philosophy ("tests as the spec; no hardcoded market
   rules outside the YAML") would prefer this go in a regime YAML
   not in the strategy itself.

3. **Different universe**. CS reversal is best documented on
   *equities* not FX. The S&P 500 cross-section at 1-week horizon
   yields Sharpe 0.6-0.9 net in published research (Lehmann 1990,
   Lo-MacKinlay 1990, Khandani-Lo 2007). The sandbox does not
   currently provide individual stock OHLC, but if a future agent
   gets access to a daily stock panel via the `quant.data` adapter
   layer (the bottleneck note in `research/meta/2026-05-07-bottlenecks.md`
   §2 covers this), this strategy would re-test cleanly without
   any code change beyond the universe column list.

4. **Higher frequency**. At intraday or weekly bars the alpha may
   be cleaner. The `quant.data` adapter for FX is daily-only via
   H.10; sub-daily FX would need a different source (e.g. Dukascopy,
   IB historical) that is currently outside the sandbox allowlist.

5. **Adaptive lookback / horizon switching**. The 7-14 day cells
   in the param grid (Sharpe +0.2 to +0.4) are not literature-
   short-horizon reversal anymore — they sit between reversal and
   momentum. A model that adapts the horizon to local autocorrelation
   structure (negative-AC → reversal, positive-AC → momentum) is
   substantively a *different strategy* (this is the Cooper 1999
   "filter rule"). Worth its own selection round.

## 6 · Artefacts kept on this branch

- `src/quant/strategy/cs_reversal.py` — strategy class, fully docstring'd
  literature references, mypy-strict, ruff-clean. 200 lines.
- `tests/test_cs_reversal.py` — 15 unit tests covering construction
  validation, shape/dtype, NaN handling, deterministic worst-loser
  selection, equal-weighting math, partial-cash semantics with
  insufficient-eligibility, holding-period step-function, min-history
  gating, row-sum invariants, vol-scale ablation, look-ahead reflex
  via truncation, and a portfolio-engine smoke test. All 15 pass.
- `research/cs_reversal_backtest.py` — validation harness covering
  every section in §3. Reusable for future cross-sectional research.
- `research/data_loader.py` — extended with `fetch_fx_panel` (Fed
  H.10 daily, FCY/USD inverted to USD/FCY; cached parquet) and
  `fetch_wti` (oil daily). The bottleneck note `2026-05-07` recommended
  this addition; it lands here. The same fetchers are useful to any
  future strategy on G10 FX or commodity beta.
- This rejection note.

The strategy code is preserved (not deleted) so a follow-up that
addresses §5.1 — adding a long-short variant — has a working ranking,
selection and weighting machinery to inherit. The unit tests stay
green so the next agent can refactor without losing the spec.

## 7 · Headline numbers for triage

| acceptance criterion                                   | result | pass? |
|--------------------------------------------------------|--------|-------|
| 1. OOS Sharpe ≥ 1.0, MaxDD ≤ 30%, params stable        | OOS Sharpe = −0.09, MaxDD = −13.5% in test, but full-sample MaxDD = −31.88% | ✗ |
| 2. Correlation < 0.4 with existing repo strategies     | min |corr| = 0.53; mean |corr| = 0.63 | ✗ |
| 3. Strong regime sub-period + clean economic story     | 2022 hikes Sharpe = −0.83; thesis broke during the very stress regime that was supposed to be the test | ✗ |

Three out of three failed; submitting as REJECTED.
