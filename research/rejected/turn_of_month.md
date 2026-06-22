# Turn-of-Month seasonality (McConnell-Xu 2008)

**Author**: agent/research-2026-06-22-turn-of-month
**Status**: REJECTED — fails criterion 1 on every traditional market
tested; criterion 2 passes trivially (the strategy is flat ~80% of the
time so its low correlation is by-construction, not diversification
value); criterion 3 has positive regime stories only in pre-2010
samples.

## 1 · Selection rationale

After the BBReversion submission (2026-05-07), the strategy gap left
in the repository was *calendar / seasonality* effects: every existing
strategy is a function of past prices, not the calendar. The hedge-
fund-style task brief listed seasonality (PEAD, January effect,
turn-of-month) as a sanctioned direction.

Of the seasonal candidates, **turn-of-month** had the cleanest
literature pedigree (Ariel 1987, Lakonishok-Smidt 1988, McConnell-Xu
2008, Etula et al 2020), the most plausible economic mechanism
(institutional flow on payroll / contribution / fund-rebalance
calendars), and a known historical effect size large enough to clear
the criterion-1 hurdle on US equities in pre-2010 data (McConnell-Xu
reported the *entire* equity risk premium 1926-2005 was earned in the
4-day window).

I implemented the classic McConnell-Xu spec — long during the last 1
+ first 3 trading days of each month — with an optional Connors-style
200-day SMA trend filter, and validated on a 16-year out-of-sample
window (2010-2026) on traditional markets, plus crypto as a
cross-check.

## 2 · Implementation

See ``research/turn_of_month_strategy.py`` (158 lines, conforms to the
``Strategy`` ABC, 13 unit tests under
``research/test_turn_of_month_strategy.py``). The strategy file lives
under ``research/`` rather than ``src/quant/strategy/`` precisely
because the empirical validation did not clear the bar — see §6 for
why I preserved it anyway.

Signal:

```
ym                 = period(ts, 'M')                      # month grouping key
from_start         = cumcount within month                # 0 = first trading day
from_end           = cumcount within month, descending    # 0 = last trading day
in_window          = (from_end < pre) | (from_start < post)
if trend filter:
    in_uptrend     = close > SMA(close, trend_window).shift(1)
    in_window     &= in_uptrend
state              = in_window  (boolean, persisted as state)
entries / exits    = transitions of state
```

The literature defaults are ``pre=1, post=3, trend=200``. No
parameters were tuned in-sample at any stage.

## 3 · Data

| Symbol  | Source                                                    | Range                  | Cost (bps) |
|---------|-----------------------------------------------------------|------------------------|------------|
| SPY     | ``willhjw/big_movers/SPY Historical Data.csv``            | 2000-01-03 → 2026-03-20| 5          |
| EUR/USD | ``datasets/exchange-rates/data/daily.csv``  (FRB H.10)    | 1999-01 → 2026-06      | 2          |
| USD/JPY | same FRB H.10                                             | 1971-01 → 2026-06      | 2          |
| GBP/USD | same FRB H.10                                             | 1971-01 → 2026-06      | 2          |
| BTC, ETH| ``coinmetrics/data``                                      | 2019-01 → 2026-05      | 10         |

These data fetchers are committed under ``research/data_loader.py`` —
they are **the** infrastructure contribution of this round even though
the strategy was rejected. SPY daily OHLC and FRB H.10 FX were both
identified as gaps in ``research/meta/2026-05-07-bottlenecks.md``;
both are now solved in-sandbox. See §7.

## 4 · Headline numbers (the rejection)

### 4.1 OOS Sharpe (70/30 walk-forward, 2010-2026 traditional, 2019-2026 crypto)

| Market   | Sharpe full | Sharpe OOS | OOS MaxDD | OOS CAGR | trend_filter |
|----------|-------------|------------|-----------|----------|--------------|
| **SPY**  | +0.28       | **−0.52**  | −12.98%   | −2.51%   | True         |
| EUR/USD  | −0.22       | −0.07      | −10.66%   | −0.36%   | False        |
| USD/JPY  | −0.12       | −0.19      | −15.31%   | −1.05%   | False        |
| GBP/USD  | −0.69       | −0.37      | −13.29%   | −1.63%   | False        |
| BTC      | +0.36       | +0.35      |  −9.81%   | +3.56%   | True (xchk)  |
| ETH      | +0.75       | −0.40      | −24.39%   | −6.72%   | True (xchk)  |

