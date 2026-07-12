# 设计:Universal shadow-test 台(差分引擎对比 + 通用 fixture)

> 2026-07-12 · ticket:`research/backlog/experiment.md`「Universal shadow-test 台」·
> 分支 `worktree-introduce-vectorbt`(vectorbt shadow 引擎已在 `cfab1f6`)· 级别 L

## 1. 问题 + 一个必须先解决的契约裂缝

vectorbt shadow 引擎(`VectorbtEngine`)已落地,但**只有和 `VectorEngine` 系统性差分对比才有价值**。
着手时发现一条**契约不一致**(差分工作的第一个发现,不是噪音):

- 本 worktree 的 `VectorEngine` 只暴露 `oos_returns(signal_fn, bundle, *, n_folds, embargo, fee)`
  —— 这是**研究闸的 purged/embargo walk-forward 契约**(`BacktestEngine` Protocol,`engine.py:29`)。
- 但 `VectorbtEngine` 实现的是 `run(signal, bars) -> BacktestResult` —— 一个**单趟模拟**契约,
  且 docstring 自称"精确镜像 VectorEngine",在本分支里**并不成立**(VectorEngine 没有 `.run`)。

**两个引擎当前不共享契约,差分无从做起。** 这是设计的核心:必须先确立一个两个引擎都满足的
**共享单趟模拟契约**,差分才有 apples-to-apples 的基准。

## 2. 设计:两个 seam,别混为一谈(高内聚低耦合)

框架里其实有**两个不同的 seam**,此前被混淆:

| seam | 契约 | 用途 | 谁实现 |
|---|---|---|---|
| **研究闸** | `oos_returns(signal_fn, bundle, *, n_folds, embargo, fee)` | purged/embargo walk-forward,喂 gates(DSR/PBO) | `VectorEngine`(保持不动) |
| **单趟模拟(新显式化)** | `run(signal, bars) -> BacktestResult` | 权重面板 → 净值曲线,纯模拟 | `VectorEngine`(**新增 `.run`**)、`VectorbtEngine`(已有) |

**差分只在"单趟模拟"这个 seam 上做**——因为那才是"weights → equity"的纯模拟,vectorbt 的
`Portfolio` 是它的 apples-to-apples 交叉验证;`oos_returns` 的分折是研究闸机制,vectorbt 原生不做。

### 组件(三个解耦模块 + 一处引擎补齐)

1. **`SimEngine` Protocol(新,`engine.py`)**:`run(signal: pd.Series, bars: pd.DataFrame, *, periods_per_year: int) -> BacktestResult`。
   与研究闸的 `BacktestEngine` Protocol **并列、不替换**。这是差分 harness 唯一认的契约。
2. **`VectorEngine.run`(新增方法,`engine.py`)**:单趟版本——信号 shift 1(因果)、`weights × 次期收益 − turnover × fee` → `(1+net).cumprod()` → `compute_metrics`。与 `VectorbtEngine.run` 共用一套成本/对齐口径(single-source),分歧才干净。
3. **`fixtures.py`(新,`src/quant/backtest/`)**:通用 strategy-agnostic fixture。`list[FixtureCase]`,`FixtureCase = (name, signal: pd.Series, bars: pd.DataFrame, dims: tuple[str,...])`。确定性合成(固定种子),零网络。**覆盖 ≥6 个引擎会分歧的维度**:long-only / long-short / 全空仓 / 多资产 / 带 fee / 停牌 gap(NaN)/ 不同频率。**不许偏袒某类策略**。
4. **`differential.py`(新,`src/quant/backtest/`)**:`differential_compare(engines: dict[str, SimEngine], fixtures, *, tol) -> DiffReport`。每 fixture 过每引擎,比 equity 端点 / summary 指标是否在 tol 内一致,分歧带归因(哪个指标、差多少、哪根 bar)。**harness 只认 `SimEngine.run` 契约,不知道任何具体引擎**;加新引擎 = dict 里加一行,harness 零改。
5. **vectorbt 1.x 对账**:实际 `uv sync --extra vectorbt`(隔离 env,**绝不动主 `.venv`**),把 `VectorbtEngine.from_orders` 从 0.x API 对到 1.x;探明 pandas 3.x bump 是否破坏主 suite——若破坏,`[vectorbt]` 走**隔离 env 模式**(qlib_lab 先例),主 suite 保持 skip-if-absent。

## 3. 契约冻结(fan-out 各 agent 共享,先定后并行)

- **Fixture 格式**:`FixtureCase = NamedTuple(name: str, signal: pd.Series, bars: pd.DataFrame, dims: tuple[str,...])`;`bars` 列 = `open, high, low, close, volume`,UTC 索引;`signal` = 目标权重(单资产 Series 或多资产 DataFrame,先做单资产 Series)。
- **SimEngine 契约**:`run(signal, bars, *, periods_per_year=252) -> BacktestResult`。

## 4. 文件域

`src/quant/backtest/{engine.py(+SimEngine Protocol,+VectorEngine.run),__init__.py(export),vectorbt_engine.py(1.x 对账)}`
+ 新 `src/quant/backtest/{fixtures.py,differential.py}` + `tests/test_differential.py` + `tests/test_fixtures.py`
+ `research/shadow_differential_compare.json`(对比收据)+ `research/shadow_differential_result.html`(图)。

## 5. 非目标

- 不把 shadow 引擎升成第三道 gate(cross-check ≠ 裁决)。
- 不替换 VectorEngine(那是本台通过后的后续决策)。
- 不引 vectorbt PRO / mlfinlab 付费闭源。
- 不改 `oos_returns` 研究闸契约(只**新增**并列的 SimEngine seam)。

## 6. 验收

① fixture ≥6 分歧维度;② `differential_compare(VectorEngine vs VectorbtEngine)` 主导案例 tol 内一致、
分歧有根因,冻结 `research/shadow_differential_compare.json`;③ harness 引擎无关(加一个假引擎 stub 零改
harness 验证);④ 全量 `pytest`/`ruff`/`mypy` 绿(vectorbt 腿 skip-if-absent);⑤ 差分结果图 + docs/changelog。

## 7. fan-out 计划(honor "fan out" + 保 "高内聚")

沿**真实 seam**切,不切碎耦合代码:
- **[我·核心,内聚]** `SimEngine` Protocol + `VectorEngine.run` + `differential.py` + 集成/验证/图/PR。
- **[Agent A·并行]** `fixtures.py` —— 按上面冻结的 `FixtureCase` 格式产 ≥6 维度通用 fixture + `tests/test_fixtures.py`。自包含。
- **[Agent B·并行]** vectorbt 1.x 对账 —— 隔离 env `uv sync --extra vectorbt`,`from_orders` 0.x→1.x,跑通已存在的 `tests/test_vectorbt_engine.py`,报告 API diff + pandas 3.x 是否破坏主 suite。**绝不动主 .venv、不开 PR。**
