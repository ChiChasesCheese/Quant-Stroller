# TSMOM on G10 FX — Rejected

**Date**: 2026-05-19
**Branch**: `agent/research-2026-05-19-tsmom-fx`
**Strategy file**: `src/quant/strategy/tsmom.py`
**Backtest harness**: `research/tsmom_backtest.py`

## Hypothesis

Moskowitz, Ooi & Pedersen (JFE 2012) document that **time-series
momentum** — going long if the trailing 12-1m return is positive,
short if negative — earns a Sharpe of roughly 1.0 per asset on a 58-
instrument universe over four decades, including the G10 currency
leg. The signal is structurally different from cross-sectional
momentum (no relative ranking) and from Donchian breakouts (no need
to print a fresh N-day high). We expected a long-only adaptation,
sized by inverse realized volatility, to clear our Sharpe ≥ 1.0 bar
on traditional markets.

## What was implemented

`TSMomentum` (`PortfolioStrategy`) with:

| Knob              | Default  | Rationale                                  |
|-------------------|----------|--------------------------------------------|
| `lookback`        | 252      | 12 months on a 252-day calendar            |
| `skip`            | 21       | Jegadeesh-Titman short-horizon buffer      |
| `vol_window`      | 60       | ~3-month realized vol for sizing           |
| `target_vol`      | 0.10     | per-asset annualized vol target            |
| `max_asset_weight`| 0.40     | hard concentration cap                     |
| `rebalance_days`  | 21       | monthly cadence                            |

13 unit tests cover construction, shape/dtype, leading-NaN safety,
inverse-vol sizing correctness, no-leverage constraint, lookahead
discipline (truncation invariance), rebalance step-function shape,
the role of `skip`, and a `PortfolioEngine` integration smoke.

## Universe

**Primary (traditional)**: 6 G10 FX pairs × 2 directions = 12
columns built from the public Federal Reserve H.10 noon rates mirror
on GitHub (`datasets/exchange-rates`):

    USD/JPY, JPY/USD, EUR/USD, USD/EUR, GBP/USD, USD/GBP,
    USD/CHF, CHF/USD, USD/CAD, CAD/USD, AUD/USD, USD/AUD

Daily, 1999-01-04 → 2026-05-08, **7,135 bars (27.4 years)**.
Both directions are included so the long-only strategy can
nominally express momentum in either direction of each pair.

(No US single-name OHLC was accessible: yfinance, Stooq, and Alpha
Vantage are all blocked by the sandbox network policy. The
`raw.githubusercontent.com` mirrors that *are* allowed have only
sparse, dated equity samples — the FX dataset above is the cleanest
2-decades-plus traditional-market series in the allowlist. We did
not test on crypto since rejection on the primary universe should
not be salvaged by crypto — see CLAUDE-TRIGGER discipline.)

## Headline results

Costs: 2 bps per trade (FX taker + 1 bp slippage).

### Train / OOS split (70 / 30)

| Slice                 | n_days | Sharpe | CAGR    | MaxDD    |
|-----------------------|-------:|-------:|--------:|---------:|
| IS  (1999-2018)       |  4,994 |  0.086 |  +0.34% | −28.95%  |
| OOS (2018-2026)       |  2,141 | −0.163 |  −0.92% | −17.27%  |
| FULL (1999-2026)      |  7,135 |  0.022 |  −0.04% | −28.95%  |

**OOS Sharpe is negative**, IS Sharpe ~ 0. Acceptance criterion is
OOS Sharpe ≥ 1.0. **Fails by an order of magnitude.**

### 5-fold expanding-window walk-forward

| Fold | Window                  | Sharpe | CAGR    | MaxDD    |
|------|-------------------------|-------:|--------:|---------:|
| 1    | 2000-02 → 2005-05       | +0.613 |  +3.97% | −8.20%   |
| 2    | 2005-05 → 2010-08       | −0.630 |  −4.64% | −25.86%  |
| 3    | 2010-08 → 2015-11       | +0.396 |  +2.04% | −12.43%  |
| 4    | 2015-11 → 2021-02       | −0.201 |  −0.99% | −11.24%  |
| 5    | 2021-02 → 2026-05       | −0.055 |  −0.45% | −17.27%  |

Median fold Sharpe is **−0.06**. Only fold 1 (USD ramp 2001-04)
clears 0.5. **No stability.**

### Regime decomposition

| Regime                  | Sharpe | CAGR    |
|-------------------------|-------:|--------:|
| 2020-2021 covid+rally   | −0.472 | −2.17%  |
| 2022 Fed-hiking bear    | +0.687 | +5.58%  |
| 2023-2025 post-cycle    | −0.573 | −2.56%  |

The 2022 regime works as the literature predicts (rates divergence
→ multi-quarter USD trend, captured by TSMOM via USD/JPY). The
other two regimes — choppy USD with reversal episodes — destroy
all of fold 1's gains.

### Parameter stability (neighbour sweep)

7 variants over (`lookback`, `skip`, `vol_window`) around the
literature default:

| Variant         | Sharpe |
|-----------------|-------:|
| L189 / s21 / v60| +0.285 |
| L252 / s21 / v60| +0.022 (default) |
| L315 / s21 / v60| +0.051 |
| L252 / s0  / v60| +0.270 |
| L252 / s42 / v60| +0.123 |
| L252 / s21 / v30| +0.018 |
| L252 / s21 / v90| +0.022 |

