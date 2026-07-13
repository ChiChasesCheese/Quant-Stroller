# 影子差分测试:裁判与裁判的影子

> 2026-07-12 · 一个 session 从「我们要不要直接用现成回测库」这个问题出发,最后交付了
> 一套差分测试台、抓到并修掉了闸门本体里一个会放行假 alpha 的静默缺陷。这一页把
> 目标、判决矩阵、架构、实战结果和之后的开发流程沉淀成 canonical 知识。
> 代码:`src/quant/backtest/{differential.py,fixtures.py,engine.py,vectorbt_engine.py}`;
> 设计 spec:`docs/superpowers/specs/2026-07-12-shadow-differential-test-design.md`(代码路径引用);PR #214。

## 这个 session 的目标(问题是怎么来的)

起点是一个非常合理的质疑:**我们手写的 `VectorEngine` 只有 ~80 行 pandas,而 vectorbt
是被海量用户跑过的成熟库——手写的凭什么可信?能不能"薄薄一层",把大部分组件外包给库?**

调研(`research/backtest_framework_landscape.md`)给出的答案分两半:

- **架构方向是对的**:「向量化研究闸(找 edge)+ 事件驱动执行闸(验撮合)」是业界公认
  范式,收敛后的双引擎(VectorEngine + NautilusEngine)不用推倒。
- **但"引擎实现的正确性置信度",库确实更高**——手写 80 行在停牌/NaN/对齐这类边界情况上,
  没有海量用户帮你踩坑。这个短板是真的。

于是本 session 的目标定为:**不替换引擎,而是把 vectorbt 引入为"影子"——用差分对比持续
交叉验证手写引擎,把库的置信度"借"过来,同时保住闸门的白盒与自主。**

## 判决矩阵:什么能外包,什么必须手写

这是 landscape 调研的核心结论,也是之后所有"要不要用库"讨论的锚点:

| 能力 | 判决 | 理由 |
|---|---|---|
| 向量化模拟(weights→equity) | **可外包置信度**(影子差分) | vectorbt 等库经海量验证;但见下文"为什么不直接换" |
| CV 切分器(purged/embargo/CPCV) | 可评估外包(skfolio 候选) | BSD 开源、sklearn 生态;切分正确性可买 |
| **F1–F5 风险层** | **必须手写** | 没有任何回测库提供因子暴露/归因/容量/衰减——这是业务逻辑,不是引擎 |
| DSR / PBO 裁决 | 必须手写(几十行公式) | 换来可审计 + 零锁定 + 与 ledger 累计 n_trials 的定制记账 |
| cost_profile / MarketStructure / ledger / vault / book | 必须手写 | 同上:领域集成 + 诚实漏斗,库没有同类物 |
| 执行真实性(fills/滑点) | **已在用库**(NautilusTrader) | 这层从没造轮子 |

一个常见误解要在此钉死:**引入 vectorbt 不是为了替 F1–F5**。vectorbt 是撮合模拟器,
不做风险归因;F1–F5 属于"没有库可替"的那一类,永远手写。vectorbt 买的只有一样东西:
**给手写引擎当影子裁判**(外加将来可能的 sweep 提速)。

## 架构:两个 seam + 引擎无关的差分台

着手实现时先撞上一个**契约裂缝**(这本身就是差分工作的第一个发现):`VectorEngine`
只有研究闸契约 `oos_returns(signal_fn, bundle, …)`(purged/embargo walk-forward),
而 shadow 引擎实现的是单趟模拟 `run(signal, bars)`——两个引擎根本不共享契约,差分无从谈起。
解法是把框架里**本来就存在但没显式化的两个 seam** 分开:

| seam | 契约 | 用途 | 谁实现 |
|---|---|---|---|
| 研究闸 `BacktestEngine` | `oos_returns(...)` | walk-forward + 喂 gates(DSR/PBO) | `VectorEngine` |
| 单趟模拟 `SimEngine`(新显式化) | `run(signal, bars) -> BacktestResult` | 权重→净值,纯模拟 | `VectorEngine.run` + `VectorbtEngine` |

差分只在 `SimEngine` 上做——那才是 apples-to-apples 的对比面。三个模块严格解耦:

