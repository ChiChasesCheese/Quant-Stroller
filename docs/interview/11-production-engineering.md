# 11 · 生产工程与可靠性

> 一句话定位:这一章换的分是「你能不能被信任接触生产」。

!!! abstract "本章 20%(读完这个盒子拿到 80%)"
    - **可观测性有三支柱不够,交易系统要四根**:metrics / logs / traces 之外必须有**业务不变量监控**——仓位对账、PnL 归因、成交率。CPU 曲线全绿而仓位对不上,是最常见的"绿着挂"。
    - **SLO 把"要不要发版"变成算术题**。错误预算烧完就冻结功能、只做可靠性,不再靠嗓门决定。
    - **闸门要分硬闸与提醒**。本仓 CI 主 job 七道全阻塞(`.github/workflows/ci.yml:97`),advisory job **退出码恒 0** 只发 PR 评论(`.github/workflows/ci.yml:135`)。**把提醒做成硬闸会训练出绕闸文化。**
    - **闸的位置由误报成本决定,不是由"越早越好"决定**。changelog 闸放 pre-commit 会误报(后一个 commit 才补),所以它住在 pre-push,而且是**累积型**(整分支 vs origin/main)(`.githooks/pre-push:14`)。
    - **每一道闸都必须写清自己的盲区。** `[skip ci]` 被 squash 默认拼进合并提交消息,静默压掉 main 的 CI,至少 7 次合并中招;补的闸自身有一个**自指盲区**——写清楚它,才不会被当成比实际更强的保证。
    - **契约测试比端到端更值**。本仓 477 测试文件 / 3,504 测试函数 / 60,220 行,按 src 模块镜像 28 个子目录(`tests/README.md:1`),并有**架构契约测试**把模块图钉死。
    - **排障顺序是止血 → 定因 → 复盘**,"改回去能复原吗"是最强的因果证据。两个真实误诊说明:**报错的组件常常不是有病的组件**。
    - **警告不是控制。** 误配可以把生产调度路由到演示策略;修法是把 warning 换成 `ValueError`。
    - **多 agent 并行开发是一个分布式系统问题**:共享可变状态、幻读、租约、缺省值污染、虚假的异步——六类事故逐条对得上经典分布式问题。

---

## 11.1 可观测性:三支柱之外的第四根

### 11.1.1 三支柱各自回答什么问题

三者不是同一件事的三种格式,而是**三种不同的问题**:

| 支柱 | 回答的问题 | 数据形状 | 成本模型 | 典型误用 |
| --- | --- | --- | --- | --- |
| **metrics** | "现在正不正常?" | 预聚合的数值时间序列 | 与**基数**成正比,与流量无关 | 把 user_id 放进 label → 基数爆炸 |
| **logs** | "这一次具体发生了什么?" | 离散事件,可带任意字段 | 与**流量**成正比 | 无结构的字符串拼接,无法查询 |
| **traces** | "慢在哪一跳?谁调了谁?" | 带因果关系的 span 树 | 与流量成正比,靠采样压 | 只采成功请求,慢尾巴全丢 |

**面试里的判别句:** metrics 告诉你有事,logs 告诉你是什么事,traces 告诉你事发生在哪。三个都有还不够,因为它们都是**系统视角**的。

### 11.1.2 直方图 vs 平均值:为什么必须看 p99/p999

平均延迟是一个**几乎不携带信息**的数字。原因不是"平均值容易被极端值拉偏"这种常识,而是:

1. **用户体验由尾部决定。** 一个页面调 10 个后端服务,只要有一个落在 p99,整页就落在 p99。**扇出 N 次,用户看到的是 (1 − p)^N 的补**——10 次扇出下,单服务 p99 意味着约 **10%** 的请求至少踩中一次。
2. **平均值对双峰分布无意义。** 缓存命中 1 ms、未命中 200 ms,平均 20 ms 描述的是一个**不存在的请求**。
3. **平均值不可聚合成分位数,分位数也不可跨维度相加。** 两个服务各自 p99 = 10 ms,合起来的 p99 不是 20 ms,也不是 10 ms——只有直方图桶可以相加后再算分位。

**这条推论是面试高分点:采集端存直方图桶(HDR / 指数桶),不要存"每分钟的 p99"。** 存好的分位数无法再聚合,存桶可以。

在交易系统里再加一层:**p999 才是你的风险面**。下单路径每天跑几万次,p999 是每天几十次的真实事件,而这些事件恰好聚在最忙的时刻——**尾部延迟与市场波动正相关**,因为两者的驱动因素是同一个(消息量)。

### 11.1.3 RED 与 USE:两套指标该套在谁身上

| 方法 | 对象 | 三个指标 | 什么时候用 |
| --- | --- | --- | --- |
| **RED** | **服务 / 请求流** | Rate(QPS)、Errors(错误率)、Duration(延迟分布) | 面向用户的接口、下单通道 |
| **USE** | **资源** | Utilization(使用率)、Saturation(排队深度)、Errors(硬件/驱动错误) | CPU、磁盘、网卡、线程池、消息队列 |

关键区别:**RED 从需求侧看,USE 从供给侧看。** 排障时两套同时看才能定位——RED 说延迟涨了,USE 说是哪个资源饱和了。

**Saturation 是最被低估的一个。** Utilization 到 70% 时系统可能已经在排队,而排队深度(队列长度、线程池 pending 任务数)是延迟爆炸的**领先指标**;利用率是滞后指标。

### 11.1.4 第四支柱:业务不变量监控

这一节是本章与普通 SRE 材料拉开距离的地方。

**命题:在交易系统里,业务不变量的监控比 CPU 曲线重要一个数量级。** 理由是失败模式的形状不同——基础设施故障是**响亮**的(超时、5xx、进程死),业务不变量违反是**安静**的(系统一切正常,只是你的仓位和交易所的不一样)。

| 不变量 | 违反意味着 | 本仓的检查点 |
| --- | --- | --- |
| **本地持仓 = venue 持仓** | 有单没记上,或记了没发出去 | **boot-reconcile**:live 引擎重启后发第一单**之前**,拉 venue 真实持仓 + 挂单与本地 TradeDB diff,三类漂移(venue 有本地无 / 本地在飞 venue 无 / 同 symbol 数量不符)—— `src/quant/execution/boot_reconcile.py:50` |
| **订单状态单调前进** | 迟到的消息把已成交的单退回未成交 | `_STATE_RANK` 单调状态机 + terminal 冻结 + `filled_qty = max(new, old)` —— `src/quant/execution/trade_db.py:117` |
| **一个 client_id 只对应一次真实下单** | 崩溃重放变成重复下单 | `client_id` 是 `order_lifecycle` 表主键,`is_recorded(client_id)` 让重放跳过 —— `src/quant/execution/trade_db.py:277` |
| **实盘 PnL ≈ 回测在同一段时间的 PnL** | 执行漂移 / 数据不一致 / 策略接错 | PaperTrack reconcile;差额必须能归因到成本、滑点、时序三项之一 |
| **成交率 / 拒单率在带内** | 定价错、风控参数错、venue 规则变了 | RiskManager 的 pre-trade 逐单闸(`src/quant/execution/risk.py:53`) |

