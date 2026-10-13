# Quant 框架领域语汇(canonical)

本仓唯一的规范术语表:写代码、写文档、起 family 名之前先对齐这里。教学向的大白话解释在
`docs/reference/glossary.md`(面向零基础读者);本文件是**约定**——一个概念一个词,列出
该避免的同义词。领域全景页:`docs/concepts/domain-model.md`。

## Language

### 策略栈(strategy stack)

**stack(策略栈层)**:
一次实验声明自己主张所在的层,取值 `alpha | overlay | book`,记录在 ledger 每行。
_Avoid_: layer(不直观、已弃用;数据段说 raw/bars/panel,策略层说 stack——历史上"layer"一词两义引发过混层事故)

**alpha(信号层)**:
主张**预测性 edge** 的选股或择时信号——它说"我知道谁会涨/何时会涨"。单资产择时也是 alpha。
_Avoid_: 策略(过泛)、因子策略

**overlay(风险覆盖层)**:
套在已有 book 上的风险/仓位规则(vol-target、VRP 降险、止损)。重塑收益分布、不制造 edge;
它的 PASS 必须对着"不套 overlay 的裸 benchmark"读,不能和 alpha 同榜。
_Avoid_: 择时(那是 alpha 的主张)、增强

**book(组合层)**:
多个 sleeve/信号按风险预算拼装成的可交易组合(如 risk-parity 多资产 book)。
_Avoid_: portfolio(口语)、组合策略

**sleeve**:
book 内一条独立的策略分支,有自己的信号与风险预算。

### 数据

**数据三段 raw / bars / panel(data stages)**:
一份数据从 vendor 到研究过三段,用名词而非 L0/L1/L2 编号:
- **raw** = vendor 原样归档,**唯一物化实体**(真 parquet,`<store>/raw/<vendor>/…`,只进不改)。
  data 层私有,研究代码绝不直接开 raw 文件(`test_layer_discipline` 强制)。
- **bars** = 单标的规范复权序列 `[ts,ohlcv]`(UTC、去重),**逻辑视图**,读时由 vendor adapter 现算
  (`raw_bars` / `DataSource.fetch_bars`)。这是 vendor-agnostic 的汇合点——过了它下游不再关心数据来自哪家。
- **panel** = 对齐的 date×code 横截面 + PIT 掩码 + 清洗,**逻辑视图**,读时按 market 现算
  (`ohlcv_panels`;cadence 通用原语 `panel_view`。旧 `UniversePanel` Protocol 已删)。
raw 是实体;bars/panel 是它的读时视图(schema-on-read,不落盘)。研究/回测只准碰 bars/panel,CI 强制。
_Avoid_: **lake**(整条管线的旧俗称——一词多义、且当时实现只是 EODHD 单源归档,已弃用,见 ADR-0002);
**L0/L1/L2 与"layer"**(编号不直观,"layer" 又和策略 stack 混淆)。

**归档端点(archive endpoint)**:
raw 归档器对某 vendor 的一类抓取(eod / div / splits / intraday / sentiments)——**同一标的的不同数据打印**,
不是经济上独立的源。契约见 ADR-0006。
_Avoid_: 叫它 **数据轴**(data axis 特指经济上独立的源,见下;eod 与 div 是同一价量族的两个端点,不是两根轴)。

**归档 tier(archive tier)**:
raw 归档器的抓取调度单元(`lists / t0 / t1 / t2 / t3`),按可负担的日预算把端点×universe 分批。
断点续跑靠 `_state/done.txt` 的幂等 key(重跑即刷新),不是靠 `--resume`。详见 ADR-0006。

**复权基准(adjustment basis)**:
bars 读取的两种口径:`adjusted`(默认,用 vendor `adjusted_close` 折算 OHL,拆股/分红/spinoff 全复权)
与 `raw`(as-traded 原始打印,仅审计用)。收益型研究**必须** adjusted(WMT 拆股假崩盘教训)。
_Avoid_: 直接用 vendor `close`(未复权,含幻影跳空)。

**PIT(point-in-time)**:
任何值只在其公布日之后可见。指数成员、基本面、业绩预告都按 PIT 对齐,违者即前视。
_Avoid_: 用当今名单回填历史(生存者偏差)

