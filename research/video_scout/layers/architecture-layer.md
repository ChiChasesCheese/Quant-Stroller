# 系统架构层蒸馏:10 年 Agent 原生框架(video_scout · architecture layer)

> 视角:用户十年目标——「支持运行 10 年、Agent 原生、强拓展性、支持数据源与算法研究」。
> 素材:`data/catalog.csv`(Jane Street Tech Talks 为核心富矿)+ `data/transcripts/` 已有转录
> (深读 7 条:0pX7-AG52BU / -J8YyfrSwTk / 0arFPIQatCU / 5ZjmjdErEC0 / 6JnzLq5NAmY /
> 4a3UrzrEHEQ / --a-3FvfxG0)。对照基准:CLAUDE.md「Architecture」节、
> `docs/concepts/architecture-and-data-flow.md`、`docs/concepts/domain-model.md`、
> `research/BACKLOG_OF_BACKLOG.md`(去重基线)。
> 蒸馏日期:2026-07-10。本文档只归档情报与建议,**不改 src/、不改 backlog 文件**
> ——建议条目见文末单独一节,由 doc-knowledge 轮决定是否入库。

---

## 一、相关视频清单(架构层,≥10 条)

| # | 频道 | 视频(video_id) | 架构关切 | 转录状态 |
|---|---|---|---|---|
| 1 | Jane Street | Caveat Configurator(`0pX7-AG52BU`) | 配置/代码分离的完整决策树,DSL 与插件的陷阱 | **已深读** |
| 2 | Jane Street | Effective ML(`-J8YyfrSwTk`) | 十年尺度可维护性:非法状态不可表示、评审驱动正确性 | **已深读** |
| 3 | Jane Street | Types, and Why You Should Care(`0arFPIQatCU`) | 类型系统在"大尺度"上的回报;类型是不会撒谎的文档 | **已深读** |
| 4 | Jane Street | A Language-Oriented System Design(`5ZjmjdErEC0`) | 类型化配置数据库(Ontology):引用完整性、版本迁移 | **已深读** |
| 5 | Jane Street | Incremental(`6JnzLq5NAmY`) | 增量计算:衍生视图的最小重算、一致性边界 | **已深读** |
| 6 | Jane Street | Solving Puzzles in Production(`4a3UrzrEHEQ`) | production engineering:监控告警信噪比、事故复盘 | **已深读** |
| 7 | Quantopian | Latency in Automated Trading Systems · Kirilenko(`--a-3FvfxG0`) | 交易管线解剖:网关风控、throttle、订单状态机 | **已深读** |
| 8 | Jane Street | Building a Data Warehouse From Scratch · Jacob Baskin(`EnsZazeC1h4`) | 机构研究数据仓库形态(L0→L2 的 JS 版) | 待转录 |
| 9 | Jane Street | Why Testing Is Hard and How to Fix It · Will Wilson(`F_LvzcdNH3Q`) | 自治测试/确定性模拟(FoundationDB 系) | 待转录 |
| 10 | Jane Street | How Jane Street Does Code Review(`MUqvXHEjmus`) | 评审即正确性基建(多 agent 协作纪律的机构版) | 待转录 |
| 11 | Jane Street | Swapping the Engine Out of a Moving Race Car · Ella Ehrlich(`P974enLU6XE`) | 不停机重构长寿系统(10 年演化的实操) | 待转录 |
| 12 | Jane Street | Seven Implementations of Incremental(`G6a5G5i4gQU`) | 同一抽象八年七版重写的演化史 | 待转录 |
| 13 | Jane Street | State Machine Replication · Doug Patti(`sk0LRzcDkRM`) | 状态机复制:交易系统容错/可重放的正统做法 | 待转录 |
| 14 | Jane Street | Marius Eriksen: Reflow(`qMtvnoS4mI4`) | 分布式增量数据流:数据管线的可复现调度 | 待转录 |
| 15 | Flirting with Models | Chris Meredith – Building a Robust Research Platform(`YnIw_43K8iY`) | 买方研究平台形态(全栈视角) | 待转录 |
| 16 | Flirting with Models | What does a full-stack quant research platform look like(`5FuaXICVZsw`) | 同上,平台 vs 策略的边界 | 待转录 |
| 17 | Quantopian | Financial Data Pipelines · James Meickle(`81F8A6tHM30`) | 金融数据管线工程(Quantopian 生产经验) | 待转录 |
| 18 | Quantopian | The Quant Workflow(`RomfTrm5_7g`) | 研究工作流的标准形态(idea→algo→检验) | 待转录 |
| 19 | Hudson & Thames | Quantitative Research Process – Best Practices(`s2G5NtFeeaw`) | López de Prado 系研究流程规范 | 待转录 |
| 20 | Chat With Traders | Perspective from a trading technologist · Rick Lane(`1nZAM0J1ebI`) | 交易技术栈从业者视角(TT 前 CEO) | 待转录 |