漂移的处理方式也值得说:`require_aligned_boot` 检出漂移就抛 `BootReconcileHaltError` **halt**,不是记一条日志继续跑(`src/quant/execution/boot_reconcile.py:144`)。**在钱的路径上,"不确定"必须等价于"停"。**

这张图回答:一次下单从意图到落账,四个支柱各自在哪一段起作用。

```mermaid
flowchart LR
    SIG["策略产出 signal"] --> RISK["RiskManager 逐单闸"]
    RISK --> SUB["submit 到 venue"]
    SUB --> ACK["venue ack / fill 回报"]
    ACK --> DB["TradeDB 单调状态机"]
    DB --> REC["boot-reconcile 对账"]

    RISK -.->|"RED · 拒单率"| M["metrics"]
    SUB -.->|"RED · 提交延迟 p999"| M
    ACK -.->|"traces · 每跳耗时"| T["traces"]
    DB -.->|"logs · 结构化状态转移"| L["logs"]
    REC -.->|"业务不变量 · 仓位差"| INV["第四支柱<br/>违反即 halt"]
```

---

## 11.2 SLI / SLO / 错误预算

### 11.2.1 三层定义,不要混

| 名词 | 定义 | 常见错误 |
| --- | --- | --- |
| **SLI** | 一个**可测量**的服务质量比值:好事件 / 总事件 | 把"CPU 使用率"当 SLI——它不是用户感知 |
| **SLO** | 对 SLI 的目标 + **时间窗**:如"30 天内 99.9% 的下单请求 < 50 ms" | 不写窗口的 SLO 无法判定 |
| **SLA** | 对外的合同 + 违约赔偿。SLO 必须**严于** SLA | 把 SLO 直接写进合同 |

**错误预算 = 1 − SLO。** 99.9% 的 SLO 在 30 天窗口里给你 **43.2 分钟**的预算。

### 11.2.2 错误预算如何把发版变成算术题

规则一句话:**预算有余 → 可以发版、可以冒险;预算烧完 → 冻结功能变更,只做可靠性工作,直到窗口滚动出去。**

它解决的是一个组织问题而非技术问题:开发想发版、SRE 想稳定,**这个冲突原本靠职级和嗓门解决**。错误预算把它换成一个双方事先同意的数字。

这也解释了为什么 **SLO 定得太高是有害的**:99.999% 的 SLO 给你 26 秒预算,任何一次部署都可能烧完——结果是没人再遵守它,SLO 退化成装饰。**SLO 应该定在"用户开始抱怨"的位置,不是"我们能做到的最好"的位置。**

### 11.2.3 交易系统的三个非常规 SLO

标准 SLO(可用性、延迟)在交易系统里不够,因为**系统可用但数据错误**是这个领域最贵的故障。

| SLO | SLI 定义 | 建议目标 | 为什么它比可用性重要 |
| --- | --- | --- | --- |
| **行情 gap 率** | 每交易日 bar 序列中缺失/重复的时间戳数 ÷ 应有的时间戳数 | 日线 0;分钟线 < 0.05% | 数据缺口不报错,它只是让因子悄悄算错。这是**安静故障**的典型 |
| **订单拒单率** | venue 拒单数 ÷ 提交数,按拒因分桶(精度、最小名义、风控、余额) | < 0.5%,且**任一拒因单日不超过 10 单** | 拒单率突变通常意味着 venue 规则变了或参数配错;分桶比总量更有诊断力 |
| **盘前对账通过率** | 开盘前 boot-reconcile 一次通过的天数 ÷ 交易日数 | 100%,任何一次失败都进复盘 | 这是唯一在**发第一单之前**能发现"昨天的账错了"的机会 |

第三个的目标定 100% 不是理想主义:它的**成本是延迟开盘而不是亏钱**,所以预算可以为零。**SLO 的目标值应该由违反的代价决定,不是由行业惯例决定**——这句话在系统设计轮同样能用。

---

## 11.3 发布工程:CI 的分层与本仓的真实形态

### 11.3.1 CI 分层:按"发现成本"排序

顺序原则只有一条:**先跑最便宜、最能定位的检查。** 一个 lint 错误没必要等 8 分钟的集成测试才被发现。

| 层 | 内容 | 典型耗时 | 反馈精度 |
| --- | --- | --- | --- |
| 1 · lint | 格式、未用变量、导入序 | 秒级 | 精确到行 |
| 2 · type | 静态类型(strict) | 十秒级 | 精确到行 |
| 3 · unit | 纯函数 / 单类 | 秒~分 | 精确到函数 |
| 4 · **contract** | 接口契约、架构契约、公共 API 契约 | 分钟级 | 精确到模块边界 |
| 5 · integration | 多模块拼装 | 分钟级 | 精确到子系统 |
| 6 · e2e | 全链路 | 十分钟级 | 只说"挂了" |

### 11.3.2 本仓 CI 的真实顺序

主 job 的七道闸,严格顺序执行:

```
ruff check → ruff format --check → mypy(strict) → lint-imports → pytest
  → resolved-config drift → docsgov all
```

—— `.github/workflows/ci.yml:97`,而且**全部 gated on 变更检测**:改文档不跑 pytest,改前端不跑 mypy。

`lint-imports` 排在 pytest **之前**是一个刻意的取舍:架构契约(`.importlinter` 6 条)跑起来只要几秒,却能拦下"新增一条从 `quant.data` 到 `quant.experiment` 的依赖"这种**改起来最贵**的错误。**越贵的错误越要早发现,即使它不是最便宜的检查。** 这条比"从快到慢排序"更接近真实的工程判断。

工作流按变更面拆成 **6 个**:`ci.yml` 主闸,`baseline.yml`(每周二定时 + 篮子代码变更时触发)、`docs.yml`、`frontend.yml`、`qlib.yml`、`warehouse.yml`。拆分依据是**变更面 × 触发条件**,不是"按团队拆"。

