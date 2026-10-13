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
| `macro/` | Macro level series, one CSV + `.meta.json` fetch envelope per series: yield curve `UST3M/2Y/5Y/10Y/30Y`, policy/funding rates (`EFFR`/`SOFR`/`IORB`/`SR_*`), central-bank balance sheets + money supply (`FED_WALCL`/`ECB_ASSETS`/`BOJ_ASSETS`/`M2_*`), credit (`HY_OAS`/`IG_OAS`, `HYG`/`LQD`), vol (`VIX*`/`VVIX`/`MOVE`/`DVOL_*`), `DXY`, `SPX/EEM/EURUSD/USDJPY/USDCNY`, crypto (`BTC`/`ETH`, OKX OI, stablecoin mcap) | `uv run python -m scripts.seed_macro_data` |
| `reference/` | Point-in-time S&P 500 constituents (`sp500_constituents.csv`, survivorship-free universe), measured cost profiles (`cost_profiles.csv`), US shares outstanding + GICS sector (`us_static_shares_gics.csv`, F1 size/sector exposures) | `scripts/seed_cost_profiles.py` (re-measures and prints drift; the CSV is edited deliberately); `scripts/seed_us_static_reference.py` |
| `sentiment/` | Committed sentiment baseline (`CRYPTO_FNG` fear & greed) | `uv run python -m scripts.seed_sentiment_data` |
| `factors/` | Factor-return series (`date,ret`, one CSV + `.meta.json` per factor) in one `FactorReturnStore`: Ken French US (`SMB/HML/RMW/CMA/MOM`, `*_HL` deciles) + self-built `CN_*` / `CNIDX_*` / `FX_*` / `CRYPTO_*`; read by `quant.data.factors.load_factors` / `quant.factortiming` | KF gaps fetched cache-first by `load_factors`; derived series via `research/factor_timing_nagel/{cn_stock_factors,refresh_derived_factors}.py` |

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
delta-compress in git, and bars are the vendor cache's job now. Intraday is not
committed either: `quant.data.storage.intraday_store.IntradayStore` writes gitignored
parquet under `data/intraday/` (Cloudflare R2 is the planned remote).
