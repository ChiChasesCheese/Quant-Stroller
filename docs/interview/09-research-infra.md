# 9 · 研究基础设施

> 一句话定位:这一章就是 quant dev JD 的正文——把模型变成可测试、可部署的生产软件。

!!! abstract "本章 20%(读完这个盒子拿到 80%)"
    - 研究平台同时服务三种人,三种压力方向相反:researcher 要快、trader 要可控、engineer 要可复现。**架构的工作不是取中点,而是给每种压力一个不会污染另外两种的出口。**
    - 数据面只有一份契约:**raw → bars → panel**。`raw` 是**唯一物化实体**(vendor 原样归档,只进不改),`bars` 和 `panel` 是 **schema-on-read 的逻辑视图**。换来的是「修 bug 不用回填」,付出的是每次读都要重算。
    - **`bars` 是 vendor-agnostic 的汇合点**:过了它,下游再也不问数据来自哪家。判断一个数据层设计好不好,就看这条线画在哪里。
    - 纪律要由**机器**执行:AST 扫描禁止 data 层以外出现 raw 路径常量,legacy 违规者进一张**只许缩不许涨**的白名单(`tests/data/test_layer_discipline.py:29`)。
    - **静默降级是研究数据面最危险的便利**:`RawSource` 在非宿主机抛 `RawUnavailableError`,绝无 vendor 回退;而「store 在但没这只票」返回空帧——两种情况**显式区分**(`src/quant/data/sources/raw_src.py:39`)。
    - **前视不该靠 code review 抓,该靠一个能自动跑的不变量抓**:按 rebalance 周期截断历史重算信号,**NaN 模式翻转本身就是前视信号**(`src/quant/experiment/gates.py:28`)。
    - 两个回测引擎不是冗余,是**成本分层**:向量化引擎便宜到能跑几千次(做筛选),事件驱动引擎贵到只配跑幸存者(做确认)。**双闸** = research AND execution 才算 `confirmed`。
    - **并行化的验收标准是「结果不变」,不是「跑得更快」**——并行与串行必须 bit-identical,并由测试钉住(`src/quant/alpha/library.py:270`)。
    - **ledger 是 append-only 事件日志(写模型),scoreboard 是读时重算的派生投影(读模型)**;实验追踪是 sidecar,**sink 挂掉不许阻断研究闸**。
    - `deployable = confirmed AND incubation.passed`。**回测能骗你的最后一件事是「历史本身已经过期」**,唯一解药是决策之后的前瞻时间。

---

## 9.1 三个使用者,三种互相打架的压力

一个研究平台的设计难点不在技术,在于它同时是三个人的工作台,而这三个人要的东西方向相反。面试里被问「你怎么设计研究平台」,先说出这张表,比直接画组件图高一个档次。

| 使用者 | 他要的 | 这个压力单独作用会把架构推成什么 | 不被推垮的做法 |
| --- | --- | --- | --- |
| **researcher** | 快、灵活、随手改一行就能重跑 | 脚本直接读文件、参数散落在 notebook、结果存在本地某个 csv | 把「灵活」限制在**声明层**:改公式随便改,但取数必须声明、判决必须进 ledger |
| **trader** | 可解释、可控、能立刻停 | 在研究代码里到处塞开关和 dashboard 钩子 | 控制权放在**执行侧**(kill-switch、pair-lock,见[第 8 章](08-market-microstructure.md)),研究侧只提供**读模型**投影 |
| **engineer** | 可复现、可维护、别半夜叫我 | 全部冻结、每次改动都要人评审 | 用**机器闸**替代人肉评审:AST 契约、import 契约、不变量测试 |

三组冲突的具体化解点:

| 冲突 | 谁 vs 谁 | 本仓的裁决 |
| --- | --- | --- |
| 「我就跑一次试试,别记账」 | researcher vs engineer | 拒绝。诚实 `n_trials` 是硬闸,连写 scratch ledger 都要**连主账一起读**才算计费(`src/quant/experiment/ledger.py:154`) |
| 「给我在研究代码里加个实盘开关」 | trader vs engineer | 拒绝。研究面与执行面在 import 图上**互不可达**,`quant.alpha` 与 `quant.broker` 是 independence 契约 |
| 「事件驱动引擎太慢,能不能只跑向量化」 | researcher vs trader | 部分接受:**便宜引擎跑筛选,贵引擎只跑幸存者**——这是 9.4 的成本分层 |

---

## 9.2 数据面契约:raw → bars → panel

这是全书最能体现「领域建模」的一段:三个词,一条不能越的线,以及一个由 CI 执行的纪律。

### 三段各是什么

| 段 | 是什么 | 物理形态 | 谁能碰 |
| --- | --- | --- | --- |
| **raw** | vendor 原样归档,一个字节不改 | **真 parquet,唯一物化实体**;只进不改 | 只有 data 层;研究代码**绝不直接开 raw 文件** |
| **bars** | 单标的规范复权序列 `[ts, ohlcv]`,UTC 排序、去重 | **逻辑视图**,读时由 vendor adapter 现算 | 所有下游;这是 **vendor-agnostic 的汇合点** |
| **panel** | 对齐的 date×code 横截面 + PIT 掩码 + 清洗 | **逻辑视图**,读时按 market 现算 | 横截面研究 |

这张图回答:一份 vendor 文件走到一个因子值,中间哪一步是磁盘、哪一步是内存、以及 vendor 名字在哪里消失。

