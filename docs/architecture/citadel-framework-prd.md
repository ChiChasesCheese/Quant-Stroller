# 8 · 框架蓝图 PRD（Citadel 式）

!!! note "落地状态（2026-07-19 与 `src/quant` 核对;2026-10-13 复核票状态）"
    **核心 epic 与扩展均已落地：** 中央风控/资金 `quant.portfolio.allocation`（`pod_stopout` / `cap_gross` / `rolling_sharpe_weights` / `correlation_penalty` / `allocate`）、因子中和 `quant.portfolio.factor_risk`、书级闸门 `quant.experiment.book.gate_book`、对账 `quant.experiment.reconcile`、Kelly `quant.portfolio.kelly`、VaR/ES `quant.portfolio.risk_metrics`、CPCV/折价 `quant.experiment.{splits,stats}`、执行 `quant.execution.optimal_execution` + `quant.portfolio.dynamic_trading`（G-P 标量 + 多资产矩阵 `gp_trade_matrix`）。
    **超出原 epic、亦已落地：** 完整因子风险层 `quant.risk`（`FactorModel` / `factor_neutralize` / `attribute_pnl` / `optimize_portfolio` POCS）、可部署性 `quant.experiment.capacity`、信号集成 `quant.model`、CLI `quant factor-report`、衰减侧车 `DefaultDecayMonitor`、整书执行闸 `book_e2e`。
    **2026-07 后续已关票：** 因子暴露预算 cap `factor_budget_cap`（`qs-2xm`）、G-P 多资产矩阵 Riccati（`qs-tnc`）、换手约束 MV `constrained_mean_variance`（`qs-l5z`，`[opt]` cvxpy）、跨 config CPCV-PBO `cpcv_pbo`（`qs-2al`）、incubation→reconcile 闭环 `papertrack.incubation_feed`（`qs-av1`）。
    **仍未落地（beads，勿当现状）：** 连续上新 pod 顶替 kill（`relock` 只是单槽近似）；慢+快日内分层（`qs-w3l`，blocked）。

> **性质：** living PRD · 来源 `research/citadel_framework_research.md`（多经理平台 + 反过拟合文献）。
> 把精英多经理平台的**组织原则**落成可测架构——薄 Python 胶水（EODHD/fornax raw · ccxt · Nautilus · DuckDB；yfinance 适配器已于 qs-6yyk.1 删除），**不是**克隆纳秒执行栈。

## 1. 愿景

研究与验证核：许多独立 alpha **pod** + 凌驾于单 pod 的中央风险 + 按绩效动态拨资 + 诚实统计漏斗（坏想法快杀）。
产品不是「一条策略」，而是制造、风控预算、组合低相关策略并拒绝过拟合/不可执行想法的**机器**。

### 一条分工铁律

> *Firm 提供基础设施、资本与风险监督；pod 提供 alpha。一切由此分工流出。*

| 职能 | Citadel 侧 | 本仓缝（现状） |
|---|---|---|
| Alpha | Pods / PM | `Factor` / `Strategy` ABC，`quant.alpha.*` |
| 风险 | 中央 PCG，独立否决 | `portfolio.allocation`（书级）+ `execution.risk` / `ProtectionManager`（实盘）+ `quant.risk`（因子层） |
| 资金分配 | CIO，Sharpe/回撤/相关 | `allocate` / `rolling_sharpe_weights` / `correlation_penalty` |
| 执行 | 集中共享 | `BrokerRouter`，`NautilusEngine` / `BookNautilusEngine`，`LiveEngine` |
| 数据 / 技术 | 中央平台，PIT | `data.*`，`BarStore`，PIT universe，`raw→bars→panel` |
| 「边是否真」 | 统计闸（PBO/DSR/t>3） | `run_experiment` + `promote` 双闸 |

历史缺口曾是「中央两层风险 + 动态拨资」；**该柱已落地**。当前差分见页首未落地票。

## 2. 已经做对的（勿重建）

