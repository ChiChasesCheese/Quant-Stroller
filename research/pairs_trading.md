# Cointegration pairs trading on FX majors

**Status: accepted as a *market-neutral diversifier / high-volatility-regime
hedge* — not as a standalone-alpha strategy.** Read the limitations section
before relying on this; the standalone Sharpe is weak by design of the
underlying anomaly in this sample. It clears the task's accept bar on
criteria 2 (diversification) and 3 (regime edge), **not** criterion 1 (OOS
Sharpe ≥ 1.0). I am explicit about that throughout.

- Code: `src/quant/strategy/pairs_trading.py` (`PairsTrading`, `build_spread`,
  `rolling_hedge_ratio`)
- Tests: `tests/test_pairs_trading.py` (18 tests)
- Backtest harness: `research/pairs_trading_backtest.py`
- Primary market: **traditional FX** (Fed H.10 daily rates, USD-per-unit),
  2015-01-01 → 2026-05-15 (≈11y). Crypto is appendix-only.

## 1 · Motivation & where it fits

Every one of the 12 strategies already in the repo (SMA crossover, Donchian
trend-following, the momentum family, risk parity, Bollinger reversion) is
**directional and long-biased**. They make money when trends persist and bleed
in chop, and their returns are mutually correlated. A book made only of those
has one big factor exposure.

Pairs trading is the opposite animal: **market-neutral relative value**. It is
simultaneously long one leg and short a hedge-ratio amount of the other, so it
carries almost no exposure to the common factor (here, the US dollar). The
point of adding it is *not* its standalone return — it is that its return
stream is structurally uncorrelated with the existing book and tends to pay off
in the risk-off / high-vol regimes where the directional strategies suffer.

References: Gatev-Goetzmann-Rouwenhorst (2006) for the trading rule and its
decades-long (decaying) edge; Engle-Granger (1987) for cointegration;
Vidyamurthy (2004) for mechanics.

## 2 · Construction

Given two price legs `A`, `B` (USD value of each currency):

1. **Rolling hedge ratio** — causal rolling-OLS slope of `log A` on `log B`
   over `beta_window` bars: `beta_t = Cov_w(logA, logB) / Var_w(logB)`.
2. **Spread** — `spread_t = log A_t − beta_t · log B_t`.
3. **Z-score** — `z_t = (spread_t − mean_w(spread)_t) / std_w(spread)_t`,
   rolling over `z_window` bars.
4. **Trading rule** (symmetric, long *and* short the spread):
   - `z ≤ −entry_z` → long spread (long A, short β·B)
   - `z ≥ +entry_z` → short spread (short A, long β·B)
   - `|z| ≤ exit_z` → flatten (re-converged)
   - `|z| ≥ stop_z` → stop out (broken cointegration)
   - held > `max_hold` bars → time-stop

`stop_z` and `max_hold` are the survival guards: a pair that *de*-cointegrates
(one leg permanently re-rates) otherwise bleeds forever waiting for a reversion
that never comes. Note a rolling **population** z-score caps a single bar's
`|z|` at ≈ √`z_window`, so `stop_z` only bites on abrupt, multi-bar
divergences (e.g. the 2020 oil crash on CAD/NOK) — intended.

**ABC fit.** `Strategy.signals(bars)` treats the spread as a synthetic
instrument (`bars["close"]` = spread); the four-field `Signal` maps onto
long-spread / short-spread legs. The signed position (−1/0/+1) is exposed via
`PairsTrading.position` so the backtester computes realised two-leg P&L
directly — a spread crosses zero and is *not* a valid price for the long-only
VBT engine. All quantities are strictly causal; truncating the input never
changes signals on the retained prefix (asserted in tests).

**P&L & costs.** Per-$1-capital, gross-neutral daily return
`pos_{t−1}·(rlogA_t − β_{t−1}·rlogB_t)/(1+|β_{t−1}|)`. Costs charged per
position change at the per-side rate (FX **2 bps**, crypto 10 bps); a full
round trip pays ~2× that, which is conservative for FX majors. Cost
sensitivity (full-sample Sharpe): at 0/1/2/4 bps AUD/NZD = 0.18/0.15/0.12/0.06,
EUR/GBP = 0.32/0.30/0.28/0.24 — **the weak Sharpe is the signal, not the
cost.**

Fixed prior-based parameters (deliberately **not** tuned — see §4):
`beta_window=120, z_window=60, entry_z=2.0, exit_z=0.5, stop_z=4.0,
max_hold=120`.

## 3 · Pairs & cointegration (full-sample static spread)

| pair    | legs                  | β     | corr(logret) | ADF t | half-life |
|---------|-----------------------|-------|--------------|-------|-----------|
| AUD/NZD | Australia, N. Zealand | 0.798 | 0.833        | −2.74 | 91 d      |
| EUR/GBP | Euro, UK              | 0.349 | 0.621        | −2.59 | 143 d     |
| CAD/NOK | Canada, Norway (oil)  | 0.263 | 0.616        | −3.87 | 64 d      |

ADF 5% criticals: plain ≈ −2.86, Engle-Granger residual-based ≈ −3.34. Only
**CAD/NOK** clears EG cointegration over the full sample; AUD/NZD and EUR/GBP
are highly *correlated* but only weakly *cointegrated* in 2015-2026 — central-
bank divergence (esp. 2022) and Brexit (GBP) loosened the equilibria. This is
the honest root cause of the weak standalone edge.

## 4 · Performance (net of 2 bps/side)

**Full-sample, default (untuned) params:**

