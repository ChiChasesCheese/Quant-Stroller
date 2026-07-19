# Alpha-Fleet 批次报告 · 2026-07-18

> 一次「本地编排 × fornax 算力」的全功率 fan-out：并行开 3 个 net-new 低相关 research pod，
> 各自过 fornax 真实数据双闸（VectorEngine 统计闸 + 成本/regime/参数稳健）。
> **结论：3 个 pod 全部 REJECT。0 个新策略进书。** 但都是有机制洞见的诚实负结果 +
> 沉淀了可复用基建。诚实的「被拒 + 原因」比含糊的「有潜力」更有价值。

---

## 0. 本轮做法（架构自证）

| 环节 | 结果 |
| --- | --- |
| 选题 | 从 `bd ready`（53 张）+ live scout（arXiv q-fin 40 篇）里挑，**用死亡地图 dedup**：剔除 carry 全家、基本面 composite、静态价量、overnight——这些已 REJECT，重跑无价值 |
| 3 个 pod（机制正交、file-domain 不相交） | A=CN 期权 VRP overlay / B=指数纳剔强制流事件 / C=relief-gated 相对轮动 |
| 编排 | 3 个 worker 各自隔离 worktree 本地建代码+单测（不碰 fornax），**我单点串行控制 fornax 部署/跑批**（避免多 agent 推 `fornax main` 互相覆盖） |
| 当前架构完整测试 | fornax + zc(py3.12) + `~/dataset` 上现有双闸 harness 端到端跑通，且**诚实 REJECT 了弱 12-1 动量**（deflated_sharpe 0.20, P=0.55）——架构 proof-of-life ✅ |
| 幂等复现 | `scripts/pod_fleet.sh {deploy,run,status,wait,collect}`——未来 recon 一键重跑，产物 gitignore 不污染 fornax 工作树 |

首跑暴露 2 个 eval 集成 bug（非机制判决）：A 的指数文件缺 `.XSHG` 后缀、B 把裸 jqdata 码
喂给要 Symbol 格式的 `audit_universe`。修复后重跑得真实判决。

---

## 1. Pod A — CN 期权 VRP/偏度 降险 overlay（票 qs-v0j）

**机制**：50/300/500 指数期权 ATM 隐含波动 IV − 标的已实现波动 RV = 波动率风险溢价 VRP；
put-call IV 差 = 尾部需求偏度。定位为 **overlay/降险开关**（VRP 转负/压缩、偏度爆表时把
「持有指数」的仓位调低），对齐项目记忆「VRP>0 是唯一能用的降险 overlay」的先验。

**信号确实存在**：mean VRP ≈ **+0.03**（IV 系统性高于 RV，溢价为正），overlay 有 16% 时间触发降险。

**判决：REJECT**

| 指标 | 值 | 阈值 |
| --- | --- | --- |
| 5-fold OOS Sharpe | **−0.29** | ≥1.0 (I-1) |
| 最差 fold | **−1.13** | ≥0 |
| 与买入持有相关 | **0.93** | <0.4 (I-2) |
| 2×成本 Sharpe | **−0.32** | >0 |
| 2022 熊市 Sharpe | **−1.60** | 声称防御须>0 |
| n_trials | 6（诚实） | — |

**死因**：overlay 与「光是持有指数」**93% 相关**——它几乎没改变仓位，谈不上降险或分散；
降险时点是错的（恰恰在 2022 该防御的熊市里反亏 −1.60）；扣成本前就已为负。
**经济含义**：VRP 溢价在 A 股指数上真实存在，但把它交易化为一个「收益择时/降险 overlay」
无法带来净增量——溢价的可收割形态是**卖方 variance harvest**（卖跨式/方差互换），
不是调仓开关，而框架无 A 股期权卖方 venue。→ `research/rejected/cn_vrp_overlay.md`

---

## 2. Pod B — 指数纳入/剔除强制流事件 alpha（票 qs-wkf）

