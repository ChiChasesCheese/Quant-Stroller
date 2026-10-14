# 12 · 优化 / 高级架构

> 这页是"高级版本"的设计 —— 把 [seam 剖析](seams.md) 找到的摩擦,变成具体的**加深(deepening)提案**:每个都给 before/after + 可落地的实现草图 + 删除测试论证。

> 候选 1–5 均已实现并合入 main;下文各候选标注落地状态。
> - ✅ **候选 1**(BacktestEngine 缝):`_oos_returns` → `backtest/engine.py` 的 `VectorEngine.oos_returns`,`run_experiment(..., engine=)` 可换引擎,默认字节级不变;单标的择时的**薄适配器**也已落地(`strategy/adapter.py`:`strategy_signal_fn`/`position_from_signal` 把 `Strategy.signals` 编译成 `signal_fn`,享同一套闸门;`portfolio_signal_fn` 已随 `PortfolioStrategy` 迁至 `research/strategies/adapter.py`,qs-6yyk.14)。
> - ✅ **候选 2**(深 Feature 模块):`alpha/features.py`(cs_zscore/cs_rank/neutralize/winsorize/lag),取代手搓。
> - ✅ **候选 3**(显式 CostModel):`backtest/costs.py` 的 `CostModel` Protocol + `FlatCost`/`PanelCost`/`ExecutionStyleCost`(+ 工厂;`RealisticCost` 类已于 qs-6yyk.10 折叠为 `PanelCost(realistic_cost_bps(...))`);`run_experiment(..., cost_model=)`;默认 `fee_bps` 路径字节级不变;HTB/borrow 轴预留(qs-1yp.12)。
> - ✅ **候选 4**(接 registry):`default_source_for` 走注册表。
> - ✅ **候选 5**(PortfolioConstructor):`run_experiment(..., construct=)` 钩子,与 signal 复合 → 截断闸门自动验因果;构造器有 `portfolio/construction.py`(vol_target/turnover_blend/risk_parity/MV)+ `portfolio/sizing.py`(cap_position/max_positions…)多个真适配器。
>
> 下面的提案文字保留原貌(含"提案/未实现"措辞)作为设计推理的记录;实际状态以本横幅为准。

设计原则始终一条:**把浅模块加深(把分散的复杂度集中到一个窄接口背后),把孤儿缝接上或删掉。**

---

## 候选 1:把"横截面 chokepoint"做成唯一深核,引擎降为适配器 —— Strong ⭐

> **状态:大部分已落地。** `BacktestEngine` Protocol + `VectorEngine`(默认研究引擎,即原 `_oos_returns`)+ `engine_for("research"|"e2e")` 入口都已实现;e2e 适配器是 `NautilusEngine`(事件驱动真实成交),而非下文草图里的 VBT/BT 适配器 —— `vectorbt`/`backtrader` 已退役并移出依赖。下文保留作设计思路记录。

**问题**:[两个世界](data-flow.md) —— `Strategy.signals→NautilusEngine`(单标的)和 `run_experiment` 自带的 `_oos_returns`(横截面)并行,不共享。研究全在后者;而 `_oos_returns` 自己写了一遍回测。

**方案**:让 `run_experiment` 成为唯一入口;把"怎么把权重变成 OOS 收益"抽成一条**新缝 `BacktestEngine`**,`_oos_returns` 降为它的默认适配器,VBT/BT 作为可选适配器接到同一条缝后面。

**Before / After**:

```mermaid
flowchart LR
    subgraph BEF["Before:两套回测"]
        SA1["Strategy.signals"] --> E1["VBT/BT.run"]
        SB1["signal_fn"] --> E2["_oos_returns(硬编码在 harness)"]
    end
    subgraph AFT["After:一个 chokepoint + 引擎适配器"]
        SB2["signal_fn(bundle)→权重"] --> CH["run_experiment"]
        CH --> ENG["BacktestEngine(缝)"]
        ENG --> A1["VectorEngine(默认=原 _oos_returns)"]
        ENG --> A3["NautilusEngine(事件驱动,真实成交)"]
    end
```

