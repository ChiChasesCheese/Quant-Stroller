# 8 · 市场微结构与交易系统

> 一句话定位:换的是领域素养轮的分——证明你懂钱怎么动,不只是会写服务。

!!! abstract "本章 20%(读完这个盒子拿到 80%)"
    - 限价单簿的唯一规则是 **price-time priority**;订单类型的本质是「你拿什么换什么」——市价单拿价格换确定性,限价单拿确定性换价格,IOC 拿成交量换信息泄露。
    - 交易成本 = 佣金 + 价差 + 冲击 + 机会成本;后两项才是大头。**冲击按参与率的平方根增长**,所以拆单有效但不免费(拖长了就吃机会成本)。
    - 本仓 **`cost_profile`** = 每市场三档**实测**单边成本(us 1/3/10、cn 10/20/45 bps),是硬约束、不因资金小放宽;成本必须是一个**可替换的缝**,不是散落各处的魔数 —— `CostModel` Protocol,`src/quant/backtest/costs.py:38`。
    - 订单生命周期是**单调状态机**:status 只前进、`filled_qty` 只增、终态冻结(`src/quant/execution/trade_db.py:117`)。存在理由只有一条:**venue 消息会乱序会重复,迟到的 OPEN 绝不能把已 FILLED 的单退回未成交**。
    - **两把不同的幂等钥匙**:`record()` 幂等于 venue 的 order id,`record_submit()` 幂等于我们自己签发的 `client_id`(`src/quant/execution/trade_db.py:123`)。崩溃重放靠后者跳过已发出的单。
    - **重启即对账**在交易系统里不是「最佳实践」,是保命线:发第一单**之前**拉 venue 真实持仓+挂单与本地 diff,有漂移就 halt(`src/quant/execution/boot_reconcile.py:144`)。不对账就重启 = 仓位翻倍或与手工干预对打。
    - 风控是**两个正交层**:`RiskManager` 管单个订单(pre-trade 逐单闸),`ProtectionManager` 管账本(entry-exit lock)。**一个管订单一个管账本,各接线一次**,不是同一控制的两份实现。
    - **一个守卫接上了不等于它在守**:equity_curve 持久化之前,`MaxDrawdownStop` 的 lookback 永远看不到跨日回撤(`src/quant/execution/trade_db.py:19`)。验收标准是「造一个该触发的场景看它触发」。
    - 危险操作要**两把独立的钥匙**且默认值站在安全侧:`venue_mode=live` 之外还要 `live_armed` **且**该 venue 有一次已记录的 sandbox 冒烟(`src/quant/execution/live_arming.py:107`)。
    - 交易系统里最贵的 bug 不在撮合,在**参考数据**:一次没复权的 3:1 拆股就是 −66% 假崩盘。

---

## 8.1 市场是什么:从报价到成交

面试官问「一笔股票买单从你按下按钮到成交经过了什么」,他要的是**场所 → 簿 → 撮合规则**三段。

| 场所 | 撮合方式 | 你付的是什么 | 典型出现场景 |
| --- | --- | --- | --- |
| 交易所(NASDAQ/NYSE/上交所) | 中央限价单簿,价格-时间优先 | 显式价差 + 交易所费 | 绝大多数散户与机构流 |
| 做市商内部化(wholesaler) | 单一对手方按 NBBO 或更优价成交 | 看不见的逆向选择成本 | 美股零售订单流(PFOF) |
| 暗池 / ATS | 不公开挂单,常按 mid 成交 | 成交不确定性 + 信息泄露给池方 | 大宗,想省半个价差 |
| ECN | 电子撮合,maker-taker 返佣 | taker fee,或赚 maker rebate | 做市与高频 |
| RFQ(债券/期权/大宗) | 询价后双边成交 | 信息泄露 + 对手方选择 | 流动性差的品种 |

**CLOB 的唯一硬规则是 price-time priority**:先按价格排,同价按到达时间排。这一条推出所有你需要知道的推论——

- 改价 = 失去队列位置(所以「往前挪一分钱」是有代价的);减量通常保留位置,增量不保留。
- 队列位置是一种资产:排在同价档最前面的单,被逆向选择的概率更低。
- `post-only` 之所以存在,就是为了保证你**只当 maker**——一旦会立即吃单就撤掉,而不是变成 taker。

### 订单类型:每一种都在买卖同一组东西

面试里别背定义,背**取舍**。所有订单类型都在四个维度上定价:成交确定性 / 价格确定性 / 信息泄露 / 队列位置。

| 类型 | 你买到的 | 你卖掉的 | 什么时候用错 |
| --- | --- | --- | --- |
| market | 成交确定性 | 价格确定性 | 薄簿里下市价 = 自己打穿几档 |
| limit | 价格上限 | 成交确定性 | 趋势跑掉了你还挂在原地 = 机会成本 |
| stop(触发后市价) | 止损纪律 | 滑点无上限 | 跳空开盘时按跳空后价成交 |
| stop-limit | 滑点上限 | **可能完全不成交** | 崩盘时该止损的没止住 |
| IOC | 立刻拿到能拿的量 | 剩余量 + 暴露了你的意图 | 分批扫盘会被察觉 |
| FOK | 全成或不成(避免半条腿) | 成交概率 | 多腿套利里唯一正确的默认 |
| GTC / GTD | 挂单持续性 | 隔夜事件风险 | 忘了撤,财报后被打穿 |
| post-only | maker 身份与返佣 | 立刻成交的可能 | 追价时会被静默拒单 |
| iceberg | 隐藏真实规模 | 补量时丢队列位置 | 补单节奏本身成为可探测特征 |
| peg(mid/primary) | 自动跟随盘口 | 对成交价的直接控制 | mid-peg 在暗池里是逆向选择的靶子 |
| MOC / LOC | 收盘价成交(指数基金的锚) | 收盘竞价的拥挤度 | 再平衡日集中在同一分钟 |

这张图回答:一张限价单在系统里可能走到哪些终点,以及每个终点由谁触发。

```mermaid
flowchart TD
    A["策略产出目标权重"] --> B["订单网关签发 client_id"]
    B --> C{"pre-trade 风控 check"}
    C -->|"拒"| R1["本地 REJECTED,永不下沉到 venue"]
    C -->|"过"| D["发往 venue,状态 SUBMITTED"]
    D --> E{"venue ack"}
    E -->|"拒单"| R2["REJECTED"]
    E -->|"入簿"| F["OPEN,按 price-time 排队"]
    F --> G{"对手方到达"}
    G -->|"部分吃掉"| H["PARTIAL,剩余量保持队列位置"]
    G -->|"全部吃掉"| I["FILLED 终态"]
    H --> I
    F --> J["撤单请求"]
    H --> J
    J --> K["CANCELED 终态"]
    F --> L["到期或合约结算"]
    L --> M["EXPIRED 终态"]
```