- **统计闸 = 公开文献精英标准。** purged/embargo CV、Deflated Sharpe、拥挤检测（Bailey / López de Prado / Harvey-Liu-Zhu）。见 `experiment/harness.py`、`gates.py`。
- **双闸晋级。** 向量研究过滤 → 事件执行保真；`promote()` 编码 `confirmed = research AND execution`。
- **PIT / 去幸存者。** `SP500Universe`、CN `pre_close` 总回报、`audit_bars`。
- **库优于框架** + mypy-strict + ruff + tests-as-spec。
- **风险原语可组合。** `vol_target` / `drawdown_guard` / `risk_parity` / `mean_variance` / `combine_sleeves` / `ProtectionManager` —— 现已由 `allocation` 与 `gate_book` 收成书级引擎。

## 3. 历史缺口 → 现状对照

| # | 原缺口表述 | 现状 | 证据 / 残留 |
|---|---|---|---|
| G1 | 无中央两层风险引擎 | **已落地** | `pod_stopout` + `cap_gross` + `allocate` |
| G2 | 无动态资金分配 | **已落地** | `rolling_sharpe_weights`；相关降权 `correlation_penalty` |
| G3 | 回撤止损仅单策略 | **已落地** | `PodRiskLimits` 降险→kill（可 `relock`）；连续换人闭环仍缺 |
| G4 | 无因子暴露预算 | **已落地** | 测量 `factor_exposures` + 完全中和 `factor_neutralize` + 预算 cap `factor_budget_cap`（`qs-2xm`） |
| G5 | alpha 组合即兴 | **已落地** | `bounded_max_sharpe` / `rolling_alpha_blend` + `alpha.breadth`（Fundamental Law 可算） |
| G6 | 无 sim-vs-live 对账 | **已落地** | `reconcile` / `DefaultDecayMonitor`；incubation→reconcile 闭环 `qs-av1` 已关 |
| G7 | 架构文档分散陈旧 | **已落地并持续审计** | 本站 engineer 0–13 + ADR；引擎名已对齐 Vector/Nautilus |

## 4. 目标架构（= 当前书级管线）

![citadel-book-pipeline](../diagrams/citadel-book-pipeline.drawio)

模块 **`quant.portfolio.allocation`**：中央风险 + 拨资，组合既有 `risk_overlay` / `construction` / `sleeves`，研究侧纯因果 pandas，输出可直喂 `run_experiment`。

### 设计铁律（测试强制）

1. **因果。** 日 *t* 决策只用到 *t−1*（同 `vol_target` / `drawdown_guard` 滞后）。
2. **可组合。** 分配结果是合法 `run_experiment` 输入——书与信号同闸。
3. **永远两层。** pod 限与 firm 限同评；单 pod 合规仍可被 firm 毛敞口裁切。
4. **研究无隐状态。** 权重是输入收益面板的确定性函数；生产锁在 `ProtectionManager`。

## 5. Epics（交付清单，非待办）

验收条：绿 `uv run pytest` + `ruff` + `mypy src`；TDD；显式「未来 bar 不能动今日决策」测试。

### EPIC A — 中央两层风险（G1/G3/G4） · 已交付

- **A1** `PodRiskLimits`：`derisk_drawdown` / `kill_drawdown` / `derisk_scale` / `relock`（firm `max_gross` 在 `cap_gross`，不在 dataclass）
- **A2** `pod_stopout`：因果乘数 `1.0` / 降险 / `0.0` latched kill
- **A3/A4** `gross_exposure` / `net_exposure` / `cap_gross`（只降不升）
- **A5** 测量已交；预算 cap `factor_budget_cap` 已交（`qs-2xm`）

### EPIC B — 动态拨资（G2/G5） · 已交付

- **B1** `rolling_sharpe_weights`（因果 lag-1，Sharpe≤0 → 0 资本）
- **B2** `correlation_penalty` + `allocate(decorrelate=True)`
- **B3** `allocate(...)` → `AllocationResult`
- **B4** 广度可观测：`quant.alpha.breadth`（关闭 G5）

### EPIC C — 书 → 闸门 · 已交付

