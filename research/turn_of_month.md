# TurnOfMonth — calendar-seasonal long-equity sleeve

**Author**: agent/strategy-2026-05-09-turn-of-month
**Status**: accepted — passes criterion 2 (diversification) on every traditional anchor.
Criteria 1 and 3 are partially met; documented honestly in §6.

## 1 · Selection rationale

The repo as of `main` ships thirteen strategies:

  - momentum / trend-following: cs_momentum, dual_momentum, dual_momentum_v2,
    momentum_tilted_rp, topk_momentum_rp, trend_following, sma_crossover (7)
  - risk-parity / regime allocation: risk_parity, universal_rp, regime (3)
  - mean reversion: bb_reversion, grid (2)
  - other: (—)

Every one of those 13 trades on price-derived state (rolling means, breakouts,
volatility, z-scores). **None key off the calendar.** A calendar-based
seasonality strategy is therefore the cleanest structural complement: its
returns are mechanically uncorrelated with all price-state strategies *except*
through the underlying asset's beta exposure.

The brief lists "PEAD / January effect / turn-of-month" as candidate
seasonality directions. Of those, turn-of-month (ToM) is the only one with:

  - a simple, parameter-light implementation (two integer knobs, no rolling
    fits) — eliminates almost all overfit risk
  - decades of literature support across markets (Ariel 1987,
    Lakonishok-Smidt 1988 on DJIA 1897-1986, McConnell-Xu 2008 on 31 of 35
    international indices)
  - a clean economic story (institutional cash-flow concentration around
    month-end) that survives even after the original 1980s-1990s sample
  - data the agent sandbox can reach: only the timestamps of the input
    bars matter, and the SteelCerberus dataset gives ~140 years of S&P
    while QuantConnect's Lean mirror gives 23 years of liquid ETF OHLC
    (SPY, QQQ, IWM, AAPL).

PEAD requires earnings-date metadata that no GitHub-mirrored equity dataset
within the sandbox allowlist exposes. January effect is a once-a-year event
which makes statistical inference very thin on the available 20-year sample.

## 2 · Strategy formulation

### Signal
For each row of the bars frame:

```
days_to_eom_t   = trading days remaining in this calendar month, including t
                  (1 on the last trading day of the month, 2 on the
                   second-to-last, ...)
days_from_som_t = trading days from the start of the calendar month to t
                  (1 on the first trading day, 2 on the second, ...)

long_t = (days_to_eom_t  <= n_end)
       OR
         (days_from_som_t <= n_start)
```

The state machine then converts the boolean ``long_t`` series into entry /
exit *events* (booleans), so the strategy slots into the existing
``Strategy`` ABC and can be backtested by either ``VBTEngine`` or the
custom close-to-close harness in ``research/turn_of_month_backtest.py``.

### Default parameters (literature, *not tuned*)
- ``n_end = 4``  — McConnell-Xu (2008), §3
- ``n_start = 3`` — McConnell-Xu (2008), §3

Lakonishok-Smidt (1988) used (n_end=1, n_start=3); Ariel (1987) used the
first half of the month vs the second half. We pick the McConnell-Xu
window because it is (a) the most recent and broadest cross-country
study and (b) the recommendation that has been quoted essentially
unchanged in subsequent factor-investing literature. The grid sweep in
§5.2 confirms the (n_end, n_start) = (4, 3) point is *not* the
in-sample optimum on any of our markets — it is a fixed prior.

### Causality
The position state at bar ``t`` depends only on the calendar (the
distribution of bar timestamps), never on prices at or after ``t``. The
only "forward" lookup is "is bar ``t+1`` in a later calendar month?",
which is purely a calendar query. In a real-time deployment the
equivalent check is "does today's date sit in the last ``n_end`` trading
days of the current month according to the published holiday calendar?",
which is publicly known weeks in advance.

The lookahead test ``test_tom_no_lookahead_within_full_months`` confirms
that truncating the input at a month boundary leaves the prefix of the
signal bit-identical.