```mermaid
flowchart LR
    V1["vendor A 归档"] --> R["raw 目录 · parquet · 唯一物化"]
    V2["vendor B 归档"] --> R
    V3["jqdata 归档"] --> R
    R --> A1["adapter A"]
    R --> A2["adapter B"]
    A1 --> B["bars · 单标的规范序列 · 逻辑视图"]
    A2 --> B
    B --> P["panel · date x code + PIT 掩码 · 逻辑视图"]
    B --> S["单标的策略"]
    P --> F["横截面因子"]
    F --> G["闸门与 ledger"]
    S --> G
```

**「vendor 名字在 `bars` 这一步消失」是这张图的全部意义**。换数据商 = 写一个新 adapter,`bars` 以下一行不改。判断候选人有没有做过真数据平台,就问他这条线画在哪里——画在 `panel` 上(每个 vendor 一套横截面逻辑)是常见的错误答案,它会让「换 vendor」变成「重写研究代码」。

### schema-on-read 的取舍(必须能说出代价)

| | 物化 bars/panel | **schema-on-read(本仓选择)** |
| --- | --- | --- |
| 存储 | 三份真相 | **一份真相**(只有 raw) |
| 修 adapter bug 之后 | 必须回填,而且要记得回填**哪些**衍生品 | 下次读自动是新逻辑,**零回填** |
| 读取延迟 | 快 | 每次重算的 CPU 成本 |
| 一致性风险 | 衍生品可能与 raw 不同步且**无人察觉** | 结构上不可能不同步 |
| 适用条件 | 读多写少、重算昂贵 | **研究工作负载:adapter 逻辑还在演化** |

诚实的边界:这个取舍随规模翻转。当 raw 大到重算一次 panel 要几十分钟、且 adapter 逻辑已稳定,物化就赢了。面试里能主动说出「我这个选择在什么条件下会变错」,比坚持它永远对得分高。

### 纪律由 CI 执行,不由自觉执行

契约写在文档里等于没写。本仓把它变成一个 AST 扫描的测试(`tests/data/test_layer_discipline.py:26`):

- 禁止 `quant.data` 以外的模块出现 `CN_DATASET` / `~/dataset` / `data_lake` / `raw/eodhd` 这类**路径常量**,也禁止导入 `quant.data.sources`;
- docstring 与注释不算违规——**讲解一条纪律不该被这条纪律罚**;
- 已存在的 legacy 违规进白名单,而白名单是**只许缩不许涨**的(`tests/data/test_layer_discipline.py:29`)。

