# Alpha-Jungle:让 LLM 挖公式因子(AAAI2026)

## 一句话

让大语言模型（LLM）像量化研究员一样"提出一条选股公式"，再用蒙特卡洛树搜索（MCTS）不断挑更有潜力的方向去改，用回测分数当反馈——把"人写公式、机器筛"变成"AI 提假设、回测验证"。

## 背后的知识点（从零讲）

- **公式因子（formulaic alpha）**：一条把价格/成交量算成"打分"的数学式子，比如"5 日均价减 20 日均价"（短期比长期强 = 看涨）。给每只股票算一个分，分高的买、分低的卖。
- **算子（operator）**：搭公式的积木。`Ma(x,20)`=20 日移动平均，`Std(x,25)`=25 日滚动标准差，`Pct(x,20)`=20 日涨跌幅，`Zscore`=标准化。全都**只用过去数据**（严格因果），不偷看未来。
- **MCTS**：一种"下棋式"的搜索——把每条公式当搜索树上的一个节点，优先展开"看起来更有前途"的分支，而不是盲目穷举。
- **Frequent Subtree Avoidance（FSA）**：论文的小发明——统计哪些子结构（比如 `Pct(close,t)`）被反复生成，然后禁止模型再拼这些"套路"，逼它探索更多样的公式。

## 为什么它可能有效？谁在另一边亏钱？

这不是一个"策略"，而是一台**找策略的机器**。它想赢的不是某个对手盘，而是**传统自动化挖因子方法**（遗传规划 GP、强化学习 AlphaGen）：那些方法要么搜索效率低（几十万次才收敛），要么挖出的公式是黑箱、没有投资逻辑。论文声称：接上 LLM 的金融先验后，同样的"搜索预算"能挖到预测力（IC/RankIC）更高、而且**人能看懂**的公式。经济故事在"可解释性 + 搜索效率"，不在某个具体因子。

## 怎么把它变成一个信号？

两半：**生成器**（LLM 吐一条公式字符串 → MCTS 选方向 → 回测打分 → LLM 针对弱点改）和**评估器**（把公式字符串真的算成因子面板，才能回测）。生成器贵（GPT-4.1 单次跑 \$7–\$74），且论文**没放开源代码**。我们部署的是**评估器 + 算子 DSL**（`quant.alpha.alpha_jungle`）：任何 LLM（或人）产出的公式字符串，经 AST 安全闸校验（只准白名单算子、声明字段、`+ - * /`，禁属性/下标/语句，所以前视根本无法表达）后算成 `(日期 × 股票)` 因子面板，直接进 `panel_signal → run_experiment` 门禁。

## 有什么坑？

- **regime 迁移**：论文在**中国 A 股中小盘**（沪深300/1000）上挖的因子，未必在别的市场有效。因子是被"挖"来拟合某个市场结构的，换池子可能直接失效。
- **数据依赖**：好几条公式重度用 `vwap`（成交量加权均价）；裸 OHLCV 没有，我们用典型价 `(H+L+C)/3` 代理，和真实 vwap 有偏差。
- **多重检验**：一台挖因子机器会生成成千上万条候选，不给整场搜索按 [DSR](../concepts/why-backtests-lie.md) 付费的话，"最好那条"几乎必然是过拟合。我们的门禁对整批种子按 `n_trials` 惩罚。

## 我们实测的结果

论文的六条"Effective Alpha Repository"种子公式，逐字复现进 `ALPHA_JUNGLE_SEEDS`，全部过我们的门禁——在 **74 只美股大盘**（离线 baseline cache，2010–2024，off-fornax 读不到 A 股面板）上：

| 种子 | verdict | Sharpe | rankIC |
|---|---|---|---|
| `aj_vwap_disloc` `Std(close-vwap,25)/Std(vwap,40)` | ❌ REJECT | −0.17 | +0.003 |
| `aj_pv_mom_skew` `Ma(Pct(close,20)*Pct(volume,20),15)+Skew(close-vwap,30)` | ❌ REJECT | +0.01 | +0.001 |
| `aj_pv_mom_norm` `Ma(Pct(close,10)*Pct(volume,10),10)/Std(Pct(close,10),15)` | ❌ REJECT | −0.11 | −0.005 |
| `aj_ret_relvol` `Pct(close,20)*Ma(volume,30)/volume` | ❌ REJECT | −0.20 | −0.004 |
| `aj_vwapvol_relvol` `Std(Pct(vwap,20),25)/Sum(volume,40)/volume` | ❌ REJECT | −0.38 | +0.004 |
| `aj_vwapgap_z` `Zscore(Ma(close-vwap,30)/Std(close,30),30)` | ❌ REJECT | −0.38 | −0.001 |

**六条全 REJECT，|rankIC|≈0（±0.005）**，对比论文在 CSI1000 上报的 ~0.05。结论诚实且在预期内：**中国中小盘挖出的 alpha 不迁移到美股大盘**——这是一次跨 regime 检验，不是复现论文的 CN 数字。真正可复用的产出是**评估器 + 算子 DSL**：把论文的范式（LLM 吐公式字符串 → 我们评估 + 门禁）落成了可复用的基础设施；论文的 MCTS/LLM 生成器（需接 LLM、成本敏感）留作 backlog。要真正复现论文效果，需在 fornax 上对 CSI1000 面板跑同一批种子。

脚本 `research/alpha_jungle_e2e.py`，ledger `aj_*`；模块 `quant.alpha.alpha_jungle`（复用 [`quant.alpha.operators`](../reference/strategy-families.md) 算子基座）。来源：Shi et al., *Navigating the Alpha Jungle: An LLM-Powered MCTS Framework for Formulaic Alpha Factor Mining*, AAAI2026, [arXiv:2505.11122](https://arxiv.org/abs/2505.11122)。

## 延伸

- [为什么回测会骗你](../concepts/why-backtests-lie.md)（多重检验 / DSR）
- [死亡地图：静态单因子几乎全死](../research-log.md)——本条又是一例
- 术语：[术语表](../reference/glossary.md)
