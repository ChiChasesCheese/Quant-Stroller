# qs-jms · scout 候选过新闸门链 e2e(C8 52w-high / C7 BAB / C3 low-vol)

> ## ⚠️ 更正(2026-07-20,票 qs-5cu):下文 qs-jms 的**推理**已被推翻,判决未变
>
> **本页 qs-jms 段落里"连正 Sharpe 都没有"这句话是错的,别引用。** 那三个负 Sharpe 是
> **构建artifact**:`panel_signal` 出的是**美元**中性账本,而 C7 排 −beta、C3 排 −vol、
> C8 的空腿也系统性高 beta,于是三本书实现 beta 分别 **−0.28 / −0.54 / −0.37**;
> 同期等权市场 +14.10%/yr(Sharpe 0.77),光这段结构性做空 beta 就吃掉 −3.9 ~ −7.6 %/yr。
> **qs-jms 测的是构建方式,不是信号。**
>
> qs-5cu 用**因果**(严格 ≤ t−1)beta 中性构建重测后:三个方向的全样本毛 Sharpe
> **全部由负转正**(−0.04→**+0.31** / −0.30→**+0.48** / −0.23→**+0.41**)。
> **但三个方向仍然 REJECT** —— 死因从"没有信号"更正为"**信号真实但太弱,过不了多重检验**"
> (OOS purged-CV Sharpe 0.11–0.34,DSR p 0.02–0.10 @ 有效 N=62,需 ≥0.95)。
> 完整重测见本页末尾「qs-5cu 更正轮(2026-07-20):beta 中性重测」一节。

> 目的:把新合并的闸门工具(PR #368–#373:`cpcv_pbo` / `constrained_mean_variance` /
> `factor_budget_cap` / `roll_spread`;`mean_cvar_portfolio` / `gp_trade_matrix` 属组合层,
> 本轮只验证可导入)在真数据上过一遍完整验尸链。**REJECT 是一等交付物**。
> 三方向 2026-07-09 PIT 复核已全 REJECT(ledger `high52w` 0.45/n=5、`bab` 0.65/n=5、
> `smallcap_lowvol_long`),本轮用新链复核 —— 预期同判,实测同判,~~且这次连正 Sharpe 都没有~~
> (**这后半句被 qs-5cu 推翻:负 Sharpe 是未对冲的做空 beta,不是没信号**)。

收据:脚本 `research/scout_gate_stack_e2e.py`(fornax)· 数字
`research/scout_gate_qsjms_results.json` · ledger `research/ledger/qsjms_*.parquet`
(sweep 4 行 + verdict 1 行 / 候选)。

## 宇宙构成(诚实声明)

- `ohlcv_panels("us.stock")` = EODHD lake(**含退市票**)+ S&P500 **PIT 成员掩码**
  → 生存者无偏;2010-01-04 → 2026-07-02,4150 日 × 787 名(可交易名中位数 486/日)。
- 其上叠 `liquidity_mask`(ADV ≥ $5M,21d,causal)。
- **人工数据审计**(`audit_panels` phantom-move 硬闸在本面板混淆两类事,故 `audit=False`
  + 脚本内更严的复审计,详见脚本 docstring):
  - 剔除 8 个真 artifact 名:EP/GR(错标度垃圾段)、CBE/MYL(并购退市末日垃圾印
    79.4→0.07)、NBL(2013-05-29 未复权 2:1 拆股)、DHR/ARNC/RRD(spinoff 台阶)。
  - 保留 9 个**真实** >50% 单日移动并白名单固化(SIVB/FRC 银行挤兑、2020-03-09 油崩
    APA/OXY、PCG 破产、GL 做空报告、GMCR/MFE/THC 收购溢价);出现未核对新名即 abort。
  - 已开 follow-up 票(raw/clean 层 8 名复权缺陷 + phantom 闸无法区分真崩盘)。

## 战役设计(诚实 n_trials)

3 候选 × 4 配置 = **12**;sweep 每 run 充 `n_trials = 网格 + family 账面`;判决 run 显式充
n_trials=12 且 `use_ledger_trials=True` 吞并 sweep 已花行 → **有效计费 16**(保守)。
统一 book:`panel_signal` 月度分位 L/S(美元中性,gross 1);holding=21;成本
`market="us.stock"` central 档(2.8bps 单边,故 gross≈net+ε)。C7 是 **rank-neutral 简化版**
BAB(正版 Frazzini-Pedersen 按 1/β 缩腿);β 用 126/252d 滚动 vs 等权全场收益,
Vasicek 0.4 向 1 收缩。