**bar 时刻(bar timestamp convention)**:
一根 bar 的时间戳代表该 bar 的**收盘**时刻,而非开盘;bar 覆盖的区间是**左开右闭**
`(start, end]`。这对齐 NautilusTrader 的规定——排序与防前视唯一依据 `ts_init`
(stable sort),且 `ts_init` 必须是收盘时刻(官方理由即 prevents look-ahead bias),
`time_bars_interval_type` 默认也是 `(start, end]`。全仓的 `raw/bars/panel` 索引、
`book_engine`/`nautilus_engine` 键在 `bar.ts_event` 上的路径,都必须遵守同一约定;
换一个 vendor 若其原始时间戳语义不同(开盘 vs 收盘),归一到这个约定是 adapter 的
责任,不是下游的责任。
_Avoid_: 假定某 vendor 的原始时间戳"显然"是收盘时刻而不加验证；把开盘时刻的
timestamp 未经归一直接透传给 `ts_event`/panel 索引

**bundle**:
一次实验的数据面板集(`close/high/...` + 声明的非价量面板),由 provider 解析注入。

**数据轴(data axis)**:
一类经济上独立的数据来源(业绩预告/两融/龙虎榜/期权),以一个 DataProvider 接入。
_Avoid_: 把 vendor 抓取端点(eod/div/splits)当轴——那是 **归档端点**;一根轴由 provider 供 requirement key,
可跨多个端点物化(如 total-return 轴消费 eod+div 两个端点)。

### alpha 生产

**AlphaDef**:
声明式 alpha 工件:公式 + `data_requirements` + 市场 + 诚实 N。只声明"要什么数据、做什么
变换",不含取数与回测方式。
_Avoid_: 把 alpha 写死在脚本循环里

**DataProvider**:
按 requirement key(`ohlcv`/`fundamental`/`guidance`/`short`/`macro`/...)供应命名面板的适配器。
加数据轴 = 加一个 provider,队列零改动。

**resolve_bundle**:
把 `data_requirements` 交给 provider 列表,合并为一次实验的 **bundle**。缺轴 `LookupError`;
同名 panel key 冲突 `ValueError`(禁止静默覆盖)。

**跨模态(cross-modal)**:
公式/挖矿同时消费价量与非价量轴(基本面/做空/宏观)。入口
`mine_from_requirements` → `resolve_bundle` → jungle DSL(allowlist = bundle keys)。
_Avoid_: 把跨模态写成第二套 miner API;在 OHLCV-only proposer 上假装搜了非价量

**short_interest vs short_ratio**:
- **short_interest** = US FINRA 空头头寸(ShortInterestProvider,`provides=("short",)`)
- **short_ratio** = CN 两融融券余额占比(MarginProvider)
二者经济含义相近但**市场与单位不同**,禁止混名。

**stair-step / DaysSince / OnUpdate**:
慢更新面板(季报基本面)呈阶梯;jungle 算子 `DaysSince`/`OnUpdate` 让时序算子在阶梯上
可解释,而不是对着常数窗算噪声。

**测试队列(queue)**:
数据无关的 runner(`run_alpha`/`run_queue`):解析声明数据 → 过闸 → 记账。幂等(内容哈希)。
`n_jobs>1` 多进程并行(joblib loky);并行 verdict/Sharpe 与串行逐位一致。Zoo 源
(`zoo_alphas` / `extra["library"]`)经同一队列,不另起 API。编排入口
`quant.experiment.alpha_queue.run_queue`(qs-6yyk.5 起不再有 1:1 Prefect flow 包装)。
_Avoid_: 手写串行 `run_experiment` 循环跑 zoo;另起 Celery/RQ

### 工作流(backlog)

**ticket(票)**:
一个开放的工作单元(工程改动或研究选题),记录在 beads 票据库;开放状态的唯一事实来源。
判决数字归 ledger;叙事结论归 `docs/research-log.md` / ideas(单向指针)。
_Avoid_: 在 markdown 里用 `- [ ]` 记任务(状态会漂移,`research/backlog/*.md` 已退役并
gitignore);issue(泛称)

**research loop(研究状态机)**:
durable 编排缝 `harvest→triage→propose→gate→promote→patrol`(`quant.experiment.research_loop`
+ CLI `quant research-loop`),带 checkpoint / HITL / replay。只包现有 CLI,**不**产生
PASS/REJECT(那仍只来自 `run_experiment` / ledger / `promote`)。见 ADR-0007。
_Avoid_: LangGraph 重写核心;第二套判决 API