**实现草图**:
```python
# backtest/engine.py  (新缝)
class BacktestEngine(Protocol):
    def oos_returns(self, signal_fn, bundle, splits, cost) -> pd.Series: ...

class VectorEngine:                      # 把 harness._oos_returns 搬过来,成为默认适配器
    def oos_returns(self, signal_fn, bundle, splits, cost) -> pd.Series: ...

# harness 改成:
def run_experiment(..., engine: BacktestEngine = VectorEngine()):
    oos = engine.oos_returns(signal_fn, bundle, splits, cost)
    ...  # 闸门不变
```
单标的择时不必废:`Strategy` 变成一个**薄适配器**,把 `signals(bars)→entries/exits` 编译成一个单列 `signal_fn`(`{"close": 单标的}` → 0/1 权重),从而也能享受 4 道闸门。

**收益(locality + leverage)**:回测逻辑只剩一处(删掉重复);闸门覆盖所有回测(择时也不再裸奔);"换引擎"(向量化扫参 vs 事件式真实成交)变成换一个适配器。**删除测试**:删掉这条缝,回测逻辑会重新散成两份 → 它集中了复杂度。

---

## 候选 2:一个深 `Feature` 模块,取代浅 `Factor` —— Strong ⭐

**问题**:[`Factor` 是浅模块](seams.md);真正的特征复杂度(z-score / 横截面 rank / 中性化 / 时长选择 / lag)散在 `research/*.py` 每个脚本里反复手搓 —— `signal_composite.py`、各 fan-out agent 脚本各写一份 `zscore()`。这是**没有 locality** 的典型:bug 藏在"每个脚本怎么调"而不是某个函数里。

**方案**:建一个可组合的 `Feature` 变换库,把这块复杂度集中到一个窄接口背后,且**因果性内建**(只用过去数据,天生防前瞻)。

**Before / After**:

```mermaid
flowchart TB
    subgraph BEF["Before:每个脚本手搓"]
        S1["script A: zscore+rank"]; S2["script B: zscore'+rank'"]; S3["script C: 又一份"]
    end
    subgraph AFT["After:一个深 Feature 模块"]
        F["features.{cs_zscore, rank, neutralize, winsorize, lag}"]
        F --> U1["所有信号 compose 它"]
    end
```

**实现草图**:
```python
# alpha/features.py  (深化后取代 alpha/base.py 的 Factor)
def cs_zscore(panel) -> panel        # 横截面 rank-z(已在 signal_composite 验证过的稳健版)
def neutralize(panel, by: panel)     # 对 beta/size/行业回归取残差
def winsorize(panel, p=0.01)         # 截尾
def lag(panel, n)                    # 强制因果

# 信号变成组合:
def value_signal(bundle):
    ey = cs_zscore(neutralize(bundle["earnings_yield"], by=bundle["beta"]))
    return long_short(ey, frac=0.2)
```

**收益**:一处改、处处受益(DRY);因果性集中保证(防前瞻不再靠每个脚本自觉,和 `truncation` 闸门双保险);中性化(剔 beta/size/行业)这种"该有但每次都懒得写"的东西成了一行。**删除测试**:删掉它,zscore/rank 逻辑重新在每个脚本里复制 → 它集中了复杂度。这是 `Factor` 该有却没成为的样子。

---

## 候选 3:把 `CostModel` 从联合类型提拔成显式缝 —— ✅ 已落地

> **状态:已落地**(qs-1yp.19;qs-6yyk.10 收缩为 `FlatCost`/`PanelCost` + 工厂)。`CostModel` Protocol + `FlatCost`/`PanelCost`/`ExecutionStyleCost`(maker/taker 执行风格);
> `run_experiment(..., cost_model=)`;`VectorEngine` 只调 `cost_model.cost`——原 `isinstance`
> 分叉提拔进适配器。HTB/borrow 轴预留(见 Protocol docstring / qs-1yp.12)。

**问题**:成本现在是 `fee_bps: float | DataFrame`,harness 里靠 `isinstance(fee, pd.DataFrame)` 分叉。[已经有 2 个适配器](seams.md)(flat / realistic),够格成真缝,但形态是隐式的。

**方案**:
```python
# backtest/costs.py
class CostModel(Protocol):
    def cost(self, weight_change: pd.DataFrame, bars: dict[str,pd.DataFrame]) -> pd.Series: ...

class FlatCost:      # bps 常数
class RealisticCost: # Corwin-Schultz 价差 + 平方根冲击(已实现的 realistic_cost_bps 包一层)
```
harness 里 `cost = cost_model.cost(dw, bundle)`,不再 isinstance 分叉。

