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
| CN 商品期货 carry | 已跑闸（见 ledger `cnfutcarry*`） | `research/cn_fut_strats.py` |
| US/全球商品 carry | **DATA_GATED** | `research/us_commodity_carry_data_gate.json` |

fornax 上 `~/dataset/commodities` 只有现货 `value`；EODHD `FUT*.parquet` 是单标的序列，没有多到期曲线。**禁止伪造 PASS**。复活条件：归档 CME/ICE 多到期或 front/back 连续价差到 raw 后再开 `us_commodity_carry` family。