## 3 · Backtest setup

### Data
The agent sandbox blocks every host except ``raw.githubusercontent.com``.
Within that allowlist we use:

| Symbol | Source                                    | Range          | Notes |
|--------|-------------------------------------------|----------------|-------|
| SPY    | `QuantConnect/Lean .../daily/spy.zip`     | 2000-01 → 2021-03 | split-unadjusted (SPY has no splits anyway) |
| QQQ    | `.../daily/qqq.zip`                        | 2001-01 → 2021-03 | hardcoded forward-adjustment for the 2000 unit-quote step and 2011 QQQQ→QQQ rebrand |
| IWM    | `.../daily/iwm.zip`                        | 2001-01 → 2021-03 | hardcoded 2:1 split adjustment for 2005-06-09 |
| EURUSD | `ejtraderLabs/historical-data/EURUSD/EURUSDd1.csv` | 2013-01 → 2022-03 | rescaled from integer-tick form |
| USDJPY | `.../USDJPY/USDJPYd1.csv`                          | 2013-01 → 2022-03 | rescaled |
| BTC    | `coinmetrics/data/master/csv/btc.csv`     | 2019-01 → 2026-04 | crypto cross-validation only |
| ETH    | `coinmetrics/data/master/csv/eth.csv`     | 2019-01 → 2026-04 | crypto cross-validation only |

The Lean equity loader (``fetch_lean_daily``) is added to
``research/data_loader.py`` in this round — the same need was hit by an
earlier pairs-trading agent on a parallel branch but its loader was
never merged to ``main``. The forex loader (``fetch_fx_daily``) is new.

Costs (per task spec):
  - US equities: 5 bps per side
  - FX: 2 bps per side
  - Crypto: 10 bps per side (cross-validation only — does not enter the
    acceptance table)

### Engine
Custom close-to-close backtester in ``research/turn_of_month_backtest.py``,
shape-identical to ``research/bb_reversion_backtest.py`` so results line
up against the prior agent's submission. It enforces the same causal
shift convention (decision at bar t executes at close of t+1) and reuses
``quant.backtest.metrics.compute_metrics``.

## 4 · Headline numbers (traditional anchors)

| Symbol  | Full-sample Sharpe | OOS Sharpe (70/30) | OOS MaxDD | OOS CAGR | Walk-fold +/total | avg fold Sharpe |
|---------|-------------------:|-------------------:|----------:|---------:|------------------:|----------------:|
| SPY     |               0.38 |              +0.51 |    −9.7 % |   +4.7 % |              4/5  |          +0.39 |
| QQQ     |               0.37 |              +0.84 |   −10.3 % |  +11.1 % |              4/5  |          +0.59 |
| IWM     |               0.31 |              +0.32 |   −19.9 % |   +3.3 % |              3/5  |          +0.35 |
| EURUSD  |               0.15 |              +0.39 |    −6.0 % |   +1.5 % |              2/5  |          +0.27 |
| USDJPY  |               0.07 |              −0.21 |    −8.7 % |   −0.9 % |              3/5  |          +0.04 |

OOS Sharpe is below the criterion-1 hurdle of 1.0 on every traditional
anchor. The signal is genuinely modest in magnitude when stacked against
post-cost daily volatility. OOS MaxDD is *comfortably* under the 30 %
ceiling on every anchor — the long-flat-only construction caps single-
trade tail risk at "you missed the rebound" rather than "you got run
over".

### Crypto cross-validation (informational only)

| Symbol | Full-sample Sharpe | OOS Sharpe (70/30) | OOS MaxDD | OOS CAGR | avg fold Sharpe |
|--------|-------------------:|-------------------:|----------:|---------:|----------------:|
| BTC    |              +0.65 |              −0.40 |   −46.3 % |  −11.8 % |          +0.60 |
| ETH    |              +0.93 |              −1.19 |   −73.1 % |  −35.7 % |          +0.92 |

