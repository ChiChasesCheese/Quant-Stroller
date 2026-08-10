# 主账死因分析 2026-08-09:14 个 PASS 里有几个是候选?

一轮 scout 侦察的判决。可复跑脚本:`research/ledger_postmortem.py`(五节,只读主账,
不写任何 ledger 行、不花 trial)。语料 = canonical ledger 478 行 / 144 family /
14 PASS / 464 REJECT。

起因:PR #662(`qs-e1nu.23`,未合并)证明 `arm` 列为空的历史行会冒充 family 榜首,
掩掉之后记分板 PASS 从 7 掉到 4。本轮问的是下一个问题:**申报了、而且申报错了的行呢?**
基于 `arm` 的规则按定义碰不到它们。

## 一 · 死因分布:整套 battery 实际上是一个闸

464 个 REJECT,逐行归因到它失败的闸(扫全部 11 个 `gate_*` 列,不是 `_blocked_by` 的 5 个):

| 闸 | fail 行数 | 占 REJECT |
|---|---|---|
| `deflated_sharpe` | **428** | **92.2%** |
| `overlay_net_gain` | 36 | 7.8% |
| `data_quality` | 3 | 0.6% |

461 行恰好死于 1 个闸,3 行死于 2 个,**0 行「REJECT 但没有失败的闸」**。

**11 个已记录的闸里 8 个从未 FAIL 过任何一行。** `truncation_invariance` / `trade_mode` /
`scoring_coverage` / `crowding` / `realized_beta` / `report_beta_dominated` /
`financing_disclosure` / `plateau` —— 其中 `crowding`(208 warn)、
`report_beta_dominated`(72 warn)、`financing_disclosure`(36 warn)是 **WARN by design**,
按构造就不可能翻判决。#614 批准的**尾部闸从未开过火**:`overlay_claim` 只出现过
`sharpe`(101)和 None(377),`tail` 零次,主账里连 `gate_tail_gain` 这一列都不存在。

### 旧断言「321/343 死于 DSR」今天还成立吗

**成立,而且比例几乎没动。** 今天 428/478 行 = 89.5%,428/464 REJECT = 92.2%;
当时 321/343 = 93.6%。语料从 343 长到 478,结构没变。

### 顺带一个投影洞

`ledger._blocked_by` 只扫 5 个闸,`overlay_net_gain` 不在其中 —— **36 行 REJECT 的死因
记分板报不出来**(显示 `-`,读起来像「没有闸挡它」)。

## 二 · 旧断言「四族策略臂打不过对照却全记 PASS」——**今天不成立了**

`ledger.py` ARMS 注释(约 L498-508)写的那条,逐族用数据复核:

| family | 行数 | 申报 strategy | 其中输给对照 | 其中 PASS | **未申报**却 PASS |
|---|---|---|---|---|---|
| `macro_vol_target` | 9 | 4 | 4 | **0** | 3 |
| `macro_overlay` | 3 | 2 | 1 | **0** | 0 |
| `mvt_` | 3 | 0 | 0 | **0** | 3 |
| `high52w_timing` | 4 | 2 | 2 | **0** | 0 |

**所有申报了 `arm="strategy"` 的臂今天都是 REJECT**,包括全部 7 条输给自己对照的
(delta_sharpe −0.008 ~ −0.110)。`qs-armc` 的 arm 申报 + overlay net-gain 闸在**重跑过的
行上确实生效了**。残留的 6 个 PASS 全部是**从来没重跑过**的 pre-arm 行(arm/stack/benchmark
三样皆空),而且其中两条(`e2e_mvt_raw`、`sc_mvt_mom_raw`)名字里就写着 raw —— 它们是各自
family 的裸腿,也就是对照本身。#662 的投影修法正是冲这一类去的。

## 三 · 「申报成 strategy 的基准」清查 —— 本轮的核心结果

对 14 个 PASS 行打四个互相独立的标记(A/B 只靠行**自己记下的数字**,C 是名字证据,
D 是证据缺席):

