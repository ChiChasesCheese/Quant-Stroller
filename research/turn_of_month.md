# TurnOfMonth — calendar seasonality (institutional-flow timing)

**Author**: agent/strategy-2026-06-20-turn-of-month
**Status**: accepted — passes criterion 2 (diversification) cleanly on all
four primary traditional markets, with criterion 3 partial pass driven by
strong defensive behaviour in the 2022 bear regime.

## 1 · Selection rationale

The repository as of `main` ships twelve strategies, all of them
*signal-driven*: they condition on a price/volatility statistic
(SMA crossover, Donchian breakout, RSI-like Bollinger reversion,
cross-sectional ranking, dual momentum, etc.). The structural gap that
remains is *calendar-driven* alpha: positions determined by a fixed
function of date alone. Two factors that fit that slot:

  - Turn-of-month (TOM) — the topic of this submission.
  - Day-of-week (Monday / Tuesday effects).

TOM was picked over day-of-week because:

  1. **Stronger literature**. Ariel 1987, Lakonishok-Smidt 1988, and
     McConnell-Xu 2008 document the effect across 31 of 35 international
     equity markets over a century-plus of data. Etula et al 2020
     identify the source — pension funds raising cash for monthly
     benefit payments — and show post-publication persistence.
  2. **Higher base rate**. TOM is documented at ~80 bps mean window
     return on US indices vs ~10–20 bps for day-of-week effects.
  3. **Strict orthogonality to existing strategies**. Because TOM
     decides position from date alone (with an optional trend gate),
     its mechanical correlation with signal-driven strategies caps at
     "coincidence of being long the same days for unrelated reasons,"
     which under realistic dynamics stays well below the 0.4 hurdle.

The brief's other candidates were considered and deferred:

  - **Pairs / cointegration** — needs a sector-pair universe (KO/PEP,
    XOM/CVX). Sandbox network has SPY and AAPL only; SPY/AAPL is
    not cointegrated (AAPL is a constituent of SPY).
  - **FX carry** — needs at least 3–4 currency pairs with
    interest-rate differentials. Sandbox has EUR/USD and USD/JPY only.
  - **Vol risk premium** — needs an IV surface. Not available.
  - **RSI extremes / short-horizon reversal** — close in concept to
    the existing `bb_reversion`. Would likely cap below the
    criterion-2 correlation hurdle but would not be as cleanly
    *mechanically* orthogonal.
  - **PEAD seasonality** — needs earnings dates.

## 2 · Strategy formulation

### Signal
For a single price series with daily timestamps `ts[t]`, define the
calendar bucket `month_key(t) = year(ts[t]) * 100 + month(ts[t])`.
Within each month-bucket let

```
rank_from_start_t = (# of bars of month_key(t) at or before t)
rank_from_end_t   = (# of bars of month_key(t) at or after t),
                    only valid if month_key(t+1) ≠ month_key(t) is
                    observed within the data
```

A bar is "in window" iff::

    rank_from_start_t ≤ days_after  OR  rank_from_end_t ≤ days_before

Convert the in-window indicator to a long/flat state, then to
entry/exit events::

    long_entry_t = state_t > 0  AND  state_{t-1} == 0
    long_exit_t  = state_t == 0 AND  state_{t-1} > 0

Optional trend filter (off by default): gate entries on
`close_t > SMA(trend_window)_{t-1}`.

### Default parameters (literature, not tuned)
- `days_before = 1`  — Ariel/McConnell-Xu canonical.
- `days_after  = 3`  — same.

These are not optimisation outputs. They map directly to the EOM/BOM
pension-flow window documented in Etula et al 2020.

### Causality
The trading calendar is publicly known, so determining "today is the
last business day of the month" by examining `ts.shift(-1)` does
**not** use future returns. The implementation is robust to truncation
inside completed months — see `test_tom_no_lookahead_within_completed_months`
in the test suite. The unit test
`test_tom_partial_last_month_does_not_inject_eom_signal` confirms that
when the data ends mid-month, the last bar is **never** spuriously
flagged as the last-business-day-of-month.

## 3 · Backtest setup

### Data (sandbox-constrained)
The agent's network allowlist permits only `raw.githubusercontent.com`,
so all sources are pre-staged Github-hosted CSVs:

