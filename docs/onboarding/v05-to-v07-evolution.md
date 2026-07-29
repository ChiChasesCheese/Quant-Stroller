# v0.5 → v0.7 演进史:病—诊断—药—证据

**读者**:第一天入职的量化实习生。**目的**:不只是知道现在长什么样,还要知道**为什么长成这样**——
每一次架构决定当时都有一个具体的病症(实测数字/生产事故),诊断过程本身经常有弯路,药方不是拍脑袋,
证据留在 ADR / PR / 测试里,可核。本文只做**事实拼接**,核实方式见每节末尾的引用。

术语对齐 `CONTEXT.md`(canonical glossary),不重复定义,只在首次出现时给一句注解。

---

## 一、v0.5 时代:研究漏斗成熟,执行侧还没长出来

**病(在其他仓库里常见,本仓提前诊断)**:量化研究最容易自欺——参数/窗口/标的挑挑拣拣就能把任何噪声
调出正 Sharpe。

**药**:研究漏斗先长熟——`run_experiment` / `screen_pool` / `battery` 全部挂在**反自欺闸门**上:
purged 交叉验证(防止未来信息通过折叠泄漏)、DSR(Deflated Sharpe Ratio,按诚实 `n_trials` 惩罚多重
检验)、PBO(Probability of Backtest Overfitting)。**诚实 `n_trials`** 是硬约束——闸门只在如实记账
「到底试了多少次」的前提下才有意义,详见 ADR-0004(ledger = 不可变事件日志,不迁 RDBMS,因为可变库
会引入写竞争,`family_history` 的诚实计费依赖单份仓外真相)。

**这一时期的信号原语**:`SignalFn = (bundle) -> DataFrame`——**全历史、向量化**。这个形状对研究是
对的:它让 purged-CV/DSR/PBO 可以对整段历史一次性求值,便宜到能诚实地跑几百上千次。

**没长出来的部分**:执行。研究出一个信号之后「怎么变成一本真的会下单的 book」,长期没有专属的
声明式载体——这个洞在 v0.6/v0.7 逐步补上,埋下了后面全部演进的种子。

---

## 二、v0.6:实盘路线定案,一个关键裂缝被发现

### 2.1 实盘/event-driven 引擎选型:Nautilus 而非 LEAN(ADR-0008,2026-07-21)

**病(核实)**:`docs/architecture/hf-ai-gap-plan.md` 早先把「执行厚度」列为刻意不追(不追 LEAN/
Hummingbot 的成熟度),但研究频率要从日频拉到分钟/秒/tick,不追执行厚度这条路走不通了。

**现状核实**(ADR-0008 原文):`LiveEngine`(`execution/engine.py`)是「一次 reconcile tick」;
dry-run 与 live 唯一区别是 router 后面挂 `PaperBroker` 还是真实 `BaseBroker`——但**真 broker 从没
在 `src/` 里被构造过**,`CCXTBroker`/`AlpacaBroker` 只在测试里实例化;`LiveEngine.dry_run` 字段
声明了却从不被 `tick()` 读(vestigial)。Nautilus 在本仓当时只用了 `BacktestEngine`,`TradingNode`
(实盘节点)全仓为零。

**诊断的候选项**(ADR 正文逐条比较):

| 候选 | 结论 | 理由 |
|---|---|---|
| 全栈采用 LEAN | 拒绝 | C# 内核 + 进程外 IPC,与 Nautilus 功能高度重叠,且无 purged-CV/DSR——重到没法为算 DSR 跑上千次;唯一真赢是上市期权/期货组合保证金(SPAN),但 0.6 重心不在重衍生品 |
| 自建第二套实盘事件环(把 `LiveHeartbeat` 从 cron 升级成完整 feed 事件环) | 拒绝 | 等于重造 Nautilus 已生产验证过的 OMS 事件总线/ExecEngine/RiskEngine/对账 |
| 只保留 reconcile-tick | 拒绝 | 无法承载秒/tick 级 event-driven |
| **深化已在栈内的 NautilusTrader** | **采纳** | `TradingNode` 的 backtest/sandbox/live 三环共享同一架构,官方一等特性 backtest-live parity(同一 `Strategy` 对象回测与实盘零改代码) |

**反自欺闸门层不动**:`run_experiment` 的 truncation/DSR/purged-CV/ledger 继续活在便宜的
`VectorEngine`——它要跑几百上千次,只有向量层撑得起;LEAN/Nautilus 都是「重的真实撮合层」,只能当
确认层 + 实盘层,替不掉向量层。**二闸(research AND execution)从这里开始就是设计不变量**。

**qs-lve.8 定案闸(2026-07-23)的证据**:`qs-lve.7` spike(`research/nautilus_live_spike.md`)
hermetic 证明——给 `NautilusEngine` 加 `signal_source="incremental"`(第 k 根 bar 策略只看
`bars[:k+1]`,即 live 截断语义)后,**因果策略的 incremental 源与 precompute 源产出逐笔相同成交 +
逐点相同净值**。这不是「大概率一致」,而是**同一份代码路径的数学恒等**
(`signals(bars[:k+1]).iloc[-1] == signals(full_bars)[k]` 对因果策略恒成立,正是研究闸已强制的
truncation-invariance 性质)。