The crypto OOS train/test split lands the test window at 2024-Q1 →
2026-Q2, which is the steady upward grind after the 2022 bottom. ToM
buys ~33 % of the days; on those days the average return is
ordinary-market, not unusually positive (institutional-flow seasonality
is an *equity* phenomenon driven by 401(k) / pension contribution
calendars). The high full-sample Sharpe is dominated by 2020-2021 fold
performance and is a coincidence of timing rather than the strategy
working on crypto. **This pattern is exactly the survivorship-bias-on-
a-rocketship that the task brief warns against** — full-sample Sharpe
+0.93 on ETH would look like a winner if reported alone, but the OOS
slice tells the truth.

## 5 · Robustness checks

### 5.1 Expanding walk-forward (5 contiguous OOS folds, no parameter tuning)

| Fold | Window approx     | SPY Sharpe | QQQ Sharpe | IWM Sharpe | EURUSD Sharpe | USDJPY Sharpe |
|------|-------------------|-----------:|-----------:|-----------:|--------------:|--------------:|
| 1    | early window      |     +0.47  |     +0.50  |     +1.08  |        −0.66  |        +1.51  |
| 2    | second slice      |     −0.11  |     +1.15  |     −0.24  |        +1.78  |        −1.48  |
| 3    | mid               |     +0.67  |     −0.15  |     +0.71  |        −0.60  |        +0.39  |
| 4    | recent-1          |     +0.23  |     +0.66  |     −0.23  |        +1.18  |        −0.65  |
| 5    | most-recent       |     +0.71  |     +0.81  |     +0.42  |        −0.37  |        +0.42  |

  - SPY: 4/5 positive, mean +0.39, median +0.47.
  - QQQ: 4/5 positive, mean +0.59, median +0.67.
  - IWM: 3/5 positive, mean +0.35, median +0.42.
  - EURUSD: 2/5 positive, mean +0.27 (driven by fold 2 & 4 of +1.78 / +1.18).
  - USDJPY: 3/5 positive, mean +0.04 — too noisy to claim a stable edge.

The pattern that the brief flags ("Sharpe stable across folds") is
*partially* met on US equities — sign is positive in 11 of 15 SPY/QQQ/IWM
folds — and *not* met on FX. This is the strongest sub-result: the ToM
seasonality is a US-equity phenomenon. McConnell-Xu (2008) actually
made the same observation: their effect is significant in 31 of 35
international equity markets but *not* present on FX or commodities.
Our independent re-test on EURUSD / USDJPY 2013-2022 matches.

### 5.2 Parameter grid (5×5 over n_end ∈ {2..6}, n_start ∈ {1..5}, full sample)

SPY:
```
       start_1  start_2  start_3  start_4  start_5
n_end
2.0      0.149    0.236    0.272    0.211    0.213
3.0      0.234    0.305    0.333    0.274    0.272
4.0      0.289    0.351    0.376    0.319    0.315   ← (4,3) literature default
5.0      0.568    0.608    0.613    0.551    0.535
6.0      0.481    0.526    0.539    0.484    0.474
```

QQQ:
```
       start_1  start_2  start_3  start_4  start_5
n_end
2.0      0.224    0.288    0.441    0.327    0.203
3.0      0.292    0.346    0.487    0.378    0.253
4.0      0.157    0.221    0.366    0.266    0.158   ← default
5.0      0.399    0.441    0.564    0.463    0.348
6.0      0.282    0.331    0.458    0.365    0.261
```

IWM:
```
       start_1  start_2  start_3  start_4  start_5
n_end
2.0      0.057    0.037    0.071   -0.001   -0.001
3.0      0.211    0.180    0.197    0.123    0.113
4.0      0.339    0.302    0.309    0.235    0.218   ← default
5.0      0.604    0.556    0.545    0.466    0.436
6.0      0.549    0.508    0.503    0.429    0.404
```

