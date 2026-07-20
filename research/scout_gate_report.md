# qs-jms · scout 候选过新闸门链 e2e(C8 52w-high / C7 BAB / C3 low-vol)

> 目的:把新合并的闸门工具(PR #368–#373:`cpcv_pbo` / `constrained_mean_variance` /
> `factor_budget_cap` / `roll_spread`;`mean_cvar_portfolio` / `gp_trade_matrix` 属组合层,
> 本轮只验证可导入)在真数据上过一遍完整验尸链。**REJECT 是一等交付物**。
> 三方向 2026-07-09 PIT 复核已全 REJECT(ledger `high52w` 0.45/n=5、`bab` 0.65/n=5、
> `smallcap_lowvol_long`),本轮用新链复核 —— 预期同判,实测同判,且这次连正 Sharpe 都没有。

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

## 结论

三个 scout 候选在 survivorship-free PIT 宇宙 + 真实成本下**连 gross 正号都没有**,
与 2026-07-09 死亡地图完全一致(52w = 动量换皮、BAB 干净数据证伪、低波大盘失效)。
新闸门链 e2e 通畅:sweep→CSCV/CPCV→judgment→liquidity 一条链跑通,判决入账。
数据平台附带收获:8 个复权缺陷名被揪出并落票。