### 11.3.3 CI 设计要算钱

本仓 CI 跑在**自托管 runner** 上:`runs-on: [self-hosted, linux, X64, fornax]`,注释直言「私有仓 Actions 分钟是真钱」(`.github/workflows/ci.yml:53`)。

更细的一处:两条 advisory 提醒(策略改动缺 ledger 判决 / 能力改动缺 changelog)**合并成一个 job**,理由写在注释里——**每个 job 最低计费 1 分钟**(`.github/workflows/ci.yml:135`)。

> **这是 senior 才会主动提的维度:CI 是一条有单位成本的生产线,不是免费的自动化。**

面试里可以延伸的三个成本轴:

| 成本轴 | 表现 | 优化手段 |
| --- | --- | --- |
| **机器时间** | Actions 分钟账单 | 自托管 runner;变更检测门控;合并小 job |
| **人的等待时间** | PR 从提交到可合并的 wall clock | 并行化独立 job;快闸前置 |
| **信任成本** | flaky 测试让人学会"重跑一下" | flaky 必须当作 P1 修,而不是重试 |

第三条是最贵的:**一条被容忍的 flaky 测试,会把整套 CI 的信号价值拉到零**,因为红色不再意味着坏。

### 11.3.4 硬闸 vs 提醒

本仓的 advisory job **退出码恒 0**,永不阻塞;它做的事是用纯 stdlib 脚本分类 diff,然后 **upsert**(不是每次新增)一条 PR 评论(`.github/workflows/ci.yml:135`):

- 策略代码改了但没有对应的 **ledger** 判决 → 提醒
- 能力面改了但没写 changelog → 提醒

**为什么不做成硬闸?** 因为这两条规则有大量合法例外(重构、纯测试改动、回滚)。把有例外的规则做成硬闸,产出的是**绕闸文化**:人们学会写空 changelog、学会加 `[skip ci]`、学会 `--no-verify`。

> **命题:闸门要分"硬闸"与"提醒"。硬闸的判据是——违反它必然是错的。做不到"必然",就只能是提醒。**

这张图回答:一次改动从本地到 main,依次遇到哪些闸,哪些能拦住你、哪些只是说话。

```mermaid
flowchart TD
    E["编辑代码"] --> PC["pre-commit<br/>按暂存路径条件化<br/>ruff / mypy / mkdocs --strict"]
    PC -->|"fail-loud 不自动改文件"| E
    PC -->|"通过"| C["commit"]
    C --> PP["pre-push<br/>累积型 docsgov<br/>整分支 vs origin-main"]
    PP -->|"不跑 pytest"| PUSH["push"]
    PUSH --> CI1["CI 主 job · 七道硬闸<br/>ruff → format → mypy → lint-imports<br/>→ pytest → config drift → docsgov"]
    PUSH --> CI2["advisory job · 退出码恒 0<br/>upsert PR 评论"]
    CI1 -->|"红 = 不可合并"| BLOCK["阻塞"]
    CI2 -->|"永不阻塞"| NOTE["提醒:缺 ledger 判决 / 缺 changelog"]
    CI1 -->|"绿"| MERGE["squash merge 到 main"]
    PC -.->|"逃生门 --no-verify"| C
```

逃生门 `--no-verify` 是**故意留的**。理由:没有逃生门的闸会被绕过(改代码把闸关掉),而绕过是不可见的;有逃生门的闸被绕过时,至少绕的人知道自己在绕。**可见的例外优于不可见的规避。**

---

## 11.4 本地闸与远端闸的分工

### 11.4.1 两条 hook 的分工

| | **pre-commit**(`.githooks/pre-commit:7`) | **pre-push**(`.githooks/pre-push:14`) |
| --- | --- | --- |
| 触发 | 每次 commit | 每次 push |
| 范围 | **暂存路径**条件化:改了 `src/` 才跑 mypy,改了 `docs/` 才跑 mkdocs --strict | **累积型**:整分支 vs `origin/main` |
| 内容 | ruff / mypy / mkdocs --strict | docsgov(含 changelog 闸、commit preamble 闸) |
| 明文约定 | **只 fail-loud,绝不自动改文件** | **不跑 pytest** |
| 逃生门 | `--no-verify` | `--no-verify` |

### 11.4.2 两条设计判断,都值得在面试里复述

**判断一:hook 绝不自动改文件。**

自动格式化很诱人(省一次往返),但它有两个代价:① 你 commit 的内容与你看到的内容不同——**审阅的对象被工具改过**;② 与编辑器插件、与并行会话打架时产生难以复现的状态。所以本仓明文写死:**只报错,不修改**。

> 取舍陈述:**用"多一次手动 `ruff format`"换"commit 的内容 = 我看到的内容"。**

**判断二:changelog 闸不能放 pre-commit。**

这是全章最能体现"闸的位置是设计决策"的一条。changelog 闸检查"能力面改动是否配了 changelog 条目"。放在 pre-commit 会**误报**:一个功能常常分三个 commit 完成,changelog 在最后一个 commit 才补——前两个 commit 每次都红。

误报的代价不是烦,是**训练出 `--no-verify` 的肌肉记忆**。一旦养成,这道闸对所有情形都失效了。

所以它住在 pre-push,而且必须是**累积型**——比较的是整个分支 vs `origin/main`,而不是单个 commit。

> **命题:闸的位置由"误报成本"决定,不是由"越早越好"决定。**
>
> 更一般的形式:**一道会误报的闸,其长期效果是负的。** 它消耗的不是时间,是人对闸的服从度。

**判断三:pre-push 不跑 pytest。** 理由写在 hook 里:历次真正的卡点是**文档闸**不是测试。测试在 CI 上跑得起(自托管 runner 是自己的机器),而文档闸失败会让 PR 在最后一步被打回,反馈链最长。**本地闸应该拦"反馈最慢的那道",不是"最重要的那道"。**

---

## 11.5 一个真实的 CI 逃逸事故

这个故事在面试里极好用,因为它同时展示了工具语义的细节掌握、事故的完整闭环、以及**对补丁自身盲区的诚实**。

### 11.5.1 发生了什么

1. 为省 Actions 分钟,开发时在**中间提交**的消息里加了 `[skip ci]`——意图是"这个中间态不用跑 CI"。
2. PR 合并用 `gh pr merge --squash`。**GitHub 的默认行为是:squash 合并提交的 body 由被 squash 的每条提交消息拼接而成。**
3. 于是 `[skip ci]` 原样落进了 **main 上的合并提交消息**。
4. main 的 push 事件读到 `[skip ci]`,**静默跳过**本该运行的 CI。没有报错、没有红叉,只是那一栏是空的。
5. **至少 7 次合并中招**,只能事后在本地把全套闸门补跑一遍。