后续深读优先级:#8(数据仓库)> #10(code review)> #11(不停机换引擎)> #9(测试)——
这四条是 10 年尺度最对口而本轮还没有转录的。

---

## 二、转录情报(带出处)

### 2.1 配置/代码分离:Jane Street 走过的完整弯路(Caveat Configurator, `0pX7-AG52BU`)

这是对本仓 `config/markets/*.yaml` 路线最直接的机构级背书,值得整段吸收:

- **配置光谱**:zero-conf(全部编译进应用)→ 纯数据(key=value/JSON/sexp)→ 带宏的
  ad-hoc 语言 → 自造 DSL → 代码即配置(插件)。JS 在 2014 年高调推过 OCaml 插件配置
  ("crowds went completely insane"),几个月后复盘:"turns out to have been kind of a
  **flaming disaster**"。
- **DSL 的死刑判决**:"you are a **terrible language designer**… 即使你擅长,你也没时间做好。"
  工具链(跳转/高亮/测试)全要自建;凌晨两点系统坏了,"do you want to be the only person
  who understands how your DSL works?"
- **插件(代码即配置)的四个坑**:① 危险——配置代码跑在生产进程里;② **版本化**——插件
  要和应用链接的库版本对齐,"we **literally abandoned applications** because we made this
  mistake";③ 去中心化——代码散落在各处,部署/追踪无故事;④ 工具依然烂——插件不在
  代码库里,IDE/测试的假设全破。邮件服务器的"配置"膨胀到 **4000 行 OCaml**。
- **两个正解**:
  1. **Config generation(生成式配置)**:用代码生成纯数据配置,**把生成产物 commit 进
     版本控制**——"if we take the **diff between two versions of this generated file** it's
     very clear to see what a particular change will have affected"。运行时读的是纯数据,
     可读可 diff 可回滚;版本化退化为简单的文件格式版本问题。还能给第三方系统生成配置。
  2. **plugd(受纪律的插件)**:确需运行时动态性时,把插件集中进 repo,过 code review +
     build daemon + 测试,只向应用分发"safe versions"。适用场景恰好是 **trader(非开发者)
     写配置、开发者评审**——把"能力开放给非核心开发者"和"安全"用评审工作流缝合。
- **决策树**:需要图灵完备吗?不需要 → config gen。插件写作者需要和应用解耦吗?不需要 →
  和应用一起打包部署。在乎稳定性吗?在乎 → 必须有版本纪律(plugd)。
- **文化判词**:"the **culture of code**"——测试、重构、评审这些待遇,人们默认不给配置文件;
  谁的配置享受代码待遇,谁的配置十年后还能改。

**对本仓**:`config/markets/*.yaml` 是纯数据、`Settings` 是 pydantic、qlib 挖矿 recipe 是
yaml——都落在决策树的正确终点上(我们不需要图灵完备配置)。缺的是 config generation 的
后半段纪律:yaml 没有 schema 强校验,也没有"resolved 配置产物落盘 + diff 即评审"的机制
(比如 `market_config()` 解析+默认值合并后的最终生效值,改一行 yaml 看不到全量影响面)。

