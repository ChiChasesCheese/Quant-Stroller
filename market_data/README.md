# market_data/ — committed daily baseline

Prerequisite dataset every agent inherits from `main`. **Read it first; only fetch what your task needs.**

## Layout
`<market>/<kind>/<code>/<timeframe>/bars.csv` — e.g. `us/stock/AAPL/1d/bars.csv`.
Columns: `ts,open,high,low,close,volume`. `ts` is tz-aware UTC, floored to the
trading-date midnight (so it keys identically across data sources). Append-only +
deduped, so git packfiles delta-compress the history tightly.

## How to use it
```python
from quant.data.ingest import load_bars
from quant.data.storage.csv_store import CsvBarStore
df = load_bars(sym, start, end, store=CsvBarStore())   # cache-first, fetches only gaps
```

## Quality gate
Every series here passed `quant.data.quality.audit_bars` (schema/OHLC/sample-size/
calendar/staleness/outliers/freshness). Re-audit before trusting; never backtest on
a series with a FAIL.

## Refresh / extend
```bash
uv run python -m scripts.seed_market_data            # refresh core universe (incremental)
uv run python -m scripts.seed_market_data AAPL MSFT  # specific tickers
```

Current baseline: 25 US equity/ETF symbols, daily, 2004→present (real listing dates).
**Do not commit parquet/duckdb here** — binary doesn't delta-compress in git. Intraday
goes to Cloudflare R2 (see `research/BACKLOG.md` 基础设施 TODO), not this directory.
