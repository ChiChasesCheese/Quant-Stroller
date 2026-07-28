# 策略生命周期契约:一份定义,多种执行(设计)

**日期** 2026-07-28 · **状态** 提议 · **来源** qs-lve.19 实盘接入过程中暴露的结构性分叉

## 1. 我们为什么会走成现在这样

不是疏忽,是**增量演化的自然结果**,值得说清楚,否则重构会只治表面。

仓库的研究漏斗先成熟:`run_experiment` / `screen_pool` / `battery` 都围绕
`SignalFn = (bundle) -> DataFrame` —— **全历史、向量化**。这个形状对研究是正确的:
它让 purged-CV、DSR、PBO 这些闸门可以对整段历史一次性求值。

执行侧后长出来:`BookSpec.target_weights = (panel, asof, field) -> dict` ——
**单时点、结构上因果**。这个形状对执行也是正确的:它让「只能看到 asof 之前」变成
类型层面的事实,而不是作者的自觉。

**两个形状各自都对,但没有人负责让它们相等。** 于是把一个研究信号推上实盘 =
重写一遍。2026-07-27 就是这样分叉的:`overnight_etf` 的回测 book marks 在
open+close,而手写的 Nautilus Strategy 由 bar 到达驱动 —— 日线只在收盘后到达,
所以进场落在时刻之后、平仓根本没有事件可触发。**两边都跑得好好的**,只有 paper track
的漂移在隐约抱怨。

第二个根因是**频率是形状而非参数**:`mark_fields=("open","close")` 是关于 **bar** 的
陈述,实盘要反推墙钟时刻。日线能用,分钟/tick 就塌 —— tick 没有「open 字段」。

## 2. 主流与顶尖怎么做

**同一个二进制,换 venue。** 一线自营/HFT 不为回测另建框架:**同一个编译好的交易程序**
既跑仿真又跑生产,仿真时接到一个假交易所进程,**回放从真交易所抓下来的原始带时间戳数据**。
差异因此在结构上不可能存在 —— 不是「两份实现保持同步」,是**只有一份**。

**开源栈的对应物**:Nautilus 的 backtest-live parity 正是这个设计(同一个 `Strategy`
对象,`BacktestEngine` 或 `TradingNode` + `SandboxExecutionClient`);LEAN 同理。
我们已经在 Nautilus 上,但**没有用到这个性质** —— 因为我们的 book 不是 Nautilus Strategy。

**上线前清单**(行业通行):paper 跑满一整天验证订单全生命周期 · 每一跳的延迟基准 ·
风控触发器实测(限损/kill switch)。

**一个被反复引用的量级**:回测 Sharpe 2.0 的策略,若执行基础设施每笔多出 5–10bps
未建模成本,实盘可能只剩 0.8。我们今晚日频 book 的 `trading = −4.05%/年` 与之同量级。

## 3. 目标状态

```
研究信号 (SignalFn, 向量化)
    │  as_weight_fn + assert_causal        ← 已落地 2026-07-28
    ▼
BookSpec (声明: universe / moments / 成本 / 风控)
    │  certify_book → TradableToken        ← 已落地
    ▼
┌──────────────┬──────────────┬──────────────┐
│ VectorEngine │ BookNautilus │ TradingNode  │
│ (研究闸门)   │ (执行闸门)   │ (paper/实盘) │
└──────────────┴──────────────┴──────────────┘
        ▲              ▲              ▲
        └──── 同一份 BookSpec,不重写 ────┘
```

**已落地**(2026-07-27/28):`SessionAnchor` 时点原语 · `BOOK_REGISTRY` + 枚举契约 ·
import-linter 禁 research→execution · `TradableToken` 凭证 · `research_adapter` 因果检查。

**未落地**:BookSpec **还不能直接驱动 Nautilus** —— `ib_overnight_node.py` 里仍有一个
手写 Strategy 在复述 book 的逻辑。这是最后一处双实现。

## 4. shadow / replay 验证:重构前后如何证明没改变行为

重构一条通往真钱的路径,**必须先能证明改动前后行为一致**。方法:

**A. Replay 决策序列(离线,便宜,先做)**
对每个注册 book,在同一份面板上跑重构前后两版,导出**决策序列**
`(时点, 目标权重)`,逐条比对。不比收益 —— 收益相同可以是两个错误互相抵消;
**决策相同才是行为相同**。

**B. Shadow 并跑(在线,贵,后做)**
新旧两条路径同时消费同一个实时流,新路径**只记录不下单**。逐时点比对意图。
分歧当场可见,而不是等到月末对账。这正是「同一二进制 + 假交易所」的穷人版。

**C. 判据**
- 决策序列**逐条相同** = 通过;
- 任何一条不同 = **失败**,即使新的「看起来更好」—— 重构的定义就是行为不变。
  想改行为,那是另一张票、另一次闸门。

## 5. 诚实划界

- shadow 只能证明**在跑过的那段行情上**一致,不能证明所有情形。
- replay 用历史面板,**不含实时数据的乱序/延迟/重发**,那些只有 shadow 能碰到。
- 「同一二进制」在我们这里是**同一份 BookSpec**,不是同一个进程 —— 更弱,但可达。

## 参考
- QuantConnect research pipeline · Nautilus backtest-live parity
- HFT strategy lifecycle(同一二进制 + 假交易所回放原始数据)
- Quant 2.0 architecture(研究→回测→paper→生产 的标准闸门链)
