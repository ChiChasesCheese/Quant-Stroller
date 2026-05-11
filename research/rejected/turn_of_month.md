# Turn-of-Month (TOM) seasonality — REJECTED

**Date**: 2026-05-11  
**Author**: agent  
**Status**: rejected on traditional-market validation; code retained for future revisit

## What was tried

A calendar-based long-only strategy entering on the last `last_days` trading
days of each month and the first `first_days` trading days of the next,
defaulting to `(1, 3)` — the McConnell-Xu (2008) preferred window.

Implementation: `src/quant/strategy/turn_of_month.py`, tests:
`tests/test_turn_of_month.py`. Backtest driver: `research/scripts/backtest_tom.py`.

The implementation uses a Mon-Fri **calendar** business-day rank rather than
an in-data groupby rank; this matters because in-data rank silently treats
the last bar of any sliced series as "month-end", which is a real-world
lookahead bug at the right edge of a live data feed. The unit test
`test_no_lookahead_truncation_invariance` failed against the first
implementation and forced the fix.

## Markets and period

- **AAPL** daily 2013-01-01 .. 2024-11-29 (US stock, 2 999 bars)
- **EUR/USD** daily 2013-01-01 .. 2022-03-04 (FX, 2 381 bars)
- **USD/JPY** daily 2013-01-01 .. 2022-03-04 (FX, 2 381 bars)
- **GBP/USD** daily 2013-01-01 .. 2022-03-04 (FX, 2 381 bars)

Data hosted on `raw.githubusercontent.com`; yfinance / Yahoo direct API is
blocked in the sandbox environment. Fetch script:
`research/scripts/fetch_market_data.py` (cached parquet in `research/data/`).

Round-trip transaction cost: 5 bps on AAPL, 2 bps on FX (per side).

## Headline numbers (TOM(1,3), full sample with cost)

| Symbol  | n    | CAGR    | Sharpe | MaxDD   | Calmar |
|---------|------|---------|--------|---------|--------|
| AAPL    | 2999 | +4.77%  | +0.42  | -25.07% | +0.19  |
| EUR/USD | 2381 | +0.40%  | +0.13  | -7.38%  | +0.05  |
| USD/JPY | 2381 | -0.74%  | -0.18  | -17.99% | -0.04  |
| GBP/USD | 2381 | -2.35%  | -0.63  | -21.76% | -0.11  |

Baseline buy-and-hold beats TOM on AAPL by a wide margin (CAGR 24.99% vs
4.77%, Sharpe 0.94 vs 0.42). On FX, TOM beats buy-and-hold for EUR/USD only,
and only marginally.

## Walk-forward OOS

70 / 30 hold-out (TOM(1,3), realistic costs):

| Symbol  | IS Sharpe | OOS Sharpe |
|---------|-----------|------------|
| AAPL    | +0.70     | **-0.30**  |
| EUR/USD | +0.13     | +0.13      |
| USD/JPY | -0.13     | **-0.37**  |
| GBP/USD | -0.83     | -0.15      |

5-fold expanding window on AAPL — folds 1 .. 5 Sharpe:
`-0.25, +1.27, +1.28, -0.01, -0.57`. Catastrophically unstable; the two
positive folds correspond to 2018-2019 + 2020-2021, the negative folds to
2013-2017 chop and 2022+ rate-hike bear.

**Acceptance criterion 1 fails on every symbol.** Target was
OOS Sharpe ≥ 1.0 with stable parameters on at least one stock or FX.

## Parameter robustness

Nearby (last_days, first_days) values on AAPL:

| Params  | Sharpe | MaxDD   |
|---------|--------|---------|
| (0, 3)  | +0.10  | -26.5%  |
| (1, 2)  | +0.38  | -20.2%  |
| (1, 3)  | +0.42  | -25.1%  |
| (1, 4)  | +0.44  | -23.4%  |
| (2, 3)  | +0.39  | -28.0%  |
| (2, 4)  | +0.42  | -30.1%  |

Sharpe is flat-to-mildly increasing in `first_days` and indifferent to
`last_days`, suggesting the small residual signal is concentrated in the
first 3-4 days of the next month rather than at month-end. Range of Sharpe
on the parameter neighbourhood is 0.10 .. 0.44 — well within the
≤30% rule on the optimum, but the optimum itself is too low to matter.

On FX the parameter response is essentially random noise around zero.