这个闸的出身值得当故事讲:一个内联重复实现的基本面取数函数,毒害了四个脚本的判决。**这条测试是正确性闸,不是风格闸**——它拦的不是「代码不好看」,是「同一份取数逻辑有第二个实现,而两个实现会分叉」。一次 PR(#187)因为探针脚本直接读 raw 而被**关闭**而不是合并:合进去会让**所有后续 PR** 的这道闸变红,「诚实 > 清空计数」。

### 复权基准:为什么两种口径都要留

| 基准 | 用途 | 用错的后果 |
| --- | --- | --- |
| `adjusted`(默认) | **一切以收益为标签的研究** | 用 raw 做收益研究 = 拆股日一个 −66% 的假崩盘(见[第 8 章](08-market-microstructure.md)) |
| `raw`(as-traded) | 审计公司行动、与 vendor 原始打印对账、复现当日**真实价格带**(涨跌停、tick size、名义金额) | 用 adjusted 算涨跌停 = 把历史价格重标过的数字拿去和当年的板价比 |

一句话答法:**收益用复权价,约束用原始价;两个口径服务两个不同的问题,合并成一个必然有一边是错的。**

### fail-closed:两种「没有数据」必须显式区分

```python
# src/quant/data/sources/raw_src.py:39 —— 两种「空」不是同一种空
# 1) raw store 根本不在这台机器上  -> RawUnavailableError(硬失败)
# 2) store 在,但没有这只票的档案 -> 返回空 DataFrame(正常结果)
```

如果两者都返回空帧,一次「在笔记本上误跑了本该在数据主机上跑的批」会静默产出一批「所有票都没数据 → 全样本为空 → 闸门给出一个看起来正常的 REJECT」。**而且绝无 vendor 静默回退**:配置说读 raw 就是读 raw,不会因为读不到就偷偷去调 Yahoo 换一份口径不同、时钟不同的数据回来。

命题:**静默降级是研究数据面最危险的便利。** 执行侧的静默降级会亏一次钱(见[第 8 章](08-market-microstructure.md)「没有 live adapter 不许退回 paper」),研究侧的静默降级会污染此后所有基于它的判决,而且没有报错可以追。

---

## 9.3 PIT 与前视偏差:把 code review 换成不变量

**PIT(point-in-time)**:任何值只在**公布日之后**可见。违反即前视。这是 quant 面试的必问项,而且面试官通常会追问「你怎么**知道**你没有前视」——「我很小心」是零分答案。

### 四种最常见的泄漏

| 泄漏 | 长什么样 | 为什么难发现 | 检测手段 |
| --- | --- | --- | --- |
| **今日成分股回填历史** | 用今天的 HS300 名单跑 2015 年的横截面 | 结果好得很自然——你只测了活下来的公司 | 必须用 PIT 成分快照;这是**生存者偏差**的主要入口 |
| **财报用报告期而非公布日** | Q1 数据挂在 3-31,实际 4-28 才公布 | 只错一个月,曲线依然平滑 | as-of join 到公布日;所有基本面轴强制带 `announce_date` |
| **全样本标准化** | 用整段历史的均值方差做 z-score | 数值范围看着完全正常 | 只允许扩张窗口或滚动窗口统计量 |
| **用未来数据填 NaN** | `fillna(method="bfill")`、插值、全样本中位数填充 | **一行 pandas,评审最容易放过** | 截断不变性闸(下文) |

### as-of join 是工程原语

前三种泄漏的统一解法是同一个原语:**把「哪天可见」变成 join key**。

```python
# 说明性:左边是交易日,右边是带公布日的基本面事件
# 语义 = 对每个交易日,取「公布日 <= 该交易日」的最近一条
merged = pd.merge_asof(
    trading_days.sort_values("date"),
    facts.sort_values("announce_date"),
    left_on="date", right_on="announce_date",
    by="code", direction="backward",   # backward 是唯一正确的方向
)
```

`direction="backward"` 这个参数就是整段 PIT 纪律的物化:写成 `"nearest"` 就是前视,而两者只差一个字符串。**所以它不能靠人记住,得有一个闸在下游兜住。**

### 截断不变性闸:一个能自动跑的前视检测

这张图回答:怎么在不读策略代码的前提下,证明它没有偷看未来。

```mermaid
flowchart TD
    A["完整历史 bars"] --> B["在完整样本上算信号 S_full"]
    A --> C["按 rebalance 周期截断到 t"]
    C --> D["只用 t 之前的数据算信号 S_trunc"]
    B --> E{"比较 S_full 与 S_trunc 在 t 之前的部分"}
    D --> E
    E -->|"数值不同"| F["FAIL 信号用到了 t 之后的数据"]
    E -->|"NaN 模式翻转"| G["FAIL 未来数据把 NaN 填掉了"]
    E -->|"逐点一致"| H["PASS"]
```

分支 G 是这道闸最漂亮的地方(`src/quant/experiment/gates.py:28`):**NaN 模式的翻转本身就是前视信号**,而且它抓的正是最难用肉眼抓的那一类。滚动窗口在完整样本里被后面的数据填满了,截断之后窗口不足就该是 NaN;如果截断后**反而没有 NaN**,说明信号里有一条路径从未来取了值。数值可以碰巧接近,**NaN 的有无是布尔的,骗不了人**。

配套的因果性保证在适配层:两种策略接口被编译成统一的 `SignalFn`,而且**每次调用都在截断后的 bars 上重算**,而不是在完整序列上算一次再切片(`src/quant/strategy/adapter.py:56`)。这两件事的区别就是有没有前视。

命题:**前视不该靠 code review 抓,该靠一个能自动跑的不变量抓。** 评审能抓住 `bfill`,抓不住「某个 vendor 的字段在归档时就已经是修订后的值」。闸不关心原因,只关心「截断后结果变了没有」。

---

## 9.4 回测引擎的两种范式

高频考点。给对比表,并且**主动说出各自的系统性偏差**——只说「向量化快、事件驱动准」是本科答案。

| | **向量化**(`src/quant/backtest/engine.py:1`) | **事件驱动**(`src/quant/backtest/nautilus_engine.py:44`) |
| --- | --- | --- |
| 计算形态 | 纯矩阵:`weights × returns − turnover × cost` | 逐事件推进撮合与账本 |
| 单次成本 | 毫秒–秒级,能跑**几千次** | 分钟级,只配跑**幸存者** |
| 适合做什么 | 统计闸:purged-CV、DSR、PBO(见[第 10 章](10-statistics-honesty.md)) | 执行确认:成交、部分成交、订单状态 |
| **系统性偏差** | 假设按收盘价成交、流动性无限、无部分成交、无订单簿、无拒单 | 偏差小得多,但**依赖你喂进去的撮合假设**,不是免费的真相 |
| 依赖 | 只有 NumPy/pandas | optional extra,**懒导入** |

引擎工厂把这个分层写进了类型(`src/quant/backtest/__init__.py:25`):`engine_for("research")` 给向量化引擎,`engine_for("e2e")` 才**懒导入**重依赖。懒导入不是性能优化,是**依赖边界**:没装执行 extra 的开发机、CI 的研究 job,都不该因为一个 import 就挂掉。

### 双闸:成本分层的判决版本

这张图回答:一个想法从提出到可以下真钱,要付几次钱、每次付给谁。

```mermaid
flowchart TD
    I["想法 · 声明式 AlphaDef"] --> R["research 闸 · VectorEngine"]
    R -->|"REJECT 343"| X["进 ledger 留痕 · REJECT 是交付物"]
    R -->|"PASS"| E["execution 闸 · NautilusEngine e2e"]
    E -->|"差异无法解释"| X
    E -->|"通过"| C["confirmed"]
    C --> N["incubation · paper track 上活满 min_days"]
    N -->|"未满或漂移"| X
    N -->|"通过"| D["deployable"]
```

`promote` 的顺序是刻意的(`src/quant/experiment/promotion.py:1`):**research 闸先跑,只有幸存者付 e2e 闸的钱**。REJECT 也进 ledger——被拒的实验同样消耗多重检验预算,不记账就等于偷偷降低了后续的门槛。

### backtest-live parity 怎么做

「你怎么保证回测和实盘是同一个东西」这题,标准答法是**同一策略、同一段历史、两条路径、比对成交与净值,差异必须能逐项解释**。工程上的关键在于让两条路径共享同一个信号语义:`signal_source="incremental"` 让事件驱动引擎**复刻 live 的截断语义**——live 里策略每根 bar 只看得到到此刻为止的数据,回测里也必须如此。

允许存在的差异 vs 必须归零的差异:

| 差异来源 | 允许存在? | 处理 |
| --- | --- | --- |
| 成交价与收盘价的偏离 | 允许 | 这正是 e2e 闸要量化的东西 |
| 部分成交、拒单 | 允许 | 记入执行成本,与 `cost_profile` 对照 |
| **信号值本身不同** | **不允许** | 这是 bug:同一时刻同一数据必须给同一信号 |
| **持仓账本对不上** | **不允许** | 这是 bug:先查复权口径,再查时区 |

架构上还有一个值得说的动作:purged/embargo 的切分函数被**下沉**到 `src/quant/core/research.py:20`。原因不是复用,是**打破 backtest ↔ experiment 的循环依赖**——两边都要用它,谁 import 谁都会成环。把共享的**纯函数**下沉到一个更底的中立模块,是解环最便宜的手法(架构治理的通用讨论见[第 7 章 · 领域建模与架构治理](07-domain-modeling.md))。

---

## 9.5 因子流水线:为什么「声明数据需求」比「直接取数」强

一个因子在本仓里是一个**声明式工件**,不是一段脚本:公式 + `data_requirements` + market + 诚实 N。provider 负责把声明解析成一个 bundle,队列负责把 bundle 喂给闸门。

这张图回答:加一根新的数据轴(比如资金流、期权持仓)需要改几个地方。

```mermaid
flowchart LR
    D["AlphaDef · 公式 + data_requirements + market + n_trials"] --> P["provider 解析"]
    P --> P1["价格轴"]
    P --> P2["基本面轴"]
    P --> P3["新轴 · 只需新增一个 provider"]
    P1 --> BU["bundle"]
    P2 --> BU
    P3 --> BU
    BU --> Q["队列 · 零改动"]
    Q --> GA["闸门链"]
    GA --> LE["ledger 判决"]
```

| | 脚本里直接取数 | **声明 `data_requirements`** |
| --- | --- | --- |
| 缓存 | 每个脚本自己缓存,口径各异 | 按声明缓存,同 bundle 复用 |
| 并行 | 不知道要读什么,只能串行或盲目并发 | 需求已知 → 可预取、可分组、可并行 |
| 缺数据 | 静默产生空列或 NaN,闸门照跑 | **`LookupError` 当场炸**,而不是喂一列空值给闸 |
| 审计 | 得读代码才知道用了什么 | 判决行里就带着它用了哪些轴 |
| **加一根轴** | 每个消费方各改一次 | **加一个 provider,队列零改动** |

最后一行就是扩展点设计的**验收标准**:一个自称可扩展的架构,要用「新增一种东西时改动的文件数」来检验,不是用「有没有基类」来检验。

**幂等**:`AlphaDef.content_id()` 是内容哈希——`aq_<market>_<family>_<sha1(formula|market|reqs)[:8]>`(`src/quant/alpha/spec.py:37`)。同一个想法提交两次自动跳过,而且 id 里带 `family`,让**多重检验记账**天然按方向聚合(family 与诚实 N 的规则见[第 10 章](10-statistics-honesty.md))。内容哈希做幂等键在本仓出现了三次:数据工件用 `sha256(hash_pandas_object(...))[:16]` 当版本号、**文件名即版本**(`src/quant/data/artifacts.py:70`),想法漏斗用 `sha1(source:natural_key)[:12]`。

一句话答法:**断点续跑的正确实现是幂等键,不是 `--resume` 标志**——标志要求人记得加,幂等键让重跑天然安全(ADR-0006)。

---

## 9.6 规模化执行:并行的验收标准是「结果不变」

因子闸是 CPU-bound 的,所以用进程池扇出(joblib `Parallel(backend="loky")`,`src/quant/experiment/alpha_queue.py:205`)。两个坑值得原样搬进面试:

| 坑 | 现象 | 修法 | 锚点 |
| --- | --- | --- | --- |
| **worker 复用导致陈旧缓存** | 进程池会复用 worker,进程内的全局 bundle 缓存**跨任务存活**;第二批任务读到第一批的数据 | 缓存 key 加 `run_id` 命名空间 | `src/quant/experiment/alpha_queue.py:129` |
| **子进程不继承父全局** | 父进程注册的 FactorSpec registry 在 child 里是空的(spawn 语义),因子名解析不到 | 在 child 里**重新 seed** 注册表 | `src/quant/experiment/alpha_queue.py:146` |

这两个坑是同一件事的两面:**进程池的进程既不是全新的,也不是父进程的副本。** 它比线程多了隔离,比 fork 少了继承——所有依赖「进程启动状态」的代码都要为这个中间态重新想一遍。

第三条纪律最重要:

```python
# n_jobs == 1 时走进程内共享 bundle 缓存(src/quant/experiment/alpha_queue.py:202)
# 但两条路径的输出必须逐位相同,由测试钉住(src/quant/alpha/library.py:270)
```

**命题:并行化的验收标准是「结果不变」,不是「跑得更快」。** 一个并行版本比串行快 8 倍但结果差 0.3%,是**负资产**——你从此不知道该信哪一份判决,而且这个差异会在某次汇报里以「上次不是这个数吗」的形式爆发。所以本仓的并行路径与串行路径必须 bit-identical,并且这条断言是一个测试而不是一句承诺。

顺带一个常被问的分流判断:

| 负载 | 用什么 | 本仓实例 |
| --- | --- | --- |
| CPU-bound(闸门、矩阵回测) | 进程池 | `src/quant/experiment/alpha_queue.py:205` |
| IO-bound(vendor 归档抓取) | 线程池 | `scripts/eodhd_archive.py:322` |
| 单机重复读同一份小对象 | `lru_cache` / `cached_property` | 配置 `src/quant/config.py:92`、交易日历 `src/quant/core/clock.py:91`、大矩阵惰性加载 `src/quant/data/sources/npz_matrix_src.py:37` |

---

## 9.7 结果存储与可复现:写模型、读模型、旁路

### ledger 是事件日志,不是数据库

| 属性 | 选择 | 理由 |
| --- | --- | --- |
| 形态 | **append-only,一次 run 一个不可变 parquet** | 判决是事件,不是可编辑的行 |
| 写入 | 写临时文件后 `os.replace` **原子替换** | 无锁并行写:N 个进程同时跑闸不需要协调 |
| 读取 | glob 全部 parquet,`union_by_name` 合并 | 列演化不破坏历史(`src/quant/experiment/ledger.py:99`) |
| 规模 | 223 个文件共 **2.2 MB** | ADR-0004 的判决:这个规模上,RDBMS 换来的是运维负担而不是能力 |

**为什么不迁 RDBMS** 是一个真实被问过的问题,答案值得背:append-only + 原子写 + 派生投影这套组合,在当前规模下已经给了数据库的全部好处(并发写、一致读),而没有引入一个必须运维的进程。**写下这条 ADR 的动机之一就是「省得下个 session 重问」**——架构决策记录的价值一半在决策本身,一半在止损重复讨论。

### CQRS:scoreboard 是投影,不是事实

`scoreboard()` **读时重算,绝不持久化**(`src/quant/experiment/ledger.py:337`)。这条纪律的收益在一次真实事故里兑现:一个 macro overlay 的 PASS 与横截面 alpha 同榜显示,被读成「6 个 alpha 通过」,实际上是 2–3 个 overlay 的重复别名(ADR-0001)。

修法值得完整讲,因为它演示了**「改数据模型」和「改存储拓扑」哪个才是对的**:

- 错误的修法:拆成两个 ledger。这会打碎 per-`family` 的累计多重检验记账——同一方向的尝试散在两处,累计 N 会被低估。
- 正确的修法:**加一个 `stack` 维度**(`alpha | overlay | book`),投影按它分组。
- 字段刻意叫 **`stack` 而不是 `layer`**:`layer` 已经被数据分层(raw/bars/panel)占用,**一词两义正是这次混淆的根**(命名纪律见[第 7 章](07-domain-modeling.md))。

因为投影不是事实来源,**换一个投影不需要迁移任何数据**;如果 scoreboard 当初被持久化了,这次修复就变成一次带回填的 schema 迁移。

### 存储拓扑也能酿成研究事故

ledger 的根路径曾经是一个裸 `Path`,于是一次 run 可以静默落在 canonical 历史**之外**。后果不是丢数据,是**累计 DSR 惩罚被静默低估**——因为累计 trials 是从历史推导的,碎片化的历史 = 更少的 trials = 更宽松的门槛(ADR-0009)。

三条修法:

1. 裸 `Path` 换成 `LedgerRoot` 值对象 + 三级回退的 `readable_ledger()`(`src/quant/experiment/ledger.py:48`、`src/quant/experiment/ledger.py:115`);
2. canonical 根默认在 `~/.quant/ledger`,**住在 worktree 之外**——`git clean` 清不掉,换分支不影响;
3. **never-lenient 记账**:即使显式写 scratch ledger,计费时也**连 canonical 一起读**(`src/quant/experiment/ledger.py:211`)。换一个 root 永远买不到更便宜的 DSR 罚。

命题:**灾难会从你想不到的方向进来——这一次是存储拓扑。** 一个「把数据放哪」的问题,变成了一个「统计门槛被悄悄放宽」的问题。

### 实验追踪是 sidecar,不是权威

MLflow / W&B 这类工具在本仓的位置被明确限定(`src/quant/experiment/tracking.py:22`):把 ledger 行**投**过去,判决权威**绝不迁移**,而且——

```python
# src/quant/experiment/tracking.py:22 —— sink 失败被吞并 log,不得阻断研究闸
# 未知 backend 也不抛错:warn 之后退回 Null 实现(:103)
```

**命题:可观测性组件挂掉不能让主流程挂掉。** 一个因为追踪服务器超时而失败的研究批次,是把「看结果的工具」变成了「产生结果的前置依赖」——这是依赖方向反了。同一模式在本仓出现三次:`NullTrackingSink`、`NullDecaySink`、以及接线处的 `sink or NullDecaySink()`,让「没配置」和「配置了但挂了」走同一条安全路径。

---

## 9.8 怎么测一条研究管线

测试策略是 quant dev 面试里区分度极高的一段,因为多数候选人只会说「写单元测试」。本仓的规模:**477 个测试文件 / 3,504 个测试函数 / 60,220 行**,按 src 模块镜像成 28 个子目录(`tests/README.md:1`)。规模本身不是论点,**规则**才是。

### 规则一:默认 hermetic,零网络

| 机制 | 内容 | 锚点 |
| --- | --- | --- |
| 唯一例外 | `baseline_data` marker 是**唯一**批准联网的标记;**无 key 时 skip 而不是 fail** | `tests/conftest.py:93` |
| 合成基线 | 12 个名字 × 2018–2021H1 随机游走写进 CSV store,让 web e2e **无 key 无网**也能跑 | `tests/conftest.py:45` |
| adapter 契约 | vendor client 全 mock:断言订单映射到正确的 vendor 调用、响应映射回我们的类型、`supports()` 按 market 把关 | `tests/broker/test_broker_adapters.py:1` |
| marker 白名单 | `--strict-markers`,拼错的 marker 直接报错而不是静默不生效 | `pyproject.toml:193` |

「无 key 时 skip 而非 fail」是一个精确的取舍:fail 会让没有 key 的贡献者根本跑不了测试,skip 则让绿色变得不那么可信。选 skip,同时用**合成 fixture 保证 e2e 路径本身仍被覆盖**——这样 skip 掉的只是「真实 vendor 的响应格式」,不是「我们的代码是否连得通」。

### 规则二:测试不许读开发者的真实状态

一个 **autouse** fixture 把每个测试的 `QUANT_LEDGER` 指向 tmp 目录(`tests/conftest.py:119`)。没有它,套件会读开发者本机 `~/.quant/ledger` 的真实判决——**本地绿、CI 红**,或者更糟,本地绿是因为读到了一条真实的 PASS。

这条与 9.7 的「ledger 住在 worktree 之外」是**同一个设计的两面**:正因为 canonical ledger 是全局的、跨 worktree 的,测试才**必须**显式把它隔离掉。全局状态的每一个好处都要配一个隔离机制,否则它会从测试里渗回来。

### 规则三:property 测试而非 golden 文件

数据管线的正确性断言应该写成**不变量**,不是「输出等于这个存下来的文件」(`tests/integration/test_data_misuse_invariants.py:1`):

| 不变量 | 内容 | 抓什么 |
| --- | --- | --- |
| **截断不变性** | 在截断历史上重算,过去的值不许变 | 前视(9.3) |
| **价格缩放不变性** | 把整段价格乘以常数,收益型信号不许变 | 单位/币种/复权口径混用 |
| **存储归一化** | 乱序 + 重复的 vendor 行,必须归一成**同一份** bars | 分页去重、时区、排序 |

**命题:golden 文件会腐烂,不变量不会。** golden 的失败信息是「有 3 个字节不一样」,而且每次合法改动都要重新生成一遍——重新生成的动作会训练团队养成「看到 golden 挂了就刷新它」的习惯,于是它再也抓不到 bug。不变量的失败信息是「截断之后信号变了」,它直接指向原因。

### 规则四:合起来测,因为各自绿的闸合在一起仍会挂

live 闸门的测试是**每闸单测 + 一个 COMPOSED 集成回路**(`tests/README.md:41`),这条规则来自一次真实教训:v0.5 收尾时把四个 promoted book 过一遍硬化执行环,**挖出四层组合级 bug**——层层剥开才看到底,而每一层单独都是绿的。

同一思路的架构版本:`tests/architecture/test_import_linter_contract.py:36` 跑 `lint-imports` + AST grep,守住模块契约,并且把已知的反馈边写成**只许缩不许涨**、退役的 ignore **不许回来**的双清单。另有一条 public API 契约测试遍历所有包,断言 `__all__` 里每个名字都能解析、不重复——它的 docstring 里记着缺陷来源(某个包的 `__all__` 列了一个名字却没 import 它)。

**测试的分层就此闭合**:不变量测数据、契约测边界、COMPOSED 测组合、property 测语义。覆盖率在这四条之外,不是它们的替代品。

---

## 9.9 最后一公里:confirmed 只是入场券

```
deployable = confirmed AND incubation.passed
```

`confirmed` 是双闸的产物(9.4),而 **incubation 是唯一消耗真实日历时间的闸**(`src/quant/experiment/incubation.py:1`):做出判决**之后**,在 paper track 上活满 `min_days` 天。

这张图回答:为什么已经过了两道闸还要再等,以及等的时候在测什么。

```mermaid
stateDiagram-v2
    [*] --> Research
    Research --> Rejected: research 闸不过
    Research --> E2E: 统计闸通过
    E2E --> Rejected: 执行差异无法解释
    E2E --> Confirmed: 双闸通过
    Confirmed --> Incubating: 进 paper track 计时
    Incubating --> Rejected: 前瞻表现与回测不一致
    Incubating --> Deployable: 活满 min_days
    Rejected --> [*]
    note right of Incubating
        唯一消耗真实日历时间的闸
        测的是回测之后世界有没有变
    end note
```

**命题:回测能骗你的最后一件事,是「历史本身已经过期」。** 前面所有的闸——purged CV、DSR、PBO、e2e——测的都是「这个结果在**已有的**历史里是否稳健」。它们全都无法回答「产生这段历史的市场结构是不是已经不在了」:交易成本变了、参与者变了、这个异象被别人发现并交易掉了。对这个问题,统计学没有办法,**唯一的解药是决策之后的前瞻时间**,而时间不能被并行、不能被加速、也没法用更多算力买到。

面试里这段的价值在于它展示了**知道自己方法的边界在哪**。能说「我的统计闸解决不了 X,所以我加了一道纯粹靠等的闸」的候选人,比说「我的 pipeline 很严谨」的候选人高一个量级。

配套的编排层同样值得提一句:研究循环被写成显式的 phase 状态机 + `Checkpoint` + `CheckpointStore` + `HitlRequiredError`(`src/quant/experiment/research_loop.py:1`)——**LangGraph 形状,但不引入 LangGraph**。理由是这个编排只需要「显式状态 + 可续跑 + 人在环里能卡住它」三件事,为此引入一个框架会把框架的升级节奏绑进研究流程。

---

## 考点密度表

| 考点 | 大厂 SDE | Quant Dev | 你要能说到的深度 |
| --- | :---: | :---: | --- |
| 分层数据契约 raw/bars/panel | ●● | ●●● | 哪一段物化、vendor 名字在哪一步消失、schema-on-read 的代价 |
| 契约由 CI 执行 | ●● | ●●● | AST 扫描 + 只许缩不许涨的白名单;正确性闸不是风格闸 |
| fail-closed 数据源 | ●● | ●●● | 两种「空」显式区分;绝无 vendor 静默回退 |
| PIT 与前视 | ● | ●●● | 四种泄漏 + as-of join + **截断不变性闸** |
| 向量化 vs 事件驱动回测 | ● | ●●● | 各自的系统性偏差 + 成本分层 + 双闸 |
| backtest-live parity | ● | ●●● | 哪些差异允许存在、哪些必须归零 |
| 声明式数据需求 | ●● | ●●● | 「加一根轴 = 加一个 provider」是扩展点的验收标准 |
| 进程池的两个坑 | ●●● | ●●● | worker 复用的陈旧缓存 + 子进程不继承全局 |
| 并行正确性 | ●●● | ●●● | bit-identical 由测试钉住;快 8 倍但差 0.3% 是负资产 |
| append-only + CQRS | ●●● | ●●● | 原子写换无锁并行;投影不持久化所以能零迁移地改 |
| 可观测性作为 sidecar | ●●● | ●● | sink 挂掉不许阻断主流程;Null 实现让两种失败走同一路径 |
| hermetic 测试与隔离 fixture | ●●● | ●●● | 零网络 + 无 key 时 skip + autouse 隔离全局状态 |
| property vs golden | ●● | ●●● | golden 会腐烂;三条不变量分别抓什么 |
| incubation / deployable | — | ●●● | 唯一消耗真实日历时间的闸;统计闸的边界在哪 |

## 本仓锚点

| 概念 | 代码位置 |
| --- | --- |
| `DataSource` ABC(`fetch_bars` 契约) | `src/quant/data/base.py:16` |
| 唯一 async 面 `stream_bars` | `src/quant/data/base.py:38` |
| 数据源工厂表 `_SOURCE_BUILDERS` | `src/quant/data/ingest.py:35` |
| 幂等非覆盖的配置驱动注册 | `src/quant/data/ingest.py:64` |
| 运行期注册表 key=(market, mode) | `src/quant/data/registry.py:12` |
| fail-closed `RawSource`(两种空) | `src/quant/data/sources/raw_src.py:39` |
| `UniversePanel` Protocol + `Panel` holder | `src/quant/data/panel.py:27` |
| `BarStore` Protocol(5 个 adapter) | `src/quant/data/storage/base.py:22` |
| DuckDB 单表 + 复合主键 | `src/quant/data/storage/duckdb_store.py:22` |
| 数据工件内容哈希即版本号 | `src/quant/data/artifacts.py:70` |
| layer discipline AST 扫描 | `tests/data/test_layer_discipline.py:26` |
| 只许缩不许涨的违规白名单 | `tests/data/test_layer_discipline.py:29` |
| 截断不变性闸(前视检测) | `src/quant/experiment/gates.py:28` |
| 信号适配器:每次在截断 bars 上重算 | `src/quant/strategy/adapter.py:56` |
| `VectorEngine` 纯矩阵回测 | `src/quant/backtest/engine.py:1` |
| `BacktestEngine` Protocol(`oos_returns`) | `src/quant/backtest/engine.py:28` |
| `NautilusEngine` 适配外部框架 | `src/quant/backtest/nautilus_engine.py:44` |
| `engine_for(mode)` 与懒导入 | `src/quant/backtest/__init__.py:25` |
| purged/embargo 切分下沉解环 | `src/quant/core/research.py:20` |
| 双闸 `promote` | `src/quant/experiment/promotion.py:1` |
| 第三闸 incubation | `src/quant/experiment/incubation.py:1` |
| `AlphaDef.content_id()` 内容哈希幂等 | `src/quant/alpha/spec.py:37` |
| 进程池扇出 | `src/quant/experiment/alpha_queue.py:205` |
| 坑一:worker 复用的陈旧缓存 | `src/quant/experiment/alpha_queue.py:129` |
| 坑二:子进程重新 seed 注册表 | `src/quant/experiment/alpha_queue.py:146` |
| 并行/串行 bit-identical 测试 | `src/quant/alpha/library.py:270` |
| 注册表跨进程重播种 | `src/quant/alpha/library.py:338` |
| ledger append-only + `os.replace` | `src/quant/experiment/ledger.py:80` |
| `union_by_name` 只读 glob | `src/quant/experiment/ledger.py:99` |
| `scoreboard()` 派生投影不持久化 | `src/quant/experiment/ledger.py:337` |
| `LedgerRoot` 值对象 | `src/quant/experiment/ledger.py:48` |
| `readable_ledger()` 三级回退 | `src/quant/experiment/ledger.py:115` |
| never-lenient 累计计费 | `src/quant/experiment/ledger.py:211` |
| `DeskProjection` Protocol(web 只依赖它) | `src/quant/experiment/desk_projection.py:71` |
| 追踪 sidecar:失败被吞并 log | `src/quant/experiment/tracking.py:22` |
| `NullTrackingSink` | `src/quant/experiment/tracking.py:30` |
| 未知 backend warn 后退回 Null | `src/quant/experiment/tracking.py:103` |
| 研究编排显式 phase + HITL | `src/quant/experiment/research_loop.py:1` |
| `HonestTrials` 品牌类型 | `src/quant/experiment/battery.py:14` |
| battery seal:伪造 PASS 不可构造 | `src/quant/experiment/_battery_seal.py:16` |
| 研究工件统一仓库 | `src/quant/vault.py:1` |
| `baseline_data` marker(唯一联网例外) | `tests/conftest.py:93` |
| 合成基线 fixture | `tests/conftest.py:45` |
| autouse ledger 隔离 fixture | `tests/conftest.py:119` |
| 三条数据不变量(property 测试) | `tests/integration/test_data_misuse_invariants.py:1` |
| import 契约 + 只许缩的 ignore 清单 | `tests/architecture/test_import_linter_contract.py:36` |
| 每闸单测 + COMPOSED 回路 | `tests/README.md:41` |
| IO-bound 用线程池 | `scripts/eodhd_archive.py:322` |

## 一句话面试答法

| 问题 | 30 秒答法 |
| --- | --- |
| 你怎么分数据层 | 三段:raw 是 vendor 原样归档、**唯一物化**的实体;bars 是单标的规范复权序列,**vendor 名字在这一步消失**;panel 是对齐的横截面加 PIT 掩码。后两段是 schema-on-read 的逻辑视图,换来修 bug 零回填,付出每次重算的 CPU。 |
| 为什么不物化 bars 和 panel | 一份真相 vs 三份真相。adapter 逻辑还在演化,物化就意味着每次修 bug 都要回填,而且衍生品可能与 raw 不同步且无人察觉。规模再大、逻辑再稳定,这个取舍会翻转——我知道它什么时候会变错。 |
| 分层纪律怎么保证不被绕过 | 写在文档里等于没写。用一个 AST 扫描的测试禁止 data 层以外出现 raw 路径常量,legacy 违规进一张只许缩不许涨的白名单。它是正确性闸不是风格闸——同一份取数逻辑有第二个实现就会分叉,我们真被这个坑毒害过四个脚本的判决。 |
| 数据源读不到数据怎么办 | 两种情况必须显式区分:store 根本不在这台机器上是硬失败抛异常;store 在但没这只票是正常的空结果。而且绝不静默回退到别的 vendor——研究面的静默降级会污染此后所有判决,还没有报错可追。 |
| 怎么保证没有前视 | 不靠 code review,靠一个能自动跑的不变量:按 rebalance 周期截断历史重算信号,和完整样本的对应部分逐点比。数值不同是前视,**NaN 模式翻转也是前视**——滚动窗口在完整样本里被未来数据填满了。NaN 的有无是布尔的,骗不了人。 |
| 向量化和事件驱动回测怎么选 | 不是二选一,是成本分层。向量化便宜到能跑几千次,负责统计筛选,代价是假设收盘价成交、流动性无限、无部分成交;事件驱动贵,只跑幸存者,负责执行确认。两道闸都过才叫 confirmed。 |
| backtest 和 live 怎么对齐 | 同策略同历史两条路径跑,比成交与净值,差异逐项解释。成交价偏离和部分成交允许存在——那正是 e2e 闸要量化的;**信号值本身不同或持仓账本对不上是 bug**,先查复权口径再查时区。关键是让回测复刻 live 的截断语义。 |
| 怎么让研究管线可扩展 | 用「新增一种东西要改几个文件」来验收。因子是声明式工件:公式 + 数据需求 + market + 诚实 N;provider 把声明解析成 bundle。加一根新数据轴 = 加一个 provider,队列零改动;缺轴时当场 `LookupError`,而不是喂一列空值给闸门。 |
| 并行化踩过什么坑 | 两个,都来自「进程池的进程既不是全新的也不是父进程的副本」:worker 复用让进程内缓存跨任务存活,要用 run_id 做命名空间;子进程不继承父全局,注册表必须在 child 重新 seed。**验收标准是并行与串行 bit-identical,由测试钉住,不是跑得更快。** |
| 实验结果怎么存 | append-only 事件日志:一次 run 一个不可变 parquet,`os.replace` 原子写,于是并行写不需要锁。记分板是读时重算的派生投影,绝不持久化——所以后来加 `stack` 维度修混层事故时,零数据迁移。 |
| 为什么不把 ledger 放数据库 | 223 个文件共 2.2 MB。append-only 加原子写在这个规模上已经给了并发写和一致读,而不需要运维一个进程。写成 ADR 的一半价值是止损重复讨论。 |
| MLflow 这类工具放在哪 | sidecar。ledger 行投过去,判决权威绝不迁移,**sink 失败被吞掉并记日志,不许阻断研究闸**;未知 backend 也是 warn 后退回 Null 实现。可观测性组件挂掉不能让主流程挂掉,否则依赖方向就反了。 |
| 研究管线怎么测 | 四层:不变量测数据(截断不变性、价格缩放不变性、存储归一化)、契约测边界(import 契约 + adapter 全 mock)、COMPOSED 测组合(各自绿的闸合起来仍会挂)、property 取代 golden。整套默认零网络,唯一例外的 marker 无 key 时 skip;autouse fixture 把 ledger 指向 tmp,否则测试会读到我本机的真实判决。 |
| 为什么 golden 文件不好 | 它会腐烂。失败信息是「有 3 个字节不一样」,而每次合法改动都要重新生成——这会训练团队养成「挂了就刷新」的习惯,于是它再也抓不到 bug。不变量的失败信息直接指向原因。 |
| 回测都过了就能上线吗 | 不能。`deployable = confirmed AND incubation.passed`。前面所有统计闸测的都是「在已有历史里是否稳健」,没有一个能回答「产生这段历史的市场结构还在不在」。**唯一的解药是决策之后的前瞻时间**,而时间买不到也并行不了。 |

---

上一章讲交易系统的可靠性,这一章讲研究系统的可复现;二者共用的命名与边界纪律见[第 7 章 · 领域建模与架构治理](07-domain-modeling.md),而这些闸门背后的统计学——为什么 N 次搜索之后的最高 Sharpe 不可信、DSR 怎么打折、construction death 是什么——见[第 10 章 · 统计闸门与反自欺](10-statistics-honesty.md)。