**面试要点**:图里 `SUBMITTED` 与 `OPEN` 是两个状态而不是一个。已发未 ack 的单叫 **in-flight**,此时既不能撤也不能改——这一条在 8.5 变成代码里的一道屏障。

### 手写 order book(quant dev 最高频的 coding 题)

一档基金的 coding 轮里,这题的出现频率高于任何一道 LeetCode 原题。评分点不在于你能不能写出来,而在于你**先问了什么**。

| 评分点 | 及格答法 | 加分答法 |
| --- | --- | --- |
| 数据结构 | bids 降序 / asks 升序两个有序容器 | 价格档位 → 该档的 FIFO 链表;价格档本身用有序 map 或数组桶 |
| top-of-book | 遍历找最优 | **O(1)**:最优档缓存,在 add/cancel 时增量修正 |
| 撤单 | 扫链表找 id | id → node 的哈希表 + intrusive 双链表,O(1) 摘除 |
| 内存 | 每单 new 一个对象 | 预分配 node 池按 index 发放,释放挂 free list;**链接用 index 或 intrusive 指针,让节点与其指针落在同一 cache line** |
| 时间优先 | 用时间戳排序 | 到达序即插入序,不需要时间戳,链表尾插即可 |
| 边界 | —— | 自成交、零量单、价格档清空后是否删档(删档抖动 vs 内存) |

```python
# 说明性:价格档 → FIFO 链表 + id 索引;top-of-book 靠 best 缓存维持 O(1)
class Book:
    def __init__(self) -> None:
        self.levels: dict[int, list[int]] = {}   # price_ticks -> [order_id, ...] 到达序
        self.index: dict[int, int] = {}          # order_id -> price_ticks
        self.best_bid: int | None = None         # 增量维护,读盘口不搜索

    def add_limit(self, oid: int, px: int, qty: int) -> None:
        self.levels.setdefault(px, []).append(oid)
        self.index[oid] = px
        if self.best_bid is None or px > self.best_bid:
            self.best_bid = px                    # 只在跨过最优时才更新

    def cancel(self, oid: int) -> None:
        px = self.index.pop(oid)
        lvl = self.levels[px]
        lvl.remove(oid)                           # 生产里换成 intrusive 双链表 O(1)
        if not lvl:
            del self.levels[px]
            if px == self.best_bid:               # 只有清空最优档才需要重新扫
                self.best_bid = max(self.levels, default=None)
```

真实实现里 `list.remove` 要换成 intrusive 链表——但面试时**先写出正确的骨架、再口头说出这个替换**,比一上来写指针更容易拿分。数据结构选择的通用讨论见[第 3 章 · 算法](03-algorithms.md)。

---

## 8.2 报价与成本的解剖

### bid-ask spread 的三个成因

被问「价差从哪来」时,三因分解是标准答案,而且每一因对应一种不同的应对:

| 成因 | 含义 | 谁能减少它 |
| --- | --- | --- |
| 订单处理成本 | 做市商的固定运营/清算成本 | 规模化(高频压到接近零) |
| 库存风险 | 做市商被动持仓、承担价格波动 | 更快周转、更宽报价、对冲 |
| **逆向选择** | 跟你成交的人可能知道你不知道的事 | 报价随知情流强度变宽;这是不可消除的那一项 |

**为什么这个分解在面试里换分**:它解释了为什么大盘股价差窄、财报前后价差变宽、以及为什么暗池 mid 成交「省半个价差」常常是幻觉——你省下的价差被逆向选择吃回去了。

### 报价价差 vs 有效价差 vs micro-price

| 指标 | 定义 | 回答什么问题 |
| --- | --- | --- |
| 报价价差 quoted | `ask − bid` | 盘面上标着多少 |
| 有效价差 effective | `2 × |成交价 − mid|` | 你**实际**付了多少(可能优于也可能劣于 quoted) |
| 实现价差 realized | `2 × |成交价 − 若干秒后的 mid|` | 做市商真正赚到多少(扣掉逆向选择) |
| mid-price | `(bid + ask) / 2` | 最朴素的公允价 |
| **micro-price** | 按对侧量加权:`(bid·Q_ask + ask·Q_bid) / (Q_bid + Q_ask)` | **下一笔成交更可能落在哪** |

micro-price 的直觉值得能当场讲清:买一挂了 10000 股、卖一只挂 100 股时,mid 说公允价在正中间,但簿的形状在喊「卖压马上被吃光,价格要往上」。权重给对侧量,是因为**小的那一侧先消失**。做短周期预测时用 mid 当标签,等于给自己注入一个可预测的偏差。

### 冲击的平方根律与 implementation shortfall

冲击 ≈ `σ · Y · √(Q / ADV)`:成本随下单量的**平方根**增长,不是线性。推论有三:

1. 把一笔单拆成 N 份不能把成本除以 N,只能除以 √N ——拆单有效,但收益递减。
2. 拖长执行时间换来的冲击下降,要与**价格漂移风险**(alpha 跑掉)对冲——这就是执行算法的整个取舍空间。
3. 容量(capacity)是从这条律推出来的:策略规模一大,成本按 √ 增长而 alpha 不增长,两条线必然相交。

**Implementation shortfall(IS)** 是把「纸面收益」和「实盘收益」的差拆成可归因的四段,被问执行质量时按这个顺序答:

| 段 | 差值 | 谁负责 |
| --- | --- | --- |
| 决策 → 到达 | 决策价 vs 下单时刻价 | 研究/调度延迟(信号到下单之间拖了多久) |
| 到达 → 成交 | 到达价 vs 成交均价 | 执行算法(价差 + 冲击 + 时机) |
| 未成交部分 | 决策价 vs 期末价 × 未成交量 | **机会成本**——最容易被漏掉的一项 |
| 显式费用 | 佣金、印花税、交易所费 | 会计上最简单,量级上最小 |

漏掉机会成本是这题最常见的失分点:一个「只挂被动单、从不追价」的执行策略会让前三项都好看,而把所有成本堆进第三项。

### 本仓怎么把成本变成一个缝