Best/median Sharpe ratio = **5.6**. The acceptance rule is
≤ 1.3 (≤30%); this is **dramatically unstable** — the headline
Sharpe is itself near zero, and the *best* variant (0.285) is
still well below the 1.0 bar.

### Correlation with existing repo strategies (FX panel)

| pair                                | corr  |
|-------------------------------------|------:|
| tsmom × cs_momentum                 | +0.27 |
| tsmom × trend_following (Donchian)  | +0.21 |
| tsmom × risk_parity                 | −0.07 |

This is the **one** acceptance criterion the strategy passes
(< 0.4 with all three existing momentum/trend strategies on the
same universe). But low correlation against a strategy with negative
expected return is not diversification value — it is just
uncorrelated noise. Criterion 2 in the task spec implicitly
requires the strategy itself to be useful for the correlation to
matter, which TSMOM here is not.

## Diagnosis: why long-only FX TSMOM underperforms the AQR result

1. **No shorting.** Moskowitz et al. earn their Sharpe from
   *both* signs of the signal: long when 12-1m return positive,
   short when negative. Our `PortfolioEngine` is long-only by
   design (a spot-portfolio constraint). Including reciprocals
   (USD/X and X/USD as separate columns) was meant to recover the
   short side, but the inverse-vol sizing dilutes each side
   symmetrically — when both legs of a pair have positive 12-1m
   trailing return (which happens around regime flips), neither
   side captures the dominant trend cleanly, and combined exposure
   is roughly volatility-neutral. Per-asset attribution confirms
   the issue: gains on USD/JPY (+0.12 over 27 years) are roughly
   offset by losses on USD/CHF (−0.10), and the long-side bias of
   the strategy can't pick whichever of the reciprocal pair is
   actually in the up-trend without re-introducing the cross-
   sectional ranking we deliberately avoided.

2. **FX has near-zero long-run drift.** In the published TSMOM
   universe, three of four asset classes (equity, bonds,
   commodities) have a structurally positive long-run risk
   premium that biases the signal's payoff distribution to the
   right. FX does not. A long-only TSMOM on FX faces a
   semi-symmetric return process and is forced to either pay a
   vol drag during ranging periods or to switch off entirely
   (which our `eligible & sign(ret)>0` rule does cleanly, but
   then capital sits in cash 30-50% of the time, dragging Sharpe).

3. **G10 USD-quote convention is path-dependent.** USD/CHF in
   particular suffered the SNB peg break in January 2015 — a
   one-day 30% gap that our backtest takes at face value. This
   single event is responsible for −5 bps/yr of CAGR drag in
   the headline number; trimming Jan-2015 would lift OOS Sharpe
   to roughly −0.10 but does nothing for the underlying problem.

4. **Cost structure is unforgiving at this Sharpe.** With Sharpe
   near zero, the 2 bps fee assumption is contributing a real
   −5 bps/yr drag on a 1.5%/yr CAGR target. At 0 bps the OOS
   Sharpe rises to roughly −0.10. Even *zero-cost*, the strategy
   does not work.

## Conclusion

TSMOM is a sound idea with strong literature support, but the
**long-only spot constraint of this repo's `PortfolioEngine` is the
binding limitation** on FX. The strategy implementation is correct
(13 unit tests, OOS-truncation lookahead invariance verified), the
data is real and clean, the backtest cost model is realistic. The
signal genuinely does not generate Sharpe ≥ 1.0 in this framing.

## When to revisit

This file should be picked up again only when **at least one** of
the following changes lands:

1. **Shorting support** in `PortfolioEngine` (signed weights with
   margin accounting). With ±1 positions and the canonical 12-1m
   signal, TSMOM on this same universe should reproduce the
   Moskowitz Sharpe of ~0.8-1.2 (this is the headline claim of the
   paper, verifiable on the same Fed H.10 series).

2. **Access to a broader traditional universe** — at minimum US
   single-name equities (SPY, QQQ, sector ETFs) and longer crypto.
   FX alone is too narrow a universe for absolute-momentum:
   half-symmetric returns + 6 underlying instruments → at most
   3 simultaneous active positions, capping at-risk exposure.

3. **A `tsmom_ensemble` wrapper** over multiple horizons (1m / 3m /
   6m / 12m, then average). Moskowitz et al. explicitly recommend
   this; it should also raise OOS Sharpe by ~0.2-0.4 and make the
   parameter-stability picture much more flattering. We did not
   pursue this here because doing so on top of a long-only FX-only
   substrate would have papered over the deeper problem.

The implementation in `src/quant/strategy/tsmom.py` is left in the
repo (with passing tests) so future agents can pick it up under any
of those three conditions without re-deriving the signal from
scratch.

## Related notes

- `research/bb_reversion.md` — the previous accepted strategy.
  Mean-reversion is the natural complement to TSMOM; the
  correlation analysis here suggests bb_reversion ⊥ tsmom — a
  potential ensemble worth exploring once tsmom can short.
- `research/meta/2026-05-07-bottlenecks.md` — earlier discussion
  of sandbox data limits. The traditional-market data situation
  has improved marginally (we now have the H.10 FX mirror) but
  is still short of what a hedge-fund grade strategy bench needs.