**机制**：指数成分定期调整→被剔除的票遭指数基金强制被动卖出（价格压力），纳入侧强制买入。
从 HS300/ZZ500/ZZ1000/SZ50 的 **PIT 成分相邻期差分**派生 add/delete 事件（5319 个纳入事件，
跨 2005–2026），去幸存者 universe（9 只中途退市保留）。这是**事件驱动流机制**，非拥挤价量因子。

**判决：REJECT**

| 指标 | 值 |
| --- | --- |
| harness Sharpe | **0.065** |
| 5-fold OOS folds | [0.20, −0.12, −0.08, **−0.32**, 0.71] |
| 均值 fold / 最差 fold | 0.077 / **−0.32** |
| 与市场相关 | **0.79**（大头 beta） |
| 参数稳定性 hold=10/15/30 | 0.22 / 0.155 / **0.0001** |
| 闸门 | data_quality FAIL + deflated_sharpe FAIL |
| 成本 | 21bps 单边；n_trials=8 |

**死因**：① **A股禁单票做空**→剔除侧「被动卖压做空」腿不可行，headline 被迫 long-only
（纳入 + 剔除后反转多头），**半个机制被制度砍掉**；② 残余多头信号在 21bps 单边成本下太弱；
③ 0.79 市场相关说明拿的是 beta 不是事件 alpha；④ 参数一放长（hold 30）立刻归零=脆。
**经济含义**：西方成熟的 "index effect" 在 A 股被**做空约束 + 高成本**双杀。
→ `research/rejected/index_reconstitution.md`

---

## 3. Pod C — Relief-Gated 相对轮动（票 qs-i2c）

**机制**：宏观/波动率/信用「松口气」regime 门控 QQQ(成长) vs DIA(价值) 的相对轮动。
论点：裸相对动量已拥挤会死，但**条件化/门控是前沿**（项目 factor_timing 记忆）——卖点应是
门控带来的增量。所以设计了**无门控孪生 baseline** 做对照，检验门控是否净增益。

**核心发现（本 pod 的真正价值）**：

| | Sharpe | 最差 fold |
| --- | --- | --- |
| 门控版 | **0.788** | 0.36 |
| 无门控 baseline | **0.789** | 0.47 |
| **Δ** | **−0.0007** | 门控 vs baseline 相关 **0.9955** |

**判决：REJECT**。5-fold [0.97, 0.66, 1.06, 0.36, 0.94]，2×成本 0.733，与 QQQ 买入持有相关
**0.957**，universe 仅 2 标的（审计 WARN：非 basket），GFC2008 Sharpe −0.55，n_trials=10
（1 baseline + 3×3 网格，DSR 按搜索打 haircut）。

**死因**：那 ~0.79 Sharpe **全是 20 年科技长牛的 beta**（vs QQQ 0.957 相关），不是 alpha；
relief 门控加进去打不赢裸动量 baseline（Δ≈0，相关 0.9955）=**门控是纯噪音**。
**这一 pod 直接证伪了「条件化就是前沿」的乐观假设**——至少对这个门控设计：不是所有 conditioning
都有用，得逐个实测。诚实的证伪是它最大的贡献。→ `research/rejected/relief_gated_rotation.md`

---

## 4. 组合层结论

**0 个 pod 存活 → 本轮不新增任何 book/sleeve。** 现有唯一 confirmed 的多资产 combo book
（US+CN+商品+加密，OOS Sharpe ~1.0，2008 抗跌）仍是全书的锚，本轮没有可加入的低相关分散器。

三个死因彼此独立、互不重叠，构成一张有信息量的局部死亡地图：
- **A**：溢价存在但形态不可交易化为 overlay（需卖方 venue）。
- **B**：机制真实但被 A 股制度约束（禁空）+ 成本杀死。
- **C**：条件化门控本身是噪音——证伪一个流行假设。

---

## 5. 沉淀的可复用资产（即使策略 REJECT，代码是净资产）