成本模型不能散在各处写魔数,因为它同时被回测、闸门、容量估计三处消费。本仓把它收敛成一个 Protocol:

```python
# src/quant/backtest/costs.py:38 —— 唯一的 portfolio-drag 接口
class CostModel(Protocol):
    def cost(self, weight_change: pd.DataFrame,
             bars: dict[str, pd.DataFrame]) -> pd.Series: ...
```

`weight_change` 已经是 `|Δw|`,返回值是当期要从组合收益里扣掉的比例。适配体:`FlatCost`(常数 bps)、`PanelCost`(预算好的逐日逐票面板)、`ExecutionStyleCost`(包 maker/taker `ExecutionModel`,真能力非重复);实测 `cost_profile` 走 `profile_cost()` 工厂,Corwin-Schultz+冲击走 `PanelCost(realistic_cost_bps(...))`(qs-6yyk.10 折叠 `ProfileCost`/`RealisticCost` 这两个类,数值逐字相同)。

`realistic_cost_bps` 值得单独讲,因为它把 8.2 前两小节的理论直接落成了代码:

- **价差**用 Corwin-Schultz (2012) 高-低价估计量——只用日线的 high/low 就能反推价差,不需要逐笔报价;
- **冲击**用平方根律(Almgren / Bouchaud / Kyle 一脉),参与率 = 订单金额 / 日均成交额。

关键纪律写在模块 docstring 里:**参数是文献先验、事先定死,绝不为了让结果好看去调**。一个「一刀切 5bps」的扁平费率会同时**高估**巨型蓝筹(实际约 1bp)和**低估**小票——两个方向的错都会让研究结论失真。

| 市场 | 乐观 | 中性 | 悲观 | 说明 |
| --- | :---: | :---: | :---: | --- |
| `us.stock` | 1 bps | 3 bps | 10 bps | 单边,含价差+冲击 |
| `cn.stock` | 10 bps | 20 bps | 45 bps | 单边;卖出印花税单独计,修正系数 5.0 |

这三档是**实测**得到的,不是拍的;而且**资金小不构成放宽理由**——AUM 小只影响容量上界(见 8.2 冲击律),不改变价差与佣金。面试里这句话本身就是信号:大多数候选人的回测里,成本是一个可以被悄悄调小直到策略变好看的旋钮。

---

## 8.3 做市与执行算法

### 做市商在优化什么

做市商不预测方向,他赚价差,但被库存追着跑。Avellaneda-Stoikov 的直觉版本(不用推公式,能讲清就够):

- 做市商有一个**保留价格**(reservation price),它不等于 mid,而是 mid 减去一个正比于「当前库存 × 风险厌恶 × 剩余时间 × 波动率」的偏移;
- 库存偏多 → 保留价格下移 → 双边报价整体下移 → 买价更不容易被打中、卖价更容易被打中 → 库存自动被推回中性;
- 报价**宽度**由波动率和订单到达强度决定,报价**中心**由库存决定。

一句话答法:**宽度管的是逆向选择,中心管的是库存**。

### 执行算法家族与它们的失败模式

这张图回答:五种执行算法各自站在「冲击 ↔ 时机风险」取舍平面的哪个位置。

```mermaid
quadrantChart
    title 执行算法在冲击与时机风险平面上的位置
    x-axis "慢 低冲击" --> "快 高冲击"
    y-axis "低时机风险" --> "高时机风险"
    quadrant-1 "紧急清仓"
    quadrant-2 "被动挂单"
    quadrant-3 "耐心拆单"
    quadrant-4 "追价成交"
    "TWAP": [0.35, 0.62]
    "VWAP": [0.40, 0.55]
    "POV 10pct": [0.45, 0.50]
    "IS 前重": [0.68, 0.30]
    "隐藏单": [0.22, 0.80]
    "一次性市价": [0.95, 0.10]
```

「你要卖 100 万股,五种算法各自怎么死」——这是执行轮最好用的一张表:

| 算法 | 逻辑 | 典型失败模式 |
| --- | --- | --- |
| TWAP | 按时间均匀切片 | 节奏可预测,被人跟着做——每 30 秒一片是签名 |
| VWAP | 按历史成交量曲线切片 | 当天量能形态与历史不同(突发新闻),曲线彻底跑偏 |
| POV(参与率) | 始终占市场量的固定比例 | 市场没量 → 你也不成交 → 全天没做完,机会成本吃满 |
| IS(前重) | 前段快、后段慢,最小化对决策价的偏离 | alpha 其实是慢的,你付了高冲击换了不需要的速度 |
| 隐藏单/暗池 | 藏规模,在 mid 找对手 | 逆向选择:成交的都是对方想成交的那些时刻 |

**通用命题**:任何执行算法都在「确定的冲击成本」和「不确定的价格漂移」之间选一个点;没有算法能同时压低两者,选点的依据是**你的 alpha 有多快衰减**。alpha 半衰期一天,你就不该用 POV 拖三天。

---

## 8.4 交易系统分层与延迟预算

这张图回答:一个行情事件到一张订单落地,时间花在哪里。

```mermaid
sequenceDiagram
    participant EX as 交易所撮合
    participant NET as 网络与交换机
    participant FH as feed handler
    participant ST as 策略
    participant RK as 风控
    participant GW as 订单网关
    EX->>NET: 行情多播 UDP
    Note over NET: 光纤传播 5 微秒每公里,微波更快但带宽小
    NET->>FH: 网卡到用户态
    Note over FH: kernel bypass 0.5 到 2 微秒,普通 socket 10 到 30 微秒
    FH->>ST: 解码后的簿更新
    Note over ST: FPGA 几十纳秒,C++ 用户态 1 到 10 微秒,Python 毫秒级
    ST->>RK: 候选订单
    Note over RK: pre-trade 检查必须同步,预算 1 微秒以内
    RK->>GW: 通过的订单
    GW->>EX: 订单报文
    Note over GW: 交易所侧排队与撮合,几十微秒到毫秒
```

### 三档系统与「哪一跳值得花钱」

| 档位 | 端到端预算 | 技术栈 | 钱花在哪 |
| --- | --- | --- | --- |
| HFT / 做市 | 纳秒–微秒 | FPGA、kernel bypass、无锁、机房 colocation | 网络物理层与解码;算法复杂度反而要砍 |
| 中频 / 日内 | 微秒–毫秒 | C++ 或 Rust 用户态,内存池,固定延迟优先于平均延迟 | 尾延迟(p99),不是均值 |
| 低频 / 横截面 | 秒–分钟 | Python + NumPy/pandas 完全够 | **数据正确性与可复现**,不是速度 |

