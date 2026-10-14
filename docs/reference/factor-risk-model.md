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
    subgraph FIT["FactorModel.fit — 逐日横截面回归 (OLS / GLS)"]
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
    method="ols",     # "ols"(默认)| "gls":两遍拟合,第二遍按 1/特异方差加权(降 EIV 偏差)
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

## 因子中性化(`construct=` 钩子)

想"只留特异赌注"?把 book 对因子做横截面残差化即可。数学上 OLS 残差 `e = y − X(X'X)⁻¹X'y` 与设计矩阵 `X` 的每一列都正交,所以中性化后 **每个因子的净暴露 `B'w` 精确为 0**(带截距时净额 `Σw` 也为 0,即美元中性)。

```python
from quant.risk import factor_neutralize, neutralize_panel

# 1) 直接对一个信号/权重面板做多因子残差化:
resid = neutralize_panel(signal, {"size": size_expo, "momentum": mom_expo})  # (日期 × 名字)

# 2) 或包成 construct= 钩子,直接接进 gated 回测:
from quant.experiment.harness import run_experiment
construct = factor_neutralize({"size": size_expo, "momentum": mom_expo})   # -> ConstructFn
result = run_experiment(signal_fn, bundle, ..., construct=construct)
#   run_experiment 会把 construct 和信号组合成 intended_signal 一起送进 truncation 闸做前瞻检查
#   —— 和市场结构 construct 完全一样的接法(见 tests/risk/test_risk_neutralize.py 的 e2e 用例)。
```

- `neutralize_panel(panel, exposures, *, add_intercept=True)`:逐日多因子横截面残差;缺失名字/退化日期被丢弃(NaN),不崩溃。
- `factor_neutralize(exposures, *, add_intercept=True) -> ConstructFn`:`(weights, bundle) -> weights`。非持仓名(NaN 权重)按 0 计入投影;退化日期塌成空 book(全 0)。`add_intercept=False` 只做因子中性、不强制美元中性。

## 暴露构造器(设计矩阵从哪来)

`FactorModel` 和 `factor_neutralize` 都要吃"暴露"`B`。`quant.risk.style_exposures` 从我们已有的数据(收盘价、可选成交量、可选市值)**因果**造出常用风格因子——默认五风格(momentum/short_reversal/volatility/beta/liquidity),加 `market_intercept=True` 加截距列、加 `size=True` 加 `ln(市值)` 列(需 `shares_outstanding` 参数,市值 = 股本 × 收盘)。`sector_dummies` 把 `{代码: 行业}` 映射成 one-hot 行业暴露。完整 F1 暴露构造器现已支持:**五风格 + size + 非线性 size(CNE6 Mid-Cap) + 行业哑变量 + 市场截距**(见下方 API 段)。

```python
from quant.risk import style_exposures, sector_dummies, FactorModel, factor_neutralize

ex = style_exposures(close, volume=volume, market_intercept=True, size=True, shares_outstanding=shares)
ex |= sector_dummies(sector_map, close.index, close.columns)   # CN 申万一级 PIT / US GICS
# (或一步到位:style_exposures(..., sector=True, sector_map=sector_map);按市场 yaml 组装用 market_exposures(market, close, ...))

fm = FactorModel.fit(close.pct_change(fill_method=None), ex)     # 用这些暴露拟合风险模型
construct = factor_neutralize(ex)                                # 或直接拿去中性化
```