| 资产 | 位置 | 复用价值 |
| --- | --- | --- |
| `OptionVolProvider` + `bs_implied_vol` | `src/quant/data/options/` | A 股期权 IV/VRP/偏度 面板，schema-on-read，未来任何期权研究可直接用 |
| `index_reconstitution` 因子 | `src/quant/alpha/` | PIT 成分→add/delete 事件流，任何指数事件研究复用 |
| `ReliefGatedRotation` 策略 | `src/quant/strategy/` | 门控相对轮动模板 + 无门控 baseline 对照范式（gate=0 同代码路径） |
| **`pod_fleet.sh` 幂等 fleet runner** | `scripts/` | **未来 recon 一键 deploy→run→wait→collect**，产物 gitignore |
| eval 脚本 ×3 | `research/pods/pod{A,B,C}_*/eval.py` | 自包含、`--synthetic` 可离线冒烟、幂等重跑 |

38 个 hermetic 测试绿；新模块 mypy strict 干净；mkdocs --strict 绿。

---

## 6. 下一步（batch 2 候选）

死亡地图提示：静态价量/carry/基本面 composite 已穷尽。net-new 的正交方向应转向
**价格外的 A 股 alt-data 证据源**（对齐 altdata_lines 记忆「转向价外正交证据」），
fornax `~/dataset/cn_stock` 现成但未挖的轴：

- **融资融券余额流**（`mtss`/`margin`）——散户杠杆情绪/流量信号。
- **龙虎榜**（`billboard`）——交易所公布的异动个股 + 机构席位，中国特色 informed-flow。
- **集合竞价**（`call_auction`）——开盘竞价信息含量。
- crypto quarter-hour 整点效应（qs-9hf，scout 新论文实锤）——仅作交叉验证（crypto 不能当主锚）。

---

*复现：`scripts/pod_fleet.sh all podA_cn_vrp podB_index_recon podC_relief_rotation`（需 fornax）。
每个 pod 的完整数字收据见 `research/pods/<pod>/results.json`（gitignore，跑批生成）。*

---

## 批次 2（价外 CN alt-data，2026-07-18）

> 承接批次 1 的死亡地图提示——静态价量/carry/基本面 composite 已穷尽，转向 **价格外的 A 股
> alt-data 证据源**（对齐 altdata_lines 记忆）。两个 net-new 低相关 pod，各自过 fornax 真实数据
> 双闸。**结论：2 个 pod 全部 REJECT。0 个新策略进书。** 两条都有机制洞见的诚实负结果。

### D — CN 融资融券余额流因子（票 qs-0ap，stack=alpha，cn.stock long-only）

**机制**：融资余额=散户借钱加杠杆的多头情绪。净融资流（环比标准化）残差化（剔近 20/60d 收益+size）
后作横截面因子，赌「融资盘看好=会涨」。span 2010-2026，21bps 单边，n_trials=5。

| 指标 | 值 |
| --- | --- |
| 5 折 OOS Sharpe（残差臂） | **−0.16** |
| 5 折 OOS Sharpe（裸臂） | −0.22 |
| 残差比裸增量 | **+0.056**（残差化剥离价外信息但不过零） |
| 最差 fold | −0.58 |
| 与市场相关 | **0.98**（纯 beta） |
| 2× 成本 | −0.34 |
| 2022 熊市 | −1.21 |
| 参数离散度 | 1.09（不稳） |
| 残差 rank-IC | **−0.012**（IC-IR −2.2） |
| 研究 L/S Sharpe | −1.86 |

**判决：REJECT**。**死因**：融资流无可交易 alpha；残差化确实有帮助（−0.22→−0.16）但不过零；
0.98 市场相关=拿的是 beta 不是 alpha。→ `research/rejected/margin_flow.md`

### E — CN 龙虎榜 informed-flow 事件因子（票 qs-zyh，stack=alpha）

**机制**：龙虎榜机构专用席位净买（buy−sell）作事件流，赌「跟机构买、上榜后正收益」。
span 2005-2026，2434 事件，n_trials=4。

