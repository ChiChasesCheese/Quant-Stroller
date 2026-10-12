# ML 合成因子:能不能走、该怎么走、框架缺什么(2026-08-20 调研)

**三句话回答**:
1. **过闸的东西没有被 distill** —— vault 里只有 5 个 2024 年的 US 价量扫描;31 个 PASS 里
   **只有 1 个是横截面 alpha**(还是 ETF 时序择时),其余全是 overlay/宏观/择时。没有可 distill 的
   横截面股票因子存在。
2. **ML 合成是条能走的路,但不是「喂 2271 个因子进 LightGBM」那种走法**。文献共识与我们自己的
   三次实测都指向同一条:**合成器越简单越好,价值在正交特征块和诚实计价,不在模型容量**。
3. **框架缺的不是模型,是四件基础设施**:catalog↔ledger 的共同主键(因子 id)、因子级(而非策略级)的入账、
   walk-forward 对「重训模型」而非「重选参数」的支持、以及因子冗余的结构化处理。

---

## 1. 现状盘点(全是实测)

### 1.1 过闸的到底是什么

ledger 374 行,PASS 31。按 stack 拆:**overlay 8 / alpha 1 / 其余 22 无 stack 标记**
(`e2e_mov_*` / `mvt_mom_*` / `vrp_*` / `high52w_*` 等 —— 全是宏观 overlay 与时序择时)。

唯一的 alpha:`overnight_anom_ts_etf_w40_c0`(Sharpe 1.17,n_trials 36)—— **ETF 时序隔夜异象**,
不是横截面股票因子。

**⇒ 「把过闸的横截面因子 distill 成好因子」这件事目前没有原料。** 我们确认过的 alpha 全部来自
**择时与风险 overlay**,这与 `project_research_campaign_2026_07` 的结论一致:静态横截面因子在
我们的闸下至今 0 个 confirmed。

### 1.2 基础设施的断裂点

| 层 | 状态 | 证据 |
| --- | --- | --- |
| `quant.vault` | 能存因子(values.parquet + meta) | 但只有 **5 个**,全是 ussweep24 |
| `research/catalog` | 2271 条 | `status` 列 **2271 全是 untested**,`sharpe` 列 **0 个有值** |
| ledger | 374 行实验 | 按 `exp_id`/`family` 记,**不按因子 id** |
| `model.combine` | IC 加权 / rolling ridge / 等权,**因果契约写得很好** | 只被 1 次 e2e 调用 |
| `model.ensemble` | 信号簿的协方差加权(F2) | 面向 book,不面向 feature |
| `walk_forward.reestimate_oos_returns` | purged 折内**选参数** | **不能重训模型** |
| `qlib_lab` alpha158_lgb | 配置在,LightGBM → test 段预测当因子 | **ledger 里没有入账记录** |

**catalog 和 ledger 之间缺的不是接线,是共同主键** —— `join_ledger_status` 存在且 web 路由
每次请求都实时 join,但实测 **136 个 ledger family 与 6454 个 catalog 键只有 9 个交集**
(全是 `vault_*` 前缀那几个)。ledger 按实验家族命名(`aj_pv_mom_norm`),catalog 按因子机制
命名(`accel+cci`),两套体系天然对不上。一个因子在 ledger 里过没过闸,catalog 查不到;
**「distill 过闸因子」在工程上无从下手,因为没有一个键能把「因子」和「它的闸历史」连起来。**

### 1.3 我们自己做过的 ML/合成尝试 —— 全部 REJECT

| 实验 | 合成器 | 结果 | 备注 |
| --- | --- | --- | --- |
| `e2e_model_ic_combine` | IC 加权 | Sharpe **−1.15** | 最早的一次 |
| `ohlcv_fitted_ridge` | rolling ridge | −0.19 | |
| SIT(签名 Transformer) | 深度模型 | 3 池 seed-mean 全 REJECT,P(real)≈0.70 | 官方结果大头是幸存者 beta |
| ta 池合成(qs-ijga) | 等权,charge=1 | **−0.31** | 记账修正不造 alpha |
| 基本面 CN(qs-2ry9) | IC 加权,charge=1 | +0.08 | 正交但弱 |
| 基本面 × 价量 CN(qs-drmf) | 联合/双排序 | +0.13,有增量但死于换手 | |
| **基本面 US(qs-co3z)** | IC 加权,charge=4 | **+0.65,超额 +0.51,过闸** | 唯一成功 |

**读法**:唯一过闸的合成用的是最简单的合成器(IC 加权,0 超参),成功不是因为模型,
是因为**特征块本身够强且正交**(美股基本面)。深度模型(SIT)反而死得最干脆。

## 2. 文献说什么(ML for factor combination 的最佳实践)

这条线的文献很厚,但对我们有操作意义的共识是四条:

**(a) 收益预测是极低信噪比问题,模型容量的边际价值很快耗尽。**
Gu-Kelly-Xiu (2020, RFS) 跑遍 OLS/ridge/lasso/PCR/PLS/GBRT/NN 得到的月度 OOS R² 在 **0.3–0.4%**
量级;树模型与浅层 NN 比线性好一截,但 NN 从 1 层到 5 层**几乎不再改善**。
⇒ 不要指望模型容量;GBDT 是性价比上限,再往上是为了论文不是为了 PnL。

**(b) 价值在非线性与交互,不在单因子强度。**
GKX 归因:树/NN 的增益来自特征间的交互项(尤其与**市值、波动、流动性**的条件化),
单因子线性贡献基本被 OLS 吃完。
⇒ 我们 qs-drmf 的「双重排序交集 > 联合等权」正是这一点的缩影:条件化比混合有效。

