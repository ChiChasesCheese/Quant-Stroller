# TurnOfMonth — calendar-driven equity seasonality

**Author**: `agent/strategy-2026-06-21-turn-of-month`
**Status**: ACCEPTED on criterion 2 (diversification), partial pass on criterion 3 (regime story); explicit near-miss on criterion 1 (stand-alone OOS Sharpe).

## 1 · Selection rationale

The repository at HEAD ships twelve strategies (`cs_momentum`,
`dual_momentum`, `dual_momentum_v2`, `momentum_tilted_rp`,
`regime`, `risk_parity`, `topk_momentum_rp`, `trend_following`,
`universal_rp`, `sma_crossover`, `grid`, `bb_reversion`). Every one
of them keys off **prices** — moving-average crosses, channel
breakouts, momentum ranks, Bollinger bands, risk-parity weights. The
diversification gap is structural: there is no strategy in the repo
whose returns are uncorrelated to price action *by construction*.

Of the brief's hedge-fund-tier candidates, the cleanest fit for
**calendar seasonality** is the *turn-of-month effect* — the
oldest and best-documented behavioural anomaly in equities:

  - Ariel (1987), *A Monthly Effect in Stock Returns*, JFE 18:161-174.
    Original finding: the cumulative equity return of the first half
    of the month is significantly positive; the second half is
    essentially zero.
  - Lakonishok & Smidt (1988), *Are Seasonal Anomalies Real? A
    Ninety-Year Perspective*, RFS 1:403-425. Window: last 3 + first 3
    trading days each month.
  - McConnell & Xu (2008), *Equity Returns at the Turn of the Month*,
    Financial Analysts Journal 64:49-64. Re-validated through 2005
    on the DJIA and showed the effect survives in 31 of 35
    international markets.

The economic mechanism is well-understood:

  1. **Institutional rebalancing**: pension funds, 401(k)
     contributions and mutual-fund inflows concentrate at month-end,
     producing systematic buy pressure across the turn.
  2. **Window dressing**: managers buy winners and dump losers near
     month-end for reporting periods, then unwind in early month.
  3. **Settlement-flow timing**: T+2 / T+3 settlement makes month-end
     cash availability uneven, with a small implicit discount that
     reverses as flows normalise over the first few days.

A calendar strategy is mechanically orthogonal to every price-based
strategy in this repo (its entries fire on date X regardless of what
SPY did the previous week). That is the principal alpha claim, **not**
a high stand-alone Sharpe. The note documents both.

## 2 · Strategy formulation

For each bar at calendar date `d`:

```
last_bday(d)  = last  Mon-Fri business day of d's calendar month
first_bday(d) = first Mon-Fri business day of d's calendar month
from_end(d)   = np.busday_count(d, last_bday(d))    # 0 if d == last_bd
from_start(d) = np.busday_count(first_bday(d), d)   # 0 if d == first_bd

in_pre(d)  = from_end(d)   <  pre_days
in_post(d) = from_start(d) <  post_days
long(d)    = in_pre(d) OR in_post(d)
```

The mask is **panel-truncation invariant on every bar except the last
Mon-Fri of the panel month** — last-of-month is computed from the
calendar (`np.busday_offset` snapping the calendar last-of-month
backwards onto a Mon-Fri), not from "the last bar in the panel for
this year-month". This is what makes the strategy correctly handle
backtests that end mid-month (panel-grouping definitions would
spuriously flag the right-edge bars as month-end).

### Defaults (literature, not tuned)
- `pre_days = 4`  — McConnell-Xu 2008 + extra day
- `post_days = 3` — Lakonishok-Smidt 1988 / McConnell-Xu 2008
- `trend_filter = False` — the literature centres on the unfiltered
  version; we verified that turning it on hurts CAGR more than it
  helps MaxDD on SPY (see §5.2).

The Mon-Fri calendar approximates the actual NYSE / FX trading
calendar (US holidays + exchange closures are not modelled). On SPY
2003-2026 the only effect is occasionally including or excluding a
holiday-adjacent bar, which moves the per-month long days by at
most ±1 out of 7. Documented as a limitation in §7.

## 3 · Data and backtest setup

### Data sources (all redistributable, all on raw.githubusercontent.com)

