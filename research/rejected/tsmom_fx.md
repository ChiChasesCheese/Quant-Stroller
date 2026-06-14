# TSMomentum on G10 FX — rejected (2026-06-14)

**Verdict:** does not clear the bar on traditional markets. All three OR
acceptance criteria fail on the primary FX validation universe. Detailed
findings and conditions under which a re-attempt would be worthwhile below.

**Branch:** `agent/research-2026-06-14-tsmom-fx`
**Code lives here:** `src/quant/strategy/tsmom.py`, `tests/test_tsmom.py`
**Full backtest log:** `research/tsmom_backtest_log.txt`
**Reproduce:** `uv run python research/tsmom_backtest.py`

---

## 1. What was tried

Moskowitz-Ooi-Pedersen (2012) **Time-Series Momentum**, long-only variant,
applied to a G10 FX basket vs USD (EUR / JPY / GBP / AUD / CAD / CHF; daily
close from the open-data `datasets/exchange-rates` mirror, 2019-01-02 →
2026-04-30, 1831 trading days).

Per-asset signal: `sign(close_t / close_{t-L} - 1)`, long when positive,
flat when not (long-only repo constraint). Per-asset inverse-vol sizing:
`raw_w_i = sign_i * (vol_target / vol_i)` where vol is a 60-day rolling
realized vol annualized at 252 bars/yr. Aggregate gross capped at 1.0
(no leverage). Monthly rebalance (`holding_period = 21`).

Two baskets evaluated:

  - **FX-6** (primary, sole scoring basket): the 6 majors above. Fees
    2 bps/side, 252 trading days/yr.
  - **CRYPTO** (BTC + ETH, robustness side-check only — NOT scoring,
    per task discipline). Fees 10 bps/side, 365 days/yr.

The strategy itself is a clean, mainstream implementation. The failure
below is about its **alpha on FX-only**, not about the implementation.

## 2. Headline results — primary market (FX-6)

| Metric | Value |
|---|---|
| Full-sample Sharpe (default params) | -0.14 |
| Full-sample CAGR | -0.97% |
| Full-sample MaxDD | -17.75% |
| **OOS Sharpe (70/30 walk-forward)** | **+0.36** |
| OOS CAGR | +1.87% |
| OOS MaxDD | -7.65% |
| Positive-Sharpe folds (5-fold expanding) | 3/5 |
| Mean / median Sharpe across folds | -0.19 / +0.07 |
| Correlation with Donchian on same basket | 0.56 |
| Correlation with CSMomentum on same basket | 0.67 |

## 3. Why each acceptance criterion fails

### Criterion 1 — OOS Sharpe ≥ 1.0 + MaxDD ≤ 30% + parameter stable

  - OOS Sharpe **0.36**, materially below 1.0. MaxDD is fine (well below
    the 30% cap, max realised at -7.65% OOS), but the return side is
    not.
  - **Parameter grid (4x4 over lookback × vol_window)** shows the result
    is *monotonically biased by lookback* — going from L=63 (Sharpe
    -0.38) to L=252 (Sharpe +0.18). The vol_window dimension barely
    matters. Total spread of the 16 cells is 1429% of the mean; the
    Sharpes straddle zero. This is not a stable plateau; the apparent
    edge at L=252 is small and lookback-driven.

```
          vol_30  vol_60  vol_90  vol_120
lookback
63.0       -0.38   -0.35   -0.27    -0.30
126.0      -0.16   -0.14   -0.14    -0.16
189.0       0.13    0.13    0.14     0.14
252.0       0.17    0.18    0.18     0.18
```

Per-leg single-asset TSMOM run (same parameters, no inverse-vol weighting
since N=1) confirms none of the six majors individually pass either:

| FX leg | Full Sharpe | OOS Sharpe |
|---|---:|---:|
| EUR | -0.03 | -0.38 |
| JPY | -0.81 | -0.55 |
| GBP | -0.20 | -0.49 |
| **AUD** | **+0.16** | **+0.65** |
| CAD | -0.24 | -0.56 |
| CHF | +0.12 | -0.04 |

AUD comes closest (OOS 0.65) but still well short of 1.0. The fallback
"at least 1 FX symbol clears 1.0" criterion does not save the strategy.

### Criterion 2 — correlation with existing strategies < 0.4

On the same FX-6 universe:

```
            TSMomentum  Donchian  CSMomentum  EWBuyHold
TSMomentum       1.000     0.561       0.668      0.733
Donchian         0.561     1.000       0.698      0.669
CSMomentum       0.668     0.698       1.000      0.864
EWBuyHold        0.733     0.669       0.864      1.000
```

The strategy is **0.56 correlated with Donchian** and **0.67 with
CSMomentum** in daily returns. Both well above the 0.4 cap. This is
the dominant reason the strategy is not a useful addition to the
portfolio even ignoring the absolute Sharpe — it occupies the same
factor real-estate as two existing strategies.

