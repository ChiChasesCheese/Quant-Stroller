# Agent-Driven Research Framework — 设计文档

日期:2026-06-26
状态:待 review
范围:A(robustness 契约 = 自动闸门)+ B(共享底座 = 干净版本化 artifact + 实验 ledger)。**C(整合/strategy book)明确推迟。**

## 1. 背景与目标

仓库现状:一个很强的"生成 + 验证"前端(scout 找题 → routine 派 agent → 收紧的验收)。但本会话的 fan-out 暴露了系统性缺口:

- 两个独立 agent 各自手动 winsorize,一个腐坏 tick(TIE +721229%/天)凭空制造了 **+0.67 的假 Sharpe** —— 只因两人碰巧 clip 才没蒙混过关。
- 每个 `research/*.py` harness 各写各的数据加载/清洗/指标,**没有强制的防泄漏/统计闸门**。
- 50+ 实验试下来,任何 "winner" 的 p 值都被暗中稀释,**没有多重检验校正**,也没有可查询的实验记录。

**目标**:把"robust"做成一个 **mandatory chokepoint** —— 每个回测都必须穿过的 harness,它只喂干净版本化数据、自动跑防泄漏/统计闸门、把每次运行写进可查询 ledger。然后以此为基准 fan out agents,各自打硬一个 robustness 维度,并让所有策略重跑穿过它。

**非目标(本期)**:strategy book / 组合收敛(C);执行现实主义(冲击/容量/借券)暂缓;真 FDR 跨程序硬卡。

## 2. 核心决策(grilling 定稿)

| # | 决策 | 结论 |
|---|---|---|
| Q1 | 强制边界 | **Mandatory chokepoint** `run_experiment(...)`,标准股票/日频路径强制;新资产类(FX/期权/intraday)走声明式扩展 seam(声明适用哪些闸门) |
| Q2 | 契约 | **harness 拥有整条 pipeline**(数据→切分→成本→指标→闸门→ledger);agent 只交信号/权重函数,复用 `PortfolioStrategy.target_weights` / `Strategy.signals` ABC |
| Q3 | 数据 artifact | **构建期一次性清洗**:复权价优先 + 残余坏 tick 用 spike-and-reversal 识别 + 无法可信清洗的置 NaN;**不可变、内容哈希版本化** + manifest(源/日期/规则/missing);小数据进 git,大数据进 R2,**集中清洗一次** |
| Q4 | 防泄漏闸门 | ① **自动截断不变性闸门**(harness 截断重算信号,变了即 FAIL);② **purged + embargoed walk-forward**,embargo = 策略声明的 `max(lookback, holding)`;策略声明回看/持有期 |
| Q5 | Ledger | **append-only 一条记录一文件**(parquet),DuckDB 只读 glob 查询,**提交进 git**;并行/独立 agent 各写各文件 → 零锁、零 merge 冲突 |
| Q6 | 统计闸门 | ① **单实验 Deflated Sharpe(硬 block)** —— harness 知道扫了几组 N;② **程序级家族拥挤(软 warn)** —— 读 ledger 家族标签打 haircut,不假装精确 FDR |
| Q7 | 执行闸门 | **暂缓**。保留平 bps + 2× 成本;冲击/容量/借券登记为"已声明、暂不强制"的 later 闸门 |
| Q8 | Fan-out | 生产是 **独立 cloud 沙箱**(无泄漏/锁)。真问题 = **artifact 分发**(小数据 git 自带、大数据 R2 按版本 pull、集中清洗一次)+ **append-only ledger**(无冲突累积)。本地 worktree 隔离 guard 降为可选 |

## 3. 架构与组件

新增包 `quant.experiment`(实验 harness),复用现有 `quant.data` / `quant.alpha` / `quant.strategy` / `quant.backtest`。

### 3.1 `quant.experiment.harness` — 强制入口
- **做什么**:`run_experiment(strategy, universe, param_grid, window, *, artifact_version) -> ExperimentResult`。唯一的回测 chokepoint。`strategy` 是一个 `PortfolioStrategy`/`Strategy` 实例,同时携带 §3.5 的声明字段(lookback/holding/family/applicable_gates)。
- **拥有**:加载版本化干净 artifact → 对每个 (参数组 × purged/embargo fold):跑截断闸门、切分、驱动策略的信号/权重函数、套成本、算指标 → 聚合 → DSR 闸门(对参数扫描)→ 拥挤 warn → 出 verdict → 写 ledger。
- **依赖**:artifacts、gates、ledger、`backtest.metrics`、策略 ABC。
- **返回**:`ExperimentResult`(逐 fold 指标、每个闸门结果、DSR、verdict、artifact 版本)。**任何 blocking 闸门 FAIL → verdict=FAIL,绝不静默放行。**