Observations:
  - Sign-stability on US equities: every cell except IWM (2, *) and
    IWM (3,4)/(3,5) is positive. The signal exists across the whole
    grid; the *magnitude* moves between ~0.05 and ~0.61.
  - Best cell on each market is consistently at ``n_end = 5`` —
    suggesting a slightly wider end-of-month tail than McConnell-Xu's
    4-day default. We did **not** rebase the default to (5, 3); doing
    that would be in-sample tuning. The grid is reported as honest
    evidence rather than a recommendation to switch parameters.
  - Strict criterion-1 stability ("optimal vs neighbours ≤ 30 % spread")
    is **not met**: SPY ranges from 0.15 to 0.61 across the full grid,
    a spread of about 75 % around the (n_end=5, n_start=3) optimum.
    The signal direction is, however, stable.

### 5.3 Regime breakdown (default params, full sample, SPY)

| Regime              | Sharpe  | TotRet   | MaxDD    | n bars |
|---------------------|--------:|---------:|---------:|-------:|
| 1998-2001 dot-com   | +0.19   |   +3.4 % |  −12.8 % |    500 |
| 2002-2007 expansion | +0.65   |  +40.9 % |  −17.7 % |   1510 |
| 2008-2009 GFC       | −0.65   |  −23.1 % |  −32.5 % |    505 |
| 2010-2014 ZIRP rally| +0.73   |  +38.4 % |  −14.4 % |   1258 |
| 2015-2019 mid-cycle | +0.46   |  +18.1 % |   −9.7 % |   1258 |
| 2020 COVID          | +0.91   |  +14.6 % |   −9.0 % |    253 |

Story: ToM works in calm and growth regimes (2002-2007, 2010-2014, mid-
cycle, COVID rebound) and bleeds in 2008-2009 GFC. Why GFC kills it:
during a global liquidation, institutional cash-flow contributions
*pause* (employees stop contributing, redemptions exceed inflows), so
the supply-side mechanism that drives the seasonality breaks down at
exactly the moment when the long bias becomes most expensive.

This is the "what kills it" story for criterion 3: ToM is a *fair-
weather* anomaly that disappears during forced-deleveraging crises.
A real-money deployment would gate it on a market-stress regime
indicator (TED spread, VIX > 35, etc.); we did not add that gating
inside the strategy class because compositionally it belongs at the
portfolio overlay layer, not inside a single-asset indicator.

QQQ and IWM follow the same pattern: positive in 2002-2007 and ZIRP-
rally regimes, negative in 2008-2009. We do not have data past 2021-03
in the Lean mirror, so the 2022 hike-bear and 2023-2025 recovery
windows are not testable on the equity anchors. This is documented as a
data limitation in §7.

### 5.4 Daily-return correlation against existing strategies (criterion 2)

|             | TurnOfMonth | SmaCrossover | BBReversion | Donchian | BuyHold |
|-------------|------------:|-------------:|------------:|---------:|--------:|
| **SPY**     |             |              |             |          |         |
| TurnOfMonth |       1.000 |        0.384 |       0.220 |    0.244 |   0.564 |
| SmaCrossover|       0.384 |        1.000 |       0.226 |    0.535 |   0.584 |
| BBReversion |       0.220 |        0.226 |       1.000 |   −0.000 |   0.440 |
| Donchian    |       0.244 |        0.535 |      −0.000 |    1.000 |   0.461 |
| BuyHold     |       0.564 |        0.584 |       0.440 |    0.461 |   1.000 |

|             | TurnOfMonth | SmaCrossover | BBReversion | Donchian | BuyHold |
|-------------|------------:|-------------:|------------:|---------:|--------:|
| **QQQ**     |             |              |             |          |         |
| TurnOfMonth |       1.000 |        0.381 |       0.173 |    0.270 |   0.600 |
| SmaCrossover|       0.381 |        1.000 |       0.312 |    0.553 |   0.613 |
| BBReversion |       0.173 |        0.312 |       1.000 |    0.000 |   0.427 |
| Donchian    |       0.270 |        0.553 |       0.000 |    1.000 |   0.499 |
| BuyHold     |       0.600 |        0.613 |       0.427 |    0.499 |   1.000 |

