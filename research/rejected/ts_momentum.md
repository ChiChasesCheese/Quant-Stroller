# TSMomentum — REJECTED on traditional-market acceptance bar (2026-05-30)

**Branch**: `agent/research-2026-05-30-tsmom`
**Status**: REJECTED. Strategy is correctly implemented and behaviourally
sound, but single-asset deployment on traditional markets does not clear
the task's Sharpe ≥ 1.0 / low-correlation / strong-regime bar. The
fundamental issue is a known one: the canonical Moskowitz / AQR TSMOM
hits institutional Sharpe targets only after **portfolio diversification
across ≳ 50 markets**, not on a single S&P 500 or FX line.

References for the underlying signal:
  - Moskowitz, Ooi, Pedersen (2012), "Time Series Momentum", JFE.
  - Hurst, Ooi, Pedersen (2017), "A Century of Evidence on Trend-
    Following Investing", AQR working paper.

## 1 · What was implemented

A multi-horizon TSMOM signal in
`research/rejected/ts_momentum_strategy.py` (+ `test_ts_momentum_strategy.py`).
For each daily close and each lookback L in `lookbacks` (default
`(21, 63, 126, 252)` ≈ 1M / 3M / 6M / 12M), compute

```
vote_L[t] = sign(close[t-1] / close[t-1-L] - 1) > 0
```

then take the sum across L. We enter when `n_yes >= entry_votes`
(default 3 of 4) and exit when `n_yes < exit_votes` (default 2 of 4). The
hysteresis gap `entry_votes - exit_votes = 1` is what stops the system
from churning on the boundary.

All `pct_change` operations are shifted by 1 — strictly causal. The
strategy was unit-tested for:
  - constructor validation (6 bad-arg cases)
  - empty / NaN / sub-window inputs
  - persistent uptrend produces exactly one entry at the predicted bar
  - up→down regime produces exactly one entry and one exit
  - hysteresis dead-band: vote-count in `[exit_votes, entry_votes)` does
    not flip out
  - causality: signals at t are invariant to data after t
  - two-horizon canonical Moskowitz works

10 unit tests pass at `research/rejected/test_ts_momentum_strategy.py`.

## 2 · How it was validated

Markets (traditional first, crypto as cross-check only):

| Market   | Source                               | Coverage           | Fees |
|----------|--------------------------------------|--------------------|------|
| SPX (S&P 500 index, total-return)    | SteelCerberus/us-market-data         | 1990-01-01 → 2025-12-19 | 5 bps |
| EUR/USD  | ejtraderLabs/historical-data         | 2012-12-04 → 2022-03-04 | 2 bps |
| USD/JPY  | ejtraderLabs/historical-data         | 2012-12-04 → 2022-03-04 | 2 bps |
| GBP/USD  | ejtraderLabs/historical-data         | 2012-12-04 → 2022-03-04 | 2 bps |
| BTC/USD  | coinmetrics/data (cross-check ONLY)  | 2018-01-01 → 2025-12-31 | 10 bps |

Two backtest constructions on each market:
  - **Binary** (long-or-flat at 100% notional) — for apples-to-apples
    correlation against on/off strategies already in the repo.
  - **Vol-targeted** (canonical Moskowitz construction: position weight =
    `min(1, 0.15 / rolling 60-day annualised vol)` while in-trade) — the
    construction AQR / Hurst-Stanford actually deploy.

For each market and each construction we ran:
  - Full-sample Sharpe / CAGR / MaxDD
  - 70/30 train-test split, untouched OOS
  - 5-fold expanding-window walk-forward
  - 3 × 3 lookback-family × entry-vote grid (canon, fast, slow × 2,3,4)
    for parameter stability
  - Per-regime breakdown (pre-2020, 2020 COVID, 2021 bull, 2022 hike-cycle
    bear, 2023 recovery, 2024 rally, 2025 cycle high)
  - Daily-return correlation matrix against SmaCrossover, Donchian
    (single-asset adapter of `TrendFollowing`), BBReversion and
    buy-and-hold

