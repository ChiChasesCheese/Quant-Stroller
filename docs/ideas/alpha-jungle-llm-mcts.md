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

两半：**生成器**（LLM 吐一条公式字符串 → MCTS 选方向 → 回测打分 → LLM 针对弱点改）和**评估器**（把公式字符串真的算成因子面板，才能回测）。生成器贵（GPT-4.1 单次跑 \$7–\$74），且论文**没放开源代码**。我们部署的是**评估器 + 算子 DSL**（`quant.alpha.jungle`）：任何 LLM（或人）产出的公式字符串，经 AST 安全闸校验（只准白名单算子、声明字段、`+ - * /`，禁属性/下标/语句，所以前视根本无法表达）后算成 `(日期 × 股票)` 因子面板，直接进 `panel_signal → run_experiment` 门禁。

## 有什么坑？

- **regime 迁移**：论文在**中国 A 股中小盘**（沪深300/1000）上挖的因子，未必在别的市场有效。因子是被"挖"来拟合某个市场结构的，换池子可能直接失效。
- **数据依赖**：好几条公式重度用 `vwap`（成交量加权均价）；裸 OHLCV 没有，我们用典型价 `(H+L+C)/3` 代理，和真实 vwap 有偏差。
- **多重检验**：一台挖因子机器会生成成千上万条候选，不给整场搜索按 [DSR](../concepts/why-backtests-lie.md) 付费的话，"最好那条"几乎必然是过拟合。我们的门禁对整批种子按 `n_trials` 惩罚。

## 我们实测的结果

分三段,**全部 REJECT** —— 但每一段都比上一段更有信息量。

### ① 论文六条种子 → 美股大盘:不迁移

论文「Effective Alpha Repository」图里的六条公式,逐字复现进 `ALPHA_JUNGLE_SEEDS`,在 74 只美股大盘
(2010–2024)上过门禁:**\|rankIC\|≈0.003、Sharpe≈0,全 REJECT**。中国中小盘挖的 alpha 不迁移到美股大盘。

### ② 同六条 → 回论文自己的市场:信号是真的,但不能直接交易

回到 fornax 上的 A 股(hs300+zz1000,3307 名 × 5138 日,**真 vwap**):

| 种子 | verdict | Sharpe | rankIC |
|---|---|---|---|
| `aj_vwap_disloc` | | −0.14 | **−0.0413** |
| `aj_pv_mom_skew` | | −0.16 | **−0.0360** |
| `aj_pv_mom_norm` | | −0.21 | **−0.0456** |
| `aj_ret_relvol` | | −0.11 | **−0.0385** |
| `aj_vwapvol_relvol` | | +0.21 | +0.0313 |
| `aj_vwapgap_z` | | −0.13 | −0.0118 |

\|rankIC\| 从美股的 0.003 跳到 **0.012–0.046** —— 和论文报的 ~0.05 **同一量级**。信号在 A 股是真的。
但**六条里四条 IC 为负**。这不是 bug:**论文的 IC 表是把 alpha 喂进 LightGBM/MLP 之后、模型输出的 IC**,
模型自己会学符号。所以原始公式的符号是任意的 —— 它们是**特征**,不是可直接方向性交易的 book。
(这条发现直接决定了我们挖矿器的 effectiveness 用 \|rankIC\| 而非带符号 IC:用带符号的会把最好的特征扔掉。)

### ③ 自建 LLM+MCTS 挖矿器真跑 CN:它挖出了 size 因子

150 条搜索 × 2 臂(FSA 开/关),挖出的 top 条 **\|rankIC\| 0.043–0.049 —— 就是论文量级**。
**但 10 条全 REJECT**(Sharpe −0.09~+0.32;修正轮重跑后主账 `ajmine_*` 现存 10 行为 −0.09~+0.21)。原因是我们让 **DSR 按 `n_trials=150` 整场搜索付账** ——
论文搜 1000–3000 条只报最好的那条,从不付这笔账。

**关键发现:挖矿器挖出来的是 size / 流动性代理换了身公式的皮。**

| 挖出的公式 | 它其实是什么 | rankIC |
|---|---|---|
| `(Ma(volume,10)) * Max(close,20)` | **成交量 × 价格 = 成交额/市值** | **−0.048** |
| `Pct(open, 15)` | 15 日反转 | −0.043 |
| `(Diff(high,20)) / Delay(close,20)` | ≈ 20 日收益率 | −0.049 |
| `Ma(vwap,10) - Std(volume,15)` | 量纲未对齐,横截面被 volume 主导 | +0.048 |

负号 = 小市值/低成交额跑赢 = **A 股 size 溢价**。两臂**各自独立**收敛到同一处,
正好**独立佐证**了[研究总账](../research-log.md)里那条「zz1000 归因判决:微盘 sleeve = 纯 size 赌注」。
\|IC\|≈0.045 却 Sharpe≈0,是「IC 是真的、但它是已知风险溢价、扣成本后不剩东西」的典型签名。

