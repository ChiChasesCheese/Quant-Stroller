# FX cross-sectional value (5y spot z-score) — **REJECTED**

Routine date: 2026-06-25.
Branch: `claude/stoic-carson-9fhurs` (environment-assigned; conceptually the
"agent/research-2026-06-25-fx-value" branch per the brief).
Strategy code: `src/quant/strategy/fx_value.py`.
Backtest harness: `research/fx_value_backtest.py`.

## TL;DR

A long-only-impossible long-short cross-sectional **FX value** sleeve was
implemented to fill the BACKLOG **C6 (P1)** slot: long the most undervalued
G9 currencies vs USD, short the most overvalued, by a 5-year rolling
z-score of `-log(LOCAL/USD)`. **Net-of-cost basket performance was flat to
mildly negative across every required acceptance dimension.** Honest fail
under the tightened (I)+(II) standard; rejected.

## Acceptance scoreboard

| Criterion | Required | Observed | Pass? |
|---|---|---|---|
| (I)-1  basket 5-fold OOS Sharpe ≥ 1.0 AND worst fold ≥ 0 | ≥1.0 / ≥0 | mean **-0.08**, worst **-0.64** | ❌ |
| (I)-2  basket OOS Sharpe ≥ 0.5 AND corr<book < 0.4 | ≥0.5 / <0.4 | OOS **-0.13** / corr-to-SPX **0.12** | ❌ (Sharpe fails) |
| (II)   2x-cost robustness  | margin survives 2x | worst-fold drops from -0.64 → -0.65 (already negative) | ❌ |
| (II)   2022+ regime test (if claimed defensive) | positive in 2022+ | **-0.81** Sharpe in 2022-present | ❌ |
| (II)   No black-listed anchor abuse | yes | CHF Sep-2011 → Jan-2015 SNB peg blanked to NaN, no managed/pegged majors in universe | ✅ |
| (II)   Basket headline, no single-currency cherrypick | yes | reported on the 9-currency basket | ✅ |

Both critical paths (I)-1 and (I)-2 fail → strategy is rejected.

## Setup

- **Universe (9 free-floating G10):** Australia, Canada, Euro, Japan, New
  Zealand, Norway, Sweden, Switzerland, United Kingdom.
- **Excluded** (per `BACKLOG.md` discipline): all managed / pegged regimes
  (China, Hong Kong, Singapore, Brazil, Mexico, India, South Korea,
  Taiwan, Thailand, Malaysia, South Africa, Venezuela) and Denmark
  (ERM-II peg to EUR since 1999). CHF blanked over 2011-09-06 → 2015-01-15
  (SNB EUR/CHF 1.20 floor).
- **Sample:** daily `datasets/exchange-rates` H.10 closes, 1971-01-04 →
  2026-06-18 (14,469 bars; 55 years).
- **Signal:** `z_i_t = (p_i_t − mean₁₂₆₀(p_i)) / std₁₂₆₀(p_i)` where
  `p_i = −log(spot_i)`. Long bottom-tercile, short top-tercile, monthly
  rebalance, gross 1.0 (dollar-neutral).
- **Costs:** 2 bps per leg (FX major spread; Mancini-Roli-Sarno 2013).
  2x-cost stress = 4 bps per leg.

## Headline results

```
Baseline (full sample, 2 bps/leg)
  Sharpe = -0.07   CAGR = -0.32%   MaxDD = -31.29%   trades = 354

70/30 train/test
  IS  Sharpe = -0.05  (10,128 bars)
  OOS Sharpe = -0.13  (4,341 bars)

5-fold expanding-window walk-forward (per-fold OOS Sharpe)
  Fold 1 1975-12 → 1986-01   Sharpe = -0.64
  Fold 2 1986-01 → 1996-02   Sharpe = -0.04
  Fold 3 1996-02 → 2006-03   Sharpe = +0.33
  Fold 4 2006-03 → 2016-05   Sharpe = +0.01
  Fold 5 2016-05 → 2026-06   Sharpe = -0.08
  Mean = -0.08, Worst = -0.64

2x cost (4 bps/leg)
  Sharpe = -0.08
  2x-cost worst-fold OOS Sharpe = -0.65
```

## Parameter neighborhood

7-point neighborhood around (lookback=1260, quantile=0.33, rebalance=21).
No grid search — explicit small sweep to confirm the result isn't a knife-
edge local maximum:

| lookback | quantile | rebalance | Sharpe |
|---|---|---|---|
| 1260 | 0.33 | 21 | -0.07 (base) |
| 1000 | 0.33 | 21 | -0.12 |
| 1500 | 0.33 | 21 | -0.08 |
| 1260 | 0.25 | 21 | -0.11 |
| 1260 | 0.40 | 21 | +0.03 |
| 1260 | 0.33 |  5 | -0.06 |
| 1260 | 0.33 | 63 | +0.03 |

The neighborhood spans Sharpe -0.12 to +0.03. The two "best" points
(+0.03) are still effectively flat and don't change the verdict. There is
no nearby parameter setting that rescues the strategy.