## Regime breakdown (TOM(1,3) Sharpe)

| Regime                            | AAPL   | EUR/USD | USD/JPY | GBP/USD |
|-----------------------------------|--------|---------|---------|---------|
| 2013-2017 (low-vol expansion)     | +0.33  | +0.21   | -0.19   | -0.94   |
| 2018-2019 (vol / trade war)       | +0.87  | -0.01   | -0.24   | -0.05   |
| 2020-2021 (COVID bull)            | +1.24  | +0.25   | -0.15   | -0.24   |
| 2022+ (rate hikes / high vol)     | -0.71  | n/a     | n/a     | n/a     |

The TOM effect is **visibly present on AAPL during 2018-2021**
(Sharpe 0.87 / 1.24, MaxDD ≤ 20%) but flips sharply negative in 2022 and
beyond — which is exactly the regime the acceptance criterion most cares
about (criterion 3: "strong in 2022 bear / high-vol with clear economic
explanation"). FX shows no meaningful regime-conditional alpha.

## Correlation with existing strategies (AAPL, daily returns)

|                | tom_1_3 | sma_10_30 | sma_20_50 | sma_50_200 | buy & hold |
|----------------|---------|-----------|-----------|------------|------------|
| **tom_1_3**    | 1.00    | 0.31      | 0.33      | 0.40       | 0.46       |

On FX the cross-correlations are 0.22-0.31. The numbers look "diversifying"
but this is a structural artifact: TOM is flat ~80% of trading days, so
its daily returns are 0 most days, mechanically compressing correlation
with any always-in-market baseline. Without a positive Sharpe it provides
no real diversification benefit.

## Why it did not pass

1. **Effect has weakened post-2010.** Riepe (2001), Etula et al. (2020) and
   others have documented decay of calendar anomalies after their
   publication and after the rise of index funds / algorithmic trading.
   Our 2013-2024 window is *exactly* the post-decay regime.

2. **Single-stock TOM is structurally weaker than index TOM.** The
   classical TOM result is on broad market indices (S&P 500, MSCI),
   plausibly driven by aggregate retirement-account inflows. A single
   stock — even a mega-cap like AAPL — picks up idiosyncratic noise that
   swamps the small cross-sectional flow effect. We did not have access
   to SPY / QQQ / IWM daily OHLC data in this sandbox.

3. **FX shows almost no TOM.** Unlike equities, FX is not driven by
   monthly retirement-account cash flows; the literature evidence for
   TOM in FX is also weak (Booth-Saunders 1985 found mixed results, no
   subsequent replication has been compelling).

4. **2022-2024 rate-hike regime is hostile to long-only equity carry
   strategies.** TOM(1,3) on AAPL was -0.71 Sharpe in this period,
   exactly the opposite of criterion 3's requirement of strength in
   bear / high-vol regimes.

## Conditions under which it would be worth a re-try

- **Test on broad equity index ETFs**: SPY, QQQ, IWM, MID. The TOM
  literature focuses on indices; AAPL is a poor proxy. This requires
  unblocking yfinance, Tiingo, or a similar source in the sandbox.
- **Cross-sectional / long-short TOM**: long the index, short an equal-
  weight basket of low-flow names during the window. Removes
  idiosyncratic risk.
- **Combine with macro overlay**: only run TOM in a "loose financial
  conditions" regime (Fed funds rate stable or falling). This would
  have filtered out the 2022-2024 negative period but requires careful
  out-of-sample design to avoid in-sample selection bias.
- **Sub-day execution**: enter at the close of T-1, exit at the open of
  T+4. Some recent literature (Etula et al. 2020) finds the effect is
  more pronounced intraday than close-to-close. Requires minute bars.

## Artefacts retained

- `src/quant/strategy/turn_of_month.py` — clean, tested implementation;
  not exported from `__init__.py` to keep the public surface stable.
- `tests/test_turn_of_month.py` — 9 unit tests including a real
  lookahead reflex (truncation invariance) that caught and fixed a
  silent right-edge bug in the first impl.
- `research/scripts/fetch_market_data.py` — reusable parquet cacher for
  AAPL + 3 FX pairs from open GitHub mirrors.
- `research/scripts/backtest_tom.py` — full walk-forward + regime +
  correlation driver. The pattern is easy to adapt for the next
  candidate strategy.
- `research/results/tom_backtest.json` — raw numeric snapshot.