**(c) 必须 rolling 重训 + 严格 PIT,否则等于没做。**
Kelly-Malamud-Zhou (2024, JF, "Virtue of Complexity")和 GKX 都是逐年扩展窗口重训。
Harvey-Liu-Zhu 那条线反过来警告:模型结构选择(层数、树数、学习率)本身就是多重检验,
**超参网格必须计入 trial**。
⇒ 这正是 qs-ijga 的 `charge_synthesis` 设计;也是 SIT 和那个 A 股 repo 都违反的地方
(epoch 在全样本上挑)。

**(d) 因子冗余要在进模型前处理,而不是指望模型自己学会忽略。**
Feng-Giglio-Xiu (2020, JF) 的 "factor zoo" 做法:先用 double-selection LASSO 处理冗余,
再谈新因子的边际贡献。AQR/Kelly 的实务也是先按 cluster 聚合再建模。
⇒ 我们实测 66 因子 |ρ|≥0.5 下只有 33 个独立族、73 因子 37 族 —— **一半是重复的**。

**最佳实践的形状**(综合上面四条):
```
正交特征块(按 cluster 预聚合)
  → rolling 重训的浅模型(ridge / GBDT,超参网格 ≤ 10 且全额计价)
  → 输出一个 score,按 aggregation 计价(charge = 网格大小)
  → 过同一套闸(purged-CV / DSR / 成本 / 市场结构)
```
**不是**:2271 因子 → 大模型 → 挑最好的 epoch。

## 3. 结论:能走,但前提是先修四处基础设施

### 3.1 这条路的诚实评估

**能走的理由**:
- 美股基本面块已证明「正交特征块 + 最简合成器」能过闸(超额 +0.51)
- `model.combine` 的因果契约(truncation-invariance)已经写对了,是现成的插座
- `charge_synthesis` 已落地,计价层面不再互斥

**不要走的方式**:
- 把 2271 个价量因子一股脑喂进去 —— 它们**不是正交块**(共线一半),且 ta 池合成实测 −0.31
- 深度模型 —— SIT 全 REJECT;文献说 1 层 NN 之上没有边际价值
- 在全样本上挑超参 —— 那个 A 股 repo 和 SIT 的死法

**预期**:按最佳实践做,**A 股**仍大概率 REJECT(特征块本身弱,qs-2ry9 +0.08 是天花板附近),
**美股**有机会从 0.65 往上走(GBDT 抓交互项,GKX 报告树模型比 IC 加权类线性方法高 30–50%)。
但这是「0.65 → 0.8」的量级,不是「→ 2.0」。

### 3.2 框架缺的四件事(按阻塞程度排)

| # | 缺什么 | 为什么是阻塞 | 量级 |
| --- | --- | --- | --- |
| **1** | **因子 id 作为 catalog ↔ ledger 的共同主键** | 接线其实存在(`join_ledger_status`,web 路由每次请求实时 join),但**136 个 ledger family 与 6454 个 catalog 键只有 9 个交集** —— 两边是两套命名(ledger 按实验家族 `aj_pv_mom_*`,catalog 按机制 `accel+cci`)。`entries.csv` 全 untested 是设计使然(快照不存 judgments),线上 join 也几乎匹配不到。不是没接线,是**没有共同主键** | 中(ledger 写入点加 `factor_ids` 列 + 回填) |
| **2** | **因子级入账** | ledger 按策略(exp_id)记,一个因子在 10 个策略里被用过,它自己的 IC/t/覆盖率没有一处持久化。`factor_ic.csv` 这次是我手工落的 | 中(schema+写入点) |
| **3** | **walk-forward 重训模型** | `reestimate_oos_returns` 只会在 purged 折内**选参数**(`select_params`),不会**重 fit 模型**。ML 合成必须 rolling 重训才算 PIT;现在 `model.combine.rolling_ridge` 是自己内部滚的,没走闸的折切分 | 中(加 `ModelFactory` 协议) |
| **4** | **因子冗余的结构化处理** | 共线一半的因子池进模型前要按 cluster 预聚合或 LASSO 筛,且**筛选本身要计价**(否则就是 qs-ijga 第三条栅栏要防的特征选择洗单) | 中(cluster 聚合器 + charge 接口) |

**不缺的**(别重造):`model.combine` 的因果契约、`charge_synthesis`、purged split、
`FundamentalPanels` 的 PIT、成本模型、市场结构闸。

### 3.3 建议的推进顺序

1. **先立主键(#1)**:ledger 写入点带上 `factor_ids`,让 catalog 的 2271 行能查到自己的闸历史。这一步没做,后面全是盲的。
2. **因子级入账(#2)**:把这次 `factor_ic.csv`(CN 73 + US 71)作为第一批数据落进去。
3. **用美股基本面块做第一个 GBDT 试验**:cluster 预聚合 → 9 个 cluster 分数 + 6 个价量 →
   rolling LightGBM(深度 ≤ 4,网格 ≤ 6,charge=6)→ 对比 IC 加权的 0.65。
   **预注册判据**:GBDT 必须超过 IC 加权,否则结论是「非线性在这个块里不值钱」。
4. (#3/#4)在做第 3 步时顺手把 `ModelFactory` 和 cluster 聚合器落进框架,而不是先抽象。

**不建议**:先做一个通用的「ML 因子合成平台」再找用例。我们的历史(SIT、alpha-fleet)
已经两次证明平台先行的结局是 7 pod 全 REJECT。
