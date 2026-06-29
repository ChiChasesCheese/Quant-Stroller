# Intraday capability — Phase 1: the intraday data layer

_2026-06-28. Status: approved, in implementation. Part of a 3-phase intraday build._

## Why

The framework is daily-bar only; every backtest engine hardcodes `freq="1D"` /
`periods_per_year=252`. The goal is to make the framework *capable* of 1-minute
work end-to-end (data → store → backtest → slippage → a first intraday alpha),
evolving it until it is strong enough — not to stay structurally unable to touch
intraday. EODHD (paid key, already configured) serves real intraday bars
(`/api/intraday`, verified 2026-06-28): 1m back ~120 days, 5m ~600 days, 1h years;
US equity, crypto, and FX all covered. That is far deeper than free Yahoo (1m = 7
days), so intraday is now actually feasible.

## The 3 phases (dependency-ordered)

```
Phase 1  Intraday data layer (foundation)   <- THIS SPEC
Phase 2  Intraday backtest + slippage        (own spec; depends on P1)
Phase 3  First intraday alpha research        (own spec; depends on P1+P2)
```

Each phase gets its own spec → plan → implementation cycle. The user wants all
three (capability **and** a first intraday alpha, both vectorized-gated and
event-driven backtest paths, market-agnostic with crypto validated first), but
that is too large for one cycle, so it is decomposed. This spec is **Phase 1
only**: get 1m/5m/1h bars from EODHD into a local intraday store, cache-first,
with session metadata ready for Phase 2. Market-agnostic; validate on crypto
(24/7, no session gaps) first, then US equity RTH.

## Phase 1 scope

In: intraday `DataSource`, intraday `BarStore`, session/calendar helpers, CLI
routing, tests, a real (uncommitted) smoke fetch. Out (later phases): the
backtest engine changes, the slippage model, any alpha signal, and R2 (local
parquet now).

## Components

### 1. `EODHDIntradaySource` (`data/sources/eodhd_intraday_src.py`)

A `DataSource` (same `fetch_bars(symbol, start, end, timeframe) -> [ts, open,
high, low, close, volume]` UTC contract as the rest), hitting EODHD
`/api/intraday/{code}?interval={1m|5m|1h}&from={unix}&to={unix}`.

- **Timeframe map**: `1m -> 1m`, `5m -> 5m`, `1h -> 1h`. Unsupported timeframe →
  `ValueError` (daily stays on the existing EOD/Yahoo path).
- **Symbol → EODHD code**: `us.stock.AAPL -> AAPL.US`, `crypto.spot.BTC/USDT ->
  BTC-USD.CC`, `fx.spot.EURUSD -> EURUSD.FOREX`. A small mapper, mirroring the
  macro catalog's vendor-symbol convention.
- **Chunked fetch**: the endpoint caps response span, so split `[start, end]`
  into windows (e.g. ≤ a few days for 1m) and concatenate + dedup on `ts`.
- **Depth reality**: 1m only goes back ~120 days; a request older than that
  returns empty for the missing head — logged, not an error (forward-accumulate
  or use 5m/1h for deep history).
- Key from `settings().eodhd_api_key`; empty key → empty result, no network
  (mirrors `EODHDMacroSource`). Parse `timestamp` (unix) → tz-aware UTC `ts`.

### 2. `IntradayStore` (`data/storage/intraday_store.py`)

A full `BarStore` (Protocol in `storage/base.py`: `coverage` / `read_bars(start,
end)` / `write_bars -> int` / `fetched_envelope` / `record_fetch`), so
`load_bars(..., store=IntradayStore())` gets cache-first incremental fetch for
free. `ParquetStore` is **not** reused — it only implements read/write and lacks
the envelope methods; CSV-in-git won't scale to 1m volume.

- **Backend**: partitioned parquet at `data/intraday/<market>/<kind>/<code>/<tf>/
  bars.parquet`, **under `data/` which is gitignored** — intraday is large and
  binary, so it is local-only / forward-accumulated, **not** inherited across
  sessions like `market_data/` (consistent with the BACKLOG "intraday → R2"
  plan). Append + dedup on `ts`; a `meta.json` sidecar holds the fetched
  envelope. Mirrors `CsvBarStore` semantics.
- **R2-ready**: same `BarStore` protocol, so a future `R2ParquetStore` swaps in
  without touching `load_bars` or callers.

### 3. Session/calendar helpers (extend `core/clock.py`)

`core/clock.py` already wraps `exchange_calendars` (installed, 4.13.2). Add:

- `bars_per_year(calendar, timeframe) -> int`: minutes-per-session ×
  sessions-per-year for an exchange calendar (US equity RTH ≈ 390 × 252); crypto
  (24x7) = 1440 × 365 for 1m, scaled by timeframe. Used by Phase 2 to annualize
  metrics correctly.
- `session_mask(index, calendar) -> pd.Series[bool]`: True where a bar is inside
  a trading session (always True for 24x7). Used by Phase 2 to drop overnight /
  cross-session return gaps. Provided here; consumed later.

### 4. CLI routing

`quant ingest -s us.stock.AAPL -t 1m` routes an intraday timeframe to
`EODHDIntradaySource` + `IntradayStore` (daily timeframes keep the existing
path). A timeframe-aware branch in the ingest command / a helper
`is_intraday(timeframe)`.

## Testing (TDD; network never hit in tests — repo convention)

- `test_source_eodhd_intraday`: parse the captured `/api/intraday` JSON shape
  (mock `requests.get`), chunking across windows, dedup on overlap, empty/old
  window handling, symbol→code mapping, empty-key short-circuit.
- `test_intraday_store`: parquet round-trip, `coverage`, `read_bars` range
  filter, dedup on re-write, `fetched_envelope` / `record_fetch`, cache-first
  `load_macro`-style gap logic via `load_bars`.
- `test_clock_intraday`: `bars_per_year` for XNYS vs 24x7 vs timeframe;
  `session_mask` keeps RTH and drops overnight for equity, all-True for crypto.

`mypy --strict` 0, `ruff` 0, existing suite stays green.

## Smoke validation (real network, not committed)

Fetch BTC/USDT 1m and AAPL 1m for a recent window via `load_bars(store=
IntradayStore())`, confirm a second call is a cache hit, and audit the frames.
Run manually; nothing committed (intraday data is gitignored).

## Self-review notes

- No placeholders. Scope is Phase-1-only and explicit about what is deferred.
- Consistent: `IntradayStore` is a new full `BarStore` precisely because
  `ParquetStore` is incomplete (verified) and CSV won't scale — no contradiction
  with the existing daily stores, which stay on `market_data/`.
- Single implementation cycle: data + store + clock + CLI + tests is one coherent
  unit; backtest/slippage/alpha are explicitly separate phases.
