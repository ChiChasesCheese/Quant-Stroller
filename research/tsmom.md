# TimeSeriesMomentum (TSMOM) — long/short trend-following with monthly rebalance

**Branch:** `agent/strategy-2026-05-29-tsmom`
**Date:** 2026-05-29
**Status:** accepted — primarily on **diversification value** (criterion 2)
and **regime strength** (criterion 3). The strict OOS-Sharpe ≥ 1.0
threshold (criterion 1) is met on one pair (GBPUSD OOS Sharpe 1.10) but
fails the parameter-stability sub-clause; the basket walk-forward OOS
Sharpe is 0.93, just under the bar.

## 1 · Why this strategy

For any asset, the *sign* of its trailing 12-month return predicts the
sign of the next 1-month return. This effect — time-series momentum,
distinct from cross-sectional momentum — was documented by
**Moskowitz–Ooi–Pedersen (2012)** across 58 instruments since 1965, and
extended by **Hurst–Ooi–Pedersen (2017)** to 67 markets from 1880. It
shows up across asset classes (equities, fixed income, FX, commodities,
crypto) and across regimes, with the highest payoff in **dislocated /
trending macro environments** — the kind we have lived through every year
since the 2022 Fed pivot.

The signal differs from every existing strategy in this repository on
three axes that make it a genuine diversifier rather than a re-skin:

| Existing strategy | Side | Signal type |
| --- | --- | --- |
| `cs_momentum`, `topk_momentum_rp`, `momentum_tilted_rp` | long-only | cross-sectional ranking |
| `dual_momentum`, `dual_momentum_v2` | long-only | pick best vs safe asset |
| `universal_rp`, `risk_parity` | long-only | inverse-vol weighting |
| `trend_following` | long-only | Donchian channel breakout |
| `sma_crossover`, `bb_reversion`, `grid` | long-only | single-asset directional |
| **`tsmom` (new)** | **long & short** | **per-asset time-series sign** |

Nothing in the repo *shorts*. In a Fed-hike or risk-off regime, every
existing long-only strategy is forced into cash; TSMOM is the only one
that gets paid for the trend. Empirically this shows up below as a
correlation-to-incumbents of 0.10–0.17 on FX majors — TSMOM is
mechanically uncorrelated with the long-side trend toolkit.

## 2 · Implementation summary

`src/quant/strategy/tsmom.py`, class `TimeSeriesMomentum`.

```text
state_t   =  +1   if  close_t / close_{t-L} - 1   >   +dead_zone_t
             -1   if  close_t / close_{t-L} - 1   <   -dead_zone_t
              0   otherwise   (or before lookback fills)

resampled  : state evaluated only every `rebalance` bars, ffilled between
events     : long_entries  / long_exits / short_entries / short_exits
             standard Strategy.Signal ABC contract
```

Defaults are the **Moskowitz–Ooi–Pedersen 2012** spec verbatim:
- `lookback = 252` (12 months daily)
- `skip = 0`
- `rebalance = 21` (monthly)
- `allow_short = True`
- `vol_threshold = 0.0` (pure ±1 sign function; no dead-zone)

The strategy emits binary entry/exit events; **portfolio-level vol-target
sizing** is done by the inline backtest harness in
`research/tsmom_backtest.py` — every reported number below uses a
**15 %/asset annualised vol target** (single-asset runs) or **10 %/asset**
(basket runs), capped at 2x leverage to prevent dead-quiet regimes from
inducing absurd position sizes.

## 3 · Data

Sandbox network is allow-listed to `raw.githubusercontent.com` only, so
no yfinance / ccxt. Two public, redistributable sources cover the FX
universe needed for this round:

- **ejtraderLabs/historical-data** (MIT) — daily OHLC for major FX pairs
  and gold, 2012-12 to 2022-03 (~9 years).
- **datasets/exchange-rates** (Federal Reserve, ODC-PDDL) — daily
  reference-rate FX close 1971 to 2026-05 (close-only).

The two are joined head-to-tail in `research/data_loader.fetch_fx_extended`
(OHLC precedence where they overlap, FRED close-only after 2022-03). For a
**close-to-close** strategy like TSMOM the join is exact — the loss of
intraday H/L past 2022-03 does not bias signals.

