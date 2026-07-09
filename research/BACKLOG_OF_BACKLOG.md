# Backlog 的 Backlog —— 基础设施/工程空白清单

> 和 `research/BACKLOG.md` 的关系:那份文件是**策略选题**跨轮记忆(alpha/overlay/book 方向,验收标准是 OOS Sharpe/DSR);这份文件是**基础设施/工程能力**的候选清单——不是某个策略方向,而是"这类系统级能力我们完全没做"。来源:对一段大型量化 propshop 开发者经验分享视频(多因子模型 + 数据工程 + 云基础设施 + 存储层)做的逐点对照,详见 [`docs/concepts/quant-dev-multifactor-and-infra.md`](../docs/concepts/quant-dev-multifactor-and-infra.md) 第八节。
>
> 格式同主 BACKLOG:`## TODO`(候选,未排优先级)/ 认领在条目后加尾注(claimed-by + 日期)。这些条目**验收标准是工程能力落地**,不是策略回测数字——具体验收线在每条里单独写。

## TODO

### 1. Security matching:跨 vendor 实体解析 + point-in-time 标识符映射

- **现状**:`Symbol(market, kind, code)` 是本仓库唯一的内部标识符,目前没有把外部数据源(ISIN/CUSIP/SEDOL/彭博 ID)映射进来的层;也没有处理"并购导致标识符失效/变更"的 point-in-time 映射表。
- **动机**:任何未来接入第三方另类数据集,第一步都要做实体解析,现在完全没有这层。
- **验收标准**:一个 `SecurityMaster` 式的映射表(`external_id, external_id_type, symbol, valid_from, valid_to`),支持按日期查询"当时有效"的映射;至少覆盖一次真实的并购/退市案例作为测试。

### 2. 另类数据接入层

- **现状**:只有传统 OHLCV(EODHD/Yahoo/CCXT/jqdata)+ 宏观时间序列 + A 股 PIT 基本面。没有新闻、社交媒体、供应链、信用卡交易、券商研报等另类数据。
- **动机**:视频强调另类数据是近年因子挖掘的主要增量来源,传统数据竞争已经太激烈。
- **验收标准**:接入至少一个真实另类数据源(建议从免费/低成本的新闻情绪或社交热度数据起步),走完整的 `DataProvider` 声明式接入(`data_requirements` + provider 解析),产出至少一个进入 `run_experiment` 闸门的候选 alpha(即便最终 REJECT,流程要跑通)。
- **数据可达性备注**:执行沙箱当前只放行 `raw.githubusercontent.com`,新数据源需要先确认可达或标注扩 allowlist 需求(同主 BACKLOG 的数据可达性纪律)。

### 3. 分布式计算引擎(Spark 或轻量等价物)

- **现状**:所有计算是单机 pandas/DuckDB/NumPy,没有跨机器并行计算路径。
- **动机**:视频里"15 年历史、几千标的的因子跑批半天到一天完成"依赖 Spark 式分布式计算;本仓库目前的因子计算规模(90~几千标的、单市场)还没触到单机瓶颈,但 zz1000(2781 只)+ 多市场组合已经在逼近。
- **验收标准**:不必上 Spark 全家桶(过重),先评估轻量选项(Polars 惰性 API、Dask、Ray)在一个真实慢任务(如 qlib mine 全 A 股 5 年)上的加速比;选型 ADR 落 `docs/adr/`。
- **备注**:这是纯工程投入项,不产出策略结论,优先级应低于 alpha 挖掘类工作,除非某个具体任务真的卡在单机算力上。

### 4. 带事务日志/版本化的存储层(Delta Lake 等价物)

- **现状**:`DuckDBStore`/`CsvBarStore`/`ParquetStore` 都没有 ACID 事务日志,也没有"按任意历史版本查询表"的 time travel 能力。
- **动机**:视频强调 versioning 对 point-in-time 复现性(供应商重述历史时只需覆盖对应分区)的价值;本仓库目前靠"CSV 只增不改 + vault 的 meta.json"部分模拟这个效果,但没有真正的事务保证。
- **验收标准**:评估 delta-rs(Rust 实现、无需 Spark 的 Delta Lake 读写库)接入 `market_data/` 或 `intraday/` 的可行性;若接入,需验证 time travel 查询 + 并发写入不冲突两个场景各有一个测试。
- **备注**:优先级不高——当前 CSV/Parquet 组合已经满足"研究可复现"的实际需求,除非并发写入成为真实问题。