### 2.2 类型与十年可维护性(Effective ML `-J8YyfrSwTk`;Types `0arFPIQatCU`)

- **核心公式**:"type languages **slow you down in the small and speed you up in the large**"
  ——大 = 人多、代码多、时间长。十年目标恰好是"large"的定义域。
- **Make illegal states unrepresentable**:把不变量做进类型,而不是写在注释里靠人肉维护
  ——"invariants… just **apparent in the types** rather than being implicit in the logic"。
- **穷举检查是最强重构工具**:"a warning is not enough… you should **not compile code that
  has inexhaustive matches**";警惕 catch-all——"that insidious little underscore… fine when
  the world is static, broken when it changes"。十年里 world 一定 changes。
- **类型是唯一不撒谎的文档**:"it has one advantage over all other forms of documentation
  which is **it's true**"。
- **正确性主要来自可读性+评审,不只来自测试**:"we were more like **code review driven
  development**",理由是金融领域特有的——"financial distributions throw up unusual events
  more often than you would think",尾部事件"hard to test for"。
- **读者永远是对的**:"the **readers are always right** and the writers are always wrong"
  ——例外只有 throwaway 脚本。这正是 research/*.py(快糙)与 src/(严格)分野的机构表述:
  研究与生产是**正确性要求的光谱,不是一堵墙**。
- **反过度工程的平衡砝码**:"the enemy of correctness is not dynamic guarantees…
  **the enemy of correctness is complexity**"——类型深化必须以更清晰为回报,否则别做。
- **触市代码例外论**:"a program that has access to the markets and your wallet at the same
  time… we do a lot of quality control and code review"——离下单越近,流程越重。

### 2.3 类型化配置数据库与引用完整性(A Language-Oriented System Design, `5ZjmjdErEC0`)

JS 的 Ontology(权限/配置中枢)对"配置当数据库管"的启示:

- **整库连续 type-check**:"there's some type checker that we can run over **all of this
  data**… it can say no your data is bad"——配置错误变编译期错误。
- **引用完整性强制级联清理**:删一个实体必须清干净所有下游引用——"it sort of **forces us
  to clean up stuff** when we get rid of things"。十年配置库不腐烂的机制保证。
- **软删除**:"we don't really delete things until two weeks have passed… a little trashcan"。
- **类型驱动 UI:非法请求不可构造**:"we were **never allowed to go wrong**… the UI because
  it's driven by the types is guaranteed to only respect the type system"——对 agent 原生
  平台这是关键思想:让 agent 只能构造合法请求,靠构造约束而不是靠事后校验。
- **扩展不动核心**:加新权限类型"the heart of the system doesn't need to be upgraded, we
  just upload these new declarations"——行为演化走数据,不走部署。
- **版本迁移带客户端兼容追踪**:bump 类型版本 + 迁移旧数据 + 显式记录"which clients are
  paying attention to the old data"。
- **图灵完备是负债**:"turing complete and **that's not really what you want**… we have an
  execution budget"——与 2.1 的 DSL 判词互为印证。

**对本仓**:2026-07-07 记分板混层事故(`docs/adr/0001`:overlay PASS 冒充 alpha)正是
Ontology 式 invariant 缺失的教科书案例——family/stack 术语纪律目前写在 CONTEXT.md 靠人
(和 agent)自觉,ledger/vault/insights 之间没有机器强制的引用一致性检查。

### 2.4 增量计算:衍生视图的正统架构(Incremental, `6JnzLq5NAmY`)

- 起源用例就是量化:"the original use case… give inputs as of **market events**… compute
  indicator of trading";现也撑风险模型——"recalculating our **risk models**… updating them
  in real time is quite important"。
- **显式 stabilize = 一致性边界**:不自动重算,"you don't want to expose **inconsistent
  state**… maybe there was a very big event in the market and you should consider everything
  together before you give an indicator to trade"。
- **Cutoff 挡住无意义传播**:"if this value has changed in a non-significant way I don't
  want to bother recomputing my model"——噪声市场数据的节流原语。
- **Observer 显式生命周期**:靠 GC 回收衍生视图是错的(死节点持续被重算),必须
  "explicitly track **who is watching you**"。
- **演化警示**:性能回到 naive 基线花了八个版本——"all you've ever done is make it worse
  performance-wise and finally at the end you managed to get back"。基础设施投资是
  非单调的,别低估。

**对本仓**:日频全量重算(reports/factor-report 每次从头算)在当前规模完全够;`load_bars`
的 cache-first 缺口填补已是"输入层增量"的雏形。这条是 intraday 规模化之后才需要的
P2 储备,先记住两个原语:一致性边界(stabilize)+ 显式观察者(不要靠隐式缓存失效)。

### 2.5 Production engineering:监控告警是安全关键基建(Solving Puzzles in Production, `4a3UrzrEHEQ`)

- **监控的地位**:"if those systems are totally down **we are totally down, we cannot trade
  without monitoring, that's just not safe**"——监控代码享受和交易代码同级的
  构建/评审/发布纪律。
- **告警信噪比要主动治理**:用统计分析告警历史;反模式有名字——**flickering**(自开自闭
  无人动作 → 修 call site 或调阈值)、**routine snoozing**(告警没按设计意图工作)。目标:
  "a very high signal to noise ratio… so **humans are trained to actually care** what the
  alerts say"。
- **自动化本身是正确性关键**:过度过滤"**silenced a lot of real things**… the scary thing
  is it's really hard to notice when the mistake is nothing happen"——agent 自动修复/自动
  静默尤其要防这个。
- **应用暴露内部状态给 CLI**:"applications will often expose their internal state via
  **command line tools**… relatively easy to build some automation around"——这句是
  "agent 原生"设计的机构原文:一切服务可被脚本内省与操作。
- **外科手术工具要提前造**:事故恢复靠一个早已存在的"从交易流里实时摘除单条交易"的工具。
- **Blameless post-mortem**:时间线 + "how can we do better" + 可执行行动项;模板防新手
  漏项,但警惕打勾主义——真正要回答"how scary was this, what are the deep lessons"。
- **修系统不修人**:"how do I change the system so that mistakes are less likely or the
  **blast radius** is reduced"。
- **系统太稳定后要制造演习**:choose-your-own-adventure 事故推演 + 故意搞坏一套非生产
  副本练手。

### 2.6 交易管线解剖与前置风控(Kirilenko, `--a-3FvfxG0`)

对 propshop 有用的不是 HFT 速度结论,而是**管线各段的风控清单**:

- **消息 ≠ 订单**:"before there is an order you need to send a message"——请求是待校验的
  类型化信封,和被接受的订单是两个状态。
- **网关三查**:① 完整性(缺价格/数量/类型/清算方 → "bounce it back out");② fat-finger
  价格带("trading at a hundred but you put in a thousand it's gonna bounce it back");
  ③ 数量/手数上限。
- **Throttle 是防"algo gone wild"的杀开关**:"messages per unit time… to protect against
  algo gone wild scenarios… basically **bankrupt the firm in a matter of seconds**"
  ——agent 原生系统里,这条直译为"防 agent gone wild"。
- **双向风控**:进门查合法性,出门查持仓/资金限额。
- **确认前是硬屏障**:"before you receive your confirmation… you can't modify you can't
  cancel, you have to wait"——订单状态机必须显式表达 in-flight 窗口。
- **有状态检查才是延迟大头**:完整性检查是纯函数级的,throttle/限额要查参考数据库。
- **控制点位置比控制本身更重要**:同一个控件放网关前 vs 网关后"completely different
  outcomes"——加新关卡时要做位置评审。

---

## 三、本仓 vs 机构实践对照表

| 维度 | 我们(现状) | 机构做法(出处) | 差距评分与判断 |
|---|---|---|---|
| 扩展点设计 | 四 ABC(DataSource/Factor/Strategy/BaseBroker)+ BarStore Protocol,换实现不动上层 | JS:整个代码库就是一堆库 + 按需实例化(`0pX7-AG52BU` Q&A) | ✅ **已对**。这是本仓最像机构的部分 |
| 配置/代码分离 | `config/markets/*.yaml` 纯数据 + pydantic Settings + qlib recipe yaml;加市场=加 yaml 零代码 | JS 决策树:不需图灵完备 → 纯数据/config gen;DSL 与裸插件判死刑(`0pX7-AG52BU`) | ✅ 路线正确;❗缺 config gen 后半段:yaml 无 schema 强校验、无 resolved-config 落盘 diff |
| 可复现性 | uv.lock、committed `market_data/` 基线、experiment ledger、vault meta.json、幂等 seed 脚本 | JS:版本迁移带客户端追踪(`5ZjmjdErEC0`);生成配置产物入 VC 可回滚(`0pX7-AG52BU`) | ✅ 研究可复现已达标;数据 time travel 已在 BACKLOG_OF_BACKLOG #4,不重复 |
| 数据分层 | L0/L1/L2 约定(DATA_SOURCES_REPORT + domain-model),layer 一词专属数据轴(ADR-0001) | JS 数据仓库专题(`EnsZazeC1h4`,待转录);多因子视频的 vendor 对账/PIT(已入 BoB) | ✅ 概念层已对;执行靠 CI `test_layer_discipline`,方向正确 |
| 类型安全 | mypy strict、Symbol 值对象、tests-as-spec 1200+ | "illegal states unrepresentable" + 穷举检查 + 类型即文档(`-J8YyfrSwTk`/`0arFPIQatCU`) | ⚠️ 中间态:模块边界强,但 DataFrame 内部列约定靠测试不靠类型;深化须遵守"复杂性才是正确性之敌" |
| Agent 可操作性 | CLI 全覆盖 + `--json` + 幂等入口(append_backlog_entry/seed 脚本)+ ledger schema 宽容 | "applications expose internal state via CLI tools"(`4a3UrzrEHEQ`);类型驱动 UI 非法请求不可构造(`5ZjmjdErEC0`) | ✅ 方向完全一致且相当超前;❗差"构造即合法":agent 传错 family 名/stack 值仍靠事后人查 |
| 术语/引用完整性 | CONTEXT.md 术语纪律 + ADR-0001(靠约定与自觉) | Ontology:整库 type-check + 级联引用完整性 + 软删除(`5ZjmjdErEC0`) | ❗**结构性缺口**:混层事故已发生一次;族名别名、悬空引用没有机器 invariant |
| 监控告警 | notify.py、audit_bars 数据质量闸、CI;无告警工作流 | 监控=安全关键基建、信噪比统计治理、flickering 反模式、监控自身冗余(`4a3UrzrEHEQ`) | ❗**结构性缺口**:routine 静默失败无人知;paper 阶段可忍,live 前必须补 |
| 执行风控 | RiskManager:blacklist + gross exposure(仅 BUY);MarketStructure 因果约束 | 网关三查 + throttle + 双向限额 + 确认屏障(`--a-3FvfxG0`);触市代码重流程(`0arFPIQatCU`) | ❗**结构性缺口**(live 前 P0):无 fat-finger 带、无速率杀开关、订单无 in-flight 状态机 |
| 事故文化 | MO spinoff 修复有完整记录与对账脚本;无模板无演练 | blameless post-mortem 模板 + 行动项 + 制造演习(`4a3UrzrEHEQ`) | ⚠️ 实践已有一次好样本,缺规范化;数据事故(而非交易事故)是我们的主风险面 |
| 研究/生产边界 | research/*.py 快糙区 vs src/ 严格区;双闸 promote(research AND execution) | 正确性是光谱不是墙(`-J8YyfrSwTk`);post-trade vs order-engine 紧迫度分界(`4a3UrzrEHEQ`) | ✅ **已对**,且双闸 promote 是我们自己的差异化贡献 |
| 演化/评审文化 | 多 agent 协作纪律(CLAUDE.md)、TDD 垂直切片、ADR 已起步(1 篇) | code-review-driven development(`-J8YyfrSwTk`);不停机换引擎(`P974enLU6XE`,待转录) | ✅ 方向对;引擎退役(VBT/BT→双引擎)已实战过一次"移动中换引擎" |
| 增量计算 | load_bars 只拉缺口(输入层);报表全量重算 | Incremental:stabilize 一致性边界 + cutoff + observer(`6JnzLq5NAmY`) | ⏳ 当前规模不需要;intraday 规模化后的 P2 储备 |

**总评**:骨架(扩展点、配置路线、研究/生产边界、agent 可操作性)与机构实践同构,这在
个人规模项目里罕见;三个结构性缺口全部集中在「**让系统在无人盯守下安全地跑很多年**」
——引用完整性、监控告警、执行风控。这恰好是"10 年 + Agent 原生"两个词的交集:agent
越自治,越需要机器可执行的 invariant 和杀开关,而不是写在 md 里的纪律。

---

## 四、10 年架构路线图(P0/P1/P2,晨报核心素材)

原则(从 JS 语料提炼):**纪律先于机制,机制先于平台**——先把已有约定变成机器 invariant
(便宜),再补缺失的机制(中等),最后才是平台级重写(贵且非单调,Incremental 八个版本
的教训)。每项一句话验收标准。

### P0(现在→6 个月:把"写在文档里的纪律"变成"机器强制的 invariant")

1. **Ledger/vault/insights 引用完整性闸**(Ontology 式,防再次混层)——验收:CI 中新增
   一致性检查,构造一个悬空 vault 引用或 family 别名/非法 stack 值时测试变红。
2. **Routine 失败必有告警**(监控是安全关键基建)——验收:任一定时 routine/flow 异常退出
   或静默零产出时,24h 内在一个统一出口(notify + 状态页)可见,"nothing happened" 不再
   不可察觉。
3. **市场 yaml schema 校验 + resolved-config 落盘**(config gen 后半段)——验收:
   `market_config()` 出全量生效值(含默认合并)可导出为 committed 产物,改 yaml 的 PR
   能 diff 出影响面;非法 yaml 在加载时报错而非运行中爆炸。

### P1(6→24 个月:live 前的执行安全层 + 事故文化规范化)

4. **前置风控网关三件套 + throttle**(防 agent gone wild)——验收:单测证明离谱价被
   bounce、超速率下单被 throttle 拦截、超持仓限额的出门单被拒,三查全部在 BrokerRouter
   之前生效。
5. **订单状态机显式化**(确认屏障)——验收:submitted-未-acked 的 in-flight 订单调用
   cancel/modify 是类型/状态层面的错误,而非运行时竞态。
6. **Blameless post-mortem 模板 + 年度数据事故演练**——验收:模板落 `docs/`,MO spinoff
   事故回填为第一篇;每年至少一次在副本数据上故意注入污染并走完检测→复盘全流程。
7. **告警信噪比治理**——验收:告警历史可统计,flickering(自开自闭)可被识别并有处置
   记录(改阈值或修源头),而不是无限静默。

### P2(2→10 年:规模触发后才做,按需启动)

8. **增量计算层**(intraday 报表/因子最小重算)——验收:在一个真实 intraday 报表上,增量
   重算与全量重算数字一致且提速 ≥5×;设计必须含显式一致性边界与观察者生命周期。
9. **核心对象类型深化**(Order/Position/Trade 非法状态不可表示;L1/L2 面板 schema 化)
   ——验收:挑一个曾出过 bug 的状态组合,证明新类型下该状态无法构造;以"复杂性是
   正确性之敌"为否决权,每次深化附带删掉的人肉检查代码。
10. **存储版本化/分布式计算**(接 BACKLOG_OF_BACKLOG #3/#4,不重复展开)——验收:仅当
    某真实任务卡单机算力或出现并发写冲突时启动,先出 ADR 再动手。
11. **配置行为演化走数据不走部署**(Ontology 的"upload new declarations")——验收:新增
    一个市场/一个 cost profile 全程零 Python 改动已达成,把同一性质保持到风控限额、
    告警阈值等运维配置。

**晨报一句话版**:骨架已对(四 ABC/配置路线/双闸/CLI-JSON 幂等),10 年缺口集中在
"无人盯守下的安全":P0 把纪律变 invariant(引用完整性/告警必达/配置校验),P1 补执行
安全层(网关三查/throttle/订单状态机),P2 是规模触发项(增量计算/类型深化/存储版本化)。

---

## 五、建议 backlog 条目(≤5,仅建议,不直接写入 backlog 文件)

与 `research/BACKLOG_OF_BACKLOG.md` 去重说明:该文件已覆盖 security matching、另类数据、
分布式计算、Delta/版本化存储、as-of join、云迁移、网格调度、交接文档、vendor loader
九项,以下五条均不与之重叠(#4 存储版本化仅在路线图引用,未重列)。

| 模块 | 标题 | 正文(現状→动机→验收) | 来源 |
|---|---|---|---|
| experiment | ledger/vault/insights 引用完整性闸 | 现状:family/stack 术语纪律靠 CONTEXT.md 约定,混层事故已发生一次(ADR-0001);vault 引用、族名别名无机器检查。动机:JS Ontology 对配置库做整库 type-check + 级联引用完整性,"forces us to clean up stuff"。验收:CI 一致性检查——悬空 vault id、未登记 family 别名、非法 stack 值三种构造样例均使测试红。 | Jane Street `5ZjmjdErEC0` + ADR-0001 事故 |
| risk | 前置风控网关三查 + 消息速率 throttle | 现状:RiskManager 仅 blacklist + gross exposure(只查 BUY);无 fat-finger 价格带、无下单速率限制、无出门持仓限额。动机:交易所网关标准三查 + "algo gone wild… bankrupt the firm in a matter of seconds"——agent 自治下单时这是唯一的硬杀开关。验收:三查 + throttle 全部位于 BrokerRouter 之前,各有单测;paper/live 同路径。 | Kirilenko `--a-3FvfxG0` |
| deployment | 订单状态机显式化(in-flight 确认屏障) | 现状:broker 适配器直接 submit/cancel,无"已提交未确认"状态表达。动机:"before you receive your confirmation you can't modify you can't cancel"——in-flight 窗口不显式建模,live 后必出竞态;同时践行 make-illegal-states-unrepresentable。验收:对 in-flight 订单 cancel/modify 是状态机拒绝(可测),而非 venue 报错兜底。 | Kirilenko `--a-3FvfxG0` + Effective ML `-J8YyfrSwTk` |
| deployment | routine/flow 告警必达 + 信噪比治理最小闭环 | 现状:notify.py 存在但定时任务静默失败无人知;无告警历史统计。动机:"we cannot trade without monitoring, that's just not safe" + 过度静默陷阱 "it's really hard to notice when the mistake is nothing happen"。验收:任一 routine 失败/零产出 24h 内可见于统一出口;告警历史可统计出 flickering 项。 | Jane Street `4a3UrzrEHEQ` |
| data | 市场 yaml schema 校验 + resolved-config 落盘 diff | 现状:`market_config()` 读 yaml 无 schema 强校验,默认值合并后的生效值不可见,改一行 yaml 无法 diff 影响面。动机:JS config generation 的核心收益——"the diff between two versions of this generated file… very clear to see what a particular change will have affected"。验收:非法 yaml 加载即报错;resolved 配置可导出为 committed 产物,PR diff 直接显示生效值变化。 | Jane Street `0pX7-AG52BU` |

---

*本文档为 video_scout 架构层蒸馏产物(管线第③步),转录原文见 `data/transcripts/`;
落地路由:上表五条待 doc-knowledge 轮裁定后经 `append_backlog_entry` 入对应模块文件。*