| 标记 | 含义 | 命中 |
|---|---|---|
| A `synthetic` | exp_id/family 含 synth\|smoke 却盖了真实 `market=` | 1 |
| B `beta_dominated` | 行自记 `ts_beta_dominated=True`(residual alpha < 半个绝对 Sharpe) | 2 |
| C `control_name` | exp_id 落在本仓自己的对照词表(`base_`/`guard_`/`naked`/`bench`/`raw`/…) | 5 |
| D `unreviewable` | 连 `ts_n_obs` 都没有,判决无法复导 | **11** |
| **四个都不中** | | **1** |

**「申报成 strategy 的基准」= 2 条**,而且恰好是仅有的两条留下了 tearsheet 的可疑行:

| row | sharpe | ts_beta | ts_alpha_sharpe | arm | 闸 |
|---|---|---|---|---|---|
| `cn_ew_bench` / `podM_synthetic_ewbench` | **2.645** | **1.004** | **−3.883** | `strategy` | `report_beta_dominated=warn` |
| `risk_parity` / `risk_parity_sleeve` | 0.688 | 0.939 | **−1.428** | `strategy` | `report_beta_dominated=warn` |

两条都是 beta≈1、residual alpha 为负 —— 按它们自己记下的数字,它们就是基准。
两条都明确申报了 `arm="strategy"`,所以 #662 碰不到。**`cn_ew_bench` 是 #662 修完之后仍然
存活的 4 个 PASS 的第 1 名,占据整个 alpha 榜首。**

### 三道守卫看见了同一行,一道都没拦住

`podM_synthetic_ewbench` 值得单独拆开,因为它同时踩穿三条独立的防线:

1. **数据来源**:它是 podM 那一轮的**合成冒烟 receipt**,`ts_n_obs=450`,却盖着
   `market="cn.stock"`。主账里这样的行有 **16 条**(14 条申报 `arm=strategy`)。
   没有任何字段能让投影层把合成行滤掉。→ `qs-e1nu.36`
2. **计费边界**:同一本 book 在主账里**记了两次**——
   `podM_synthetic_ewbench`(family `cn_ew_bench`,累计收费 **1**,**PASS**)与
   `podM_synthetic_dose_top2pct`(family `cn_billboard_screen`,累计收费 **48**,REJECT)。
   Sharpe `2.6454556481331659` **17 位有效数字逐位相同**,`ts_n_obs`/`ts_beta`/
   `ts_alpha_sharpe`/`ts_cagr`/`ts_max_drawdown`/`lookback`/`holding`/`market`/`stack`/`arm`
   **全部逐字段相同**。唯一的变量是 `family=` 这个自由字符串。
   这是 ledger 无意中给自己跑的一次对照实验:只动一个变量,判决翻面。→ `qs-e1nu.34`
3. **beta 支配**:`gate_report_beta_dominated` 看见了、记了 `warn`,但它 WARN by design。
   而 `harness.py:931-935` 写明落 `ts_*` 列是「so the scoreboard can rank on ALPHA instead
   of an absolute Sharpe」—— `scoreboard()` 从来没读过 `ts_alpha_sharpe`。→ `qs-e1nu.35`

同一形状在 FX 上更直白:Sharpe `0.609106` 在主账里有**四行**,
`fx_value_full_nt2`(n_trials=2)**PASS** / `fx_value_full_nt3`(3)REJECT /
`sleeve_fx_value`(4)REJECT / `fx_value_sweep_3`(9)REJECT。
exp_id 里的 `nt2`/`nt3` 就是 n_trials 本身 —— **有人对闸做了一次敏感性分析,两个分支都入了
账,记分板呈现过闸的那一支**,于是 `fx_value_full` 成了 origin/main 榜上 7 个 PASS 之一。
(这条 book 还叠着 `qs-sbws`:Yahoo FX 日线与 HistData/EODHD 相关只有 0.10/0.18。)

## 四 · 幸存者只有一条,而它早就被退役了