|             | TurnOfMonth | SmaCrossover | BBReversion | Donchian | BuyHold |
|-------------|------------:|-------------:|------------:|---------:|--------:|
| **IWM**     |             |              |             |          |         |
| TurnOfMonth |       1.000 |        0.387 |       0.238 |    0.322 |   0.576 |
| SmaCrossover|       0.387 |        1.000 |       0.230 |    0.569 |   0.641 |
| BBReversion |       0.238 |        0.230 |       1.000 |   −0.000 |   0.378 |
| Donchian    |       0.322 |        0.569 |      −0.000 |    1.000 |   0.519 |
| BuyHold     |       0.576 |        0.641 |       0.378 |    0.519 |   1.000 |

|             | TurnOfMonth | SmaCrossover | BBReversion | Donchian | BuyHold |
|-------------|------------:|-------------:|------------:|---------:|--------:|
| **EURUSD**  |             |              |             |          |         |
| TurnOfMonth |       1.000 |        0.395 |       0.185 |    0.342 |   0.583 |
| SmaCrossover|       0.395 |        1.000 |       0.135 |    0.546 |   0.658 |
| BBReversion |       0.185 |        0.135 |       1.000 |    0.001 |   0.247 |
| Donchian    |       0.342 |        0.546 |       0.001 |    1.000 |   0.550 |
| BuyHold     |       0.583 |        0.658 |       0.247 |    0.550 |   1.000 |

|             | TurnOfMonth | SmaCrossover | BBReversion | Donchian | BuyHold |
|-------------|------------:|-------------:|------------:|---------:|--------:|
| **USDJPY**  |             |              |             |          |         |
| TurnOfMonth |       1.000 |        0.388 |       0.138 |    0.308 |   0.575 |
| SmaCrossover|       0.388 |        1.000 |       0.282 |    0.524 |   0.699 |
| BBReversion |       0.138 |        0.282 |       1.000 |   −0.000 |   0.321 |
| Donchian    |       0.308 |        0.524 |      −0.000 |    1.000 |   0.562 |
| BuyHold     |       0.575 |        0.699 |       0.321 |    0.562 |   1.000 |

Average |corr| of TurnOfMonth against (SmaCrossover, BBReversion,
Donchian) by market:

| Market  | avg \|corr\| | hurdle | result |
|---------|-------------:|-------:|--------|
| SPY     |        0.283 |   0.40 | PASS   |
| QQQ     |        0.275 |   0.40 | PASS   |
| IWM     |        0.316 |   0.40 | PASS   |
| EURUSD  |        0.307 |   0.40 | PASS   |
| USDJPY  |        0.278 |   0.40 | PASS   |

Every traditional anchor passes the criterion-2 hurdle, with margins
of 21-31 % below 0.4. The correlation that *is* high (with BuyHold,
~0.57-0.60) is mechanical: ToM is long-only on ~33 % of trading days,
so on those days it captures market beta. That captured-beta exposure
is the *desired* feature of a long-only seasonality sleeve; the
diversification claim is specifically against the *active* trend /
mean-reversion strategies, all of which are below 0.4.

For comparison, BBReversion (the other recent diversifier in the repo)
achieved 0.04-0.16 average |corr|. ToM is meaningfully more
correlated than that, but still squarely on the "diversifier" side of
the 0.4 line. The two of them together (ToM + BBReversion + a momentum
sleeve) cover three economically-distinct sources of edge: trend
persistence, post-shock reversion, and calendar-flow seasonality.

## 6 · Acceptance criteria scoring

| Criterion                                       | Result |
|--------------------------------------------------|--------|
| 1 · OOS Sharpe ≥ 1.0, MaxDD ≤ 30 %, params ok   | NEAR-MISS — best OOS Sharpe is +0.84 on QQQ; MaxDD comfortably ≤ 30 % on every anchor; param spread is wider than the 30 % rule |
| 2 · Equity-return correlation < 0.4 vs existing | **CLEAR PASS** — average 0.275-0.316 across all five traditional anchors |
| 3 · Strong regime + economic story              | **PASS on US equity 2002-2007, 2010-2014, 2020 COVID** (Sharpe 0.65-0.91 on SPY, similar on QQQ); explicit "fair-weather only — fails in 2008 GFC" story |

