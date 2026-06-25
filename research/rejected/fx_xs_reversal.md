# FX cross-sectional short-horizon reversal — REJECTED

**Author**: `agent/research-2026-06-25-fx-xs-reversal`
**Status**: REJECTED — fails accept gate (I) and (II) of the 2026-06 brief.
**Source**: SCOUT_INBOX candidate **C5**; BACKLOG P1.
**Code shipped (for the next routine to reuse)**:
`src/quant/alpha/fx_reversal.py`, `src/quant/strategy/fx_xs_reversal.py`,
`src/quant/strategy/long_short_base.py`, `tests/test_fx_reversal.py`,
`research/fx_xs_reversal_backtest.py`,
`fetch_fx_panel()` + `FX_FREE_FLOATING_MAJORS` + `SNB_PEG_START/END` in
`research/data_loader.py`.

## 1 · Hypothesis

> Across free-floating major currencies vs USD, the largest 5-day movers
> partially revert over the next 5 days. The other side of the trade is
> end-of-day flow that overreacts to news / order-imbalance pressure;
> the strategy collects the liquidity premium that absorbs it.

Mechanism originally proposed by Lo & MacKinlay (1990) for equities and
extended to FX by Asness-Moskowitz-Pedersen and the short-horizon-reversal
literature. The SCOUT_INBOX argued FX majors are *more* credible than
equities for reversal because bid-ask is fractions of a basis point, so a
2 bp double-sided cost shouldn't kill the edge.

## 2 · Construction

- **Universe**: 9 free-floating majors (Australia, Canada, Euro, Japan,
  New Zealand, Norway, Sweden, Switzerland, United Kingdom), close-only,
  Fed H.10 convention (foreign units per 1 USD), 1973-01-02 → 2026-06-18.
- **Blackouts**: Switzerland Sep-2011 → Jan-2015 SNB 1.20 floor blanked
  (`apply_snb_blackout`). Pegged / managed currencies (China, HK, India,
  Brazil, etc.) and ERM-II Denmark excluded by universe definition.
- **Factor** (`FXReversalFactor`):
  `F_{c,t} = log(close_{c,t-L}) − log(close_{c,t})` (long-foreign log return).
- **Strategy** (`FXXSReversal`): at every `holding_period`-th bar, rank
  currencies by F. Long the bottom-quantile (recent losers, expected to
  bounce), short the top-quantile (recent winners, expected to revert).
  Equal-weight legs, gross 100%, net 0.
- **Default params (literature, not tuned)**: `lookback=5`, `holding_period=5`,
  `quantile=0.30`. Default = chosen on prior grounds, not the grid's best cell.
- **Cost model**: 2 bp per unit |Δweight| (FX-realistic per the brief).
- **Causality**: factor and weights both pass the truncation-invariance test
  (`tests/test_fx_reversal.py::test_factor_lookahead_truncation_invariance` and
  `test_strategy_lookahead_truncation_invariance`). All 19 strategy/factor
  tests pass; full repo suite stays green at 93 passed.

## 3 · Headline numbers (basket, OOS)

Full sample (1973-01 → 2026-06, 13 417 bars, default params, net of 2 bp cost):

| Metric        | Value   |
|---------------|---------|
| **Sharpe**    | **−0.38** |
| Sortino       | −0.51   |
| MaxDD         | **−68%**  |
| CAGR          | −1.8%   |
| AvgGross      | 100%    |
| AvgTurnover   | 27.6%/bar |

5-fold expanding-window (test slices, basket-level, net):

| Fold | Window | Sharpe | MaxDD |
|---|---|---|---|
| 1 | 1973-01 → 1983-09 | **−1.35** | −53% |
| 2 | 1983-09 → 1994-05 | −0.51 | −33% |
| 3 | 1994-05 → 2005-01 | −0.00 | −10% |
| 4 | 2005-01 → 2015-09 |  +0.23 | −9% |
| 5 | 2015-09 → 2026-06 | −0.07 | −11% |

Mean fold Sharpe = **−0.34**, worst fold = **−1.35**.

70/30 split: Train −0.54, Test +0.12 (N=4 026). The "test" looking
*slightly* positive is brittle: see the per-regime breakdown below — it
washes out in 2023-25.

## 4 · Why this fails the accept gate

The 2026-06 brief requires **(I)** *one* of {(1) basket OOS Sharpe ≥ 1.0
with worst-fold ≥ 0 and MaxDD ≤ 30%, **or** (2) basket OOS Sharpe ≥ 0.5 net
of cost **and** corr < 0.4 with existing book} **and (II)** all守门 gates.

- (I.1) **decisively fails**: net Sharpe is **negative**, worst fold is
  **−1.35**, MaxDD is **−68%**. Off by more than a sign.
- (I.2) **decisively fails**: Sharpe ≥ 0.5 net of cost is the floor; we
  are at **−0.38**. The corr-vs-existing-book column (Sec. 5) is in fact
  ~0, but the brief explicitly closes that loophole: *"低相关 + Sharpe ≈ 0
  不再接受。市场中性 / 大部分空仓策略机械性低相关，那不是 alpha."*
- (II) cost robustness: at 2× cost (4 bp), Sharpe degrades to **−0.68** —
  the strategy actively *bleeds* faster as cost rises.
- (II) regime: 2022 is essentially flat (−0.02), but 2023-25 is **−0.51**.
  If the strategy claimed defensiveness, this would be a stake through it;
  here it's just additional evidence the signal isn't durable.

The "default cell vs best cell" multiple-testing self-check is the final
nail: with 36 cells in the (lookback, holding_period, quantile) grid, the
best cell gets Sharpe **−0.12** vs the literature-default cell's −0.38.
The +0.26 optimism premium is what we *could* fish out by re-tuning, and
it's still negative.

