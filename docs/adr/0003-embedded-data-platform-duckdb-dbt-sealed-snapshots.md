# 数据平台化:DuckDB 仓库 + dbt 转换 + 封印快照,一次性编排(不上 DB 服务/常驻 daemon)

2026-07-12。契约层落地后(ADR 无关的 #210:`config/data_contracts` + 现实对账扫描),
下一个缺口是**转换与编排**:目前 raw→bars→panel 是**读时 Python 视图**,ingest **不触发**
任何下游,派生数据没有 schema 测试,也没有 history / rollback / lock。诉求是"pull 进来自动
触发清洗→派生视图,clear schema、可回滚、带测试 DB,用业界最规范的方式"。

本 ADR 定架构方向;落地是分阶段的(本轮只出 ADR + 一个跑通的薄切片)。

## 决策

**采用"现代数据栈"的嵌入式版本**——把已有的 DuckDB 提升为仓库,dbt 接管转换,编排走
一次性/命令式,history/rollback 用封印快照。核心约束:**在借来的 fornax 上零常驻服务、
零污染 host**(全局铁律),且对 <$0.5M propshop 不过度工程。

### 1. DuckDB = 仓库,且同时是测试仓库

DuckDB(已是依赖 `duckdb>=1.0`)是嵌入式 OLAP:直接读 parquet、SQL 视图、零服务运维。
**不上 DB 服务器**(Postgres/MySQL)——那要在借来的机器上跑常驻进程,违反铁律,且对我们
的规模是负担。DuckDB 最漂亮的一点:**生产与测试同一引擎**——测试就是 `duckdb.connect()`
一个临时文件、喂 fixture、跑同一套模型。"well tested with testing DB dependency" 在别的栈
里要 docker 起库,在这里是零外部依赖、CI 秒跑。

### 2. dbt-duckdb = 转换层(raw→staging→bars→panel 为 SQL 模型)

`raw→bars→panel` 从读时 Python 算,改成 **dbt 声明式 SQL DAG**:每层一个 model,带
`schema.yml` 测试(唯一/非空/取值域/关系/新鲜度)、血缘图、增量物化、文档。"call view to
get 派生 data" 直接就是 dbt model。dbt 放在**隔离的独立 `warehouse/` uv 项目**(自带
`pyproject.toml` + `uv.lock`,沿用 qlib_lab 的一向式隔离:`src/quant` 零 dbt 依赖、主 env
不装 dbt;删除 = 删 `warehouse/` + 一个 CI job)。**为什么不是主 env 的 `[warehouse]` extra**:
dbt-core 会连带 bump 共享工具链(mypy/protobuf 等),放进根锁文件曾静默升级 mypy、打挂无关的
strict 检查——独立锁文件是唯一干净的隔离。契约层(`config/data_contracts`)与 dbt
`sources` 收敛:契约声明源、dbt sources 引用同一批数据集。

### 3. 编排 = 一次性 / 命令式,不上常驻 daemon

**关键决策(直接回应"pull 完就停"):不跑常驻编排器。** Dagster/Prefect 的常驻 daemon 是为
**无人值守定时 + sensor 轮询**存在的;我们只在开发时交互、要的是"pull→干活→退出"。因此:

- 核心循环连 Dagster/Prefect 都不需要——**dbt 自带 DAG + 选择性重建**:
  `dbt build --select cn.price+` 只重建 cn.price 的下游。一次性、跑完退出。
- 入口 `quant pipeline run <dataset>` 串:`ingest 增量 → contract validate(不过闸即停)
  → dbt build --select <dataset>+ → dbt test → seal`。一条命令,跑完就停。
- Prefect(已有 `quant.scheduler.flows`)只在哪天要**无人值守定时**时才加;即便那时,
  cron + 这个一次性入口也够,不必上 daemon。

### 4. history / rollback / lock = 封印快照(sealed snapshot)

业界的 `_SUCCESS` marker(Spark)/ commit log(Delta/Iceberg)核心思想,极简手搓:

- raw 分区**不可变 + append-only**。
- 一批 ingest+validate 过关 → 写封印清单 `_sealed.json`(批次 id / 时间 / 行数 /
  checksum / 契约 verdict)。下游**只读已封印**分区 → 这就是"锁"。
- **回滚** = 一个 `CURRENT` 指针指回上一封印;派生表从封印的 raw 重建(派生永远可从 raw 重造)。
- 真要行级时间旅行再上 **Iceberg**(它就是把这套形式化);现在 YAGNI。

## 为什么不是……

- **Postgres/MySQL 服务器**:常驻进程污染借用 host、要运维、对单机 propshop 过度。DuckDB 嵌入式覆盖全部需求。
- **Dagster/Prefect 常驻 daemon**:为无人值守而生;我们开发时一次性跑完即停,dbt 的 DAG 已给选择性重建。等真有无人值守定时需求再说。
- **Apache Iceberg(现在)**:真时间旅行/ACID,但对当前研究阶段是重工程;封印快照先覆盖 lock/rollback,Iceberg 留作后续形式化。
- **Databricks medallion(bronze/silver/gold)**:与 ADR-0002 同因——raw/bars/panel 已是本仓领域名词,不引新 jargon。
- **一次性大重写**:改成分阶段——本 ADR + 薄切片验证,再逐数据集迁移;读时 Python 视图与 dbt 模型可共存过渡。

## Consequences

- 新增**独立 `warehouse/` uv 项目**(自带 `pyproject.toml` + `uv.lock`,`dbt-duckdb` 只在此解析)+ 一个隔离 CI job(仿 qlib-lab,`working-directory: warehouse` + 自有 `uv sync`);主 env 与根锁文件不含 dbt。
- 薄切片(本轮):`cn.price` 源 → `stg_cn_price`(清洗:去 paused、pre_close 真收益)→ `bars_cn`(复权)+ schema 测试,用 DuckDB 临时库当测试仓库端到端跑通,当迁移模板。
- 封印快照(`quant.data.snapshot`:`seal` / `current` / `rollback`)与 `quant pipeline run` 入口为后续阶段,ADR 定契约、分阶段实现。
- 契约层与 dbt sources 收敛(单一数据集声明出处),不做两套。
- 物理数据根、fornax archiver 不变;编排入口在本地/fornax 一次性跑,不引常驻服务。
