# 回测/验证层视角的视频情报蒸馏(backtest-layer)

- **日期**:2026-07-10
- **输入**:`research/video_scout/data/catalog.csv`(4,139 条,15 频道)、
  `data/transcripts/*.txt`(17 条已采转录)、五频道调研文档(`kevin_davey.md` 等)、
  `src/quant/experiment/`(gates/overfitting/stats/splits/incubation/causal_audit/
  book_e2e/promotion/reconcile)、`research/backlog/experiment.md`。
- **问题域**:过拟合防御(purged-CV/DSR/PBO vs walk-forward/incubation/Monte-Carlo)、
  多重检验记账、成本建模、OOS 纪律、市场结构约束、验证工作流。
- **前提**:incubation 第三闸已于 2026-07-10 落地(`src/quant/experiment/incubation.py`,
  `deployable = confirmed AND incubation.passed`),本文一切建议**不重复**该方向。

---

## 1. 回测/验证层相关视频清单(≥20 条)

按「验证方法论子域」分组;`频道 | 标题 | 为什么相关`。视频 ID 供后续转录用。

### 过拟合与多重检验

| 频道 | 标题(ID) | 为什么相关 |
|---|---|---|
| quantopian | Quantopian Lecture Series: Overfitting(`KNCgvjyKrcw`, 18min, 8.8k) | Lecture Series 里验证层的总纲讲座,与我们 DSR/PBO 闸对表的基准教材 |
| quantopian | Lecture Series: p-Hacking and Multiple Comparisons Bias(`YiDfbYtgUPc`, 34min) | 多重检验记账的教科书版;我们已代码化为累计-N DSR + Harvey-Liu haircut |
| quantopian | "Optimizing Trading Strategies without Overfitting" — Ernest Chan, QuantCon 2018(`UD92QBqA8Eo`, 46min, **67k**) | 频道播放头部;Chan 的替代方案(合成路径验证、参数约简)与我们闸门互补 |
| quantopian | Enhancing Statistical Significance of Backtests — Ernest Chan, QuantCon 2017(`OxNcA6RO_ZE`, 47min, 9.2k) | 同上前作,主打样本量不足时的显著性增强(合成数据/重采样) |
| quantopian | Lecture Series: Instability of Parameters(`2pbu3_6lF40`, 16min, 14k) | 参数随窗口漂移 = 我们缺失的「参数高原/滚动稳定性」检验的理论出处 |
| quantopian | Lecture Series: This Time You're More Wrong(`b6mmKu7ilNc`, 53min) | 模型误设 + 体制变化下回测失效;对应我们 regime-coverage 审计维度 |
| quantopian | Lecture Series: Dangers of Model Misspecification(`t4peS8Ak-sY`, 28min) | 同域:误设模型在 IS 表现好、OOS 崩;是 CPCV 路径分布要暴露的东西 |
| quantinsti | What is the risk of overfitting a single asset Time Series? — Ernest Chan(`S5Qk8WJjehQ`, 3min) | 单标的时序过拟合(Davey 场景)与横截面过拟合的差别,直接对应我们两类实验 |
| quantminds | Robustification of models — J.D. Opdyke 访谈(`_pVKHvWzqQE`, 18min) | 模型稳健化的业界视角(Opdyke 是稳健统计量产出者) |
| hudson_thames | Bagging and Boosting in Financial Machine Learning(见 catalog) | 金融 ML 的方差控制;若 ML labeling 线开启为前置知识 |

### Walk-forward / OOS 纪律 / incubation(Davey 系)

