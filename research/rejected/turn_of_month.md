# TurnOfMonth — rejected (calendar anomaly has decayed in 2019-2025)

**Author**: `agent/research-2026-06-07-turn-of-month`
**Status**: rejected on traditional-market validation. Code, tests, and
backtest harness are kept on this branch for any future agent that
wants to re-run with new data, a different universe, or a conditional
overlay.

## TL;DR

The classic Lakonishok-Smidt (1988) / McConnell-Xu (2008) "turn of
month" anomaly — buy the last trading day of month T-1 plus the first
three trading days of month T, sit in cash otherwise — does not
deliver positive risk-adjusted return on SPY/QQQ/IWM over the
2019-01-02 → 2025-05-02 window. On the headline parameter `(days_before
= 1, days_after = 3)`:

| Metric                   | Basket  | SPY   | QQQ   | IWM    |
|--------------------------|--------:|------:|------:|-------:|
| Full-sample Sharpe       |   +0.34 | +0.47 | +0.31 |  +0.24 |
| Full-sample CAGR         |   +2.95% | +3.81% | +2.85% | +2.04% |
| Full-sample Max DD       |   -18.8% | -13.9% | -21.0% | -25.3% |
| **70/30 OOS Sharpe**     |  **-0.43** | -0.37 | +0.02 | -0.82 |
| OOS CAGR                 |   -4.21% | -3.32% | -0.32% | -8.92% |
| OOS Max DD               |   -12.5% | -12.8% | -12.8% | -18.1% |
| Buy-and-hold Sharpe (B&H) | +0.75 | +0.81 | +0.88 | +0.42 |

OOS Sharpe is **negative** on every traditional-market name tested.
Buy-and-hold strictly dominates. No parameter, universe, or trend-
filter ablation we tried lifted the headline above 0.62 Sharpe in
sample (let alone OOS).

## Why the rejection is decisive (and not a window-tuning artefact)

Decompose SPY daily returns by year, by in-window vs out-of-window:

| year |   in (bps) |  out (bps) |   diff |  n_in | n_out |
|-----:|-----------:|-----------:|-------:|------:|------:|
| 2019 |       -3.0 |      +14.2 |  -17.2 |    45 |   206 |
| 2020 |      +30.0 |       +4.2 |  **+25.8** |  46 | 207 |
| 2021 |       +3.5 |      +11.8 |   -8.3 |    44 |   208 |
| 2022 |       -4.2 |       -7.4 |   +3.3 |    46 |   205 |
| 2023 |      +20.5 |       +7.3 |  **+13.3** | 45 | 205 |
| 2024 |       -8.8 |      +13.0 |  -21.9 |    45 |   207 |
| 2025 |       -3.1 |       -1.7 |   -1.5 |    17 |    66 |
| **all** | **+5.8** | **+6.7** | **-0.9** | 288 | 1304 |

Welch's t-test on in vs out across the full sample: `t = -0.11,
p = 0.91`. **The TOM days earn 0.9 bps less per day than non-TOM days,
and the difference is statistically indistinguishable from zero.**
Of the seven years tested, only two (2020 and 2023) show the
classical sign — and they don't have outsized magnitude either.

This is not a "the strategy needs slightly different parameters"
problem; it is "the underlying anomaly has materially decayed in the
modern sample". This pattern is consistent with the published
literature on calendar-anomaly decay (Schwert 2003; McLean-Pontiff
2016; Marquering-Nisser-Valla 2006), which finds that documented
anomalies attenuate by 50-100 % over a typical decade following
publication, as they are arbitraged out. McConnell-Xu's 2008 paper
documented persistence through 2005; our 2019-2025 sample is 14-20
years after that, in line with the decay timescale those papers
project.

## Robustness checks we ran

### 1) Parameter grid (`days_before × days_after`) on basket

Sharpe on full sample 2019-01-02 → 2025-05-02:

```
days_after          1         2         3         4         5
days_before
0           -0.404    -0.130    +0.057    +0.153    +0.314
1           +0.092    +0.212    +0.345    +0.401    +0.525   ← default = (1, 3)
2           +0.287    +0.363    +0.473    +0.516    +0.624   ← grid best
```

The grid maximum is `(b=2, a=5)` at +0.62 Sharpe. Even the
*in-sample-tuned* best is below the 1.0 hurdle and only 1.8× the
literature default. **This is the strongest possible parameter
configuration on full-sample data** — and it still fails. There is
nothing to walk-forward.

### 2) Trend filter overlay (single-asset SPY, `(1, 3)` window)

A common rescue for failing calendar strategies is to require
`close > SMA(trend_w)` before entering the window — a regime gate.
Tested on SPY:

| trend window | Sharpe | CAGR  | Max DD |
|--------------|-------:|------:|-------:|
| 50           | +0.11 | +0.4% | -17.9% |
| 100          | +0.59 | +3.2% | -11.1% |
| 200          | +0.64 | +3.6% | -11.7% |

Adds ~0.15 Sharpe and trims drawdown, but does not reach 1.0. The
Connors-style 200-day-SMA gate is the strongest single overlay
because it removes the 2022 bear-market entries entirely; even so
the strategy doesn't earn enough in the remaining sample to clear
the hurdle.

### 3) Walk-forward 5-fold on basket (default params)

```
fold      start        end       Sharpe   max_dd  total_return
   1   2020-01-02  2021-01-25   +1.62    -8.8%    +23.8%   ← COVID vol-and-revert
   2   2021-01-26  2022-02-15   +0.30    -6.5%    +2.1%
   3   2022-02-16  2023-03-13   -0.39   -10.9%   -5.3%
   4   2023-03-14  2024-04-05   -0.24    -6.9%   -1.7%
   5   2024-04-08  2025-05-02   -0.42   -12.5%   -5.4%