- `style_exposures(close, *, volume=None, market=None, standardize=True, mom_lookback=252, mom_gap=21, reversal_window=21, vol_window=60, beta_window=252, liquidity_window=60, market_intercept=False, shares_outstanding=None, size=False, nonlinear_size=False, size_decile=False, n_size_deciles=10, sector_map=None, sector=False)`(注意 `market=` 是 beta 用的**市场收益序列**,缺省为等权横截面均值;截距列由 `market_intercept=` 开):
  - `momentum` = 12-1(`close.shift(21)/close.shift(252)-1`);`short_reversal` = 近 1 月反向;`volatility` = 收益滚动 std;`beta` = 对等权市场的滚动 beta;`liquidity` = log 滚动美元成交额(**给了 `volume` 才有**)。
  - `market_intercept=True` 加全 1 的 `market` 暴露列(市场截距,让模型捕获普涨/普跌的共同水平;不做 z-score);`size=True` 加 `ln(shares_outstanding × close)` 列(需传静态 `shares_outstanding`,默认不加;只用横截面排序,故静态股本不引入前视)。`sector=True` + `sector_map` 追加 `sector_<s>` 哑变量(与 `market` 截距同开时设计矩阵秩亏,`lstsq` 取最小范数解,拟合值不受影响)。
  - 非线性 size(Barra CNE6 Mid-Cap):通过 `nonlinear_size=True` 激活(value 标准化 ln 市值 →
    winsorize → 立方 → 对模型 `size` 正交),捕捉线性斜率抓不住的曲率。
  - 非参 size-decile:`size_decile=True` 按日等计数分桶产出 `size_decile_0`…一热列(可选
    `n_size_deciles`,默认 10)。深尾微盘 book 横截面 attribution 清洁器——线性+NLS 仍漏残差
    size 时启用;判 skill 仍走时序 `spanning_regression`。`market_exposures` 可读 yaml
    `risk.size_decile`(默认关)。
  - 每个因子按日做横截面 z-score(`standardize=True`,复用 `alpha.features.cs_zscore`),便于比较、回归不失衡;`standardize=False` 拿原始值(便于检查)。
  - 全部只用 `t` 及之前的数据(滚动窗 + shift)⇒ **严格因果**,截断不变(有测试保证)。
- `sector_dummies(sector_map, index, columns)`:每个行业一个 `(日期 × 名字)` 的 0/1 面板;无行业的名字全 0。CN 用申万一级 PIT(`industry_pit.parquet`),US 用静态 GICS 映射。
- **`value` / `size`**:需要基本面 / 市值,不在价格数据里——由持有这些数据的调用方自己造好、和上面的暴露一起塞给 `FactorModel` / `factor_neutralize` 即可(接口就是 `{因子名: 面板}`)。

## 约束优化器(把 alpha 变成一个 book)

有了 alpha(每只票的预期收益 / 打分)和风险模型,`quant.risk.optimize_portfolio` 在**约束下最大化风险调整后的 alpha**:方向是解析最大夏普 `inv(Σ)·alpha`,再投影到"因子/美元中性"子空间(等式约束用 Lagrange,`B'w=0`、`Σw=0` 精确成立),最后缩放到目标 gross、按上限截断。

```python
from quant.risk import FactorModel, style_exposures, optimize_portfolio

fm = FactorModel.fit(close.pct_change(fill_method=None), style_exposures(close, volume=volume))
alpha = my_signal.iloc[-1]                    # (名字 → 打分),某一天的横截面
w = optimize_portfolio(
    alpha, fm,
    factor_neutral=True,    # B'w = 0:不压任何风格/行业净暴露
    dollar_neutral=True,    # Σw = 0:多空、现金中性
    gross=1.0,              # 目标 Σ|w|
    max_position=0.05,      # 单票上限 |w_i|
)
```

- `FactorModel.covariance(names=None, date=None)`:整条资产协方差 `Σ = B F B' + D`(和 `risk` 一致:`risk(w) == √(w'Σw)`)—— 优化器就吃它。
- `optimize_portfolio(alpha, model, *, date=None, factor_neutral=True, dollar_neutral=True, gross=1.0, max_position=None)`:缺失 alpha / 无风险模型覆盖的名字权重记 0;空 alpha → 平 book。
- **依赖轻**(只 numpy/pandas)。中性化是精确等式约束;gross/单票上限作为最后一步投影。`iters=0`(默认)只在中性投影后 clip 一次,**开了单票上限时中性化会被这次 clip 破坏**;传 `iters>0`(如 200)则跑 POCS 交替投影(投到中性子空间 → clip 到 box,反复),让**单票上限 ∩ 中性同时成立**(有 TDD)。
- **联合不等式 QP**(可选 `[opt]`/cvxpy):`constrained_mean_variance` 在同一 QP 里联合施加换手预算 `Σ|w−w_prev| ≤ τ`、美元/因子中性、gross/单名 box,以及因子暴露预算盒 `factor_budget`(`|Bᵀw| ≤ c`,标量或 per-factor mapping;`budget=0` ≡ `factor_neutral`)。投影版 construct 钩子见 `quant.portfolio.factor_budget_cap`。

## PnL 归因(factor vs specific)