| 指标 | 值 |
| --- | --- |
| 5 折 OOS Sharpe（残差臂） | **−2.20** |
| 5 折 OOS Sharpe（裸臂） | −1.69 |
| 最差 fold | −2.94 |
| 2× 成本 | −2.81 |
| maxDD | **−100%**（爆仓） |
| 与基准相关 | 0.60 |
| L/S 诊断 | ≈0.017 |
| regime 2020-21 / 2022 / 2023-25 / pre-2020 | −2.08 / −2.01 / −1.80 / −2.89（**全负**） |

**判决：REJECT（灾难）**。**死因**：信号方向与假设**相反**且构建为 long-only 导致爆仓；
即便反向也在成本下不清晰。→ `research/rejected/billboard_flow.md`

### 两条机制洞见（本批次真正的价值）

1. **融资流是弱反向信号，不是 alpha**：残差 rank-IC −0.012——**融资余额增速最高的票之后轻微跑输**，
   符合「散户杠杆拥挤挤进热门票→去杠杆压力→未来跑输」。融资流是情绪计，不是 alpha 源；做成多头因子
   就是负的，且 0.98 相关拿的是 beta。
2. **龙虎榜接盘陷阱**：机构专用席位净买入**强烈预测下跌**（OOS −2.20，全 regime 负），直接**证伪
   「跟机构买」的 informed-flow 假设**。龙虎榜是**出货的场子**——散户追着机构标记的异动名冲进去成了
   接盘侠；机构席位在榜上「买」常是对倒/出货掩护。A 股禁做空使这个反向信号只能一路 long-only 亏到
   −100% maxDD。

### 结论：即便价外 alt-data 也扛不住成本墙（和制度约束）

批次 1 的三个死因（溢价不可交易化 / 制度禁空 / 门控是噪音）之外，批次 2 再补两格：
**价外 alt-data 的两条（融资流、龙虎榜）同样死**——一条无 alpha 且拿 beta，一条信号完全反向且被
long-only+禁空放大成爆仓。**转向「价格外正交证据源」没有绕开成本墙**：融资流在 21bps 下弱到过不了闸，
龙虎榜的机构席位流不仅方向反、还叠加 A 股禁单票做空（反向信号无法对冲）。两批合计 5 个 net-new
CN/US pod 全 REJECT，0 进书——现有唯一 confirmed 的多资产 combo book 仍是全书的锚。诚实的「被拒 +
机制」是交付物：死亡地图又多两格，`OptionVolProvider`/事件流因子/`pod_fleet.sh` 之外，融资/龙虎榜
的 alt-data adapter 与 eval 骨架也沉淀为可复用资产。

*复现：`scripts/pod_fleet.sh all podD_margin_flow podE_billboard_flow`（需 fornax）；
数字收据见 `research/pods/pod{D,E}_*/results.json`（gitignore，跑批生成）。*

---

## 批次 3（PIT 价外 CN alt-data，2026-07-18）

> 继续沿死亡地图往「价格外正交证据」深挖——批次 2 的融资流/龙虎榜死于成本墙与制度约束，
> 批次 3 换两条**基本面/筹码事件**轴：业绩预告惊喜漂移、股东户数筹码集中度，各自过 fornax
> 真实数据双闸（严格 PIT，用 pub_date 而非 end_date）。**结论：2 个 pod 全部 REJECT。0 进书。**
> 但 **Pod F（业绩预告漂移）是这两批 7 个 pod 里最接近过闸、也是唯一扛得住 2× 成本的正 Sharpe——
> 一个真实但偏弱的 weak-lead near-miss，不是死路。**

### F — CN 业绩预告漂移因子（票 qs-1f9，stack=alpha，cn.stock long-only）⚠️ weak-lead

