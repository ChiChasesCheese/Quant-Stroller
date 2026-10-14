# 美/全球商品 carry sleeve（data-gated）

## 这是什么（一句话）

想吃商品期货曲线的 **roll yield**（近月相对远月便宜时做多 backwardation、贵时做空 contango），作为与股债低相关的卫星 sleeve。

## 背后的知识点

期货价格常含「持有成本 / 便利收益」。近月比远月贵（backwardation）时，滚仓往往有正的 roll yield；contango 相反。这与「现货涨跌」不是一回事——只看现货指数无法诚实估计 roll。

## 为什么可能有效 / 谁在另一边亏

商业套保者与库存持有者把风险甩给投机者；投机者要求风险溢价。边缘会随拥挤与监管变化。

## 怎么变成信号

经典做法：横截面上按 carry（近−远）/近月 排序，多 backwardation、空 contango，月频再平衡。CN 腿已用主力 8888 vs 指数 9999 实现（见 `research/cn_fut_strats.py`）。

## 有什么坑

- 用现货序列假装 carry → 测的是动量/通胀 beta，不是 roll。
- 单连续合约价格不含展期损益分解。
- 成本与保证金在商品上不低；过闸必须用真实 `cost_profile`。

## 我们实测的结果

| 腿 | 状态 | 证据 |
| --- | --- | --- |
| CN 商品期货 carry | 已跑闸，三轮全 REJECT（ledger `cnfutcarry*` / `cnfut2*` / `podU_*`） | [CN 商品期货 carry](cn-futures-carry.md) |
| US/全球商品 carry | **DATA_GATED**（2026-07-19） | `research/us_commodity_carry_data_gate.json` |
| 全球期货截面 carry（IB 逐合约，17 品种，2.85 年） | REJECT（2026-07-31，ledger `futures_xs_carry`） | [全球期货截面 carry](global-futures-carry.md) |

fornax 上商品区只有现货 `value`；EODHD `FUT*.parquet` 是单标的序列，没有多到期曲线。**禁止伪造 PASS**。复活条件：归档 CME/ICE 多到期或 front/back 连续价差到 raw 后再开 `us_commodity_carry` family。

（2026-10 更新：两处后续。① IB 到期合约档案给了 17 品种逐合约数据，但只有 2.85 年深度；净 0.675 拆开是能源赌注（能源占 137%），REJECT，见[全球期货截面 carry](global-futures-carry.md)。US/全球腿的**长历史**多到期面板仍然缺，本页 DATA_GATED 对长样本仍成立。② 上面 CN 腿用的 8888 vs 9999 定义后来被证实大半是主力连续换月跳空假象（1.15 → 0.318，见 [CN 席位持仓流](cn-futures-member-flow.md)）；三轮改用逐合约结算价重做，OOS 0.81、DSR p 0.807 @k=15，仍 REJECT。）

---

## 深入讲解：Carry、期限结构与 DATA_GATED

### 1. 现货收益 ≠ 期货 carry

持有实物商品有仓储、保险、便利收益（convenience yield）。期货曲线把这些折进不同到期的价格。投资者滚仓时，从近月换到次近月，会锁定一笔近似「曲线斜率」的损益——这才是 **roll yield / carry**。若你只有现货指数日线，回测到的是商品 beta 与动量，**名字叫 carry 也是假的**。

### 2. Contango / backwardation（直觉）

- **Contango**：远月 > 近月 → 滚仓常像「高买低卖」，roll 为负（多头吃亏）。
- **Backwardation**：近月 > 远月 → 滚仓常有正 roll（多头受益）。

横截面 carry 策略在品种之间比较这条斜率，而不是赌单一品种的现货方向。

### 3. 为什么「一根连续合约」也不够

vendor 的 `FUT*` 连续价往往已经把展期规则焊进价格，但**不暴露** front/back 价差，你无法：

1. 按日重算真实可交易的日历价差；
2. 区分「价格涨了」与「曲线形状变了」；
3. 对冲近月 beta、只留纯 carry。

CN 腿能跑，是因为 jqdata 提供了主力/指数等多序列可构造近似期限结构；US 侧在 fornax 探测结果见 `us_commodity_carry_data_gate.json`。

### 4. DATA_GATED 与 REJECT 的区别（研究纪律）

| 标签 | 含义 | 能否写 ledger PASS/REJECT |
| --- | --- | --- |
| **REJECT** | 数据够、闸门跑完、假设被证伪或不够强 | 能（诚实负结果） |
| **DATA_GATED** | 关键输入契约缺失，**禁止**用代理序列装成已测 | **不能**伪造判决 |

把缺曲线写成 REJECT 会污染死亡地图（好像「carry 在美盘无效」），其实只是「没测到」。把现货夏普写进 ledger 当 carry PASS 则是更重的学术不端。本票正确交付是 **ideas 页 + 探针 JSON + follow-up 归档票**。

### 5. 复活清单（给数据工程）

1. raw 下落盘 CME/ICE **多到期**结算价（或可靠 front/back continuous）。
2. 适配器产出 panel：`near` / `next` / `carry = (near-next)/near`（定义写死并测）。
3. 再用 `run_experiment` 开 `us_commodity_carry`，与 CN `cnfutcarry*` 分 market 记账，勿混 family 名。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [想法库总览](index.md) · [catalog · Carry](../catalog/03-carry.md) |
| 下游 | [CN 商品期货 carry](cn-futures-carry.md) · [研究总账](../research-log.md) |
| 同域 | [策略家族图谱](../reference/strategy-families.md) · [playbook](../playbook.md) |
| concepts | [危机凸性](../concepts/crisis-convexity-vs-short-premium.md) · [多重检验](../concepts/multiple-testing.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [数据仓库](../deep/data-warehouse.md) · DATA_GATED ≠ REJECT
- **证据:** 页内探针 JSON;闸门 [`experiment/gates.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/experiment/gates.py)
