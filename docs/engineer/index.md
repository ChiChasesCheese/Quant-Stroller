# 0 · 工程师入职(propshop 研究平台)

资金规模 **<$0.5M**。本仓不是 demo 脚手架:验收 = 可复现证据(闸门 + ledger + 测试契约)。
开放工作只认 **beads(`bd`)**——不要在 markdown 勾选清单里开票。

| 先读 | 用途 |
|---|---|
| 根 `CLAUDE.md` | 命令 / 四 ABC / 数据硬规则 / 双闸 |
| `CONTEXT.md` | 术语 SoT:**stack** · **raw/bars/panel** · **family** |
| `docs/for-agents.md` | Agent 选题铁律与接票纪律 |
| 本页 | 按模块编号的架构地图(2026-07-19 审计对齐;2026-10-13 按 qs-6yyk 收缩复核) |

深入页按域编号,见侧栏「给工程师」导航。

---

## 1 · 系统命题(一句话)

薄胶水粘主流库(yfinance/ccxt/Nautilus/DuckDB/Prefect/FastAPI/React)于**少数稳定缝**;价值在两处:

1. **ABC/Protocol 缝**——换实现不动上层。
2. **反自欺研究面**——`run_experiment` + PIT + ledger + `promote`(research ∧ execution)。

```mermaid
flowchart LR
  subgraph iface["接口"]
    CLI["CLI / Web / Prefect / scout"]
  end
  subgraph stack["策略 stack"]
    A["alpha"] --> O["overlay"] --> B["book"]
  end
  subgraph engines["双引擎"]
    V["VectorEngine<br/>研究闸"]
    N["NautilusEngine<br/>执行闸"]
    BN["BookNautilusEngine<br/>整书 e2e"]
  end
  subgraph data["数据面"]
    R["raw"] --> BR["bars"] --> P["panel"]
  end
  CLI --> stack
  stack --> V
  stack --> N
  B --> BN
  V --> data
  N --> data
  BN --> data
  V -->|"PASS"| PRO["promote"]
  N -->|"PASS"| PRO
  PRO -->|"confirmed"| LED["ledger / scoreboard"]
```

**Confirmed** = research 闸 ∧ execution 闸。书级另有 `book_e2e_check`(向量书 vs `BookNautilusEngine` CAGR gap)。

---

## 1.5 · propshop 机构级心智(Top HF)

资金 **<$0.5M** 不降低机构标准——只缩小部署面。下列为不可谈判心智(细节见 `CLAUDE.md` / `docs/for-agents.md`):

| 轴 | 要求 |
|---|---|
| PIT / 因果 | 信号日 *t* 只用 ≤*t−1*;横截面用 PIT 成分,**禁止**「今日名单」回填历史 |
| 双闸 | 研究统计真(`VectorEngine` + purged-CV / DSR / PBO)**且**执行真(`NautilusEngine` / `book_e2e`);`promote` = 两者 ∧ |
| 成本 | `cost_profile` / 印花税佣金 / A 股 100 股手数——**不因小资金放宽** |
| capacity | F4 只报上界,不作杀闸;小资金优先低相关 pod,不堆数量 |
| REJECT | 诚实 REJECT 是交付物;禁 cherry-pick 窗/参数/标的 |
| family / stack | 一方向一 `family` 名;`stack ∈ {alpha, overlay, book}`(ADR-0001) |
| 多重检验 | 诚实 `n_trials`;DSR / haircut / CPCV;ledger 跨轮记忆 |
| 研究 vs 执行 | 统计闸挡自欺;执行闸挡「过了纸面过不了撮合」——两套真理,缺一不 confirmed |

术语 SoT:[`CONTEXT.md`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/CONTEXT.md)。

---

## 2 · 四条正典扩展缝(+ 常用旁路)

CLAUDE/ADR 正典四 ABC:

| # | 缝 | 文件 | 契约要点 |
|---|---|---|---|
| 2.1 | `DataSource` | [`data/base.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/data/base.py) | `fetch_bars → [ts,ohlcv]` UTC 升序 |
| 2.2 | `Factor` | [`alpha/base.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/alpha/base.py) | bars → 一列(浅;新研究多用 [`alpha/features`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/alpha/features.py)) |
| 2.3 | `Strategy` | [`strategy/base.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/strategy/base.py) | 单标的 entries/exits |
| 2.4 | `BaseBroker` | [`broker/base.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/broker/base.py) | submit/cancel/positions/account |

旁路但仍是真缝(≥2 适配器或生产接线):

| 缝 | 文件 | 说明 |
|---|---|---|
| `BarStore` Protocol | `data/storage/base.py` | DuckDB / CSV / Parquet |
| `BacktestEngine` | `backtest/engine.py` | 默认 `VectorEngine` |
| `FundamentalSource` | `data/fundamentals/base.py` | EDGAR PIT(适配器数少,底座对) |

**Symbol** = 主键:`us.stock.AAPL` / `crypto.spot.BTC/USDT`。加市场 = `config/markets/<m>.yaml` + 前缀。逐缝契约:[3 · 扩展缝](../architecture/seams.md)。