## 结果总表(全部 REJECT)

| 候选 | best config | net Sharpe(central) | CSCV pbo | CPCV pbo | 判决 run(n_eff=16) | τ=0.3+cap 净 Sharpe | 终判 |
|---|---|---|---|---|---|---|---|
| C8 52w-high | anchor 126 / frac 0.2 | **−0.098** | 0.724 | 0.667 | REJECT(DSR p=0.018) | —(跳过,信号已死) | **REJECT** |
| C7 BAB(简化) | lb 252 / frac 0.1 | **−0.356** | 0.279 | 0.333 | REJECT(DSR p=0.002) | —(跳过) | **REJECT** |
| C3 low-vol | lb 126 / frac 0.2 | **−0.356** | 0.851 | 0.800 | REJECT(DSR p=0.002) | —(跳过) | **REJECT** |

- 12 个配置**全部负 Sharpe**(−0.098 … −0.454),失败闸全部是 `deflated_sharpe`;
  `data_quality` / `truncation_invariance` / `trade_mode` / `crowding` 全过。
  > **qs-5cu 更正:这 12 个负号是构建 artifact(实现 beta −0.28/−0.54/−0.37 × 市场
  > +14.1%/yr),不是"信号已死"的证据。因果 beta 中性后毛 Sharpe 全部转正。**
