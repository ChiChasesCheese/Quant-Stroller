# 2026-07-19 · EODHD 全档位 Data Warehouse + 治理/监控

> 一条从「数据覆盖复盘」到「可回放数据仓库 + 治理监控闭环」的完整工程链路。起点是一张
> 「我们只下了 12/65 市场、只下了 EOD 价格」的缺口图；终点是**当前 EODHD 档位可得数据的全量归档已在
> fornax 长跑**（65+ 交易所 symbol lists + 全宇宙 div/splits/sentiment + bulk/fund NAV/news），配套
> **数据契约 + 幂等回放 + cron 健康监控 + 动态 doc/web 监控页**。中途还接出一条 **crossmodal 情绪/分红研究轴**
> 并诚实 REJECT。**14 张 beads 票（qs-v5l + qs-0yn epic 9 子 + 续跑 4 票）全交付，6 个 PR 全自主合并。**
> 真交付物是「准确的库存口径 + 可回放契约 + 治理基建 + 一次诚实的 e2e」。

---

## 一、概览

| 维度 | 结果 |
| --- | --- |
| 起点 | 一张「12/65 市场、只下 EOD」缺口图 → 先**对账 fornax 真实库存**再动手 |
| 编排拓扑 | supervisor–worker：worker 隔离 worktree 建 cron/doc-web，编排者单点串行控 fornax 部署 + 建归档器扩展 |
| 算力/数据 | fornax（借用服务器，7T 盘余 6.2T）+ conda `zc` + EODHD 付费档（~10万 calls/日） |
| 验证闸 | `run_experiment` 双闸（crossmodal e2e）+ 契约校验 + docsgov 硬闸 + 层纪律 + 真数据对账 |
| 最终判决 | 数据管线**全线打通**；crossmodal 情绪/分红 4 alpha **全 REJECT**（诚实，与先验一致） |
| 沉淀 | 全档位归档器（listsx/eodx/bulk/funds/news）+ 8 数据契约 + ADR-0006 + 3 reader/2 provider + cron 健康监控 + 动态 warehouse 监控页 |

**架构自证**：动手补数据前，先用 `raw_ohlcv_panels` + 新 provider 在**真实 fornax 数据**上把 crossmodal
情绪轴端到端跑到 VectorEngine 闸——它**诚实 REJECT 了 4 个情绪/分红 alpha**（S1 反转 +0.42 / S4 股息 −0.25），
证明「新轴确实可被 alpha 消费、且闸门正常工作」，不是 dead weight。

---

## 二、研究发现:口径纠偏 + 库存真相

### 1. 「缺口」半对半错——**能力缺口 ≠ 库存现状**

那张图是对着 EODHD key「能订到什么菜单」列的**能力缺口**，不是对着 fornax `data_lake`「已经落了什么」的
**库存盘点**。两者系统性对不上:

| 图说「完全没下」 | fornax 实测 | 判定 |
| --- | --- | --- |
| dividends | `div/US/` 已 5,169 文件 | 图错,**早已有** |
| intraday 1m/5m/1h | `intraday/` ~545 只 | 图错,**早已有** |
| 全球指数 .INDX / 国债 .GBOND | 1,669 / 105 | 图错,**早已有** |
| splits / news / fund NAV | 无 | 图对,真没下 |
| 非美股票 EOD(65 所) | 仅 US | 图对,真缺口 |

**教训锚点**:先对账库存,别把 vendor 目录当待办清单。

### 2. 反直觉:`raw.py` 当时**根本不消费** div/splits/sentiment

唯一合规读取器只读 `eod/<EX>/<code>.parquet` 的 `adjusted_close` + `symbol_lists`。所以:bars/panel 当时
就能加载,缺口不 gate 回测;但也意味着**补数据若不配套建 provider 缝,就是 dead weight**。这把任务从「补漏」
重构成「①把契约写准 + 证明可回放 ②只补真正能被消费的缺口」。