**claim(认领)**:
带租约(lease)地把 ticket 标到某个执行者名下;session 死亡后租约过期自动释放。
_Avoid_: claimed-by 文字尾注(旧约定,无过期语义)

**ready(可拿)**:
无未闭依赖、无人认领的 ticket 集合——"下一个该做什么"的机器答案。
_Avoid_: 人肉通读 backlog 文件挑活

**想法漏斗(idea funnel)**:
scout 源 → **raw idea 事件日志** → **agent 复审(triage)** → 带优先级 ticket / reject 归档。
把"蒸馏+落地"从 agent 手动变成"确定性轨道 + agent 判断",见 ADR-0005(建立在 ADR-0004 上)。

**raw idea(原始想法)**:
scout 抓到的一条跨源规范化想法(`RawIdea`),`idea_id` = content-hash(源+自然键)→ 幂等 harvest。
一 idea 一不可变文件 `research/ideas/raw/<idea_id>.json`,是想法漏斗的**事件日志(写模型)**。
_Avoid_: 把 raw idea 塞进 `insights` 的 per-day 可变单文件(写竞争,ADR-0004 的反模式 C)

**triage / verdict(复审 / 判决)**:
agent 对一条 raw idea 的复审判决(`Verdict`:accept|reject|hold + priority + rationale),
一 idea 一不可变文件 `research/ideas/verdicts/`。**reject 也留痕**(看过、说不、为什么)。
`triage-queue` = raw 减 verdicts 的**派生投影**(未复审集合)。accept 的 priority 由 agent 判定
(非硬编码),不要与实验 ledger 的 `verdict`(过闸 PASS/REJECT)混为一谈——那是两个域的同名词。
_Avoid_: reject 掉的想法不留档(下次重复复审);用 substring 关键词桶当 accept/reject 决策

### 实验与门禁

**experiment**:
一次 `run_experiment` 过闸检验,产出一行 ledger。

**family(方向)**:
多重检验记账的单元——同一研究方向的所有尝试共享一个 family 名,累计 DSR 按它累加。
**一个方向只准一个名**:别名(`mvt_mom` ≡ `macro_vol_target_momentum`)会让记分板虚增、
让累计 N 漏记。
_Avoid_: 同一策略起多个 family 名

**n_trials / cum_trials(诚实 N)**:
这次/累计为该方向付费的尝试数。DSR 为**整个搜索**付费,不只为幸存者。

**DSR(Deflated Sharpe)**:
把 Sharpe 按诚实 N 打折后的"是真的概率"。过线 0.95。

**gate / verdict**:
单项检验(数据质量/截断不变/trade_mode/成本/DSR)/ 汇总判决(PASS/REJECT)。
**PASS 的语义随 stack 不同**:alpha 的 PASS = 有 edge;overlay 的 PASS ≠ alpha。

**主账 / 沙盒账(canonical / scratch ledger)**:
两者**格式相同、地位不同**,由 `LedgerRoot` 类型区分(ADR-0009)。**主账**是唯一 SoT
**且是累计多重检验计费的基底**,住在 git worktree **之外**(`$QUANT_LEDGER`,默认
`~/.quant/ledger`)——同机所有 worktree/session 共享,`git clean` 清不掉。**沙盒账**是一次性
跑批目录;裸 `Path` 一律按沙盒处理(保守方向)。铁律 **never-lenient**:沙盒账算计费时**连主账
一起读**,所以换个 root 永远买不到更便宜的 DSR 罚;反向(沙盒的搜索计入未来)必须显式
`promote_scratch`。git 仓里只留**派生**的单文件快照 `research/ledger_snapshot.parquet`,供云端
只读消费者(web/docs)读——与 beads 的 `tickets.jsonl` 镜像同构。

**ledger(实验总账)**:
append-only 的判决记录,是判决数字的**唯一事实来源**——**一次 run 一个不可变 parquet**
(`{exp_id}.parquet`),即一条**事件日志(写模型)**:无锁并行写、幂等、可直推
main。ledger 记**判决**,vault 记**对象**。**刻意不迁 RDBMS/单可变库**(会请回写竞争;
感知到的"难维护"是别名/引用/schema 语义问题,非存储问题),见 ADR-0004。
_Avoid_: 把 ledger 想成一张可变数据库表(它是不可变事件日志)