### 5. 高性能内存时序数据库 + as-of join 一等公民

- **现状**:没有低延迟 tick 级存储;`pandas.merge_asof` 之类的操作不是框架里显式暴露、有测试覆盖的一等能力。
- **动机**:视频里 KDB+/Q 的核心卖点是原始速度 + as-of join,是撮合报价与成交、微结构研究的标准工具。
- **验收标准**:在 `quant.data` 或 `quant.core` 下新增一个显式的 as-of join 工具函数(哪怕底层就是 `merge_asof` 的薄封装),补充测试覆盖"用当时有效的报价匹配成交"这个场景;不建议接入真正的 KDB(商业授权重、本仓库规模用不上)。

### 6. 云基础设施迁移路径

- **现状**:只有一台 fornax 远程机器(SSH 访问),没有弹性云算力(AWS EC2 等价)、没有对象存储(S3 等价,`market_data/` 目前是 git 仓库本身)、没有托管计算平台(Databricks 等价)。
- **动机**:视频描述的从 on-prem 到云的迁移路径,是大型 propshop 的标配基础设施成熟度。
- **验收标准**:这条**暂不建议投入**——本仓库资金规模 < $0.5M(propshop),fornax 单机 + git 仓库的组合目前完全够用,云迁移的收益在当前规模下不明显。保留在这里作为"规模变大后的路线图项",不建议现在动手。

### 7. 网格作业调度器(HTCondor 等价物)

- **现状**:只有 `quant.scheduler.flows.daily`(Prefect 单机 flow),没有跨机器网格分发计算的能力。
- **动机**:视频里 HTCondor 负责把 KDB 之上的模型计算分发到整个机器网格。
- **验收标准**:同第 6 条,暂不建议投入——没有第 3 条(分布式计算)之前,网格调度没有意义;两者应按需一起评估,不单独立项。

### 8. 研究到生产的正式方法论交接文档规范

- **现状**:`research/*.py` note + `research/BACKLOG.md` 承担了部分"团队记忆"功能,但没有统一的"研究方法论交接文档"模板(视频里的 Word 文档角色:给未来做二次研究的人一份完整方法论记录)。
- **动机**:因子会衰减,未来的二次研究需要能完整还原"当初为什么这么设计"。
- **验收标准**:在 `docs/ideas/_template.md` 的基础上,评估是否需要给"已 confirmed、部署中"的策略补一个更正式的交接文档模板(不同于选题模板,聚焦"这个策略当前的设计决策 + 已知局限 + 下一步该往哪改");如果现有 `research-log.md` + BACKLOG 已经覆盖这个需求,就明确记录"不需要新模板"并关闭此条。

### 9. 按 vendor 独立的数据加载器框架

- **现状**:`data/ingest.py::load_bars` 是 cache-first 的单一入口,但没有把"每个 vendor 独立的更新频率/schema/转换 pipeline"抽象成统一的 `DataLoader` 接口——目前每个 `DataSource` 各自实现,更新调度靠 `seed_market_data.py`/`seed_macro_data.py` 脚本而非声明式配置。
- **动机**:视频描述的 data loader 是生产级一等组件,vendor 一多,重复的"拉取+预处理+落库+审计"逻辑应该收敛成一个可配置的框架而不是每次照抄。
- **验收标准**:只有在第 2 条(另类数据接入)真正落地、且暴露出明显的重复代码时才值得抽象——过早抽象违反"不要为假设中的未来需求设计"的原则,先积累 2-3 个真实 vendor 接入案例,再决定是否收敛成框架。

---

_首次归档 2026-07-09,来源:一段量化开发者经验分享视频的知识点整理(`docs/concepts/quant-dev-multifactor-and-infra.md`)。这份文件本身是文档知识轮的产物,按仓库惯例只记录候选方向,不代表已排优先级或已认领。_