**收益**:成本成为闸门旁边的一等公民;未来加"冲击随 AUM 变化""借券成本""按市场不同费率"都是新适配器,不改 harness。**删除测试**:目前删了影响小(就 2 个简单情况),所以是 Worth exploring 而非 Strong —— **缝已经是真的,只是显式化的收益还不够痛**。等成本模型变复杂(多市场、多 AUM)再提拔最划算。

---

## 候选 4:接上 `registry`,删掉 `default_source_for` 硬编码 —— Strong(低成本)⭐

**问题**:[`registry` 是孤儿](seams.md),`ingest.default_source_for` 还是硬编码 if/else。

**方案**:让源在 import 时自注册,`default_source_for` 改成查注册表:
```python
# 各源文件底部:
registry.register("us.stock", "bars", YahooChartSource)
registry.register("crypto.spot", "bars", lambda: CCXTSource(exchange="okx"))
# ingest.py:
def default_source_for(symbol, ...):
    return registry.source_for(symbol.market_full, "bars")
```

**收益**:加新源/新市场 = 注册一行,不改中心函数(开闭原则);消除孤儿。**删除测试**:接上后删掉 registry,分派逻辑重新散回 if/else → 它会集中复杂度。**这是最低成本的一个**(几十行),先做它清掉噪音。

---

## 候选 5:信号与收益之间插一条 `PortfolioConstructor` 缝 —— Speculative

**问题**:现在 `signal_fn` 直接吐**权重**,把"信号强度"和"组合构造"(vol-target、gross/net 约束、换手惩罚)揉在一起。[fan-out 的教训](../deep/costs-and-prices.md)是:同一个信号,组合构造(降换手)能决定它生死。

**方案**:`signal(强度) → PortfolioConstructor(强度→权重) → 引擎`。让"信号"只管排序,"组合构造"单独成缝(等权 / vol-target / 换手带 / 优化器)。

**收益**:成本感知执行(降换手)、风控约束、vol-target 都变成可换的构造器,不污染信号逻辑。**为什么 Speculative**:现在只有"权重"一种形态,这是**假想缝**(0 个真适配器);等真有 2 种以上构造方式(等权 vs 优化器)再开,否则是过早抽象 —— 自己别犯 `Factor` 的错。

---

## 优先建议(历史提案对照)

> 以下为撰写时的排序。**候选 4(registry)与「两世界」桥已落地**——见 [3 · 扩展缝](seams.md)。
> 未闭合项进 beads,勿把本段当开放 TODO 清单。

**当时排序:先候选 4(接 registry),再候选 1(chokepoint 统一 + 引擎适配器)。**

- **4**(已合):消除孤儿、闭合已设计好的缝。
- **1**(引擎收敛 + adapter 桥已大幅推进;残余见 `bd ready` 架构类 epic):共享研究闸 / 消除重复 `_oos_returns` 路径。
- **2(Feature 深模块)**:`alpha/features.py` 已是横截面主路径;勿再扩浅 `Factor` ABC。

候选 5 已因 ≥2 个真适配器(`vol_target`/`turnover_blend`/`expectancy_weight`…)转正;候选 3(CostModel)已落地。原则不变:**过早抽象和不抽象一样坏**,真有 ≥2 适配器再抽。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [1 · 设计哲学](index.md) · [3 · 扩展缝](seams.md) |
| 下游 | [6 · Pod book](citadel-pod-book.md) · [12 自身迭代](advanced.md) |
| 同域 | [9 · vs 主流](vs-mainstream.md) · [4 · 模块图](module-graph.md) |
| ADR / concepts / deep | [ADR-0003 数据平台](../adr/0003-embedded-data-platform-duckdb-dbt-sealed-snapshots.md) · [参数与过拟合](../deep/parameters-and-hyperopt.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [8 · 蓝图 PRD](citadel-framework-prd.md)(未落地项=beads)
- **源码:** 候选加深缝以页内链接为准;改缝先读对应 `tests/`
- **外部:** Ousterhout 深模块;López de Prado AFML Ch.7–12