**派生投影(projection / 读模型)**:
在 ledger 事件日志之上算出来的聚合视图——**scoreboard**(按 stack/family 排行)、
**family_history**(累计 cum_trials/DSR)。**不是事实来源**:现规模每读全表重算即可,重了
按 ADR-0003 用 dbt 物化成派生 mart(对标 `factor catalog` 的快照模式),**底层日志不动**。
_Avoid_: 把投影当事实来源持久化(会漂移);把"每读全表重算"当天经地义而误判成"该上 DB"

**vault(工件库)**:
因子值/净值曲线等研究对象的持久化存储(parquet + meta)。

**双闸(two gates)**:
research 闸(VectorEngine:purged-CV/DSR/成本)AND execution 闸(NautilusEngine:真实
成交)。`confirmed` = 两者皆真;单过研究闸只是候选。

**deployable**:
`confirmed AND incubation.passed`——回测双闸只是入场券;决策后须在 papertrack
(broker=`paper`)上度过真实日历孵化期才许可部署。见 `incubation_gate` /
`promote(..., incubation_returns=)`。
_Avoid_: 把 confirmed 当可上真钱;发明第四密封类型(如 DryRunReady)与 paper dry-run /
confirmed / deployable 撞名——kuuy 口语「dry-run-ready」= confirmed 后已挂上
papertrack 的运维就绪态,不是新 seal。

**DecayMonitor / DecayReport**:
把 OOS `sharpe_decay` + live-vs-paper `reconcile` + `incubation_gate` 收成一个深模块出口
(`evaluate → DecayReport`:verdict/who_loses/next_action)。patrol / 研究台吃投影,不另起算法。
_Avoid_: 在 web/CLI 里重算半窗 Sharpe;把 thin overlap(n≈0)读成 OK

**ReportCard**:
ledger/scoreboard 行 → 研究台摘要卡,字段与 DecayReport 对齐
(`mechanism`/`who_loses`/`n_trials`/`blocked_by`/`next_action`)。入口
`report_card_from_row` + `GET /api/reports/desk/report-card`。
_Avoid_: 为 ideas/desk 另起一套叙事字段名

**DeskProjection**:
研究台只读缝——`health` / `decay` / `report_card` 把 decay+routine JSONL 与
ledger 拼装成投影;`FileDeskProjection` 持有 path 细节。web/desk 路由只依赖
`DeskProjection`,不直接碰 `DEFAULT_DECAY_ALERT_PATH` / JSONL I/O。
_Avoid_: 在呈现 tier 散落 path/JSONL;在请求路径重跑 `DecayMonitor.evaluate`

**TrackingSink**:
MLflow/W&B 等实验追踪的 **sidecar**(ADR-0004:ledger 仍是 SoT)。默认 `NullTrackingSink`;
未知 backend warn 后退回 Null,失败不得阻断研究闸。
_Avoid_: 把 tracker 当判决事实来源

**family `crossmodal_jungle`**:
跨模态 jungle 挖矿方向的唯一 family 名(价×基本面/做空/宏观搜索)。接棒
alpha-zoo 纯量价 REJECT 指出的空间;PASS 非目标,诚实 `n_trials`=搜索规模才是。

**lead**:
未过闸但机制可信、值得追加验证的强信号(内部行话,如 guidance PEAD×动量)。
_Avoid_: 把 lead 当 confirmed 部署

**weak-lead**:
判为 REJECT 但**尚未死透**的候选——OOS 有边、DSR 差一口气。**不是一个可以无限期挂着的状态**:
复核必须走协议(续记累计 `n_trials` 不重置、先修已知测量偏差、结论无论正负回写研究总账)。
_Avoid_: 几周后把 weak-lead 当「差点成功」重新捡起,却丢掉原有的多重检验负债

**construction death(构建死)**:
第三种死法(区别于过拟合死、成本墙死):信号与 alpha 都在,但**组合构造本身携带未意识到的暴露**
导致净收益为负。典型:美元中性 ≠ beta 中性,横截面多空的负 Sharpe 其实是未对冲的做空 beta。
_Avoid_: 把构建死误判成「异象无效」;报横截面多空 Sharpe 时不同时报**实现 beta**(因果滚动,绝不全样本)

### 风险与归因

