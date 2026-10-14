# G10 FX value（发达货币的均值回归）

> 本项目搜遍股票/小盘/crypto/FX 后,曾是**唯一穿过全部四道闸门的策略**(borderline)。也是"在更不拥挤的市场里找 edge"这个直觉的兑现。

>  **2026-06-29 更新:这个 lead 被证伪了。** 在更长、更权威的 **Fed H.10** 日度汇率面板(1975→,样本外 2000-2026)上重测,两种构造的**毛**夏普都只有 ~0.07–0.12,过不了闸门。原来 0.61 的成绩是**旧 Yahoo 2003-2025 短窗口 + 有利的 2010s 样本外半段的 artifact**,在干净长样本上**不复现**。FX value 是真·premium 但太弱,非可部署。这正是"单因子靠不住、要靠[组合](multi-asset-book.md)"的注脚 —— 下文保留作为复盘记录。

## 一句话

发达国家货币(G10)的汇率会**慢慢回归到自己多年的平均水平** —— 太"便宜"的货币(远低于长期均值)做多、太"贵"的做空,赚这个缓慢回归。

## 背后的知识点(从零讲)

**什么是汇率的"贵 / 便宜"?** 一个货币短期会因为情绪、资金流、消息被推得偏离它的"长期合理水平"。衡量"长期水平"最朴素的办法:看它过去几年(这里用 3 年)的平均汇率。**现在比 3 年均值低很多 = 便宜;高很多 = 贵。**

**为什么会回归?** 经济学里叫**购买力平价(PPP)的弱形式 / 真实汇率均值回归**(Rogoff 等):长期看,一个国家的物价和汇率会拉着彼此回到平衡,极端的高估/低估不可持续。这不是天天生效,是**很慢**(以年计)的力量 —— 所以是个低换手、长持有的因子(我们持有 ~17 个交易日才换)。

**横截面做法**:不是单看一个货币,而是把 9 个 G10 货币**排个序**,做多最便宜的一档、做空最贵的一档,**美元中性**(多空相抵,不赌美元整体方向)。这样赚的是"便宜的相对贵的回归",剔掉了大盘式的共同波动。

>  **报价方向要统一**:EURUSD 是"1 欧元值多少美元",USDJPY 是"1 美元值多少日元" —— 方向相反。必须把所有货币换算成"该外币值多少美元"(把 USDxxx 取倒数)才能横截面比较。

## 为什么可能有效?谁在另一边亏?

- **谁在另一边**:追逐短期趋势/消息的资金、被迫调仓的机构、风险情绪驱动的交易者 —— 他们把汇率推到极端,value 投资者在另一边接,等回归。
- **为什么没被套利干净**:FX value 的边际比股票因子薄、回归慢(要拿数年)、且需要承担"便宜可能更便宜"的痛苦期 —— 这种"慢且难受"的因子最不容易被快钱套利。**这正是它在 G10 上还活着、而股票因子全死的原因。**

## 怎么变成一个信号?

```
对每个货币,score = -(log(价格) − log(价格的 3 年滚动均值))
            # 低于均值 → score 高 → 便宜 → 做多
横截面排序,做多 score 最高的 30%、做空最低的 30%,美元中性,持有 ~21 天。
```
严格因果(只用过去的滚动均值)。代码:`research/fx_value_full_e2e.py`。

## 有什么坑?

- **盯住/恶性贬值货币是陷阱**:对一个只跌不回的货币(被钉住的、或像 TRY/ARS 那样结构性贬值的),"便宜"会永远便宜 —— 你做多它一路亏。**必须排除盯住和恶性贬值货币**(我们只用浮动的 G10;[EUR/CHF 2011-2015 SNB 硬顶](../concepts/why-backtests-lie.md)就是这类假象的经典案例)。
- **新兴市场不适用**:同样的构造在 EM FX 上很弱(Sharpe 0.24、COVID -1.59)—— **EM 货币本质是 carry/风险资产**,风险规避时"便宜"的 EM 被砸得更便宜,value 被风险溢价淹没。所以这是**发达 FX 特有**的效应。
- **慢**:回归以年计,要扛得住长期偏离。

## 我们实测的结果

**结论(现行):REJECT / 证伪。** 旧 Yahoo 短窗上的 borderline PASS **不复现**;Fed H.10 长样本(1975→,OOS 2000-2026)毛夏普 ~0.07–0.12。参数扫描(`fx_value_sweep`,lookback × holding 九格)亦**全部 REJECT**(Sharpe 0.39–0.61,无隐藏甜点)。详见页首 2026-06-29 更新。

> **读 ledger 时注意(2026-10-13 对账)**:Fed H.10 长样本重测**没有写 ledger 行**,数字只在本页和
> [playbook](../playbook.md)。ledger 里仍留着旧 Yahoo 窗的 `fx_value_full_nt2`,判决 **PASS**(Sharpe 0.609,
> `n_trials` 2)。同一构造按 `n_trials` 3 记的 `fx_value_full_nt3` 是 REJECT。`quant scoreboard` 会把那行 PASS 显示出来,
> 但它就是下文「历史记录」里那次 borderline,已被证伪,别当现行判决引用。

### 历史记录(为何曾被当成 lead)

旧构造(Yahoo 2003-2025,G10 9 货币)曾穿过 `run_experiment`:
- OOS Sharpe 0.61、Sortino 1.41、MaxDD −17%、胜率 64%、COVID-2020 Sharpe +2.34
- DSR:n_trials=2 → P=0.98 PASS;n_trials=3 → P=0.94 REJECT(卡在 0.95 边界)

**教训**:短窗 + 有利 subsample 可以造出"唯一 lead";换权威长面板立刻打回原形。单因子靠不住——组合纪律见 [多资产 book](multi-asset-book.md);多重检验见 [为什么回测会撒谎](../concepts/why-backtests-lie.md)。

## 延伸

- FX carry 已在本仓库试过并 REJECT(见 [研究总账](../research-log.md)/scoreboard),不是"待做 P0"。
- 对比:[alpha 从哪来](../deep/where-alpha-comes-from.md) · [策略总纲](../playbook.md)。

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
