# Infrastructure ask: a real pair-trade universe (2026-06-23)

This note is filed alongside a *rejected* strategy submission
(`research/rejected/pairs_trading.md`). The rejection is not because the
strategy idea is unsound — single-pair Sharpe ≈ 0 with strongly
negative correlation against the existing repo is exactly the
Gatev-Goetzmann-Rouwenhorst (2006) result on US ETF pairs — but
because criterion 1 (OOS Sharpe ≥ 1.0) requires a *diversified
portfolio* of pairs, not one or two. The sandbox cannot supply that
universe.

## 1 · What the sandbox actually has

Within `raw.githubusercontent.com` (the only host on the egress
allowlist), the discoverable US-equity daily OHLCV sources are:

| Source                                       | Coverage              | Tickers                |
|----------------------------------------------|-----------------------|------------------------|
| `QuantConnect/Lean/Data/equity/usa/daily/*.zip` | 1998-03 → 2021-03    | **SPY, QQQ, IWM, AAPL** (XLF, XLE, XLK, MSFT, JPM all 404) |
| `datasets/finance-vix/master/data/vix-daily.csv` | 1990 → present      | VIX only               |
| `plotly/datasets/finance-charts-apple.csv`   | 2015-02 → 2017-02     | AAPL only (too short)  |
| `datasets/s-and-p-500/master/data/data.csv`  | 1871 → present (monthly) | SP500 only (monthly, useless for pair trading) |

That is **4 names** with daily OHLCV: SPY, QQQ, IWM, AAPL. From these
we can form at most C(4, 2) = 6 pairs. The pair-trading literature
needs ~30+ pairs to clear Sharpe 1.0 on a diversified portfolio. We
are short by an order of magnitude.

Lean's FX dataset (`Data/forex/oanda/daily/`) is similarly thin: only
**EUR/USD and GBP/USD** are present (USD/JPY, AUD/USD, USD/CAD all
404). Both end 2018-12. That gives 1 pair (EUR/USD-GBP/USD), again
short of the universe a diversified FX pair portfolio needs.

## 2 · 2022-2025 is missing entirely

Both Lean daily zips end in 2021-Q1. The task brief calls out
"2022 (加息熊市)" and "2023-2025" as required regime windows. We can
satisfy the *structural* regime question with 1998-2021 (it contains
the dot-com bust, the GFC, the 2010s ZIRP bull, and COVID, which is a
richer regime tapestry than 2020-2025), but we cannot answer
"how would this strategy have performed under the 2022 Fed-tightening
bear specifically" without data that does not exist in this sandbox.

## 3 · Recommended allowlist extensions (priority ranked)

In rough order of "expected breadth of strategies it unlocks":

1. `query1.finance.yahoo.com` and `query2.finance.yahoo.com`
   — yfinance backend. This single host opens up the *entire*
   US-equity universe through 2025. **Highest priority.**
2. `data.alpaca.markets` and `paper-api.alpaca.markets` — the project
   already has an Alpaca adapter (`src/quant/data/sources/alpaca_src.py`)
   but it cannot reach the API. Adding the host plus user-supplied API
   keys via `.env` would also unlock the live-trading path.
3. `stooq.com` — Polish-licensed free daily OHLC; covers global equity
   + FX through present. No API key required.
4. `api.tiingo.com` — clean US-equity + FX + crypto API. Has a free
   tier sufficient for backtesting.
5. `coinmetrics.io` (CSV mirror outside the GitHub fallback already in
   use) — would give the full coverage of cryptocurrency reference
   rates.

A *single* approval of (1) or (2) is enough to graduate this sandbox
from "rebuilds the same 4 tickers' worth of strategies" to "tests
arbitrary new strategies on the actual investable universe".

## 4 · Workarounds within the current allowlist

If extending the allowlist is not on the table, the credible next
strategies that **don't** need a broad universe are:

- **Mean-reversion variants on AAPL** — a single-asset target where
  the Lean data covers 1998-2021.
- **VIX term-structure / spot-vol-of-vol** with `datasets/finance-vix`
  — single-asset volatility-risk-premium logic.
- **Crypto-only** strategies (already covered by coinmetrics in this
  sandbox). These cannot fulfill the brief's traditional-market
  primary-validation rule, but can be filed as
  `research/rejected/<name>.md` with the data limitation disclosed.

## 5 · State of the repository after this run

```
new files
---------
src/quant/strategy/pairs_trading.py          (367 lines)
src/quant/backtest/pairs_engine.py           (160 lines)
tests/test_pairs_trading.py                  (370 lines, 27 tests, all passing)
research/pairs_trading_backtest.py           (end-to-end runner)
research/rejected/pairs_trading.md           (this run's research note)
research/meta/2026-06-23-pair-universe.md    (this file)

modified
--------
research/data_loader.py                      (+ fetch_lean_equity, fetch_lean_forex)
pyproject.toml + uv.lock                     (+ statsmodels for ADF in the runner)

test count: 64 → 91 (passing)
```

This branch is `agent/research-2026-06-23-pairs-trading`. It will be
pushed but not opened as a PR, per the rejected-direction rule in the
task brief.