| pair    | Sharpe | CAGR | MaxDD  | Calmar | total ret | trades |
|---------|--------|------|--------|--------|-----------|--------|
| AUD/NZD | 0.12   | 0.3% | −8.0%  | 0.04   | 3.4%      | 92     |
| EUR/GBP | 0.28   | 0.8% | −7.0%  | 0.12   | 9.6%      | 69     |
| CAD/NOK | 0.02   | 0.0% | −15.2% | −0.00  | −0.0%     | 75     |

Standalone return is weak. Drawdowns are small (≤ 8%) for the two best-behaved
pairs; CAD/NOK's −15% is the single 2020 oil-crash spread blow-out.

**Walk-forward OOS (70% in-sample tune → 30% OOS), and 5-fold expanding
(untuned default):**

| pair    | IS Sharpe | OOS (tuned) | OOS (default) | expanding folds                 | fold mean |
|---------|-----------|-------------|---------------|---------------------------------|-----------|
| AUD/NZD | 0.52      | −0.02       | −0.56         | [−2.05, 1.74, 0.65, 0.40, −1.23]| −0.10     |
| EUR/GBP | 0.63      | −0.26       | −0.43         | [0.16, 0.54, 0.39, −0.22, −0.67]| 0.04      |
| CAD/NOK | 0.31      | 1.25        | 0.89          | [0.36, −0.86, 1.39, 0.89, 1.05] | 0.57      |

**Tuning does not generalise**: IS-optimal params give *negative* OOS on both
primary pairs. That is exactly why the production config uses fixed economic
priors rather than a tuned set. **Criterion 1 (OOS Sharpe ≥ 1.0, stable) is NOT
met.** I am not going to dress this up.

**Parameter stability (full-sample Sharpe across neighbours):** flat and mostly
small-positive — e.g. EUR/GBP ranges 0.01–0.44 over `entry_z∈{1.5,2,2.5}` ×
`z_window∈{40,60,90}`; AUD/NZD −0.51…0.34. No sharp optimum to overfit, but
also no robust standalone edge.

## 5 · Why it still earns a slot — criteria 2 & 3

**Criterion 2 — diversification (MET).** Correlation of each pairs strategy's
daily returns against existing strategies (`bb_reversion`, `sma_crossover`) run
on the same FX legs:

```
                AUD/NZD  EUR/GBP  CAD/NOK
pairs[AUD/NZD]    1.00    -0.02     0.06
pairs[EUR/GBP]   -0.02     1.00    -0.01
pairs[CAD/NOK]    0.06    -0.01     1.00
max |corr| vs any existing strategy: 0.22
```

**Max |corr| = 0.22 (< 0.4).** The pairs strategies are also nearly orthogonal
to each other — three independent, uncorrelated relative-value streams. This is
structural, not a sample fluke: a dollar-neutral spread simply has little
overlap with directional FX bets.

**Criterion 3 — regime edge (MET).** Default-param Sharpe by regime:

| regime               | AUD/NZD | EUR/GBP | CAD/NOK |
|----------------------|---------|---------|---------|
| 2020-2021 (COVID/bull)| −0.17   | 0.52    | −0.02   |
| **2022 (hikes/bear)** | **1.09**| **0.67**| **1.07**|
| 2023-2025 (recovery) | −0.37   | −0.25   | 1.16    |

All three pairs are positive in **2022** and the two best are ≈ 1.1 with tiny
drawdowns (−1.2%, −2.6%). Economic reading: 2022 was a high-vol, risk-off,
USD-surge year in which *directional* FX trends whipsawed but *relative* value
within tightly linked blocs (AUD↔NZD, CAD↔NOK) held and mean-reverted. A
market-neutral spread harvests precisely that dislocation. This is the regime
the directional book hates — so the diversification has the right *timing*, not
just the right average correlation.

## 6 · Crypto cross-check (appendix — NOT an accept anchor)

BTC/ETH (10 bps/side): β = 0.737, ADF t = −2.15 (not cointegrated),
half-life 301 d, **Sharpe −0.04, MaxDD −74%.** It does not work on crypto
either — useful as a falsification: the FX result is not a hidden long-crypto
beta, and the strategy has no rocketship bias.

## 7 · Limitations (read these)

1. **Weak standalone alpha.** Full-sample Sharpe 0.0–0.3; OOS ≈ 0 on the two
   primary pairs untuned, negative when tuned. Do not run this for return.
2. **Weak cointegration in-sample.** Only CAD/NOK clears an Engle-Granger ADF.
   The majors are correlated but their equilibria drifted (CB divergence,
   Brexit). The edge lives in the *relationship holding through stress*, which
   is regime-dependent.
3. **Data is daily noon close only** (H.10). OHLC are synthesised equal, so
   nothing intraday is captured and the z-score reacts a day late vs a live
   tick feed. Realistic execution would also pay FX swap/carry on the held
   legs, which this model ignores (small for majors, not zero).
4. **No live cointegration gate.** The strategy trades the pair unconditionally;
   it should *stand down* when the relationship is currently broken.

## 8 · Next steps

1. **Rolling-cointegration gate**: only take signals when a trailing ADF /
   half-life test says the spread is currently stationary; flatten otherwise.
   This is the most likely lever to turn the 2022-type edge into an all-regime
   one (and would have sidestepped CAD/NOK's 2020 blow-out).
2. **Broaden the universe**: scan all H.10 cross-pairs, trade a basket of the
   top-N most-cointegrated pairs (the strategy is built to run per-pair). A
   diversified basket should smooth the per-pair fold noise.
3. **Equity / ETF pairs** once an equity-OHLC source is reachable in the
   sandbox (KO/PEP, XLF/JPM, SPY/QQQ) — the original stat-arb home turf.
4. Add `quant.backtest.walkforward` and `evaluation.correlation_matrix`
   utilities (flagged in `research/meta/2026-05-07-bottlenecks.md`); this note
   re-implemented both inline.