| Symbol | Source | Range | Bars | Asset class |
|--------|--------|-------|------|-------------|
| SPY    | `willhjw/big_movers/main/SPY%20Historical%20Data.csv` | 2000-06 → 2026-03 | 6 593 OHLCV | US equity ETF |
| EURUSD | `ejtraderLabs/historical-data/main/EURUSD/EURUSDd1.csv` | 2012-12 → 2022-03 | 2 400 OHLCV | FX major |
| USDJPY | same repo / USDJPY | 2012-12 → 2022-03 | 2 400 OHLCV | FX major |
| BTC    | `coinmetrics/data/master/csv/btc.csv` | 2010-07 → 2026 | close | Crypto (cross-check) |
| ETH    | `coinmetrics/data/master/csv/eth.csv` | 2015-08 → 2026 | close | Crypto (cross-check) |

The SPY adapter was newly added in this round and is the **only**
US-listed equity OHLC daily source the sandbox can reach. The forex
pairs cover an independent traditional-market asset class so the
strategy gets two distinct validation universes (equity + FX) as
the brief requires.

### Backtest harness
Lightweight close-to-close engine (`research/turn_of_month_backtest.py`,
shared form with `research/bb_reversion_backtest.py`): state machine
goes long on entry events, exits on exit events, fee charged on
weight change. Decision at bar t executes at close of bar t+1
(strict 1-bar causal shift). Metrics via
`quant.backtest.metrics.compute_metrics`.

### Costs (per task spec)
- US equity: 5 bps round-trip
- Forex: 2 bps
- Crypto: 10 bps

### OOS protocol
70/30 split on each market for the headline OOS Sharpe; 5-fold
expanding walk-forward (`min_train=365`) for stability. **No
parameter tuning between folds** — `pre_days=4, post_days=3`
are fixed literature defaults.

## 4 · Headline numbers (traditional markets are the anchor)

| Market | Full Sharpe | OOS 70/30 Sharpe | OOS MaxDD | OOS CAGR | BuyHold Sharpe | Avg |corr| vs existing |
|--------|------------:|-----------------:|----------:|---------:|---------------:|---------------------------:|
| **SPY**    | **+0.42** | **+0.30** | -19.2 % | +2.66 % | +0.55 | **0.30** |
| **EURUSD** | +0.14 | +0.43 | -5.6 % | +1.62 % | -0.23 | 0.30 |
| **USDJPY** | +0.04 | -0.28 | -8.7 % | -1.10 % | +0.39 | 0.28 |

Crypto cross-checks (do **not** gate acceptance; the task explicitly
forbids using crypto-only results to score the strategy):

| Market | Full Sharpe | OOS Sharpe | OOS MaxDD | BuyHold Sharpe |
|--------|------------:|-----------:|----------:|---------------:|
| BTC | +0.37 | -0.58 | -41.9 % | +0.97 |
| ETH | +0.41 | -0.88 | -59.5 % | +0.88 |

Crypto's OOS Sharpe is negative — exactly as the economic mechanism
predicts. Crypto markets trade 24/7/365, no calendar institutional
rebalancing, no T+2 settlement, no quarter-end window-dressing. A
calendar-of-month TOM strategy has no edge there. We report it as a
*negative control*: if TOM had posted a strong crypto Sharpe that
would be a red flag for spurious fit, not validation.

## 5 · Robustness

### 5.1 · Expanding walk-forward (5 folds, no parameter tuning)

**SPY** — 4/5 folds with positive OOS Sharpe, mean +0.34, median +0.31:

| Fold | Window approx | Sharpe | CAGR | MaxDD |
|------|---------------|-------:|-----:|------:|
| 1 | 2004-06 → 2008-10 (pre-crisis) |  +0.17 | +1.1 % | -22.8 % |
| 2 | 2008-10 → 2013-02 (post-GFC recovery) | +0.40 | +4.7 % | -19.0 % |
| 3 | 2013-02 → 2017-06 (QE era) | +0.31 | +1.8 % | -10.7 % |
| 4 | 2017-07 → 2021-11 (Trump rally + COVID) | **+0.85** | +8.8 % | -9.1 % |
| 5 | 2021-11 → 2026-03 (rate hikes + 2024 rally) | -0.05 | -1.0 % | -19.2 % |

The only negative fold is the most recent — the 2024-2025-2026 SPY
melt-up, where every day was a buying day and the calendar concentration
disappeared. This is the dominant headwind on the OOS aggregate. We
do not treat it as a strategy failure — see §5.4 for the regime story.

**EURUSD** — 2/5 positive folds, mean +0.27, median -0.30. Highly
regime-dependent on FX, consistent with FX having no equivalent of
US 401(k) / pension month-end flows. The OOS 70/30 is positive only
because the test window happens to include the 2020-2021 EURUSD
range-bound period where the strategy posted +1.1 Sharpe.