**「哪一跳不值得优化」是这题真正的考点**:如果你的 alpha 是日频横截面,把 feed handler 从 20 微秒优化到 2 微秒对收益的贡献是**零**——因为决策的时间尺度是一天,而你付出的代价是整个技术栈的可维护性。反过来,如果你在做市,策略里多一次哈希查找就可能让你排在队列后面。

一句话答法:**延迟预算要与 alpha 的时间尺度匹配;在错误的一跳上花钱,是把工程预算换成了零收益**。

本仓属于第三档,并且这个选择被写成了两条不同的执行路径:

- **日频横截面再平衡**走 reconcile-tick 路径——目标权重 → diff 出订单 → 逐单风控 → 提交,一天一次;
- **分钟/秒/tick 级**才需要事件驱动的 Nautilus `TradingNode`。

代价说清楚:低频路径**没有**簿级撮合语义,所以它的回测在部分成交、排队位置上必然乐观——这正是为什么本仓要有第二个引擎做执行确认(见[第 9 章 · 研究基础设施](09-research-infra.md))。操作系统与网络层的细节(UDP multicast、内核旁路、p99 尾延迟)见[第 4 章 · 操作系统 · 网络 · 存储](04-systems-storage.md)。

---

## 8.5 OMS / EMS / 风控的正确切分

这一节是本章的工程高光,也是 quant dev 面试里最容易和纯 SDE 拉开差距的地方:**交易系统的正确性问题几乎全部是分布式系统问题,只是代价用钱计量**。

### 订单生命周期是单调状态机

venue 不会给你一条干净的单跳状态流。同步提交响应可能描述的是 venue 已经把 `submitted → open → filled` 折叠成一条消息之后的状态;重连之后会重放旧消息;网络会重复投递。所以持久化层不能直接「拿最新消息覆盖」。

这张图回答:一张订单的持久化状态被允许怎么走,以及为什么终态必须冻结。

```mermaid
stateDiagram-v2
    [*] --> PENDING
    PENDING --> SUBMITTED: 已发出,等 ack
    PENDING --> REJECTED: 本地风控拒
    SUBMITTED --> OPEN: venue ack 入簿
    SUBMITTED --> PARTIAL: 折叠消息,中间态没看到
    SUBMITTED --> FILLED: 折叠消息,一次成交
    OPEN --> PARTIAL: 部分成交
    OPEN --> CANCELED: 撤单确认
    PARTIAL --> PARTIAL: 继续成交
    PARTIAL --> FILLED: 成交完毕
    OPEN --> EXPIRED: 到期或结算
    FILLED --> [*]
    CANCELED --> [*]
    REJECTED --> [*]
    EXPIRED --> [*]
```

代码里的实现是一张 rank 表 + 三条规则(`src/quant/execution/trade_db.py:117`、合并逻辑 `src/quant/execution/trade_db.py:234`):

`_STATE_RANK`:`PENDING 0 → SUBMITTED 1 → OPEN 2 → PARTIAL 3 → 四个终态并列 4`。

| 规则 | 内容 | 不写会怎样 |
| --- | --- | --- |
| ① status 只前进 | 低 rank 的消息整条忽略;终态(rank 4)冻结,先到的终态赢 | 迟到的 OPEN 把已 FILLED 的单退回未成交 → 重复下单 |
| ② `filled_qty = max(new, old)` | 成交量只增不减 | 乱序的 PARTIAL 把成交量改小 → 仓位账本对不上 |
| ③ **`avg_fill_price` 只取被采纳的那条消息** | 被规则 ① 否决的消息、以及终态之后的任何消息,都不贡献价格 | 见下 |

**规则 ③ 是这段代码里最值得在面试里讲的一条**,因为它说明了「守卫写歪了比不写更糟」:`FILLED 10@100` 之后来了一条迟到的 `PARTIAL 5@99`。只有 ①② 的话,这一行会变成 `status=FILLED, filled_qty=10, avg_fill_price=99` ——它**看起来完全自洽**(还是全成、还是 10 股),但价格来自一条被否决的陈旧消息。而原来那个没有守卫的 bug 至少会写出一行明显矛盾的记录。**一个自洽但错误的记录会被 TCA 当成真实成交读下去;一个自相矛盾的记录至少会自己喊出来。**

这条不变量刻意放在 journal 层而不是三个生产调用点(daily / heartbeat / router),理由写在 docstring 里:「乱序的 venue 消息不能让一张已持久化的订单回退」是**日志的不变量**,不是每个调用方要自己记得的礼貌。在这条规则下沉之前,守卫存在于另一张表上,而所有生产写入方都绕过了它——这是「接线了但不生效」的另一个实例(见本节末)。

同一份数据历史上还有第二个消费者:崩溃恢复时常驻持仓 keeper(`PositionKeeper`,qs-lve.14,
已随 qs-6yyk.16 退休——持仓 SoT 现归 broker 账本 + Nautilus `Position`)从 `fills` 重建整个
账本。所以 `fills` 行写的是**合并后的状态**,而不是消息自身的状态——这是日志自己的不变量,
不因消费者退休而失效:否则一条终态 CANCELED 之后迟到的 FILLED 仍会让任何按 `fills` 重放的
下游凭空复活一个持仓。

### in-flight 屏障:不要把「我不知道」下沉给 venue

已发未 ack 的订单(`SUBMITTED`)是**唯一**的 in-flight 状态。此时收到撤单/改单请求,正确做法是本地抛错,而不是把请求丢给 venue 让它报错:

```python
# src/quant/broker/order_state.py:54 —— 显式屏障,不是 try/except venue error
IN_FLIGHT = {OrderStatus.SUBMITTED}
MUTABLE   = {OrderStatus.PENDING, OrderStatus.OPEN, OrderStatus.PARTIAL}
TERMINAL  = {FILLED, CANCELED, REJECTED, EXPIRED}
```

理由:venue 对「撤一张它还没确认存在的单」的行为**是未定义的**——有的返回 unknown order,有的静默丢弃,有的在 ack 之后才处理你的撤单从而产生竞态。把这个不确定性挡在本地,系统的行为才是可推理的。

转移表本身是显式的(`src/quant/broker/order_state.py:22`),但**读 venue 报来的状态时不能直接用它**:因为消息会折叠会重放,`advance()` 的语义是「凡是从当前状态**可达**的都接受(中间跳真的发生了,只是没看见);其余一律忽略并返回原状态,而不是抛异常」。**一条解释不了的 venue 消息不能把进程在下单中途搞挂**。

