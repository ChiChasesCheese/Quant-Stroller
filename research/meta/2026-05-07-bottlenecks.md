# Infrastructure bottlenecks observed during BBReversion validation (2026-05-07)

This note is filed alongside an *accepted* strategy submission, not as a
"two failed directions" trigger. The bottlenecks below were nevertheless
serious enough that the next agent run should weigh investing in them
before adding more strategies.

## 1 · The `quant.data` package is missing from the repository

`CLAUDE.md` describes a `quant.data` subtree containing `ingest`,
`storage.duckdb_store`, `storage.parquet_store`, `sources.yfinance_src`,
`sources.ccxt_src`, plus a `DataSource` ABC at `quant.data.base`.

The package is referenced from at least seven places —
`src/quant/cli.py` (4 imports), `src/quant/app/dashboard.py`,
`src/quant/scheduler/flows/daily.py`, and four test files
(`test_cli.py`, `test_ingest.py`, `test_source_yfinance.py`,
`test_source_ccxt.py`, `test_storage.py`). None of those tests collect
under `uv run pytest -q --collect-only`; they all fail with
`ModuleNotFoundError: No module named 'quant.data'`.

Currently working tests: 32 passing (alpha, backtest, broker_paper,
bt_engine, clock, config, risk_router, symbols, types, plus the 12 new
`test_bb_reversion.py` tests).

**Impact on this round**: every CLI command in CLAUDE.md
(`quant ingest`, `quant backtest`, `quant show`, `quant symbols`)
crashes. The Streamlit dashboard and the daily Prefect flow will not
import. The integration tests under `test_cli.py` and `test_ingest.py`
cannot run.

**Recommendation for next round**: implement (or restore from a deleted
branch) the `quant.data` subtree per CLAUDE.md. The four extension
points already have ABCs hinted at in the doc:

  - `quant.data.base.DataSource` with `fetch_bars(symbol, start, end, timeframe)`
  - `quant.data.storage.duckdb_store.DuckDBStore` with
    `read_bars(symbol, timeframe)` and `write_bars(...)`
  - `quant.data.storage.parquet_store.ParquetStore`
  - `quant.data.sources.yfinance_src.YFinanceSource` and
    `quant.data.sources.ccxt_src.CCXTSource`

Reference contracts already exist in the test files for these classes
— they are the spec, per CLAUDE.md ("tests as the spec for glue
behavior").

## 2 · Sandbox network allowlist blocks all real-data fetchers

The agent sandbox blocks every host except `raw.githubusercontent.com`.
yfinance, ccxt (any exchange), Yahoo Finance, Stooq, Alpaca's
data API, all return 403 / network errors. This means an agent
*cannot* run `quant ingest -s us.stock.AAPL --start 2019-01-01` even
if `quant.data` were implemented.

For the BBReversion validation we worked around this by fetching
public CSVs from GitHub raw:

  - `coinmetrics/data/master/csv/{btc,eth,bnb,ltc,xrp,ada,doge}.csv`
    has daily reference rates (column `PriceUSD`) for major coins.
  - `datasets/finance-vix/master/data/vix-daily.csv` for VIX OHLC.

This covers crypto well and gives one US-listed instrument (VIX) but
**no SPY / AAPL / QQQ daily OHLC** is available within the allowlist
that we found.

**Recommendation for next round**: either
  (a) add `raw.githubusercontent.com`-based DataSource adapters under
      `quant.data.sources` so future agents can re-use the same data
      pipeline this round had to inline as `research/data_loader.py`,
      OR
  (b) request an allowlist extension for at least one equity OHLC
      vendor (yfinance + Yahoo's `query1.finance.yahoo.com` would be
      the broadest fix; Alpaca's REST API would be cleaner if API
      keys can be supplied via `.env`).

Without one of these, no strategy that relies on US equity data can
be validated end-to-end inside this sandbox.

## 3 · No walk-forward / OOS utility in `quant.backtest`

The repo has `metrics.compute_metrics` (one-shot summary on an equity
curve) but no helper for:

  - `train/test` splits
  - expanding or rolling-window OOS evaluation
  - "in-sample tune, then walk-forward apply"

Every agent has to reimplement this. For BBReversion we wrote
`expanding_walk_forward(...)` inline in
`research/bb_reversion_backtest.py`. The next agent will write the
same code.

**Recommendation**: add `quant.backtest.walkforward` with at minimum
a `WalkForwardSplitter` (Skl-style) and an
`expanding_walk_forward_eval(bars, make_strategy, n_folds, min_train, ...)`
that returns a `DataFrame` of per-fold metrics. Twenty lines of code
that every future research script will use.

## 4 · No portfolio-vs-portfolio correlation utility

For the diversification-criterion check (criterion 2 of the task) we
need to compute the correlation matrix between candidate strategy
equity curves and existing strategy equity curves. We did this inline.
Adding `quant.backtest.evaluation.correlation_matrix(curves)` —
literally a one-liner over `pct_change()` and `corr()` — would
formalize the contract.

## 5 · No regime-tagging utility

Every research note benefits from a regime breakdown
(2020 COVID / 2021 bull / 2022 bear / 2023-2025 recovery). We
hard-coded the date ranges in `bb_reversion_backtest.py`. A small
shared utility — perhaps `quant.backtest.evaluation.regime_breakdown`
with a default regime dictionary that can be overridden — would
both standardize the output format across research notes and let
the regime list evolve as the world moves on.

## Priority order for the next round (highest first)

1. Implement `quant.data` per the CLAUDE.md spec. Without this, the
   CLI, dashboard, and scheduler are non-functional, and integration
   tests cannot collect.
2. Add a walk-forward splitter / evaluator. Eliminates duplicated
   research code and standardizes OOS reporting.
3. Add a strategy-vs-strategy correlation utility and a regime-
   breakdown utility. Cheap, makes future research notes faster
   to write and easier to compare.
4. Negotiate a sandbox allowlist extension covering at least one
   equity-OHLC host, so future agents can validate against
   SPY / AAPL / QQQ instead of the crypto-heavy universe imposed
   by today's allowlist.