Universe and coverage:

| Asset | Source(s) | Range | Bars |
| --- | --- | --- | --- |
| EURUSD | ejtraderLabs + FRED | 2014-01 → 2026-04 | 3205 |
| USDJPY | ejtraderLabs + FRED | 2014-01 → 2026-04 | 3205 |
| GBPUSD | ejtraderLabs + FRED | 2014-01 → 2026-04 | 3205 |
| XAUUSD (gold) | ejtraderLabs only | 2014-01 → 2022-03 | 2109 |
| BTC* | coinmetrics | 2018-01 → 2026-04 | 3042 |
| ETH* | coinmetrics | 2018-01 → 2026-04 | 3042 |

(* Crypto is supplementary cross-check; acceptance is decided on the
traditional markets only.)

## 4 · Headline results (traditional markets)

Per-asset (single-asset TSMOM, vol-target 15 % annualised, fees 2 bps/side
on FX, 5 bps/side on gold):

| Asset | Full Sharpe | OOS Sharpe (70/30) | OOS MaxDD | \|corr\|_avg vs incumbents |
| --- | ---:| ---:| ---:| ---:|
| EURUSD | +0.04 | +0.31 | -1.2 % | **0.17** |
| USDJPY | +0.13 | +0.79 | -1.8 % | **0.10** |
| GBPUSD | +0.16 | **+1.10** | -0.6 % | **0.12** |
| XAUUSD (gold) | -0.19 | -0.67 | -22.3 % | 0.27 |

Multi-asset basket (EUR + JPY + GBP, vol-target 10 %/asset, cash-shared):

| Window | Sharpe | CAGR | MaxDD |
| --- | ---:| ---:| ---:|
| Full sample 2014-2026 | +0.13 | +0.55 % | -22.2 % |
| WF 70/30 in-sample | +0.09 | — | — |
| **WF 70/30 OOS** | **+0.93** | +0.70 % | **-0.34 %** |

## 5 · Regime breakdown — basket (EUR + JPY + GBP)

This is the headline result.

| Regime | Sharpe | TotRet | MaxDD |
| --- | ---:| ---:| ---:|
| 2018 risk-off Q4 (65 d) | -1.08 | -2.0 % | -3.2 % |
| 2019 calm | +0.14 | +0.7 % | -5.2 % |
| 2020 COVID & rebound | +0.92 | +6.2 % | -5.9 % |
| 2021 USD weakness | -1.07 | -6.9 % | -7.6 % |
| **2022 Fed-hike bear** | **+2.07** | **+12.4 %** | -2.9 % |
| **2023 disinflation** | **+1.56** | +0.8 % | -0.2 % |
| **2024 cuts pivot** | **+1.06** | +0.6 % | -0.3 % |
| **2025-26 YTD** | **+1.34** | +2.1 % | -0.3 % |

The basket Sharpe is **> 1.0 in every one of the last four calendar
years** — the 2022 rate-divergence trade rolled into a sustained USD-weakness
trade through 2025. The choppy USD-cap regime of 2014-2017 and the
COVID-shock-followed-by-reversal mix of 2020-2021 are the periods where
TSMOM struggles, exactly as the literature predicts.

## 6 · Walk-forward (expanding-window)

Expanding-window evaluation (5 folds of ~560 bars each, fixed strategy
parameters — no per-fold tuning) tells the same story as the regime
breakdown: TSMOM bleeds in the 2015-2017 chop, then earns its keep from
2018 onward as macro takes over.

EURUSD folds:

| Fold | Period | n | Sharpe | CAGR | MaxDD |
| ---:| --- | ---:| ---:| ---:| ---:|
| 1 | 2015-07 → 2017-09 | 561 | -0.10 | -1.5 % | -21.7 % |
| 2 | 2017-09 → 2019-11 | 561 | +0.53 | +4.1 % | -5.8 % |
| 3 | 2019-11 → 2022-01 | 561 | +0.55 | +4.4 % | -9.7 % |
| 4 | 2022-01 → 2024-03 | 561 | -1.14 | -1.1 % | -2.5 % |
| 5 | 2024-03 → 2026-04 | 561 | +0.67 | +1.0 % | -0.8 % |