### 两把不同的幂等钥匙

| 钥匙 | 幂等于什么 | 什么时候用 |
| --- | --- | --- |
| `record()` | venue 的 `order.id` | 已经拿到 venue id 的订单状态更新 / 成交 |
| `record_submit()` | **我们自己签发的 `client_id`** | 发单**之前**;`client_id` 是 `order_lifecycle` 表的主键 |

`client_id` 这把钥匙才是崩溃安全的关键:进程在「已发出、未收到 ack」时挂掉,venue id 根本不存在,只有我们自己生成的 id 存在。重启后 `is_recorded(client_id)` 让重放**跳过已发送的单**(`src/quant/execution/trade_db.py:277`)。引擎侧的签发规则(qs-rnyt):`decision_client_id(scope, tick_seq, key)`,即 (运行 scope, tick 序号, 标的) 的哈希,`q` + 24 位十六进制,并作为 Alpaca `client_order_id` / CCXT `clientOrderId` 发给 venue(`src/quant/execution/engine.py`)。同一决策重算得到同一个 id 的前提是调用方钉住 scope(`rebalance_book` 钉住 `now` 时用 书、时刻、决策时间);不钉的引擎每次随机,id 唯一但重放对不上号。注意:提交前落账(`record_submit`)在生产路径上**还没接上**(qs-b8ma):先要有在途单的解析器,否则开机对账会把书卡死。

一句话答法:**幂等键必须由发起方生成,不能等接收方分配;否则「发出去了但不知道有没有到」这个状态就没有名字**。

### boot-reconcile:重启即对账

重启后的第一个动作**不是**发单,是对账(`src/quant/execution/boot_reconcile.py:50`)。三类漂移:

| 漂移 | 含义 | 不处理的后果 |
| --- | --- | --- |
| venue 有、本地无 | 挂单或持仓是上次崩溃前留下的,或是人手工下的 | 你的目标权重 diff 基于错误的当前状态 → **仓位翻倍** |
| 本地在飞、venue 无 | 我们以为发出去了,其实没到 | 永远等不到的 ack,状态机卡死 |
| 同 symbol 数量不符 | 部分成交在崩溃窗口里发生了 | 每一次 tick 都在和真相打架 |

有漂移就抛 `BootReconcileHaltError`,必须**显式 override** 才能继续(`src/quant/execution/boot_reconcile.py:144`)。

这里还有一层值得讲的东西:光有一个 `reconciled=True` 的布尔量是不够的。一份**真实**的对账凭据仍可能是**错的那一份**——它可能是对着**另一个 venue** 做的,或者是**几小时之前**做的。所以凭据要带上「哪个 venue、什么时候」并在读取时校验;而且它必须是不可伪造的:凭据由一个封闭构造器铸造,`dataclasses.replace` 出来的复制品带着对不上的铸造令牌,会在读取时被拒。

诚实的天花板也写在代码注释里:一个已经愿意用 `object.__setattr__` 做属性手术的调用方仍然能绕过——**这把伪造从「一行看起来像普通库调用的 `replace`」变成了「对私有字段的蓄意手术」,是评审可见性的真实改变,不是防篡改**。面试里能说出这句自我限定,比宣称「我们做到了不可绕过」得分高得多。

### 两个正交的风控层

这是「同一控制不要实现两遍」的教科书案例(接口切分与职责边界的通用讨论见[第 6 章 · 设计模式](06-design-patterns.md)):

| | `RiskManager`(`src/quant/execution/risk.py:53`) | `ProtectionManager`(`src/quant/execution/protections.py:135`) |
| --- | --- | --- |
| 粒度 | **一张订单** | **一个 book / 一个标的** |
| 时点 | 提交前(pre-trade) | 每个 tick 之前 |
| 管什么 | 仓位上限、毛敞口、黑名单、价格带、fat-finger 名义上限、下单限速、kill-switch、盘中回撤熔断 | freqtrade 式 pair-lock:`CooldownPeriod` / `StoplossGuard` / `MaxDrawdownStop` |
| 产出 | `RiskCheck(ok, reason)` —— 纯检查器,**自己从不下单** | `PairLock(symbol, until, reason)` —— 下一 tick 屏蔽该标的的**开仓**,平仓仍放行 |
| 参照系 | 实盘权益的盘中回撤 | 账本权益曲线的峰值到当前回撤(带 lookback) |

两者的 drawdown 概念**故意不同**,并在 docstring 里写明:一个是订单闸上的熔断器,一个是账本层带回看窗口的锁。它们各自只接线一次——`RiskManager` 接在 `LiveEngine.tick` 的提交路径上,`ProtectionManager` 接在 reconcile/book 层的 `protected_tick`(`src/quant/execution/protections.py:176`)。

kill-switch 是三态的(`src/quant/execution/risk.py:34`),而**自动熔断落在哪一态**是一个真实的设计决定:

```mermaid
stateDiagram-v2
    [*] --> ACTIVE
    ACTIVE --> REDUCING: 自动回撤熔断触发
    ACTIVE --> HALTED: 人工 halt
    REDUCING --> ACTIVE: 显式 resume
    REDUCING --> HALTED: 人工升级
    HALTED --> ACTIVE: 显式 resume
    note right of REDUCING
        只放行减仓单
        像被强平的账户仍能出场
    end note
    note right of HALTED
        全冻结含减仓单
        只有人工才会进入
    end note
```

**自动熔断 latch 到 `REDUCING` 而不是 `HALTED`**:被打停的账本仍然应该**能出场**,就像真实的追保强平一样,而不是冻在原地等人来救。`HALTED` 保留给人工的「停下并持有」,熔断器永不设置它,也永不把一个人工设的 `HALTED` 降级。这个语义是对着 Nautilus 的 `TradingState` 逐条核过的。

配套的一个细节值得偷:敞口上限只对订单里**增加 `|净头寸|` 的那一部分**收费。这个区分**无法从 `order.side` 得到**——对着空头的 BUY 是平仓,而一张穿越零轴的单(空 500,BUY 700)同时是平 500 + 开 200 两半。把 reduce-only 当成全有全无,就会对正在**减少**敞口的那一半收敞口的钱,于是风控开始阻止你降风险。

### 「接线了但功能性失效」