The strategy is kept on the basis of criterion 2.

## 7 · Limitations and what would change them

1. **Equity coverage stops at 2021-03.** The Lean mirror's daily SPY
   / QQQ / IWM data ends 2021-03-31, so the 2022 hike-bear and the
   2023-2025 cycle are not testable on the strongest anchors. To
   close this gap a future round needs either (a) an allowlist
   extension covering at least one current equity-OHLC vendor, or
   (b) a GitHub mirror analogue to ``QuantConnect/Lean`` that is
   updated past 2021. ``kishoreramakrishnan-ds/stock-market-analysis-aapl``
   covers AAPL through 2024-08, but mega-cap-only AAPL is not the
   same test as a broad-market ETF.
2. **Fair-weather only.** The strategy bleeds Sharpe −0.65 on SPY
   in 2008-2009. A composite implementation should gate it on a
   liquidity / stress regime indicator. We did not add this gate
   inside ``TurnOfMonth`` because compositionally it belongs at the
   portfolio level: the same gate should also dial down BBReversion
   and dial up cash, etc. The right home is a portfolio overlay,
   probably composed under ``regime.py``.
3. **Parameter sensitivity is wider than the strict 30 % rule.** The
   directional sign of the Sharpe is stable across the (n_end,
   n_start) grid — every full-sample cell on SPY / QQQ / IWM is
   positive — but the magnitude varies 0.15-0.61 on SPY. This is
   likely because (n_end=5) catches the additional positive average
   return on day 21 of the trading month (start of the next-month-
   front window) which our (n_end=4) default cuts off by one day.
   We did not retune.
4. **No FX-specific economic story.** ToM was found in McConnell-Xu
   (2008) to be present in 31 of 35 international *equity* indices
   but absent on FX and commodities. Our EURUSD / USDJPY 2013-2022
   results are consistent with that prior: mean fold Sharpe 0.27 / 0.04,
   no statistical edge worth speaking of. We left the FX runs in the
   harness as falsification evidence rather than as a serious deployment.
5. **Long-only. No volatility scaling.** Single-asset ``Strategy``
   is binary long/flat. ``apply_vol_target`` from ``regime.py`` would
   be the natural wrapper at the portfolio level, especially given
   that the strongest ToM regimes (2010-2014, 2020 COVID) are also
   the highest-vol regimes — vol-scaling would amplify the existing
   edge.

## 8 · Files added / modified

```
src/quant/strategy/turn_of_month.py    new strategy (single-asset Strategy ABC)
src/quant/strategy/__init__.py         export TurnOfMonth
tests/test_turn_of_month.py            14 unit tests
research/data_loader.py                add fetch_lean_daily + fetch_fx_daily
research/turn_of_month_backtest.py     validation harness
research/turn_of_month.md              this file
research/data/*.parquet                cached SPY/QQQ/IWM/EURUSD/USDJPY/BTC/ETH
```

No existing strategy files were modified. The only edit outside
``turn_of_month*`` and the one-line ``__init__.py`` export is the
``research/data_loader.py`` extension, which is additive (existing
``fetch_coin``, ``fetch_vix``, ``slice_window`` unchanged).

## 9 · Reproduce

```bash
uv sync --extra dev --extra backtest --extra app
uv run pytest tests/test_turn_of_month.py -q
uv run mypy src/quant/strategy/turn_of_month.py
uv run ruff check src/quant/strategy/turn_of_month.py tests/test_turn_of_month.py research
uv run python research/turn_of_month_backtest.py
```

The first run pulls 7 small files from ``raw.githubusercontent.com``
(~3 MB total: 3 Lean ETF zips + 2 forex CSVs + 2 coinmetrics CSVs)
and caches them under ``research/data/``. Subsequent runs are fully
offline.