---

## 3 · 数据面(SOT / 段 / 基线)

| 规则 | 现状 |
|---|---|
| SOT | **fornax**(`~/workspace/zc/data_lake` US/FX/crypto; CN jqdata `~/dataset`) |
| 段名 | **raw → bars → panel**(禁 lake/L0–L2 作段名;物理目录可仍叫 `data_lake`) |
| 物化 | 只物化 **raw**;bars/panel schema-on-read |
| 默认源 | yaml `data.source: raw` → `RawSource`;离主机 **`RawUnavailableError`**(禁静默 vendor 回落) |
| 本地研究 | `load_bars` cache-first + `audit_bars`;CI/离线 `ensure_remote_baseline()` → `.baseline_cache/` |
| 治理 | 契约/catalog/健康;`quant warehouse-report` / `quant eodhd-health`;跨源对账 `quant.data.reconcile` + monitor 交叉验证节 |
| PIT | 横截面禁止「今日名单」回填历史(`SP500Universe` / `ohlcv_panels`) |

数据流签名级说明:[2 · 数据面与流](../architecture/data-flow.md)。深度:[deep/data-pipeline](../deep/data-pipeline.md) · [data-governance](../deep/data-governance.md) · [data-warehouse](../deep/data-warehouse.md)。

```mermaid
flowchart TB
  VEN["vendor / archiver"] --> RAW["raw/<vendor>/"]
  RAW --> DS["DataSource / RawSource"]
  DS --> BARS["bars [ts,ohlcv] UTC"]
  BARS --> BS["BarStore"]
  BARS --> PANEL["panel dates×tickers"]
  PANEL --> EXP["run_experiment / jungle / risk"]
  AUD["audit_bars / audit_universe"] --> BARS
  XV["cross_source_reconcile"] -.-> RAW
```

---

## 4 · 模块地图(按域编号)

与 `src/quant/` 包对齐。完整边:[4 · 模块依赖图](../architecture/module-graph.md)。

### 4.1 基础

| 包 | 职责 | 入口 |
|---|---|---|
| `core/` | Symbol / 日历 / `MarketStructure` | `market_structure.py` · `clock.py` |
| `config*` | Settings + markets yaml | `settings()` · `market_config()` |

### 4.2 数据

| 包 | 职责 | 入口 |
|---|---|---|
| `data/` | 源/存储/审计/面板/跨资产/资金费率/宏观/情绪 | `load_bars` · `ohlcv_panels` · `raw_*` |
| `data.reconcile` | 系统化跨源对账(canonical × corroborators) | `reconcile_domain` / warehouse `--cross-validation` |
| `vault` | 研究工件库 | parquet + meta |

### 4.3 信号 stack

| 包 | 职责 | 入口 |
|---|---|---|
| `alpha/` | 特征/算子/公开库/jungle DSL | `features` · `operators` · `library` |
| `strategy/` | Strategy / exits / adapter(`PortfolioStrategy` 迁 `research/strategies/`,qs-6yyk.14) | `strategy_signal_fn` |
| `macro/` | 宏观指标(含原 `sentiment` 纯函数,qs-6yyk.13 并入 `macro.indicators`)+ 降险 overlay | `MacroVolTarget` |
| `model/` | 弱信号集成 | `ic_weight` / ensemble |
| `factortiming/` | 因子择时(签名 Transformer `sit` 已迁 `research/sit_reproduction/`,qs-6yyk.13) | 包 `__init__` |

### 4.4 验证

| 包 | 职责 | 入口 |
|---|---|---|
| `backtest/` | Vector / Nautilus / BookNautilus · 成本 · 指标 | `engine_for` |
| `experiment/` | 闸门 · ledger · promote · book · **DecayMonitor** | `run_experiment` · `promote` · `DefaultDecayMonitor` |
| `risk/` | F1–F5 因子风险 | `quant factor-report` |
| `papertrack/` | 前推纸面轨迹 | `run_track` / `BookSpec` |

### 4.5 组合 / 执行

| 包 | 职责 | 入口 |
|---|---|---|
| `portfolio/` | 协方差/构造/BL/pod allocate | `allocate` · `gate_book` |
| `broker/` · `execution/` | 路由 + `LiveEngine.tick` + 前置风控 | `BrokerRouter` · `RiskManager` |

### 4.6 壳与旁路

| 包 | 职责 |
|---|---|
| `web/` · `reports/` | React+FastAPI 研究台(唯一 UI;Streamlit `app/` 已退役,qs-6yyk.6);`reports` 为其 UI 无关视图层 |
| `scout/` · `review/` | 洞见漏斗 → `bd create`;Cloud Review 闭环 |
| `scheduler/` | daily patrol:health + reconcile + decay |
| `docsgov/` | 文档引用/ideas/freshness CI 闸 |
| `cli.py` | `quant …` 统一入口 |

---

## 5 · 双引擎与晋级漏斗