| 频道 | 标题(ID) | 为什么相关 |
|---|---|---|
| kevin_davey | Algo Trading - Walkforward Testing(`4FBUZNGCf1E`, 25min, 8.5k) | 频道最重方法论;滚动参数重估是我们 purged-CV 一次性拟合没有的维度 |
| kevin_davey | Algo Trading Manual Walkforward Example(`A5izhMLirBE`, 8.2k) | 手动 WF 逐步演示,流程可直接翻译成 harness 的滚动重估模式 spec |
| kevin_davey | Walkforward How To — Manual WFP vs MultiWalk Comparison(`oTnsNcDXOyw`) | 多起点 WF(multi-walk)≈ 我们 CPCV「路径分布」思想的手工版,互证 |
| kevin_davey | Why Walkforward Testing is a Must(`zVN7PxW1GWk`)/ Why Should You Walkforward Test?(`Tw5dw2JXrWI`) | WF 的动机论:回答「这组参数半年后还灵吗」 |
| kevin_davey | Why Trading Strategy Optimization No Longer Works(`ZYmxCzwNsSU`, 2.2k) | 粗网格 + 参数高原(plateau not peak)主张 = DSR trials 惩罚的手工版 |
| kevin_davey | 5 Algo Trading Backtest "Back Breakers"(`tNWdJeHRZNE`, 28min) | 回测失效五大原因清单(滑点/限价成交/数据/过拟合/仓位),做我们闸门盘点的外部 checklist |
| kevin_davey | Algo Trading - 3 Steps After Backtesting(`wIVynB0xld8`) | incubation 的原始出处(已落地,列此仅为溯源) |
| kevin_davey | Algo Trading - Do Slippage & Commissions Even Matter?(见 catalog) | 期货 tick 级固定 $/合约滑点 vs 我们 bps 模型的粒度差 |
| top_traders_unplugged | Backtesting Can't Predict The Future — Systematic Investor 310(`wRp9XBjCdO0`, 64min) | 机构 CTA 视角的「回测谦逊」:回测→仓位刻度而非预测,呼应我们 macro 层结论 |
| chat_with_traders | How to develop robust trading systems — Nick Radge(`76ppCyIklvk`) | 从业者版稳健性流程(多市场存活、简单规则),与 Davey 跨市场检验同宗 |

### purged-CV / labeling / López de Prado 系(hudson_thames)

| 频道 | 标题(ID) | 为什么相关 |
|---|---|---|
| hudson_thames | Cross-Validation in Finance and Backtesting(`kyjmHHoMc80`, 23min, 4.7k) | purged/embargo CV 的正典视频版,与 `splits.py` 逐条对表的基准 |
| hudson_thames | Modelling: Label Concurrency and Cross Validation(`lDTSGK4JMYk`, 25min) | 重叠 label 的样本非独立性——我们 purge 处理了时间泄漏,**没**处理样本权重 |
| hudson_thames | Modelling: Sample Weights(`iVB_nSoQEB0`, 5min) | uniqueness 加权;ML labeling 线的前置件 |
| hudson_thames | Sequential Bootstrap: an Introduction(`RyHG3B0LsAQ`, 10min) | 重叠样本下的正确 bootstrap;同上,条件性缺口 |
| hudson_thames | Quantitative Research Process - Best Practices(`s2G5NtFeeaw`, 17min) | López de Prado 系的研究工作流(假设→特征→模型→回测最后),对照我们 mechanism/hypothesis 字段 |

### 成本建模 / 执行落差 / 上线过渡

| 频道 | 标题(ID) | 为什么相关 |
|---|---|---|
| quantopian | Modeling Transaction Costs for Algorithmic Strategies(`2w48B3U87a8`, 36min) | 成本模型专题(冲击/点差分解),校验 Corwin-Schultz + sqrt impact 假设 |
| quantopian | "From Backtesting to Live Trading" — Vesna Straser(`xOXl619Xvso`, 46min) | 回测→实盘的 implementation shortfall 跟踪 = `reconcile.py` 的常态化蓝本 |
| quantopian | "10 Ways Backtests Lie" — Tucker Balch(`wQrQwuWQ1FI`, 40min, 22k) | 业界最常被引用的回测谎言清单,对我们闸门做覆盖率盘点的外部基准 |
| quantinsti | Slippage Explained: The Invisible Tax(见 catalog) | 滑点分解教学,`backtest/slippage.py` 假设的背景材料 |
| quantopian | Quant Radio: Out-of-Sample Alphas Post Publication(`Lu0bXx6VpHM`) | 发表后 alpha 衰减的实证 = 我们 crowding_warn /「公开即衰减」判断的数据支撑 |
| quantopian | Quant Radio: Out-of-Sample Test of Formula Investing Strategies(`Izt4pDMh64k`) | 公式类策略的真 OOS 追踪,呼应 282/381 全 REJECT 判决 |

### Monte Carlo 与合成数据验证