Reproducible at:

```
uv run python research/ts_momentum_backtest.py
```

## 3 · Result summary

### Traditional-market acceptance table (vol-targeted construction)

| Market  | OOS Sharpe | OOS MaxDD | folds positive | canon-family spread | \|corr\|_avg |
|---------|-----------:|----------:|---------------:|--------------------:|------------:|
| SPX     | **+0.86**  | -18.3%    | 5/5            | 28% of mean         | 0.56        |
| EUR/USD | +0.22      |  -4.9%    | 2/5            | 344% of mean        | 0.50        |
| USD/JPY | -0.12      |  -9.9%    | 2/5            | 338% of mean        | 0.53        |
| GBP/USD | +0.05      |  -8.7%    | 2/5            | 770% of mean        | 0.48        |

### Crypto cross-check (NOT in acceptance per task brief)

| Market | OOS Sharpe (vt) | OOS MaxDD (vt) | folds positive | canon-family spread |
|--------|---------------:|---------------:|---------------:|--------------------:|
| BTC    | +0.34          | -16.1%         | 4/5            | 36% of mean         |

(Binary BTC full-sample Sharpe = +1.00, vol-target = +0.99. The
*construction* works on the asset where the signal has the most edge —
exactly what literature predicts.)

### SPX regime breakdown (binary, full-sample equity curve)

| Regime               | Sharpe | TotRet | MaxDD  |  n  |
|----------------------|-------:|-------:|-------:|----:|
| pre-2020 (build-up)  | +0.76  | +1154% | -21.3% | 7559 |
| 2020 COVID & rebound | +0.59  |  +10.4% | -18.9% |  253 |
| 2021 bull            | +2.13  |  +30.5% |  -5.1% |  252 |
| 2022 hike-cycle bear | **-3.07** | **-21.5%** | -21.5% |  251 |
| 2023 recovery        | +1.51  |  +17.9% | -10.0% |  250 |
| 2024 rally           | +1.88  |  +25.6% |  -8.4% |  252 |
| 2025 cycle high      | +0.88  |   +9.9% | -11.6% |  243 |

## 4 · Why it failed

### Criterion 1 (OOS Sharpe ≥ 1.0 ∧ MaxDD ≤ 30% ∧ param stable)

SPX is the best traditional anchor. OOS Sharpe **+0.86** (binary) or
**+0.86** (vol-targeted) — under the 1.0 bar. The FX pairs all sit in
[-0.12, +0.22]. Parameter spread on FX exceeds 300% of mean, so even if a
single config were +0.5 Sharpe, the result would not be stable.

The literature is consistent with these numbers. Moskowitz et al. (2012)
report aggregate Sharpe ≈ 1.4 for a 58-asset TSMOM portfolio but the
per-asset Sharpe is typically in [0.3, 0.8]. Hurst, Ooi, Pedersen (2017)
explicitly attribute > 60% of the institutional Sharpe to cross-asset
diversification.

### Criterion 2 (correlation < 0.4 vs existing strategies on traditional market)

Average |correlation| against {SmaCrossover, Donchian, BBReversion} is
**0.56 on SPX**, **0.50 on EUR/USD**, **0.53 on USD/JPY**, **0.48 on
GBP/USD**. None of the four traditional markets clears the 0.4
diversification bar. Of the three pairwise comparisons, only
*TSMOM × BBReversion* on SPX (corr 0.385) sits under 0.4, but the
average across the existing trend strategies is above 0.4 — which is the
relevant statistic for the "earns its slot" question.

The high correlation against SmaCrossover (0.67–0.79 across all four
traditional markets) is not surprising: both signals respond to "price
is well above its trailing mean", and that is exactly the same direction
of bet at the daily-return level.

### Criterion 3 (strong regime performance, especially 2022 bear / high-vol)