### 3. EODHD 当前档位可达性实探(不猜 API)

- `eod-bulk-last-day/US` → 一次 50,253 行整所;`eod/VFINX.US` → 637 行 NAV(fund=eod 端点);
  `news?s=AAPL.US` → 全文+单条情绪。**三者当前档位都可下**。
- **抓出两处文档漂移**:sentiments 写 `.json`(非 parquet);`_safe` 只做 `/`→`_`,share-class 的
  `.`→`-` 是 **reader 的 fallback**、不是写端转换。契约测试把这些钉成 CI 闸。

---

## 三、实验清单

| 实验 | 判决 | 关键数字 | 一句话 |
| --- | --- | --- | --- |
| crossmodal 情绪/分红 e2e(S1–S4) | **4/4 REJECT** | S1 反转 +0.42 / S2 变化 +0.27 / S3 注意力 −0.16 / S4 股息 −0.25 | 单标的情绪择时是**已知 REJECT**;信号在尾部、该做 XS+极端反转。REJECT=预期诚实结果,重点是证明轴可消费 |
| 真数据质量验证 | PASS | AAPL sentiment 2147 行(2016→昨)、div 80 季度($0.26/$0.27 吻合现实)、AA splits 含 1拆3反向+异常比率 | reader 对真实 vendor 数据契约正确,无崩溃 |
| 归档契约 + 回放测试 | PASS | 5 测试 | done.txt 幂等自证(同 key 二次零抓)、per-endpoint 路径钉死 |

---

## 四、架构设计与改进(可复用沉淀)

- **ADR-0006 归档契约**:首次成文——tier 调度(lists/listsx/t0/t1/t2/t3/bulk/funds/news)、**`done.txt`
  幂等回放**(重跑即刷新、无 `--resume`)、退市冻结、per-endpoint 路径分歧、复权基准。CONTEXT.md 加
  `归档端点 / 归档 tier / 复权基准` 词条并与既有 `数据轴` 区分。
- **raw/bars/panel 扩展**:`raw.py` 加 `raw_dividends/raw_splits/raw_sentiments` 三读时视图 +
  `SentimentProvider/DividendProvider` 两 provider(过 `resolve_bundle`,PIT 次日可见,`div_ttm` 原值不作比率)。
- **全档位归档器**:`listsx/eodx --exchanges all`(补 65 所地理缺口)+ `bulk`(整所日频省流)+ `funds`
  (FUND-type NAV)+ `news`(全文)。新增 5 契约(eodhd_exchanges/global_eod/bulk_eod/us_fund_nav/us_news)。
- **单进程限速 orchestrator**:`wh_archiver.py --tiers lists,listsx,funds,t2,bulk,t3,news,eodx --exchanges all
  --loop --rate 900 --workers 16 --budget 98000`。**关键:并行=单进程高并发,不是多进程抢同一 key**——
  多进程会撞 EODHD ~1000/min ceiling 触发 429/封号(借用服务器铁律)。
- **治理/监控**:cron 侧 `quant eodhd-health`(archive_health,按契约查新鲜度/完整性/漂移 + 幂等修复);
  动态 `quant warehouse-report` 从活契约 + fornax 库存快照生成监控页 `docs/deep/data-warehouse.md` + web
  `GET /api/reports/warehouse`。
- **fornax standalone 部署法**:归档器无 quant import,`scp` 到 `~/workspace/zc/wh_archiver.py` 独立位置跑,
  **不污染 git checkout**(不碰争用的 `main`)。

---

## 五、经验教训

**研究纪律**

- **能力缺口 ≠ 库存现状**:审计数据先对账实际落盘,别把 vendor「能下的菜单」当「该下的待办」。
- **补数据必配消费缝**:数据轴不接进 provider/`resolve_bundle` 就是 dead weight;先问「谁消费、怎么进 bundle」。
- **REJECT 是交付物**:情绪单标的择时全 REJECT 与仓库先验一致——诚实负结果 + 证明轴可消费,就是这轮 e2e 的价值。

