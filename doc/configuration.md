# 配置文档

全仓配置分三层:**环境变量(`.env`)→ YAML 配置(`config/`)→ 代码默认值**。
后者覆盖前者的反方向读。

## 1. 环境变量(`.env`)

`.env` 文件**已加入 `.gitignore`**,绝不提交。模板见 `.env.example`。
实际的 Pydantic 模型见 `src/quant/config.py::Settings`。

### Broker 凭证

| 变量 | 必填? | 说明 |
|---|---|---|
| `ALPACA_API_KEY` | 用到 Alpaca 时必填 | Alpaca paper / live 的 API key |
| `ALPACA_API_SECRET` | 用到 Alpaca 时必填 | 对应 secret |
| `ALPACA_BASE_URL` | 否 | 默认 `https://paper-api.alpaca.markets`;真钱换成 `https://api.alpaca.markets` |
| `BINANCE_API_KEY` | 用到 Binance 时 | CCXTBroker 可直接透传 |
| `BINANCE_API_SECRET` | 同上 | |
| `BINANCE_TESTNET` | 否 | 默认 `true`;切真钱改 `false` |
| `OKX_API_KEY` | 用到 OKX 时 | OKX 需要三件套(多一个 passphrase) |
| `OKX_API_SECRET` | 同上 | |
| `OKX_PASSPHRASE` | 同上 | |

### 数据源凭证(可选升级)

| 变量 | 说明 |
|---|---|
| `POLYGON_API_KEY` | Polygon.io 美股数据 |
| `TUSHARE_TOKEN` | Tushare Pro A 股数据(未来扩展) |

### 运行时

| 变量 | 默认 | 说明 |
|---|---|---|
| `QUANT_DATA_DIR` | `./data` | Parquet 归档、下载缓存等落盘目录 |
| `QUANT_DUCKDB_PATH` | `./data/quant.duckdb` | DuckDB 文件路径 |
| `QUANT_LOG_LEVEL` | `INFO` | loguru 日志级别 |

> **重要**:`settings()` 用 `lru_cache`,测试里用 `monkeypatch.setenv` 改环境后要 `from quant.config import settings; settings.cache_clear()`,否则拿到的是老缓存。`tests/test_cli.py` 里有完整例子。

## 2. YAML 配置(`config/`)

### `config/base.yaml`

跨市场的默认值(当前是骨架)。

### `config/markets/<market>.yaml`

每个市场一个文件。文件名由 `market_config("us.stock")` 通过 `.replace(".", "_")` 计算出来,所以:

- `us.stock` → `config/markets/us_stock.yaml`
- `crypto.spot` → `config/markets/crypto_spot.yaml`

**命名必须严格匹配**,否则 `market_config()` 抛 `FileNotFoundError`。

#### `config/markets/us_stock.yaml`

```yaml
calendar: "XNYS"                    # exchange-calendars 名
session:
  open: "09:30"
  close: "16:00"
  timezone: "America/New_York"
fees:
  commission: 0.0                    # Alpaca/IBKR 零佣
  slippage_bps: 2                    # 市价单默认 2bps
tick_size: 0.01
```

#### `config/markets/crypto_spot.yaml`

```yaml
calendar: "24x7"
session:
  open: "00:00"
  close: "23:59"
  timezone: "UTC"
fees:
  taker_bps: 10
  maker_bps: 10
```

添加新市场 = 新增一个 yaml + 用对应 `Symbol` 前缀,代码零改动。

## 3. CLI 选项

见 `uv run quant <subcommand> --help`。主要的:

| 命令 | 可配置 |
|---|---|
| `quant ingest` | `--symbol`、`--start`、`--end`、`--timeframe`、`--parquet`、`--exchange` |
| `quant backtest` | `--symbol`、`--timeframe`、`--strategy`、`--engine vbt|bt`、`--fast`、`--slow`、`--cash` |
| `quant show` | `--symbol`、`--timeframe`、`--limit` |

## 4. 代码中的默认值

| 位置 | 默认 | 含义 |
|---|---|---|
| `data/ingest.py::DEFAULT_CRYPTO_EXCHANGE` | `"okx"` | crypto 数据默认交易所(Binance 美国 IP 451,Kraken 符号非标) |
| `execution/risk.py::RiskManager.max_position_pct` | `0.10` | 单资产对账户权益上限 10% |
| `execution/risk.py::RiskManager.max_gross_exposure_pct` | `1.00` | 总杠杆比 |
| `execution/risk.py::RiskManager.symbol_blacklist` | `()` | 禁用标的 |
| `backtest/bt_engine.py::BTEngine.init_cash` | `100_000.0` | 回测起始现金 |
| `cli.py::backtest` periods_per_year | crypto=365 / 其他=252 | 年化 Sharpe 用的周期数 |

## 5. Ruff / MyPy / Pytest

配置全在根目录 `pyproject.toml`:

```toml
[tool.ruff]
line-length = 100
target-version = "py311"

[tool.ruff.lint]
select = ["E", "F", "W", "I", "N", "UP", "B", "SIM", "RUF"]
ignore = ["E501"]                     # 用 formatter 控制行宽

[tool.mypy]
strict = true
disallow_untyped_defs = true

[tool.pytest.ini_options]
asyncio_mode = "auto"                  # 异步 test 免 marker
addopts = "-ra --strict-markers"
```

## 6. uv / pyproject

```toml
[project]
requires-python = ">=3.11"
# 核心依赖:pandas/numpy/pydantic/duckdb/pyarrow/loguru/pyyaml/click/
#          yfinance/ccxt/alpaca-py/exchange-calendars/httpx

[project.optional-dependencies]
backtest = [backtrader, vectorbt, quantstats, matplotlib, scikit-learn]
ml       = [lightgbm, xgboost, torch]
qlib     = [pyqlib]
app      = [streamlit, plotly, prefect, redis]
dev      = [pytest, ruff, mypy, ...]
```

安装某组 extras:`uv sync --extra dev --extra backtest --extra app`。
`ml` 和 `qlib` 体积大,按需装。