| 频道 | 标题(ID) | 为什么相关 |
|---|---|---|
| quantinsti | Monte Carlo Simulation for Trading — Why Backtest Isn't Enough?(`y-d5FtnAFnY`, 35min, 10k) | 交易序列 MC 重采样(drawdown 分位数/破产概率)= 我们验证层明确缺口 |
| quantopian | Improved Backtest Analysis on Quantopian(`EO6mp3bJWhs`, 27min) | 平台级回测报告设计(含 MC 区间),对照我们 report.py |
| quantinsti | Future Scenario Testing Using GenAI: Overcome Backtesting Problems(见 catalog) | 合成情景压力测试的新变体(生成式);低优先,记录在案 |
| cornell_cfem | Joseph Simonian: Data Science and Econometrics in Model Validation(`IYZYU_zcBJ4`, 67min) | 学界×业界的模型验证框架综述 |

> 反面教材(负面信息也是情报):algovibes「The Sharpe Ratio Is Lying to You」、
> quantpy「Is your Sharpe Ratio Lying to you?」——结论正确但工具弱于我们已有 DSR/PSR;
> algovibes 的 $29/月 LLM 回测 SaaS(单 train/test split)是「验证严格性下限」的活体对照
> (见 `research/video_scout/algovibes.md` §3.1)。

---

## 2. 已有转录 + 文档的具体情报(带出处)

**转录现状(如实记录)**:`data/transcripts/` 现有 17 条,逐条对回 catalog 后,
**没有一条属于回测/验证层**——13 条是 janestreet(OCaml/ML 系统/招聘),4 条是 quantpy
期权定价/VaR/天气衍生品。本层的富矿(quantopian Lecture Series、hudson_thames、
kevin_davey)转录全部 `pending`;kevin_davey 曾于 2026-07-10 尝试转录 6 条,首条即触发
YouTube 云 IP 封锁而中止(`kevin_davey.md` 文首)。因此本节的「具体情报」来自
**已蒸馏的频道调研文档**,凡未经转录的深读均沿用原文档的「标题级推断」标注。

### 2.1 Davey 的验证工作流全貌(`research/video_scout/kevin_davey.md` §3;标题+已出版方法论对照,标题级推断)

- **WF 判据**:in-sample 窗口优化 → 紧接 OOS 窗口只交易不调参 → 滚动前推 → **把所有 OOS
  段拼接成一条净权益曲线,判据是这条拼接曲线自身可交易**(而非 walk-forward efficiency
  比率单独达标)。这是和我们 `purged_embargo_split`(评估固定参数)最本质的差异:他评估的
  是「参数重估流程」的 OOS 表现,我们评估的是「一组参数」的 OOS 表现。
- **优化立场**(§3.3):网格越细、轮次越多,WF 存活率越低;替代 = 粗网格 + 参数邻域
  稳定性(plateau 而非 peak)。原文档已判定:与 DSR trials 惩罚同源,「参数高原」检验
  我们无显式实现,PBO 的 rank 稳定性仅部分覆盖。
- **入围硬指标**(§3.2,书中标准):WF 拼接 OOS 曲线为正 + **Monte Carlo 破产概率低于
  阈值**——后者(交易序列重排→drawdown/破产概率分布)在我们验证层没有对应物。
- **回测五大杀手**(§3.4):滑点/佣金低估、限价单成交假设、数据质量、过拟合、仓位过大;
  原文档逐条对表我们的 `audit_bars`/成本模型/DSR-PBO,唯一粒度缺口是**期货按 tick 计的
  固定 $/合约滑点**(bps 模型没有的档)。

### 2.2 零售验证严格性下限(`research/video_scout/algovibes.md` §3.1,有元数据+页面证据)

Algovibes 的 LLM 回测 SaaS:上传 CSV + 英文描述 → LLM 生成回测,输出**单一 train/test
split 的 IS vs OOS Sharpe** + 四象限「过拟合风险」标签。这是市场上「AI 回测」产品的
现状水位——单 split、无 purge、无多重检验记账。情报价值:①竞品观察;②反向确认我们
双闸+累计 N 的差异化;③未来对外描述本仓验证层时的对照锚点。

### 2.3 教学侧对我们的印证(各频道文档,标题级推断)

