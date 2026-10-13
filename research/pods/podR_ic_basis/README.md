# pod R — CN 股指期货基差 roll-down:多 IC 替代中证500全收益(+ zz1000 sleeve 对冲成本定价)

票 `qs-2ytu.4`(fleet epic `qs-2ytu`)。family **`cn_index_futures_basis`**(新 family,ledger 里没有
CN 股指期货基差方向;只有 `crypto_basis_carry`)。stack `alpha`(增强 beta 的超额腿)。

> **本文件是预注册,在任何真实数据跑之前提交。** 跑完后只追加「结果」一节,不改上面的臂、闸和计费。

## 一句话

想持有中证500 beta 的人,与其买一篮子股票,不如**买 IC 期货 + 把没用作保证金的现金放货币市场**。
只要期货长期**比公允价便宜**(贴水),这份替代每年就多赚一截。本 pod 检验的是这一截**超额**,
不是 beta 本身。

## 机制:谁在付钱?

- **被迫的空头**:中性/对冲产品(量化中性、雪球对冲盘、ETF 套保、zz1000 sleeve 这种多股空指)**必须**
  做空 IC/IM 对冲 beta。A 股融券极贵且几乎不可得,期指是唯一能大规模做空中小盘 beta 的工具。
- **多头稀缺**:反方向的自然多头(用期货替代现货的配置盘)少,且 2015-09 → 2019-04 有交易限制。
- 结果:IC/IM 长期**深度贴水**,远超分红能解释的部分(Cao et al. 2022, CFRI)。多期货的人收的就是
  对冲盘付出的「做空保险费」。期货到期向现货收敛,贴水被**确定性地**兑现(roll-down)。
- **反面**:2023 年后中性产品规模收缩、雪球敲入、交易限制放开,贴水明显收窄 —— 单独报 2023+ regime。

## 预注册设计

### 被判的序列(EXCESS,不是 beta 水平)

每个合约 `c` 在第 `t` 天的超额收益(per unit of capital, notional = 1x):

```
r_c,t = F_c,t / F_c,t-1 - 1                       # 期货同一合约内的价格收益(绝不跨合约拼接)
      + (1 - m_t) * rf_t-1 * Δcal_days / 365      # 未作保证金的现金按 SHIBOR 3M 计息;保证金 m_t 计 0
      - (S_t / S_t-1 - 1 + d_t)                   # 减去指数全收益:价格收益 + 当日除息股息率
```

- `S` = 000905.XSHG(中证500 价格指数)/ 000852.XSHG(中证1000)。数据里**没有全收益指数**,`d_t` 由
  PIT 指数权重(`index_weights/zz500|zz1000`,取 `t` 之前最近一期快照)× `xr_xd` 税前每股派息
  (`bonus_ratio_rmb/10`)/ 成分股前收盘重建 —— 用**税前**口径,让 TR 偏高、超额偏低(保守)。
  逐年股息率作为收据输出。
- `rf` = SHIBOR 3M(`MAC_LEND_RATE` market 5 / term 6),按日历日 ACT/365 计。
- `m_t` = 中金所投机保证金(近似分段:2015-04 10%,2015-08-26 20%,2015-08-28 30%,2015-09-07 40%,
  2017-02-17 30%,2018-12-03 15%,2019-04-22 12%;IM 12%)+ 3pp 期货公司加收,**这部分现金计 0 收益**。
- ledger 的 carry 口径(#730 `CarryConvention`):每个合约列声明为 `excess_return`(序列内已含现金
  计息、已减指数 TR,自融资的替换腿 —— 不再按 UST3M 对净敞口收融资费,那会把美元利率套到人民币上)。

### 换月规则(唯一配置,不扫参)

决策只用 `t` 日收盘可见的信息,权重由引擎滞后 1 bar 生效(`t` 收盘换,`t+1` 起记新合约收益):

1. **何时换**:持有合约距最后交易日 ≤ 7 个日历日(或空仓)时重新选择;否则一直持有。
   不持有到交割日(交割日按指数两小时均价结算,避开)。
2. **选谁**:在距到期 > 20 个日历日、且持仓量 ≥ 该品种当日总持仓 10% 的合约中,选
   **分红调整后年化贴水**最大的:
   `basis_ann_c = [S_t·(1 − D̂_c,t) − F_c,t] / S_t × 365 / days_to_expiry_c`。
   `D̂_c,t` = 去年同一日历窗口 `[t+1−365d, expiry_c−365d]` 的**已实现**指数股息率之和(窗口完全落在 `t`
   之前 → PIT)。这一步把「6 月合约在 5 月的大贴水其实是分红」剔掉,避免为分红季的假贴水换月。
