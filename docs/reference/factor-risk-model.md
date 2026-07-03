# 参考:因子风险模型 API

> `quant.risk.FactorModel` 的接口与原理速查。它回答一个问题:**这个组合到底在赌什么、这些赌注带来多少风险。** 语义背景见 [为什么回测会撒谎](../concepts/why-backtests-lie.md) 与 [宏观状态与仓位管理](../concepts/macro-regime-and-sizing.md);它在路线图里的位置见仓库内 `docs/superpowers/specs/2026-07-02-citadel-methodology-prd.md`(F1 keystone)。

## 一句话:把收益拆成"因子 + 特异"

一只股票今天涨了 2%,这 2% 里有多少是"整个市场/风格在涨"(**因子**,factor,大家共有、可分散不掉的赌注),有多少是"就它自己的事"(**特异**,specific / idiosyncratic,只属于这只票)?对冲基金真正想要的是后者——"只留下特异的赢家和输家"(Citadel:*we're not taking beta … idiosyncratic winners and losers*)。因子风险模型就是做这个拆分的机器。

数学上把一个收益面板拆成:

```
r  =  B · f  +  e
```

- `r`:某天所有股票的收益(横截面,一行)。
- `B`:**因子暴露**(exposure),`名字 × 因子`——每只票在每个因子上的载荷(比如"它有多小盘""它有多高动量")。由调用方提供,且必须**因果对齐**(解释第 `t` 天收益的暴露,只能用 `t` 之前就知道的信息;因果由调用方负责,truncation 闸会抓前瞻)。
- `f`:**因子收益**,每天用一次横截面回归(cross-sectional OLS,把当天的 `r` 对当天的 `B` 回归)估出来。
- `e`:**特异收益**,回归残差。
- `F = cov(f)`:因子协方差矩阵。
- `D = diag(var(e))`:每只票的特异方差(对角阵)。

组合的**事前风险(ex-ante variance)**就是:

```
Var(w) = w' (B F B' + D) w
       = w' B F B' w   +   w' D w
       = 因子风险         +   特异风险
```

把这一坨拆成"因子 vs 特异",再拆到每个因子头上,就是 `decompose()` 干的事——"归因和数字本身一样重要"(*attribution matters as much as the number*)。

## 设计图:一次 `fit` 干了什么

```mermaid
flowchart TD
    R["收益面板 r<br/>(日期 × 名字)"] --> FIT
    E["暴露面板 B<br/>{因子: (日期 × 名字)}<br/>(调用方已因果对齐)"] --> FIT
    subgraph FIT["FactorModel.fit — 逐日横截面 OLS"]
        direction TB
        LOOP["对每个日期 t:<br/>丢掉当天缺失的名字<br/>r_t ≈ B_t · f_t 解最小二乘"] --> FR["因子收益 f<br/>(日期 × 因子)"]
        LOOP --> RES["残差 e<br/>(日期 × 名字)"]
    end
    FR --> FCOV["factor_cov = cov(f)<br/>= F"]
    RES --> SPEC["specific_var = var(e)<br/>= diag(D)"]
    FCOV --> MODEL["FactorModel"]
    SPEC --> MODEL
    E --> MODEL
    MODEL -->|"risk(w)"| RISK["事前波动<br/>√(w'(BFB'+D)w)"]
    MODEL -->|"decompose(w)"| DEC["因子 var / 特异 var<br/>+ 每个因子的边际贡献"]
```

## API

```python
from quant.risk import FactorModel

fm = FactorModel.fit(
    returns,      # DataFrame (日期 × 名字):当期收益
    exposures,    # Mapping[str, DataFrame]:{因子名: (日期 × 名字) 暴露面板},内部会 reindex 对齐到 returns
    *,
    min_names=None,   # 某天参与回归的最少有效名字数;默认 = 因子数 + 1(留一个残差自由度)
)  # -> FactorModel
```

`FactorModel`(冻结 dataclass)字段:

| 字段 | 类型 | 含义 |
|---|---|---|
| `factor_returns` | `DataFrame` (日期 × 因子) | 逐日估出的因子收益 `f`(名字太少无法回归的日期为 NaN) |
| `factor_cov` | `DataFrame` (因子 × 因子) | 因子协方差 `F` |
| `specific_var` | `Series` (名字 → 方差) | 特异方差 `diag(D)` |
| `exposures` | `Mapping[str, DataFrame]` | 传入的暴露面板(`risk`/`decompose` 需要某天的 `B`) |
| `factor_names` | `list[str]` | 因子顺序(`factor_cov` 的行列、`B` 的列都按它) |

方法:

```python
fm.risk(weights, date=None)      # -> float
#   事前组合波动 √(w'(BFB'+D)w)(单期,未年化;年化由调用方乘 √periods_per_year)。
#   date 缺省 = 暴露里最近的一天("今天")。缺暴露的名字按 0 暴露处理(仍带特异风险)。

fm.decompose(weights, date=None) # -> dict
#   {"factor_var":…, "specific_var":…, "total_var":…, "by_factor": Series}
#   factor_var + specific_var == total_var == risk(w)**2(按构造精确相等)。
#   by_factor 每项 = p_i·(F p)_i(p = B'w 是组合的因子暴露),之和 == factor_var。
```

### 最小例子

```python
import pandas as pd
from quant.risk import FactorModel

fm = FactorModel.fit(returns, {"size": size_expo, "momentum": mom_expo})
w = pd.Series(target_weights)              # (名字 → 权重) 的一个 book
print(fm.risk(w))                          # 这个 book 的事前波动
d = fm.decompose(w)
print(d["factor_var"] / d["total_var"])    # 有多少风险是"因子赌注"(越低越接近纯特异)
print(d["by_factor"])                      # 具体压在 size 上还是 momentum 上
```

## 边界与后续

- **数学核心已落地**:`fit` / `risk` / `decompose`,只依赖 numpy/pandas,已按合成因子 DGP 做 TDD(见 `tests/test_factor_model.py`:能在采样误差内还原 `F` 与特异方差,`risk` 对得上解析事前波动,`decompose` 精确求和,缺失名字被丢弃而非崩溃,空 book → 零风险)。
- **已知偏差**:用估计出的因子收益求样本协方差,带一个 `~ (B'B)⁻¹·特异方差` 的 EIV(errors-in-variables)上偏,量级 O(1/N)——在 40 只票时可见,在真实 200+ 只票的截面上可忽略,估计量对 N 一致。BARRA 用 GLS(按 1/特异方差加权)会更有效、偏差更小,留作后续两遍拟合。
- **规划中(PRD F1 的后续片)**:喂给它的**行业/风格暴露构造器**(size/value/momentum/low-vol/beta/liquidity + 行业哑变量)、`neutralize_signal`(一个 `construct=` 钩子,把原始信号按因子做横截面残差化,直接接进 `run_experiment`)、以及**带因子暴露约束的组合优化器**。风险归因(F3)会复用这里的 `B`。