**修正轮(同日,两个缺陷都修掉重跑)**:
① admission 地板改为 **IC t 统计量 ≥3(AR(1)/Kish 有效样本量修正)** — 21 日重叠收益令朴素 t 夸大 ~4.6×,
修正后 150 条里过闸的从 100 条降到 **39/40 条**,「有效」第一次真的意味着「与噪声可区分」;
② 消融观测量改为论文 Figure 5 的**累计 admission 曲线**(不再看被 capacity 封顶的最终库大小)。
**修正后的消融结论:两臂曲线几乎重合(39 vs 40,最大差 3 条)— 对没有套路的随机变异 proposer,FSA 无增益。**
这是诚实的零结果,且解读顺理成章:FSA 的价值是把 **LLM** 从自己的 cliché 里赶出来,变异 proposer 没有 cliché。
验证论文「FSA 对 LLM 有增益」的主张需要 LLM 臂真跑(≥150 次调用;OpenRouter 免费档日限 ~50,
deepseek-chat 约 \$0.05/150 次)。挖矿产出不变:top 条仍是反转/size/流动性代理,全 REJECT。

**架构收尾**:挖矿器已接入仓库的 vault seam(`jungle/persist.py`)— 每个幸存者以
`FactorMeta.extra["n_candidates"]` **随身携带**整场搜索的多重检验账单,`gate_vault_factor`
从产物读回 n_trials 并用 `sign(rank_ic)` 定方向。诚实性从「有人把 --iterations 打对了」变成结构性质。

**正面检验(组合闸,apples-to-apples)**:单条公式全 REJECT 还不算检验完论文 —
论文从不交易单条,而是把整库喂进 LightGBM/MLP 报组合信号。把 39 条 zoo 喂进因果 walk-forward
`rolling_ridge`(alpha_zoo_e2e 超参原封不动,embargo=20)后:组合 rank-IC **+0.0438(= 论文量级)**,
但 IC-IR 仅 **0.31**(论文报 1.2+),门禁 Sharpe +0.20、**DSR 0.021 << 0.95 → REJECT** —
且这是在 zoo 按全样本 IC 选入(向上泄漏)对它**有利**时的 REJECT,结论安全。
组合救不了它的原因和单条一样:39 个特征全在同一根轴上(size/流动性/反转),
组合制造不出 breadth — 论文的 IR 1.2 依赖跨 alpha 分散,而这里没有可分散的东西。
脚本 `research/alpha_jungle_ensemble_e2e.py`,ledger `ajens_zoo_cn`。

**可视化报告**:`research/alpha_jungle_report.html`(三图:种子跨市场 IC / 挖矿产出 IC-Sharpe 散点 /
FSA 消融曲线,亮暗双模式,悬停可读全部数字)。

脚本 `research/alpha_jungle_e2e.py`(种子)、`research/alpha_jungle_mine_e2e.py`(挖矿),
ledger `aj_*` / `ajmine_*`;模块 `quant.alpha.jungle`(写作时 102 测试,2026-10 连同 crossmodal/autoloop 约 150 条;`Proposer` 是 seam:
离线 `MutationProposer` / `ClaudeProposer` / `OpenAICompatProposer`)。
来源:Shi et al., *Navigating the Alpha Jungle*, AAAI2026, [arXiv:2505.11122](https://arxiv.org/abs/2505.11122)。

### ④ 无人值守闭环(G2.2 / qs-1yp.4)

挖矿器与闸门之间原先仍要人工 CLI。`quant.experiment.jungle_autoloop.run_autoloop` 补上 cron
友好的一轮:`proposer → run_queue → ledger → REJECT 变异再提`。`n_trials` = 本轮
campaign 规模;`--dry-run` 只规划不落账;搜索分永不冒充判决。入口:

```bash
uv run quant jungle-autoloop --dry-run --batch-size 3
```

## 延伸

- [为什么回测会骗你](../concepts/why-backtests-lie.md)（多重检验 / DSR）
- [死亡地图：静态单因子几乎全死](../research-log.md)——本条又是一例
- 术语：[术语表](../reference/glossary.md)

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [想法库总览](index.md) · [catalog 总览](../catalog/index.md) |
| 下游 | [研究总账](../research-log.md) · [跑一个实验](../guides/run-an-experiment.md) |
| 同域 | [策略家族图谱](../reference/strategy-families.md) · [playbook](../playbook.md) |
| ADR / concepts | [为什么回测会撒谎](../concepts/why-backtests-lie.md) · [多重检验](../concepts/multiple-testing.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [给 AI Agent](../for-agents.md) · 模板 [`_template.md`](_template.md)
- **证据:** 页内 ledger / `research/` 笔记链接;闸门见 [`experiment/gates.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/experiment/gates.py)