**factor(风险因子/共同因子)**:
度量个股**共同运动**的暴露维度(momentum/beta/size/行业…)。主张的是**解释方差**,
不主张预测;押它赚到的钱是 beta/风格,不是 alpha。同一个数学对象(如动量)可以
既当 alpha 候选(进闸门)又当风险因子(进暴露矩阵)——**角色由消费它的层命名**。
_Avoid_: 用裸词"因子"指 alpha 候选(挖矿语境的"因子"是 qlib/业界惯用语,容忍于
vault/挖矿上下文,但一到闸门/ledger/记分板一律叫 alpha);新代码用 Factor 命名
alpha 侧对象(遗留的 `alpha/base.Factor` ABC 除外,它是 alpha 信号的计算接口)

**specific / idio(特异收益)**:
r = B·f + ε 的 ε——刨掉全部**已建模**因子后剩余的个股收益。specific 是相对于
模型的:因子集越全,它越接近纯个股 alpha。pod 模式要赚、要提纯的就是它。
_Avoid_: 把"specific 大"当"选股能力强"(模型因子不全时 specific 里混着未建模的共同运动)

**factor share(因子 PnL 占比)**:
book 的 factor PnL 累计和 ÷ total PnL 累计和。中性化 book 的**验收指标**(应≈0)。
_Avoid_: 把它读成模型解释力——两个 R² 之辨:模型横截面 R² 越高越好(尺子越全),
book 对因子的 R²(≈factor share)才是要压到 0 的(见 `docs/diary/2026-07-07.md`)