**工程编排**

- **收敛 scope 让「全量」当天可达**:sentiments 全宇宙(5500×weight10=55k)会溢出日限;收敛到流动 universe
  (543 只 sp500+ETF)后 div+splits+sentiment 当天跑完,微盘全量回填留作低价值后台。别让「全量」= 阻塞。
- **单进程限速 vs 多进程抢 key**:借用服务器 + 共享 API key,「并行」必须是单进程高并发(workers 16 + rate 900
  < 1000 ceiling),多进程并跑会触发限速/封号。
- **探端点再写代码**:bulk/fund NAV/news 先各发几个探针确认响应形态(schema),再建 tier——不猜 API 省掉返工。
- **收工前本地跑全闸**:本仓 CI 闸密集(ruff format `--check .` / 层纪律 L0 路径 / docsgov 三闸
  changelog+inventory+impact)。**一次跑齐全闸再推**,别一条条等 CI 反馈(每轮 3–4min,极慢)。docsgov 的
  `changelog-missing`(改 src 必登)、`inventory-missing`(新页必登 docsgov.json)、`impact`(cli.py 改动须同
  PR 触及 capabilities+getting-started)是最常绊人的三条。

**协作流程**

- **worker 必须严格隔离 worktree**:两个并行 worker 有一个误在**主 checkout** 工作,`git add -A` 把用户未提交的
  WIP(podD)卷进了它的提交、还把主 checkout 留在了 worker 分支——引发跨 PR 污染。教训:worker 只碰自己的
  隔离 worktree;编排者合并前 grep 主 checkout、核对分支归位。
- **merge 顺序 = 冲突序**:6 个 PR 共享 `changelog.md`/`cli.py`/`docsgov.json`,按依赖序逐个「merge origin/main
  → 解冲突 → 推 → 合」;changelog 这类「两边各加一条」的冲突,删三个标记行保留双方即可。
- **无分支保护 ≠ 免闸**:main 无 required check,但仍应本地过全闸再合;合并后 push 触发 main CI 复核。

---

## 附:相关票据与 PR

- **票据**:`qs-v5l`(契约测试)、epic `qs-0yn`(.1 all-exchange / .2 bulk / .3 funds / .4 news / .5 backfill /
  .6 orchestrator / .7 cron / .8 doc-web / .9 refresh)、续跑 `qs-tcl/gsu/3w1/byn`。
- **PR**:[#333](https://github.com/ChiChasesCheese/Quant-Stroller/pull/333)(契约/spec)、
  [#334](https://github.com/ChiChasesCheese/Quant-Stroller/pull/334)(回放测试)、
  [#335](https://github.com/ChiChasesCheese/Quant-Stroller/pull/335)(reader/provider/e2e)、
  [#336](https://github.com/ChiChasesCheese/Quant-Stroller/pull/336)(归档器全档位 tiers)、
  [#337](https://github.com/ChiChasesCheese/Quant-Stroller/pull/337)(doc/web 监控)、
  [#338](https://github.com/ChiChasesCheese/Quant-Stroller/pull/338)(cron 健康监控)。
- **深入**:[数据仓库状态页](../deep/data-warehouse.md)、[数据治理](../deep/data-governance.md)、
  ADR-0006(EODHD raw 归档契约)。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [里程碑总览](index.md) · [ADR-0006](../adr/0006-eodhd-raw-archive-contract.md) |
| 下游 | [数据仓库状态](../deep/data-warehouse.md) · [数据治理](../deep/data-governance.md) |
| 同域 | [数据管线](../deep/data-pipeline.md) · [2 · 数据面](../architecture/data-flow.md)

## 深入阅读 / 学习 / 拓展

- **源码:** [`warehouse_report.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/data/warehouse_report.py) · `config/data_contracts/`
