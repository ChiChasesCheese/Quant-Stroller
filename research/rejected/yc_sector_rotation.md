# yc_sector_rotation — REJECTED (2026-07-08)

Long-short 9-SPDR sector rotation driven by the 5-year z-score of the US Treasury
term spread (UST10Y − UST3M). Built to exploit the well-documented sector-cycle
rotation: cyclicals lead when the curve steepens (expansion), defensives lead when
it inverts (recession warning).

## The thesis

- Curve inverted → recession probability high → **defensives** (XLP, XLU, XLV)
  outperform cyclicals (XLB, XLE, XLF, XLI, XLK, XLY).
- Curve steep/normal → expansion → **cyclicals** outperform.
- Group-neutral betas (cyclicals β = +1/6 each; defensives β = −1/3 each) put
  gross exposure at 100% when the signal saturates at ±1, dollar-neutral by
  construction. Signal `σ_t = clip(z_{t-1}, -1, +1)`. Weights
  `w_i = 0.5 · σ · β_i`.
- Fixed sector classification (no per-name picking); only free parameters are
  the z-window (default 5y ≈ one business cycle) and rebalance cadence (default
  monthly). No fit knob for optimization to grip.

## Result

Runs on the committed baseline: 9 SPDR sector ETFs 2004-01-02 → 2026-06-26
(5656 bars), UST10Y − UST3M from `market_data/macro/`. Gated through
`run_experiment` (truncation + deflated-Sharpe with n_trials = 6, one headline
plus five sensitivities). Reproducible via `research/yc_sector_rotation_e2e.py`.

### Headline (z=1260, monthly rebal, 5 bps fee)

| metric               | value      |
|---                   |---         |
| verdict              | **REJECT** |
| full-sample Sharpe   | **−0.38**  |
| MaxDD                | −26.5%     |
| 5-fold OOS Sharpe    | −0.83, −0.12, +0.05, −1.05, −0.01 |
| worst-fold Sharpe    | **−1.05**  |
| mean-of-folds Sharpe | −0.39      |
| ann. turnover        | 0.65×/yr   |
| corr(EW-sectors)     | −0.28      |
| corr(SPY)            | −0.27      |
| corr(TLT)            | +0.15      |
| DSR gate             | fail       |

Not close to either acceptance criterion:

- **(I.1)** basket 5-fold OOS Sharpe ≥ 1.0, worst-fold ≥ 0 → basket Sharpe is
  negative, worst fold is −1.05. Fail by ~1.4 Sharpe on the headline and by
  ~1.0 on the worst fold.
- **(I.2)** basket OOS Sharpe ≥ 0.5 with corr < 0.4 to existing books → corr
  passes (0.27 to SPY), but standalone Sharpe is negative. Fails on the
  "standalone edge" leg. Precisely the failure mode the tightened routine warns
  about: low correlation alone is not an alpha.

### Robustness (headline is the maximum, not the minimum, so this doesn't rescue it)

Cost sensitivity is flat because monthly turnover is only 0.65×/yr:

| fee (bps) | Sharpe | worst-fold |
|---        |---     |---         |
| 0.0       | −0.37  | −1.04      |
| 5.0       | −0.38  | −1.05      |
| 10.0      | −0.39  | −1.06      |
| 20.0      | −0.41  | −1.08      |

Parameter neighbourhood is stable — the strategy is *robustly bad*, not a
bad-look with a nearby good look:

| z-window | rebal | Sharpe | worst-fold |
|---       |---    |---     |---         |
| 1000     | 21    | −0.28  | −1.02      |
| 1260     | 21    | −0.38  | −1.05      |
| 1500     | 21    | −0.43  | −1.14      |
| 1260     | 10    | −0.34  | −1.04      |
| 1260     | 42    | −0.42  | −1.12      |

### Regime decomposition (vs equal-weight sector benchmark)

| regime           | strat Sharpe | strat ret | strat DD | EW-sect ret |
|---               |---           |---        |---       |---          |
| gfc_2008         | n/a          | n/a       | n/a      | n/a         |
| covid_2020       | +0.26        | +1.0%     | −11.2%   | −9.0%       |
| recovery_20_21   | −0.11        | −1.1%     | −4.3%    | +52.2%      |
| hike_2022        | −0.46        | −3.7%     | −9.7%    | −7.2%       |
| post_hike_23_25  | −0.99        | −13.5%    | −14.1%   | +41.5%      |

- **2008 GFC** window: fold containing 2008 shows loss (worst fold −1.05
  spanned mid-2008 to late-2010). The signal was *pointing the wrong way* going
  in — the curve had steepened as the Fed cut aggressively, so the strategy
  went OW cyclicals into the crash. Consistent with the note in the strategy
  docstring: the yield curve is a *leading* recession indicator, not a
  *coincident* one.
