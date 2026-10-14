# 深入理解 quant

量化的底层逻辑:不同风格在赌什么、想法怎么变成信号、为什么大多数"发现"是假的、成本如何决定生死。每篇都用本仓库真实跑过、穿过 [`run_experiment`](../guides/run-an-experiment.md) 闸门的实验做案例。

## 为什么要读这套

本仓库的 ledger 已记了 500+ 次诚实实验(2026-10 镜像 `research/ledger_snapshot.parquet`:533 行 / 150 个 family,515 REJECT),**几乎全部 REJECT**。这不是失败 —— 这是一张昂贵的、真实的地图:它告诉你 alpha 在哪、不在哪,以及**为什么**。下面这几篇就是把那张地图背后的"为什么"讲清楚,让你读完能像一个 quant 研究员那样思考。

## 推荐阅读顺序

按这个顺序读,从"为什么有 edge"到"为什么大多数 edge 是假的或赚不到":

1. **[alpha 从哪来,又为什么消失](where-alpha-comes-from.md)** —— 最底层的心智模型。每个持续收益背后都有人在亏钱(风险溢价 / 行为偏差 / 结构性);说不出谁亏、为什么一直亏,你的 alpha 就是假的。以及 edge 为什么会被套利、被拥挤、被发表、被成本侵蚀掉。**先读这篇,它框住一切。**
2. **[策略风格的光谱:每种手段到底在赌什么](strategy-styles.md)** —— 动量 / 反转 / 价值 / 质量 / carry / 统计套利 / 事件驱动 / 微结构,八种风格各在赌什么、谁在另一边亏、什么周期、什么 regime、多拥挤。理解"动量 vs 反转其实是周期尺度问题"、"carry 和卖保险是同一个灵魂"。
3. **[从想法到信号:横截面、时序,与信号工程](signal-engineering.md)** —— 一个原始想法怎么变成可交易信号:因果性、横截面标准化、中性化、权重;横截面 vs 时序两条根本轴线;单因子 vs 组合(为什么 naive 等权会稀释、聪明加权会过拟合)。
4. **[交易成本与价格的真相](costs-and-prices.md)** —— 价格不只是 close(复权、隔夜/日内、量);买卖价差、Corwin-Schultz 估计、TAQ 金标准、市场冲击、换手率;**为什么短周期信号死在成本墙上** —— 一个毛 Sharpe +1.18 的信号怎么扣成本后变负。
5. **[慢定方向 + 快做日内:多时间尺度策略怎么分层](slow-fast-layering.md)** —— "慢定方向、快做日内"的三种含义(只执行 / 各跑各的 / 围栏内日内 alpha)、顶级机构三层架构、资金体量怎么决定快信号当 alpha 还是当执行择时(arXiv 多信号最优交易文献),以及小资金该怎么挂日内层(方向围栏 + 把防偷看标准拉到比慢策略严三倍)。
6. **[参数、超参与过拟合的边界](parameters-and-hyperopt.md)** —— 拿 freqtrade hyperopt 当靶子讲为什么"扫到峰值"是过拟合机器:试 $N$ 次的期望最大 Sharpe 怎么抬高门槛、DSR 怎么为整个搜索付费;真 edge 是参数曲面上的宽平台、孤峰是运气。
7. **[因子、风险,与只押特异赌注](factor-risk-and-idiosyncratic-alpha.md)** —— 顶级对冲基金真正在做的事:把收益拆成因子(系统性)+ 特异(选股),**只押后者**。因子风险模型 `r=Bf+e`、中性化(`B'w=0`)、PnL 归因(赚的是因子还是选股)、按去相关合成弱信号、瞬态因子、容量/衰减——用本仓库的 F1–F5 机器和端到端实测讲清"因子暴露是风险不是 alpha"。

8. **[qlib 挖矿实验室与首轮诚实结果](qlib-alpha-lab.md)** —— 自动化因子挖矿的完整落地:隔离的 qlib 实验室海量提出候选,我们的门禁处决。首轮 24 个候选,波动率家族三窗口全部存活(L/S 净 Sharpe 0.71–0.82),但为 31 次尝试付费后 P(real)=0.74 < 0.95 —— 在 74 只的宽度上被 Deflated Sharpe 诚实拒绝,IR = IC×√Breadth 指向 fornax 千名面板。**前面几篇讲的纪律,这一篇是它们在真实数据上跑通的样子。**
9. **[统一因子目录(九源两千因子)](factor-catalog.md)** —— 仓库所有因子源(生成器/公共 zoo/qlib 表达式/tsfresh/网络种子/手写研究轮)归一成一张带出处、许可证、风格标签与闸门判决的总表,web 控制台可全量浏览;两条 battery 管线把"清单"变"判决",每一铲都有归档。
10. **[高维因子择时:收缩纪律与维度×样本律](high-dim-factor-timing.md)** —— Nagel(2025)完整复现 + 跨四市场检验 + 42 回测维度受控实验:择时溢价 = 高维 × 长样本的联合产物(40 年窗口 +0.48,13 年窗口高维反而 −0.33);fornax CN 个股横截面终局判决 REJECT(维度给足、信号不可识别),全天候能力落地 `quant.factortiming.allweather`(λ 三态仪表盘 + 可部署目标书);λ 翻转率单向哨兵、RP 壳的 Sortino 翻案、以及独立审查循环抓住"半本书记账"真 bug 的方法论案例。
11. **[OpenBB 接入数据仓库](openbb-integration.md)** —— OpenBB ODP = 采集 facade + 发现面,不是第二 warehouse;模态×市场矩阵、data contract、`OpenBBSource` 缝、晋升式 `raw/openbb` 管道(epic `qs-p45` 已合)、API key 申请清单。

## 读完你会掌握的核心心智模型

- **没有免费的钱**:edge = 有人付你风险补偿 / 有人系统性犯错 / 有人被迫交易。
- **好看的样本内 Sharpe ≠ 能赚钱**:要同时过样本外、Deflated Sharpe(多重检验)、真实成本、容量四关。
- **越流动越拥挤越贫瘠**:大盘静态因子被翻烂;真 edge 藏在更难的数据 / 更冷的标的 / 更难交易的周期里。
- **成本是生死线**:信号周期短于交易成本周期,净收益必负。

配套的工程参考见 [策略家族图谱](../reference/strategy-families.md)、[指标](../reference/metrics.md)、[验证方法论](../reference/validation-methodology.md)、[为什么回测会撒谎](../concepts/why-backtests-lie.md)。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [入职](../engineer/index.md) · [首页](../index.md) |
| 下游 | [策略风格光谱](strategy-styles.md) · [alpha 从哪来](where-alpha-comes-from.md) |
| 同域 | [策略家族图谱](../reference/strategy-families.md) · [想法库](../ideas/index.md) |
| ADR / concepts | [为什么回测会撒谎](../concepts/why-backtests-lie.md) · [交易 101](../concepts/trading-101.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [跑一个实验](../guides/run-an-experiment.md) · [playbook](../playbook.md)
- **源码:** [`experiment/harness.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/experiment/harness.py) · [`experiment/gates.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/experiment/gates.py)