- `gate_book`：allocate → Deflated-Sharpe + 分散度闸 → `BookResult`（含 `var_95`/`es_95`）
- 整书执行：`book_e2e_check` / `BookNautilusEngine`（双闸书级）

### EPIC D — 对账 / 衰减 · 已交付

- `reconcile` → `ReconcileResult`；`DecayMonitor` + daily patrol
- incubation→reconcile 闭环常态化（`qs-av1` 已关，`papertrack.incubation_feed`）

### EPIC E — 文档站 · 已交付（持续刷新）

- 本 PRD + [6 · Pod book](citadel-pod-book.md) + [7 · 研究纪律](citadel-research-and-sizing.md)
- mkdocstrings API；`mkdocs build --strict` 绿

## 6. 扩展交付（超出原 epic）

- **广度 / 组合：** `bounded_max_sharpe`、HRP、`risk_contributions` / `effective_number_of_bets` / `diversification_ratio`
- **杠杆：** `kelly_fraction` / `kelly_weights` / `kelly_growth_rate`
- **风险：** `relock`、`cap_weights`、`risk_metrics`、`stress_report`、多因子 `factor_exposures`、`quant.risk.optimize_portfolio`
- **执行：** Almgren-Chriss；G-P 标量路径 + 多资产矩阵 `gp_trade_matrix`（`qs-tnc`）
- **验证：** CPCV、`breakeven_sharpe` / `max_trials` / `minimum_backtest_length`、`haircut_sharpe`
- **入口：** `quant book` CLI；集成测 `tests/integration/test_alpha_to_book_integration.py`

实现模块（tests-as-spec）：`quant.alpha.breadth` · `portfolio.allocation` · `portfolio.construction` · `portfolio.kelly` · `portfolio.dynamic_trading` · `portfolio.factor_risk` · `portfolio.risk_metrics` · `experiment.book` · `experiment.reconcile` · `experiment.stats` · `experiment.splits` · `backtest.regime.stress_report` · `execution.optimal_execution`。

## 7. 非目标

- 无纳秒 / FPGA / 托管；只要 OMS/EMS 分离 + 强制预交易风险闸的架构。
- 不克隆专有内部数字；5%/7.5% 是可配默认，不是 Citadel 实阈值宣称。
- 分配层不引入重依赖——纯 numpy/pandas。

## 8. 切片完成定义

- ≥3 独立 sleeve 走 `allocate()` → `gate_book` / `run_experiment`，得诚实 PASS/REJECT，审计面板可见 stop-out 与动态资本。
- 新模块因果（前瞻测试）、mypy-strict、tests-as-spec。
- 站点一处说清：设计图 + API；`mkdocs build --strict` 绿。

## 9. 参考

完整溯源：`research/citadel_framework_research.md`。锚点：Citadel PCG/pod；Millennium 5%/7.5%；反过拟合（DSR / PBO/CSCV / t>3）；Grinold-Kahn；HRP；Almgren-Chriss；Gârleanu-Pedersen。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [0 · 入职](../engineer/index.md) · [1 · 设计哲学](index.md) |
| 下游 | [6 · Pod book](citadel-pod-book.md) · [7 · 研究纪律](citadel-research-and-sizing.md) |
| 同域 | [5 · 风险层](risk-layer.md) · [多策略平台概念](../concepts/citadel-multi-pod-platform.md) |
| ADR / concepts / deep | [ADR-0001 stack](../adr/0001-strategy-stack-not-layer.md) · [多重检验](../concepts/multiple-testing.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [能力速查](../reference/capabilities.md);已关票 `qs-tnc`/`qs-2xm`/`qs-av1`/`qs-l5z`/`qs-2al`;未落地 `qs-w3l`
- **源码:** [`portfolio/allocation.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/portfolio/allocation.py) · [`experiment/book.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/experiment/book.py) · [`experiment/reconcile.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/experiment/reconcile.py)
- **研究:** `research/citadel_framework_research.md`
- **外部:** Bailey DSR; Harvey-Liu-Zhu t>3; Almgren-Chriss; Gârleanu-Pedersen JF 2013