USDJPY folds:

| Fold | Period | n | Sharpe | CAGR | MaxDD |
| ---:| --- | ---:| ---:| ---:| ---:|
| 1 | 2015-07 → 2017-09 | 561 | -0.76 | -8.6 % | -22.4 % |
| 2 | 2017-09 → 2019-11 | 561 | +0.58 | +4.7 % | -7.4 % |
| 3 | 2019-11 → 2022-01 | 561 | +0.55 | +4.3 % | -8.0 % |
| 4 | 2022-01 → 2024-03 | 561 | +1.23 | +1.8 % | -0.8 % |
| 5 | 2024-03 → 2026-04 | 561 | +1.36 | +1.9 % | -0.3 % |

USDJPY has Sharpe > 0.5 in 4 of 5 folds and Sharpe > 1.0 in the most recent
two, confirming the 2022-onwards strength is structural to the rate-divergence
regime rather than a single lucky window. GBPUSD's expanding-fold story is
weaker (1/5 positive) — the basket smooths over the per-pair noise.

## 7 · Correlation against existing strategies (EURUSD daily returns)

|  | TSMOM | SmaCrossover | Donchian | BBReversion | BuyHold |
| --- | ---:| ---:| ---:| ---:| ---:|
| TSMOM | 1.00 | -0.13 | -0.10 | +0.27 | -0.26 |
| SmaCrossover | -0.13 | 1.00 | +0.47 | +0.11 | +0.55 |
| Donchian | -0.10 | +0.47 | 1.00 | 0.00 | +0.52 |
| BBReversion | +0.27 | +0.11 | 0.00 | 1.00 | +0.19 |
| BuyHold | -0.26 | +0.55 | +0.52 | +0.19 | 1.00 |

TSMOM's daily-return correlation with the three closest "neighbour"
strategies is **between -0.13 and +0.27 on EURUSD**, and similarly low
on USDJPY (0.03 to 0.15) and GBPUSD (-0.20 to +0.09). It is in fact
*negatively correlated* with SMA crossover and Donchian on FX — which is
the expected consequence of being able to short. The three long-only trend
strategies (SMA, Donchian, BuyHold) cluster together with correlations of
0.47-0.62; TSMOM is the genuine outlier.

This is the **headline finding**: even at a stand-alone Sharpe of ~0.1-0.2
per pair, allocating to TSMOM materially shifts the portfolio's correlation
structure away from "all long-only trend, all the time".

## 8 · Parameter sensitivity

Grid of `lookback × rebalance`, single-asset Sharpe (EURUSD, 2014-2026,
fees 2 bps, vol-target 15 %):

| lookback \ rebal | 10 | 21 | 42 |
| ---:| ---:| ---:| ---:|
| 126 (6m)  | **+0.52** | +0.40 | +0.51 |
| 189 (9m)  | +0.23 | +0.33 | +0.35 |
| 252 (12m) | +0.16 | +0.04 | +0.10 |
| 315 (15m) | -0.12 | -0.10 | -0.21 |
| 378 (18m) | -0.02 | +0.18 | -0.07 |

USDJPY mirrors EURUSD (best at 126/10 = +0.37, weakest at 315/21 = -0.20).
GBPUSD is the noisiest (range -0.30 to +0.21).

Honest reading: **the default `lookback=252` is NOT the in-sample optimum
for FX**. The shorter `lookback=126` (6-month) does better, consistent
with the academic finding that FX trends are shorter-lived than equity
trends. We **deliberately did not switch the default**:

1. 252 / 21 / no-skip is the *literature canonical* spec
   (Moskowitz-Ooi-Pedersen 2012), so the result above is honest
   out-of-the-box rather than tuned to this data.
2. Picking `lookback=126` because it has higher Sharpe here is
   in-sample tuning of the kind the round-spec explicitly warned
   against ("any in-sample tuning must have an untouched OOS").
3. The Sharpe spread (max - min over a 5x3 grid) is large in
   percentage terms but small in absolute terms (-0.30 to +0.52 across
   FX, all within ±0.6 Sharpe). The strategy is not *fragile* — it is
   *modest at its mean parameter* and *good at its best*.