- **(d) 构造压力按票据规则跳过**("if everything is dead at (a)-(c), say so and skip —
  do not force it"):换手 QP / 暴露预算救不活一个负 gross 的信号,强跑属于自欺。
  `constrained_mean_variance` / `factor_budget_cap` 的真数据演练留给下一个
  有非平凡 gross 信号的战役。

## 新工具验收结论

- **`cpcv_pbo`** ✅:同一收益矩阵上 CPCV(N=6,k=2,embargo=21;15 splits / 5 paths/config)
  与 CSCV(12 splits)判读一致(0.67 vs 0.72 / 0.33 vs 0.28 / 0.80 vs 0.85)。
  **方法学提醒:PBO 度量的是选型不稳定,不是质量** —— C7 全网格一致地烂,IS 最优 OOS
  排名稳定 → pbo 低(0.33)照样 REJECT;C3 烂且噪 → pbo 0.80。低 PBO ≠ 有 edge。
- **`roll_spread`** ⚠️ 工具本身如约(causal、Roll 约定),但**日线 close 对 S&P500
  大盘股不是量点差的对的仪器**:全 ADV 分位 median-positive 50–110bps(满点差)、
  **无 ADV 梯度**、frac_informative≈0.55(掷硬币)——日频序列协方差被波动率/均值回复
  噪音主导,不是 bid-ask bounce。只能当宽上界读;**不构成对 `cost_profile` 三档
  (0.6/2.8/9.7bps 单边,另测)的证伪或背书**。要量本宇宙的真点差需日内数据。
- **`constrained_mean_variance` / `factor_budget_cap`**:导入与 API 验证 OK(冒烟),
  真数据演练因三候选全死而按规则未跑(见上)。

## 结论(⚠️ 已被 qs-5cu 部分更正,见下一节)

~~三个 scout 候选在 survivorship-free PIT 宇宙 + 真实成本下**连 gross 正号都没有**~~ ——
**这句话是错的**:它们连 gross 正号都没有,是因为账本结构性做空 beta,不是因为信号不存在。
判决(全 REJECT)不变,理由更正为"信号真实但太弱,过不了多重检验"。
新闸门链 e2e 通畅:sweep→CSCV/CPCV→judgment→liquidity 一条链跑通,判决入账。
数据平台附带收获:8 个复权缺陷名被揪出并落票。

---

# qs-5cu 更正轮(2026-07-20):beta 中性重测

> 上面 qs-jms 的判决是对的,**理由是错的**。本节是那个错误理由的更正 + 诚实重测。
> 收据:脚本 `research/scout_gate_beta_neutral.py`(fornax 隔离 worktree `qs5cu_wt`)·
> 数字 `research/scout_gate_qs5cu_results.json` · ledger `research/ledger/qs5cu_*.parquet`
> (19 变体行 + 3 canonical 行;canonical 写回 `qsjms_*` family 以便累计 DSR 跨两轮计费)。

## 为什么要重测

`panel_signal` 建的是**等 gross 的美元中性**多空账本 —— 它保证 Σw=0,**不**保证 Σwβ=0。
对于**按风险排序**的因子(C7 = −beta、C3 = −vol)以及空腿天然偏高 beta 的 C8,这两件事
差得很远。实测三本 `plain` 账本的实现 beta(日收益对等权市场的全样本 OLS 斜率):

| 候选 | plain 实现 beta | plain 毛 Sharpe(全样本) | plain OOS Sharpe | 与 qs-jms 对账 |
|---|---|---|---|---|
| C8 52w-high | **−0.278** | −0.041 | −0.0978 | qs-jms 记 −0.0978 ✅ 逐位复现 |
| C7 BAB(rank) | **−0.541** | −0.303 | −0.3556 | qs-jms 记 −0.3556 ✅ |
| C3 low-vol | **−0.370** | −0.231 | −0.3561 | qs-jms 记 −0.3561 ✅ |

2010-01-04 → 2026-07-02 等权市场 **+14.10 %/yr,Sharpe 0.774**。−0.28/−0.54/−0.37 的
beta 在这段里单是拖累就 −3.9 / −7.6 / −5.2 %/yr。**`plain` 的负号几乎全部是这个拖累。**
(`plain` OOS 逐位复现 qs-jms,说明数据层/构建层与上一轮同源,差异只来自 beta 处理。)

## 五种因果 beta 中性构建(全部严格 ≤ t−1)

| 变体 | 做法 |
|---|---|
| `mkt_overlay` | 排序账本 + 等权市场腿,权重 = −(Σwβ̂)/N,β̂ = 252d 滚动 beta `.shift(1)` |
| `fp_bab`(仅 C7) | 正宗 Frazzini-Pedersen:两腿各按 **1/自己的 beta** 缩放 → 构造上净 beta≡0 |
| `opt_neutral` | 滚动 3y 因果重拟合 `FactorModel`(beta/vol/mom) + `optimize_portfolio(factor_neutral=True, dollar_neutral=True, gross=1)` |
| `cap_{0.0,0.05,0.1}` | `factor_budget_cap` 把 **beta 暴露列**压进 box \|b′w\| ≤ c(z 单位) |

> **更正(qs-pbbj,2026-07-27)**:本轮跑批时上表这一行原写「b 已横截面去均值,故 Σw 不变 →
> 美元中性 + z-beta 中性 ⇒ 原始 beta 中性」——**该断言是错的**。`ctx.expos["beta"]` 在**全**
> 横截面 z-score,再 reindex 到 ≤350 名持仓子集后**不再零均值**,于是投影把 Σw 推偏
> `−λ·Σb`:published `cap_0.0` 的净敞口是 −0.0081 / −0.0055 / **−0.0580**(C8/C7/C3),
> 实现 beta 也因此没归零(下表 −0.104 / +0.008 / −0.094 即已如实记录)。脚本已改为
> `factor_budget_cap(..., demean=True)`(持仓子集内再中心化;对美元中性账本压的是同一个
> 暴露)。**方向性影响**:C8 那条 +0.302 带着 −0.10 的 beta,在 +14.1 %/yr 的市场里被低估
> 约 1.4 %/yr,修正后约 0.4——**离通过所需的 1.40 仍差 3.5 倍,三候选判决全部不变**,
> 变的只是「cap_* 是干净的 beta 中性构建」这个措辞:它不是,它是带残差净敞口的近似。

所有变体 gross 归一到 1(Sharpe 对缩放不变:收益与换手成本同比例缩放)。
风险模型每个截断面板独立重建(harness 会在完整/截尾/5 折共 ~7 个截断上各调一次信号),
所以 `truncation_invariance` 前视闸是**真的在考这套构建**,不是走过场——三候选全过。

## 结果总表(成本 = us.stock central 2.8bps 单边;OOS = purged-CV;DSR 需 p≥0.95)

**净敞口 Σw 是本表的必读列(qs-mrf2 补列)**:gross 全部归一到 1,所以 Σw 直接读作"这本账占用了
多少净资金"。harness **不计融资成本**(`compute_metrics` 的 `risk_free=0.0`),因此 Σw≠0 的行的
Sharpe **不是超额 Sharpe**——白拿了那部分资金的无风险利率,详见下面「净敞口与融资成本」。

| 候选 | 变体 | 实现 beta | **净敞口 Σw** | 毛 Sharpe | 净 Sharpe | 年化换手 | **OOS Sharpe** | DSR p | 判决 |
|---|---|---|---|---|---|---|---|---|---|
| **C8** | plain | −0.278 | −0.000 | −0.041 | −0.073 | 10.7 | −0.098 | 0.006 | REJECT |
| | mkt_overlay | −0.049 | +0.115 | +0.267 | +0.223 | 10.6 | +0.113 | 0.028 | REJECT |
| | opt_neutral | −0.076 | +0.000 | +0.047 | −0.030 | 12.3 | +0.059 | 0.019 | REJECT |
| | **cap_0.0** | −0.104 | −0.008 | **+0.309** | +0.248 | 12.7 | **+0.302** | 0.085 | REJECT |
| | cap_0.05 | −0.117 | −0.007 | +0.284 | +0.226 | 12.7 | +0.262 | 0.068 | REJECT |
| | cap_0.1 | −0.131 | −0.007 | +0.254 | +0.198 | 12.7 | +0.222 | 0.054 | REJECT |
| **C7** | plain | −0.541 | +0.000 | −0.303 | −0.308 | 2.6 | −0.356 | 0.001 | REJECT |
| | mkt_overlay | +0.068 | **+0.429** | **+0.482** | +0.475 | 1.9 | +0.240 | 0.061 | REJECT |
| | **fp_bab** | +0.113 | **+0.635** | +0.459 | +0.452 | 2.7 | **+0.338** | 0.102 | REJECT |
| | opt_neutral | −0.004 | +0.000 | +0.091 | −0.024 | 17.0 | −0.134 | 0.004 | REJECT |
| | cap_0.0 | +0.008 | −0.006 | −0.033 | −0.083 | 3.5 | +0.178 | 0.040 | REJECT |
| | cap_0.05 | −0.004 | −0.005 | −0.084 | −0.134 | 3.4 | +0.115 | 0.027 | REJECT |
| | cap_0.1 | −0.015 | −0.005 | −0.133 | −0.181 | 3.4 | +0.048 | 0.017 | REJECT |
| **C3** | plain | −0.370 | +0.000 | −0.231 | −0.239 | 2.8 | −0.356 | 0.001 | REJECT |
| | **mkt_overlay** | +0.015 | **+0.303** | **+0.410** | +0.399 | 2.6 | **+0.109** | 0.027 | REJECT |
| | opt_neutral | +0.008 | −0.000 | −0.242 | −0.344 | 11.0 | −0.662 | 0.000 | REJECT |
| | cap_0.0 | −0.094 | −0.058 | +0.080 | +0.043 | 5.1 | −0.095 | 0.006 | REJECT |
| | cap_0.05 | −0.110 | −0.055 | +0.046 | +0.012 | 5.0 | −0.135 | 0.004 | REJECT |
| | cap_0.1 | −0.125 | −0.052 | +0.015 | −0.016 | 4.9 | −0.170 | 0.003 | REJECT |

canonical 判决(每候选取 OOS 最好的变体,写回 `qsjms_*` family,`use_ledger_trials=True`
吞并第一轮账本 → **有效 N=62**):

| 候选 | canonical 变体 | OOS Sharpe | DSR p @N=62 | 判决 |
|---|---|---|---|---|
| C8 52w-high | `cap_0.0` | +0.302 | 0.069 | **REJECT** |
| C7 BAB | `fp_bab` | +0.338 | 0.083 | **REJECT** |
| C3 low-vol | `mkt_overlay` | +0.109 | 0.021 | **REJECT** |

**验收检查(构建本身)**:`mkt_overlay` / `fp_bab` / `opt_neutral` / `cap_*` 的实现 beta 从
−0.28…−0.54 压到 **−0.13 … +0.11**,构建目标达成。**但没有一个精确到零**,残差 beta 还值钱:
C7 `fp_bab` 的 +0.113 × 14.10%/yr ≈ **+1.6 %/yr,占它 +4.88%/yr 毛收益的三分之一**
(滚动 beta 系统性低估未来 beta,是 BAB 的经典毛病);`cap_*` 残留 −0.09…−0.13 的原因是
z-beta 在 350 名优化子集上中性、在全横截面上不完全中性。读这些数时要先扣掉这一块。

## 净敞口与融资成本(2026-07-27,票 qs-mrf2 补披露)

上面那句「读这些数时要先扣掉」漏了第二块。**beta 中性 ≠ 美元中性**:`fp_bab` 与 `mkt_overlay`
在压 beta 的同时留下了大额**净多头**,而 harness 的 `compute_metrics` 用 `risk_free=0.0` ——
它自己的 docstring 写明这只对**自融资的市场中性账本**成立。于是这两类变体的 Sharpe 与年化收益
里含有两笔**没有入账**的成本:

| C7 变体 | 净敞口 Σw | 实现 beta | 毛收益 %/yr | 未入账的融资(Σw × ~1.4% 政策利率均值) |
|---|---|---|---|---|
| `fp_bab` | **+0.635** | +0.113 | **+4.88** | ≈ **−0.9 %/yr** |
| `mkt_overlay` | +0.429 | +0.068 | +3.40 | ≈ −0.6 %/yr |
| `cap_0.0`(美元+beta 双中性) | −0.006 | +0.008 | **−0.06** | ≈ 0(真自融资) |

1. **这是 FP-BAB 定义里的项,不是外加的保守假设。** Frazzini-Pedersen 的 BAB 写成
   `(1/β_L)(r_L − r_f) − (1/β_H)(r_H − r_f)`,**超额**收益之差;因为 `1/β_L > 1/β_H`,展开后
   含一项 `−(1/β_L − 1/β_H)·r_f`,正是对净多头收的融资费。本仓的实现跑在**原始**收益上,
   等于把这一项丢了 —— 净多头的无风险利率白拿。2010–2026 美国政策利率均值约 1.4%,
   0.635 × 1.4% ≈ 0.9 %/yr。
2. **高 beta 空腿的借券成本同样没入账**(`fee_bps` 只含佣金/冲击,不含 borrow),量级未测,
   方向确定是继续吃掉收益。
3. **对照组把话说死**:同一信号、同一窗口,做成美元+beta 双中性的 `cap_0.0` 是 **−0.06 %/yr**。
   也就是说 `fp_bab` 那 +4.88 %/yr 里,扣掉 ~1.6 %/yr 残差 beta(上一节)+ ~0.9 %/yr 融资 +
   未计的借券后,剩下能归给「BAB 信号本身」的部分,和双中性版本的 ≈0 是一致的。

**因此 C7 `fp_bab` 的 +4.88 %/yr 毛收益不能读作「信号的收益」**,它主要是一笔免费融资的
63.5% 净多头 + 残差 beta。这条更正**只收紧不放松**:qs-5cu 的 REJECT 判决不变(DSR p=0.102
本来就不过闸),变的是「weak-lead 差一点」这个叙事的强度 —— 连那点毛收益也大半不属于信号。
qs-a0ek 的复核(见 `docs/research-log.md`)已用 Dimson beta 把残差 beta 归零后重判为干净
REJECT;本节补的是**融资**那一半负债。

**已落地为结构性披露**:`quant.experiment.tearsheet` 的标准报告新增 `net_exposure` /
`financing_rate` 两个**必填**字段 + `financing_disclosure` 闸(WARN),`run_experiment` 从实际
OOS 权重量出净敞口写进账本(`ts_net_exposure`)。下一个净多头账本报 Sharpe 时,漏披露这件事
不再需要有人去翻 json 才能发现。

## 诚实 n_trials

**46 = 12(qs-jms 整场)+ 19(本轮闸门变体)+ 15(本轮阶段 d 预算,5 配置 × 3 候选,
不管跑没跑都计费)**。19 个变体 run **每个**都按 46 计费(`use_ledger_trials=False`,
避免同一预算在自己的 family 里反复自我升级);3 个 canonical run 按 46 + 第一轮账本历史
= **62** 计费。本轮判决是**条件在第一轮结果之上**做的,所以两轮必须合并计费。

## 阶段 (d):换手预算扫频(qs-jms 跳过的那一段) — qs-6d25 尺度更正后

只对 OOS ≥ 0.15 的候选跑过闸门变体(C8/C7;C3 闸门 OOS 0.109 曾跳过)。qs-6d25
在 fornax SP500 PIT 上**强制三候选全跑** stage (d),并扫 γ∈{1, 1e4, 1e5} +
`auto_scale_risk_aversion`。全样本、扣 `us.stock` central 成本;**不是 OOS 裁决**。

> ⚠️ **2026-07-21 审计已撤回**原 γ=1.0 角点体制下的 Sharpe/beta 表与「Clarabel 数值
> 脆弱」叙事(误诊;真因=调用方缩放,qs-5qi 已修护栏)。下表是 2026-07-25 qs-6d25
> 重跑(`research/scout_gate_stage_d_qs6d25.py` → `scout_gate_qs6d25_stage_d.json`)。

**对照(γ=1.0 角点体制,复现旧数)**:C8 failed_solves=71 / τ=1.0 net −0.031 /
median_n_held=18;C7 failed=194 / net −0.435 / med_n=2;C3 failed=226 / net −0.207 /
med_n=2。与 qs-5cu 原稿一致 → 角点诊断成立。

**尺度正确带(γ=1e5;failed_solves → 0–1,持仓分散)**:

| 候选 | τ=0.1 | τ=0.3 | τ=1.0 | τ=None | τ=0.3+cap | med_n(τ=1) |
|---|---|---|---|---|---|---|
| C8 净 Sharpe | +0.292 | +0.337 | +0.205 | +0.186 | +0.351 | 111 |
| C7 净 Sharpe | −0.289 | −0.275 | −0.274 | −0.280 | −0.569 | 343 |
| C3 净 Sharpe | −0.188 | −0.213 | −0.193 | −0.195 | −0.193 | 162 |

**答案(尺度更正后仍成立)**:

1. **Clarabel「数值脆弱」叙事正式撤回。** failed_solves 随 γ↑ 从数十/百降到 0–1;
   旧失败计数是角点书 + 紧 τ 下的真不可行,不是求解器病。
2. **换手 MV 仍救不活 C7/C3**:尺度正确后净 Sharpe 全负(−0.19…−0.57)。C8 全样本可到
   +0.2…+0.35,但这是**构造压力、非 OOS 闸**;闸门层 C8 仍是 REJECT(DSR @N=62)。
   不把 stage-(d) 正 Sharpe 升级成存活者。
3. **`auto_scale` → ~342 名持仓**时 C8 τ=1.0 又掉回 ~0、C7/C3 更负——过度分散抹掉
   边际信号。γ 选择本身是自由度;stage (d) 不另开 n_trials 记账(非裁决)。

## 三个可推广的结论(比判决本身更值钱)

1. **美元中性 ≠ beta 中性。** 只要因子与 beta 相关,等 gross 排序账本就带着结构性
   beta 暴露;在一个 +14%/yr 的样本里,这个暴露能把任何边际 alpha 的符号翻过去。
   **任何横截面多空判决,报 Sharpe 时必须同时报实现 beta**,否则读的是 beta 不是 alpha。
2. **不能把 alpha 自己所在的因子中性化掉。** C7 的 alpha ∝ −beta、C3 的 ∝ −vol,
   `optimize_portfolio(factor_neutral=True)` 把 B′w=0 一上,赌注被**精确投影掉**,
   剩下的是噪音:C7 OOS −0.134 / 换手 17×、C3 OOS −0.662 / 换手 11×。
   **风险排序因子的正确中性化是"对冲腿"(`mkt_overlay`)或"腿加杠杆"(`fp_bab`),
   不是横截面投影。** 反过来 C8(52w-high 不是风险因子)上,横截面 `cap_0.0` 才最好
   (0.302 vs overlay 0.113)——beta 在那里是杂质,不是信号。
3. **这轮的死因不是成本。** 毛 vs 净只差 0.01–0.06 Sharpe(central 2.8bps × 换手 2–13×)。
   死因是**量级 + 多重检验**:+1.5 ~ +4.9 %/yr 的毛 alpha、全样本 Sharpe 0.25–0.48、
   OOS 衰减到 0.11–0.34,在 N=62 的通缩下 p=0.02–0.10。**毛残差 Sharpe 转正、
   扣成本还活着、但死在通缩上——这依然是 REJECT,而且是个干净的 REJECT。**

## 判决

**C8 / C7 / C3 三个方向仍然全部 REJECT**,但 qs-jms 给的理由("连正 Sharpe 都没有")
**作废**。更正后的理由:beta 中性构建下三个方向都有**真实但太弱**的残差信号
(OOS 0.11 / 0.34 / 0.11),扛得住成本,扛不住两轮 62 次试验的通缩。

其中 **C7 BAB(`fp_bab`,正宗 Frazzini-Pedersen 构造)是三者里最接近的**:OOS +0.338、
毛 +4.88%/yr、净 +4.80%/yr、换手仅 2.7×/yr、DSR p=0.083。诚实附注:(a) 它是本轮 19 个
变体里的 argmax,post-hoc 选出来的,DSR 正是为此计费的;(b) 它 +1.6%/yr 的收益是残差
beta,扣掉后约 +3.3%/yr;(c) 参数(lb 252 / frac 0.1)沿用第一轮最优,本轮**没有**重扫。
按 podF 的先例记为 **REJECT(weak-lead)**,不作任何部署主张。

**没有制造存活者。** 三个方向都没过闸,记录如实更正。