`ProtectionManager` 曾经被完整接进调用链、单测全绿,但对持久化的 book 路径**功能性失效**:因为每次调度都新建一个 broker,权益序列只有今天一个点,`MaxDrawdownStop` 的 lookback 窗口里**永远只有一个样本**,跨日回撤在数学上不可能被看见(`src/quant/execution/trade_db.py:19`)。修复是把权益曲线逐 tick 持久化,并且**在 tick 之前**读取(因果:不含本次 tick 自身的结果)、tick 之后追加。

命题:**一个守卫被调用到了,不等于它在守。** 验收标准必须是「构造一个本该触发的场景,观察它触发」,而不是「这条代码路径被覆盖了」。这是把测试思维从**覆盖率**升级到**不变量**的一个具体例子(见[第 9 章](09-research-infra.md) 第 8 节)。

### fail-closed 的三道门

| 门 | 检查什么 | 失败时 |
| --- | --- | --- |
| `venue_mode` | 这次执行落到 `paper` / `sandbox` / `live` 哪一个 broker | —— |
| **live-arming** | 独立前置:`live_armed=True` **且**该 **venue** 有一次已记录的 sandbox 冒烟(`src/quant/execution/live_arming.py:107`) | 在构造**任何**真实 broker **之前**就拒绝 |
| 配置一致性 | 缺 key,或 endpoint 与 mode 自相矛盾 | `LiveBrokerConfigError` 硬拒(`src/quant/execution/broker_factory.py:51`) |

三个细节:

1. **凭据按 venue 而不是按 market 记**——IBKR 和 Alpaca 都能交易 `us.stock`,一个 venue 的冒烟不能给另一个 venue 发通行证。
2. 没有 live adapter 的 market(如 `cn.stock`)在 live 模式下**直接抛错,而不是悄悄退回 paper**(`src/quant/execution/broker_factory.py:104`)。静默降级会让你以为在实盘,其实在纸上——或者相反。
3. `live_armed` 与 `venue_mode=live` 是**两把独立的钥匙**,任何一把单独都不够。

命题:**危险操作要两把独立的钥匙,且默认值必须站在安全的那一侧**。这不是流程官僚,是因为「误把生产调度指向真实 venue」这类事故的代价不对称——错在保守一侧只损失一次运行,错在激进一侧损失的是本金。

---

## 8.6 市场结构约束是领域模型的一部分

**A 股不能做空单只股票。** 如果你的领域模型里没有这条,回测会发生一件很安静的事:多空组合的空头腿被静默丢弃,策略塌成 long-only,而**夏普看起来还不错**——因为 2015 之前的 A 股 long-only 本身就有正收益。你会带着一个不可实现的多空头条去开会。

本仓把它变成一道闸(`src/quant/experiment/gates.py:188`),在**构造之后**检查实际权重:

- 用到的方向(`long_only` / `long_short`)超出市场能力 → **FAIL**,并报出「毛敞口里有多少比例是不可交易的空头」;
- 显式声明的方向与实际交易的方向不一致 → **WARN**;
- 在**别的可做空市场**交易的对冲腿(如股指期货)通过 `hedge_cols` 排除,不会被误伤。

同族的约束还有 T+1(当日买入次日才可卖)和涨跌停(触板即不可成交)。它们经由 `MarketStructure` 进入组合构造,而不是散落在策略代码里 `if market == "cn"`。

**全局键**是这套路由的另一半:`Symbol = <market>.<kind>.<code>`(如 `us.stock.AAPL`)。所有层都按 market 前缀 dispatch——数据源、成本档、市场结构、broker。`BrokerRouter.for_symbol` 按 `market_full` 找 broker(`src/quant/execution/router.py:10`),同时 `_order_broker` 记下 `order_id → broker`,**保证撤单回到当初下单的那个 venue**(`src/quant/execution/router.py:45`)。

跨 venue 的清仓扫描则明确声明自己**不是**原子事务:它是一个 python 层的循环,一个 broker 抛错(网络断、key 被吊销)不会阻止其余的,每一单的失败都被**报告**而不是抛出。而且它总是**先撤挂单再平仓**——一张没撤的限价单会和你的平仓单对着打。分布式一致性的通用讨论见[第 5 章 · 系统设计方法论](05-system-design.md)。

---

## 8.7 衍生品与风险的最小必需集

quant dev 不需要会推 PDE,但被问到时不能空。每条按「30 秒答法」组织。

| 概念 | 30 秒答法 |
| --- | --- |
| 期权是什么 | 买方付权利金,获得**权利而非义务**,在到期日(欧式)以行权价买入(call)或卖出(put)。买方损失有限、收益无限;卖方相反——所以卖方是**收保费的一方**,风险由保证金和对冲管理。 |
| put-call parity | `C − P = S − K·e^{−rT}`。它**不依赖任何定价模型**,只依赖无套利,所以它是检查行情数据是否干净的第一把尺:parity 破了,通常是你的数据有问题,不是市场给了你钱。 |
| Black-Scholes | 公式不重要,**假设**才重要:标的服从几何布朗运动、波动率恒定且已知、无摩擦可连续对冲、无跳空、利率恒定。现实里每一条都破,所以 BS 的真实用途是**把价格翻译成隐含波动率这个可比较的坐标**。 |
| delta | 期权价对标的价的一阶敏感度,也是对冲比率;近似等于「到期时价内的概率」。 |
| gamma | delta 对标的价的敏感度。多头 gamma = 标的动得越多你越赚(但你付了 theta);空头 gamma = 你在卖保险。 |
| vega | 对隐含波动率的敏感度。**卖方差策略的主要风险敞口就是它**。 |
| theta | 时间衰减。多头 gamma 的持有成本,空头 gamma 的收入来源——gamma 和 theta 永远符号相反。 |
| rho | 对利率的敏感度;短期股票期权里基本可忽略,长久期和 FX 期权里不能。 |
| 隐含波动率与微笑 | 把市场价倒推回 BS 得到的波动率。如果 BS 假设成立,不同行权价的 IV 应该是一条水平线;实际是**微笑/偏斜**——这直接说明模型错在哪:真实收益率有肥尾和跳跃,而且下跌与波动率上升相关(股票是偏斜,不是对称微笑)。 |
| 方差风险溢价 VRP | 隐含波动率长期系统性高于已实现波动率。原因不是市场蠢,是**保险费**:多数参与者愿意为下跌保护付溢价,卖方承担的是尖锐的左尾风险。所以 VRP 的收益形态是「长期小赚 + 偶尔巨亏」,评价它**不能只看夏普**。 |
| delta hedge 的 gamma 成本 | 卖出期权后动态对冲,每次标的动你都在「高买低卖」——这就是你收的权利金要覆盖的东西。对冲频率是取舍:太疏 → 残留 gamma 风险;太密 → 交易成本吃掉溢价。**卖方差策略活在成本的刀刃上**,回到 8.2 的 `cost_profile`。 |
| 永续合约 funding rate | 永续没有到期日,靠资金费率把价格锚回现货:合约价高于现货时多头付空头,反之亦然,通常 8 小时一次。它既是一种**可交易的套利**(现货多 + 永续空 = 收 funding),也是一个**拥挤度指标**。 |
| VaR | 「在 X% 置信度下,持有期内损失不超过 V」。局限:**它不告诉你尾巴有多长**,而且不满足次可加性(组合 VaR 可能大于成分之和),所以不能直接用来分配风险预算。 |
| ES / CVaR | 超过 VaR 那部分损失的**条件期望**。修好了次可加性,但对尾部样本量极度敏感——你的 99% ES 是由几个点估出来的。 |
| 压力测试 | 不做分布假设,直接问「2008 重演 / 利率一天跳 100bp / 流动性消失,我的账本怎样」。它补的正是 VaR 和 ES 共同的盲区:**历史样本里没发生过的事,统计量看不见**。 |

