# 6 · Pod book — 中央风控与资金分配

!!! note "落地状态（与当前分支代码核对）"
    **本页描述的 API 均已落地。** `PodRiskLimits` / `AllocationResult` / `pod_stopout` / `gross_exposure` / `net_exposure` / `cap_gross` / `rolling_sharpe_weights` / `correlation_penalty` / `apply_capacity_bounds` / `allocate` → [`quant.portfolio.allocation`](#api-ref)；`gate_book` / `book_diversification_gate` / `BookResult`（`.detail` 含 `var_95`/`es_95`；可选 `candidates=` 写入 `marginal_contributions` 报告层，非杀闸）→ `quant.experiment.book`；`reconcile` / `ReconcileResult` → `quant.experiment.reconcile`；`rolling_beta` / `beta_hedge` / `factor_exposures` → `quant.portfolio.factor_risk`（`cap_weights` 在 `construction`，`allocate` 复用）；增量持仓边际贡献 → `quant.portfolio.attribution`。
    **仍是路线图：** 连续上新 pod 顶替 kill（`relock` 仅为单槽复活近似）。（2026-10 注：incubation→reconcile 闭环 `qs-av1`、因子暴露预算 cap `factor_budget_cap` / `qs-2xm` 均已关票落地。）

> 把一堆独立 alpha **pod**（收益流）收成 Citadel 式 **book** 的层：同时跑两层风控并决定每 pod 资本——且严格因果，整本书可再过 `run_experiment`。模块：[`quant.portfolio.allocation`](#api-ref)。蓝图见 [8 · 框架蓝图 PRD](citadel-framework-prd.md)。

## 为什么需要这一层

单条 Sharpe 0.6 袖套不稀奇。平台优势是：组合多条低相关 pod、中央预算风险、从输家快速抽资。精英多经理平台同一原则：

> *Firm 提供基础设施、资本与风险监督；pod 提供 alpha。*

本仓已有 alpha 缝（`Factor`/`Strategy`）、统计杀闸（`run_experiment`）、风险原语（`vol_target` / `drawdown_guard` / `risk_parity` / `combine_sleeves`）。缺的是把它们收成书的**中央两层风险 + 动态拨资**——即本模块（已交付）。

## 设计图 — 两层管线

```mermaid
flowchart LR
  subgraph Pods["Pods — 独立 alpha 单元"]
    P1["pod A returns"]
    P2["pod B returns"]
    P3["pod … returns"]
  end

  subgraph Tier1["Tier 1 · 每 pod 风险"]
    SO["pod_stopout<br/>5% → 降险 (½)<br/>7.5% → kill (锁存)"]
  end

  subgraph Capital["动态资本"]
    RW["rolling_sharpe_weights<br/>资本 → 高 Sharpe pod"]
  end

  subgraph Tier2["Tier 2 · firm 风险"]
    CG["cap_gross<br/>去杠杆至 max_gross"]
  end

  P1 & P2 & P3 --> SO
  P1 & P2 & P3 --> RW
  SO --> MUL(("× "))
  RW --> MUL
  MUL --> CG --> BOOK["firm_return<br/>+ per-pod weights<br/>(AllocationResult)"]
  BOOK --> GATE["run_experiment<br/>purged-CV · DSR · PBO"]
```

两层**同时**跑：pod 自限内仍可被 firm 毛敞口裁切。输出是普通收益/权重面板——泄漏的分配器会和泄漏信号一样死在截断闸上。

## `allocate()` 流程

```mermaid
sequenceDiagram
  participant U as caller
  participant A as allocate()
  participant S as pod_stopout (per pod)
  participant W as rolling_sharpe_weights
  participant Cap as apply_capacity_bounds
  participant C as cap_gross
  U->>A: pod_returns, window, limits, max_gross [, capacity_usd, firm_nav]
  A->>A: 对齐收益面板（日期 inner-join）
  A->>S: 每 pod 回撤止损（因果、kill 锁存）
  A->>W: 滚动 Sharpe 资本权重（因果、lag-1）
  A->>Cap: 可选 F4 容量上界缩放（非杀闸）
  A->>A: effective = base_weights × stopout
  A->>C: firm 毛敞口上限（只降不升）
  A->>U: AllocationResult(firm_return, weights, stopout)
```

F4 容量进 allocate 是 **上界缩放**：`capacity_usd[pod] / firm_nav` 封顶单 pod 权重，溢出资本瀑布给仍有 headroom 的 pod。缺省 `capacity_usd` 时路径与旧版字节兼容；**从不**因容量把 pod 锁死为 0，也**从不**单独因容量让 `gate_book` REJECT（propshop：capacity 只报上界，不作杀闸）。

### 不变量：因果

日 *t* 决策只用到 *t−1*（同 `vol_target` / `drawdown_guard`）。日 *t* 打印的收益不能推动日 *t* 自身的资本或风险。由 `tests/portfolio/test_allocation.py` 的「未来 bar 不能动今日决策」强制。

## API 与类参考 {#api-ref}

### `PodRiskLimits`（frozen dataclass）

每 pod 风险预算。默认对齐公开的 Millennium 止损模式。

| 字段 | 类型 | 默认 | 含义 |
|---|---|---|---|
| `derisk_drawdown` | `float` | `0.05` | 回撤过此 → 资本乘 `derisk_scale`（可恢复） |
| `kill_drawdown` | `float` | `0.075` | 回撤过此 → pod 终止 |
| `derisk_scale` | `float` | `0.5` | 降险带内资本乘数 |
| `relock` | `int` | `0` | kill 冷却 bar 数：`0`=永久锁存；`>0`=冷却后重置高水位重开槽（近似换人） |

校验：`0 < derisk_drawdown < kill_drawdown`，`derisk_scale ∈ [0, 1)`，`relock ≥ 0`。

### `AllocationResult`（dataclass）

| 字段 | 类型 | 含义 |
|---|---|---|
| `firm_return` | `pd.Series` | 书级收益流 —— 合法 `run_experiment` 输入 |
| `weights` | `pd.DataFrame` | 每 pod **有效**资本（stop-out 与毛敞口后） |
| `stopout` | `pd.DataFrame` | 每 pod 风险乘数，供审计 |

`gate_book` 的 `BookResult.detail` 另带尾部风险：`var_95` / `es_95`（经 [`quant.portfolio.risk_metrics`](citadel-framework-prd.md)）。

### 函数

| 签名 | 返回 | 契约 |
|---|---|---|
| `pod_stopout(returns, limits=PodRiskLimits())` | `pd.Series` | 因果敞口乘数：`1.0` / `derisk_scale` / `0.0`。kill **锁存**；降险带可恢复 |
| `gross_exposure(weights)` | `pd.Series` | 每日期毛敞口（L1，`Σ\|w\|`） |
| `net_exposure(weights)` | `pd.Series` | 每日期净敞口（`Σw`） |
| `cap_gross(weights, *, max_gross=1.0)` | `pd.DataFrame` | 将当日书**向下**缩放到毛敞口 ≤ `max_gross`；已在限内不动（从不加杠杆） |
| `rolling_sharpe_weights(returns, *, window, periods_per_year=252)` | `pd.DataFrame` | 因果 lag-1 资本权重 ∝ 滚动 Sharpe（≤0 → 0）；行内正权重和为 1（全非正则 0） |
| `correlation_penalty(returns, *, window)` | `pd.DataFrame` | 因果 lag-1 乘数 ∈ `[0,1]` = `1 − mean‖corr‖`；独立 pod 满权，冗余趋 0 |
| `apply_capacity_bounds(weights, capacity_usd, *, firm_nav)` | `pd.DataFrame` | F4 上界缩放：每 pod 权重 ≤ `capacity/firm_nav`，溢出按 headroom 瀑布重分；缺省 pod = 无界。**非杀闸** |
| `cap_weights(weights, *, bound)` | `pd.Series` | 单名权重上限，超额均分，总和不变；不可行 → 等权 |
| `allocate(pod_returns, *, window, limits=PodRiskLimits(), max_gross=1.0, periods_per_year=252, decorrelate=False, max_weight=None, scheme="rolling_sharpe", capacity_usd=None, firm_nav=None)` | `AllocationResult` | 全管线：stop-out → Sharpe/ERC 权重（×相关惩罚 / 单名上限 / 可选容量上界）→ 毛敞口 → 书收益。`capacity_usd` 需同时给 `firm_nav` |

## 给书写闸 — 统计杀上一层

书与单信号同一诚实条。`gate_book`（[`quant.experiment.book`](citadel-framework-prd.md)）先 allocate，再对 firm 收益跑 **deflated-Sharpe**（多重检验后边是否还在）+ **真实分散度**（合袖是否真赢最佳单袖）。漂亮混合不能因为零件分开好看就混过去。

```mermaid
flowchart LR
  PODS["pod returns"] --> ALLOC["allocate()"]
  ALLOC --> FIRM["firm_return"]
  FIRM --> DSR["deflated_sharpe_gate<br/>(n_trials)"]
  PODS --> DIV["book_diversification_gate<br/>(div_ratio > 1?)"]
  DSR --> V{"any FAIL?"}
  DIV --> V
  V -->|no| PASS["BookResult: PASS"]
  V -->|yes| REJ["BookResult: REJECT"]
```

| 签名 | 返回 | 契约 |
|---|---|---|
| `book_diversification_gate(pod_returns, *, periods_per_year=252)` | `GateResult` | `div_ratio ≤ 1` → WARN（分散幻觉）；否则 OK |
| `gate_book(pod_returns, *, n_trials, window, limits=PodRiskLimits(), max_gross=1.0, periods_per_year=252, decorrelate=False, max_weight=None, capacity_usd=None, firm_nav=None, family="book", ledger_root=None, exp_id=None, candidates=None, test_weights=(0.05, 0.1, 0.2))` | `BookResult` | allocate → DSR + 分散度 → `PASS`/`REJECT`，携带完整 `AllocationResult`（+ `.detail` 尾部）；`capacity_usd`/`firm_nav` 原样转给 allocate（缩放权重，非杀闸）；`ledger_root` 时写入研究 ledger（scoreboard 可见） |

### 部署后 — sim vs live 对账

闸门回答「边是否真」与「能否扛真实执行」。上线后 `reconcile`（[`quant.experiment.reconcile`](citadel-framework-prd.md)）闭合：对照晋升时的纸面流，暴露未建模成本（负 **mean drift**）、边侵蚀（负 **Sharpe decay**）、执行噪声（升 **tracking error**）。

| 签名 | 返回 | 契约 |
|---|---|---|
| `reconcile(live_returns, paper_returns, *, periods_per_year=252)` | `ReconcileResult` | 对齐后报 `correlation` / `tracking_error` / `mean_drift` / `paper_sharpe`/`live_sharpe` / `sharpe_decay` / `hit_rate`（纯函数，测时无需 live feed） |

## 因子中和 — 留下特异性

构造目标：最大化特异风险、中和宽基因子暴露（beta/规模/动量），常用指数/期货对冲腿。[`quant.portfolio.factor_risk`](citadel-framework-prd.md) 做收益流版：估滚动 beta，减掉因子模仿成分，留残差。均因果（beta lag-1）。

| 签名 | 返回 | 契约 |
|---|---|---|
| `rolling_beta(returns, factor, *, window)` | `pd.Series` | 因果 lag-1 滚动 beta；窗口内因子无方差 → NaN |
| `beta_hedge(returns, factor, *, window)` | `pd.Series` | 残差 `returns − beta_{t−1}·factor_t` |
| `factor_exposures(returns, factors)` | `FactorExposure` | 多因子 OLS loadings + `alpha` / `r_squared` / `idio_vol` vs `total_vol` |

```python
from quant.portfolio.factor_risk import beta_hedge
# 相对市场因子（如 SPY 收益）中和书收益
neutral_book = beta_hedge(book.firm_return, spy_returns, window=252)
```

## 可跑示例

```python
from quant.portfolio.allocation import PodRiskLimits, allocate

# 三条独立、市场中性袖套（FX value / PEAD / low-vol），各为收益 Series
book = allocate(
    {"fx_value": fx_value_ret, "pead": pead_ret, "low_vol": low_vol_ret},
    window=252,
    limits=PodRiskLimits(derisk_drawdown=0.05, kill_drawdown=0.075),
    max_gross=1.0,  # firm 毛敞口；1.0 = 满仓不加杠杆
)

book.firm_return  # 书日收益
book.weights      # 每日实际持有的每 pod 资本（审计）
book.stopout      # 每 pod 风险乘数（1.0 / 0.5 / 0.0）

from quant.backtest.metrics import compute_metrics
print(compute_metrics((1 + book.firm_return.dropna()).cumprod()).summary())
```

## Pod 替换（`relock` 生命周期）

默认 kill = **永久锁存**（`relock=0`）。长样本下波动 pod 会陆续退场。`PodRiskLimits(relock=N)`：kill 后槽位平仓 `N` bar，再重置高水位重开——近似「换人」以保持书末端仍有部署（`tests/portfolio/test_allocation_relock.py`）。`relock=0` 保持原向量化永久锁存路径不变。
**真实平台的连续招新闭环仍未建**——勿把 `relock` 说成完整招聘流水线。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [8 · 蓝图 PRD](citadel-framework-prd.md) · [1 · 设计哲学](index.md) |
| 下游 | [7 · 研究纪律](citadel-research-and-sizing.md) · [book_e2e / promote](../reference/experiment-framework.md) |
| 同域 | [5 · 风险层](risk-layer.md) · [多策略平台](../concepts/citadel-multi-pod-platform.md) |
| ADR / concepts / deep | [风险平价概念](../concepts/risk-parity-and-all-weather.md) · [因子特异](../deep/factor-risk-and-idiosyncratic-alpha.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [能力速查 · portfolio.allocation](../reference/capabilities.md)
- **源码:** [`portfolio/allocation.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/portfolio/allocation.py) · [`experiment/book.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/experiment/book.py) · 测 `tests/portfolio/test_allocation.py`
- **外部:** Millennium/Citadel pod 公开叙述(止损分档)—数字可配,勿当本仓实阈值