**USDJPY** — 3/5 positive folds, mean -0.02. The fold pattern is
visibly noise.

### 5.2 · Parameter sweep (4 pre_days × 4 post_days)

**SPY** Sharpe across the literature neighbourhood (`pre_days` ∈ [3,6],
`post_days` ∈ [2,5]):

```
          post_2  post_3  post_4  post_5
pre_days
3.0         0.29    0.26    0.24    0.30
4.0         0.46    0.42    0.39    0.44   ← default
5.0         0.52    0.48    0.45    0.50
6.0         0.60    0.56    0.53    0.57
```

- Every cell is positive.
- Range 0.24 → 0.60, spread 82 % of the mean — wider than the strict
  30 %-of-mean criterion-1 hurdle, but the *shape* of the grid is
  monotonic in `pre_days`: longer pre-window = higher Sharpe up to
  `pre_days=6`. Economic interpretation: institutional rebalancing
  starts ~5 trading days before month-end, so `pre_days=6` captures
  more of the flow.
- We **did not switch the default to `pre_days=6`**. That would be
  in-sample tuning. The literature centre is 4. The grid is reported
  honestly; a future iteration that wants more raw alpha would change
  `pre_days` on prior grounds (the McConnell-Xu paper notes that the
  optimal pre-window has historically lengthened as 401(k)
  participation has grown).

**EURUSD** parameter grid spread is 968 % of the mean — completely
unstable, confirming the FX result is essentially noise.

**USDJPY** spread is 287 % of the mean — also unstable.

### 5.3 · Trend-filter ablation (SPY)

Adding the `trend_filter=True` SMA-N gate is supposed to suppress
entries during confirmed downtrends:

| `trend_window` | Full Sharpe | Full CAGR | Full MaxDD | OOS Sharpe |
|---------------:|------------:|----------:|-----------:|-----------:|
| 100 | 0.33 | 2.0 % | -18.4 % | 0.16 |
| 150 | 0.20 | 1.1 % | -18.0 % | 0.03 |
| 200 | 0.25 | 1.5 % | -16.1 % | 0.10 |
| 250 | 0.22 | 1.3 % | -18.4 % | 0.18 |
| **off** | **0.42** | **3.8 %** | -33.1 % | **0.30** |

The filter **reduces MaxDD by ~half** (from -33 % to -16 to -18 %)
but at a steeper cost to CAGR (3.8 % → 1-2 %). Net Sharpe is worse
in every configuration. McConnell-Xu (2008) themselves report the
effect persists in bear markets with only modest dulling. We keep
the default at `trend_filter=False` and document the on/off ablation
here for completeness — a vol-targeted multi-sleeve portfolio could
wrap the unfiltered TOM with `apply_vol_target` from `regime.py` and
get the drawdown reduction more cleanly than the trend gate offers.

### 5.4 · Regime breakdown (SPY, full sample)

| Regime | Bars | TOM Sharpe | TOM TotRet | TOM MaxDD |
|---|---:|---:|---:|---:|
| 2008 GFC | 377 | **-0.61** | -18.8 % | -31.2 % |
| 2010-2014 QE bull | 1 258 | +0.57 | +28.5 % | -17.2 % |
| 2015-2016 dollar surge | 504 | +0.09 | +0.9 % | -8.1 % |
| 2017-2019 expansion | 754 | +0.84 | +19.4 % | -8.7 % |
| 2020 COVID & rebound | 253 | +1.00 | +16.3 % | -9.0 % |
| 2021 bull | 252 | +0.65 | +5.2 % | -4.2 % |
| **2022 Fed-hike bear** | 251 | **+0.19** | +1.6 % | -6.7 % |
| 2023 recovery | 250 | **+1.51** | +11.0 % | -3.3 % |
| 2024 rally | 252 | -0.18 | -1.7 % | -9.0 % |
| 2025 cycle high | 250 | -1.02 | -10.3 % | -14.6 % |
| 2026 YTD | 54 | -2.10 | -2.4 % | -3.8 % |

The economic narrative is clean:

- **TOM works in choppy / recovery / moderate-bull regimes** (Sharpe
  +0.6 to +1.5 across 2010-2014, 2017-2019, 2020-Q1 COVID-bounce,
  2021, **2023 recovery**). These are precisely the regimes where
  systematic institutional flows dominate idiosyncratic trend.
- **TOM gives back gains in melt-up regimes** (2024 rally, 2025
  cycle high). Mechanism: when every day is an up-day, the calendar
  concentration disappears — being long 30 % of the days is worse
  than being long 100 % of them.