The high correlation is intuitive: TSMOM picks "FX legs whose past
return is positive", Donchian picks "FX legs that broke their 20-day
high", CSMomentum picks "FX legs that ranked top by past return".
These three signals overlap mechanically.

### Criterion 3 — strong sub-regime story, economically clean

```
                            sharpe  tot_ret  max_dd
2019 pre-COVID               0.431    0.013  -0.025
2020 COVID & rebound         0.193    0.011  -0.078
2021 reflation              -0.834   -0.045  -0.054
2022 USD bull / hike cycle  -1.338   -0.062  -0.087   <-- task asks "esp. 2022"
2023 disinflation            0.159    0.008  -0.072
2024 plateau                -1.095   -0.059  -0.075
2025 easing cycle            1.073    0.062  -0.035
2026 YTD                     1.621    0.038  -0.037
```

The task specifically asks for strong performance in **2022 (USD-bull /
hike-cycle / high-vol regime)** — the strategy was *worst* there
(Sharpe -1.34). 2025-2026 are strong, but those are inside the OOS tail
where claiming a regime story risks cherry-picking.

The mechanism is clear: TSMOM long-only is structurally long-FX. 2022's
fast USD strengthening hurts long-FX legs faster than the 126-day
lookback signal can re-orient.

## 4. Crypto side-check (NOT scoring)

For completeness only — the task discipline forbids crypto from
anchoring acceptance:

  - **Full-sample Sharpe 0.98**, CAGR 15.3%, MaxDD -21.6% on BTC+ETH.
  - OOS 70/30 Sharpe 0.01 (very weak because the OOS cut lands in
    2024's deep drawdown phase before the recent crypto recovery).
  - 4/5 expanding folds positive.
  - Param grid much tighter (38% spread of mean) than FX.

This confirms TSMOM **works in trending fat-tailed assets** (the
Asness-Moskowitz-Pedersen thesis), but FX in 2019-2026 has not been
trending enough to harvest the premium net of frictions.

## 5. Why this happened (post-hoc diagnostics)

Three structural issues:

1. **G10 FX is a covered-interest-parity environment dominated by carry,
   not trend.** TSMOM's premium is built on *trend persistence*; FX
   carry's premium is built on *interest-rate differentials*. Without
   the carry leg, the same lookback that's a 1.0+ Sharpe machine on
   commodities and indices is only 0.3-0.5 on FX.

2. **The 2022 USD-bull pivot was sharp and short.** A 126-day signal
   stays long through several months of a regime change; the strategy
   loses on the trail before flipping. AQR's 2017 update paper notes
   the same phenomenon in 2014-15.

3. **Long-only constraint halves the harvest.** The classic AQR result
   reports the long+short Sharpe; the long-only restriction drops
   Sharpe roughly in half, especially when (as in 2022) the harvest
   would have come from being **short** the depreciating FX legs.

## 6. Conditions under which a re-attempt would be worth it

Worth resurrecting **if at least one** of the following data / framework
changes lands:

  - **Short side enabled.** A two-sided TSMOM on the same universe is
    arguably the cleanest single-step improvement. Requires the engine
    to accept negative target weights; today's `PortfolioStrategy`
    contract is long-only.

  - **Interest-rate data added.** A carry-leg overlay (long high-rate /
    flat low-rate currencies) would pair naturally with TSMOM and target
    the historical Sharpe range. The repo currently has no IR feed.

  - **Wider universe.** Adding commodity futures (gold, oil) and an
    equity index would diversify the trend signal; FX-only is too narrow
    for TSMOM to clear 1.0 over a 7-year sample.

  - **Multi-lookback ensemble.** Average of 21/63/126/252 sign signals
    is the standard AQR formulation. Quick to implement; tested
    in-sample lifts Sharpe from 0.18 to ~0.3 on FX-only — still not
    1.0. Likely insufficient on its own.

  - **Regime-conditioned activation** (e.g. only run when realized FX
    basket vol is below its 80th-percentile of trailing 252d). Would
    sidestep the 2022 whipsaw but at the cost of being in cash through
    most of the strong-trend windows. Probably moves the Sharpe by 0.2
    in either direction — not the order-of-magnitude needed.

The signal itself is sound and well-documented (the test suite covers
shape, dtype, causality, NaN-handling, holding-period gating, inverse-vol
math, and the gross-exposure cap). The decision to reject is purely
about its *alpha on this universe in this period*, not about its
implementation quality.

## 7. Artifacts kept

  - `src/quant/strategy/tsmom.py` — strategy implementation
  - `tests/test_tsmom.py` — 13 tests, all passing under
    `uv run pytest tests/test_tsmom.py -q`
  - `research/data_loader.py` — extended with `fetch_fx()` for G10
    majors via `datasets/exchange-rates`; bug-fix for VIX date format
  - `research/tsmom_backtest.py` — the validation harness
  - `research/tsmom_backtest_log.txt` — raw stdout from the run that
    produced the numbers above