**诚实的未证项(ADR 原文没有回避)**:定案时`TradingNode` 单进程单例(并行=多进程,不是原生多路复用);
sandbox socket 真实闭环当时**还没跑通**(hermetic 证明的是 `BacktestEngine` 内部两条 signal source
一致,不是连真实 OKX testnet/Alpaca paper 的往返);重衍生品(SPAN)仍是路线 B 唯一的真实短板。
这三条被显式写进 ADR,不是等被发现——`qs-lve.17` 专门补 sandbox socket 实测缺口。

**v0.6 完成定义(2026-07-24 复审硬关闸)**:`TradingNode` 链 + 首个日内 paper(`qs-lve.9→.17→.13`)、
overnight 真成本重裁(`qs-z2m8`,**已结:REJECT**——research DSR fail @aggressive/central,
live Sharpe 0.40,撤销此前 confirmed 判定)、Clarabel 误诊洗净(`qs-6d25`,撤回叙事 + 正确 γ 重跑)。

引用:`docs/adr/0008-live-event-driven-nautilus-not-lean.md`。

### 2.2 账本出 worktree(ADR-0009,2026-07-26)

**病(实测数字)**:2026-07-24/26 那轮批量跑批是活证据——一轮 197 次过闸,主账只收到 49 条;
104 条留在 fornax `bscratch/`;zz1000 那 33 条写在 `research/logs/`(gitignored scratch)**被 CI
runner 的 `git clean` 清光**;而 374 个 parquet 提交在代码仓里。

**为什么这是正确性问题,不是存储格式问题**:`family_history` → `_cumulative_trials` 用 ledger
历史算诚实累计 DSR 计费。ledger 一碎,同 family 的先前试验对未来 run 不可见 →
**DSR 静默少记**——和 `qs-ctdi` 那类灾难同构,只不过这次从存储拓扑的洞钻进来,不是代码的洞。
类型上曾经堵死过一次(`HonestTrials` 只能由 `charge_batch` 铸),却在 `ledger_root: Path` 这个
自由参数上敞着(219 个调用点,写法五花八门)。

**药**:主账(canonical ledger)住在 git worktree 之外(`$QUANT_LEDGER`,默认 `~/.quant/ledger`),
一台机器一份,所有 worktree/session 共享,`git clean` 清不掉;git 里只留派生的单文件快照
`research/ledger_snapshot.parquet`(给云端只读消费者)。`LedgerRoot` 类型化「哪本账」:`canonical()` /
`scratch(path)`,裸 `Path` 一律当 scratch(保守方向)。**永不宽松**:沙盒账的 `family_history`
同时读主账,换个 root 永远买不到更便宜的多重检验计费。

**形态取自仓库自己已验证的先例**:beads 的 `dolt` 是 SoT,`research/backlog/tickets.jsonl` 是给
云端构建读的 git 镜像——ledger 完全同构(仓外 SoT + 仓内派生镜像)。

引用:`docs/adr/0009-canonical-ledger-outside-worktree-git-mirror.md`。

### 2.3 IBKR 接入战役:10141 三次误诊

