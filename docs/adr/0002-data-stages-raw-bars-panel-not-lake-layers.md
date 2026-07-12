# 数据段命名为 raw / bars / panel,弃用 "lake" 与 L0/L1/L2 编号

2026-07-12。数据管线原有两套俗称混用:代码里叫 **lake**(`lake.py`/`lake_bars`/`LakeSource`),
文档/CONTEXT.md 里叫 **L0/L1/L2 "layer"**。两者都有问题:

- **"lake" 名不副实**:业界 data lake = 多源汇入 + 统一归一化的中央池;而本仓的 `data_lake/`
  里 L0 只有 EODHD 一家(`raw/eodhd/…`),CN 的 jqdata 甚至在另一个根(`~/dataset/cn_stock`)、
  走另一条并行路径。"lake" 是个概念,不是物理实体——真正物化的只有 **raw**。
- **L0/L1/L2 编号不直观**,且 "layer" 和策略栈 stack 长期争用一词(见 ADR-0001)。

我们决定用**名词**命名三段,并让 "lake" 与 "layer/L0/L1/L2" 在代码与文档中**全部退场**:

| 旧 | 新 | 是什么 | 物理性 |
|---|---|---|---|
| L0 / lake | **raw** | vendor 原样归档(`<store>/raw/<vendor>/…`,只进不改) | **物化实体**(真 parquet) |
| L1 | **bars** | 单标的规范复权序列 `[ts,ohlcv]`(`raw_bars`/`fetch_bars`) | 逻辑视图(读时现算) |
| L2 | **panel** | 对齐 date×code + PIT 掩码 + 清洗(`ohlcv_panels`) | 逻辑视图(读时现算) |

这套名字不是新造的——`DataSource.fetch_bars` 本就产 bars、`UniversePanel`/`ohlcv_panels` 本就叫
panel;只有 L0 需要一个物理名词,即 **raw**。三段读作「raw archive → canonical bars → research panel」。

**顺带把 vendor 分派讲成一等公民(option B)**:raw 按 `raw/<vendor>/` 分区,读取器按 market
选 vendor 后端(us/fx/crypto→eodhd、cn→jqdata),CN 不再是特例并行路径,而是"jqdata 这个 vendor
后端"。归一化(L0→bars)是每 vendor 各自 adapter 的活(`DataSource` ABC 就是这道缝);bars 之后
vendor-agnostic,panel 按 market 组装。加一个新 vendor = 加一个 raw 分区 + 一个 adapter。

## 为什么不是 medallion(bronze/silver/gold)

考虑过 Databricks medallion。放弃:它更抽象、且要引入全新 jargon;raw/bars/panel 是本仓 API 里
已经潜伏的领域名词,迁移成本更低、读起来即是业务含义。

## Consequences

- CONTEXT.md 数据段词条改写;`test_layer_discipline` 的 marker/措辞随之更新(层边界这条**correctness
  闸依旧在**,只是改称 raw 而非 L0)。
- 物理目录 `~/workspace/zc/data_lake` **暂不改名**:fornax 上有实时 archiver 在写 + 已落的 raw
  数据,重命名是一条需在 fornax 协调的独立 ops 步骤(改目录 + 改 archiver 默认根),不在代码 refactor
  内。代码环境变量已从 `QUANT_LAKE_ROOT` 改为 `QUANT_RAW_ROOT`(旧变量此前未在任何主机设置,默认路径
  照旧,零破坏)。
- 长尾 prose 清扫(docs/reference/glossary、domain-model 页、各脚本 docstring 里散落的 L0/L1/L2、
  polymarket 子系统自带的 lake)分批跟进,不与在飞数据 PR 抢改同文件。
- 在飞的数据 PR(如跨资产 loaders)需 rebase 到新命名——提供迁移对照表(见
  `docs/deep/data-pipeline.md`)。
