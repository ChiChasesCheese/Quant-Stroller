# 实验 ledger 保持 parquet-per-run 事件日志,不迁 RDBMS;scoreboard 是派生投影

2026-07-14。有人问:实验总账 ledger(当前 **223 个 parquet、每个 1 行、共 2.2 MB**,
每 run 一文件 + `load_ledger` 全量 glob + DuckDB `union_by_name`)是否"不好维护 + 检索",
该搞成数据库。本 ADR 记下**为什么刻意不迁**——省得下个 session 重问,也把这个判断
泛化成跨子系统的原则。

## 决策

**ledger 保持 append-only、parquet-per-run 的形态,不迁关系库/单个可变库。**
区分两层写清:

- **ledger = 不可变事件日志(写模型)**:一次 `run_experiment` 追加一个不可变文件
  `research/ledger/{exp_id}.parquet`,原子 `os.replace` 落盘(`src/quant/experiment/ledger.py:22-24`)。
  这是判决数字的**唯一事实来源**。
- **scoreboard / family_history / cum_trials / DSR = 派生投影(读模型)**:在日志之上
  算出来的聚合/排行/累计(`ledger.py:39-78,162-217`)。它们**不是事实来源**,现规模每次
  全表重算即可;真变重再按 ADR-0003 的 DuckDB+dbt 物化成派生 mart——**底层事件日志的
  存储形态不动**。

感知到的"难维护"根源**不是存储格式,是语义一致性**:family 别名(`mvt_mom ≡
macro_vol_target_momentum` 虚增记分板,票 `qs-dgj`)、三库引用完整性(票 `qs-p5y`)、
schema drift(legacy 行缺列,靠 `union_by_name` 兜底)。这些用**验证 + 一张 canonical
family 注册表 + 写入期 schema 契约**解决,与盘在哪种介质**无关**——换 DB 一个都不治
(DB 不会替你合并别名)。

## 为什么不是……

- **Postgres/MySQL/任何 DB 服务器**:同 ADR-0003——常驻进程污染借用的 fornax、要运维、
  对 <$0.5M 单机 propshop 过度。且 223 行全扫是微秒级,省下的查询时间≈0(backlog 里
  **没有一张"ledger 慢"的票**)。净负收益。
- **单个可变 parquet / SQLite 单库**:会**请回写竞争**。现在每 worker 写自己那一个不可变
  文件 + 原子 rename,是**白得的无锁并行写**——fornax/本地各写各的、幂等直推 git main、
  读者永不见半写文件。合成一个可变文件/单库,这个属性全丢。
- **现在就把 scoreboard 物化成 mart**:YAGNI。223 行 pandas groupby 是瞬时。等 scoreboard
  分段 / factor-report join / web 三个 dashboard 都在重复 glob 上千文件时再做,且做时
  **只加派生 mart、不碰写路径**。

**对标 hedge-fund level**:连 Man Group 这种巨头都没把研究数据放进 RDBMS——自建的
ArcticDB 是对象存储(parquet)之上的**版本化列式层**,且**明确"放弃隔离性(isolation)"**
换并行写敏捷。触发"需要自建 DB 那层"的阈值是**十亿~万亿行/天的 tick、上千并发研究员**,
我们差 6~9 个数量级。业界形态本就是 **不可变日志 + 派生视图**,不是可变关系库;
parquet-per-run 已经天然处在这个形态里。

## 泛化:write model = 不可变事件日志 / read model = 派生投影

这个判断不止于 ledger。全仓排查后,同一根轴上的对照:

- **正面同构(已经是对的形态)**:`vault`(每对象一不可变目录 + parquet/meta,id 冲突拒写,
  `src/quant/vault.py:113-119`)、`papertrack`(确定性重放的可复现投影,重写 byte-identical、
  `src/quant/papertrack/track.py:181-182`)、`macro store` 与 `sp500 PIT` 成分(可修订/静态
  事实源 + 派生按读掩码,`data/macro/store.py:50-66`、`data/universe.py:47-52`)。
- **投影物化的正面样板**:`factor catalog`(`src/quant/alpha/catalog.py:463-482`)——物化昂贵的
  构建快照(`research/catalog/`),但 **ledger-status 判定永不烘焙进快照、每读实时 join**
  (`catalog.py:471-475`)。这正是 scoreboard 将来"该物化"时要对标的终态:稳定部分物化、
  易变判定每读重算。
- **反面教训(违反同一原则)**:
  - `insights` 六档归档(`src/quant/scout/insights.py:242-263`):按**日一文件** +
    read-modify-write 整文件回写,并发写会 lost-update——"该 append-only 的事件流用了
    可变单文件",只是粒度是"按日",当前靠单写者 cron 掩盖。与 ledger 的 per-run 不可变
    文件恰成对照。
  - `research/backlog/tickets.jsonl`:从 beads(dolt)派生的投影被冻结成一次性 committed
    镜像、无回同步,dolt 后续变更必然使它漂移(好在已被正确**标注为"镜像"而非事实源**,
    `research/backlog/README.md:24-25`)。

一句话原则:**先问"这是事实来源还是它的投影"。事实源做成不可变、append-only、一记录
一文件(无锁并行、可推 main);投影别当事实源持久化、别把每读全表重算当天经地义——重了
用 ADR-0003 的 dbt mart 物化。语义一致性(别名/引用/schema)是验证问题,永远不是"该上 DB"
的存储问题。**

## Consequences

- ledger 写路径与 `research/ledger/*.parquet` 扁平布局**不变**。
- CONTEXT.md 术语表补上 **ledger = append-only 事件日志(写模型)** 与新增
  **scoreboard/family_history = 派生投影(读模型)** 的区分。
- ledger 的语义一致性走 `qs-dgj`(family 别名归一)/`qs-p5y`(三库引用闸)+ 写入期 schema
  契约,**不以迁存储为手段**。
- 未来若 scoreboard 读侧变重,它作为 **ADR-0003 `warehouse/` 的一个派生 mart** 落地
  (以 `research/ledger/*.parquet` 为 dbt source,物化 cum_trials/DSR/别名归一),
  对标 factor catalog 的快照模式;**写路径仍不动**。
- 泛化时发现 `insights` 的 per-day 可变单文件写竞争(C 类)是本 ADR 范围外的独立候选,
  留作 backlog 选题(粒度改 per-item 不可变追加即消除写竞争),不在本轮处理。