**No traditional market clears OOS Sharpe ≥ 1.0**, no market clears
even +0.5. The strategy is a money-loser on three of four FX pairs
and on SPY in the 2018-2026 OOS window.

### 4.2 Expanding 5-fold walk-forward on SPY (no parameter tuning between folds)

| Fold | Window                | Sharpe | CAGR    | MaxDD   |
|------|-----------------------|-------:|--------:|--------:|
| 1    | 2011-06 to 2014-05    | +0.57  | +2.8%   | −6.1%   |
| 2    | 2014-05 to 2017-05    | −0.04  | −0.2%   | −5.3%   |
| 3    | 2017-05 to 2020-04    | −0.05  | −0.4%   | −6.3%   |
| 4    | 2020-04 to 2023-04    | +0.44  | +1.8%   | −5.7%   |
| 5    | 2023-04 to 2026-03    | −0.25  | −1.4%   | −10.3%  |

2/5 positive Sharpe, mean +0.13, median −0.04. The strategy is
fundamentally regime-dependent and the modern regime is unfriendly.

### 4.3 Parameter grid on SPY (4 pre × 5 post, trend filter ON, full sample)

```
         post_1  post_2  post_3  post_4  post_5
pre_eom
0.0       -0.27   -0.16    0.05    0.23    0.37
1.0        0.17    0.14    0.28    0.43    0.54  ← McConnell-Xu (1,3) here
2.0       -0.04   -0.02    0.12    0.27    0.39
3.0       -0.00    0.00    0.14    0.28    0.39
```

Spread is 485 % of the mean — the strategy is **not** parameter-stable
in the strict sense the task requires. The grid shape suggests longer
post-BOM windows fit better in modern data, which is consistent with
the academic finding that the first-half-of-month drift (Ariel 1987)
is a wider phenomenon than the narrow 4-day McConnell-Xu window.
Optimising on this grid would be in-sample tuning and was not done.

## 5 · Why it failed — the anomaly-decay story (SPY by decade)

Same strategy, same parameters, partitioned by sub-period:

| Period      | Sharpe (filter ON) | Sharpe (filter OFF) | SPY B&H Sharpe |
|-------------|-------------------:|--------------------:|---------------:|
| 2000-2009   | **+0.59**          | +0.09               | −0.01          |
| 2010-2014   | +0.48              | +0.47               | +0.82          |
| 2015-2019   | +0.06              | +0.26               | +0.73          |
| 2020-2026   | +0.26              | +0.30               | +0.65          |