四个标记全不中的 PASS 行只有 **1 条**:`multiasset_tsmom` / `deep_macro_trend_mop2012` ——
OOS 1978-07-20 → 2026-07-06(13412 bars / 53.2 年),sharpe 0.606,`ts_beta` −0.030,
`ts_alpha_sharpe` **+0.638**,`n_trials_effective` 3。478 行里唯一一条**既可复审、又不是
beta、又是正 residual alpha** 的候选。

它账上的 0.606 是毛口径(`ts_financing_rate=0.0`,`ts_financing_undisclosed=True`,
净敞口 **+0.3189**)。`docs/ideas/cross-asset-trend.md` 已经扣过融资并公布 **+0.421**。
本轮发现的是那一页**两条坑自相矛盾**,而矛盾方向值 0.13 的 Sharpe:

- L62-64:「INDX 不含股息也不含融资成本…期货 ≈ 价格收益 +(股息率 − 融资利率),
  **这两项在本样本期内大致相抵**」
- L66-67:「净敞口 +0.32,按 4% 融资算是 1.28%/yr 的未计成本…**必须扣**」

两条不能同时成立。大致相抵 ⇒ 调整 ≈ 0(净 0.606);不抵 ⇒ 残差 = div − fin ≈ −1.3%/yr
(净 **0.548**)。公布的 **0.421 = 融资全扣、股息 credit 记零**,恰好是两条坑都不支持的
那一种组合。口径跨度 **0.186 Sharpe**,而它对 0.46 门槛的全部余量只有 0.146。
混合宇宙里常数口径还必然错:SPGSCI 是超额收益指数(已净掉抵押品收益)、NYICDX 是汇率指数。

**但这不改变那个 family 的判决,所以它不是一条策略处方。** 那一页给的退役理由是**衰减**
不是水平:逐十年 0.27 / **1.45** / 0.92 / 0.61 / **−0.11** / 0.35,过去 16 年加权 ≈ 0.08。
0.42 还是 0.55 都不救它。「研究闸 PASS、不进 dry-run 作独立 sleeve」成立。

## 五 · 处方:本轮不该花 trial

四个标记之后,**主账里可部署的候选是 0 个**,而且卡点**不是测量**:

1. 唯一一条真候选(跨资产趋势)是**确认存在但已衰减**的溢价,退役理由与记分板缺陷无关。
2. 其余 13 个 PASS 全部不是候选:11 条无法复审、2 条按自己的数字就是基准。
3. 92.2% 的 REJECT 死在同一个闸,而八个闸从未开过火 —— 再加一行不会改变这个形状。

所以再花一个 trial 去试**又一个基于价格的信号**,不针对任何一个诊断出来的病因。这与
`qs-knh4` 是同一形状再上一层:唯一效应量明显高于门槛的溢价(卖方差)没有可用数据 ——
那是**数据决策**;而本轮的结论是,在补数据之前,记分板还没法给自己的内容排序。

值得做的是三件**不花 trial** 的事,已立票:

| 票 | 类型 | 内容 |
|---|---|---|
| `qs-e1nu.34` | bug(带探针) | 同一本 book 多次收费,记分板呈现最便宜的那一次 |
| `qs-e1nu.35` | bug(带探针) | 记分板按绝对 Sharpe 排名,行自记的 beta 支配 / 未披露融资不参与 |
| `qs-e1nu.36` | task | 合成数据行带真实 market 戳进主账,无 provenance 可滤 |
| `qs-kuuy.9` | task | carry 口径未定:139 行有 `ts_net_exposure` / 101 行有 `financing_rate` 共用一个口径 |

## 六 · 一条待裁的记忆修正

`project_research_campaign_2026_07` 记着「四次独立构造的效应量全部落在门槛 ±0.15 内」,
读起来像一条**市场事实**。本轮量到:光 carry 口径一项就值 **±0.19**。那条 ±0.15 带里
有多少是市场、多少是测量精度,目前**没有区分过**。`qs-kuuy.9` 修完之后应该回来重读这条。