---

## 8.8 结算与生命周期:最贵的 bug 在参考数据

| 环节 | 你必须知道的那一句 |
| --- | --- |
| T+1 / T+2 结算 | 成交与交割不同时;这决定了可用资金、借券和交割失败风险。A 股 T+1 还额外限制**当日卖出**。 |
| 拆股 / 合股 | 价格与股数按比例变化,**市值不变**。未处理 = 一个假的 −66% 或 +900% 收益。 |
| 分红 | 除息日价格下跌约等于股息;只看价格序列会看到系统性的下跌 → 高股息股票的动量因子被系统性低估。 |
| spinoff | 母公司价格跳降,新实体独立;比拆股更难处理,因为不是一个干净的比例。 |
| 并购退市 | 序列在某天终止,常伴随垃圾打印。**按「这只票有过 >50% 单日跳」把整只票剔除是有偏的编辑**——剔除标准是已实现收益的函数,会让存活的样本与结果相关,而且删掉的恰恰是无生存者偏差面板存在的意义所在的那些并购退市名。 |

### 本仓的三个真实数据事故

**① WMT 拆股假崩盘**。EODHD 的 `close` 字段是 **as-traded 的原始打印**,不是复权价。WMT 在 2024-02-26 做 3:1 拆股,那天的 `close` 相对前一日呈现 **−66%**。任何以收益为标签的研究,必须使用 `adjusted_close`。这个教训在测试里钉了两颗钉子(`tests/data/test_raw.py:6`、`tests/data/test_audit_panels.py:35`)——**事故的正确归宿是一个测试,不是一条文档里的注意事项**。

**② TIE 的 7213× 假 tick**。未复权的拆股污染在 tick 序列里制造出一个 7213 倍的跳变,而这个跳变直接**制造出一个假的 +0.67 夏普**——因为回测在跳变当天「买入」了。它催生了 `clean_panel` 的 spike-and-reversal 清洗器(`src/quant/data/artifacts.py:1`):识别「跳上去又立刻跳回来」的形态并修复。清洗器的边界写在常量里:**一次公司行动最多合理地把价格重标 20 倍**(1:20 反向拆股是真实行动的远尾),超过这个倍数的不是未复权的行动,是垃圾数据——按它去反向调整整段历史只会污染而不是修复。

**③ NVDA 复权分歧的误诊**。表面看像 EODHD 的复权算错了。用 NVDA 两次**真实**拆股做 ±3 天窗口核对之后,判定 **EODHD 无罪**:三个数据源在真实拆股上完全一致,差异只是同量级的小噪音,只是没能被多数决投票抓出来。**一个「三源投票」的数据质量闸,在三源都对的时候也会报警**——诊断工具本身需要被诊断。

命题:**交易系统里最贵的 bug 不在撮合引擎,在参考数据。** 撮合的 bug 会崩溃、会报错、会被立刻发现;参考数据的 bug 安静地生产出一个看起来很好的夏普,然后你拿真金白银去交易它。

---

## 考点密度表

| 考点 | 大厂 SDE | Quant Dev | 你要能说到的深度 |
| --- | :---: | :---: | --- |
| 手写 order book | ● | ●●● | top-of-book O(1) + id 索引 O(1) 撤单 + node 池与 cache line |
| 订单类型与取舍 | — | ●●● | 每种「买什么卖什么」,尤其 IOC/FOK/post-only 的使用场景 |
| bid-ask 三成因 | — | ●●● | 逆向选择是不可消除项;推出暗池 mid 成交的幻觉 |
| micro-price | — | ●● | 按对侧量加权;为什么用 mid 当标签会注入偏差 |
| 冲击平方根律 / IS 分解 | — | ●●● | 拆单只除 √N;机会成本是最常漏的一项 |
| 执行算法家族 | — | ●● | 每种的失败模式;选点依据是 alpha 衰减速度 |
| 延迟预算分层 | ●● | ●●● | 每一跳数量级 + 「哪一跳不值得优化」 |
| 订单状态机 / 幂等 | ●● | ●●● | 单调性三规则 + 两把幂等钥匙 + in-flight 屏障 |
| 崩溃恢复与对账 | ●●● | ●●● | 重启即对账;凭据要带 venue 与时间戳 |
| 风控分层 | ● | ●●● | 逐单 pre-trade vs 账本 lock;熔断为何落 REDUCING |
| fail-closed 与双钥匙 | ●● | ●●● | 静默降级是最危险的便利 |
| 期权 / Greeks / VRP | — | ●●● | BS 的假设比公式重要;微笑说明模型错在哪 |
| VaR / ES / 压力测试 | — | ●● | VaR 不次可加;ES 尾部样本少;压力测试补两者盲区 |
| 公司行动与参考数据 | ● | ●●● | 复权基准;按大跳剔除整只票是有偏编辑 |

## 本仓锚点