The 2022 hike-cycle bear on SPX produces Sharpe **-3.07** with the
binary construction, **-2.8** with the vol-targeted construction. This
is the classical TSMOM failure mode: the 252-day return stayed positive
into early 2022, so the strategy entered the year long and didn't flip
flat until well into the drawdown.

This is *the* regime the task brief explicitly prizes
("特别是 2022 熊市 / 高波动期"). A strategy that loses 21% there does
not earn its slot on criterion 3.

The 2021 bull (Sharpe +2.13) and 2024 rally (Sharpe +1.88) are strong
but they are also strong for every procyclical strategy in the repo —
they are not diagnostic.

## 5 · What would make it pass

Three doors that are open to the next agent:

  1. **Cross-asset portfolio TSMOM** (the AQR construction). Move the
     ABC from `Strategy` to `PortfolioStrategy`; let the engine size
     each asset by `target_vol / per-asset vol`; sum across a basket of
     5-10 instruments (e.g. SPX, gold, FTSE, 10Y US TSY, EUR/USD,
     USD/JPY, copper, oil). The diversification component is what
     pushes Sharpe over 1.0 in literature — the single-asset
     deployment in this round simply does not have enough degrees of
     freedom for the bar.

  2. **Fast-exit asymmetric variant** (Hurst-Stanford). Keep the slow
     `entry_votes` consensus (3 of 4 multi-horizon), but trigger an
     immediate exit when the *short-horizon* 21-day return drops below
     -1 standard deviation, regardless of the longer-horizon vote. This
     specifically fixes the 2022-bear Sharpe -3.07 by getting flat 1-2
     months earlier than the 252-day vote would.

  3. **Macro overlay**. Gate entries on a regime classifier such as a
     yield-curve slope filter (e.g. only long-bias when 10Y - 2Y > 0).
     Possible only once the project ingests US Treasury yields, which
     is not on the data-loader path today.

Path (1) is the cleanest if `PortfolioEngine` already exists in the repo
(it does — `src/quant/backtest/portfolio_engine.py`). Path (2) is the
smallest change to TSMOM itself and would re-use the binary `Strategy`
ABC. Path (3) needs new data plumbing.

## 6 · Infrastructure preserved

  - **`research/rejected/ts_momentum_strategy.py`** — the strategy
    module, fully typed, 10 unit tests passing.
  - **`research/rejected/test_ts_momentum_strategy.py`** — runnable via
    `uv run pytest research/rejected/test_ts_momentum_strategy.py -q`.
  - **`research/ts_momentum_backtest.py`** — the validation harness
    (walk-forward + grid + regime + correlation). Re-runnable as-is.
  - **`research/data_loader.py`** — extended with `fetch_spx()` from
    SteelCerberus and `fetch_fx(pair)` from ejtraderLabs. These two
    loaders provide ≥ 9 years of OHLC data for the four
    traditional-market anchors used here and unblock any future
    traditional-market validation that needs equity-index or major-FX
    data. They should be promoted into
    `src/quant/data/sources/github_raw_src.py` as a proper DataSource
    in a follow-up round (see `research/meta/2026-05-07-bottlenecks.md`
    item 2 for the standing recommendation).

## 7 · What we did *not* do, and why

  - **We did not search the lookback/vote grid for the best in-sample
    Sharpe.** The default `(21, 63, 126, 252)` and `(3, 2)` is the
    AQR / Moskowitz canon and predates this repo by a decade. Searching
    it would produce numbers we do not believe out of sample.
  - **We did not switch to a different (e.g. crypto-only) market mix
    to "force" a pass.** The task brief explicitly disallows this:
    *"绝不因为 crypto 上数据好拿就把 crypto 当主验证"*. Crypto BTC sits at
    Sharpe ≈ 1.0 on the binary canon; that is the cleanest cross-asset
    confirmation that the *signal works* but is not what the brief is
    measuring.
  - **We did not delete the strategy code.** It is archived under
    `research/rejected/` so the next round can pick it up.
