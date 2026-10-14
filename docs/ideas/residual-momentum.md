# 残差动量 / 特质动量(Residual Momentum)

> Blitz-Huij-Martens (2011)。普通动量的"更稳、更纯"版本。

## 一句话

不看一只股票**总收益**涨多少,而是看它**剔除大盘影响后(残差)**自己涨多少,买残差动量最强的。

## 背后的知识点(从零讲)

**普通动量的毛病**:一只 β=1.8 的高 beta 股,在牛市里"涨得多"很大程度只是因为它放大了大盘的涨 —— 那不是它自己的本事(alpha),是借来的 beta。普通动量会无意中**赌 beta**,所以在市场反转时会**崩**(动量崩盘,momentum crash)。

**残差是什么**:把每只股票的收益对大盘做回归 $r_{i,t} = \alpha_i + \beta_i r_{\text{mkt},t} + \tilde r_{i,t}$,那个 $\tilde r_{i,t}$(回归残差)就是**剔掉大盘后这只股票自己的部分**(特质收益,idiosyncratic return)。残差动量 = 在残差上做 12-1 月动量。

**为什么更稳**:残差不含 beta,所以市场反转时不会被 beta 带崩 → 信息比率(IR)更高、更抗动量崩盘。

## 为什么它可能有效?谁在另一边亏?

和普通动量同源:投资者对**公司特定信息**(财报、产品)反应不足,特质趋势延续。残差版把"反应不足"从市场层面提纯到个股层面。理论上 IR 更高、与大盘更去相关。

## 怎么把它变成一个信号?

1. 对每只股票,用滚动窗口(如 36 个月)回归收益 on 大盘,取残差 $\tilde r$。
2. 算 12-1 月累计残差,按股票横截面标准化、排序。
3. 买残差动量 top、(可选)卖 bottom。严格因果(回归 + 排序只用 $\le t-1$ 的数据)。

## 有什么坑?

- **需要横截面广度**:edge 活在很多只股票的离散里 → 必须用 [PIT 成分股](../reference/glossary.md)(含死票),否则幸存者偏差。
- **市场代理**:用等权篮子均值或 SPY 当大盘因子。
- **做空腿**:本仓库主引擎只多头,多空在 research harness 算。

## 我们实测的结果

**结论:REJECT。** 在去偏差 PIT + 复权 + 稳健清洗数据上正式穿过 `run_experiment`:

- 长多 tilt Sharpe **0.76**,但唯一失败闸门是 **Deflated Sharpe**(0.76 在多重检验下不显著)。
- 与 cs_momentum / SPY 相关性高 → 长多版主要是**裹糖衣的股票 beta**;真正 beta 中性的残差多空价差几乎零收益。
- 诚实判决:理论上更稳的"特质动量",在流动大盘股上**没产生可货币化的离散度**(edge 被套利掉了)。`data_quality`、`truncation` 闸门都过,所以这是个干净、可信的拒绝。

细节:脚本 `research/rerun_cross_sectional.py`(n_trials=6)、ledger 的 `clean_residual_momentum` 记录。

## 延伸

- 对比[普通横截面动量](../reference/strategy-families.md)和 [BAB](betting-against-beta.md)(都被同一个"大盘流动股已套利"卡住)。
- 相关:[为什么回测会撒谎 · 多重检验](../concepts/why-backtests-lie.md)。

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
