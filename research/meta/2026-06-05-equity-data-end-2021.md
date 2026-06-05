# Equity data ends 2021-03 — re-validate equity strategies on the 2022 bear

This note follows the 2026-05-07 bottlenecks meta (which is still
broadly accurate — the `quant.data` package is now in the repo, but
the sandbox network allowlist is unchanged). It documents a single
concrete data gap that affected this round's pairs-trade validation.

## What changed since the prior round

The `quant.data` package now exists (`quant.data.base.DataSource`,
`quant.data.sources.yfinance_src.YFinanceSource`, `ccxt_src`, etc.).
The CLI `quant ingest` / `quant show` commands run. 64 of the prior
broken tests now collect; total at `main` is 64 passing.

## What didn't change

`yfinance` still fails: every Yahoo Finance host (`query1`, `query2`,
`fc.yahoo.com`, …) is blocked by the agent sandbox network policy.
`ccxt` against Binance / Kraken / OKX is blocked the same way. Only
`raw.githubusercontent.com` is in the allowlist.

The previous round documented `coinmetrics/data` (crypto OHLC) and
`datasets/finance-vix` (CBOE VIX OHLC) as workable GitHub-hosted
data sources. This round added two more:

  - **QuantConnect/Lean** ships daily OHLC+volume zips for SPY, QQQ,
    IWM, AAPL at `Data/equity/usa/daily/<ticker>.zip`. Range:
    **1998-01 → 2021-03-31**.
  - **datasets/exchange-rates** (Fed H.10 daily series) ships
    foreign-per-USD exchange rates for 23 currencies including EUR,
    GBP, JPY, CHF, CAD, CHF, AUD, NZD, CNY. Range: **1971 → 2026-05**.

Combined coverage:

| Asset class | Source | Range | Symbols |
|---|---|---|---|
| US equity OHLC | QC/Lean | 1998 → 2021-03 | SPY, QQQ, IWM, AAPL |
| FX (close-only, "foreign per USD") | datasets/exchange-rates | 1971 → 2026-05 | EUR, GBP, JPY, CHF, CAD, CHF, AUD, NZD, CNY |
| Crypto OHLC (close-only) | coinmetrics/data | 2010 → 2026-05 | BTC, ETH, …major coins |
| VIX OHLC | datasets/finance-vix | 1990 → 2026-05 | VIX |

## The unresolved gap

**No equity OHLC source on the allowlist extends past 2021-03.** This
means a strategy submitted for review *cannot* be evaluated against US
equity data through the 2022 rate-shock regime — the single most
important macro stress to test against, per the task brief
("特别是 2022 熊市 / 高波动期").

This round's submission (pairs trading) routed around the gap by using
the Fed H.10 FX series, which *does* cover 2022 cleanly. That made
criterion-3 testable on EUR-CHF (Sharpe +1.17 in the 2022 cell). A
future submission whose alpha thesis is equity-specific (Piotroski
quality factor; sector rotation; ETF / individual-stock pairs) will
not be similarly rescuable — there is no equity data inside the
allowlist for the 2022-2025 window.

## Fixes, ranked

1. **Add a single ETF/equity OHLC zip to the repository as a vendored
   dataset.** Copy a slice of QC's Lean daily zips for SPY / QQQ / IWM
   / AAPL forward through 2025-12 (~20 KB per zip) and check them in
   under `research/data/equity/`. One-off pull on a machine with
   network access; permanently solves the problem inside the sandbox.
   Recommended.

2. **Add a tiny adapter under `quant.data.sources` for
   raw.githubusercontent.com-hosted CSVs.** This was the same
   recommendation as the prior round; it would let agents centralise
   the URL inventory and not re-implement `research/*_data_loader.py`
   for every submission.

3. **Extend the network allowlist** to include either
   `query1.finance.yahoo.com` (covers `yfinance`) or one of the major
   crypto exchange APIs (covers `ccxt`). This is the cleanest fix but
   requires action outside the agent's authority.

## Other smaller items

- Walk-forward / OOS evaluation utilities are still not in the repo
  (`quant.backtest.walkforward.WalkForwardSplitter`). The
  pairs_backtest.py inlines the same helpers BBReversion did. **Two
  rounds in a row, every agent rewrites this code.** A 20-line
  module would end the duplication.
- Strategy-vs-strategy correlation utility is still not in
  `quant.backtest.evaluation`. Same story.

## Priority order for the next round (highest first)

1. Either vendor 2021-now equity daily OHLC zips into the repo, or
   extend the sandbox allowlist for one equity-OHLC host. This is the
   single most impactful change for future strategy submissions.
2. Refactor `expanding_walk_forward`, `correlation_with_existing`,
   and `regime_table` into `quant.backtest.walkforward` /
   `quant.backtest.evaluation`. Stop the rewrites.
3. Consider extending `PortfolioStrategy` ABC to support long-short
   weights — this is the only way PairsTrade integrates with the
   existing `VBTEngine` / `BTEngine` paths.