回测跑完只知道"赚没赚";`quant.risk.attribute_pnl` 告诉你**赚的钱是"因子赌注"还是"选股(特异)"**——闭合 ledger 打开的那个环("到底在赌什么、为什么 work")。复用同一个 `FactorModel`:

```mermaid
flowchart LR
    W["持仓 held = weights.shift(1)"] --> TOT["总 PnL_t = Σ held·r"]
    W --> P["carried 因子暴露<br/>p = B'·held"]
    FR["realized 因子收益 f<br/>(FactorModel.factor_returns)"] --> FAC
    P --> FAC["factor PnL_t = Σ_k p_k·f_k<br/>(每因子一条)"]
    TOT --> SPE["specific PnL_t = 总 − factor"]
    FAC --> SPE
```

```python
from quant.risk import attribute_pnl

attr = attribute_pnl(weights, returns, fm)   # weights 在 t-1 形成、吃 t 的收益(和引擎一致)
attr.total; attr.factor; attr.specific        # 每日 PnL 序列
attr.by_factor                                # (日期 × 因子) 每因子 PnL
s = attr.summary()                            # 累计:total/factor/specific/by_factor/factor_share
print(s["factor_share"])                      # 有多少收益来自因子暴露(越低越是纯选股 alpha)
```

- 约定:`held = weights.shift(1)`,所以 `factor + specific == total` **按构造精确成立**;首日 PnL = 0(此前无持仓,无前瞻)。
- `PnlAttribution(total, factor, specific, by_factor)`;`summary()` 给累计与 `factor_share`。

## 瞬态因子探测(regime driver,F5)

因子集不该是静态的。当一个**新的共同驱动**冒出来(如某次 regime 切换),`quant.risk.propose_transient_factor` 在**残差(特异收益)**里找它:取样本内残差的**主成分**作为候选方向(现有因子没抓到的共同驱动),但**只在它于样本外解释的方差显著高于随机方向(`1/n` 基准)时才纳入**——"样本内拟合方向、样本外确认"正是防止 PCA 在噪声里"发现"结构的关键。

```python
from quant.risk import propose_transient_factor, residual_returns

resid = residual_returns(returns, fm)                 # 特异收益(复用 neutralize_panel,无截距)
tf = propose_transient_factor(returns, fm, name="regime", split=0.6, min_oos_ratio=2.5)
if tf is not None:                                     # 噪声 → None(样本外没顶住)
    fm2 = FactorModel.fit(returns, {**dict(fm.exposures), tf.name: tf.exposures})  # 扩进风险模型
    print(tf.oos_explained, tf.baseline)              # 样本外解释比例 vs 随机基准
```

- `residual_returns(returns, model)`:把模型已知因子投影掉的特异收益。
- `propose_transient_factor(...) -> TransientFactor | None`:`TransientFactor(name, exposures, loadings, oos_explained, baseline)`;`exposures` 直接可喂 `FactorModel`/`factor_neutralize`。已 TDD(能还原植入的驱动 cosine>0.8、**纯噪声返回 None**、可再拟合)。

## 边界与后续