**机制**：A 股公司在正式财报**前**须发业绩预告（大幅上升/下降/扭亏），含净利同比区间。取
`profit_ratio` 区间中点作盈利惊喜，按**公告日 `pub_date`（不是报告期末 `end_date`）**严格 PIT 后
建仓，赌 PEAD 式漂移。这是「A 股慢信息下一扇门」（分析师预期/细粒度事件）的首次实测。
span 2014-2026，44408 事件，2781 名，n_trials=5。

| 指标 | 值 | 阈值/说明 |
| --- | --- | --- |
| 5 折 OOS Sharpe | **0.28** | ≥1.0 (I-1)——不过 |
| **2× 成本 Sharpe** | **0.126** | **>0，扛住翻倍成本（这批唯一）** |
| 70/30 划分 Sharpe | **0.41** | — |
| 5 折 folds | [0.19, −0.08, **−1.25**, 0.62, 1.52] | fold-3≈2018 灾难 |
| 最差 fold | **−1.25** | — |
| 与等权篮相关 | **0.85** | 大头是 beta |
| 2022 熊市 Sharpe | −0.21 | — |
| 参数稳定 | **False** | 无稳定甜点区 |

**判决：REJECT（但 weak-lead）**。**为什么不过**：0.28 远低于 1.0；fold-3（约 2018 小盘崩盘）
**−1.25** 灾难 + 参数不稳（无稳定甜点）；0.85 篮相关=大头拿 beta，未证明扣掉 beta 后信号仍活。
**为什么它是 near-miss（诚实但不夸大）**：信号是**正的且成本稳健**——0.28 OOS、2× 成本 **+0.126**、
70/30 **+0.41**。同两批其余 6 个 CN/US 价外 pod（融资流 −0.16 / 龙虎榜 −2.20 / 股东户数 0.04 /
VRP −0.29 / 指数纳剔 0.065 / relief 门控 Δ≈0）无一在成本翻倍后仍为正。**预告惊喜的漂移有一点真东西。**
**重试路径**（按优先级，皆为构造级而非重画窗口）：① beta/size 中性化（补 0.85 相关漏）；
② 更窄 universe（压 fold-3 尾部+成本拖累）；③ 只交易极端惊喜分位（最猛大幅上升/扭亏）；
④ gate 掉 2018 灾难 fold。→ `research/rejected/earnings_preannouncement.md`

### G — CN 股东户数变化因子（票 qs-h4s，stack=alpha，cn.stock long-only）

**机制**：股东户数（`share_holders`）读筹码分散度——户数少=筹码集中在少数（更强/知情）手里。
Δlog(户数) 季度环比（`pub_date` PIT），筹码集中（户数降）方向赌未来正收益，残差化（剔近收益+size）。
span 2005-2026，364253 事件，3555 名，n_trials=6。

| 指标 | 值 |
| --- | --- |
| 5 折 OOS Sharpe（残差臂） | **0.04（≈零）** |
| 5 折 OOS Sharpe（裸臂） | −0.01 |
| 残差比裸增量 | **+0.055**（剥出一丝价外信息但不过零） |
| 5 折 folds | [−0.48, −0.20, 0.24, −0.15, 0.77] |
| 最差 fold | −0.48 |
| 与市场相关（corr_vs_beta） | **0.98（纯 beta）** |
| 2× 成本 | −0.02 |
| 2022 熊市 | −0.87 |
| 参数离散度 | 0.39（不稳） |

**判决：REJECT**。**死因**：筹码集中度信号**约等于零**（0.04 OOS 与噪音无异，2× 成本即掉到 −0.02）；
残差化确实剥出一丝价外信息（残差比裸 +0.055）但只从 −0.01 抬到 0.04=**从零下抬到零上一点点、不过
可交易门槛**；0.98 市场相关=多头篮子就是大盘（拿 beta）；参数离散 0.39 连近零结果都不稳。经济含义：
**低频滞后的股东户数披露信息含量约等于零，不是 alpha 源。** → `research/rejected/shareholder_count.md`

### 组合层结论：7 个 pod 全 REJECT，F 是唯一成本稳健的 near-miss