```mermaid
sequenceDiagram
    participant D as 开发者
    participant B as feature 分支
    participant G as GitHub squash
    participant M as main
    participant CI as CI 触发器
    D->>B: commit 1 "wip [skip ci]"
    D->>B: commit 2 "wip [skip ci]"
    D->>B: commit 3 "feat: 完成"
    Note over B,CI: PR 上的 CI 正常跑绿
    D->>G: gh pr merge --squash
    G->>M: 合并提交 body = 拼接三条消息<br/>含 [skip ci]
    M->>CI: push 事件
    CI-->>M: 读到 skip 指令 · 静默不跑
    Note over M: main 上这次推送没有任何 CI 记录<br/>不是红 · 是空
```

### 11.5.2 三层教训

| 层 | 教训 |
| --- | --- |
| **工具语义** | 「默认值会把上下文从一个作用域搬到另一个作用域」。`[skip ci]` 在分支上是无害的局部优化,搬到 main 就是关闭防线。**任何"消息被拼接/继承"的机制都要问一句:它会被谁读?** |
| **故障形态** | 这是一次**静默**故障——没有红叉,只有"本该有而没有"。**监控"缺席"比监控"错误"难得多**,这也是为什么它藏了 7 次 |
| **修法** | docsgov 加一道 `preamble` 闸,扫 `origin/main..HEAD` 的**每一条**提交消息,发现 skip 指令就拒 |

### 11.5.3 诚实标注盲区(这段是加分项)

新闸有一个**已知盲区**,而且它被写在闸自己的文档里:

> 若最后一次 push 的 HEAD 提交本身带 skip 指令,那么**这次 PR 的 CI 就不会跑**,这道闸也随之被压掉。

这不是修补不完全,是压制机制的**自指盲区**:一道靠 CI 运行的闸,无法检测"CI 没有运行"这件事。要覆盖它需要一个**不依赖 CI 的观察者**(比如 main 上的定时 job 检查"每个合并提交是否都有对应的 check run"),那是另一个层级的东西。

> **命题:每一道闸都要写清它自己的盲区,否则它会被当成比实际更强的保证。**

这句话可以直接迁到系统设计轮:**任何防御措施的文档,必须包含它不覆盖的情形。** 一个被高估的防线比没有防线更危险,因为它会让人停止别的防御。

---

## 11.6 测试策略的工程学

### 11.6.1 测试金字塔的现代修正

经典金字塔(大量 unit / 少量 integration / 极少 e2e)在微服务与多模块单体上都需要修正,插进第四层:

| 层 | 它证明什么 | 稳定性 | 定位精度 | 推荐占比 |
| --- | --- | --- | --- | --- |
| unit | 一个函数的逻辑对 | 极高 | 行级 | 60–70% |
| **contract** | **模块边界的约定没被破坏** | 高 | 边界级 | 15–25% |
| integration | 几个模块拼起来能跑 | 中 | 子系统级 | 10–15% |
| e2e | 全链路今天是通的 | 低(flaky 之源) | 几乎为零 | < 5% |

**为什么契约测试比端到端更值:** e2e 挂了只告诉你"某处坏了",契约测试挂了直接告诉你"是这条边界被破坏了"。而**修复成本与定位精度成反比**。

### 11.6.2 本仓的测试形态

| 维度 | 数字 / 形态 | 锚点 |
| --- | --- | --- |
| 规模 | 477 测试文件 / 3,504 测试函数 / 60,220 行 | `tests/README.md:1` |
| 布局 | 按 src 模块**镜像**成 28 个子目录;另有机器可读的 old→new 路径查找表 | `tests/LAYOUT.tsv:1` |
| 网络 | 整套默认 **hermetic 零网络**;唯一批准的例外是 `baseline_data` marker,且无 key 时 **skip 而非 fail** | `tests/conftest.py:93` |
| 隔离 | **autouse fixture** 把每个测试的 `QUANT_LEDGER` 指向 tmp——否则套件会读开发者真实的 `~/.quant/ledger` | `tests/conftest.py:119` |
| marker | `--strict-markers` 强制白名单,拼错的 marker 直接报错 | `pyproject.toml:193` |

**布局镜像 src 这一条值得单独说**:它把"这段代码的测试在哪"从一个需要搜索的问题变成一个**可计算**的问题。对人是省事,对 AI agent 是**可导航性**——这是现代代码库设计里一个新增的约束维度。

### 11.6.3 架构契约测试:把模块图钉死

`.importlinter` 的 6 条契约自称是模块图的"**机器孪生**"(`.importlinter:1`):

| 契约类型 | 内容 | 锚点 |
| --- | --- | --- |
| layers | `quant.web > quant.reports > quant.experiment > quant.alpha > quant.data` | `.importlinter:29` |
| forbidden | `quant.data ↛ quant.experiment`(共享类型下沉到 `quant.core.audit`) | `.importlinter:42` |
| forbidden | `quant.alpha ↛ quant.web` | `.importlinter:50` |
| protected | `quant.experiment._battery_seal` **只许** `quant.experiment.battery` 导入 | `.importlinter:63` |
| independence | `quant.alpha` 与 `quant.broker` 双向不许耦合(signal vs execution) | `.importlinter:75` |
| acyclic_siblings | 顶层子包成 DAG;4 条已知反馈边写成 ignore,并注明"**没票不许加新 ignore**" | `.importlinter:86` |

契约测试本身做三件事(`tests/architecture/test_import_linter_contract.py:36`):

1. 跑 `lint-imports`;
2. 用 **AST** 检查 battery seal 的**符号级可达性**——`lint-imports` 只看模块级导入,AST 才能抓住"通过别的模块间接拿到密封符号";
3. 维护 `KNOWN_CYCLE_IGNORES` / `RETIRED_CYCLE_IGNORES` **双清单**。

第 3 点是最值得讲的设计:**双清单意味着"已退役的 ignore 不许回来"**。单清单只能保证"不许新增",退役过的项被重新加回来时是看不出来的。双清单把**历史**变成了约束的一部分。

> 同一形状在本仓出现了三次:`.importlinter` 的 acyclic ignore(只许缩不许涨)、`test_layer_discipline` 的 legacy 白名单(`tests/data/test_layer_discipline.py:29`)、DSR 闸的 never-loosen guard(`src/quant/experiment/gates.py:135`)。
>
> **命题:任何"允许的例外清单"都必须是单调收缩的,否则它会变成新违规的入口。**