## Regime decomposition

| Regime | Sharpe | CAGR | MaxDD | bars |
|---|---|---|---|---|
| 1990s | +0.11 | +0.37% | -12.65% | 2,610 |
| 2000-2007 | **+0.62** | +1.95% | -6.29% | 2,086 |
| 2008-2014 (GFC + ZIRP) | -0.23 | -1.27% | -11.99% | 1,827 |
| 2015-2021 (post-GFC) | +0.32 | +1.08% | -7.78% | 1,827 |
| 2022-present (hiking) | **-0.81** | -2.07% | -9.93% | 1,164 |

The only "good" regime is 2000-2007 (Sharpe +0.62, before the GFC). Every
post-GFC regime is flat or negative, and the hiking cycle is severely
adverse.

## Multiple-testing self-audit

- Universe size tried: **1** (the 9-currency universe was fixed pre-analysis
  from the BACKLOG's free-floating-majors discipline). No data-driven
  expand-then-prune.
- Parameter neighborhood: **7 points** (base + 6 neighbors). The reported
  headline is the *base* setting, not a sweep maximum.
- Cost levels: 2 (1x and 2x).
- Headline metric is the **basket** (full universe equity curve) — no
  single-currency cherry-picking.
- Per-currency contribution (informative, not headline): NZD, AUD, GBP
  net-positive; JPY, CHF net-negative. The asymmetric pain on CHF/JPY
  shows up despite blanking the SNB peg window — those are the two
  currencies where multi-year mean reversion was *crushed* by the persistent
  yen-weakness regime (2013+ Abenomics, 2022+ rate-differential blowout)
  and the swiss-franc safe-haven bid. Both are exactly the regimes value
  factors die in.

## Why the literature works but our implementation didn't

Asness, Moskowitz, Pedersen (2013) and Menkhoff et al. (2017) document a
positive value Sharpe in FX, but their setups differ in ways the public-
data sandbox forces us out of:

1. **They anchor on PPP / REER, not on the spot.** AMP-2013 builds value
   from "5-year change in real exchange rate" — i.e., spot deflated by CPI
   differentials. Pure spot z-score (this work) cannot disentangle a
   currency that's "structurally weak because of trade-balance shifts"
   from one that's "transiently overshot." Without CPI data we cannot
   build the real-exchange-rate anchor.
2. **They combine value with carry as a value+momentum stack.** The pair
   has correlation ≈ -0.4 in their sample, so the *combined* portfolio
   smooths regime-specific drawdowns. Pure spot-value, run alone, has its
   regime drawdowns fully exposed. We don't have rate-differential data
   to build a clean carry sleeve.
3. **The post-2008 period is structurally bad for naked FX value.** ZIRP
   killed the rate channel that ordinarily forces mean reversion, and the
   2022+ Fed-vs-rest hiking cycle drove a USD bull that the value signal
   counter-bet for ~3 years.

## What would justify re-trying

This direction is **REJECTED for the current sandbox** unless a future
agent has:

1. **CPI / inflation data per country** to build a real-exchange-rate
   value anchor (the AMP-2013 spec). Would need an allowlist extension to
   IMF / FRED / OECD CSV mirrors.
2. **Interest rate / forward-spread data** to build the carry sleeve
   alongside, and ship them as a *combined* value+carry product. The
   correlation structure is what makes the pair work; either alone is
   marginal.
3. **A regime-conditioned variant** that pauses the value sleeve when the
   cross-sectional dispersion of rate differentials is in a "blowout"
   regime (e.g., 2022 hiking cycle). But this requires (2) anyway, so it
   collapses to the same data ask.

In all three cases the gating factor is **data, not signal logic**. The
implementation in `src/quant/strategy/fx_value.py` plus the
`fx_long_short_returns` accounting in the same module remain useful
infrastructure (the new `LongShortPortfolioStrategy` ABC, dollar-neutral
weights, causal PnL helper) that the next FX-cross-section attempt can
build on without rewriting plumbing.

## Files produced

- `src/quant/strategy/fx_value.py` — `LongShortPortfolioStrategy` ABC +
  `FXValue` strategy + `fx_long_short_returns` PnL helper. **Kept** (the
  infrastructure is genuine and reusable — the only thing that "failed"
  is the strategy's net edge, not the code).
- `tests/test_fx_value.py` — 15 tests covering constructor, shape,
  dollar-neutral invariant, NaN handling, lookahead truncation, hand-
  worked PnL, etc. All pass.
- `research/data_loader.py` — extended with `fetch_fx_panel` and
  `fetch_sp500` plus a more robust chunked `_http_get` (handles the
  `IncompleteRead` the agent proxy started returning on the ~7MB FX CSV).
  **Kept** (downstream agents will need both helpers).
- `research/fx_value_backtest.py` — the harness that produced the table
  above. **Kept** as a template for the next FX cross-sectional attempt.
- `research/rejected/fx_value.md` — this note.