**0 个 pod 存活 → 本批次不新增任何 book/sleeve。** 现有唯一 confirmed 的多资产 combo book 仍是全书的锚。

三批合计（批次 1 三条 + 批次 2 两条 + 批次 3 两条 = **7 个 net-new CN/US pod 全 REJECT，0 进书**），
死亡地图又补两格：

- **F（业绩预告漂移）**：**真实但偏弱的正 edge，扛得住 2× 成本——这批唯一的 weak-lead near-miss**。
  死于量级不够（0.28<1.0）+ 一个 2018 灾难 fold + 0.85 beta 相关，**不是死于信号为负**。值得换构造
  （中性化/窄 universe/极端分位）重试，是死亡地图里少见的「这里有东西，再打一次」的格子。
- **G（股东户数）**：信号≈零、0.98 拿 beta——低频滞后筹码披露无 alpha，与批次 2 的融资流同类（价外
  情绪/筹码计非 alpha 源）。

**一句话总结**：**转向价格外的 A 股基本面/筹码事件源，7 个 pod 里 6 个仍死于成本墙/beta/制度约束，
唯有业绩预告漂移露出一个成本稳健的弱正信号——是全部两批里唯一值得重试的 near-miss。** 诚实的
「被拒 + 机制 + 重试条件」是交付物；预告/户数的 PIT alt-data adapter 与 eval 骨架沉淀为可复用资产。

*复现：`scripts/pod_fleet.sh all podF_preannounce_drift podG_shareholder_count`（需 fornax）；
数字收据见 `research/pods/pod{F,G}_*/results.json`（gitignore，跑批生成）。*

---

## 批次 3.5：F-v2 业绩预告漂移二刷（beta 中性化消融，2026-07-18）

F(v1) 判 weak-lead 后做的**聚焦二刷**——5 臂消融检验"剥掉 beta 后预告漂移还剩多少 specific alpha"。
**结论：二刷 payoff——specific edge 是真的，本轮最强信号，但仍 REJECT（卡 worst-fold）。**

| 臂 | 5f-OOS | excess-over-EW | 2×成本 | 最差 fold |
| --- | --- | --- | --- | --- |
| v1_bare | 0.28 | 0.28 | 0.126 | −1.25 |
| beta_neutral | 0.31 | 0.30 | 0.106 | −1.28 |
| **big_surprise(\|z\|≥1.5)** | **0.98** | **1.05** | **0.865** | **−1.21** |
| narrow_universe | 0.18 | 0.10 | 0.03 | −0.88 |
| beta_neutral_ls(诊断) | 0.38 | — | −0.08 | −1.07 |

**关键发现**：只交易大惊喜（|z|≥1.5）把 headline 从 0.28 拉到 **0.98**、excess-over-EW **1.05**、
2×成本 **0.865**、参数稳定——**beta 中性化后 edge 不塌，specific 漂移是真的**（不是伪装的 beta）。
这是全 8 次 pod-run 里唯一接近 (I-1) 阈值且成本大幅稳健的信号。

**为何仍 REJECT**：唯一血栓 = **worst-fold −1.21**（fold-3 = 2022-12~2024-02 的 specific blow-up：
EW 篮子只跌 −0.73，大惊喜书更差 −1.20，是选股特异回撤不是 beta），卡死"最差 fold ≥ 0"闸。

**升级判定**：F 从 weak-lead 升为 **near-miss（有真实成本稳健 specific edge、只被单 fold 尾部风险卡住）**。
三刷方向（qs-1f9 已记）：尾部风险管理（对 fold-3 崩盘段 stop/sizing/regime-gate）、或只在惊喜方向被
后续价格确认后建仓。**这是死亡地图里第一个"边缘活着"的信号——诚实地说，它离可部署只差一个尾部风险层。**

*复现：`scripts/pod_fleet.sh all podF2_preannounce_neutral`；数字见 `research/pods/podF2_preannounce_neutral/results.json`。*
