# 52 周高点动量(52-Week High)

> George-Hwang (2004)。一个基于"锚定心理"的动量变体。

## 一句话

买那些**离自己过去一年最高价最近**的股票,赌它们继续创新高。

## 背后的知识点(从零讲)

**锚定效应(anchoring)**:人脑爱拿一个显眼的数字当参照。对股票,**52 周最高价**就是这么个心理锚。George-Hwang 的洞察:当利好消息把一只股票推到接近年内高点时,投资者**因为"它已经很贵了"而犹豫不敢追** → 价格对利好**反应不足** → 之后慢慢补涨。所以"接近 52 周高点"本身就是个动量信号,而且作者声称它**比普通价格动量更干净**(因为锚是个绝对参照,不受历史涨幅绝对值影响)。

## 为什么它可能有效?谁在另一边亏?

和动量同源(反应不足),但触发点是"接近锚"而非"过去涨幅大"。理论上比普通动量更稳,因为它不受"从多低涨上来"的影响 —— 一只从废墟涨 300% 的票和一只稳步创新高的票,普通动量都给高分,但 52wh 只认"离高点多近"。

## 怎么把它变成一个信号?

每只股票算 **比值 = 当前收盘 / 过去 252 日最高收盘**(越接近 1 越接近高点)。横截面排序,买比值最高的 top-K。严格因果(252 日最高用 $\le t-1$ 的数据)。

## 有什么坑?

- **和普通动量高度相关**:这是它最大的风险。如果它只是动量换了个皮,就不该单独占一个策略位。**必须证明对普通动量有增量价值**,否则拒。
- **需要 PIT universe**(横截面因子的通病)。
- **复权价的微妙**:"距高点比值"用哪个价要小心(复权会改变历史绝对价位)。

## 我们实测的结果

**结论:REJECT —— 而且 George-Hwang"统治普通动量"的主张被证伪。** 两轮实验:

1. **幸存者 universe**:长多 Sharpe 0.59,与普通动量 corr **0.82** 且更差 → "动量换皮"。
2. **去偏差 PIT + 复权**(穿过 `run_experiment`):长多 Sharpe **0.45**,L/S 价差 −0.26,与普通动量 L/S corr 0.81,**incremental value 为负**。

更宽、更干净的 universe **没救活它** —— 反而给了更干净的拒绝理由:在流动大盘股上,52wh 锚定效应早被套利,沦为一个相关、更低 Sharpe 的动量克隆。唯一失败闸门是 Deflated Sharpe(标准化口径),`data_quality`/`truncation` 都过。

**2026-07-20 复核(qs-jms 新闸门链 e2e)**:survivorship-free PIT + ADV≥$5M 掩码 + central 成本,anchor{126,252}×frac{0.1,0.2} 四配置全负(best −0.098),CSCV/CPCV pbo 0.72/0.67,DSR p=0.018 @n_eff=16 → 同判 REJECT。ledger `qsjms_c8_52w_high_*`。

### ⚠️ 2026-07-20 更正(qs-5cu):那个 −0.098 有一半是账本在做空大盘

`panel_signal` 建的是**美元**中性账本(Σw=0),不是 **beta** 中性账本。52wh 的空腿(离高点最远的票)系统性偏高 beta,于是整本书实现 **beta = −0.278**;同期等权市场 +14.10%/yr(Sharpe 0.774),光这段做空 beta 就是 **−3.9%/yr**。用因果(严格滞后)beta 中性构建重跑五类共 6 个变体:

| 构造 | 实现 beta | 毛 Sharpe | 净 Sharpe | 年化换手 | OOS Sharpe | DSR p @N=62 |
|---|---|---|---|---|---|---|
| 原美元中性账本 | −0.278 | −0.041 | −0.073 | 10.7× | −0.098 | 0.006 |
| **`factor_budget_cap(0.0)`** | −0.104 | **+0.309** | **+0.248** | 12.7× | **+0.302** | 0.069 |
| 市场腿对冲 | −0.049 | +0.267 | +0.223 | 10.6× | +0.113 | 0.028 |
| `optimize_portfolio(factor_neutral)` | −0.076 | +0.047 | −0.030 | 12.3× | +0.059 | 0.019 |

**判决仍是 REJECT,理由更正**:不是"连正号都没有",而是 **beta 中性后残差信号真实(毛 +1.82%/yr)但太弱** —— OOS +0.302 扛得住成本(毛净差 0.06),过不了两轮 62 次试验的 DSR 通缩(p=0.069,需 ≥0.95)。

顺带一条结构性发现:52wh **不是**风险因子,所以这里**横截面暴露压制**(`factor_budget_cap`,0.302)明显优于**市场腿对冲**(0.113)—— beta 在 52wh 上是杂质,把它从选股里挤出去比事后对冲更有效。(与 BAB/低波相反,那两个的 alpha 本身就是 beta/vol,横截面投影会把赌注删掉;见 [BAB 页](betting-against-beta.md)。)

收据:`research/scout_gate_beta_neutral.py` · `research/scout_gate_qs5cu_results.json` · ledger `qs5cu_c8_52w_high_*`。

细节:ledger 的 `high52w` family 判决(`uv run quant scoreboard` 可查);rejected note 未落盘,结论以 ledger 为准。

## 延伸

- 52wh 的真 edge(若有)在小盘 + 高信息不确定性票上,需要更宽的 universe + 行业中性。
  (后续:survivorship-free 小盘已测 —— `smallcap_high52w` OOS **+0.66**、累计 DSR 0.887,仍 REJECT;
  符号在小盘翻正但未过闸,见[美股小盘 universe](us-smallcap-universe.md)。行业中性版未测。)
- 对比[残差动量](residual-momentum.md)、[BAB](betting-against-beta.md)、[策略家族图谱](../reference/strategy-families.md)。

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