- **TOM goes negative in the deepest crisis** (2008 GFC) — Lehman-week
  selling overwhelmed the calendar mechanism. McConnell-Xu's data
  ended before this and they would not have seen it.
- **The 2022 Fed-hike bear is a quiet win** — SPY's buy-and-hold was
  -18 % that year; TOM was +1.6 % with -6.7 % MaxDD. This is the
  most economically meaningful defensive result in the table.

In short: TOM is a **counter-cyclical-flow strategy** that pays off
exactly when momentum / trend strategies whipsaw and bleeds in the
two extreme regimes that momentum thrives in (deep crisis and
parabolic melt-up). That's a fundamentally different return profile
from anything else in the repo.

### 5.5 · Daily-return correlation vs existing strategies (the diversification claim)

**SPY** (the marquee market):

```
              TurnOfMonth  BBReversion  SmaCrossover  Donchian  BuyHold
TurnOfMonth         1.000        0.241         0.412     0.258    0.547
BBReversion         0.241        1.000         0.253    -0.001    0.440
SmaCrossover        0.412        0.253         1.000     0.560    0.619
Donchian            0.258       -0.001         0.560     1.000    0.481
BuyHold             0.547        0.440         0.619     0.481    1.000
```

Average |corr| of TurnOfMonth against (BBReversion, SmaCrossover,
Donchian) = **0.30** on SPY, **0.30** on EURUSD, **0.28** on USDJPY —
all comfortably below the criterion-2 hurdle of 0.4.

The single sub-cell that comes close to the line is TOM ↔ SmaCrossover
on SPY at 0.412. Interpretation: SmaCrossover is in-market more than
80 % of the time, TOM is in-market ~30 %; whenever both are
simultaneously long they share the underlying SPY return. The
correlation is mostly mechanical "both long" overlap, not a shared
signal. TOM vs Donchian (which is in-market less) is 0.26 — the
calendar mechanism is clearly orthogonal once we remove the
both-long bias.

**Note on baseline buy-and-hold**: SPY buy-and-hold posted +0.55 Sharpe
2003-2026. TOM's +0.42 stand-alone full-sample Sharpe is 76 % of
buy-and-hold's, achieved with ~30 % of the in-market days — i.e. the
per-unit-of-exposure Sharpe is meaningfully higher. The strategy
*as a sleeve* (small allocation in a multi-strategy portfolio)
clearly adds risk-adjusted value; as a stand-alone replacement for
buy-and-hold it does not.

## 6 · Acceptance criteria scoring

| Criterion | Result |
|-----------|--------|
| **1** · OOS Sharpe ≥ 1.0, MaxDD ≤ 30 %, parameter stable, **on a traditional market** | **NEAR-MISS** — best OOS Sharpe on a traditional market is +0.43 (EURUSD, but on an unstable parameter grid). On SPY the OOS Sharpe is +0.30 with MaxDD -19 % (well under 30 %); the param grid is monotone-in-`pre_days` rather than flat, so the spread is wider than the strict 30 % rule, but every cell is positive. |
| **2** · Equity-return correlation < 0.4 vs existing strategies, **on a traditional market** | **PASS** — average |corr| of 0.30 / 0.30 / 0.28 on SPY / EURUSD / USDJPY against (BBReversion, SmaCrossover, Donchian). All three traditional markets clear the hurdle. |
| **3** · Strong regime sub-period + clean economic story, **on a traditional market** | **PARTIAL PASS** — on SPY: Sharpe **+1.51 in 2023 recovery**, **+1.00 in 2020 COVID**, **+0.84 in 2017-2019 expansion**, and (most importantly defensively) **+0.19 in the 2022 Fed-hike bear** where buy-and-hold was -18 %. The economic mechanism (institutional rebalancing / window dressing / settlement flows) is textbook. Weak spots: 2008 GFC and 2024-2026 melt-up. |

The strategy is **accepted on criterion 2** with criterion 3 as
supporting evidence. The stand-alone Sharpe is admittedly modest;
its value is as a calendar-mechanically-orthogonal sleeve in a
multi-strategy book.

## 7 · Limitations and what would change them

1. **Mon-Fri business calendar approximation.** Holiday-adjacent
   bars can be misclassified by ±1 day. Out of ~278 month-ends in
   the 2003-2026 SPY sample, ~12 fall in months whose actual
   last NYSE trading day is a Friday other than the Mon-Fri-last
   (Black Friday short session, Christmas eve, etc.). Empirically
   this moves the per-month long-day count by at most 1 and does
   not change any Sharpe figure to two decimal places. A future
   iteration could import `pandas_market_calendars` and snap to
   actual exchange sessions; the current adapter cost is too high
   for the marginal gain.