| 概念 | 代码位置 |
| --- | --- |
| `CostModel` Protocol(成本唯一的缝) | `src/quant/backtest/costs.py:38` |
| 订单单调状态机 `_STATE_RANK` | `src/quant/execution/trade_db.py:117` |
| 单调合并三规则(含价格冻结) | `src/quant/execution/trade_db.py:234` |
| 两把幂等钥匙(order id vs client_id) | `src/quant/execution/trade_db.py:123` |
| `client_id` 主键与崩溃重放跳过 | `src/quant/execution/trade_db.py:277` |
| 引擎侧确定性 `client_id` 签发 | `src/quant/execution/engine.py:236` |
| in-flight 屏障 `InFlightBarrierError` | `src/quant/broker/order_state.py:54` |
| 显式转移表 `_ALLOWED` | `src/quant/broker/order_state.py:22` |
| `transition` / `ensure_mutable` | `src/quant/broker/order_state.py:66` |
| boot-reconcile 三类漂移 | `src/quant/execution/boot_reconcile.py:50` |
| 漂移即 halt | `src/quant/execution/boot_reconcile.py:144` |
| `RiskManager` 逐单 pre-trade 闸 | `src/quant/execution/risk.py:53` |
| kill-switch 三态 `TradingState` | `src/quant/execution/risk.py:34` |
| halt / resume / 熔断 latch | `src/quant/execution/risk.py:92` |
| `flatten_orders` 与 reduce-only | `src/quant/execution/risk.py:125` |
| `ProtectionManager` 账本级 pair-lock | `src/quant/execution/protections.py:135` |
| `Protection` Protocol(三个策略对象) | `src/quant/execution/protections.py:63` |
| `protected_tick` 生产 tick 协议 | `src/quant/execution/protections.py:176` |
| 接线了但失效:equity_curve 持久化 | `src/quant/execution/trade_db.py:19` |
| live-arming 前置校验 | `src/quant/execution/live_arming.py:107` |
| live-arming 的调用点 | `src/quant/execution/broker_factory.py:96` |
| `LiveBrokerConfigError` 硬拒 | `src/quant/execution/broker_factory.py:51` |
| 无 live adapter 即抛错不退回 paper | `src/quant/execution/broker_factory.py:104` |
| venue_mode → broker 三张路由表 | `src/quant/execution/broker_factory.py:42` |
| `BrokerRouter.for_symbol` | `src/quant/execution/router.py:10` |
| `order_id → broker` 保证撤单回同 venue | `src/quant/execution/router.py:45` |
| trade_mode 闸(不可做空市场) | `src/quant/experiment/gates.py:188` |
| `clean_panel` spike-and-reversal | `src/quant/data/artifacts.py:1` |
| WMT 教训的两颗测试钉子 | `tests/data/test_raw.py:6`、`tests/data/test_audit_panels.py:35` |
| broker adapter 契约测试(全 mock) | `tests/broker/test_broker_adapters.py:1` |

## 一句话面试答法

| 问题 | 30 秒答法 |
| --- | --- |
| 限价单簿怎么撮合 | 价格优先、同价时间优先。推论:改价丢队列位置、减量通常保留、队列位置本身是资产。 |
| 市价单 vs 限价单怎么选 | 市价单拿价格换确定性,限价单拿确定性换价格。选择依据是 alpha 的衰减速度——衰减快就付价差,衰减慢就挂被动单吃机会成本。 |
| 交易成本由什么组成 | 佣金 + 价差 + 冲击 + 机会成本。冲击按参与率的平方根增长,所以拆单只能把成本除以 √N;拖长执行换来的是价格漂移风险。 |
| 你怎么建模成本 | 一个 `CostModel` Protocol 缝,五个适配体;价差用 Corwin-Schultz 高-低估计量,冲击用平方根律,参数是事先定死的文献先验,绝不为结果调参。实测三档 us 1/3/10、cn 10/20/45 bps。 |
| 为什么不能用 mid 做公允价 | 簿是不对称的。买一 10000 股、卖一 100 股时价格要往上走,micro-price 按对侧量加权才反映这一点;用 mid 当标签等于给短周期模型注入可预测的偏差。 |
| 系统崩溃重启后第一件事做什么 | 对账,不是发单。拉 venue 真实持仓与挂单跟本地 diff,三类漂移任何一类存在就 halt 等人处理。不对账就重启等于用错误的当前状态去算目标 diff,仓位会翻倍。 |
| 怎么保证不重复下单 | 幂等键由发起方生成:我们签发确定性的 `client_id` 并在发单前落库,重放时 `is_recorded` 直接跳过。venue 的 order id 是第二把钥匙,只能用于已经 ack 的更新。 |
| 迟到的 venue 消息怎么处理 | 持久化层是单调状态机:status 只前进、成交量只增、终态冻结,而且被否决的消息不贡献成交价——否则你会得到一行自洽但错误的记录,比自相矛盾的记录更危险。 |
| 已发未 ack 时来了撤单请求 | 本地抛 in-flight 屏障错误,绝不把请求下沉给 venue。venue 对「撤一张它还没确认存在的单」的行为是未定义的,把不确定性挡在本地系统才可推理。 |
| 风控该放在哪一层 | 两层且正交:逐单 pre-trade 闸管仓位/敞口/限速/熔断,账本级 guard 管冷却和回撤锁。各接线一次;把它们合并会让「减仓」被当作「开仓」拦下,风控开始阻止你降风险。 |
| 怎么防止误连实盘 | 两把独立的钥匙:`venue_mode=live` 之外还要 arm 旗标 + 该 venue 已记录的 sandbox 冒烟,并且在构造真实 broker 之前校验。没有 live adapter 的市场直接抛错,绝不静默退回 paper。 |
| A 股多空策略要注意什么 | 单股不可做空,不建模的话空头腿被静默丢弃、策略塌成 long-only 而夏普看着还行。所以要有一道闸在构造之后检查实际权重方向是否超出市场能力,并把在别的市场交易的对冲腿排除掉。 |
| 为什么 VRP 长期为正 | 隐含波动率系统性高于已实现,因为多数参与者愿意为下跌保护付保险费。代价是收益形态为「长期小赚 + 偶尔巨亏」,评价它不能只看夏普,要看尾部和压力情景。 |
| 讲一个你踩过的数据坑 | 拆股日的原始 `close` 打印出 −66% 假崩盘;另一只票的未复权污染造出 7213 倍假 tick,直接生成一个假的 +0.67 夏普。修复不是在文档里加注意事项,是一个清洗器 + 两颗测试钉子。 |

---

下一章把镜头从**交易系统**转到**研究系统**:同样的可靠性纪律,用在数据契约、前视检测、双闸与可复现上 —— [第 9 章 · 研究基础设施](09-research-infra.md)。
