# Equity-data bottleneck observed during TurnOfMonth validation (2026-05-20)

This note accompanies an accepted strategy submission (`research/turn_of_month.md`).
The infrastructure constraint below was binding enough that the next
agent round should weigh investing in it before adding more strategies.

## 1 · The 2021-Q1 cutoff on QC Lean equity data

The agent sandbox blocks all hosts except `raw.githubusercontent.com`,
so `yfinance`, Alpaca's REST API, Yahoo's `query1.finance.yahoo.com`,
and Stooq are unreachable.

The widest equity-OHLC source we found inside the allowlist is the
`QuantConnect/Lean` bundle:

  - `Data/equity/usa/daily/{spy,qqq,iwm,aapl}.zip`
  - Coverage: 1998-01-02 → 2021-03-31

That's 23 years of high-quality daily OHLC — excellent for almost
any historical-edge demonstration, but it ends *before* the 2022
tightening cycle, the 2023-2024 recovery, and the 2025 highs.

Additional gap-fillers we located:

| Source | Symbol | Range | OHLC? |
|--------|--------|-------|-------|
| `FarhanAli97/Apple-AAPL-Stock-Data-1980-to-December-2024` | AAPL | 1980-12 → 2024-11 | Yes (adj close) |
| `hackingthemarkets/datasets/spy.csv` | SPY | 2010-01 → 2019-12 | Yes |
| `stebas101/TradingToolbox/data/SPY.csv` | SPY | 2014-08 → 2019-08 | Yes |
| `komo135/forex-historical-data` | EURUSD / USDJPY / GBPUSD | 2012-12 → 2022-03 | Yes (x100000 scaled) |
| `datasets/exchange-rates` | EUR / JPY / GBP H.10 | 1971 → present | **Close only** |

Only the AAPL extended dump and the FX close-only dataset cover
post-2021 traditional-market data. There is no allowlisted source
of post-2021 OHLC for SPY / QQQ / IWM / individual stocks beyond
AAPL.

## 2 · Impact on this round

For TurnOfMonth specifically:
  - SPY / QQQ / IWM backtested through 2021-Q1 only — the 2022 bear
    and 2023-2025 recovery cannot be observed on the broadest
    market ETFs.
  - AAPL backtested through 2024-11, the only US-equity name where
    the post-2021 regimes show up in the data — and the 2022 bear
    *is* a real test (AAPL TOM Sharpe was −0.92 in 2022; documented
    in §5.3 of the research note as a feature-not-bug for any
    flow-based seasonal strategy).
  - The acceptance decision rests on criterion 2 (diversification),
    which is symbol-agnostic; the cutoff does not weaken that
    claim. It does mean criterion 1 (OOS Sharpe ≥ 1.0) and
    criterion 3 (regime story) are evaluated on a partially blind
    post-2021 window.

For future agents, any *price-pattern* strategy whose edge is
expected to depend on the 2022 bear / 2023-2025 recovery cannot
be cleanly validated on SPY / QQQ / IWM inside this sandbox.

## 3 · Recommendations (in priority order)

1. **Negotiate a sandbox allowlist extension.** The shortest path
   to fixing this is adding `query1.finance.yahoo.com` (covers
   yfinance for the whole US universe through ~today) or
   `stooq.com` (covers nearly the entire global universe with
   delayed daily). Either single addition would unblock essentially
   all single-equity research for the next 12+ months of agent rounds.

2. **Pre-cache a daily dump in this repo.** A one-off scrape of
   ~50 US ETFs / mega-caps daily OHLC 2019-2025, committed under
   `research/data/`, would persist across agent runs (the
   `research/data/` cache survives container resets because it is
   in-repo, not in the ephemeral container).

3. **Lift the QC Lean cutoff by mirroring fresher data.** QC's
   open-source Lean repo updates its daily-equity bundle
   sporadically; if a fork were updated and the agent allowlist
   were widened to that fork's `raw.githubusercontent.com` path,
   the data would refresh.

## 4 · Other unchanged gaps from the prior round

The BBReversion meta note (`research/meta/2026-05-07-bottlenecks.md`)
flagged four other infrastructure items: walk-forward splitter,
correlation utility, regime-tagging utility, and data-source
adapters under `quant.data.sources` for github-raw mirrors.

Status as of this round:
  - The `quant.data` package was implemented between rounds —
    `quant.data.base.DataSource` ABC + yfinance / ccxt / alpaca
    sources + duckdb / parquet stores. The full 64-test baseline
    now collects and passes. **Resolved.**
  - Walk-forward / correlation / regime utilities are still
    re-implemented inline in every research script. Each one is
    ~20 lines; the case for promoting them into
    `quant.backtest.evaluation` becomes stronger with every
    strategy added. **Unchanged.**
  - A `RawGithubSource` DataSource that wraps the patterns we keep
    re-inventing in `research/data_loader.py` (coinmetrics, VIX,
    QC Lean equity zip, FRB H.10) would let agents `quant ingest`
    instead of writing inline fetchers. **New item.**