### 3.2 `quant.experiment.gates` — robustness 契约
组合式闸门函数,各自返回 `GateResult(severity, detail)`:
- `truncation_invariance_gate(signal, panel)` — 截断重算,信号变化即 FAIL(机械抓 lookahead,不靠信任)。
- `deflated_sharpe_gate(returns, n_trials, ...)` — Bailey-López de Prado DSR;扛不住对 N 次扫描的 deflation 即 FAIL。
- `data_quality_gate(panel)` — 包 `quant.data.quality.audit_bars`/`audit_universe`,FAIL 级即 FAIL。
- `crowding_warn(family_tag, ledger)` — 读 ledger 家族试验数,只 WARN。
- `purged_walkforward(window, lookback, holding)` — 切分协议(供 harness 调用,非 pass/fail)。

每个闸门标注 blocking / advisory。新维度 = 加一个 gate 函数 + 接进 harness 的 contract 列表。

### 3.3 `quant.data.artifacts` — 版本化干净数据
- **做什么**:`build_artifact(spec) -> (artifact, manifest)`;`load_artifact(version) -> panel`。
- **清洗**:复权价优先(`YahooChartSource` 取 v8 已有的 `adjclose`)+ spike-and-reversal 坏 tick 识别 + 无法清洗置 NaN。
- **版本化**:内容哈希 + manifest(源/构建日/清洗规则/missing 名单)。小 artifact + manifest 进 git,大的进 R2。
- **依赖**:`quant.data.ingest`(load_bars)、`quant.data.universe`(PIT)、`quant.data.quality`。

### 3.4 `quant.experiment.ledger` — 实验记录
- **做什么**:`record(result) -> path`(写 `ledger/<exp-id>.parquet`);`load_ledger() -> DataFrame`(DuckDB 只读 glob)。
- **schema**:exp-id、时间、策略名 + 代码哈希、参数、**artifact 版本哈希**、universe、家族标签、逐 fold 指标、每闸门 pass/fail、DSR、verdict、git commit、agent id。
- **持久**:`ledger/` 目录提交进 git → 跨轮可查询记忆(BACKLOG 留叙事,ledger 管结构化事实)。

### 3.5 策略契约扩展(extension seam)
策略(复用 `PortfolioStrategy`/`Strategy`)增声明字段:`lookback`、`holding`、`family_tag`、`applicable_gates`(新资产类用)。harness 据此算 embargo、打家族标签、决定跑哪些闸门。

## 4. 数据流

```
agent: 写信号函数(PortfolioStrategy) + 声明 lookback/holding/family/param_grid/universe
  → run_experiment(...)
      → load_artifact(version)            # 干净、版本化、只读
      → for 参数组 in grid:
           for fold in purged_embargo_split(window, lookback, holding):
                truncation_invariance_gate  # blocking
                drive signal on train≤t, apply on test
                apply costs (flat bps + 2×), compute fold metrics
      → deflated_sharpe_gate(best, n_trials=len(grid))   # blocking
      → data_quality_gate(panel)                          # blocking
      → crowding_warn(family, ledger)                     # advisory
      → verdict (PASS/REJECT) + ExperimentResult
      → ledger.record(result)             # append-only parquet, committed
  → research note 引用 ledger 记录
```

## 5. 错误处理

- **Blocking 闸门 FAIL** → `run_experiment` 返回 verdict=FAIL + 失败闸门 + detail;不静默继续。Agent 必须修或诚实拒绝。
- **Artifact 缺失/版本不符** → 明确报错(去构建 / 从 R2 pull),**绝不临时 ad-hoc 抓取**(否则绕过清洗)。
- **无法清洗的数据格** → NaN,manifest 披露;策略须容忍 NaN。
- **数据质量 FAIL** → 整个实验判数据不可用,与 routine 现有纪律一致。

## 6. 测试策略

- **每个 gate 单测**:截断闸门抓住一个已知 lookahead 信号;DSR 对拍参考实现;purged split 训练/测试无重叠;清洗器去掉合成 spike-reversal 但保留真实财报跳空。
- **harness 集成测试**:已知好策略 PASS;已知泄漏策略被截断闸门 FAIL;纯噪音策略被 DSR FAIL。
- **artifact**:同输入 → 版本哈希稳定;清洗后未复权拆股造成的腐坏日清零(spike-and-reversal 残余为 0),且真实财报跳空被保留。
- **ledger**:两条记录两文件(并发安全);glob 查询正确。

## 7. 范围与分期

**v1(脊柱,本 spec 实现)**:`harness` + 防泄漏闸门(截断 + purged WF)+ `artifacts`(复权清洗 + 版本化)+ `ledger` + DSR 闸门。= A(去执行)+ B(artifact + ledger)。

**推迟**:执行闸门(冲击/容量/借券);R2 大 artifact 分发;程序级 FDR 精细化;整合/strategy book(C);dispatch 自动化。

## 8. Fan-out 用法(框架建成后)

以此框架为基准,fan out agents,每个认领一个 robustness 维度打硬(加 gate / 加清洗后的数据源 / 加 artifact),并把现有/新策略重跑穿过 `run_experiment`。生产 cloud routine:沙箱 clone 自带小 artifact(git)、大 artifact 按版本从 R2 pull,各 agent push 分支 + append-only ledger 记录,零冲突累积。