## 5 · The interesting (but insufficient) finding

The signal isn't pure noise — it's a **crisis sub-alpha** with no durable edge:

| Regime              | Sharpe |
|---------------------|--------|
| 2008 GFC (2007-07 → 2009-06) | **+0.24** |
| COVID 2020-21       | **+0.19** |
| 2022 rate-bear      |  −0.02 |
| 2023-25             | −0.51 |
| 1990s strong USD    | +0.15 |
| 1980s Volcker era   | **−0.75** |

Reversal earns a thin positive Sharpe in **dispersion / liquidity-stress
regimes** (2008, 2020-21) — consistent with the "absorbing overreaction"
mechanism only mattering when the overreaction is large enough — but
across the *whole sample* the strategy is a flat-out loser, dragged down by
the 1980s and the post-COVID era. It is **not** a robust standalone alpha
and not even a robust "crisis hedge" sleeve (would need a regime switch,
which adds a free parameter and an in-sample fit risk the brief
prohibits).

Equally interesting: the **gross-of-cost** Sharpe is also negative
(−0.08). The factor doesn't even have a signal *before* costs at this
horizon — the 5-day cross-sectional move *continues* more often than it
reverses, at least on this 9-currency panel. Flipping the sign would land
the strategy back inside the REJECTED *time-series momentum* family
(BACKLOG, ~16 PRs already explored and rejected on different grounds).

## 6 · Per-currency contribution (audit of "single-ticker pick")

| Currency       | TotalRetContrib | Per-leg Sharpe |
|----------------|-----------------|---------------:|
| Sweden         | +0.229          | +0.275 |
| New Zealand    | +0.128          | +0.121 |
| Euro           | +0.057          | +0.128 |
| Norway         | +0.027          | +0.031 |
| Canada         | −0.038          | −0.070 |
| Australia      | −0.063          | −0.065 |
| United Kingdom | −0.113          | −0.134 |
| Japan          | −0.184          | −0.190 |
| **Switzerland**| **−0.230**      | −0.229 |

Largest single-currency share of |contribution| = **21.5%** (CHF) — no
single-ticker dominates the headline (good — we're not breathing through
NVDA-style cherry-picking), but the basket as a whole is just losing.
CHF being the worst leg even *after* the SNB blackout suggests the
post-2015 break-out era still wasn't kind to reversal in CHF.

## 7 · Correlation vs existing book (overlap window 2018-01 → 2026-06)

| Strategy             | corr  | n  |
|----------------------|-------|----|
| sma_crossover (BTC)  | −0.06 | 2096 |
| bb_reversion (BTC)   | +0.03 | 2096 |
| sma_crossover (ETH)  | −0.05 | 2096 |
| bb_reversion (ETH)   | −0.01 | 2096 |

All under 0.10 in absolute value. This is *real* orthogonality — FX
dollar-neutral has no cross-asset beta to crypto trend — but per the new
acceptance regime this is **not** an entry ticket without a positive
standalone Sharpe.

## 8 · What would be needed to revisit

Concrete reasons the next routine could pick this back up, in order of
plausibility:

1. **Different horizon**. The empirical signal at 5-day is weak
   continuation. The reversal-equivalent for FX might live at the
   intraday level (which we don't have data for) or at the multi-month
   level — but multi-month is value (C6 in SCOUT_INBOX), a different
   strategy not a tweak.
2. **Different universe**. EM FX (where overreaction is larger and
   liquidity is thinner) might show actual reversal; needs daily OHLC
   for EM majors, currently data-gated. The current free-floating-G10
   universe is too efficient for this signal.
3. **Volatility-conditional regime switch**. The crisis-only positive
   periods suggest a switch keyed on global FX vol (CVIX-like) could
   isolate the working slice. This adds a free parameter, an in-sample
   fit risk, and a vol-data dependency. Could be tried but should not be
   sold as the same C5 — it's a *different* strategy (vol-regime overlay
   on FX cross-section).
4. **Long-short engine generalization**. The `LongShortStrategy` ABC
   and the harness in this branch are reusable for any future
   cross-sectional FX strategy (carry, value, BAB-style on FX). That's
   the only durable shippable from this routine.

## 9 · Reproducibility

```
git checkout agent/research-2026-06-25-fx-xs-reversal
uv sync --extra dev --extra backtest --extra app
uv run pytest tests/test_fx_reversal.py -q       # 19 passed
uv run pytest -q                                 # 93 passed (74 baseline + 19)
uv run ruff check src/quant/alpha/fx_reversal.py \
                  src/quant/strategy/fx_xs_reversal.py \
                  src/quant/strategy/long_short_base.py \
                  tests/test_fx_reversal.py \
                  research/data_loader.py
uv run mypy src/quant/alpha/fx_reversal.py \
            src/quant/strategy/fx_xs_reversal.py \
            src/quant/strategy/long_short_base.py
uv run python research/fx_xs_reversal_backtest.py
```

Cached data files committed: `research/data/fx_raw.csv`,
`research/data/btc_raw.csv`, `research/data/eth_raw.csv` (raw CSVs
pre-pulled via curl because urllib gets `IncompleteRead` from the agent
proxy on multi-MB downloads). Future routines can rely on the cache or
re-fetch via the same loader (which now has 4× exponential-backoff
retry).

## 10 · Verdict

Reject. Move C5 from BACKLOG TODO to REJECTED. The infrastructure
(`LongShortStrategy` ABC, FX panel loader, validation harness) stays on
`main` via the next merge-window or is salvageable by the next routine.
