# 1 · 设计哲学与 seam 地图

程序员向架构剖析——经得起 `grep` 的真实结构。词汇:**模块 · 接口 · 深度 · 缝 · 适配器 · 删除测试**。

配套:[2 · 数据面与流](data-flow.md) · [3 · 扩展缝](seams.md) · [4 · 模块图](module-graph.md) · [5 · 模块地图](module-map.md) · [8b · HF×AI 差距总计划](hf-ai-gap-plan.md) · [9 · vs 主流](vs-mainstream.md) · [12 · 高级](advanced.md) · [13 · 实盘引擎](live-and-event-driven.md) · [14 · vectorbt/Nautilus 搭配](vectorbt-nautilus-and-our-engines.md)。入职总览:[0 · 工程师入职](../engineer/index.md)。

## 一句话哲学

薄胶水粘主流库于少数稳定缝;换实现不动上层。价值 = ① ABC/Protocol 缝;② 主流库没有的反自欺纪律(`run_experiment` + PIT + ledger + 双闸 `promote`)。

## 设计词汇

| 词 | 含义 | 判断 |
|---|---|---|
| **模块** | 单一职责、藏内部、经接口对话 | — |
| **深** | 接口简单、背后真复杂度 | `load_bars` = 缓存+补洞+审计 |
| **浅** | 接口≈实现 | 一次性转发 wrapper |
| **缝** | 可换实现不动上层 | ABC/Protocol |
| **真缝** | ≥2 适配器 | `BarStore`×3 |
| **删除测试** | 删后复杂度是集中还是挪走 | 集中=好抽象 |

## 层与 chokepoint

```mermaid
flowchart TD
  subgraph IF["接口"]
    CLI["CLI / Web / Prefect / scout / review"]
  end
  subgraph RES["研究 chokepoint"]
    EXP["run_experiment<br/>truncation / quality / DSR / crowding"]
    LED["ledger + scoreboard"]
    DEC["DecayMonitor / TrackingSink"]
  end
  subgraph SIG["信号 stack"]
    STR["Strategy"]
    FAC["Factor → features"]
    JUNG["jungle DSL / cross-modal"]
  end
  subgraph BT["引擎"]
    VEC["VectorEngine"]
    NAU["NautilusEngine"]
    BOOK["BookNautilusEngine"]
  end
  subgraph PORT["组合 / 风控"]
    ALLOC["allocate / gate_book"]
    FR["factor_risk / risk F1–F5"]
  end
  subgraph DATA["数据面 raw→bars→panel"]
    DS["DataSource / RawSource"]
    BS["BarStore"]
    XV["reconcile / warehouse"]
  end
  subgraph EXEC["执行"]
    ROUT["BrokerRouter"]
    LIVE["LiveEngine.tick"]
  end

  CLI --> EXP & STR
  EXP --> VEC --> BS
  STR --> VEC & NAU
  STR -.adapter.-> EXP
  ALLOC --> EXP
  FR --> ALLOC
  DS --> BS
  XV -.-> DS
  CLI --> LIVE --> ROUT
  DEC --> LED
  EXP --> LED
  BOOK --> BS
```

组合层把多 sleeve 拼成书(中央风控 + 动态资金),整书过同一统计闸;上线后 `reconcile`/`DecayMonitor` 盯衰减。工程细节:[6 · Pod book](citadel-pod-book.md)。

## seam 健康地图

| 缝 | 适配器 | 深度 | 诊断 |
|---|---|---|---|
| `DataSource` | yahoo/ccxt/eodhd/cn/raw/ib/… | 深 | 真缝;默认 raw 无静默回落 |
| `BarStore` | duckdb/csv/intraday-parquet | 深 | 真缝 |
| `FundamentalSource` | EDGAR(+OpenBB 桥) | 深 | 适配器仍偏少 |
| `BacktestEngine` | Vector(+注入) | 深 | 已抽出 |
| `Strategy` + adapter | 多 | 中 | 已桥进研究闸 |
| `Factor` | 7(src 6 + `research/pods/` 1,qs-6yyk 迁出) | 浅 | 新研究走 `AlphaDef`+`alpha_queue`;可退役 |
| pod allocate / gate_book | 1 层 | 深 | 已接线 |
| DecayMonitor | Default+sinks | 深 | 2026-07-18 侧车 |

## 已关闭的历史摩擦(勿再当现状)

下列三项**曾**是最大摩擦,现已关闭——保留只为读旧 PR/日记时对照:

1. Strategy 世界 ↔ `run_experiment` 世界 → `strategy/adapter.py` 桥接。
2. 浅 `Factor` → 声明式 `AlphaDef`(`alpha/spec.py`)+ 数据无关的 `experiment/alpha_queue.py`;
   横截面算子在 `alpha/features.py`(`cs_zscore`/`cs_rank`/`neutralize`/`winsorize`/`lag`),
   新数据轴在 `alpha/providers.py`。**队列与闸不随新 alpha 或新数据轴改动。**
3. `registry` 孤儿 → 已接 `default_source_for` / ingest。

当前开放工程债见 `bd ready`(曾经的架构类 epic `qs-9i7` import 契约、数据类 epic `qs-m74` 跨源对账均已关闭)。**禁止**在本目录维护勾选 TODO 页。

下一页:[2 · 当前架构与数据流](data-flow.md)。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [0 · 工程师入职](../engineer/index.md) · [首页](../index.md) |
| 下游 | [2 · 数据面](data-flow.md) · [3 · 扩展缝](seams.md) · [4 · 模块图](module-graph.md) |
| 同域 | [5 · 风险层](risk-layer.md) · [6 · Pod book](citadel-pod-book.md) · [12 · 高级](advanced.md) · [14 · vectorbt/Nautilus](vectorbt-nautilus-and-our-engines.md) |
| ADR / concepts / deep | [ADR-0001 stack](../adr/0001-strategy-stack-not-layer.md) · [领域模型](../concepts/domain-model.md) · [架构概念版](../concepts/architecture-and-data-flow.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [能力速查](../reference/capabilities.md) · [for-agents](../for-agents.md) · [实验框架](../reference/experiment-framework.md)
- **源码:** [`src/quant/experiment/harness.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/experiment/harness.py) · [`promotion.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/experiment/promotion.py) · [`data/base.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/data/base.py)
- **外部:** Bailey & López de Prado — Deflated Sharpe / PBO; Harvey-Liu-Zhu — *…and the Cross-Section of Expected Returns* (t>3)
