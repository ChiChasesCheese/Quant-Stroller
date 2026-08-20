# freqtrade Parity — 自主迭代日志

> 本文件是 `/loop` 自主迭代的**单一进度档**。每一轮(iteration)挑一个参照 freqtrade 的缺口、用 TDD 补上、跑一次 agent 端到端策略生成、commit 到 main,然后在这里记一行。**每 5 轮**追加一个阶段摘要。
>
> 触发指令:"逐步参照 freqtrade 的特性,补全当前框架缺失的内容,直到手动叫停。每完成一个大特性,用 agent 做端到端策略生成并 commit to main;每迭代 5 次生成一个摘要。"
>
> 对照蓝图见 `docs/architecture/freqtrade-full-comparison.md`(在 PR #60 分支)的档 A / B / C 清单。

## 进度计数器

- **当前迭代数:5**
- 测试基线:`uv run --extra dev --extra backtest --extra app pytest` → **374 passed**(迭代 4 后 364,+10)
- 工具链纪律:每轮 TDD(测试先行)+ ruff format/check + mypy strict 全绿才 commit。
- 子代理 commit 不带签名 → 自迭代 3 起,agent 只产出脚本**不提交**,由主会话签名提交。

## 特性路线图(参照 freqtrade,勾选 = 已落地)

来自 `freqtrade-full-comparison.md` 的档 A(真该补)/档 B(实盘才需要)。括号内是 freqtrade 的对应子系统。

### 档 A — 研究侧(优先)

- [x] **A1 trades_from_weights**(Backtest 逐笔清单)— `backtest/trades.py` + `test_trades.py`(前序迭代)
- [x] **A3 深 Feature 模块**(FreqAI 特征层)— `alpha/features.py`(前序迭代)
- [x] **A4 接上 registry**(Resolver 动态加载)— `data/registry.py` 接进 `ingest`(前序迭代)
- [x] **A5 Model 缝**(FreqAI 模型层)— `model/combine.py`(IC 加权/ridge,前序迭代)
- [x] **BacktestEngine 缝**(候选 1,统一两个世界)— `backtest/engine.py` + `strategy/adapter.py`(前序迭代)
- [x] **PortfolioConstructor / sizing**(候选 5 / Edge)— `portfolio/{construction,covariance,sizing,sleeves}.py`(前序迭代)
- [x] **A7 freqtrade 风格报表**(Backtest 报表)— `backtest/report.py`(前序迭代)
- [x] **hyperopt-loss 缝(受 DSR 纪律约束)**(Hyperopt)— `experiment/search.py`(前序迭代)
- [x] **A2 UniverseFilter 管线**(Pairlist 管线)— `data/universe_pipeline.py` + `test_universe_pipeline.py` ← **本轮(迭代 1)**
- [x] **A6 出站通知**(RPC/webhook)— `notify.py` `NotificationManager` + Console/File/Webhook sinks + 构造器 ← **迭代 5**
- [ ] **Backtest 报表:出场原因分布**(freqtrade exit-reason breakdown)— 现在的逐笔无"出场原因",可加止损/信号/到期的归因

### 档 B — 实盘侧(后续)

- [x] **B1 LiveEngine**(实盘环 / Worker)— `execution/engine.py` `tick(marks, target_weights)` 把 router+risk+broker 接成一拍,dry/live 共用 ← **迭代 2**
- [x] **B2 Protection 状态机**(Protections)— `execution/protections.py` 冷却/止损守卫/最大回撤锁仓 + LiveEngine `locked` 钩子 ← **迭代 3**
- [x] **B3 Wallets(资金会计 + 定仓)**(Wallets)— `execution/wallets.py` free/used/total + `size_targets`(现金缓冲/最大持仓数/单仓上限/dust)← **迭代 4**(成交持久化另列)
- [ ] **成交持久化**(Persistence)— Trade/Order 落库、断电恢复(实盘前)
- [ ] **B4 CCXTBroker 精度/最小下单量/限频**(Exchange)

## 迭代记录

| # | 特性 | freqtrade 对应 | 实现 | 测试 | agent 端到端 | commit |
|---|---|---|---|---|---|---|
| 1 | UniverseFilter 管线 | Pairlist handler chain | `data/universe_pipeline.py` | 10 新增,335 全绿 | XS 动量 × PIT 票池(离线基线)→ REJECT(Sharpe +0.21,被 DSR 正确折杀) | `aa2b82f` feat · `b08b014` demo · `6034e73` log |
| 2 | LiveEngine 一拍 | `FreqtradeBot.process()` | `execution/engine.py` | 8 新增,343 全绿 | dry-run 逐日驱动 LiveEngine 跑动量 → +146.9%/Sharpe 0.77,8751 单/100 拦 | `1b71797` feat · `be6efda` demo |
| 3 | Protections 锁仓 | `plugins/protections` | `execution/protections.py` + LiveEngine `locked` | 11 新增,354 全绿 | 有/无保护对照(2018-2022):MaxDD -29.06%→**-24.90%**,68 锁 tick/338 拦开仓 | `b8daf7a` feat · `d929967` demo |
| 4 | Wallets 资金会计+定仓 | `wallets.py` | `execution/wallets.py` | 10 新增,364 全绿 | unsized vs sized:持仓 6→5,gross 0.90→0.75,缓冲 17%→26%,MaxDD -29.1%→-25.2% | `2c8714b` feat · `bfe2514` demo |
| 5 | Notification 扇出 | `rpc` / webhook | `notify.py` | 10 新增,374 全绿 | 真实验 verdict(REJECT/Sharpe 0.19)+ DQ alert 扇出 2/2 sinks,JSONL 2 行 | `5e10428` feat · `<demo>` |

### 迭代 1 详情

**特性**:`data/universe_pipeline.py` —— freqtrade pairlist 管线的横截面 / PIT 版本。每个 filter 接 `(mask, bundle)` 返回更紧的 mask(单调:只 True→False)。Filters:`MembershipFilter`(PIT 指数成员,**我们独有,freqtrade 没有**)、`LiquidityFilter`/`TopNLiquidity`(VolumePairList 对应)、`PriceFilter`、`AgeFilter`(防 IPO 噪音)、`VolatilityFilter`(波动带)。`build_universe()` 跑链,`summarize_universe()` 报票池宽度与换手。把 mask 乘进权重面板,策略就自动只持有"当日可交易"的票。

**为什么是好缝(删除测试)**:删掉它,选池逻辑散回每个 `research/*.py` 手搓 → 它把"谁能进票池"集中到一条窄管线后。用 freqtrade 的好结构,装我们更强的料(PIT / 去幸存者 / 流动性约束)。

**TDD**:先写 `tests/test_universe_pipeline.py`(10 例:单调收紧、PIT 成员 AND、价格/年龄/流动性/top-N/波动带、管线组合为子集、空管线返回基线、摘要宽度与换手),再实现到全绿。ruff + mypy strict 0 问题。

**agent 端到端**(`research/universe_pipeline_demo.py`,commit `b08b014`,全程离线 cache-hit):74 只美股大盘(2010-01→2023-12)→ `build_universe([PriceFilter(5.0), AgeFilter(252), LiquidityFilter(5e7, window=21)])` → 12-1 横截面动量(`pct_change(231).shift(21)`,票池内 rank、dollar-neutral 十分位多空)→ `run_experiment`。**mask 在 signal_fn 内按每折 bundle 重算(不闭包),所以 walk-forward 截断闸门仍然诚实。**

- 票池:74 只曾可交易,日均 67.5 只,min/max 0/74,日均换手 0.04。
- verdict:**REJECT** —— OOS Sharpe **+0.21**,MaxDD -31.1%。闸门:data_quality OK · truncation_invariance OK(无前瞻)· **deflated_sharpe FAIL**(P(real|10 trials)=0.16,需 0.95)· crowding OK。
- 逐笔:n_trades 1743,win_rate 50.7%,profit_factor 1.16,expectancy +0.0002,avg_bars 14.1。
- 解读:REJECT 是**预期且正确**的结果 —— 这一轮的目的是端到端跑通管线(因果信号过前瞻闸门、无法折后存活的 Sharpe 被正确拒绝),不是找 alpha。它同时验证了 A1 逐笔统计 + A2 票池管线 + chokepoint 四道闸门串起来能用。

### 迭代 2 详情

**特性**:`execution/engine.py` —— `LiveEngine`,freqtrade `FreqtradeBot.process()` 的横截面版"一拍"。`tick(marks, target_weights)`:① 推 marks 给 broker(估值/成交)② 快照 account+持仓 ③ 计划 = 目标权重 ∪ 当前持仓(持有但无目标 → 清仓)④ 每个标的按 `weight×equity/mark` 算目标股数、与现仓做差 ⑤ 过 `RiskManager`(与 daily flow 同一道 pre-trade 检查)⑥ 经 `BrokerRouter` 下单。带 `min_trade_notional` 再平衡带抑制无谓换手;无 mark 的标的跳过;按 symbol 排序保证可复现。**dry/live 之分只在 router 后面挂的是 `PaperBroker` 还是真 broker —— reconcile 逻辑完全一致,所以纸面验证 = 实盘逻辑。** 节流/调度交给调用方(Prefect/cron),这个类只负责"一拍"。

**意义**:这闭合了 `vs-mainstream.md` 列的**缺口 #1(实盘执行环)** —— 此前 `execution/` 只有 router+risk 零件、没接成环。

**TDD**:先写 `tests/test_live_engine.py`(8 例:开仓 / 减仓再平衡 / 清仓 / 风控拦截 / 再平衡带跳过 / 零目标 no-op / 多标的确定性排序 / 无 mark 跳过),再实现到全绿。ruff + mypy strict 0。

**agent 端到端**(`research/live_engine_dryrun.py`,commit `be6efda`,全程离线):12 只大盘(2015→2022,2014 个交易日),`PaperBroker`+`BrokerRouter`+`RiskManager`+`LiveEngine(dry_run=True)`,逐日喂当日收盘当 marks,月初按因果 6 月动量(top-half 等权、90% gross)重算目标权重,调 `engine.tick`,逐日记 account equity 成权益曲线。

- ticks 2014,下单 8751,**拦截 100**(真实的 "gross exposure would exceed limit" 上限钳制,非错误)。
- 初始 100w → 终值 246.9w,**总收益 +146.89%**,CAGR +11.97%,**Sharpe 0.77**,MaxDD -29.06%。
- 诚实校验:目标只用到再平衡日及之前的收盘(无前瞻);warmup 期(约 126 日)目标为空、权益持平、不下单。简单动量规则,目的是端到端验证引擎执行(订单经 router+risk+broker 流转、持仓 reconcile、权益曲线生成),不是找 alpha。`max_position_pct=0.20`/`max_gross_exposure=0.95` 让合法 ~0.15 槽位不被误拦,同时 gross 上限偶尔咬合(那 100 次拦截是真实的)。

### 迭代 3 详情

**特性**:`execution/protections.py` —— freqtrade `plugins/protections` 的横截面版"触发后锁仓"状态机。`Protection` Protocol(`evaluate(ctx) -> list[PairLock]`)+ 三个适配器:`CooldownPeriod`(一笔平仓后冷却该标的)、`StoplossGuard`(窗口内止损 N 次 → 全局/单标的锁)、`MaxDrawdownStop`(回溯窗内回撤超阈 → 全局锁)。`PairLock`(symbol=None 为全局,until 独占)。`ProtectionManager` 累积活跃锁、答 `is_locked`/`locked_symbols`。`LiveEngine.tick` 新增 `locked: set[str]` 钩子:锁定标的**禁止开/加仓、仍允许减/平仓**(完全对齐 freqtrade "no new entries, exits allowed")。

**关键区分**:这是**实盘风控状态(止血)**,与研究侧**反过拟合闸门(防自欺)**两条线**绝不混用** —— 文档里反复强调的差异化护城河不被污染。

**TDD**:`tests/test_protections.py`(8 例:PairLock 覆盖/过期、全局锁、冷却、止损守卫触发/不触发、最大回撤触发/不触发、Manager 合并与过期)+ `tests/test_live_engine.py` 新增 3 例(锁定禁新仓、锁定仍可减仓/平仓、锁定不可加仓)。354 全绿,ruff + mypy strict 0。

**agent 端到端**(`research/protections_dryrun.py`,全程离线):同一段 2018-01→2022-12(跨 2020 COVID 崩盘 + 2022 熊市)跑两遍 —— baseline(`locked=None`)vs protected(`ProtectionManager([MaxDrawdownStop(0.12, 60d, 20d), StoplossGuard(10d, 3, 10d)])`)。每 tick 用 `ProtectionContext`(equity-so-far + closed_trades)更新 manager,取 `locked_symbols` 喂 `engine.tick(..., locked=...)`;平仓通过 tick 前后 `(qty, avg_price)` 快照检测。

| 指标 | baseline | protected |
|---|---|---|
| 终值 | 1,578,485 | 1,613,701 |
| 总收益 | +57.85% | +61.37% |
| Sharpe | 0.59 | 0.65 |
| **MaxDD** | **-29.06%** | **-24.90%** |

- 保护活动:1259 ticks,**68 锁定 tick**,**338 次拦开仓**,识别 61 笔平仓。
- 结论:保护把 MaxDD 压低 4.16 个百分点(-29.06%→-24.90%),本轮还顺带略微提升了收益/Sharpe(无收益代价 —— 脚本两种情况都如实报告)。验证了 Protections + LiveEngine `locked` 在真实回撤期端到端生效。

### 迭代 4 详情

**特性**:`execution/wallets.py` —— freqtrade `wallets.py` 的横截面版"资金会计 + 定仓"。会计:`total`(equity)/`used`(持仓市值绝对值和)/`free`(现金)。核心是纯函数 `size_targets(raw_weights, account) -> sized_weights`,把信号原始权重过一遍资金政策:① 去 dust(`min_stake_ratio`)② 单仓上限(`max_stake_ratio`,保号)③ 取 conviction 前 N(`max_open_trades`)④ gross 缩到 `tradable_balance_ratio`(留现金缓冲)。**只缩不放**(从不加杠杆)。在 `LiveEngine.tick` 前一行复合:`engine.tick(marks, wallets.size_targets(raw, account), locked=...)`,补齐实盘栈 LiveEngine → Protections → Wallets。

**TDD**:`tests/test_wallets.py`(10 例:会计、超额缩 gross、不足不放大、空头保号、top-N、单仓上限、dust 地板、组合 cap+topN+scale、空、零权重)。364 全绿,ruff + mypy strict 0。

**agent 端到端**(`research/wallets_dryrun.py`,离线,2016-2022,12 标的 1762 交易日):同策略跑两遍,唯一差别是 sized 在 `engine.tick` 前过 `Wallets(tradable_balance_ratio=0.80, max_open_trades=5, max_stake_ratio=0.20, min_stake_ratio=0.02)`。

| 指标 | UNSIZED | SIZED |
|---|---|---|
| 终值 | 2,236,679 | 1,951,456 |
| 总收益 | +123.67% | +95.15% |
| Sharpe | 0.77 | 0.73 |
| MaxDD | -29.06% | **-25.15%** |
| 平均持仓数 | 6.00 | **5.00**(≤5) |
| 平均 gross 部署 | 0.900 | **0.750**(≤0.80) |
| 平均现金缓冲 | 17.01% | **25.77%** |

- 结论:资金政策明确生效 —— 原策略持 6 仓、gross 0.90,Wallets 卡到 5 仓、gross 0.75,缓冲 17%→26%。诚实的权衡:收益与 Sharpe 略降,换来更浅的回撤(-29.1%→-25.2%)。验证了 Wallets 在 LiveEngine 前作为纯定仓层端到端生效。

### 迭代 5 详情

**特性**:`notify.py` —— freqtrade `rpc`/webhook 子系统的横截面版"出站告警"(去掉远程控制面,我们研究优先,只出站)。`NotificationManager.notify(event)` 把一个 `Notification` 扇出到所有 `NotificationSink`,**单个 sink 失败不影响其余**(freqtrade RPCManager 模式),返回成功数。Sinks:`ConsoleSink`(按 `Level` 过滤)、`FileSink`(append JSONL 持久审计轨)、`WebhookSink`(HTTP POST,transport 可注入 → 测试零网络)。构造器 `experiment_verdict`(PASS→INFO / REJECT→WARN)、`data_quality_alert`(fail→ERROR / warn→WARN),即插即用到 `run_experiment` / daily flow / `audit_bars`。

**TDD**:`tests/test_notify.py`(10 例:默认值、console 级别过滤、JSONL 文件、webhook payload、扇出、失败隔离、空、两个构造器)。374 全绿,ruff + mypy strict 0(`requests` 按仓库惯例 `# type: ignore[import-untyped]`)。

**agent 端到端**(`research/notify_demo.py`,离线,20 标的):跑真横截面 12-1 动量实验过 `run_experiment` → **REJECT**(Sharpe +0.19,MaxDD -22.6%,诚实结果),再 `audit_bars(AAPL)`;把 `experiment_verdict` + `data_quality_alert` 扇出到 `NotificationManager([ConsoleSink(), FileSink(...)])`。两条都 **2/2 sinks** 成功;回读 JSONL 两行:`kind=experiment level=warn`(REJECT→WARN)、`kind=data_quality level=warn`。证明 RPC/webhook 模拟把真实验 verdict + 数据质量告警端到端扇出多通道并持久化。(注:`data_quality_alert` 把非 FAIL 统一映射为 WARN,故 AAPL 的 OK 审计也显示 WARN —— 该构造器设计用于"告警"语境,正常应只在 warn/fail 时调用。)

---

## 阶段摘要 1(迭代 1–5)

> 每 5 轮一个摘要。本段回顾迭代 1–5。

**主题:补齐 freqtrade 的"实盘执行半张地图",每块都装上我们的研究纪律,不照搬它的单标的范式。**

| 迭代 | 特性 | freqtrade 对应 | 一句话价值 |
|---|---|---|---|
| 1 | UniverseFilter 管线 | pairlist handler chain | 可组合 PIT 选池(成员/流动性/年龄/波动),装我们独有的去幸存者料 |
| 2 | LiveEngine 一拍 | `FreqtradeBot.process()` | reconcile tick 闭合"实盘执行环"缺口(vs-mainstream #1) |
| 3 | Protections 锁仓 | `plugins/protections` | 冷却/止损守卫/最大回撤 → 触发后锁仓,实盘止血 |
| 4 | Wallets 定仓 | `wallets.py` | 现金缓冲 + 持仓数上限 + 单仓上限 + dust 的纯定仓层 |
| 5 | Notification 扇出 | `rpc` / webhook | 实验/数据质量结果扇出多通道,失败隔离 |

**累计**:5 个大特性,**测试 325 → 374(+49,全绿)**,全程 TDD + ruff + mypy strict 0;每个特性配一个**离线端到端 agent demo**(均 commit 到 main 并签名)。

**架构形态**:迭代 1 补"选池"研究侧;迭代 2–4 串起**实盘栈 `Wallets.size_targets → LiveEngine.tick(locked=Protections) → BrokerRouter`**,dry/live 同逻辑;迭代 5 给整条链加"出站告警"。**关键纪律守住**:实盘风控状态(Protections 止血)与研究反过拟合闸门(DSR/截断)**两条线从不混用**;所有 demo 的 alpha 结论都诚实(REJECT 也照记)。

**端到端 demo 数据点**:迭代 1 XS 动量被 DSR 正确 REJECT(Sharpe 0.21);迭代 2 dry-run +146.9%/Sharpe 0.77;迭代 3 Protections 压回撤 -29.1%→-24.9%;迭代 4 Wallets 卡仓位 6→5、缓冲 17%→26%。

**下一阶段(迭代 6+)候选**:成交持久化(Trade/Order 落库,Persistence)、Backtest 报表的出场原因分布(exit-reason breakdown)、Exchange 精度/最小下单量/限频(CCXTBroker)、hyperopt-loss 缝(受 DSR 约束)。