### 11.6.4 public API 契约与 layer discipline

**public API 契约**(`tests/architecture/test_public_api_contract.py:38`):遍历所有包,校验 `__all__` 里每个名字**可解析且不重复**。这个测试的缺陷来源被写在 docstring 里——`quant.portfolio` 的 `__all__` 曾列了一个没被 import 的名字。**把"这个测试因为什么真实缺陷而存在"写进 docstring,是让后人不敢删它的最有效手段。**

**layer discipline**(`tests/data/test_layer_discipline.py:26`):AST 扫描,禁止 data 层以外出现 `CN_DATASET` / `~/dataset` / `data_lake` / `raw/eodhd` 这类字符串常量,或对 `quant.data.sources` 的导入。docstring 与注释不算。它的自我定位写得很清楚:**这是正确性闸,不是风格闸**——因为它防的是"某个脚本绕过数据层直接读原始文件",而那正是一类真实 bug 的温床(见 11.7.2)。

### 11.6.5 live 闸门测试矩阵:各自绿的闸合起来仍会挂

本仓对 live 交易的每一道闸都有单测,**外加一个 COMPOSED 集成回路**(`tests/README.md:41`)。理由写在 README 里,来自 v0.5 的教训:

> **各自绿的闸,合在一起仍会挂。**

失败的形状是**闸之间的交互**:A 闸把状态改成 B 闸不认识的形态;两道闸对同一事件的顺序假设不一致;A 闸 halt 之后 B 闸的清理没跑。这些都不在任何单闸的测试范围内。

推广成一句面试可用的话:**单元测试证明零件对,集成测试证明装配对,而"多个安全机制并存"是一种需要单独测试的装配。**

### 11.6.6 property 测试优于 golden 文件

本仓的关键数据不变量用 **property 测试**而非 golden 文件钉住(`tests/integration/test_data_misuse_invariants.py:1`):

| property | 内容 |
| --- | --- |
| **截断不变性** | 砍掉尾部 N 天,历史部分的输出必须逐值不变。违反 = 前视 |
| **价格缩放不变性** | 价格整体乘常数,收益类因子的输出不变 |
| **存储归一化** | 乱序 + 重复的 vendor 行,必须归一成同一份 bars |

**golden 文件的问题:** 它把"输出等于上次的输出"当成正确性,于是**错误一旦被写进 golden 就永久固化**;而且每次合法改动都要重新生成,重新生成的动作会顺手把真实回归也接受掉。property 断言的是**性质**,不是快照——性质不会因为实现改了而失效。

---

## 11.7 排障方法论

### 11.7.1 顺序:止血 → 定因 → 复盘

**先止血。** 回滚、切流、降级、限流——恢复服务的动作不需要理解根因。把这两件事混在一起是新手最常见的错误:一边线上流血一边看日志找原因。

**再定因,用二分法。** 四条二分轴,按信息量排序:

| 轴 | 问题 | 得到的信息 |
| --- | --- | --- |
| **时间** | 什么时候开始的?那个时刻发生了什么? | 通常直接指向变更;最强的一条轴 |
| **版本 / 变更** | 回滚到上一版还有吗? | "改回去能复原"是最强的因果证据 |
| **流量 / 数据** | 所有请求都有,还是某一类? | 均匀 vs 选择性(见 11.7.3) |
| **配置** | 换一套配置还有吗? | 区分代码问题与环境问题 |

### 11.7.2 区分相关与因果:两个真实误诊

**误诊一:「Clarabel 数值脆弱」。**

现象:凸优化求解器在某些输入上报数值问题。第一反应是"这个求解器不稳"。

真相:**真因是调用方的缩放**——传进去的问题本身条件数极差,**求解器报的是实情**。

教训:**报错的组件不等于有病的组件。** 求解器是整条链上唯一有能力检测并报告这个问题的部件,所以它成了唯一发声的那个。把它换掉,只会得到一个不报错但结果错的系统。

> 面试里的通用形态:**当你想"换掉这个组件"时,先问"它是发现者还是肇事者"。**

**误诊二:EDGAR 行选取 bug —— 一个 bug 能藏多久,取决于它有多不均匀。**

现象:基本面管线里,`NetIncome` 的数值一直是**对**的,`Revenues` 一直是**错**的。

根因:行选取逻辑对不同科目的多行记录选错了行。因为 `NetIncome` 的多行形态恰好让错误的选法也能选中正确的行,错误只在 `Revenues` 上显形。

**这才是关键:一个均匀的错误(所有字段都错)会被立刻发现——因为下游全线崩。一个选择性的错误只毒害一部分输出,而那一部分刚好没人核对。**

同族的 CN 版本更糟:一个 inline 的 `_fundamental_panel` 被**重复实现**并复制进四个脚本,毒害了这四个脚本产出的**判决**。这次事故直接催生了 `test_layer_discipline` 这道 CI 闸(11.6.4)。

> **命题:bug 的存活时间与它的不均匀度成正比。** 排障时的推论:**先找那些"部分正确"的地方**,全错的地方早就有人报了。

这张图回答:拿到一个线上异常,按什么顺序缩小范围。

```mermaid
flowchart TD
    A["异常报告"] --> S["第一步 · 止血<br/>回滚 / 切流 / 降级"]
    S --> T1{"什么时候开始的"}
    T1 -->|"与某次发布对齐"| R1["回滚验证<br/>复原即因果成立"]
    T1 -->|"无对应变更"| T2{"是所有请求还是某一类"}
    T2 -->|"全部"| R2["共享资源 / 依赖<br/>用 USE 找饱和点"]
    T2 -->|"某一类"| T3{"这一类有什么独特属性"}
    T3 --> R3["选择性错误<br/>优先怀疑数据形态分支"]
    R1 --> P["复盘 · 检测时间是多久"]
    R2 --> P
    R3 --> P
    P --> Q{"报错的组件<br/>是发现者还是肇事者"}
    Q -->|"发现者"| U["向上游找调用方"]
    Q -->|"肇事者"| F["就地修复 + 加不变量断言"]
```

---

## 11.8 配置与部署的安全默认

### 11.8.1 警告不是控制

真实缺陷:调度入口接受 `symbols=` 与 `book=` 两种参数。当只给 `symbols=` 而没给 `book=` 时,代码走的是一条"非生产 demo"路径——**发一条 warning,然后照样下单**。