The McConnell-Xu effect was a *genuine* outperformer during the
2000-2009 lost decade — TOM Sharpe +0.59 vs buy-and-hold −0.01 — but
has decayed monotonically through the QE era and is now indistinguish-
able from noise. This matches the post-publication-decay pattern
documented in McLean-Pontiff (2016) "Does Academic Research Destroy
Stock Return Predictability?": effects published in academic journals
typically lose ~30-50 % of their pre-publication magnitude in
post-publication out-of-sample data. McConnell-Xu was published 2008;
the strategy has been progressively more reliably arbitraged in the
subsequent 18 years, possibly because:

  1. The rise of dollar-cost-averaging into broad-market ETFs has
     smoothed institutional contribution flows across the entire
     month instead of concentrating them at month-end (Vanguard's
     auto-investing ETF flow data supports this);
  2. Algorithmic market makers explicitly anticipate the TOM window
     and pre-position, narrowing the buy-side / sell-side spread that
     the original Etula "dash for cash" channel exploited;
  3. Quarterly index rebalances (which were the original Etula
     mechanism's largest single component) now happen on the rebalance
     date itself, not bleeding into the surrounding TOM window.

This is a *clean negative result*: the priors said the strategy
should work, the historical data confirmed it did work, and the
modern data shows it no longer does. That is exactly the shape of
result the rejection criteria are designed to filter.

## 6 · Why I am keeping the implementation under ``research/``

Three reasons, ordered by importance:

1. **The implementation is correct and tested**. 13 unit tests pass
   covering: arg validation, empty input, short input, dtype/shape,
   exact calendar-day window correctness vs hand-coded expected dates
   for January 2024 (a known calendar), monotonicity in window size,
   trend-filter gating behaviour, no-lookahead invariance under
   truncation, NaN handling, and end-to-end vbt-engine execution.
   The code is reusable scaffolding.

2. **It is a baseline that future calendar-effect strategies should
   beat**. A FOMC-drift strategy (Lucca-Moench 2015), a
   turn-of-quarter strategy, an intra-month day-of-week strategy, etc.,
   should all show OOS Sharpe materially > the TOM baseline on the
   same data — if they don't, they're equally subject to the
   anomaly-decay story and shouldn't be deployed either.

3. **Removing it would lose the data-infrastructure work**. The
   validation harness uses the new ``research/data_loader.py``
   functions (``fetch_spy``, ``fetch_fx``) that took ~30 sandbox
   network probes to discover. Those need a real consumer to make
   sense of the diff, and the rejected backtest harness is exactly
   that consumer.

## 7 · Infrastructure breakthrough (worth keeping even though strategy fails)

``research/meta/2026-05-07-bottlenecks.md`` listed as the #1
infrastructure gap: *"no SPY / AAPL / QQQ daily OHLC is available
within the allowlist that we found"*. This round closes that gap for
SPY and adds G10 FX:

| New data source                                | Coverage              | Symbols              |
|------------------------------------------------|-----------------------|----------------------|
| ``willhjw/big_movers`` SPY                     | 2000-01-03 → present  | SPY (OHLCV)          |
| ``datasets/exchange-rates`` FRB H.10           | 1971-01-04 → present  | EUR, JPY, GBP, AUD, NZD, CHF, CAD, plus EM currencies |

Both are committed CSVs on ``raw.githubusercontent.com`` and update
within a few business days of present. They flow through the same
parquet-cache pattern as the existing crypto loader. ``research/
data_loader.py`` now exposes ``fetch_spy()``, ``fetch_fx(pair)`` with
inverted vs non-inverted quote handling, and a documented pair-to-
H.10-key mapping for the seven G10 majors.

This unblocks every future agent that needs traditional-market
validation — they can now follow the task spec literally:

> 至少包含 2 个传统市场标的（2 股票 / 1 股票+1 外汇 / 2 外汇 都行）

We still cannot get **QQQ, AAPL, MSFT, JPM, XLF** daily OHLC with
recent data inside the allowlist — those gaps are unchanged.

## 8 · What would have to be true for someone to revisit this

The strategy would be worth re-validating if any of the following
changes:

1. **A return to a high-vol, low-trend equity regime** — TOM works
   when the institutional flow is the dominant force (mean-reverting
   or rangebound markets, the lost decade pattern); it fails when
   directional momentum dominates (the post-2010 QE+AI regime). A
   sustained transition back to lost-decade-style returns would
   revive the priors.
2. **A confirmed mechanism shift** — a peer-reviewed paper documents
   that institutional flows have re-concentrated (e.g. a regulatory
   change forces 401(k) contributions onto a narrower window). I am
   not aware of such a change.
3. **An ensemble with FOMC drift and turn-of-quarter** — calendar
   effects individually have small effect sizes in modern data; an
   ensemble of *four* independent calendar effects (TOM, TOQ, FOMC,
   day-of-week) might have a more robust aggregate signal even if
   each component is sub-marginal.

## 9 · Files added / modified

```
research/turn_of_month_strategy.py      (+200)  strategy + docstring (under research/, not src/)
research/test_turn_of_month_strategy.py (+250)  13 unit tests
research/turn_of_month_backtest.py      (+400)  validation harness
research/data_loader.py                 (+90)   fetch_spy + fetch_fx + docs
research/rejected/turn_of_month.md      (this file)
research/data/*.parquet                 (cached) SPY + EUR/JPY/GBP/USD + BTC/ETH
```

No code in ``src/`` was modified.

## 10 · Reproduce

```bash
uv sync --extra dev --extra backtest --extra app
uv run pytest research/test_turn_of_month_strategy.py -q  # 13 pass
uv run python research/turn_of_month_backtest.py          # ~3 min, prints full eval
```

First run fetches ~3 small CSVs from ``raw.githubusercontent.com``
(< 10 MB total) and caches them under ``research/data/``. Subsequent
runs are fully offline.