- **`fixtures.py`** —— `universal_fixtures()`:六个分歧维度的确定性合成案例
  (long_only / long_short / all_flat / high_turnover / **halt_gap** / intraday_freq),
  strategy-agnostic(不许偏袒某类策略——呼应"框架为不同策略负责")、固定种子、零网络。
- **`differential.py`** —— `differential_compare(engines, fixtures, tol)`:每个 fixture
  过每个引擎,比六个 scale-invariant 指标,分歧带归因(哪个指标/差多少/哪些引擎)。
  **harness 只认 `run` 契约、duck-type 读 fixture,不 import 任何具体引擎**:加新引擎 =
  dict 里加一行,加新场景 = 注册一个 fixture,harness 永远零改。
- **`vectorbt_engine.py`** —— 影子本尊,optional `[vectorbt]` extra + lazy import 守卫,
  主 suite skip-if-absent。

容差 `tol=1e-2` 定在实现噪声地板之上(两个独立实现在浮点/年化细节上必有 ~1e-3 级抖动,
实测干净数据 sortino gap ≤ 8e-3)——把真发现从 float 噪声里择出来。

## 实战结果:第一跑就抓到闸门本体的缺陷

首跑差分:**6 个 fixture 里 5 个一致,唯一实质分歧在 `halt_gap`**(sharpe gap 0.47)。
逐 bar 诊断的判决:**是我们手写引擎的记账缺陷,vectorbt 是对的**——

1. **复牌跳空被静默吞掉**:停牌窗后复牌价 94.10→88.07(−6.4%),`pct_change` 跨 NaN 在
   复牌 bar 产 NaN → `fillna(0)`。持仓穿越停牌的策略在我们引擎里**假装没亏**——正是会
   放行假 alpha 的那种静默偏袒。
2. **对不可成交的 bar 收费**:停牌期间信号翻仓,引擎照收 turnover 费(vectorbt 正确地
   跳过不可成交订单、净值冻结)。

修复(TDD 先红后绿)分两步、两种语义,边界划得很细:

- **单标的 `run`**(停牌语义):停牌期冻结持仓权重(不成交、不收费)+ 复牌 bar 记自
  最后可交易 close 的完整 gap。修后差分 **6/6 一致**(halt gap 0.47 → 5.4e-4)。
- **研究闸 `oos_returns`**(panel 语义,同型缺陷同轮修复):returns 改 gap-aware
  (`ffill().pct_change()`,复牌 gap 入账;稠密 panel 逐位不变),但**权重执行语义刻意
  不动**——panel 上 NaN 可能是 **PIT 指数退出(股票仍在交易!)**,退出成交与费必须保留,
  守卫测试钉死。停牌冻结只属单标的语境(单名才能断言"不可交易")。
- **复现性证据**(碰研究闸的硬要求):golden e2e 九个路标 digest 逐位不变(历史 ledger
  数字无恙)、全量 1517 tests 通过、差分仍 6/6。收据冻结在
  `research/shadow_differential_compare.json`。

顺带钉死一条**版本边界**:在 repo 的 pandas 2.3 pin 下,`uv.lock` 把 `[vectorbt]` 解析为
**vectorbt 1.0.0 + pandas 2.3.3(主 env 可装)**;裸 `pip install` 会抓 1.1.0 并强拉
pandas 3.0.3(破坏主 suite ~18 测试)。lock 钉 1.0.0 守住天花板,pandas-3 迁移完成前不越顶
——且差分数字在 1.0.0/1.1.0 双跑逐位一致,发现跨版本稳健。

## 之后的开发流程:按能力类别分流,不是所有东西都双写

**类别一:业务逻辑/诚实漏斗**(F1–F5、gates、ledger、cost_profile、MarketStructure)
→ 照旧手写 + TDD。没有"和 vectorbt 一起过一份数据"这个环节——vectorbt 根本没有同功能,
差分无从谈起。这是我们的 IP,唯一的验证手段就是自己的测试纪律。

**类别二:模拟域的新能力**(新的成交时点、新市场约束进模拟、新频率)→ 走差分流程,但很轻:

