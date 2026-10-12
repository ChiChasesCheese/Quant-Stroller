# 中国商品期货 carry(期限结构溢价)

## 一句话

期货合约有"近月"和"远月"两个价格:当近月比远月贵(市场急着现在就要货),做多它往往能赚"展期收益"——我们在 55 个中国商品期货品种里,买期限结构最陡峭向下的、卖最陡峭向上的。

## 背后的知识点(从零讲)

- **期货**:约定未来某天按约定价买卖商品的合约。同一个商品同时存在多个到期月的合约,各有各的价格。
- **期限结构**:把不同到期月的价格连成一条线。远月更贵叫 **contango**(正向市场,常见于仓储成本主导时);近月更贵叫 **backwardation**(反向市场,常见于现货紧缺时)。
- **展期收益(roll yield)**:期货到期时必须"换月"(卖掉近月买远月)。在 backwardation 里,远月更便宜,换月相当于低买——即使现货价不动,多头也持续赚这个差价;contango 里则持续亏。
- **carry 因子**:横截面比较所有品种的期限结构斜率,做多最 backwardation 的、做空最 contango 的。这是 Koijen 等人《Carry》(2018)里跨资产最稳健的因子家族之一。
- **我们的 carry 度量**:jqdata 提供每个品种的主力连续合约(8888)和 9999 连续。`carry = (9999 − 8888)/8888`,信号做多 **−carry**。**二轮实测修正了对这个字段的理解**:9999 并不是"全期限加权指数"——逐日对拍逐合约数据发现,9999 就是**当日主力合约的未复权真实价**(与 OI 最大合约收盘价逐位相等),而 8888 是**换月复权拼接**后的序列。所以 `(9999−8888)/8888` 度量的不是当下的期限结构斜率,而是**自上市以来的累计展期收益**——排序意义变成"做多长期处于 backwardation 的品种",一个慢变的 carry 持续性因子。它恰好比真正的瞬时斜率(见下)好用得多。

## 为什么它可能有效?谁在另一边亏钱?

另一边是**必须交易的商业套保盘**:生产商(矿山/农户)必须卖远月锁定销售价,消费商必须买近月保供应——他们付溢价买"确定性",不追求期货本身赚钱。凯恩斯叫它 normal backwardation:投机者收的是**向套保者提供保险的保费**。这个故事在中国商品市场额外成立:产业客户占比高、参与结构受限,保费未必被套利干净。

## 怎么把它变成一个信号?

每月初,取各品种 carry 的 5 日均值(去单日噪声),横截面排名:做多最负的 1/3(backwardation),做空最正的 1/3(contango),美元中性、总仓位 1,持有一个月。严格因果:只用截至当日的 carry。

## 有什么坑?

- **连续合约的计价改制断点**:真实案例 FB(纤维板)2019-12-03 大商所改交易单位,"连续"序列一天+1364%——这不是行情,是两条不同计价序列拼接。`cn_futures_panel` 的 `_truncate_at_discontinuity` 只保留当前计价制度段(这个坑正是 data_quality 闸在本轮实测里抓出来的)。
- **"经济上更干净"不等于更赚钱**:二轮把 carry 换成教科书式的 OI 加权远月 vs 主力年化斜率(逐合约构造),结果 **−1.46**——瞬时斜率被近月合约的日历价差噪音主导(年化因子 12/Δ月 放大了 1-2 个月价差的抖动),在中国商品上反着走。累计展期收益(一轮定义)反而是更稳的排序器。
- **多重检验**:carry 方向两轮共 7 个 effective trials,DSR 的累计惩罚是真实的——不许扫参数把它凑过线。二轮还实测到累计 DSR 的一个特性:某条路径的大负 Sharpe(斜率 −1.46)会把 family 实测离散推高,后续路径面对的 expected-max 基准随之飙升(tranche 版 net 1.15 也只拿到 DSR 0.153)。顺序是预注册的,判决如实。

## 我们实测的结果

2016→2026,55 品种(volume 过滤后),`run_experiment` 完整闸门(purged-CV / DSR / 成本):

| 实验 | 毛 Sharpe | 判决 |
|---|---|---|
| carry @5bps(`cnfutcarry05`) | **+0.99**,胜率 54.6% | **REJECT**——DSR 0.92 < 0.95(试验数惩罚下差一口气) |
| carry @10bps 压力档 | +0.88 | REJECT(成本稳健性好) |
| 12-1 横截面动量(`cnfutxsmom05`) | −0.56 | REJECT(死,与全球"动量=beta"主线一致) |
| carry×动量融合 | +0.27 | REJECT(被动量拖死) |