后果:一次误配可以把**生产调度**路由到一个 SMA 演示策略上,而唯一的信号是日志里的一行 warning。

修法:改成抛 `ValueError`。

> **命题:警告不是控制。** 需要控制时就该抛异常。
>
> 判据:如果继续执行会造成不可逆后果(下单、写库、发钱),那么"警告后继续"是错误的设计。warning 的正确用途是**可逆的、可容忍的**偏差。

同一条原则在本仓的其他落点,可以成组说出来:

| 场景 | fail-closed 的做法 | 锚点 |
| --- | --- | --- |
| live broker 缺 key 或 endpoint 与 mode 矛盾 | 抛 `LiveBrokerConfigError`,**绝不静默连真实 venue** | `src/quant/execution/broker_factory.py:51` |
| 没有 live adapter 的 market(cn.stock / onchain.eth)跑 live | 直接抛错,**不悄悄退回 paper** | `src/quant/execution/broker_factory.py:104` |
| 非 fornax 主机读 raw 数据 | 抛 `RawUnavailableError`,**绝无 vendor 静默回退**;"raw 在但没这只票"返回空帧(两种情况显式区分) | `src/quant/data/sources/raw_src.py:39` |
| 构造任何真实 broker **之前** | `require_live_armed`:要求显式 arm 旗标 + 该 venue 有一次**已记录的 sandbox 冒烟** | `src/quant/execution/live_arming.py:107` |

最后一条(**live-arming**)值得展开:它是 `venue_mode=live` 之外的**独立**前置条件。两层设计的理由是——`venue_mode` 是一个**意图**声明(我想连实盘),`live_armed` 是一个**准备就绪**声明(这个 venue 我验过了)。把意图和就绪合成一个开关,意味着"打算试试"和"确认可以"用同一个动作表达。

**"两种情况显式区分"这个细节也是高分点:** `RawUnavailableError`(环境不对)与空帧(环境对但没这只票)是两个完全不同的事实。把它们合并成"返回空"会让上游把配置错误当成数据缺失,静默地跑出一个空回测。

### 11.8.2 committed 快照会漂移并污染

本仓曾把日线基线数据**提交进 git**(`market_data/`),用于离线测试。两次事故暴露了问题:MO 与 RTX 的 **spinoff** 使得同一个历史价格序列在不同时间点抓取会得到不同的值——**提交的快照与今天的真相不一致,而它看起来是权威的**。

2026-07-11 退役该方案,改成:**gitignored 的本地缓存(`.baseline_cache/`)+ config 里的篮子清单**。清单是稳定的(哪些票),数据是可重建的(每次按需拉)。

> **命题:进版本控制的应该是"如何得到数据"的规格,不是数据本身**——除非该数据可证明是不变的。价格历史因为公司行为(拆股、spinoff、复权因子修订)**不是不变的**。

同族的三个真实数据事故,面试里可以当作"数据质量意识"的证据成组给出:

| 事故 | 形态 | 教训 |
| --- | --- | --- |
| **WMT 拆股假崩盘** | vendor 的 `close` 是 as-traded 原始打印,2024-02-26 的 3:1 拆股日出现 **−66% 假崩盘** | 收益型研究必须用 `adjusted_close`;两处测试钉住(`tests/data/test_raw.py:6`) |
| **NVDA 复权分歧误诊** | 表面像 vendor 复权错了;用两次真实拆股做 ±3 天窗口检查后判定 **vendor 无罪**,差异是同量级小噪音 | **多数决不是真相**;要用已知事件做对照检验 |
| **TIE 7213× 假 tick** | 未复权拆股污染 tick,制造出一个**假的 +0.67 Sharpe** | 催生 `clean_panel` 的 spike-and-reversal 清洗器(`src/quant/data/artifacts.py:1`) |

第三条最该讲:**脏数据不会让你的策略变差,它会让你的策略变好。** 因为回测优化过程会主动去找那些"异常好"的点,而那些点正是坏数据所在。这是数据质量在量化里比在普通后端重要一个量级的根本原因。

---

## 11.9 并行开发是一个分布式系统问题

本仓用 **supervisor–worker** 拓扑跑多 agent / 多 worktree 并行开发。踩过的六类事故,**逐条能对上经典分布式系统问题**——这个映射在面试里非常新鲜,因为它把一个"工具使用"的话题提升成一个"系统性质"的话题。