**背景**:qs-lve epic 下的一长串 IBKR 接入票(`IBSource` 数据源、`BaseBroker → Nautilus
LiveExecutionClient` 桥、原生 IB 适配器接入、自管 headless gateway)从 v0.6 中段一路推进到
v0.6/v0.7 交界处(`qs-lve.19`,#570)才第一次把 `TradingNode` 接上真实 IB Gateway 跑通。

**症状**:节点起来后连接反复被断——「连接成功、随后又被切断」,这个症状**读起来像间歇性网络问题**,
不像一个缺失的确认框。

**三次诊断**:
1. **诊断一(误)**:怀疑 API 请求节奏(pacing)问题。
2. **诊断二(误)**:怀疑 data-farm(行情源)就绪状态问题。
3. **诊断三(对)**:IB 拒绝在**分页交易 API 免责声明**被接受前维持任何 API 会话(错误码 **10141**)。
   IBC 能自动点掉登录警告框(容器日志能看到它点「I understand and accept」),但**接受不了这一个**——
   它活在 gateway 自己的 API Settings 弹窗里,headless 容器没有办法点。

**药**:`VNC_PASSWORD=<pw> scripts/ib_gateway.sh up paper` 暴露 `127.0.0.1:5900`,一次性手动点掉,
之后 gateway 继续 headless 运行。

**这个误诊教训是本仓 `superpowers:systematic-debugging` 技能的一手案例**:症状与根因之间隔着两层
似是而非的替代解释(网络抖动/数据源未就绪),只有真的把节点对着真实 gateway 跑起来、逐层排除,才能
定位到一个**从不出现在常规检查清单里的确认框**。此后(v0.7,`qs-lve.19`)又发现一处**关于这个免责
声明本身位置的二次误诊**——先前的指引说它是 API Settings 里的勾选项,翻完整页并不存在;它其实是
**首次 API 连接时弹出的模态框**。同一个坑,连「怎么描述这个坑」都需要重新核实一次。

引用:`docs/changelog.md`(`qs-lve.19`,#570 段落);`scripts/ib_gateway.sh`。

### 2.4 关键发现:研究与执行长成两个形状,没人负责让它们相等

这是 v0.6 末尾浮出水面、真正定义了 v0.7 议程的一句话诊断(`docs/superpowers/specs/
2026-07-28-strategy-lifecycle-contract-design.md` §1)：

> 仓库的研究漏斗先成熟:`SignalFn = (bundle) -> DataFrame`——**全历史、向量化**。执行侧后长出来:
> `BookSpec.target_weights = (panel, asof, field) -> dict`——**单时点、结构上因果**。
> **两个形状各自都对,但没有人负责让它们相等。**

**事故实例(2026-07-27,overnight_etf 分叉事故)**:研究/回测里的 `overnight_etf` book 在 open+close
两个 mark 点决策;而当时手写的 Nautilus `Strategy` 是由 bar 到达事件驱动——**日线 bar 只在收盘后
到达**,于是「进场」逻辑落在它本该触发的时刻**之后**,而「平仓」根本没有事件可以触发它。
**两边都跑得好好的**——各自的测试都绿,只有 paper track 的漂移在隐约抱怨。第二个根因是**频率是
形状而非参数**:`mark_fields=("open","close")` 是关于 **bar** 的陈述,实盘要反推墙钟时刻;
日线能用,分钟/tick 就塌(tick 没有「open 字段」)。

这句诊断直接催生了 v0.7 的十条工作里至少六条(证据工具、moments 统一、panel_view、
BookStrategy 去重、生命周期契约)。

引用:`docs/superpowers/specs/2026-07-28-strategy-lifecycle-contract-design.md` §1。

---

## 三、v0.7(本轮):按依赖序,十条线

范围:`git log 5aec8806..HEAD`(35 个提交,PR #570–#602)。下面按**依赖顺序**讲——后一条工作大量
建立在前一条产出的工具/裁决之上,这也是为什么它们按这个顺序落地,不是任意顺序。

### ① 证据工具先行(qs-x8s7,#572)

**为什么先做这个,而不是先动手重构**:退役一个平行抽象(下面②)必须先**证明**改动前后行为不变——
「测试全绿」不是这个证明,测试只覆盖「我们想到要测的东西」。这里要的证明更窄也更强:
**决策序列逐条比对(characterization test / golden master)**,而不是比较收益(两个错误可能互相
抵消——一次交易了错误标的、错误日子的执行改动,净值曲线仍可能巧合地相同;决策序列没有这种巧合,
要么在同一时刻要了同样的权重,要么没有)。

`quant.experiment.replay_decisions`:`replay_decisions()`(纯函数,复用 `mark_dates` 既有对齐逻辑,
不新造重放路径)+ `diff_sequences()`(默认 `weight_atol=0.0` 精确相等)+ `panel_fingerprint`
(内容哈希,不同面板拒绝比对而非给出误导性 diff)。`quant.papertrack.golden_decisions` +
`research/golden/decisions/{overnight_etf,us_diversified}.jsonl`(committed golden 基线)+
`quant replay-decisions` CLI。

**`weight_atol=0.0` 的适用边界(必须先讲清,否则会被滥用)**:这个精确相等只对**同一条代码路径、
同一份固定面板、重构改的是调用方不改算术(单线程、无 venue、无墙钟、无并发)**这一类比较成立。
它**不是**跨引擎比较工具——`VectorEngine` vs `NautilusEngine` 合法地以不同顺序做浮点运算,最后几位
比特上分歧是预期的,拿 `atol=0` 比会制造假阳性。跨引擎 parity 需要自己的判据(见下 `qs-x7u0` 的
`diff_shadow_replay`,默认 `weight_atol=1e-9`)。

**战例一:`atol=0` 当天抓到 `set()` 非确定性**——`us_diversified` 的 `_lowvol_momentum_blend` 迭代
一个裸 `set`,导致浮点求和顺序随 `PYTHONHASHSEED` 漂移(约 1e-17/权重)。这是一个**既有 bug**,
同进程内的旧测试从未能看见它(`PYTHONHASHSEED` 进程内恒定),本票要求的「同 spec + 同面板 →
跨进程逐位相同」直接照出这个洞。修法:改为 `sorted()` 遍历。

**战例二:后又抓到 pandas 跨架构 float 位差(qs-3qyx,#582)**——在给 `.baseline_cache` 修幽灵股息
(下面数据面一节详述)之后,`test_replay_matches_committed_golden[overnight_etf]` 在 CI 上 fingerprint
不匹配。排查过程:①排除「rsync 后本地又变了」(sha256 核对本地与 fornax 的 bars.csv 逐字节相同);
②排除「CI 拉网」(CI 日志显示 `EODHD_API_KEY` 未设置,`ensure_remote_baseline` 会立即 `RuntimeError`
被 fixture 捕获转 skip);③**真根因**:`pandas.read_csv` 默认 C 解析器的浮点精度**不是跨平台确定的**
——同一段 CSV 文本(sha256 验证逐字节相同),x86_64 Linux(fornax)与 ARM64 macOS 对约 **15%** 的
open/high/low(close 恰好未中招)解析出不同的最后一位 float64 比特;用 Python 内建 `float()`/
`numpy.float64()` 解析同一字符串在两端结果一致,证明不是平台级浮点运算差异,是 **pandas C 解析器
自身**的问题。修法:`CsvBarStore._read_raw` 加 `float_precision="round_trip"`(委托给 Python 自带、
跨平台确定的 `float()`)。

这两个战例合在一起说明:golden/replay 工具不是「写完就是防护网」,它自己在投入使用的**第一周**就
从两个完全不同的层面(应用代码的迭代顺序 / 数据管线的解析器)抓到了此前从未被发现的非确定性。

引用:`src/quant/experiment/replay_decisions.py:1-70`;PR #572、#582 commit 详情。

### ② Nautilus 硬依赖 + 平行抽象审计(ADR-0010,2026-07-28)

**病(三处实证「可选」的代价)**:
- `broker_exec_client._client_class()`——惰性类工厂,只为了不在模块顶层 import(ADR 原文取证
  更正:曾误写成 `ib_source._client_class()`,真实位置是 `execution/broker_exec_client.py:129`);
- `overnight_etf.build_strategy_class()`——同样的花招,第二次;
- `ib_node.py` 通篇 `-> Any`——mypy 因此在执行层基本失明,而那恰是最该被检查的一层。

「可选」买到的:CI 本来就装 `--extra nautilus`,实际使用者只有 fornax 和一台 mac——**轻量核心安装
没有消费者**。

**药**:`nautilus_trader` 从 extra 提为硬依赖(qs-jao4,#575),惰性工厂改回正常类与签名,mypy 重新
覆盖执行层(`Any` 计数从 61 降到 31,`src/quant/execution/` + `data/sources/ib_source.py`)。

**判据不是「看起来重复」,是「删掉它 Nautilus 能否原生做到,代价是什么」**——审了六个平行抽象:

| 抽象 | 判断 |
|---|---|
| `VectorEngine` | 留——实测 **5.6ms**(20 标的×5 折 purged-CV)vs `NautilusEngine` **417ms**(1 标的)= **74x**,研究闸必须便宜到能诚实跑几千次 |
| `BookSpec` | 留——「一份定义多种执行」的载体 |
| `Symbol` | 留——Nautilus 不建模 `cn.stock` 这类市场分类 |
| `core.types.Order` + 状态映射 | 留(见下,初判被证否) |
| `BaseBroker` + Nautilus 桥 | 留,且是一等公民(见下,初判被证否) |
| `LiveEngine` | 收窄不退役(见下) |

**初判「BaseBroker 该退」被证否**:正确结构是「Nautilus 有原生适配器就用它(IB/OKX/Binance);
没有的用 `BaseBroker` 实现,经桥变成一个 Nautilus venue(Deribit/Alpaca/未来的场所)」——Nautilus
永远不会覆盖所有场所,而我们需要的恰好包括它没覆盖的(Deribit 无原生适配器,crypto 期权 sell-vol
pod 必须走它)。`BaseBroker` 是扩展点,和四个 ABC 缝同性质,桥是它接入 Nautilus 的适配器,不是债。

**初判「状态映射表 = 同一件事两套模型,该退」被证否(qs-df69,2026-07-28)**:`to_nautilus_order_status`
只有 **1 个生产调用点**,是单向窄化翻译(我们 7 态 → Nautilus 14 态子集),不是同一件事被两套模型
各自维护;它是全量显式表 + `NotImplementedError` 兜底(完全性测试遍历枚举),不是 `dict.get` 静默
默认。Nautilus 官方文档从未声明其 `OrderStatus` 派生自 FIX `OrdStatus`——三层(FIX/Nautilus 聚合/
我们的聚合)天然不同构,不同构不等于错。**「翻译」和「重复」是两个不同的判据,初判把它们混了。**

**这一判据本身的教训**:「差异表先于合并」——`docs/superpowers/specs/2026-07-28-parallel-abstraction-
audit.md` §1 要求先做差异对照表,把「统一/退役」当作**需要被证明成立的结论**,不是预设结论。
Sandi Metz《The Wrong Abstraction》与 false-abstraction antipattern 的共同判据:**错误的抽象比
重复更糟**。这条防线直接挡住了两次会错误合并/退役的判断。

引用:`docs/adr/0010-nautilus-as-hard-dependency-retire-parallel-abstractions.md`;
`docs/superpowers/specs/2026-07-28-parallel-abstraction-audit.md` §1b/§4/§5。

### ③ 时点原语(ADR-0011,2026-07-28)

**病**:同一句判断(「同一件事两套模型该退」)原封不动地适用于时间,只是当时没人指出来——
`strategy/contract.py` 的 `SessionAnchor`/`DecisionMoment` 与 `core/cadence.py` 的
`Cadence`/`CadencePlan` 是两套彼此零引用的时间模型;`contract.py` 从未引用过 `Cadence`,
`cadence.py` 也不知道 `DecisionMoment` 存在;`BookSpec` 根本没有 `moments` 字段
(`moments_of` 里 `getattr(spec, "moments", None)` 恒为 `None`,两个注册 book 全部走
`mark_fields` fallback——声明式路径存在,消费者是零)。

**这次先做差异对照,不预设结论**:6 个可比对维度里 5 个严格可吸收进「`moments` 声明 + 市场日历」
(其中 3 个是严格推广,覆盖了旧模型表达不了的形状,如「每 5 分钟」)——**合并成立**。
统一后 `DecisionMoment` 内部再核实三种具体形状:`SessionMoment`/`PeriodicMoment` 在每个维度上
完全一致(定时器型),`EventMoment`(反应型)在每个维度上都不同——**前两者合并成立,`EventMoment`
不能被强行塞进同一套实现路径**。正确结构:`DecisionMoment = TimerMoment(SessionMoment |
PeriodicMoment) | EventMoment`——声明层统一,实现层按类型显式分叉,不假装统一。这与本仓四个 ABC 缝
「一个声明式接口、多种实现策略」的既有模式一致,不是新发明。

**决定**:`TimerMoment` 直接编译到 Nautilus `Clock.set_timer`/`set_time_alert`;`SessionMoment
(anchor, inset)` 是现状搬迁,`inset` 从「由 anchor 反推」改为该 moment 自己声明的字段;
`PeriodicMoment(every, within)` 新增,`within: "session" | "24x7"` 让 crypto 一类无开盘/收盘的市场
第一次有路可走;`EventMoment(on, throttle)` 编译到订阅 + 节流回调,`throttle` **必填**(理由见下)。
`Cadence` 降为 `DecisionMoment` 的构造器,不再是平行概念(`Cadence.MINUTE` 展开成
`(PeriodicMoment(every=1min, within="session"),)`)。

**本票的核心实测数字——为什么 tick 原生支持永不进研究闸**:用受控合成数据(20 标的、5/20 均线交叉
信号,行数从 2.5k 推到 500k/标的)独立测了 `VectorEngine` vs `NautilusEngine` 的比值随数据量的变化
(CPython 3.11.5,`nautilus-trader==1.221.0`):

| 数据量/标的 | VectorEngine(20 标的,5 折) | NautilusEngine(1 标的) | 比值 |
|---|---|---|---|
| 2,500(日频等价) | 11.08ms | 106.30ms | **9.6x** |
| 25,000(分钟等价×10) | 39.59ms | 860.44ms | 21.7x |
| 100,000(秒等价×40) | 138.58ms | 3,938.12ms | 28.4x |
| 500,000(tick 等价×200) | 649.90ms | 36,991.19ms | **56.9x** |

**比值不是常数,是随数据量单调恶化的**——200 倍的行数让比值恶化了约 6 倍;`NautilusEngine` 单次
`.run()` 的耗时超线性(200 倍行数慢了 348 倍),`VectorEngine` 接近线性(慢了 59 倍)。换算成
预算:2000 次诚实 trial,`VectorEngine` 在 500k 行/标的尺度上覆盖全部 20 个标的总共约 22 分钟;
`NautilusEngine` 跑同样次数但只覆盖 1 个标的要约 5.7 小时,覆盖 20 个标的要约 114 小时。
**研究闸在 tick 数据量上跑不动,不是慢一点。**(合成数据把「一行」当 event 数量代理,不含真实逐笔
的乱序/部分成交/撤单重发,这组数字对 `NautilusEngine` 是保守估计——真实 tick 只会更贵。)

**直接推论**:`VectorEngine` 没有 `EventMoment` 的原生求值路径,只能把 `EventMoment(throttle=Δ)`
当 `PeriodicMoment(every=Δ)` 重采样求值;`throttle=None`(逐 tick)按定义没有向量化近似,研究闸无法
定价——所以 `throttle` 设计为**必填**,不允许一本研究闸测不了的书悄悄进 `BOOK_REGISTRY`。

**监管级先例(为什么「多套实现共存」不是卫生问题而是风险类别)**:Knight Capital 2012 年 4.4 亿美元
事故的 SEC 处罚令记录的技术事实——2005 年复用了一个已有订单路由标志位去激活新功能,2003 年停用的
旧代码路径留在生产环境九年未清理;2012 年一次只推到 8 台服务器中的 7 台,第 8 台上那条死代码路径被
重新激活。本仓两套时间模型 + `overnight_etf.py` 里已确认是死代码的 `next_fire_utc`/`_EXCHANGE_TZ`,
是同一种风险的早期形态。

引用:`docs/adr/0011-decisionmoment-unifies-time-cadence-becomes-constructor.md`;
`docs/superpowers/specs/2026-07-28-moment-primitive-unification.md`。

### ④ bar 时间戳约定 + 逐 vendor 实证(qs-6gv8 #574,qs-uupk #580,qs-3jxz #599)

**约定钉死(qs-6gv8,#574)**:bar 时间戳 = **收盘时刻**,区间 **(start, end]**,对齐 NautilusTrader
的 `ts_init` 语义。核实过 Nautilus 自己的 `BarDataWrangler` 对我们给的索引不做任何验证/位移——
`ts_event=ts_init=`原样,**收盘约定完全靠我们自己的 adapter/panel 维护,Nautilus 不兜底**。

**canary 测试钉死的危险**(左标注错位的代价,直接呼应下面事故博物馆的 left-labelled 条目):一旦
面板索引与 bar 时间戳错位,`BookNautilusEngine` 会**静默把整本 book 归零重仓为「从未成交」**,
不报错不告警——这正是本票要防的前视类别。

**逐 vendor 实证表**(qs-3jxz,#599,均以活探针实测,非猜测):

| Vendor / adapter | 实证方法 | 结论 | 处理 |
|---|---|---|---|
| `ib_source` | 核对 Nautilus 自己的 IB 集成源码(`_ib_bar_to_ts_event`/`_ib_bar_to_ts_init`) | IB 原始 bar 日期是**起点**;曾错误读 `ts_event`(开盘),应读 `ts_init`(收盘) | 修复,每根 IB bar 早标了一整根 bar 宽度 |
| `ccxt`(okx) | 20 秒间隔连续拉取三次,抓到仍在形成的当根 bar 打在自己桶的起点 | **开盘**标注 | 按 `parse_timeframe` 位移到收盘,仅 okx(`crypto_perp.yaml` 唯一数据源),其余 150+ 交易所未验证不位移(ccxt 自己的 issue #2206/#3034 记录无统一惯例) |
| `eodhd_intraday` | 抓开盘集合竞价成交量尖峰(约 129 万股 vs 相邻分钟 1–9 万股)落在哪根 bar 里 | **开盘**标注 | 每个 timeframe 位移一个 bar 宽度 |
| `yahoo_chart` | 已在代码注释里自承 | 开盘标注,与收盘约定矛盾 | **禁入**(排除而非修复——从未是任何市场的 registry 默认) |
| `eodhd_eod`/`raw_src`/`cn.stock`(jqdata)/`akshare_cn`/`yfinance` | 日期专属字段(UTC 午夜) | 有意的、自洽的**纯日期**惯例(承重 daily producer 共享) | 不算违规——日期字段没有区间侧可选 |
| tick 聚合(`quant.data.tick.aggregate`) | 复核发现此前用**桶起点(left-labelled)**打 ts | 与约定矛盾(qs-jcra cadence 设计核查坐实) | `time_bars` 改桶终点,`tick_bars`/`volume_bars` 改闭桶的最后一笔 tick 时刻(qs-uupk,#580) |

引用:`tests/data/test_bar_timestamp_convention.py`;`CONTEXT.md`「bar 时刻」词条;
PR #574/#580/#599 commit 详情。

### ⑤ cadence 不变性契约五连(qs-v1nr #584,qs-l8e2 #585,qs-6vwx #586,qs-spuj #587,qs-uou4 #588)

「低频跑高频」——同一本 book 在日频 replay 与 1 分钟聚合到日频 replay 上必须给出**逐位相同**的
决策序列——从「大家小心点」变成了 **CI 矩阵的性质**,五步各自可独立验收:

1. **`panel_view`(qs-v1nr,#584)**——`panel_view(bars, moments, fields, *, adjustment_scale) ->
   field-panels`,一个纯函数同时服务批量 `VectorEngine` 窗口和增量 `BookStrategy`/papertrack
   replay 调用;`ohlcv_panels`/`us_ohlcv_panels` 不变,回归测试钉死 `panel_view` 在日线 + 单个
   CLOSE moment 上逐位复现它们的输出(「一份契约,两个入口」)。
2. **聚合子步骤双实现 + parity(qs-l8e2,#585)**——新增 `nautilus_time_bars`(复用 Nautilus 自己的
   `TimeBarAggregator`,薄驱动层,不重实现聚合逻辑)与既有 `time_bars`(R 实现)做五维度逐项
   parity(bar 时间戳/区间开闭/未完成桶/无成交区间/OHLC 计算),全部一致——`TimeBarAggregator`
   的默认参数(`interval_type="left-open"`, `timestamp_on_close=True`)恰好就是④钉死的约定。
3. **as-of 语义金丝雀(qs-6vwx,#586)**——参数化断言四种情形(边界恰在收盘时刻/进行中 bar 不可见/
   moment 早于首根 bar/永不收盘的 bucket),批量与增量两条路径共用同一段断言代码,变异测试
   (`searchsorted side="right"→"left"`)验证这套断言确实能在右闭边界被破坏时报红。
4. **复权缝(qs-spuj,#587)**——`panel_view(adjustment_scale=...)` 聚合后处理,不写第三套复权代码;
   `ex_date_free_window` 显式判定某个窗口是否含已知除权除息日(供 CI 矩阵复用,不是运行时静默跳过);
   面板级基准一致性闸(`panel_field_basis_consistency`)复用 qs-3qyx 交付的单标的版本,推广到面板
   形状,FAIL 级、无条件跑。端到端测试:合成一个真实跨 2:1 拆股的 fixture,`panel_view`(as-traded
   bars + 复权乘子)与 `panel_view`(vendor 已复权 bars)逐位相同。
5. **CI 测试矩阵(qs-uou4,#588)**——`BOOK_REGISTRY` 里 `us_diversified`/`overnight_etf` 各跑一遍
   「日频面板 replay」vs「1m 聚合到日频面板 replay」,`diff_sequences` 逐位比对,外加一本最小的
   crypto.spot 测试局部 book(结构上不可能豁免,单独断言钉死)。

引用:`docs/superpowers/specs/2026-07-28-cadence-invariant-panel-contract.md`;PR #584–#588。

### ⑥ BookStrategy 删最后双实现(qs-wnok,#579)+ moments 落地(qs-ohjv,#589)

`quant.strategy.book_strategy.BookStrategy` 吃 `TradableToken`,按 `token.moments` 设 timer,每个
时点直接调 `spec.target_weights(panel, asof, field)` 拿目标权重,用 `quant.portfolio.sizing.
target_shares`(与 `LiveEngine`/`BookNautilusEngine` 共享的同一 sizing 原语)按账户权益定量下单。
**删除 `OvernightEtfStrategy` 手写实现**(`select_longs`/`target_qty`/死代码 `next_fire_utc`/
`_EXCHANGE_TZ`)及 `UNIVERSE`/`window=40`/`gross=0.95` 三处常量重复。

`quant replay-decisions --against golden` 对 `overnight_etf`(500 条)/`us_diversified`(12 条)
逐条相同,证明这次「删掉最后一处双实现」的重构没有改变行为——这正是①的证据工具第一次在真实重构上
被使用,而不只是自证。

`qs-ohjv`(#589)接着落地 ADR-0011 前两层:`SessionMoment`/`PeriodicMoment` 落地,顺手修一个
**潜伏 bug**——旧 `moments_from_anchors` 无条件把 `OPEN→EXIT_INSET`/`CLOSE→ENTRY_INSET` 焊死在
共享构造器里,把 `overnight_etf` 一本书的方向假设(收盘进场/开盘出场)当成了市场/锚点本身的性质,
一本反向「开盘进场」的书会静默拿到反的 inset,当时零测试覆盖。两个注册 book 迁移到直接声明
`moments=` 后,`replay-decisions --against golden` 验证 500/12 条决策**逐位不变**。

引用:`src/quant/strategy/book_strategy.py`;`src/quant/papertrack/books.py:96-157`。

### ⑦ 风控线:六张票收紧执行层的安全带

| 票(#PR) | 修的洞 | 危险等级 |
|---|---|---|
| `qs-2c17`(#581) | `alpaca`/`ccxt`/`paper` 三处 adapter 把「过期」窄化成 `CANCELED`,信息损失;`paper_options.py` 的限价单超时/到期合约强平也犯了同样的错(且是最高风险路径——Deribit 期权) | 中——对账记录失真 |
| `qs-cyre`(#591) | 自动日内回撤断路器触发后 latch 到 `HALTED`,而 `HALTED` **拒绝一切,连 reduce-only 出场都拒** | **高——止损触发后反而冻结了出场** |
| `qs-243k`(#592) | `max_position_pct`/`max_gross_exposure` 原被 `order.side == BUY` 包着,任何 `SELL`(含无持仓开空)完全绕过两个上限 | **高——默认配置下做空敞口事实无上限** |
| `qs-9d0t`(#593) | IB `TradingNode` 壳(真钱路径)从未显式传 `risk_engine=`,库默认空 `max_notional_per_order={}` 等于无上限 | **高——fat-finger 帽形同虚设** |
| `qs-nl2f`(#597) | 没有跨 broker 的统一撤单/清仓入口 | 中——事故响应时手忙脚乱 |
| `qs-offm`(#598) | 订单归属(哪本 book 下的)只是「哪个 sqlite 文件」这个外部约定,库里无字段可查询/约束 | 中——事故复盘时查不清账 |

**`qs-cyre` 与 `qs-243k` 值得展开**:两者都是「防御机制本身留了一条后门」的类型。前者的教训是
**HALTED/REDUCING 不是同义词**——核对 Nautilus `risk/engine.pyx`(v1.221.0)实证:`HALTED` 拒绝
一切含 reduce-only,`REDUCING` 放行 reduce-only、拒绝加仓;本仓复刻的 `TradingState` 三态本就是
Nautilus analog,选错的只是断路器的 latch 目标。后者的教训是**用 `order.side` 做风控分支本身就是
错的判据**——`side == BUY` 是一个语法条件,「是否新增敞口」才是语义条件;修法是改按
`_exposure_split()` 的 `opening_qty`(是否新增 `|net position|`)门控,`BUY`/`SELL` 对称受限。

`qs-snpp`(#601)是这条线的收尾裁决:`BookNautilusEngine`/`book_e2e_check` 此前对 Nautilus
`RiskEngine` 和本仓 `RiskManager` 两套风控都不接。按机制分裁:IB `TradingNode` 壳的 $125k
fat-finger 名义帽显式**豁免**(venue-specific 常数,`book_e2e` 跑遍所有市场,不该焊进
market-agnostic 闸门);`RiskManager` 的 `max_position_pct`/`max_gross_exposure` 改为**可选接入**
(通过结构化 `RiskGate` Protocol,不直接 `import RiskManager`,避免 `quant.backtest` ↔
`quant.execution` 兄弟包环)。

引用:`src/quant/execution/risk.py`;`src/quant/execution/ib_node.py`;
`src/quant/experiment/book_e2e.py:79-151`。

### ⑧ 研究诚实根修:`run_experiment` 两段拆分(qs-u201,#596)

**病**:#558 的止血护栏 `SameFamilyParallelError` 是「先挡住再说」——同 family 并行跑直接拒绝,
不是根修。

**药**:`run_experiment` 内部拆成 `precompute_experiment`(段 A——OOS 收益 + 全部不读 ledger 的闸,
embarrassingly parallel)+ `finish_experiment`(段 B——`family_history` 计费、DSR/net-gain 闸、
落 ledger,串行)。`run_experiment` 自身签名与单跑行为零变化(等价于
`finish_experiment(precompute_experiment(...))`)。`run_queue(n_jobs>1)` 现在把段 A 丢进 worker
池,段 B 永远在主进程按队列序逐个串行跑——**同 family 批次并行的 `n_trials_effective`/`dsr_prob`/
`verdict` 与 `n_jobs=1` 逐字段相同,两次并行跑之间也相同**。拒跑测试改写为**并行 ≡ 串行等价测试**。

这是 CLAUDE.md「研究诚实」这一行(诚实 `n_trials`)第一次从「靠止血护栏防止犯错」升级到
「架构上不可能算错」。

引用:`src/quant/experiment/harness.py`(`precompute_experiment`/`finish_experiment`)。

### ⑨ 流程:changelog 碎片化(qs-t2s2 #583,qs-uou4 修复 #595)

**病(实测数字)**:`docs/changelog.md` 顶部插入是并行开发的结构性串行点——**2026-07-27 通宵清票
实测 11 个并行 PR 全因这个锚点互相冲突,7 次 rebase 往返,CI 成本 O(N²)**。

**药**:改为 towncrier 式碎片目录 `changelog.d/<ticket-or-#PR>.md`——每个 PR 写各自的新文件,
结构上零冲突;`scripts/changelog_compile.py` 是纯 stdlib 聚合脚本(评估过直接用 towncrier——
docsgov 包被测试强制 stdlib-only + 零 `uv sync`,towncrier 作为第三方包不管 import 还是 subprocess
都要求先装进某个 env,直接违反这条不变量,故自研)。

**这个闸自己咬自己一口(qs-uou4,#595)**:第一版实现里,`changelog.d/qs-uou4.md` 标题误引了
`qs-spuj` 的 #587(而不是自己的 #588),靠它蒙混过了 docsgov 闸——因为闸门当时的判据只是「存在
任意 `#\d+`」。修法把判据收紧成 `expected_pr` 参数,CI 通过 `DOCSGOV_PR_NUMBER` env var 传本 PR
号,从「任意 #NNN」收紧成「必须是本 PR 自己的号」。**这条加固闸的第一个客户就是自己**——
`changelog.d/593.md` 引用 `#593`,但实际 PR 号是 `#595`,`expected_pr` 闸立刻抓到,当场改名改号。
「总在报警的检查等于没有检查」的反例:这个闸不仅没有总在报警,它抓到了自己的第一次错误。

引用:PR #583(`scripts/changelog_compile.py`)、#595(`quant.docsgov.changelog.check_changelog`
的 `expected_pr` 参数)。

### ⑩ 验收:聚合 review + 全链 e2e(qs-uou4 review 修复 #595,#594)

`test(integration): v0.7 全流程验收 e2e`(#594)——一条贯穿式测试把 v0.7 当日落地的几条缝
(#587–#592)在**同一个合成宇宙**上串起来,断言跨缝一致性而非各自的单元行为。它发现并修复了测试
自身的两个 fixture bug:一是 2:1 拆股幅度被漂移稀释到刚好低于 `audit_panels` 阈值;二是——
**测试 book 权重超过自己声明的 `max_position_pct` 导致订单被静默拒绝、账本冻结**——这正是下面
事故博物馆「决策匹配但从没成交」条目的直接来源,并新增显式断言防止类似的空转回归。

v0.7 的验收还包含一次**跨层聚合 review**(按数据/执行/实验层分轨过一遍 Cloud Reviewer/CI):
`docs(docsgov)`(#595)记录「实验层判了 Request changes,两条 Major」,直接对应⑨的两处修复。

---

## 四、方法论沉淀:五条原则,各配一个本轮真实战例

| 原则 | 本轮战例 |
|---|---|
| **REJECT 是交付物** | `qs-z2m8`(overnight 真成本重裁):research DSR fail @aggressive/central,live Sharpe 0.40——**撤销**此前 confirmed 判定,不是掩盖,是写进 v0.6 完成定义表格里公开 |
| **用数字不用断言** | ADR-0010/0011 的「留/退」判断从来不是「感觉重复」,而是 5.6ms vs 417ms(74x)、11.08ms→649.90ms vs 106.30ms→36,991.19ms(9.6x→56.9x)这类逐档实测;「BaseBroker 该退」「状态映射表该退」两次初判都是**没有数字支撑的直觉**,都被证否 |
| **总在报警的检查等于没有检查** | changelog PR-link 闸从「任意 #NNN」收紧到 `expected_pr` 参数化校验,**它加固当天就抓到了自己的错误**(#595 的 `593.md` 引错号)——一个从不误报也从不漏报的闸,和一个从不触发的闸,看起来一样安全,直到它真的被测试 |
| **证据工具先于重构** | `qs-x8s7`(replay/golden)先于 `qs-jao4`/`qs-wnok`/`qs-df69` 三张执行层重构票landing——工具本身在投入使用第一周就抓到两个独立的非确定性 bug(`set()` 迭代顺序、pandas 跨架构浮点解析),这不是巧合,是「先追求可证伪的证明,再动手」这个顺序换来的免费副产品 |
| **差异表先于合并** | ADR-0010/0011 都以「先做差异对照表,把统一/合并当作需要被证明成立的结论」开篇——`BaseBroker`/状态映射表两次侥幸没被误退,`EventMoment` 被正确地识别为「不能强行统一」,靠的都是这张表,不是一句「感觉应该合」 |

---

## 参考索引

- ADR:`docs/adr/0008-*.md`、`0009-*.md`、`0010-*.md`、`0011-*.md`
- 设计 spec:`docs/superpowers/specs/2026-07-28-{strategy-lifecycle-contract-design,parallel-
  abstraction-audit,moment-primitive-unification,cadence-invariant-panel-contract}.md`
- Changelog:`docs/changelog.md`(towncrier 聚合前的历史条目)+ `git log --format='%H %s'
  5aec8806..HEAD`(PR #570–#602,本文枚举的全部提交)
- 下一篇:`docs/onboarding/architecture-tour.md`(当前架构完整教学)