**二轮(2026-07-13,票 qs-cj7)**:三条预注册路径(禁扫参),audit 55/55 品种 0 FAIL(179 坏 tick 行掩码处置),effective trials 从一轮累计续算(5/6/7):

| 路径 | OOS Sharpe net@5bps | @10bps(2×) | DSR | 最差 fold | 判决 |
|---|---|---|---|---|---|
| ① 历史前推 2005→(OOS 窗扩到 10.8 年) | +0.67 | +0.55 | 0.832 | +0.20 | **REJECT** |
| ② OI 加权远月斜率(瞬时期限结构) | **−1.46** | −1.52 | 0.000 | −2.58 | **REJECT** |
| ③ 一轮信号月内 tranche 化 K=4 | **+1.15** | +1.04 | 0.153 | +0.07 | **REJECT** |

**诚实读法(方向封存)**:① 说明一轮的 0.99 有相当一部分是时段运气——把 OOS 窗从 5.3 年扩到 10.8 年,net Sharpe 稀释到 0.67(2015-2020 段 carry 弱);② 证明"经济上更干净"的瞬时斜率在中国商品上反而亏钱,一轮的累计展期收益定义才是有效排序器;③ tranche 化确实消解 timing luck(net 1.15、2× 成本存活、最差 fold 仍正、MaxDD 5.3%)——它是这个方向最好的构造,但两轮 7 个 effective trials 的累计 DSR 惩罚(叠加 ② 大负值推高的实测离散)之下 0.153 << 0.95。**除非出现全新的经济机制或独立数据源(那将是另一个 family),此方向不再投入试验预算。**收据:`research/cn_fut_strats.py`(一轮)、`research/cn_fut_carry_round2.py` + `research/cn_fut_round2_results.json` + `research/cn_fut_round2_report.html`(二轮),ledger `cnfut*`/`cnfut2*`,判决入[研究总账](../research-log.md)。

**三轮(2026-10-12,票 qs-2ytu.2,pod U,#737)**:podT(qs-2ytu.6)证明逐合约档案从 2005 起就在
fornax 上之后重开,**一个**预注册臂,k = 14 继承 + 1 = **15**。和前两轮的根本区别是**度量**:
逐合约文件(绝不碰 8888/9999)、**结算价**(`settle(t) = pre_close(t+1)`)、只用成交量与持仓量
都 > 0 的合约、改码 lineage 串起、按持仓量换月且换月跳空不进收益、2016 前涨跌停带从前结算重建、
锁死日不可成交、全费用(1.5bp/腿 + 1 跳,换月两腿)。信号 = 两个持仓量最大的可持有合约之间的
年化对数价差(**瞬时斜率**),月度三分位多空。2006-01 → 2026-07,80 个 lineage。

| 指标 | 值 |
|---|---|
| 5 折 OOS net Sharpe(2016-04 → 2026-07) | **0.81**(年化 4.2%,波动 5.1%) |
| 分折 | 1.11 / 0.81 / 1.76 / **−0.33** / 0.55 |
| 2× 成本 / 毛 | 0.67 / 0.96 |
| 全路径 net 2006–2015 / 2016+ | **0.90 / 0.88** |
| DSR p @ k=15(OOS 10.3 年,breakeven 1.07) | **0.81** |
| 判决 | **REJECT**(`deflated_sharpe` + 最差折 < 0) |

**诚实读法**:carry 溢价真实存在、跨两个十年都稳(≈0.9 net,正好落在文献 0.75 毛附近),死因是
**算术不是信号**——harness 只给后半段(10.3 年)打分,k = 15 要 1.07。二轮那条「瞬时斜率 −1.46」
是**脏度量**(收盘价、含零成交占位行)造出来的;用活跃合约的结算价量,同一个经济量是 +0.81。
上面「经济上更干净不等于更赚钱」那条坑应读作「**脏**的斜率亏钱」。本 family 在现有 harness 下
**不再加臂**(每加一臂只会抬高门槛);下一步若有,应是 book/sleeve 层面的分散化问题。
收据:[`research/pods/podU_cn_fut_carry06/`](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/research/pods/podU_cn_fut_carry06)
(README 预注册 + 结果、`results_cn_futures.json`)。

## 延伸

- Koijen, Moskowitz, Pedersen, Vrugt — *Carry* (JFE 2018):跨资产 carry 的定义性论文
- 相关思路:[多资产组合 book](multi-asset-book.md)(商品动量 sleeve)、`bond_carry` / `fx_carry`(ledger 中的姊妹 family,均 REJECT)
- [术语表](../reference/glossary.md)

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