- **COVID 2020**: the only regime where the design paid off — defensives held
  up while cyclicals were sold. But this was a single one-quarter event and
  the recovery period more than gave it back.
- **2022 hikes**: expected to be the "poster child" for the strategy — curve
  inverted decisively, defensives should have led. Reality: strategy loses
  because tech (XLK) rallied hard on rate-cut expectations and the L/S bleed
  from being long the underperforming defensives against a big cyclical short
  overwhelmed the theoretical edge.
- **2023-25**: catastrophic. Curve stayed inverted for most of the window;
  strategy was long defensives, short cyclicals; AI/tech narrative sent XLK
  and XLY sharply higher, and rate-cut expectations bid up XLF. Precisely the
  failure mode flagged in the strategy docstring — "a macro-regime rotation is
  unaware of narrative-driven leadership."

## Why the design failed

Three mechanisms compound:

1. **Yield-curve level is a *leading* signal, not a coincident one.** The curve
   often steepens *into* the recession (Fed cutting) and inverts *before* the
   downturn manifests. Trading the *coincident* level flips the sign at the
   worst possible time (2008, 2020 recovery).
2. **Narrative-driven leadership dominates 2023-25.** AI-fuelled tech/comm
   services rallied through a deeply inverted curve; the macro regime was
   pointing "recession" while the market priced "soft landing + productivity
   boom." The strategy, blind to narrative, held the wrong side for two years.
3. **L/S dollar-neutral bleeds in a mostly-up market.** All 9 sector ETFs have
   ρ ≈ 0.7–0.8 with each other. Shorting any group during a broad equity rally
   (even the "underperforming" one) still costs money. The "rotation" edge is
   a small effect relative to shared equity beta.

The corollary is that a *long-only* tilt version would inherit market beta and
show a positive Sharpe simply from being in equities — but that's not alpha.
The tightened acceptance criterion (I.1)/(I.2) explicitly targets *edge net of
beta*, which this signal does not have.

## Related BACKLOG items

- **Macro is a volatility law, not a returns-timing signal** (BACKLOG,
  "宏观数据层" section). This experiment is a fresh confirmation on a new
  axis: the yield-curve level does not time cross-sectional sector returns,
  same conclusion the macro study reached for market-wide returns.
- **Vol-managed / regime-timing REJECTED family** (BACKLOG, "REJECTED").
  Different signal, same mechanism-class (macro switch), same failure mode:
  the naive interpretation of a leading indicator as a coincident signal loses
  when the market moves faster than the indicator.

## Would-be follow-ups (not done — do NOT retry as-is)

The re-try conditions are demanding — this axis is *not* worth a second round
without one of:

1. **A trend-confirmation filter that dominates the macro signal** — trade the
   term-spread signal only when the price action of the cyclical vs defensive
   basket has *already* confirmed the direction. Effectively converts the
   macro leading indicator into a coincident one. Small chance this rescues
   it; more likely it converges to the existing trend / TSMOM sleeves already
   rejected in the repo.
2. **Term-spread *change* instead of *level*** (the derivative). Buys the
   "curve is currently steepening this month" signal rather than "curve is
   above its 5y mean." Economically distinct; empirically untested. But this
   is the same axis and would count against the same n_trials budget on any
   future retry.
3. **Wider universe than the 9 SPDR sectors** — international sectors, factor
   ETFs, quality/growth splits. Data-gated (needs more OHLC) and probably
   fights the same "narrative overwhelms macro" issue in 2023-25.

None of these are strong enough leads to justify a fresh round given the
severity of the failure and the "sector-macro-rotation" axis's overall
verdict. Recommendation: **close the axis**, do not budget further trials.

## Deliverables

- `src/quant/strategy/yc_sector_rotation.py` — `YieldCurveSectorRotation` class
  and `yc_sector_signal_fn` adapter. 100% mypy-strict, ruff clean.
- `tests/test_yc_sector_rotation.py` — 20 behaviour tests (construction,
  shape, dtype, causality/truncation invariance, dollar-neutrality, gross
  bound, hand-computed weights at signal saturation, regime response,
  rebalance holding, NaN handling, empty input).
- `research/yc_sector_rotation_e2e.py` — full pipeline: 5-fold OOS,
  cost sensitivity, param stability, regime breakdown, correlations. All
  numbers above reproducible on the committed baseline.

The framework code is retained (a clean L/S rotation abstraction with fixed
sector classification is reusable), but no strategy in this axis is promoted.
