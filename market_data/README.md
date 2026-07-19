# market_data/ — committed non-bars reference layers

**Bars are no longer committed here** (2026-07-11 migration): the daily us.stock
research baseline lives in a **gitignored local cache** (`.baseline_cache/`, override
with `QUANT_DATA_CACHE`) filled from the remote source of truth (EODHD, key in
`EODHD_API_KEY`) over the universe manifest `config/baseline_universe.yaml` — see
`quant.data.provision`. Expanding the basket = editing that yaml only. The old
committed bars had unfixable drift risk (MO / RTX spinoff pollution) and were
split-adjusted only; the cache is spinoff-correct total-return close.

What **stays committed** here (small, slow-moving, non-bars):

| Directory | Contents | Refresh |
|---|---|---|
| `macro/` | Macro level series 2004→present (yield curve `UST3M/2Y/5Y/10Y/30Y`, `VIX`, `DXY`, `HYG`/`LQD`, `SPX/EEM/EURUSD/BTC`), one CSV per series | `uv run python -m scripts.seed_macro_data` |
| `reference/` | Point-in-time S&P 500 constituents (`sp500_constituents.csv`, survivorship-free universe) + measured cost profiles (`cost_profiles.csv`) | `scripts/seed_cost_profiles.py` |
| `sentiment/` | Committed sentiment baseline | `uv run python -m scripts.seed_sentiment_data` |

## Bars: how to use the cache

```python
from quant.data.ingest import load_bars
from quant.data.storage.csv_store import CsvBarStore
df = load_bars(sym, start, end, store=CsvBarStore())   # cache-first, fetches only gaps
```

`CsvBarStore()` defaults to the resolved cache root. To (re)provision the whole
baseline: `quant.data.provision.ensure_remote_baseline()` (needs `EODHD_API_KEY`;
incremental — a covered window fetches nothing; `end` snaps to Monday UTC so
same-week re-runs make zero vendor requests). Layout is unchanged:
`<market>/<kind>/<code>/<timeframe>/bars.csv`, `ts` tz-aware UTC.

## Quality gate

Re-audit with `quant.data.quality.audit_bars` before trusting any series; never
backtest on a FAIL. **Do not commit parquet/duckdb or bars here** — binary doesn't
delta-compress in git, and bars are the vendor cache's job now. Intraday goes to
Cloudflare R2 (see `research/backlog/data.md`), not this directory.