3. 1x 名义,满仓,不择时、不加杠杆。

### 臂(k = 2,全部预注册)

| 臂 | 品种 / 基准 | 地位 |
| --- | --- | --- |
| `ic_rolldown` | IC vs 中证500 TR,2015-04 → 2026-07 | **headline,判决只看它** |
| `im_rolldown` | IM vs 中证1000 TR,2022-07 → 2026-07 | report-only(~4 年太短),但**照样计费** |

两臂都 `n_trials = 2`(本 family 累计,`use_ledger_trials=False`)。之后加任何臂/换任何规则都要加计费。
2× 成本重跑、regime 切片、对冲成本定价都是**同一配置的再评估**,不计新 trial。

### 成本(全口径,不因小资金放宽)

每条腿(开或平)按名义收:佣金 0.5 bps(中金所 0.23 bps + 期货公司)+ 滑点 `k` 跳(IC/IM 一跳 0.2 点,
按当日价折 bps);`k = 2`,在 2015-09-07 → 2019-04-21 交易限制期 `k = 6`(远月流动性枯竭)。
一次换月 = 两条腿,由引擎的 `|Δw|` 在合约列之间自然产生。**2× 成本**:佣金和滑点都翻倍。
没有 `cn.futures` 的 market yaml,所以 `market=None`、`construct=None`、成本以 `fee_bps` 面板显式传入
(`cn.stock` 的手数/涨跌停/印花税物理对期货是错的;同 podK 的做法)。
手数:IC 一手 ≈ 200 元/点 × ~6000 点 ≈ 120 万元,$0.5M 资金约 2–3 手;取整误差只缩放敞口,
报告里给出手数,但不进 Sharpe。

### 通过标准(headline `ic_rolldown`,全部满足才 PASS)

| # | 闸 | 阈值 |
| --- | --- | --- |
| P1 | `run_experiment` 判决(DSR @ n_trials=2 等全部 gate) | `PASS` |
| P2 | 5 折 OOS 超额 Sharpe | ≥ 0.647(breakeven_sharpe(2, 11.2y)) |
| P3 | 最差折 Sharpe | ≥ 0 |
| P4 | 2× 成本 Sharpe | ≥ 0.497(地板) |
| P5 | 2023-01-01 之后超额 Sharpe | > 0(贴水收窄后仍有正 carry,否则「今天不可部署」) |
| P6 | 超额与中证500 日收益相关 | \|corr\| < 0.4(不是伪装的 beta) |

研究 PASS ≠ confirmed:confirmed 还需执行闸(Nautilus / `book_e2e`)。若研究闸过而执行闸在本票内不可行,
判决写「research PASS, NOT confirmed」并说明原因。

### 报告项(不进判决)

- regime 切片:2015-04 → 2015-09-06(上市期)、限制期 2015-09-07 → 2019-04-21、2019-04-22 → 2022-12、2023+。
- 分解:贴水收敛 vs 现金计息 vs 保证金拖累(rf=0 / m=0 两个诊断口径)。
- **zz1000 sleeve 对冲成本**:做空 IM(2022-08 起)/ 做空 IC 的年化基差拖累 = −(多头超额年化均值) + 换月成本,
  按「近月滚动」(对冲盘惯例)与「本规则」两种合约选择分别报;2023+ 单独报。
- 逐年股息率重建收据、逐年平均年化贴水、换月次数。

### 阳性 / 阴性对照(`--synthetic`)

合成指数 + 季节性分红 + 期货定价在公允价 `S·e^{(r−d)T}` 之下再**打 8%/年的持续贴水**(加噪声)→ 超额应显著为正、
harness 应 PASS(阳性对照);同一流水线把贴水设为 0(期货按公允价)→ 超额 ≈ −保证金拖累 → 应 REJECT(阴性对照)。
另做一次**截断不变性自检**:在截断数据上重算持仓路径,必须与全样本路径在截断点前逐日一致。

## 跑法

```bash
uv run python research/pods/podR_ic_basis/eval.py --synthetic      # 本地对照
FORNAX_DIR=workspace/zc/pods-run-podR_ic_basis scripts/pod_fleet.sh deploy
FORNAX_DIR=workspace/zc/pods-run-podR_ic_basis scripts/pod_fleet.sh run podR_ic_basis
```

## 运行记录(预注册之后追加,不改上文)