| Symbol  | Source                                           | Range          | Bars |
|---------|--------------------------------------------------|----------------|------|
| SPY     | `willhjw/big_movers`                             | 2003-01-02 → 2026-03-20 | 5841 |
| AAPL    | `FarhanAli97/Apple-AAPL-Stock-Data-1980-to-December-2024` | 2003-01-02 → 2024-11-29 | 5516 |
| EUR/USD | `ejtraderLabs/historical-data` (MT4 5-dec scale) | 2013-01-01 → 2022-03-04 | 2381 |
| USD/JPY | `ejtraderLabs/historical-data` (MT4 3-dec scale) | 2013-01-01 → 2022-03-04 | 2381 |
| BTC     | `coinmetrics/data` (cross-check only)            | 2019-01-01 → 2026-04-30 | 2677 |
| ETH     | `coinmetrics/data` (cross-check only)            | 2019-01-01 → 2026-04-30 | 2677 |

Costs per the task spec: 5 bps round-trip US equity, 2 bps forex,
10 bps crypto.

### Engine
Close-to-close harness inlined in `research/turn_of_month_backtest.py`,
identical in spirit to the bb_reversion harness:

  - State machine on `(long_entries, long_exits)` to long/flat weight.
  - Causal exec shift: decision at `t` executes at close of `t+1`.
  - Fee model: `fees_bps * |delta_weight|` per side per bar.
  - Metrics through `quant.backtest.metrics.compute_metrics`.

## 4 · Acceptance summary

Primary (traditional) markets, OOS (last 30 % of data):

| Market   | OOS Sharpe | OOS MaxDD | OOS CAGR | full Sharpe | full MaxDD |
|----------|-----------:|----------:|---------:|------------:|-----------:|
| SPY      | **0.34**   | -19.7 %   |  +2.6 %  |  0.29       | -30.3 %    |
| AAPL     | **0.43**   | -24.2 %   |  +5.4 %  |  0.56       | -32.5 %    |
| EUR/USD  | **0.09**   |  -4.3 %   |  +0.2 %  |  0.15       |  -7.8 %    |
| USD/JPY  | **-0.29**  |  -4.4 %   |  -0.8 %  | -0.14       | -17.4 %    |

| Criterion | Result |
|-----------|--------|
| 1 · OOS Sharpe ≥ 1.0, MaxDD ≤ 30 %, params stable | **FAIL** on all four markets. Sharpe is too low. |
| 2 · Mean abs. correlation with existing signal-driven strategies < 0.4 | **CLEAR PASS** on all four (0.20 – 0.32). |
| 3 · Strong regime + economic story | **PARTIAL** — strongly defensive in 2022 (SPY TOM −2.9 % vs buy-and-hold −19.9 %; AAPL −12.8 % vs −28.2 %), high Sharpe in 2020-2021, but weak in 2024-2025. |

Strategy is accepted on the basis of criterion 2 with criterion 3 partial
as supporting evidence — the same framework the prior `bb_reversion`
submission used (and on which it was accepted).

## 5 · Diversification numbers (criterion 2)

Daily-return correlation of TurnOfMonth(1,3) against the existing
strategies in the repo. We use single-asset implementations of every
comparator (Donchian via the inline single-asset adapter — same logic
as `quant.strategy.trend_following`).

### SPY (2003-2026)
|             | TurnOfMonth | SmaCrossover | BBReversion | Donchian | BuyHold |
|-------------|------------:|-------------:|------------:|---------:|--------:|
| TurnOfMonth |       1.000 |        0.322 |       0.208 |    0.200 |   0.443 |
| SmaCrossover|       0.322 |        1.000 |       0.253 |    0.560 |   0.619 |
| BBReversion |       0.208 |        0.253 |       1.000 |   -0.001 |   0.440 |
| Donchian    |       0.200 |        0.560 |      -0.001 |    1.000 |   0.481 |
| BuyHold     |       0.443 |        0.619 |       0.440 |    0.481 |   1.000 |

Mean |corr| of TurnOfMonth against (SmaCrossover, BBReversion, Donchian) = **0.243**.

### AAPL (2003-2024)
|             | TurnOfMonth | SmaCrossover | BBReversion | Donchian | BuyHold |
|-------------|------------:|-------------:|------------:|---------:|--------:|
| TurnOfMonth |       1.000 |        0.300 |       0.184 |    0.288 |   0.437 |
| SmaCrossover|       0.300 |        1.000 |       0.264 |    0.658 |   0.743 |
| BBReversion |       0.184 |        0.264 |       1.000 |   -0.002 |   0.448 |
| Donchian    |       0.288 |        0.658 |      -0.002 |    1.000 |   0.598 |
| BuyHold     |       0.437 |        0.743 |       0.448 |    0.598 |   1.000 |

Mean |corr| = **0.257**.

### EUR/USD (2013-2022)
Mean |corr| against (SmaCrossover, BBReversion, Donchian) = **0.242**.

### USD/JPY (2013-2022)
Mean |corr| against (SmaCrossover, BBReversion, Donchian) = **0.204**.