- `quantpy.md` §2/§5:回测诚实性簇(3 条)结论正确但「我们的 DSR/PBO/purged-CV 闸门
  已是其严格超集」——教学频道的验证方法论已被我们覆盖,重看是负时间。
- `quantinsti.md` §5:微结构/slippage 教学系列可作 `backtest/slippage.py`
  (Corwin-Schultz + sqrt impact)假设的背景校验材料,无需开票。
- `patrick_boyle.md` §3:「摩擦成本决定物种分布」(印度 STT 案例)——高摩擦市场是慢策略
  庇护所,从市场结构侧反向支撑「成本模型三档硬约束不因资金小而放宽」的仓规。
- `kevin_davey.md` §3.5:CME micro 合约让 <$0.5M 账户跑 5–15 个不相关策略——我们
  propshop 约束的期货版解法;其 16 条月度实盘披露 = 免费的「策略存活率纵向面板」。

---

## 3. 我们的闸门体系 vs 视频指向的验证方法论(逐条对照)

代码基线:`run_experiment`(harness.py,强制 chokepoint)串联 truncation_invariance /
data_quality / deflated_sharpe(累计 N)/ trade_mode 四闸 + crowding_warn;`splits.py`
purged/embargo + CPCV;`stats.py` PSR/DSR/Harvey-Liu haircut;`overfitting.py` PBO-CSCV;
`causal_audit.py` 多探针前视诊断;`promotion.py` 双闸 AND;`incubation.py` 第三闸(今日);
`book_e2e.py` 整书执行闸(2026-07-10 取代已删除的抽样闸 sampled_e2e);`reconcile.py` sim-vs-live 对账;ledger 累计 n_trials。

| 验证维度 | 我们有 | 视频指向 | 谁缺什么 |
|---|---|---|---|
| 时序过拟合(单标的) | purged/embargo CV + CPCV 路径分布,**一次性拟合参数** | Davey WF:参数随窗口滚动重估,评判拼接 OOS 曲线 | **我们缺**:滚动重估模式——现闸门回答「这组参数是否真有边际」,不回答「参数重估流程能否持续产出」。他缺:purge/embargo(横截面场景他不涉及) |
| 多重检验记账 | DSR(ledger 累计 N,`family_history`)+ Harvey-Liu haircut + PBO;`crowding_warn` | Quantopian p-Hacking 讲座 = 意识层;Davey 的补法是社会性的(「只试少量简单想法」),不可审计 | **视频侧全缺代码化记账**;我们是超集。唯一可借:Davey「粗网格」是降低 N 的源头治理,与记账互补 |
| 参数稳定性 | PBO 的 rank 稳定性(间接) | Davey plateau-not-peak + Quantopian Instability of Parameters(直接检验邻域衰减/参数漂移) | **我们缺显式参数高原指标**(sweep 网格上最优点邻域 Sharpe 衰减率);便宜且与 PBO 互证 |
| Monte Carlo 稳健性 | CPCV 给出 OOS 的**路径分布**(重组历史) | Davey/QuantInsti 的**交易序列重采样**:重排/自助交易流 → drawdown 分位数、破产概率、MC 仓位上限 | **我们缺 trade 级 MC**:`trades_from_weights` 已产交易流,缺重采样报告层。注意它防的是「路径运气」,与 CPCV 防的「切分运气」正交 |
| 前视/泄漏 | truncation_invariance_gate(强制)+ audit_causality(多探针诊断) | Tucker Balch「10 Ways Backtests Lie」= 人工 checklist | 我们是自动化超集;Balch 清单可作年度覆盖率盘点的外部基准 |
| 数据质量 / 幸存者偏差 | `audit_bars` FAIL 门 + `SP500Universe` PIT 成分 + spinoff 修复 | Quantopian Universe Selection 讲座 | 已覆盖;讲座价值为交叉印证 |
| 成本建模 | cost_profile 三档硬约束 + Corwin-Schultz 半点差 + sqrt impact + `intraday_cost_bps` + Nautilus per-fill 佣金/prob_slippage | Davey:期货 tick 级固定 $/合约滑点;Quantopian Transaction Costs:冲击分解 | **我们缺期货 tick 滑点档**(仅期货线开启时需要,已挂 `kevin_davey.md` §4);bps 域内我们更系统 |
| 执行真实性 | NautilusEngine 撮合 + `book_e2e`(整书一次过闸,2026-07-10 取代抽样闸) | Straser「From Backtesting to Live Trading」:上线后 implementation shortfall 持续跟踪 | 工具都有(`reconcile.py` 是纯函数),**缺常态化调度闭环**:没有东西自动把 paper_track 日收益喂给 reconcile/incubation 并回填 ledger |
| 真实时间 OOS | **incubation 第三闸(2026-07-10 落地)**:`deployable = confirmed AND incubation.passed` | Davey incubation(3–6 个月束之高阁) | 已补齐,勿重复 |
| ML labeling 卫生 | 无(当前无 ML labeling 管线) | Hudson & Thames:label concurrency / sample weights / sequential bootstrap | **条件性缺口**:仅当 meta-labeling/ML 线开启才成为真缺口;先记录不建 |
| 市场结构约束 | MarketStructure(T+1/无空/涨跌停)+ trade_mode_gate + 日历自动年化 | 视频侧几乎无人系统处理(Davey 只做 CME 单市场) | 我们独有;无输入 |
| 体制覆盖 | audit_bars 的 regime-coverage 维度;macro 层「vol 律不 timing」结论 | This Time You're More Wrong / TTU 310:体制变化下回测谦逊 | 定性一致;无新增工程 |