- **run 1(2026-10-12,@4a275faf)作废**:合约 glob `IC[0-9]{4}.CCFX` 把厂商的拼接连续序列
  `IC8888` / `IC9999`(`IM8888` / `IM9999`)也读了进来;它们的 `end_date` 在遥远的未来,年化贴水
  公式把它们排在第一,规则于是**持有 IC9999 拼接序列整整 11 年**(1 次换月、换手 0)。这违反了预注册的
  「只用单合约、绝不跨合约拼接」,所以那次的数字不是本规则的结果。修复 = 剔除 8888/9999/0000 后缀
  (`CONTINUOUS_SUFFIXES`),规则、臂、闸、成本一概不变,**计费仍为 2**(同一配置的实现缺陷,不是新试验)。
  run 1 的 scratch ledger 已在 fornax 上隔离为 `~/workspace/zc/podR_ic_basis_ledger_INVALID_run1_ic9999_splice`
  (改名保留以备审计,**PM 不要提升这两行**)。run 1 中不受影响的「近月滚动」对冲成本诊断与 run 2 一致性见结果。

## 结果(run 2,@0da9a4be,`results_cn_index_futures.json`)

**判决:research gate PASS — NOT confirmed; execution gate blocked: no cn.futures/CFFEX market yaml + instrument_spec。**
(研究闸 P1–P6 全过;执行闸未跑,见下。)family `cn_index_futures_basis`,n_trials = 2。

| 臂 | 5 折 OOS 超额 Sharpe | 年化超额 | TE | 2× 成本 | 最差折 | DSR p | 2023+ Sharpe | corr(TR) | OOS 区间 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `ic_rolldown`(headline) | **1.367** | +8.09% | 5.95% | 1.355 | +0.797 | 0.997 | +1.043 | +0.09 | 2020-12 → 2026-07 |
| `im_rolldown`(report-only) | 1.934 | +13.05% | 6.66% | 1.918 | +1.299 | 0.987 | +1.934 | −0.06 | 2024-07 → 2026-07 |

IC 分折(OOS):2.60 / 1.32 / 0.80 / 0.82 / 1.62;年化超额 13.4% / 6.6% / 5.3% / 5.7% / 9.5%。
harness 的锚定前推只给后半段打分(2020-12 起),所以 2015–2020 只能看**全样本路径**(规则不拟合任何参数,
这是合法的 report-only 视图,不进闸):上市期 2015-04→09 Sharpe 0.08(+2.6%/年,股灾基差剧烈波动)、
限制期 2015-09→2019-04 **2.24(+21.9%/年)**、2019-04→2022 2.10(+11.9%)、2023+ 1.04(+6.5%)。
全路径分解(年化):期货相对现货价格收敛 +12.5%,付给基准的股息 −1.3%,现金 SHIBOR +2.7%,
保证金拖累 −0.6%,换月+交易成本 −0.2% → 净 +13.1%。规则年均换月约 5 次,成本几乎不咬肉,
所以 2× 成本只把 Sharpe 从 1.367 压到 1.355。

**zz1000 sleeve 对冲成本(做空方年化拖累,report-only)**:做空 IM 近月滚动 **9.7%/年**(2023+ 9.5%),
做空 IC 近月滚动 13.5%/年(2023 前 16.7%,2023+ 6.5%)。也就是说 sleeve 的市场中性版每年要先付掉
约 10% 的基差 —— 这正是 `cn_zz1000_futures_hedge` 中性版死掉的量级。

**换月规则 vs 近月**:按「分红调整年化贴水最大」选合约和老实滚近月,收的基差几乎一样(13.47% vs 13.52%/年),
规则的唯一好处是换月少一半、成本低一半。超额来自贴水本身,不是选合约的技巧。

**执行闸**:`book_e2e` / `BookNautilusEngine` 需要 market yaml + `instrument_spec(market)`,仓内没有 `cn.futures`
市场(用 `cn.stock` 会把股票的 100 股手数、涨跌停、印花税套到期货上,是错的)。补一个 CFFEX 市场配置超出本票范围
→ **research gate PASS — NOT confirmed; execution gate blocked: no cn.futures/CFFEX market yaml + instrument_spec**。

**已知局限**:收盘价而非结算价(2016 前期指 15:15 收盘、现货 15:00,只添噪声不添偏差);股息由 PIT 权重 × `xr_xd`
税前派息重建(中证500 逐年 0.5%–2.1%,早年可能略低估 → 超额略高估,量级 <0.5%/年);保证金表是近似分段;
$0.5M 约 2.4 手 IC,手数取整只缩放敞口。尾部风险真实存在:基差在股灾/限仓期间可以一天扩大几个点(2015 上市期 Sharpe 仅 0.08)。

## 执行闸预注册(qs-2ytu.4 续,2026-10-12,在真实数据跑之前提交)