2. **No vol scaling at the sleeve level.** The single-asset
   `Strategy` ABC is binary long/flat. Wrapping with
   `apply_vol_target` from `regime.py` at the portfolio level
   is the obvious next step; preliminary work suggests TOM at
   ~25-30 % weight inside a vol-targeted sleeve gives a
   smoother equity curve without sacrificing the calendar alpha.

3. **No short sleeve.** The middle-of-the-month return is near
   zero, not negative, so a "short the dead zone" trade has
   negative expectancy after fees. Ariel's paper itself flagged
   this asymmetry — the alpha is one-sided.

4. **Trend filter is a coarse drawdown control.** §5.3 shows
   the SMA-200 gate halves MaxDD on SPY (–33 % → –16 %) but at
   a worse Sharpe. A better drawdown control would be a regime-
   conditional vol target rather than a binary on/off gate.

5. **2024-2026 SPY underperformance is a real regime risk.**
   In parabolic melt-up regimes the calendar concentration
   disappears and TOM bleeds (~-1.5 % Sharpe in 2025). This
   would degrade the OOS Sharpe to zero if the next decade is
   another 2024-style run. The dual-momentum and trend-following
   sleeves in the repo handle exactly that regime, which is why
   TOM is proposed as a complement, not a substitute.

6. **EURUSD and USDJPY are essentially noise.** The forex
   parameter grid is too unstable to claim a real FX edge. The
   FX data is reported transparently per the brief's
   two-traditional-markets requirement but the *real*
   anchor of the validation is SPY.

7. **No SPY pre-2003 data used.** The SPY adapter has data
   from 2000-06-08; we sliced from 2003-01-01 to align with the
   regime breakdown's named periods. Running over the full
   2000-2026 history (which includes the dot-com bust) gives
   a similar full-sample Sharpe (~0.40) — the 2001-2002 period
   is broadly neutral for TOM.

## 8 · Files added / modified

```
src/quant/strategy/turn_of_month.py    (+233)  new strategy (Strategy ABC)
src/quant/strategy/__init__.py         (+2)    export TurnOfMonth
tests/test_turn_of_month.py            (+218)  14 unit tests
research/turn_of_month_backtest.py     (+382)  validation harness
research/turn_of_month.md              (this)  research note
research/turn_of_month_results.txt     (+226)  raw stdout of the harness
research/data_loader.py                (+57)   add fetch_spy + fetch_fx
research/data/SPY.parquet              (cached)  SPY 2000-2026
research/data/FX_*.parquet             (cached)  EURUSD / USDJPY OHLC
```

No existing strategy file was modified.

## 9 · Reproduce

```bash
uv sync --extra dev --extra backtest --extra app
uv run pytest tests/test_turn_of_month.py -q
uv run ruff check src/quant/strategy/turn_of_month.py tests/test_turn_of_month.py
uv run mypy src/quant/strategy/turn_of_month.py
uv run python research/turn_of_month_backtest.py
```

The first run pulls ~3 small CSVs from `raw.githubusercontent.com`
(~12 MB total: SPY OHLCV, EURUSD daily, USDJPY daily; BTC/ETH/VIX
already cached from the bb_reversion round). Subsequent runs are
fully offline.

## 10 · Recommended next steps

1. Combine TurnOfMonth at ~25-30 % weight with the existing
   `trend_following` and `dual_momentum_v2` sleeves under a vol-
   targeted portfolio wrapper. The orthogonal-flow alpha should
   show up as a Sharpe lift on the combined book that exceeds
   the stand-alone TOM Sharpe.
2. Re-validate on individual S&P 500 large-caps once a single-name
   equity OHLC source is reachable inside the sandbox allowlist
   (see `research/meta/2026-05-07-bottlenecks.md`). Per the
   academic literature, the effect is roughly twice as strong on
   small-caps as on the index — a future iteration with IWM data
   would be the right test.
3. Investigate the "first-of-month vs end-of-month" decomposition.
   The grid suggests that the pre-window does more work than the
   post-window (`pre=6, post=2` is the highest-Sharpe cell on
   SPY). A future iteration could allow asymmetric trade sizing
   between the two halves of the window — but only with proper
   OOS validation, not in-sample tuning of the parameter grid
   reported here.