**一句话结论**:视频宇宙对我们验证层的增量集中在三处——**滚动重估 WF 模式**、
**trade 级 Monte Carlo 报告**、**显式参数高原指标**;其余要么已覆盖(多重检验、前视、
PIT、incubation),要么是条件性/期货线附属缺口。教学频道(quantpy/algovibes/quantinsti
的回测方法论簇)全部被我们超集覆盖,不值得转录深读;值得转录的是 quantopian 两条
Ernest Chan QuantCon 讲座 + hudson_thames 的 CV/labeling 三条 + Davey 的 MultiWalk 一条。

---

## 4. 建议落账的 backlog 条目(≤5;**仅建议文本,未写入 backlog 文件**)

> 按仓规应经 `quant.scout.backlog.append_backlog_entry` 幂等追加到对应模块文件的
> 「## Scout 视频线索」小节;本轮任务约束「不改 backlog 文件」,故整理于此待路由。
> 注意:`research/backlog/experiment.md` 已有的「Incubation 第三闸」条目应在下次
> 例行维护时标记 `[x]`(incubation.py 已落地)——这属于状态更新,不是本节新增。

1. **模块** `experiment` | **标题** 参数高原(plateau)指标接入 sweep |
   **正文** 在 `sweep()` 网格结果上加「最优点邻域 Sharpe 衰减率」指标(邻域均值/最优值
   之比 + 衰减梯度),WARN 级(不 FAIL),与 PBO rank 稳定性互为印证;Davey 的
   plateau-not-peak 与 Quantopian「Instability of Parameters」同源。验收:合成的
   尖峰网格 vs 高原网格产生可区分的指标值,ledger detail 落 `plateau_ratio` 字段。 |
   **来源** kevin_davey `ZYmxCzwNsSU` + quantopian `2pbu3_6lF40`(见 `research/video_scout/layers/backtest-layer.md` §3)

2. **模块** `experiment` | **标题** 交易序列 Monte Carlo 报告层(drawdown 分位数/破产概率) |
   **正文** 基于已有 `trades_from_weights` 的交易流做重排/block-bootstrap 重采样,输出
   drawdown 分位数、N 年内破产概率、MC 仓位上限——**报告层非闸门**(防「路径运气」,与
   CPCV 防「切分运气」正交);Davey 的入围硬指标之一(MC 破产概率阈值)、QuantInsti
   y-d5FtnAFnY 同题。验收:report.py 出 MC 小节,合成高偏度策略的 5% drawdown 分位数
   显著差于均值路径。 | **来源** kevin_davey §3.2 + quantinsti `y-d5FtnAFnY`

3. **模块** `experiment` | **标题** 滚动重估 walk-forward 模式(参数漂移曲线) |
   **正文** `run_experiment` 加可选路径:参数在每个 purged 训练窗内重估、OOS 段拼接
   评估(Davey WF 的 purge 化版本),同时输出参数漂移序列作为稳定性证据;回答现有闸门
   不回答的「参数重估流程能否持续产出」。与 #1 互补(#1 静态邻域、#3 时间漂移)。
   验收:合成参数漂移数据上,一次性拟合 PASS 而滚动模式暴露衰减。 |
   **来源** kevin_davey WF 六条(`4FBUZNGCf1E` 等)+ quantopian `2pbu3_6lF40`