| | VectorEngine | NautilusEngine | BookNautilusEngine |
|---|---|---|---|
| 问题 | edge 统计真否 | 单标的执行真否 | 整书约束下真否 |
| 入口 | `engine_for("research")` | `engine_for("e2e")` | `book_e2e` |
| 独有 | purged-CV / DSR / PBO | fills / commission | lot / 涨跌停 / 共享保证金 |

`promote(..., require_honesty=True)`:诚实前置闸**默认开**(G1.3 / qs-1yp.1);显式 `require_honesty=False` 可关。衰减侧车:`DefaultDecayMonitor` + `TrackingSink` + daily decay patrol(2026-07-18)。

---

## 6 · Pod book / 风险层

- **Pod book**:中央两层风控(pod 回撤止损 + relock)+ 按夏普分配 + 去相关 + 封顶 → `gate_book`。[6 · Pod book](../architecture/citadel-pod-book.md) · [7 · 研究纪律+sizing](../architecture/citadel-research-and-sizing.md)
- **F1–F5**:暴露 / 中性化 / 归因 / 瞬态 / 约束优化(POCS)。[5 · 风险层](../architecture/risk-layer.md)
- **蓝图叙事**(已交付段为准,开放项进 beads):[8 · 框架蓝图 PRD](../architecture/citadel-framework-prd.md)

容量(F4)只报上界,不作杀闸。成本/`cost_profile`/A 股手数**不因小资金放宽**。

---

## 7 · 测试即契约

测缝一次(parametrize),不给每个实现写 bespoke:

- `tests/strategy/test_*_contract.py` —— 因果截断不变性抓前瞻
- `tests/broker/test_broker_adapters.py` —— mock,零网络
- `tests/experiment/test_promotion.py` —— 双闸(`nautilus_trader` 已是硬依赖,ADR-0010)
- `tests/data/test_layer_discipline.py` —— raw 路径只许 data 碰

工具链:`uv run`(禁裸 pip)。收工:`pytest`(scoped) + `ruff` + `mypy src`。改 adapter 先读其测试。

---

## 8 · 接票与并行

```text
git fetch → gh pr list → bd ready --json → bd update <id> --claim
→ 一票一 worktree 一 PR → CI 绿 → squash merge 自己的 PR
→ bd close + bd dolt push
(发布文档站前 scripts/refresh_ticket_mirror.sh 刷新 research/backlog/tickets.jsonl 回落镜像)
```

WIP ≤ 3–5;文件域不交才并行。编排拓扑 = supervisor–worker。开放票看板见文档站「票据看板」钩子页;`bd ready` 是 SoT。

本轮从退役 TODO 页迁出的工程票:`qs-tnc` · `qs-l5z` · `qs-2al` · `qs-2xm` · `qs-s9g` · `qs-lcp`;衰减闭环验收已并入 `qs-av1`(2026-10 注:以上均已关闭)。

---

## 9 · 对照与选型(非入职主路径)

| # | 页 | 何时读 |
|---|---|---|
| 9 | [vs 主流](../architecture/vs-mainstream.md) | 对外解释「为何不像 freqtrade」 |
| 10–11 | [freqtrade 借鉴](../architecture/borrowing-from-freqtrade.md) / [全对照](../architecture/freqtrade-full-comparison.md) | 移植策略或补执行缺口 |
| 12 | [高级架构](../architecture/advanced.md) | 加深缝 / 删假想缝 |
| 13 | [Web B/C 标杆](web-console-benchmarks.md) | 研究台存储/可视化选型 |

ADR(术语/平台硬决策)在侧栏「架构决策记录」。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [首页](../index.md) · [快速开始](../getting-started.md) · 根 `CLAUDE.md` |
| 下游 | [1 · 设计哲学](../architecture/index.md) → [2 · 数据面](../architecture/data-flow.md) → [3 · 扩展缝](../architecture/seams.md) |
| 同域 | [4 · 模块图](../architecture/module-graph.md) · [6 · Pod book](../architecture/citadel-pod-book.md) · [8 · 蓝图](../architecture/citadel-framework-prd.md) · [13 · Web 标杆](web-console-benchmarks.md) |
| ADR / concepts / deep | [ADR-0001](../adr/0001-strategy-stack-not-layer.md) · [ADR-0002](../adr/0002-data-stages-raw-bars-panel-not-lake-layers.md) · [架构概念版](../concepts/architecture-and-data-flow.md) · [数据管线](../deep/data-pipeline.md) |

## 深入阅读 / 学习 / 拓展

- **站内必读:** [for-agents](../for-agents.md) · [能力速查](../reference/capabilities.md) · [跑一个实验](../guides/run-an-experiment.md) · [为什么回测会撒谎](../concepts/why-backtests-lie.md) · [多重检验](../concepts/multiple-testing.md)
- **源码:** [`experiment/harness.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/experiment/harness.py) · [`promotion.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/experiment/promotion.py) · [`portfolio/allocation.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/portfolio/allocation.py) · [`data/ingest.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/data/ingest.py)
- **外部高信号:** Bailey & López de Prado (DSR / PBO); Harvey-Liu-Zhu (t>3); Grinold-Kahn Fundamental Law