| # | 事故 | 分布式系统对应 | 解法 |
| --- | --- | --- | --- |
| ① | 有 worker 误在**主 checkout** 工作,`git add -A` 把用户未提交的 WIP 卷进提交 | **共享可变状态**——多个写者共享一个工作目录 | 一票一 worktree;orchestrator **禁止**写主检出(hook 强制) |
| ② | 子 worktree 的 `.venv` 没 sync,**报绿其实是另一个环境跑的测试** | **幻读 / 隔离级别不足**——读到了不属于本事务的快照 | 进入 worktree 先 `uv sync`;把环境标识打进测试输出 |
| ③ | 裸 `git stash` 会**弹出别的会话的条目** | **全局栈上的竞争**——stash 是仓库级共享的 LIFO,不是会话级 | 禁用裸 stash;要暂存就开分支或用带名字的 stash |
| ④ | 两个会话在**同一票**上重复实现(#331 与 #332) | **缺乏租约(lease)**——没有互斥的认领 | 动手前 `bd ready` + `bd update --claim`;合并前 grep main + `gh pr list` |
| ⑤ | 默认 actor 认领导致 **57 张票挂 in_progress**,ready 队列从 ~60 塌到 **23** | **缺省值污染**——一个默认参数在整个集群上同时生效 | 认领必须显式署名;默认值改为"拒绝认领" |
| ⑥ | 最常见失败模式:**"等通知"**——声称挂了 watcher 然后停住,而 watcher 根本不存在 | **虚假的异步 / 活性(liveness)失败** | 协议写死**前台阻塞**:要么真的阻塞等待,要么轮询;不许声明一个不存在的回调 |

### 11.9.1 第 ⑥ 条值得单独讲

"等通知"是 liveness 失败的教科书形态:系统没有崩溃、没有报错,它只是**永远不会再前进**。而它之所以最常见,是因为**声明一个回调的成本远低于实现一个回调**——在任何分层系统里,"我会通知你"都是最便宜的谎言。

工程上的通用解法只有两个,而且必须二选一写死:

1. **阻塞等待**:调用方真的停在那里,直到结果返回或超时;
2. **轮询 + 超时**:主动检查状态,超时后走失败路径。

**没有第三种。** "我挂了个 watcher"如果没有对应的超时和失败路径,就等价于第一种的坏版本。

### 11.9.2 一条工程价值观:宁可关闭 PR 也不合破闸代码

PR #187 是一个探针脚本,写得没问题,但它**直接读 raw 数据**——合入会让 layer-discipline 闸(11.6.4)对**所有后续 PR** 报红。

选择:**关闭这个 PR**,而不是把它合进去再"顺手"把闸的白名单放宽一行。

> **"诚实 > 清空计数"。**

这句话在面试里的价值在于它是一个**可验证的取舍陈述**:放宽白名单的收益是立刻可见的(PR 数 +1),成本是不可见的(闸的强度 −1,而且是永久的)。**选择不可见的成本而放弃可见的收益,是资深度的直接证据。**

---

## 11.10 on-call 与事后复盘

### 11.10.1 blameless postmortem 的结构

| 段 | 内容 | 常见缺陷 |
| --- | --- | --- |
| ① 影响 | 谁受影响、多久、量化(多少请求 / 多少钱 / 多少数据) | 只写"服务不可用" |
| ② 时间线 | **UTC 绝对时间**,含检测、升级、缓解、恢复各点 | 只写修复过程,不写检测过程 |
| ③ 根因 | 技术根因 + **为什么没被更早发现** | 停在技术根因 |
| ④ 起作用的 / 没起作用的 | 哪些防线拦住了、哪些漏了 | 只写没起作用的 |
| ⑤ 行动项 | 每条有 **owner** + **验收条件** + 截止 | "以后要注意" |

**blameless 的实际含义常被误解:** 它不是"不追责",而是**把追责的对象从人换成系统**。问句从"谁改的"换成"为什么这个改动能通过所有防线"。这个换法有一个实用理由——**追人会让下一次事故被隐瞒**,而隐瞒的事故没有复盘。

### 11.10.2 检测时间比修复时间重要

三个时间必须分开测:

| 指标 | 定义 | 为什么重要 |
| --- | --- | --- |
| **TTD**(time to detect) | 事故开始 → 有人/有告警知道 | **这是你的可观测性成绩单** |
| **TTM**(time to mitigate) | 知道 → 影响停止 | 这是你的应急预案成绩单 |
| **TTR**(time to resolve) | 知道 → 根因修复 | 这是工程债的成绩单 |

**TTD 是三者里最该被优化的,也是最常被忽略的。** 理由:修复时间的下限受限于问题复杂度,而检测时间的下限只受限于你有没有埋对指标。一个 TTD = 3 天的事故,修复再快也没意义。

11.5 的 `[skip ci]` 事故就是一个极端例子:**TTD ≈ 7 次合并**,TTM ≈ 加一道闸的时间。把它讲成"我加了一道闸"是低分答案,讲成"**这次事故的检测时间是 7 次合并,这才是真正要修的东西**"是高分答案。

这张图回答:一次事故的生命周期里,哪一段该由哪种投资来缩短。

```mermaid
stateDiagram-v2
    [*] --> Latent
    Latent: 缺陷已存在 · 尚未触发
    Latent --> Active: 触发条件出现
    Active: 影响正在发生 · 无人知晓
    Active --> Detected: 告警 / 用户报告 / 不变量检查
    Detected --> Mitigated: 止血 · 回滚 / 切流 / 降级
    Mitigated --> Resolved: 根因修复
    Resolved --> Hardened: 复盘 · 加不变量 + 加闸 + 写盲区
    Hardened --> [*]
    note right of Active
        TTD 由可观测性投资决定
        业务不变量监控缩短的正是这一段
    end note
    note right of Detected
        TTM 由预案与回滚能力决定
        与理解根因无关
    end note
```

---

## 考点密度表

| 考点 | 大厂 SDE | Quant Dev | 你要能说到的深度 |
| --- | :---: | :---: | --- |
| RED / USE 与该套在谁身上 | ●●● | ●● | 需求侧 vs 供给侧;Saturation 是领先指标 |
| p99/p999 与直方图可聚合性 | ●●● | ●●● | 扇出 10 次踩中 p99 的概率;为什么存桶不存分位数 |
| 业务不变量监控(第四支柱) | ●● | ●●● | boot-reconcile 三类漂移;"不确定 = 停" |
| SLI/SLO/错误预算 | ●●● | ●● | 43.2 分钟;SLO 定太高会退化成装饰 |
| 交易系统的非常规 SLO | — | ●●● | gap 率 / 拒单率分桶 / 盘前对账 100% |
| CI 分层与硬闸 vs 提醒 | ●●● | ●●● | 为什么 `lint-imports` 排在 pytest 前;绕闸文化 |
| CI 成本意识 | ●● | ●● | 每 job 最低计费 1 分钟;flaky 的信任成本 |
| 本地闸 vs 远端闸的分工 | ●● | ●● | "闸的位置由误报成本决定";累积型 vs 单 commit |
| `[skip ci]` 逃逸 + 自指盲区 | ●● | ●● | 完整时间线 + "每道闸要写清自己的盲区" |
| 契约测试 > e2e | ●●● | ●●● | 定位精度与修复成本成反比 |
| 架构契约与单调收缩的例外清单 | ●● | ●● | 双清单;"已退役的 ignore 不许回来" |
| property 测试 vs golden 文件 | ●● | ●●● | 截断不变性 / 缩放不变性;golden 会固化错误 |
| 排障:发现者 vs 肇事者 | ●●● | ●●● | Clarabel 误诊;"改回去能复原"是最强证据 |
| bug 的不均匀度决定存活时间 | ●● | ●●● | EDGAR 的 `NetIncome` 对而 `Revenues` 错 |
| fail-closed 安全默认 | ●●● | ●●● | 警告不是控制;live-arming 为什么是独立开关 |
| 数据快照不该进版本控制 | ● | ●●● | spinoff 漂移;**脏数据让策略变好**不是变差 |
| 并行开发 → 分布式问题映射 | ●● | ●● | 六类事故的对应;"虚假的异步" |
| TTD / TTM / TTR | ●●● | ●● | TTD 是可观测性成绩单,最该优化 |

## 本仓锚点

| 概念 | 代码位置 |
| --- | --- |
| CI 主 job 七道闸(全部 gated on 变更检测) | `.github/workflows/ci.yml:97` |
| 自托管 runner + "Actions 分钟是真钱" | `.github/workflows/ci.yml:53` |
| advisory job 退出码恒 0 + 合并 job 省计费 | `.github/workflows/ci.yml:135` |
| pre-commit:条件化 + 只 fail-loud 不改文件 | `.githooks/pre-commit:7` |
| pre-push:累积型 docsgov,不跑 pytest | `.githooks/pre-push:14` |
| 架构契约测试(AST 守 seal + 双清单) | `tests/architecture/test_import_linter_contract.py:36` |
| public API 契约(`__all__` 可解析不重复) | `tests/architecture/test_public_api_contract.py:38` |
| layer discipline(AST 扫描,正确性闸) | `tests/data/test_layer_discipline.py:26`、`tests/data/test_layer_discipline.py:29` |
| 测试布局 / live 闸门 COMPOSED 矩阵 | `tests/README.md:1`、`tests/README.md:41` |
| hermetic 零网络 + `baseline_data` 唯一例外 | `tests/conftest.py:93` |
| autouse ledger 隔离 fixture | `tests/conftest.py:119` |
| property 测试(截断 / 缩放 / 归一化不变性) | `tests/integration/test_data_misuse_invariants.py:1` |
| `.importlinter` 6 条契约 | `.importlinter:1`、`.importlinter:29`、`.importlinter:63`、`.importlinter:86` |
| boot-reconcile 三类漂移 + halt | `src/quant/execution/boot_reconcile.py:50`、`src/quant/execution/boot_reconcile.py:144` |
| 单调状态机 + `filled_qty` 只增 | `src/quant/execution/trade_db.py:117`、`src/quant/execution/trade_db.py:234` |
| 幂等 `client_id` / 两把不同的幂等钥匙 | `src/quant/execution/trade_db.py:277`、`src/quant/execution/trade_db.py:123` |
| in-flight 屏障(SUBMITTED 时禁 cancel/modify) | `src/quant/broker/order_state.py:54` |
| fail-closed live 配置门 | `src/quant/execution/broker_factory.py:51`、`src/quant/execution/broker_factory.py:104` |
| live-arming(独立于 venue_mode 的前置) | `src/quant/execution/live_arming.py:107` |
| fail-closed 数据源(两种"没有"显式区分) | `src/quant/data/sources/raw_src.py:39` |
| RiskManager pre-trade 逐单闸 + kill-switch | `src/quant/execution/risk.py:53`、`src/quant/execution/risk.py:34` |
| spike-and-reversal 清洗器 | `src/quant/data/artifacts.py:1` |
| WMT 拆股教训的测试钉子 | `tests/data/test_raw.py:6` |

## 一句话面试答法

| 问题 | 30 秒答法 |
| --- | --- |
| "怎么给一个新服务做可观测性?" | "RED 套服务、USE 套资源,延迟存直方图桶不存 p99——存好的分位数没法再聚合。然后加第四样:业务不变量。在交易系统里是仓位对账、订单状态单调、client_id 幂等。基础设施故障是响亮的,业务不变量违反是安静的,后者才是贵的那类。" |
| "SLO 怎么定?" | "定在用户开始抱怨的位置,不是我们能做到的最好。99.9% 给你 43 分钟预算;定 99.999% 只有 26 秒,任何一次部署都烧完,结果是没人遵守,SLO 退化成装饰。目标值应该由违反的代价决定。" |
| "你们 CI 怎么设计的?" | "七道硬闸按'发现成本 × 修复成本'排序,架构契约排在测试前面因为它拦的错误改起来最贵。另有一个 advisory job 退出码恒 0,只发 PR 评论。分硬闸和提醒的判据是——违反它是不是必然错;有合法例外的规则做成硬闸,产出的是绕闸文化。" |
| "本地要不要跑测试?" | "本地闸拦的应该是反馈最慢的那道,不是最重要的那道。我们 pre-push 跑文档闸不跑 pytest,因为测试在自托管 runner 上很快,而文档闸挂了会在最后一步打回。另外 changelog 闸不能放 pre-commit——功能分三个 commit 完成时前两个必然误报,误报的真实代价是训练出 `--no-verify` 的肌肉记忆。" |
| "讲一次线上事故。" | "`[skip ci]` 被加在中间提交上省 CI 分钟,squash 合并时 GitHub 默认把每条提交消息拼进 body,skip 指令原样落进 main 的合并提交,静默压掉了 main 该跑的 CI,至少 7 次。修法是加一道扫 `origin/main..HEAD` 每条提交消息的闸。**但我把它的盲区也写下来了**:如果 HEAD 提交自己带 skip,这道闸也被压——那是压制机制的自指盲区。每道闸都要写清自己不覆盖什么。" |
| "怎么排查一个没头绪的线上问题?" | "先止血再定因,回滚是止血不是定因。定因用四条二分轴:时间、变更、流量、配置,'改回去能复原吗'是最强的因果证据。还有一条经验:报错的组件不一定是有病的组件——我把一个求解器判成'数值脆弱',真因是调用方缩放,求解器是唯一有能力发现问题的部件。" |
| "为什么这个 bug 藏了这么久?" | "因为它不均匀。均匀的错误全线崩,立刻有人报;选择性的错误只毒害一部分输出。我们有个基本面管线,`NetIncome` 一直对而 `Revenues` 一直错,是行选取逻辑对不同科目的多行形态表现不同。所以排障时我先找'部分正确'的地方。" |
| "警告和异常怎么选?" | "如果继续执行会造成不可逆后果——下单、写库、发钱——那就必须抛异常。我们有个真实缺陷:少给一个参数会走 demo 路径,发个 warning 然后照样下单,误配能把生产调度路由到演示策略。警告不是控制。" |
| "多人/多 agent 并行怎么不互相踩?" | "把它当分布式系统看。我们踩过六类:共享工作目录=共享可变状态;venv 没同步=幻读;裸 stash=全局栈竞争;重复实现=缺租约;默认 actor 认领=缺省值污染,一次挂了 57 张票;最常见的是'等通知'——声明了一个不存在的回调,这是 liveness 失败。解法是一票一 worktree、显式认领、协议写死前台阻塞。" |

---

**接下来:** 这一章讲的是"过程可信",[第 10 章 · 统计闸门与反自欺](10-statistics-honesty.md) 讲的是"数字可信",两章共享同一条命题——**规则必须变成机器执行的闸,否则它只是愿望**。把这些工程判断讲成能拿定级分的故事,是 [第 12 章 · 行为面与项目叙事](12-behavioral-narrative.md);岗位对这些能力的原始要求回 [第 1 章 · 岗位地图](01-role-map.md);研究侧基础设施的实现细节见 [第 9 章 · 研究基础设施](09-research-infra.md)。