1. 在我们的薄引擎上实现(手写,几十行);
2. 往 `universal_fixtures()` 加一个覆盖新维度的 fixture(一行注册);
3. `differential_compare` 自动把新 fixture 过两个引擎——harness 引擎无关,零改动;
4. 分歧出现 → 逐 bar 根因、**按证据裁决**(不是"vectorbt 说了算")。

这不是"每个工具写两份"——vectorbt 那一份已经存在(它是通用模拟器),我们只是把它当
**免费的对照组**。增量成本 ≈ 一个 fixture。

## 为什么不直接用 vectorbt 当主引擎?

五个硬理由,按重要性排:

1. **研究闸的核心 vectorbt 没有。** `oos_returns` 是 purged/embargo walk-forward + 喂
   gates——vectorbt 开源版没有 purged-CV(那是付费闭源 PRO 的 Splitter)。就算换,也只能
   换掉最薄的"weights→equity"一层,闸门骨架还是我们的。
2. **受托级审计性。** 闸门为所有策略的真金白银背书:80 行 pandas 每一行都能读懂、能审计;
   vectorbt 是 numba 编译的大库,出了问题你在黑盒里根因。对"卖点是诚实"的 propshop,
   闸门本体必须白盒。
3. **版本天花板是真实的。** 我们被 pandas 2.3 pin 锁在 vectorbt 1.0.0;1.1.0 强拉 pandas 3
   (破坏主 suite ~18 测试)。把 canonical 闸门建在升级路径被堵的依赖上,是把命脉交给别人
   的发版节奏。影子角色则无所谓——落后半步的对照组照样能抓 bug。
4. **vectorbt 自己也不是神谕。** 它的提交历史里同样在持续修 NaN 处理 bug。这次停牌判决
   它对,靠的是逐 bar 证据,不是权威;下次分歧完全可能是它错。直接采用 = 把它的 bug
   无条件继承进闸门。
5. **成本口径必须 single-source。** fee 要和 `cost_profile` 三档、A股印花税对齐——用
   vectorbt 得把它的成本模型硬掰成我们的口径,薄引擎反而更直接。

## 但"替换"这扇门刻意留着

本票的非目标写的是"**不替换 VectorEngine——那是本台通过后的后续决策**"。差分台持续积累
的收据(6/6 一致、每次分歧的裁决记录)恰好就是将来做这个决策的证据:若长期逐位一致、
pandas-3 迁移完成解锁新版本、且 sweep 速度成为瓶颈,那时用 vectorbt 换掉模拟层就是一个
**有数据支撑的决定,而不是信仰**。现在的架构(`SimEngine` seam + 引擎无关 harness)已经
把换的成本降到"dict 里改一行"。

**一句话:手写的是"裁判",vectorbt 是"裁判的影子"——影子免费、可换、可落后半步;裁判
必须白盒、零锁定、口径自主。哪天证据显示影子比裁判更可靠,seam 让我们随时换——但那要靠
差分收据说话。**

## 这一页背后的世界观(为什么这件事值得一个 session)

这个仓库的产品不是某个策略,而是**框架本身——一台为所有策略负责的诚实机器**(见
[领域全景](../concepts/domain-model.md))。框架用同一套机器审判许多策略,所以一个框架
bug 不是"一次答错",而是系统性的背叛:它污染这台机器给出过的每一个裁决。停牌记账缺陷
恰好演示了这一点——任何持仓穿越停牌的策略,在旧引擎下都被"免除"了复牌亏损。

差分测试台就是这台诚实机器**交叉验证自己**的机制:分歧处 = 发现,逐 bar 证据 = 裁决,
收据 = 记忆。它的第一跑就兑现了全部三样。

## 相关阅读

- [回测为什么会骗你](../concepts/why-backtests-lie.md) —— 闸门体系为何存在
- [多重检验与 DSR](../concepts/multiple-testing.md) —— 必须手写的那部分统计闸
- [交易成本与价格的真相](costs-and-prices.md) —— 成本口径 single-source 的原因
- [因子、风险,与只押特异赌注](factor-risk-and-idiosyncratic-alpha.md) —— F1–F5 是什么(vectorbt 替不了的那块)