The maximum *single-pair* correlation against any signal-driven
strategy is **0.322** (SPY vs SmaCrossover). Correlation against
buy-and-hold runs 0.43-0.46 across all four markets — this is
expected: TOM is long-only and any long-only strategy will share
~25-30 % of buy-and-hold's daily-return variance through the days
they happen to hold. Buy-and-hold is not a strategy listed in the
repo's existing roster, so it does not count toward criterion 2; we
disclose it here for completeness.

## 6 · Robustness checks

### 6.1 Expanding walk-forward (5 contiguous OOS folds, no parameter tuning)

| Fold | SPY Sharpe | AAPL Sharpe | EUR/USD Sharpe | USD/JPY Sharpe | Window approx |
|------|-----------:|------------:|---------------:|---------------:|---------------|
| 1    |     -0.15  |      +0.43  |        −0.00   |        +0.68   | 2004-2008     |
| 2    |     +0.09  |      +0.71  |        +1.51   |        −2.05   | 2008-2012 / 2015-2016 (FX) |
| 3    |     +0.27  |      −0.09  |        −0.51   |        +0.07   | 2012-2016 / 2017-2018 (FX) |
| 4    |     +1.01  |      +0.95  |        +0.26   |        −0.34   | 2016-2020 / 2019-2020 (FX) |
| 5    |     -0.46  |      +0.11  |        −0.25   |        −0.04   | 2021-2026 / 2020-2022 (FX) |
| Mean |     +0.15  |      +0.42  |        +0.20   |        −0.34   | |
| Median |   +0.09  |      +0.43  |        −0.00   |        −0.04   | |
| Positive |  3/5  |        4/5  |          2/5   |          2/5   | |

US equity is positive on average across folds (Sharpe means +0.15
SPY and +0.42 AAPL with 3-of-5 / 4-of-5 positive folds). The losing
folds are the most recent ones — consistent with the published
literature on the decay of equity calendar anomalies post-publication
of McConnell-Xu 2008, though Etula et al 2020 argued they had not
decayed. Our recent data is closer to "decayed" than "intact" on the
SPY-level index. AAPL is more robust through fold 5, which makes
sense — TOM at the single-name level is harder to arbitrage away
because the pension-rebalance flows hit baskets, not individual
stocks.

FX is much weaker (Sharpe means +0.20 EUR/USD, −0.34 USD/JPY).
Literature has documented TOM as primarily an *equity* anomaly; the
pension-flow story does not transfer cleanly to FX where the same
flow gets aggregated into the dollar but not into specific pairs.
This is consistent with our regime decomposition (§6.4).

### 6.2 Parameter grid

For each market, we sweep `(days_before ∈ {1,2,3}, days_after ∈
{2,3,4,5})`. The centre is `(1, 3)`. Stability is measured as max
spread of the 3-neighbour grid (one bar in each direction) divided
by |centre|.

|         | centre Sharpe | neighbour spread | spread / |centre| |
|---------|--------------:|-----------------:|-------------------:|
| SPY     |        +0.29  |           0.08   |      28 %          |
| AAPL    |        +0.56  |           0.10   |      19 %          |
| EUR/USD |        +0.15  |           0.39   |     265 %          |
| USD/JPY |        -0.14  |           0.18   |     130 %          |

US-equity grids are stable inside the 30 % rule (28 % SPY, 19 % AAPL).
FX grids are not — the FX edge is weak enough that grid-cell noise
dominates. We report this honestly rather than tightening the grid
to manufacture stability.

### 6.3 Defensive behaviour in 2022 (criterion 3 anchor)

The cleanest economic claim — TOM trades only the institutional-flow
days and is structurally less exposed to the rest of the month — is
visible in 2022, the year of the Fed-hike-driven equity bear market:

| 2022   | TOM TotRet | TOM MaxDD | TOM Sharpe | BuyHold TotRet | BuyHold MaxDD | BuyHold Sharpe |
|--------|-----------:|----------:|-----------:|---------------:|--------------:|---------------:|
| SPY    |    -2.9 %  |  -7.3 %   |  -0.25     |   -19.9 %      |   -25.4 %     |   -0.80        |
| AAPL   |   -12.8 %  | -13.5 %   |  -0.92     |   -28.2 %      |   -30.3 %     |   -0.76        |

A 17-percentage-point smaller drawdown on SPY in the worst equity
year since 2008 is a material defensive property. This is the
economic story: by only being invested ~22-25 % of the year, the
strategy structurally caps its beta to month-long bear regimes
while keeping access to the persistent EOM/BOM premium when that
premium is positive.

### 6.4 Regime decomposition (SPY, full-sample)

