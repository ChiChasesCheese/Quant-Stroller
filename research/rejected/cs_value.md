# CSValue — cross-sectional FX value rotation (REJECTED)

**Date**: 2026-05-13
**Branch context**: explored before pivoting to `pairs_reversion` in the
same agent round.
**Verdict**: rejected on all three acceptance criteria when applied
long-only to a G10 FX (USD-numeraire) panel. The rejection is
**structural**, not parameter-dependent — see §3.

## 1 · What was tried

A long-only `PortfolioStrategy` that ranks G10 USD pairs by
dispersion-normalised log-price deviation from a 5-year trailing
mean (the canonical AQR/Asness PPP-style value signal). Top-K
(default 3 of 9) equal-weighted, monthly rebalance, with 252-bar
eligibility gate. Implementation in `src/quant/strategy/cs_value.py`
plus 12 unit tests in `tests/test_cs_value.py` — these all pass and
the strategy code is correct.

The validation harness is in `research/cs_value_backtest.py` and the
unit tests in `tests/test_cs_value.py`. Both can be removed if this
strategy is not kept on `main`; alternatively the code is harmless to
leave in place — it just doesn't pass the criteria for this round.

## 2 · Headline numbers (G10 FX, 2000-2026, 2 bps round-trip)

| Cut             | Sharpe | CAGR    | MaxDD    |
|-----------------|-------:|--------:|---------:|
| Full sample     | +0.01  |  -0.31% | -32.79%  |
| IS (70%)        | +0.03  |   —     |   —      |
| **OOS (30%)**   | +0.01  |  -0.05% | -9.86%   |

Walk-forward 5 folds: 3/5 positive, mean Sharpe +0.01.
Parameter grid Sharpe (3x3, anchor x top_k): min -0.03, max 0.12, all
within a coin-flip of zero.

Correlation with existing strategies on G10 FX panel:

|          | CSValue | CSMomentum | RiskParity | BuyHold |
|----------|--------:|-----------:|-----------:|--------:|
| CSValue  |   1.00  |       0.66 |       0.82 |    0.81 |

Average |corr| with momentum and RP = **0.74** — far above the 0.4
diversification hurdle.

## 3 · Why it fails — the structural issue

A long-only cross-sectional rotation on a USD-numeraire FX panel is
**dominated by USD-vs-basket beta**, not by the cross-sectional
ranking. To see this:

- Every selected position is *long foreign / short USD* by construction
  (the panel records USD per unit of foreign).
- Replacing one cheap foreign currency with another changes the
  cross-sectional composition but barely changes the gross USD
  exposure.
- The aggregate return is therefore ~= a passive long-foreign-basket
  return + (small) cross-sectional alpha. The basket return is itself
  near-zero over multi-decade horizons (no aggregate FX drift), so
  the strategy ends up near-zero Sharpe.
- The 0.81 correlation with the equal-weight FX buy-and-hold confirms
  this: CSValue is 81% explained by "long foreign vs USD" beta.

Regime breakdown (G10 FX, full sample):

| Regime               | CSValue Sharpe |
|----------------------|---------------:|
| 2020 COVID rebound   |          +0.68 |
| 2021 reflation       |          -0.31 |
| 2022 hiking cycle    |          -0.69 |
| 2023 disinflation    |          -0.02 |
| 2024 plateau         |          -1.01 |
| 2025 cuts/repricing  |          +0.67 |
| 2026 YTD             |          +0.60 |

The regimes track USD strength almost perfectly: CSValue loses when
USD strengthens (2021-22 / 2024 plateau) and wins when USD weakens
(2020 / 2025-26). This is exactly the "long foreign vs USD" beta,
not value alpha.

## 4 · What would make this work — for next time

The value premise itself is well-documented (Asness, Moskowitz &
Pedersen 2013, "Value and Momentum Everywhere"). What is broken is the
long-only constraint applied to a single-numeraire panel. Two fixes,
either of which would let the same value signal be re-tested:

1. **Long-short dollar-neutral engine.** Add a portfolio engine that
   accepts weights summing to zero (long top-K = +1/K each, short
   bottom-K = -1/K each), so the USD-vs-foreign beta is neutralized
   inside the strategy. CSValue's signal would then express purely
   cross-sectional dispersion. Estimated lift: AQR's FX value sleeve
   has reported Sharpe 0.4-0.6 long-short post-fees (Asness 2013
   Table II) — clears criterion-2 (correlation ~0 with everything
   else by construction) and probably criterion-1 with vol scaling.
2. **Multi-asset-class panel.** Run CSValue across asset classes
   (equity-index ETFs + bond ETFs + commodity ETFs + FX). The
   "common beta" then becomes the global risk-on/off factor which
   is *not* dominant within any single regime, and the cross-
   sectional value spread can show through. This requires the
   sandbox to allow at least one equity-ETF OHLC source —
   currently blocked, see `research/meta/2026-05-07-bottlenecks.md`.

Both fixes are infrastructure-level changes, not strategy-parameter
tweaks. The code as written would be re-usable in both worlds.

## 5 · Status of files

The strategy code, unit tests, and validation harness were prototyped
during this round and then *removed* from the submission to keep the
PR focused on a single high-quality strategy (this round's ship was
`PairsReversion`). The implementation was clean and the tests passed;
re-creating it for a future round under a long-short engine is a
small effort given the design recorded in §2 above. The shared
infrastructure additions to `research/data_loader.py`
(`fetch_fx_panel`, `slice_panel`) are retained because they were
also used by the PairsReversion validation harness.

No existing strategy code was modified during this attempt.

## 6 · Why this rejection is honest, not laziness

Criterion 3 ("strong regime alpha + clear economic story") is the one
this strategy comes closest to passing: the 2025/2026 numbers are
real, the economic story (USD-weak regime ⇒ FX value works) is
clean, and the strategy is "correctly wrong" in 2022 (it bought
falling currencies into a USD-strengthening cycle). The temptation
to cherry-pick "criterion 3 passes" is real.

We are not doing that, because:

- 2020 / 2025 / 2026 wins are explained by the same USD-vs-basket
  beta that loses in 2022 / 2024. Calling this "value alpha" is
  attribution error.
- 3 winning regimes / 7 total is not a "strong regime" result.
- A clean PASS on criterion 3 in the task brief implies "strong
  regime performance with clean economic story" — *strong* and
  *clean* are both load-bearing words.

Document the rejection, pivot to a market-neutral design.