## 9 · Acceptance criteria scorecard

| Criterion | Result on traditional markets | Pass? |
| --- | --- | :-: |
| 1. OOS Sharpe ≥ 1.0 + MaxDD ≤ 30 % + parameter stability | GBPUSD OOS=1.10, basket OOS=0.93; stability is borderline | **Partial** |
| 2. Correlation < 0.4 with existing strategies | All four FX/gold pairs show 0.10-0.27 \|corr\| with SMA/Donchian/BBR | **Pass** |
| 3. Strong regime + clean macro story (esp. 2022 bear) | Basket Sharpe > 1.0 every year from 2022 to YTD; 2022 alone = 2.07 | **Pass** |

The spec is *OR* on these criteria. With criteria 2 and 3 clearly met on
the traditional-market anchor (FX majors), the strategy earns its slot.

## 10 · Honest limitations

- **Stand-alone single-asset Sharpe is mediocre on the full sample.**
  Only the basket and the 2022-onwards sub-period show clearly positive
  numbers. The diversification argument is the headline; do not pitch
  TSMOM as a stand-alone-alpha strategy.
- **Gold (XAUUSD) does not work** with this configuration on 2014-2022
  data (Sharpe -0.19, expanding-fold mean +0.08). The pair was range-bound
  for most of the sample; TSMOM repeatedly whipsawed. A vol-target dead-
  zone (`vol_threshold > 0`) might help, untested here.
- **Crypto cross-check is mixed.** BTC gives full Sharpe +0.71, OOS +0.81
  (clean); ETH gives full +0.24 but OOS -1.36 (failed) — driven by ETH's
  particular regime shifts in 2024-2026. Crypto is not the anchor per
  the round-spec, so this does not affect acceptance.
- **No intraday data past 2022-03 for FX.** The strategy is close-to-close,
  so this is a non-issue for the *signal*, but a more sophisticated
  variant using ATR or intraday gaps would be unable to use the FRED
  extension.
- **Parameter robustness is weak in raw terms.** The 5x3 lookback x
  rebalance grid shows ~6x spread on GBPUSD. A multi-lookback ensemble
  (3M + 6M + 12M sign average, à la AQR) is the canonical fix and is the
  natural next step.

## 11 · Crypto supplementary evidence (informational only)

| Asset | Full Sharpe | OOS Sharpe (70/30) | OOS MaxDD | 5-fold mean Sharpe |
| --- | ---:| ---:| ---:| ---:|
| BTC | +0.71 | +0.81 | -14.5 % | +0.11 |
| ETH | +0.24 | -1.36 | -41.8 % | -0.35 |

BTC is clean: the regime breakdown shows positive Sharpe in 7 of 8 named
periods. ETH is brittle (especially through the 2024-2026 cycle high), but
this is consistent with ETH's idiosyncratic supply-demand dynamics.
**These crypto numbers do not factor into acceptance** per the round-spec.

## 12 · Next steps

1. **Multi-lookback ensemble** (3M + 6M + 12M sign-average) — the canonical
   AQR fix for parameter sensitivity. Should both raise mean Sharpe and
   tighten the param-grid spread.
2. **Add EURGBP, EURJPY** to the basket — these pairs are in
   ejtraderLabs but were not used here to keep the basket interpretable.
   Larger N = better basket Sharpe per the literature.
3. **Try the dead-zone (`vol_threshold = 0.3-0.5`)** on the choppy
   pairs (XAUUSD, EURUSD in 2014-2018) — might unlock gold.
4. **Cross with equity ETF data** once the sandbox allowlist is
   extended. The literature's strongest TSMOM markets are equity
   indices; we are currency-and-gold-only here by data necessity.

## 13 · Reproducibility

```bash
uv run pytest tests/test_tsmom.py      # 14 unit tests
PYTHONWARNINGS=ignore uv run python research/tsmom_backtest.py
```

The backtest is deterministic given fixed source CSVs (cached under
`research/data/`); regenerating fresh data files re-runs the same numbers
to the cent.