- **数学核心已落地**:`fit` / `risk` / `decompose`,只依赖 numpy/pandas,已按合成因子 DGP 做 TDD(见 `tests/risk/test_factor_model.py`:能在采样误差内还原 `F` 与特异方差,`risk` 对得上解析事前波动,`decompose` 精确求和,缺失名字被丢弃而非崩溃,空 book → 零风险)。
- **EIV 偏差与 GLS(已落地)**:用估计出的因子收益求样本协方差,带一个 `~ (B'B)⁻¹·特异方差` 的 EIV(errors-in-variables)上偏,量级 O(1/N)。`fit(..., method="gls")` 是 BARRA 的两遍拟合——先 OLS 估特异方差,再按 `1/特异方差` 加权重拟合(WLS),对**异方差**特异风险能显著降这个偏差(同方差下与 OLS 等价);已 TDD(`tests/risk/test_factor_model.py`:默认==OLS、同方差下等价、异方差下 GLS 的因子协方差更接近真值)。
- **中性化已落地**:`neutralize_panel` / `factor_neutralize`(上面),已按"残差与因子正交 ⇒ `B'w=0`"做 TDD,并有接进 `run_experiment` 且不触发前瞻闸的 e2e 用例(`tests/risk/test_risk_neutralize.py`)。
- **暴露构造器已落地**:完整 F1 暴露构造器支持:**五风格 + market 截距 + size(ln 市值) + 非线性 size(CNE6 Mid-Cap) + 行业哑变量(CN 申万一级 PIT / US GICS)**(PR #202/#203/#205)。`style_exposures` 因果 + z-score,已 TDD(动量对得上 12-1 公式、beta 还原已知载荷、size 对得上 ln 市值、截断不变、能喂进 `FactorModel`/`factor_neutralize`)。`quant.portfolio.covariance.factor_model_covariance` 用因子模型结构化协方差(低秩因子+对角特异风险,name≈obs 时远比样本协方差良态),已 TDD。
- **约束优化器已落地**:`covariance` / `optimize_portfolio`(上面),已 TDD(无约束 == `inv(Σ)·alpha` 方向、因子/美元中性精确成立、gross 与单票上限被遵守、向高 alpha 倾斜)。**F1(PIT 因子风险模型 + 中性化 + 暴露 + 约束优化器)按 Citadel PRD 已完成。**
- **PnL 归因已落地(F3)**:`attribute_pnl` / `PnlAttribution`(上面),复用 `B` + `factor_returns`,已 TDD(factor+specific 精确等于 total、by_factor 求和一致、纯因子世界 specific≈0、首日无前瞻)。
- **瞬态因子已落地(F5)**:`propose_transient_factor` / `residual_returns`(上一节),样本内 PCA + 样本外确认,已 TDD(还原植入驱动、纯噪声不误报)。
- **Citadel PRD 五大件全部落地**:F1 因子风险模型 + F2 弱信号集成([弱信号集成 API](signal-ensembling.md))+ F3 归因 + F4 容量·衰减([实验框架 API](experiment-framework.md))+ F5 瞬态因子,每件都有 TDD + 文档。完整路线见仓库内 `docs/superpowers/specs/2026-07-02-citadel-methodology-prd.md`。两项后续精修都已处理:GLS 两遍拟合已落地;约束优化器的联合约束用依赖轻的 POCS(`iters=`)解决;真正的 cvxpy QP 此后也已作为可选 `[opt]` extra 落地(`constrained_mean_variance`,见上「联合不等式 QP」)。
- **从 CLI 跑(已 rollout)**:`uv run quant factor-report [--fit ols|gls] [--lookback 252] [--ensemble]` —— 在本地 us.stock 基线缓存(`CsvBarStore()` → `.baseline_cache/`,零网络;bars 不入库)上建风险模型、把 12-1 动量 book 因子中性化,直接打印 归因(factor vs specific)+ 容量/换手/衰减 + 瞬态因子;`--ensemble` 另跑 F2 动量+反转混合并打印约束优化器的因子/美元中性目标书。数值由 `quant.reports.factor_lab` / `ensemble_lab` 产出(与 web 同源)。F4 也已接进 promotion funnel(`promote()` 给每个 `PromotionResult` 附 `deployability`:换手/容量/衰减)。
- **端到端示例**:`research/citadel_pipeline_demo.py`(US 日线基线缓存经 `CsvBarStore`、零网络;其 docstring 里的 `market_data/us/stock` 是旧路径)把 F1–F5 串起来跑——原始信号 → F2 集成 → F1 中性化(各过闸)→ F3 归因 → F4 容量/衰减 → F5 瞬态因子。诚实结论:大盘 L/S 原始信号净成本后很弱,但机器被验证(中性化后 book 的**因子 PnL≈0**,F5 admit 了一个 OOS 解释 47% 的残差 regime 驱动)。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [0 · 研究总览](../quant/index.md) · [能力速查](capabilities.md) |
| 下游 | [跑一个实验](../guides/run-an-experiment.md) · [API reference](api.md) |
| 同域 | [实验框架](experiment-framework.md) · [策略家族图谱](strategy-families.md) |
| concepts | [为什么回测会撒谎](../concepts/why-backtests-lie.md) · [多重检验](../concepts/multiple-testing.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [验证方法论](validation-methodology.md) · [公开 alpha 库](public-alpha-libraries.md)
- **源码:** [`portfolio/factor_risk.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/portfolio/factor_risk.py) · [`risk/`](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/risk)
