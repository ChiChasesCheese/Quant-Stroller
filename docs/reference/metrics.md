# 指标参考(公式 + 怎么读)

> quant 评估一个策略用的所有数字,公式 + 直觉 + 怎么读。$r_t$ = 每期收益,$N$ = 期数,$P$ = 年化频率(日频 252,crypto 365;传 `market=` / `cadence=` 时按真实交易日历推导,如美股分钟 97 740)。代码在 `quant.backtest.metrics`。

## 收益类

**总收益 (Total Return)** = $\dfrac{\text{期末权益}}{\text{期初权益}} - 1$。最朴素,没扣风险,别单看。

**CAGR(复合年化增长率)** = $\left(\dfrac{\text{期末}}{\text{期初}}\right)^{1/\text{年数}} - 1$。把总收益摊成"每年平均涨多少"。

## 风险调整类(核心)

**Sharpe 比率** = $\dfrac{\bar r}{\sigma_r}\sqrt{P}$,$\bar r$ 是平均每期收益,$\sigma_r$ 是其标准差。
> **每承担一份波动赚多少**,再年化。≈1 不错,≥2 警惕过拟合/数据问题。本框架最看重的单一数字。**但它会被多重检验稀释** → 见下方 Deflated Sharpe。

**Sortino 比率** = $\dfrac{\bar r}{\sigma_{\text{down}}}\sqrt{P}$,分母只用**下行**波动($r_t<0$ 的标准差)。
> 比 Sharpe 更合理 —— 上涨的波动不该算"风险"。Sortino > Sharpe 说明收益分布偏右(好)。

**Calmar 比率** = $\dfrac{\text{CAGR}}{|\text{MaxDD}|}$。
> 收益相对**最惨回撤**的比。衡量"拿得住不拿得住"。本仓库 vol-managed 的卖点就是高 Calmar(降回撤),但 Sharpe 没动 → 被识破。

## 回撤类

**最大回撤 (Max Drawdown, MaxDD)** = $\min_t \left(\dfrac{\text{Equity}_t}{\max_{s\le t}\text{Equity}_s} - 1\right)$。
> 从历史最高点跌到之后最低点,最多亏百分之几。`-30%` = 最惨缩水 30%。本框架验收要求 ≤ 30%(否则现实拿不住)。

## 统计显著性类(防自欺)

**Probabilistic Sharpe Ratio (PSR)** = $\Phi\!\left(\dfrac{(\widehat{SR}-SR^*)\sqrt{N-1}}{\sqrt{1-\gamma_3 \widehat{SR}+\frac{\gamma_4-1}{4}\widehat{SR}^2}}\right)$,$\gamma_3,\gamma_4$ 是收益的偏度/峰度,$\Phi$ 是正态 CDF。
> **"真 Sharpe > 基准 $SR^*$ 的概率"**。考虑了样本长度 + 收益不正态(肥尾会降低可信度)。

**Deflated Sharpe Ratio (DSR)** = PSR,但基准 $SR^*$ = **试了 N 次的期望最大 Sharpe** $= \sqrt{\text{Var}(SR)}\big[(1-\gamma)\Phi^{-1}(1-\tfrac1N)+\gamma\Phi^{-1}(1-\tfrac1{Ne})\big]$($\gamma$ 是 Euler 常数)。
> **核心防自欺指标(Bailey-López de Prado)。** 你扫了 N 组参数挑最优,DSR 把这个"运气"折掉,告诉你"在试了 N 次的前提下这个 Sharpe 有多真"。本框架的 `deflated_sharpe_gate` 用它硬卡。代码在 `quant.experiment.stats`。

**最小可检测 Sharpe** = $\dfrac{z_{\text{conf}}}{\sqrt{\text{年数}}}$。
> 样本越短,要区分于 0 所需的 Sharpe 越高。2 年样本要 Sharpe≈1.4 才显著 —— 所以短回测天然过度自信。`audit_bars` 会报这个。

## 横截面/组合类

**Beta (β)** = $\dfrac{\text{Cov}(r_i, r_{\text{mkt}})}{\text{Var}(r_{\text{mkt}})}$。个股跟大盘"放大倍数"。β=1.8 浪、β=0.5 稳。详见 [BAB](../ideas/betting-against-beta.md)。

**信息系数 (IC)** = 信号与未来收益的横截面相关(常用 Spearman rank)。IC=0.05 已算不错的因子。衡量"信号排序准不准"。

**换手率 (Turnover)** = $\sum_i |w_{i,t} - w_{i,t-1}|$,每期权重变动绝对值之和。高换手 = 高成本。本框架成本 = 单边 bps × turnover(bps 默认取该市场 `cost_profile` 的实测档,见 `quant.core.cost_model`;也可传逐名 bps 面板)。

**与现有书相关性 (Correlation)** = 在传统市场日收益上算。本框架"diversifier"标准要求 |corr| < 0.4 **且** standalone Sharpe ≥ 0.5(纯低相关+Sharpe≈0 不接受)。

## 验收里这些怎么组合用

本框架的判决不是看单个数字,而是一套闸门组合 —— 详见[验证方法论](validation-methodology.md):**5-fold OOS Sharpe ≥ 1.0 且最差 fold ≥ 0,MaxDD ≤ 30%,2× 成本存活,Deflated Sharpe 显著**,或 **Sharpe ≥ 0.5 net + corr < 0.4**。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [0 · 研究总览](../quant/index.md) · [能力速查](capabilities.md) |
| 下游 | [跑一个实验](../guides/run-an-experiment.md) · [API reference](api.md) |
| 同域 | [实验框架](experiment-framework.md) · [策略家族图谱](strategy-families.md) |
| concepts | [为什么回测会撒谎](../concepts/why-backtests-lie.md) · [多重检验](../concepts/multiple-testing.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [验证方法论](validation-methodology.md) · [公开 alpha 库](public-alpha-libraries.md)
- **源码:** [`backtest/metrics.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/backtest/metrics.py)
