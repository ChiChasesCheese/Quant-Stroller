# quant

多市场量化研究框架 —— **美股 + 加密优先**，按市场扩展（A 股 / FX / 永续等）不改策略代码。
面向 propshop（资金 <$0.5M）：验收 = 可复现证据（闸门 + ledger + 测试契约），不是叙事。

完整手册见 [mkdocs 站点](https://chichasescheese.github.io/Quant-Stroller/)；Agent 操作手册见 [`CLAUDE.md`](CLAUDE.md) / [`docs/for-agents.md`](docs/for-agents.md)。

## 为什么是这个形状

多数开源量化框架把数据、因子、回测、执行捆成一座塔（VNPY / Qlib / Zipline…）。换一层就疼。
本仓用 **窄 ABC + 薄适配器**：

- 换数据商 → 实现 `DataSource`
- 新交易场所 → 实现 `BaseBroker`
- 新市场 → 加 `config/markets/<name>.yaml` + 日历项

Broker 之上（策略 / 风险 / 调度 / 研究台）与具体市场无关。

## 分层（现状）

```
App         React 研究台 (FastAPI) / CLI / Streamlit(legacy)
Scheduler   Prefect flows（ingest → signal → order → reconcile）
Execution   RiskManager · BrokerRouter · LiveEngine.tick
Broker      BaseBroker  ├─ PaperBroker
                        ├─ AlpacaBroker（美股 + 加密）
                        └─ CCXTBroker（现货/永续；默认 okx）
Backtest    VectorEngine（研究闸：purged-CV / DSR / PBO）
            + NautilusEngine（执行闸）+ BookNautilusEngine（整书）
Strategy    Strategy ABC → 信号（引擎无关）
Alpha       Factor ABC + 横截面 / 公式闸 / 系统化特征
Data        DataSource ABC · raw→bars→panel · BarStore
            默认 SoT = fornax raw（`RawSource`）；EODHD/CCXT/Yahoo 为 opt-in
Core        Symbol(market, kind, code) · 日历 · MarketStructure
```

Symbol：`<market>.<kind>.<code>` —— `us.stock.AAPL`、`crypto.spot.BTC/USDT`、`cn.stock.000001`。

**Confirmed** = 研究闸 **且** 执行闸（`quant.experiment.promote`）。

## 安装

需要 Python 3.11+ 与 [uv](https://docs.astral.sh/uv/)。

```bash
uv sync --extra dev --extra backtest --extra app --extra nautilus
git config core.hooksPath .githooks
cp .env.example .env   # 按需填 ALPACA_API_KEY / EODHD_API_KEY 等
```

按需 extras：`--extra web`（研究台）、`--extra ml`、`--extra qlib`、`--extra ta`、`--extra docs`。

## 快速开始

```bash
# 拉日线（cache-first）
uv run quant ingest -s us.stock.AAPL --start 2020-01-01
uv run quant ingest -s crypto.spot.BTC/USDT --start 2020-01-01

uv run quant symbols
uv run quant backtest -s us.stock.AAPL --fast 20 --slow 50   # 需 [nautilus]
uv run quant scoreboard

# Web 研究台（主界面）
uv sync --extra web
uv run uvicorn quant.web.app:app --port 8000
cd frontend && npm install && npm run dev   # :5173 → /api

# Streamlit = legacy 离线备用
# uv run streamlit run src/quant/app/dashboard.py
```

`quant --help` 列出全部 CLI。工程师入职路径见 [`docs/engineer/index.md`](docs/engineer/index.md)。

## 目录

```
src/quant/
├── core/          Symbol / 日历 / MarketStructure
├── data/          DataSource · sources/ · storage/ · raw · quality
├── alpha/         Factor ABC + 横截面 / 特征 / 广度
├── strategy/      Strategy ABC + ExitPolicy
├── backtest/      VectorEngine / NautilusEngine / BookNautilusEngine
├── experiment/    run_experiment · ledger · promote · gate_book · DecayMonitor
├── portfolio/     构造 / allocation(pod book) / kelly / factor_risk
├── risk/          因子风险模型 F1–F5
├── broker/        BaseBroker · Paper / Alpaca / CCXT
├── execution/     LiveEngine · RiskManager · optimal_execution
├── scheduler/     Prefect flows
├── web/           FastAPI 研究台
├── scout/         想法漏斗（ADR-0005）
├── app/           Streamlit（legacy）
├── config.py      Settings（pydantic-settings）
└── cli.py         `quant` CLI

config/markets/    us_stock / crypto_* / cn_stock / fx_spot / …
docs/              mkdocs 手册（中文为主）
research/          ledger / ideas / 研究报告（数据区可直推 main）
```

## 扩展

### 新数据商

1. `src/quant/data/sources/<vendor>_src.py` 继承 `DataSource`
2. 实现 `fetch_bars(...) -> DataFrame`，列 `[ts, open, high, low, close, volume]`（UTC 排序）
3. 声明 `supported_markets`；`ingest.default_source_for` 或直接实例化即可

### 新券商

1. `src/quant/broker/<venue>.py` 继承 `BaseBroker`
2. 实现 `submit` / `cancel` / `positions` / `account`
3. 在 `BrokerRouter` 注册；策略代码不动

### 新市场

1. `config/markets/<market>.yaml`（日历 / 会话 / 费率 / 手数）
2. 新 Symbol 前缀（如 `cn.stock.000001`）
3. DataSource +（可选）Broker 适配器
4. 结构约束走 `MarketStructure.from_market(...).as_construct()`

A 股现状：`cn.stock` 已在 yaml + jqdata/AkShare 拼接路径上；QMT/Tushare 实盘桥 **未做**（见下方未落地）。

## 开发门槛

```bash
uv run pytest            # 全量 ~3min；优先 scoped，见 tests/README.md
uv run ruff check . && uv run ruff format . && uv run mypy src
uv run --extra docs mkdocs build --strict
uv run python -m quant.docsgov all
```

离线 bars 基线（需 `EODHD_API_KEY`）→ gitignored `.baseline_cache/`；**勿提交** bars / parquet / duckdb。

## 能力对照（防 README 撒谎）

| 能力 | 状态 | 入口 |
|---|---|---|
| 双闸 promote（研究 AND 执行） | 现状 | `quant.experiment.promote` |
| Pod book 两层风控 + 动态资金 | 现状 | `quant.portfolio.allocation` / `gate_book` |
| Kelly / risk parity / HRP | 现状 | `portfolio.kelly` / `construction` |
| 因子风险 F1–F5 + CLI | 现状 | `quant.risk` / `quant factor-report` |
| Alpha158 风格系统化特征 | 现状 | `quant.alpha.systematic` / `catalog`（非「待接 Qlib」） |
| CN 日线研究路径 | 现状 | `cn.stock` + jqdata/AkShare splice |
| LiveEngine + paper_track | 现状 | `execution.engine` / `papertrack` |
| Alpaca/CCXT **持续实盘闭环**告警入 ledger | 未落地 | beads `qs-av1`（需 live/paper feed） |
| CCXT WebSocket（ccxt.pro）直播 | 未落地 | 无票则勿宣称 |
| IBKR / QMT / 链上 DEX broker | 未落地 | DEX 数据轴评估见 `qs-dhj`；券商适配未开 |
| 因子暴露**预算 cap**（非完全中和） | 未落地 | `qs-2xm` |
| G-P 多资产矩阵 Riccati | 未落地 | `qs-tnc`（标量版已交付） |

开放工作只认 **beads（`bd`）**；`research/backlog/*.md` 已退役 + gitignore。