**中性化(neutralize)**:
把 book 权重投影到因子暴露的正交补(B'w=0),洗掉共同因子暴露、保留 specific。
**只提纯、不产生 alpha**。
_Avoid_: "全中性化然后抓 alpha"(没有真选股 edge 的 book,中性化之后=零;不被补偿
且可廉价对冲的暴露才中性化,"本身即论点"的暴露如微盘 size 显式保留+衰减监控)

### 市场与执行

**Symbol**:
`<market>.<kind>.<code>` 全局键(`us.stock.AAPL`),所有层按 market 前缀路由。

**MarketStructure / trade_mode**:
市场的结构性约束(T+1/涨跌停/无做空),causal 地钳制 book;`trade_mode` 闸拦下
在不可做空市场硬塞单股空头的信号。

**venue_mode(券商模式)**:
执行落到哪个 broker 的开关——`paper`(内存 `PaperBroker`,默认,dry-run)/ `sandbox`
(券商 testnet:CCXT `set_sandbox_mode` / Alpaca paper URL)/ `live`(真实成交)。
dry-run↔live 的唯一开关是「router 后面挂哪个 broker」(ADR-0008),由 `broker_factory`
按此模式解析;`sandbox`/`live` 缺 key 或 endpoint 与模式矛盾即**硬拒**(`LiveBrokerConfigError`),
绝不静默连真实券商。与 `trade_mode`(多空模式闸)是两码事,勿混。
生产 book 例程(`daily._run_book_path` → `_book_venue`)从 qs-e1nu.8 起真的读这个开关:
`paper` 种回 qs-1kr 快照并用具名豁免;`sandbox`/`live` **不种**快照(venue 自己的持仓才是真相)、
无豁免、必须真 clearance 且必须有 `trade_db_path`。
_Avoid_: 复用 `trade_mode` 指执行模式;默认静默连真实券商;把 `venue_mode` 塞进策略层;
在 `src/` 里直写 `PaperBroker(...)` 当生产 venue——那等于把这个开关从那条路径上摘掉

**execution cadence(执行节奏)**:
日频横截面再平衡走 **reconcile-tick**(`LiveEngine`);分钟/秒/tick 走 Nautilus **`TradingNode`**。
日频路径在 Node 能扛日频 paper + parity 金样之前保留并**冻新功能**,之后 **deprecate**——
不是两套 event-driven OMS 永久并存(ADR-0008 2026-07-24 addendum)。研究闸永远是
`VectorEngine`,与 cadence 无关。
_Avoid_: 把 cadence 分流读成「永远两套 live 引擎」;给 `LiveHeartbeat` 加 feed 事件环(路线 A,已否);
用 TradingNode/Nautilus 报表替代 ledger 判决

**moment(决策时点)**:
一本 book「什么时候要重新决策」的原语——`SessionMoment`(锚在开盘/收盘)、`PeriodicMoment`
(每隔固定周期,盘中或 24x7)、`EventMoment`(行情事件触发,如逐笔成交/报价)三种形状之一。
只回答 WHEN,不回答这次决策看到的数据切片以哪个知晓时刻冻结(那是 `asof`,正交维度,见
ADR-0011)。见 ADR-0011。
_Avoid_: 用 bar 字段(`"open"`/`"close"`)本身当作时点声明——字段是某个引擎对时点的一种
渲染,tick 没有字段可渲染

**cadence(频率阶梯档位)**:
`daily`/`minute`/`second`/`tick` 这类粗粒度频率标签,是 **moment 的构造器/语法糖**,不是
和 moment 平行的第二套时间模型——展开成一组具体的 moment(如 `minute` → 每分钟一个
`PeriodicMoment`)。market yaml / `BookSpec` 上的 `cadence:` 声明,是「未显式声明 moment 时」
的默认值来源。见 ADR-0011;与上面的 **execution cadence** 词条(cadence 决定走哪个 live 引擎)
是同一概念的不同侧面,不是两个词。
_Avoid_: 把 cadence 当成可以脱离 moment 单独声明、单独漂移的字段

**decision sequence(决策序列)**:
把一本 book 的 moment 声明在一份面板上逐点重放,得到的 `(时点, mark_field, 目标权重)` 有序
序列。重构前后**决策序列逐条相同**才算行为不变——收益相同可能是两个错误互相抵消,决策相同
才是真的没变。见生命周期契约 spec §4、ADR-0011。
_Avoid_: 用收益/净值曲线是否相近代替决策序列逐条比对来判断重构有没有改变行为

**tradable token**:
`certify_tradable()` 铸造的凭证(`TradableToken`),证明一本 book 通过了「book/live 契约」
(在 `BOOK_REGISTRY` 里、收真实成本、moment 能被安上一只钟)。一个未过契约的 spec 不能构造出
它,因此不能被 live 节点接受——不是编译期强制,是运行时身份检查 + import-linter `protected`
契约。**与 confirmed / deployable 是两个正交的轴**:tradable token 回答「这本书能否被安全地
安上钟、跑在 live 节点上」,confirmed/deployable 回答「这本书是否已经挣得了真钱的授权」——
一本书可以是 tradable(能被调度)但远未 confirmed(没过双闸),两者不可互相替代。
_Avoid_: 把 tradable token 当成 confirmed/deployable 密封链上的一环;混淆「能调度」与
「有授权」

**live-arming**:
`venue_mode="live"` 之外的**独立**安全前置——真钱路径要求 `live_armed=True` **且**该 venue 有一次
已记录的 sandbox 冒烟。fail-closed:任一缺失硬拒,绝不静默降级到 paper。
_Avoid_: 把「配了 key + venue_mode=live」当作可以下真单

**boot-reconcile(开机对账)**:
live 引擎重启后发第一单**之前**,拉 venue 真实持仓+挂单与本地 TradeDB diff(孤儿挂单/缺失挂单/
持仓不符);漂移则 halt,需操作者显式 override 才继续。签名收 `BrokerRouter`——本地账本跨所有
venue,逐 broker 对账会把别的 venue 的在途单误判成 missing。
_Avoid_: 在本地与 venue 状态分歧上继续交易(重启翻倍仓位/和手工干预对打)

**BootClearance(开机放行凭证)**:
boot-reconcile 的**类型化产物**:只能由 `require_aligned_boot()` 铸造,`LiveEngine` 把它设成
无默认值的必填字段——「没对过账的引擎」因此不是一条要靠评审抓的规矩,而是一个**构造不出来的状态**。
唯一的合法旁路是具名豁免 `BootClearance.for_simulated_venue(reason)`(进程内 PaperBroker,没有会漂移的
外部 venue),它必须写下理由且 `reconciled is False`。
**读它只能用 `require_reconciled(clearance, router)`**(qs-e1nu.8):`reconciled` 单独看不够——
一枚**货真价实**的凭证仍可能是**错的那一枚**(对的是别的 venue / 几小时前对的 / 被 `replace`
改写过)。凭证因此绑 router 的**对象身份**(不是名字指纹:两个 `PaperBroker` 的类名与 `name`
完全相同)、带 per-mint token(改写即失效)、有新鲜度上限(默认 24h)。
_Avoid_: 把它做成 `Optional`/bool flag——那会让「未对账」重新变成安静的默认值;
在真 venue 前面写 `assert clearance.reconciled`——那三种「真的但是错的」它一个都拦不住

**RiskManager vs ProtectionManager**:
两个正交的风控层。**RiskManager** = 逐单 pre-trade 闸(kill-switch/reduce-only/fat-finger/敞口上限/
限速/回撤熔断),每单过 `check()`。**ProtectionManager** = book/策略级 entry-exit guard(freqtrade 式锁),
经 `protected_tick`。一个管订单、一个管账本,单一接线,不是同一控制的两份实现。

**order lifecycle(订单生命周期)**:
TradeDB 里按 `client_id`(幂等键)持久化的**单调状态机**:status 只前进
(PENDING<SUBMITTED<OPEN<PARTIAL<终态)、`filled_qty` 只增长、终态冻结。乱序/重复 venue 消息**不能倒退**
持久化状态——崩溃重放不重复下单、不丢成交的前提。
_Avoid_: 让延迟到达的 OPEN 把 FILLED 退回未成交

**construct**:
信号 → book 的构造钩子(vol-target/降换手),在闸门内与信号一起受前视检验。

**exit overlay(出场覆盖)**:
持仓级止损/止盈/移动止损,作为权重变换套在横截面 book 上(`research/xs_exits.py`,qs-6yyk.10
自 `quant.backtest` 迁出)。属 overlay 层。

**cost_profile**:
每市场三档**实测**单边成本(us 1/3/10、cn 10/20/45 bps),硬约束,不因资金小而放宽。
实测成本随 TCA 记录漂移时由 **cost_drift** 巡逻告警(report-only,绝不自动改档——改档会破坏历史
裁决可比性)。

**breadth(宽度)**:
横截面里独立下注的标的数;`IR = IC × √Breadth`,信号弱时宽度就是天花板。

### 工程惯用法(engineering idioms)

**Protocol 解环(structural protocol decoupling)**:
两个顶层 `quant.*` 包互相需要对方一个具体类型,但 import-linter 的 acyclic-siblings 契约
(`.importlinter`)不允许反向 import 时的标准解法——不是把两个包合并,也不是退化成 `Any`,
而是在**消费方**声明一个 `@runtime_checkable class _XxxLike(Protocol)`,只列出自己实际读取的
字段/方法(结构类型,不是名义类型),真实具体类型(通常是某个 `frozen dataclass`)天然满足它,
不需要显式声明实现、不需要任何 import。字段一律 `@property`(只读),因为 `frozen` dataclass
的字段在 mypy 眼里是只读的,一个可写属性声明反而会被结构化拒绝。四处已用同一模式(各自
docstring 引用本条,不重复论证):
`quant.strategy.contract.TradableBook` / `quant.strategy.book_strategy._TokenSpec`(避免
`quant.strategy` 反向 import `quant.papertrack.spec.BookSpec`)、
`quant.experiment.replay_decisions.ReplayableBook`(同一问题,`quant.experiment` 侧)、
`quant.data.panel_view._MomentLike`(避免 `quant.data` 反向 import
`quant.strategy.contract.DecisionMoment`)、`quant.backtest.book_engine.RiskGate`(避免
`quant.backtest` 反向 import `quant.execution.risk.RiskManager`)。
_Avoid_: 为了避环而改用 `Any`(丢类型检查);把两个协议字段集强行合并成一个「万能 Protocol」
(各消费方只该声明自己真正读的字段);当作可以脱离"哪条边被 import-linter 禁止"这个具体理由
凭空使用的通用花活

**模块角色(module role)与能力型模块(tool)**:
描述一个 `quant.*` 模块「谁在用它」的分类词汇,登记在模块地图
(`docs/architecture/module-map.md`,生成物,CI 新鲜度闸):**entry**(CLI/web/hook 入口)、
**wired**(有包外 src 消费方)、**kernel**(core/config/probes 基座)、**tool**(零跨包
importer,但有测试或职责说明的**能力**——agent 临场 `import` 取结果、不留档,是本仓的
一等用法)、test-only、private。**tool 不是死代码**:删除/迁出命名空间必须证明
RETIRED / OUTDATED / DUPLICATE 三类之一(ADR-0013),「零静态 importer」不构成理由。
_Avoid_: 把「没人 import」说成「没人用」;用 vulture/importer 计数直接开删除票;
把工具箱模块迁进 `research/`(那等于移出 agent 的可达命名空间)。