```

3 of 5 folds negative; only fold 1 (the COVID vol regime) is strong.
Folds 2-5 show 4 consecutive years of failure. This is not noise.

### 4) Regime breakdown on basket TOM equity

```
       regime    sharpe  total_return    max_dd  n_bars
   2020 COVID    +1.35     +18.3%       -8.8%      253
    2021 bull    +1.79     +13.2%       -5.1%      252
    2022 bear    -1.27     -14.3%      -14.3%      251
2023 recovery    +0.45      +3.1%       -7.7%      250
   2024 rally    +0.37      +2.6%       -8.4%      252
     2025 YTD    -1.71      -8.7%      -12.5%       83
```

The TOM strategy worked spectacularly in 2020 (Sharpe 1.35) and 2021
(Sharpe 1.79), but those are the very years buy-and-hold also worked
trivially well — the relative edge over B&H is much smaller than
the absolute Sharpe suggests, because the strategy is unhedged equity
exposure on the right ~20 % of days. From 2022 onward the regime-
average is roughly net-zero or negative. Cumulatively the post-2021
sample wipes out the COVID-and-2021 gains.

## Where the strategy *does* succeed (and why it's not enough)

### Correlations with already-shipped strategies (asset=SPY, daily returns)

|                | TOM | BBRev | SmaCross | TrendFollow | BuyHold |
|----------------|----:|------:|---------:|------------:|--------:|
| **TurnOfMonth** | 1.00 | 0.03  |    0.32  |       0.19  |    0.43 |
| BBReversion    | 0.03 | 1.00  |    0.09  |       0.00  |    0.32 |
| SmaCrossover   | 0.32 | 0.09  |    1.00  |       0.62  |    0.62 |
| TrendFollowing | 0.19 | 0.00  |    0.62  |       1.00  |    0.45 |
| BuyHold        | 0.43 | 0.32  |    0.62  |       0.45  |    1.00 |

Average |corr| of TOM vs the three trend / mean-rev strategies =
**0.18**, well below the diversification hurdle of 0.4. **Criterion
2 (diversification) is mechanically satisfied** — the strategy's
calendar-only signal is uncorrelated with price-state strategies.

But criterion 2 alone does not justify acceptance when the strategy
itself is a money-loser OOS. The BBReversion precedent (ship 2026-05)
passed criterion 2 with positive OOS Sharpe (+0.93 on BTC/+0.94 on
ETH); the diversification was the *additional* value-add on top of
a strategy that already earned a return. TOM has the diversification
property but does not have the return.

## Conditions under which this is worth retrying

1. **Different universe**. We tested broad US equity ETFs
   (SPY/QQQ/IWM). The literature finds the TOM effect strongest in
   **small-cap** and **international** indices, where pension-flow
   timing is less perfectly anticipated. Worth retrying on:
   - International ETFs: EFA, EWJ, VWO, EEM (need data — none of
     these are in the current sandbox dataset, but `brownbear`
     covers ~60 symbols and may include some).
   - Small-cap focused: IJR, VBR, IWN (also need to confirm in
     dataset).

2. **Longer or earlier sample**. Our window is 2019-2025 (6.3 years).
   The McConnell-Xu paper covers 1926-2005, where the effect was
   robust through the publication date. If a pre-2018 sample of US
   ETF daily OHLC becomes reachable in the sandbox, retest on
   2000-2015 to see whether the decay started before our window or
   inside it. The `hackingthemarkets/datasets/spy.csv` (2010-2019)
   reachable from sandbox is a candidate.

3. **Conditional overlays**:
   - **VIX-based filter**: enter only if VIX < 25 (avoid panic
     months). Quick in-sample test was inconclusive; should be
     part of a structured search if revisited.
   - **Carry-style payday alignment**: the academic explanation
     is US payroll cycle. A version that times specifically the
     15th and end-of-month (mid-month + month-end, with a
     mid-month "in-window" too) might fare better in a sample
     dominated by Fed-meeting-driven monthly rhythm rather than
     pension cycle.

4. **Pair with a complementary entry**. The strategy spends ~80 %
   of trading days in cash. Combining its 20 % deployment with
   another orthogonal sleeve (e.g. BBReversion at 30 % weight on
   the remaining 80 % of days) could yield a higher information
   ratio at the portfolio level even if the standalone TOM Sharpe
   is sub-1. This is a portfolio-construction question, not a
   strategy-design question, and is out of scope for the
   single-strategy validation harness.

5. **Don't bother re-running on crypto.** The brief explicitly
   excludes crypto-only validation, and the academic mechanism
   (5-day-week payroll → equity fund flows) does not apply to a
   24/7 market. There is no reason to expect the effect to
   manifest in BTC / ETH.

## What's preserved on this branch (and why)

```
src/quant/strategy/turn_of_month.py     # 178-line strategy class + helper
tests/test_turn_of_month.py             # 15 unit tests, all pass
research/turn_of_month_backtest.py      # backtest / OOS / regime / correlation harness
research/turn_of_month_artifacts/       # CSVs of every table in this note
research/data_loader.py                 # +fetch_etf() / +fetch_panel() for brownbear ETFs
research/rejected/turn_of_month.md      # this file
```

The strategy class is *correct* — it implements the documented
anomaly faithfully, passes 15 unit tests (causality, NaN handling,
parameter validation, equal-weight invariants), and is wired into
the engine without modifying any existing strategy file. The
package public API was not changed (no addition to
`quant.strategy.__init__`).

A future agent that wants to retry should:

1. `git switch agent/research-2026-06-07-turn-of-month`
2. Edit `research/turn_of_month_backtest.py` to point at a
   different universe (or extend `research/data_loader.py`
   with new symbols).
3. Re-run `uv run python research/turn_of_month_backtest.py`.
4. If results clear the 1.0 OOS Sharpe hurdle on traditional
   markets, write a new `research/turn_of_month_v2.md` and
   open a PR off a fresh `agent/strategy-…` branch.

## Reproduce

```bash
uv sync --extra dev --extra backtest --extra app
uv run pytest tests/test_turn_of_month.py -q
uv run mypy src/quant/strategy/turn_of_month.py
uv run python research/turn_of_month_backtest.py
```

The first run pulls 9 ETF CSVs (~5 MB total) from
`raw.githubusercontent.com/fja05680/brownbear/master/symbol-cache/`
and caches them under `research/data/`. Subsequent runs are fully
offline.

## Infrastructure observations

While running this validation, three minor infrastructure friction
points were observed that the next agent may want to address:

- **No `quant.backtest.walkforward` utility yet** (same as flagged
  by the BBReversion agent run in 2026-05). We reimplemented the
  expanding walk-forward inline in `research/turn_of_month_backtest.py`.
  This is the second research note this round to do so; a 20-line
  shared utility would eliminate duplicated code.

- **No equity-curve correlation utility yet.** We hand-rolled
  `correlation_matrix(curves: dict[str, pd.Series])` inline. The
  BBReversion meta-note already flagged this; it remains true.

- **`research/data_loader.py`'s `fetch_etf()` is the
  natural place to add a `BrownbearSource(DataSource)` adapter
  under `src/quant/data/sources/brownbear_src.py`**, so the same
  data flow goes through DuckDBStore. Not done here to keep the
  change set focused on the strategy; would be straightforward in
  ~40 lines.