4. **模块** `experiment` | **标题** incubation→reconcile 生命周期闭环常态化 |
   **正文** incubation_gate 与 reconcile.py 都是纯函数,缺调度粘合:research routine
   每日把 `research/paper_track.py` 的重放收益自动喂给两者、回填 ledger 的
   deployable/tracking-error 状态,期满自动出判决(Straser「From Backtesting to Live
   Trading」的 implementation-shortfall 持续跟踪,Davey「3 Steps After Backtesting」的
   自动化)。验收:一个 candidate 从 promote 到 90 天期满零人工介入,scoreboard 可见
   incubation 进度列。 | **来源** quantopian `xOXl619Xvso` + kevin_davey `wIVynB0xld8`

5. **模块** `experiment` | **标题** (条件票)label concurrency / sequential bootstrap,ML labeling 线开启才激活 |
   **正文** 若未来开 meta-labeling/ML 信号线(hudson_thames 的 triple-barrier 系),
   purge/embargo 不够——还需 uniqueness 样本权重 + sequential bootstrap 处理重叠 label
   的非独立性;当前无 ML labeling,**先记录不实现**,防止未来开线时漏掉这层卫生。 |
   **来源** hudson_thames `lDTSGK4JMYk` / `iVB_nSoQEB0` / `RyHG3B0LsAQ`

---

## 5. 「10 年 Agent 原生框架」视角:验证层最该投的结构性能力

**(a)把「真实日历时间」做成一等公民的 PIT 决策账本。**
Agent 时代验证层的根本矛盾:agent 可以在一次会话里对同一段历史做无限次重采样、无限次
「诚实的」DSR 记账,但**历史本身是有限的、可被集体过拟合的公共资源**;唯一无法伪造的
资源是决策时间戳之后才到来的数据。incubation 闸开了头,但它现在是「调用者自觉喂
post-decision 收益」的君子协议。结构性投资是把它升级为**仓级决策账本**:每次 promote/
verdict 写入不可改的决策时间戳,此后到达的数据自动且只能进 incubation/reconcile 通道,
任何 agent(包括未来更强的)都无法用决策前数据说服自己「已通过真实时间检验」。这与
累计-N ledger 是同一哲学的两翼——**N 的自动记账管住空间维度(试了多少),决策账本管住
时间维度(何时定的)**;10 年后 agent 数量×试验速度增长 1000 倍,这两个账本是仅有的
不随 agent 智力提升而贬值的防线。附带收益:多 session 并行研究的「撞车」问题(CLAUDE.md
协作纪律一节)在决策账本下自动变成可审计的先后序。

**(b)对抗性验证 agent(red-team gate):把「找证伪路径」从静态清单变成生成性职责。**
现有闸门是固定攻击列表(truncation、trade_mode、data_quality…),每个都是对已知作弊
方式的防御;但泄漏方式的空间在增长——尤其当写策略的也是被「过闸」这一目标函数
驱动的 agent 时,Goodhart 压力会催生闸门清单之外的新泄漏形态。结构性投资是一个
**专职证伪 agent 角色**:输入 candidate + 全套诊断工具(`audit_causality` 多探针、成本
扰动 ±50%、体制切片重跑、universe 扰动、参数邻域),职责是主动生成攻击并输出结构化
「攻击报告」进 ledger,promote 需要「red-team 无致命发现」作为软条件。近期最便宜的
第一步:把 §4 的 #1/#2/#3 实现为该 agent 的工具箱条目,而非又三个静态闸——同样的代码,
组织成「可被调度的攻击库」而不是「harness 里又长了三个 if」。10 年视角:**闸门清单会
过时,「验证 = 一个与研究者对抗的独立智能体」这个架构不会。**

---

*本文档为 video_scout 分层蒸馏产物(backtest/验证层),按任务约束:未 commit、未改
`src/`、未改 backlog 文件;§4 条目待经 `append_backlog_entry` 路由落账。*
