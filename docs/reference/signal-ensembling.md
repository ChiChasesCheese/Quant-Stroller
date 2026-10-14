# 参考:弱信号集成 API

> `quant.model.ensemble` 的接口与原理速查。把 scoreboard 上一堆**各自很弱、但彼此低相关**的信号,合成一个更强的可交易 book。语义背景见 [多资产组合 book](../ideas/multi-asset-book.md) 与 [alpha 从哪来又为什么消失](../deep/where-alpha-comes-from.md);它在路线图里的位置见仓库内 `docs/superpowers/specs/2026-07-02-citadel-methodology-prd.md`(F2)。

## 一句话:0.3 的一堆 → >2.0 的一个

单个信号 Sharpe 0.3 不值得交易;但**几百个 Sharpe≈0.3、彼此相关性很低**的信号合起来,组合 Sharpe 能到 2 以上(独立等质量时 ~×√N)——这是 Citadel / WorldQuant 打法的核心算术。关键不是找一个圣杯信号,而是**攒很多弱信号并按"去相关"合成**:冗余(高相关)的信号被降权,独特的信号加权。

我们的 gated chokepoint 一次只审一个信号;这一层把幸存者们**合成一个 book**——正好补上"从 scoreboard 到能真跑的组合"这一步。

## 设计图

```mermaid
flowchart TD
    S["N 个信号权重面板<br/>{名: (日期 × 标的)}"] --> SR["signal_returns<br/>每个信号的收益流 (held=shift(1))"]
    SR --> COV["收益流协方差<br/>(Ledoit-Wolf 收缩)"]
    COV --> CW["combo_weights<br/>equal / inverse_vol / min_variance<br/>(冗余降权,和为 1)"]
    S --> BLEND
    CW --> BLEND["ensemble_signals<br/>Σ_s c_s · signal_s"]
    BLEND --> BOOK["一个 book<br/>(日期 × 标的) → run_experiment"]
```

## API

```python
from quant.model.ensemble import signal_returns, combo_weights, ensemble_signals

# 1) 每个信号的收益流(held = 权重 shift 1,和引擎一致):
sr = signal_returns({"mom": w_mom, "rev": w_rev, "carry": w_carry}, returns)   # (日期 × 信号)

# 2) 从协方差算跨信号的合成权重(和为 1):
c = combo_weights(sr.cov(), method="min_variance")     # equal / inverse_vol / min_variance

# 3) 把多个信号面板合成一个 book(因果版:给 window):
book = ensemble_signals(
    {"mom": w_mom, "rev": w_rev, "carry": w_carry},
    returns,
    method="min_variance",   # 冗余信号被降权
    shrinkage=True,          # 协方差用 Ledoit-Wolf 收缩
    window=252,              # 因果:t 日的合成权重只用 t 之前的信号收益;None = 全样本静态(轻微前瞻)
    min_periods=60,
)
# book 直接喂 run_experiment 走两道闸。
```

- `signal_returns(signals, returns) -> DataFrame`(日期 × 信号):每个信号的实现收益流;`held=shift(1)`,首日为 0。
- `combo_weights(cov, method="min_variance") -> Series`:跨信号权重,和为 1。`equal`=1/N;`inverse_vol`∝1/vol;`min_variance`∝ `Σ⁻¹1`(负权截 0 再归一——alpha 组合不反转信号);退化时回落等权。
- `ensemble_signals(signals, returns, *, method, shrinkage=True, window=None, min_periods=60) -> DataFrame`:合成 book。`window=None` 全样本静态(轻微前瞻,做诊断可用);给 `window` → **因果、可部署**(t 日协方差只用 t 之前的信号收益,已滞后)。

## 和别的合成有什么不同

- `portfolio.sleeves.combine_sleeves`:合成的是**收益序列**(给报表/诊断分散化),不是可交易的 book。
- `model.combine.ic_weights` / `rolling_ridge`:合成的是**打分**(把多个 feature 面板 blend 成一个 cross-sectional score),粒度在"名字"上。
- `model.ensemble`(本页):合成的是**一个权重 book**,粒度在"信号"上,按信号收益流协方差去相关加权。三者互补。

## 边界

- 已 TDD(`tests/model/test_ensemble.py`):三种 scheme 的权重数学、`min_variance` 对高相关冗余信号降权、`signal_returns` 滞后、等权==信号均值、windowed 版截断不变、**两个独立信号合成后 PnL 波动低于任一单腿**(分散化本身)。
- 相关性在压力期会崩(risk-off 时一起跌);合成前建议看 `portfolio.sleeves.stress_correlation` 的压力期相关性,别只信平均相关性。
- **从 vault 一键喂入**:见 [内部 Alpha League](alpha-league.md)(`feed_ensemble` / `feed_gate_book`)——目录 + 相关矩阵 + 低相关过滤后再调本页 API。
- 逐日合成权重(集成内部状态)可用 `blend_weights(...)` 直接取(同参数,返回 日期 × 信号)。
- PRD 后续项已落地:F4 容量·换手·衰减(`quant.experiment.capacity`:`deployability_metrics` / `decay_gate`)、F5 瞬态因子(`quant.risk.transient`);两者与本页 F2 一起在 `quant.reports` 的 `factor_lab` / `ensemble_lab` 呈现。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [0 · 研究总览](../quant/index.md) · [能力速查](capabilities.md) |
| 下游 | [跑一个实验](../guides/run-an-experiment.md) · [API reference](api.md) · [Alpha League](alpha-league.md) |
| 同域 | [实验框架](experiment-framework.md) · [策略家族图谱](strategy-families.md) |
| concepts | [为什么回测会撒谎](../concepts/why-backtests-lie.md) · [多重检验](../concepts/multiple-testing.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [验证方法论](validation-methodology.md) · [公开 alpha 库](public-alpha-libraries.md)
- **源码:** [`model/ensemble.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/model/ensemble.py)(本页)· [`model/combine.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/model/combine.py)(打分合成)
