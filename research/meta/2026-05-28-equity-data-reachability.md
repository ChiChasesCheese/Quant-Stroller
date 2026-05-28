# Equity-data reachability update (2026-05-28)

Filed during the pairs-trading research round (rejected; see
`research/rejected/pairs_trading.md`). Updates the data section of
`2026-05-07-bottlenecks.md`, which is now partly out of date.

## Resolved since 2026-05-07

- **`quant.data` package now present** — 64 tests collect; all `quant ...`
  CLI commands import. (Bottleneck #1 closed.)
- **Walk-forward helpers exist** — `quant.backtest.evaluation` ships
  `train_test_split`, `walk_forward`, `walk_forward_wide`. (Bottleneck #3
  largely closed.)

## New finding: one daily *equity* panel IS reachable

The 2026-05-07 note concluded "no SPY/AAPL/QQQ daily OHLC available within the
allowlist". That is too pessimistic. Reachable on `raw.githubusercontent.com`:

- **`plotly/datasets/all_stocks_5yr.csv`** — 505 S&P 500 constituents, daily
  OHLCV, **2013-02-08 → 2018-02-07** (Yahoo-sourced). Now wired as
  `research/data_loader.fetch_sp500_5yr` / `sp500_close_panel`.
- `hackingthemarkets/datasets/spy.csv` — SPY daily 2010 → 2019-12 (single name).
- `nateGeorge/simulate_leveraged_ETFs/eod_data/QQQ.csv` — QQQ daily 1999 → 2019.
- `datasets/finance-vix` — VIX daily OHLC, **maintained to present** (2026).

So traditional-market cross-sectional and pairs research IS possible — on a
2013-2018 window.

## Remaining blocker: nothing daily-equity after 2019

Everything reachable ends 2018-2020. Probed and **blocked** (proxy 403, only
github raw passes): `query1.finance.yahoo.com`, `stooq.com`, `api.github.com`,
GitHub release-asset downloads, Tiingo. Repos that *claim* recent data
(`AlanWangyl/NASDAQ_Historical_Daily_Prices_Dataset`,
`vivek-v-rao/GetPriceData`, `gargankush/marketdata_yfinance`) turn out to
commit only scripts/ticker-lists, not the CSVs — their data folders are
`.gitignore`d or generated at runtime.

**Consequence:** the mandated regime decomposition (2020-2021, 2022 bear,
2023-2025) **cannot be performed on traditional markets** with currently
reachable data. Any equity strategy this round can only be validated on
2013-2018 (which contains the Aug-2015 / Jan-2016 selloffs and Feb-2018
volmageddon — stress, but not a sustained bear).

## Highest-value unblock (unchanged priority)

Extend the sandbox allowlist to **one post-2019 daily-equity host** — Yahoo
(`query1.finance.yahoo.com`, broadest), stooq, or Alpaca REST with `.env`
keys. This single change would let future agents test the 2022 bear and 2023-25
regimes the mandate requires, instead of being capped at 2018.