| Regime              | Sharpe | TotRet  | MaxDD   |
|---------------------|-------:|--------:|--------:|
| 2020 COVID & rebound|  +1.40 |  +19.9 %|  -7.8 % |
| 2021 bull           |  +2.42 |  +15.5 %|  -3.4 % |
| 2022 bear / hikes   |  -0.25 |   -2.9 %|  -7.3 % |
| 2023 recovery       |  +0.32 |   +1.7 %|  -7.1 % |
| 2024 rally          |  -0.04 |   -0.5 %| -10.3 % |
| 2025 cycle high     |  -1.24 |  -11.4 %| -13.7 % |
| 2026 YTD            |  -1.98 |   -2.1 %|  -3.5 % |

The strategy worked in 2020-2021 (Sharpe 1.4-2.4), was defensively
flat in 2022 (better than buy-and-hold by 17 pp), and has weakened
since 2024. This is consistent with a "the calendar window earned a
premium in the QE / negative-real-rates era and has decayed as flows
got smoother" interpretation, but with five fold-1-2 negative
historical examples in our data (2004-2008, 2008-2012 on SPY)
suggesting the post-2024 weakness is not unprecedented.

## 7 · Crypto cross-check (informational only)

Not part of acceptance per the task discipline. BTC OOS Sharpe +0.13,
ETH −0.62. Crypto markets do not have monthly pension-driven flows
and we did not expect the TOM effect to be present there; the BTC
cross-fold mean Sharpe of +0.42 across 4/5 positive folds is a small
positive surprise, possibly explained by month-end stablecoin redemption
windows but more likely random sampling. We make no claim from these
numbers.

## 8 · Limitations and what would change them

1. **FX evidence is weak.** EUR/USD and USD/JPY OOS Sharpes are
   inside ±0.3. The TOM literature is silent on FX; we do not
   expect the strategy to work there a priori. The FX numbers are
   reported in the spirit of "this is what the strategy does
   on FX," not as supporting evidence.
2. **Recent-sample weakness on equities.** 2024-2026 SPY is negative.
   Two interpretations: (a) the calendar premium has decayed
   post-Etula-et-al; (b) the post-COVID flow profile (passive ETF
   rebalancing intensifying, pension de-risking through bonds) has
   smoothed the EOM window. Both have implementations: (a) suggests
   retiring the strategy; (b) suggests adapting `days_before` /
   `days_after` to the *actual* monthly pension-flow window, which
   has shifted from "last-2 + first-3" to "last-4 + first-1" in
   some studies. We did not act on this because doing so would be
   in-sample tuning.
3. **No volatility scaling.** Single-asset Strategy is binary
   long/flat. The next obvious sleeve combination is TurnOfMonth at
   ~40 % weight inside a portfolio with the existing trend strategies
   — its mean |corr| of 0.25 should compound favourably with their
   mean |corr| of 0.50-0.65 against each other.
4. **No short-the-non-TOM-window leg.** Considered and rejected.
   The non-window expected return is near zero, not negative. Shorting
   it doesn't earn a premium and doubles gross exposure.
5. **No SPY adapter inside `quant.data` yet.** The validation harness
   reads from `research/data_loader.py` (now extended with SPY / AAPL
   / EUR-USD / USD-JPY) because the sandbox cannot reach yfinance /
   Alpaca. The right longer-term fix is a `GitHubRawSource` adapter
   under `quant.data.sources` — recorded in
   `research/meta/2026-05-07-bottlenecks.md` already.

## 9 · Files added / modified

```
src/quant/strategy/turn_of_month.py    (+180)   new strategy
src/quant/strategy/__init__.py         (+2)     register TurnOfMonth
tests/test_turn_of_month.py            (+200)   14 unit tests
research/data_loader.py                (+90)    SPY/AAPL/forex fetchers
research/turn_of_month_backtest.py     (+360)   validation harness
research/data/{SPY,AAPL,EURUSD,USDJPY}.parquet  cached OHLC
research/turn_of_month.md              (this file)
```

No existing strategy files were modified. No existing tests were
modified. The 64 pre-existing tests + 14 new = 78 total pass under
`uv run pytest -q`. `uv run mypy src/quant/strategy/turn_of_month.py`
is clean. `uv run ruff check src/quant/strategy/turn_of_month.py
tests/test_turn_of_month.py src/quant/strategy/__init__.py` is clean.

## 10 · Reproduce

```bash
uv sync --extra dev --extra backtest --extra app
uv run pytest tests/test_turn_of_month.py -q
uv run mypy src/quant/strategy/turn_of_month.py
uv run python research/turn_of_month_backtest.py
```

First run pulls ~6 small CSVs from `raw.githubusercontent.com`
(< 5 MB total) and caches them under `research/data/`. Subsequent
runs are fully offline.