研究闸已过(#734)。本节只做**执行测量**,不新增任何 alpha trial(计费仍为 2):权重面板就是上面预注册的
`ic_rolldown` 换月规则(`exec_e2e.py` 直接 import `eval.make_signal` / `eval.build_bundle`,不重写),
合约就是同一批 CFFEX 单合约,只是现在经由仓内新增的 `cn.futures` 市场读入
(`config/markets/cn_futures.yaml` + `CNFuturesSource`:乘数 200、跳 0.2、±10% 涨跌停 —— 三者已用 fornax
归档数据核实;费 0.5 bps/边 = 中金所 0.23‱ + 期货公司)。

- **引擎**:`book_e2e_check(market="cn.futures")` → `BookNautilusEngine`。一手 = 200 指数单位(`lot_size`),
  **整数手**,不因小资金放宽、不缩乘数。期货按**全额资金**持有(向量与事件两条路径一致),所以 gap 只量执行。
- **资金**(三档,全部预注册):**headline CNY 3.5M(≈ $0.49M)**;CNY 500k(引擎默认单位,< 1 手 → 预期不可部署,
  如实报告为颗粒度结论);CNY 100M(去掉颗粒度的纯执行诊断,不是部署主张)。
- **窗口**:全样本 2015-04 → 2026-07 与 OOS 2020-12-02 → 2026-07(研究闸的打分区间)。
- **执行闸通过标准**(全部满足 ⇒ 执行 PASS ⇒ 与研究 PASS 合并为 **confirmed**):
  E1 headline 全样本 `|gap| ≤ 200 bps/年`(`book_e2e_check` 默认阈值,不改);E2 headline OOS 同上;
  E3 headline 资金下始终 ≥ 1 手可部署(无 `lot` 跳过)。
- 报告项(不进判决):成交笔数、成交手数、持仓手数区间、佣金(CNY 与 bps/年)、取整残差名义额、
  `fee + slippage = 1.5 bps` 的同面板成本敏感性、执行后隐含 OOS 年化超额 = 研究 OOS 年化超额 + OOS gap。

## 执行闸结果(2026-10-12,输入 dump @569d71f4,`results_exec_e2e.json`)

> **更正(PM tick 4,2026-10-13;qs-2ytu.12 / bug qs-6ig8):confirmed 已撤回。**
> 下表 OOS 行的 −107 bps 是**测量缺陷**:OOS 切片权重配全历史 bars 传给 `book_e2e_check`,`compute_metrics` 按
> `len(equity)`(2746 根,其中前 1373 根空仓平线)年化,gap 被稀释约一半。bars 裁到 OOS 窗口后(podW #739 逐位复现):
> 向量 +10.99%、e2e +8.74%、**gap = −224.7 bps/年 > 预注册 E2 阈值 200 ⇒ E2 FAIL(warn)**。E1 全样本 −123.8、E3 不受影响。
> 状态 = **research PASS(#734),execution FAIL on E2(整手颗粒度:CNY 3.5M 只持 2–3 手 IC,~13% 剩余现金闲置)⇒ NOT confirmed**。
> 契约缺陷已立票修复(`book_e2e_check` 现在只在权重面板自身区间上度量,qs-6ig8,#741);可部署书(IC 整手 + 510500 剩余)
> 按本节原阈值的重判见 `research/pods/podX_ic_regate/`。下面保留原文与原数字供审计。

~~**判决:research PASS + execution PASS, honesty pre-gate PASS ⇒ confirmed。**~~(已撤回,见上)
(执行闸 E1–E3 全过 —— 原文;E2 实为 −224.7,见上;`promote()` 的 honesty 前置闸见下节,是 PM 在预注册之后追加的检查,通过。)
计费仍为 2(同一权重、同一批合约、同一换月规则;无新臂)。引擎 = 仓内锁定的 nautilus-trader 1.221.0(本地跑;
fornax 只负责 dump 输入,它的 zc 环境是 1.230.0)。

| 资金 | 窗口 | 向量 CAGR | e2e CAGR | gap bps/年 | 判定 | 成交笔数 | 持仓手数 | 平均/最低部署比例 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **CNY 3.5M(≈$0.49M,headline)** | 全样本 2015-04→2026-07 | +11.43% | +10.20% | **−123** | ok | 113 | 2–7 | 89% / 65% |
| **CNY 3.5M(headline)** | OOS 2020-12→2026-07 | +5.33% | +4.26% | **−107**(稀释;按窗口 **−224.7 ⇒ warn**) | ~~ok~~ | 35 | 2–3 | 82% / 60% |
| CNY 500k(引擎默认单位) | 全样本 | +11.43% | 0 | −1143 | warn | **0** | 0 | 一手都买不起(57 次 `lot` 跳过) |
| CNY 100M(纯执行诊断) | 全样本 | +11.43% | +11.42% | −1.6 | ok | 113 | 64–230 | 99.6% |
| CNY 100M(纯执行诊断) | OOS | +5.33% | +5.30% | −2.6 | ok | 35 | 78–121 | 99.6% |

(CAGR 是被交易的那条腿 —— 全额资金多头滚动 IC 的**价格收益**,含 beta;不是研究闸的超额序列。)

- **gap 拆解(OOS)**:−107 bps = **整手颗粒度 −104** + 纯执行保真 −2.6。撮合本身几乎无损;缺口来自 CNY 3.5M 只能买
  2–3 手(一手 IC ≈ CNY 1.0–1.3M),平均只部署 82% 名义,剩下现金在引擎里不计息。
- **成本**:headline 全样本佣金 CNY 26k(0.5 bps/边,约 6.6 bps/年·初始资金);同面板 `fee+slippage = 1.5 bps` 敏感性
  gap −119 bps、e2e CAGR +10.13%,仍 ok。换月 ≈ 5 次/年,成本不咬肉。
- **执行后隐含 OOS 年化超额**(预注册口径 = 研究 +8.09% + OOS gap)= **+7.02%/年**。这是保守口径:真实账户里
  没买成期货的那 18% 现金会放货币基金/ETF,颗粒度缺口的大部分可以收回。
- **颗粒度结论(容量的反面)**:$0.5M 以下这条腿**只能用 2–3 手表达**,部署比例在 60–100% 之间随 NAV 和点位跳动;
  CNY 500k(≈$70k)以下**完全不可部署**。不缩乘数、不放宽整手。
- 报告项:`promote()` 的 BookCandidate 执行规则(book 判定 ok 且 e2e Sharpe ≥ 0;headline e2e Sharpe 0.51)满足。
  `promote()` 的 honesty 前置闸见下节「honesty 前置闸」。

### 执行闸里发现并修掉的缺陷(新代码,不是既有 bug)

第一次 dump 的 bars 成交量是**合约数**,而引擎按**指数单位**(一手 = 200 单位)下单:Nautilus 的盘口按 bar 成交量
铺深度,于是把每张换月单拆成两笔、后一笔差一跳(40/133 笔成交),100M 诊断的纯执行 gap 被抬到 −6.6 bps。
`CNFuturesSource` 改为输出指数单位成交量(合约数 × `contract_size`,与其他市场一样 close × volume = 成交额),
重 dump 后 0 笔拆单、诊断 gap −1.6 bps。这是本 PR 新增 adapter 的单位约定缺陷,修复与回归测试同在本 PR
(`test_volume_is_in_index_units_so_close_x_volume_is_turnover`),不立 bug 票。

## honesty 前置闸(`promote()` 的研究幸存者前置闸,PM 追加,2026-10-12)

被检序列 = #734 headline 的 **OOS 超额收益流**(多滚动 IC − 中证500 TR,扣费、扣融资后),经 harness 的 stage A
(`precompute_experiment`,与 `evaluate_arm` 同一组参数)在 fornax 重建 —— **不写 ledger、不计新 trial**;重建 Sharpe
1.3666596 与 #734 逐位一致。`honesty_report(prob=0.95, n_trials=2, periods_per_year=243)`(同研究闸):

| 项 | 值 |
| --- | --- |
| OOS 区间 / 样本 | 2020-12-02 → 2026-07-31,1373 日 = 5.65 年 |
| naive Sharpe | 1.360 |
| Lo 自相关修正 Sharpe | 2.676 |
| PSR(P[真 Sharpe > 0]) | 0.9994(≥ 0.95) |
| MinTRL | 1.47 年(实有 5.65 年) |
| Harvey-Liu haircut(k=2) | 比例 6.3% → 存活 Sharpe **1.274** |
| **significant** | **是** |

⇒ **honesty pre-gate PASS**;~~连同研究 PASS(#734)与执行 PASS:research PASS + execution PASS, honesty pre-gate PASS ⇒ confirmed~~
(执行 E2 实为 FAIL,confirmed 已撤回,见「执行闸结果」顶部更正;honesty 前置闸只关研究序列,结论不变)。
注意 Lo 修正把 Sharpe 抬高而不是压低:日度超额呈**负自相关**(基差噪声逐日回吐),所以 naive 年化反而低估了它;
判决不依赖这一项 —— PSR 与 haircut 都用 naive Sharpe,单独也过。
