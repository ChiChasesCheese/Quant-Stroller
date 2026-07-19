# Citadel 框架 —— 未来接续清单（TODO / future pickup）

!!! note "2026-07-19 总计划已接管"
    对标 Citadel/Optiver/HRT + 开源主流 + 2026 AI agent 栈的**完整差距清单、分组与建票**见
    [HF×AI 架构差距总计划](hf-ai-gap-plan.md)(epic `qs-1yp`)。
    本页保留为 Citadel 方法论遗留条目的短清单;新工作优先跟总计划 epic。

!!! note "落地状态(与当前分支代码核对)"
    本清单写于框架初始化时,此后又落地了一批,**部分条目已过时**:完整因子风险层 `quant.risk`(`FactorModel` / `style_exposures` / `factor_neutralize` / `attribute_pnl` / `propose_transient_factor` / **约束优化器 `optimize_portfolio`**)、可部署性 `quant.experiment.capacity`、信号集成 `quant.model.ensemble`、CLI `quant factor-report` 都已在分支上。下方"带约束优化器"一项已按此订正。**仍真正未落地**的是:`reconcile → ledger` 自动化、实时执行环、Phase-3 日内 alpha、G-P 多资产矩阵解、CPCV-PBO、稳健/重采样组合、更多微结构指标。

> 本初始化已交付完整的 Grinold-Kahn / 多经理流水线(见 [PRD](citadel-framework-prd.md) 的"已交付"段)。
> 这里留下**有意延后或被外部条件阻塞**的接续项,供将来 pickup。每项标注阻塞原因 + 验收标准。

## 阻塞中(需外部条件,非代码可解)

- **`reconcile` → ledger 自动化**。`experiment.reconcile` 已能算实盘 vs 纸面的 tracking error / drift / Sharpe 衰减,但把它接成"自动监控 alpha 衰减"需要**真实/纸面交易 feed**。PRD 里唯一的 open item。*验收:有 live/paper feed 后,reconcile 结果按日落 ledger,衰减超阈值告警。*
- **实时执行环**。框架是研究级;真正的 `while True` 实时引擎 + 券商心跳 + 真实下单不在范围内(见 `vs-mainstream.md`)。*验收:接一个 paper 券商,端到端跑通一笔。*
- **Phase 3 日内 alpha**。日内数据层(Phase 1)+ 日内回测/滑点(Phase 2)已就位;第一个**日内 alpha** 仍 TODO(见 CLAUDE.md)。*验收:1m/5m 信号过 `VectorEngine(session_aware=True)` 双闸,OOS net Sharpe ≥ 0.5。*

## 有意延后(方法学清晰,但需新依赖或更重的验证)

- **Gârleanu-Pedersen 完整多资产 aim 组合**。已交付标量交易速率(`gp_trade_rate`)+ 单信号 alpha 衰减权重(`gp_aim_scale`)+ 部分成交递归(`gp_position_path`),常数对齐论文。**多资产矩阵形式**(矩阵 Riccati 解 `A_xx`、对多个 mean-reversion 速度的 aim 组合)延后。*验收:矩阵解在论文算例上复现,且退化为已交付的标量版。*
- **带约束优化器(QP)**。~~没加~~ **已部分交付**:`quant.risk.optimize.optimize_portfolio` 用 POCS(交替投影)做**因子中性 `Bᵀw=0` + 美元中性 `Σw=0` + 目标 gross + 单名上限**,是无依赖的不等式-QP 替身(`iters>0` 让中性与仓位上限同时成立到容差)。**仍缺**:一般的**换手约束** MV(需要真正的 QP 求解器 cvxpy/quadprog)。*验收:若可接受新依赖,加 `constrained_mean_variance(…, max_turnover=)`,对照 `optimize_portfolio` 的无换手约束解。*
- **CPCV-PBO**。`reconstruct_cpcv_paths` 给单策略的路径分布;跨多个 config 的 **CPCV 版 PBO**(IS 最优在 OOS 是否反转)是自然下一步,可复用 `probability_of_backtest_overfitting` 的 CSCV 逻辑。*验收:多 config 路径矩阵 → PBO,和 sweep 版结果一致。*
- **稳健 / 重采样组合**。Michaud 重采样有效前沿、mean-CVaR LP ——延后(求解器 + 验证偏统计性)。
- **因子预算 cap**。A5 已交付*度量*(`factor_exposures`/`factor_risk_decomposition`)+ *构造*(`factor_neutralize`,`B'w=0`);把书的因子暴露**裁到一个预算上限**(而非完全中和)仍是 plan item。

## 可选完善(锦上添花,非空白)

- **更多微结构指标**:VPIN(流毒性)、Kyle's lambda、Roll 有效价差 —— 需分笔/带符号流,或是第二个价差估计器(Amihud 已交付)。
- **诚实闸门接入 promote**:`honesty_report` 可作为 `promote` 的一道前置判决,把 MinTRL/Lo/PSR/haircut 总判决纳入晋级漏斗。

## 接续怎么开始

1. 从最新 main 起分支(框架已 merge 进 main)。
2. 选一项,先读对应已交付模块的测试(`tests/` 是契约的事实来源)。
3. TDD:先写测试再实现,过 `uv run pytest` + `ruff` + `mypy --strict` + `mkdocs --strict` 四关。
4. 公共 API 经 `quant.*` 前门暴露,文档进 [能力速查](../reference/capabilities.md) 与 [研究纪律+资金分配](citadel-research-and-sizing.md)。
