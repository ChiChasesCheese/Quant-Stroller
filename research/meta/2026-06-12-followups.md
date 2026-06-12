# Follow-ups from VolManaged validation (2026-06-12)

This note is filed alongside an *accepted* strategy submission. The
infrastructure gaps noted previously (research/meta/2026-05-07-bottlenecks.md)
are partly closed this round; remaining gaps are listed here.

## Partly closed since last round

* **A US equity OHLC source now works.** The dataset at
  `willhjw/big_movers/main/SPY Historical Data.csv` covers SPY daily
  OHLCV 2000-06 → 2025-09 inside the `raw.githubusercontent.com`
  allowlist. Wired into `research/data_loader.fetch_spy()`. This was
  the most critical of the bottlenecks; previous note's recommendation
  to "negotiate an allowlist extension" turned out to be unnecessary
  for SPY.
* **Daily FX is now reachable.** The dataset at
  `datasets/exchange-rates/main/data/daily.csv` provides daily close
  for 22 currencies from 1971 → 2026 (FRED H.10 derived). Six pairs
  (EURUSD, GBPUSD, USDJPY, USDCAD, USDCHF, AUDUSD) are exposed via
  `data_loader.fetch_fx(symbol)`.
* **Still no SPY / QQQ / IWM daily OHLC from a single, well-maintained
  GitHub source for all major US ETFs.** willhjw covers SPY only. QQQ
  is available at `nateGeorge/simulate_leveraged_ETFs/master/eod_data/QQQ.csv`
  but the file ends in 2019 — useless for the 2022 regime test. Sector
  ETFs (XLF, XLE, XLK) are not findable in any reachable repo.

## Still open

### 1 · The `quant.data` package now exists but tests pass

The previous round's note flagged that `quant.data.*` was entirely
missing. It has since been restored (see commit `de6a929` "Fix
gitignore eating src/quant/data/ source package"). All 64 tests now
collect and pass. The `quant ingest` CLI works against the
`YFinanceSource` / `CCXTSource` adapters in principle — but
**yfinance still gets 403 from Yahoo Finance's hostnames** inside the
sandbox, so the CLI cannot be used to pull SPY in practice. Research
scripts still need to use `research/data_loader.py` until either:

  (a) `yahoo.com` (or `query1.finance.yahoo.com`) is added to the
      allowlist, OR
  (b) a new `DataSource` adapter is added that reads from
      `raw.githubusercontent.com` (so `quant ingest -s us.stock.SPY`
      finally works).

**Recommendation**: implement option (b) as a `GitHubCSVSource` data
source under `quant.data.sources.github_csv_src`. The fetcher logic
already exists in `research/data_loader.py`; lifting it into a
`DataSource` subclass is mechanical. Without that, future agents will
keep reinventing the same loader.

### 2 · Walk-forward + correlation utilities still missing from `quant.backtest`

Previous note's items 3 and 4 still hold. The harnesses for BBReversion
(2026-05) and VolManaged (this round) both implement their own
`expanding_walk_forward` and `correlation_matrix` inline. They are
20-30 lines each and trivially fold into `quant.backtest.evaluation`.

**Recommendation** (unchanged): add
  - `quant.backtest.walkforward.expanding_walk_forward_eval`
  - `quant.backtest.evaluation.correlation_matrix`
  - `quant.backtest.evaluation.regime_breakdown` (with a default
    regime dictionary including 2008 GFC, 2018 vol-spike, 2020 COVID,
    2022 hiking bear).

### 3 · No equity-OHLC universe beyond SPY

The 12 sector ETFs / 500 stocks needed for cross-sectional, pairs, or
sector-rotation strategies are still not reachable inside the sandbox.
**Recommendation**: the cleanest fix is an Alpaca data API key in the
`.env`, since Alpaca's REST endpoints would presumably be reachable
once the host is allowlisted, and they cover the full US universe
back to 2016 for free.

### 4 · 2022-style regime: shared by multiple strategies, none of the
existing tools fix it

VolManaged 2022 SPY Sharpe is −1.23 — worse than BH (−0.80) on Sharpe,
better on MaxDD (−16 % vs −25 %). BBReversion is gated out by the
trend filter throughout 2022 and contributes nothing. The trend
strategies (SmaCrossover, Donchian) take losses on whipsaws during
the early Q1-Q2 chop.

The 2022 case shares one feature: **simultaneous decline in price and
elevated-but-not-spiking vol**. Single-asset price strategies cannot
distinguish this regime from a normal correction. A cross-asset
indicator (term spread inversion, credit spread widening, dollar
strength) would. **Recommendation for a future agent round**: implement
a "macro regime" filter as a new module under `quant/strategy/regime.py`
that uses FRED inputs (terms, credit, USD index) and gates ALL existing
strategies on it. This would be the highest-value infrastructure
addition for the next round — but requires either FRED on the
allowlist or a GitHub-hosted FRED mirror.

## Priority order for the next round (highest first)

1. **`GitHubCSVSource` data source.** Mechanical lift of
   `research/data_loader.py` into a `DataSource` subclass so the
   `quant ingest` CLI works on SPY / FX / VIX. Unblocks both the
   dashboard and the Prefect flow from being purely yfinance-bound.
2. **`quant.backtest.walkforward` + `evaluation.correlation_matrix`.**
   Stops every research script from re-inventing OOS plumbing.
3. **Allowlist extension or a GitHub-FRED mirror.** Unlocks treasury
   yields and the 2022-style regime indicator.
4. **Multi-asset equity universe via Alpaca.** Unlocks pairs trading,
   sector momentum, quality factor, January-effect — the four
   strategy directions explicitly named in the task brief but
   currently blocked.
