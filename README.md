# quant

Multi-market quant research & live-trading platform — **US equities + crypto first**,
extensible to A-shares, IBKR, on-chain DEXs without touching strategy code.

## Why this shape

Most open-source quant frameworks bundle data, factor engineering, backtesting,
and execution into a single tower (VNPY, Qlib, Zipline...). That works until you
need to change a layer. This repo instead uses **small ABCs + thin adapters**:

- Replace a data vendor → implement `DataSource`
- Add a new venue → implement `BaseBroker`
- Add a new market → add `config/markets/<name>.yaml` + a calendar entry

Everything above the broker (strategies, risk, scheduling, dashboard) is
market-agnostic.

## Layers

```
App         React web console (FastAPI) / CLI / Streamlit (legacy)
Scheduler   Prefect flows (ingest → signal → order → reconcile)
Execution   Risk checks · Broker router
Broker      BaseBroker  ├─ PaperBroker   (local matching)
                        ├─ AlpacaBroker  (US equities + crypto)
                        ├─ CCXTBroker    (150+ crypto exchanges)
                        └─ [future] IBKR / QMT / DEX
Backtest    VectorEngine (purged-CV research gate) + NautilusEngine (event-driven e2e)
            + BookNautilusEngine (whole-book portfolio execution)
Strategy    Strategy ABC → signals (engine-agnostic)
Alpha       Factor ABC + price/volume factors (+ Qlib optional)
Data        DataSource ABC  ├─ yfinance / yahoo-chart  ├─ ccxt  ├─ EODHD (eod/intraday)
                            └─ cn.stock (jqdata parquet, fornax)
            Storage: DuckDB (query) + Parquet (archive)
Core        Symbol(market, kind, code) · Bar/Order/Position · Clock
```

Symbol layout is `<market>.<kind>.<code>`:
`us.stock.AAPL`, `crypto.spot.BTC/USDT`, future `cn.stock.000001`, `onchain.eth.UNI`.

## Setup

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync --extra dev --extra backtest --extra app
cp .env.example .env          # fill in ALPACA_API_KEY etc. as needed
```

Optional heavy extras: `--extra ml` (torch/lightgbm/xgboost), `--extra qlib`.

## Quickstart

```bash
# Pull daily bars
uv run quant ingest -s us.stock.AAPL --start 2020-01-01
uv run quant ingest -s crypto.spot.BTC/USDT --start 2020-01-01

# List what's in the DuckDB store
uv run quant symbols

# Backtest an SMA crossover (NautilusEngine, needs the [nautilus] extra)
uv run quant backtest -s us.stock.AAPL --fast 20 --slow 50

# Dashboard
uv run streamlit run src/quant/app/dashboard.py

# Run the daily signal flow (paper execution)
uv run python -m quant.scheduler.flows.daily
```

`quant --help` lists all CLI subcommands.

## Project layout

```
src/quant/
├── core/          Symbol / Bar / Order / Position / Clock
├── data/          DataSource ABC · sources/ · storage/ · ingest
├── alpha/         Factor ABC + classic factors
├── strategy/      Strategy ABC + examples
├── backtest/      VectorEngine / NautilusEngine / BookNautilusEngine / metrics
├── broker/        BaseBroker ABC · Paper / Alpaca / CCXT
├── execution/     RiskManager · BrokerRouter
├── scheduler/     Prefect flows
├── app/           Streamlit dashboard
├── config.py      Settings (pydantic-settings)
└── cli.py         `quant` CLI entry point

config/
├── base.yaml
└── markets/       us_stock.yaml, crypto.yaml
```

## Extending

### Add a new data vendor

1. Create `src/quant/data/sources/<vendor>_src.py` subclassing `DataSource`.
2. Implement `fetch_bars(symbol, start, end, timeframe) -> DataFrame` with columns
   `[ts, open, high, low, close, volume]` (UTC, sorted).
3. Declare `supported_markets`. That's it — `ingest.default_source_for` or a
   direct instantiation will pick it up.

### Add a new broker

1. Create `src/quant/broker/<venue>.py` subclassing `BaseBroker`.
2. Implement `submit / cancel / positions / account`.
3. Register in `BrokerRouter`. Strategies don't change.

### Add a new market (e.g. A-shares, on-chain DEX)

1. Add `config/markets/<market>.yaml` with calendar/session/fees/tick-size.
2. Use a new `Symbol(market="cn", kind="stock", code="000001")` prefix.
3. Add a DataSource adapter (Tushare, AkShare, subgraph, ...).
4. Add a Broker adapter (QMT, IBKR, web3, ...).

### A-share reintegration path

If you later need A-shares:

- new `tushare_src.py` under data/sources — wrap Tushare Pro
- new `qmt_broker.py` under broker — wrap miniQMT's `xtquant` SDK
  (miniQMT only runs on Windows; bridge via gRPC/ZMQ from Mac)
- `config/markets/cn_stock.yaml` — XSHG/XSHE calendar, T+1, 0.1 yuan tick

Upper layers (Strategy/Alpha/Backtest/Dashboard) require zero changes.

### NautilusTrader is the execution engine

[NautilusTrader](https://nautilustrader.io/) is already the event-driven
execution gate (`NautilusEngine` single-name, `BookNautilusEngine` whole-book,
via the `[nautilus]` extra); the vectorized `VectorEngine` remains the
statistical research gate (purged-CV / DSR / PBO). A strategy is confirmed only
when it clears BOTH (`quant.experiment.promote`).

## Development

```bash
uv run pytest            # 1500+ tests, ~3min
uv run ruff check .
uv run ruff format .
uv run mypy src
```

## Roadmap

- [ ] Live Alpaca paper trading loop end-to-end
- [ ] Qlib Alpha158 adapter with walk-forward training
- [ ] CCXT WebSocket live streams (ccxt.pro)
- [ ] Portfolio-level position sizing (Kelly / risk parity)
- [ ] A-share re-add via miniQMT + Tushare
- [ ] On-chain DEX adapter (Uniswap v4 / Hyperliquid)
