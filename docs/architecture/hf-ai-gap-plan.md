# HF × OSS × 2026 AI — 架构差距总计划

**Date:** 2026-07-19  
**Status:** ACTIVE — epic `qs-1yp` filed; G0 closed in landing PR  
**Trigger:** `/improve-architecture-design` — Citadel / Optiver / HRT 视角 + 开源主流 + 2026 agent 栈对标  
**Owner loop:** autonomous architecture-refinement  

!!! note "2026-10-13 票状态快照(下文是 2026-07-19 计划原文,标「新/open」的多数已关)"
    `qs-1yp.1`–`qs-1yp.23` 除 **`qs-1yp.10`**(Phase-3 首个日内 alpha,open)外**全部 closed**;
    related 票 `qs-av1`/`qs-lop`/`qs-2al`/`qs-2xm`/`qs-l5z`/`qs-tnc`/`qs-s9g`/`qs-lcp`/`qs-1xb`/`qs-9i7`/`qs-9hj`/`qs-p45`/`qs-9zt` 已关;
    仍开:`qs-g6c`(RD-Agent 评估,open)、`qs-2f6` / `qs-w3l`(blocked)、`qs-r8d` / `qs-vfx`(deferred)。
    现状一律以 `bd show <id>` 为准。

> 完整执行版也落在仓库 `docs/superpowers/specs/2026-07-19-hf-ai-architecture-gap-plan.md`（mkdocs 排除目录；beads `--spec-id` 指向那边）。本页为文档站可读副本。

## 1. 定位（先钉死再开票）

本仓是 **<$0.5M propshop 研究纪律框架**，不是 Citadel Securities 的撮合栈，也不是 LEAN 的全资产 OMS。

| 轴 | 已强 | 刻意不追 | 仍缺（本计划） |
|---|---|---|---|
| 研究诚实 | `run_experiment` + DSR/PBO/截断/ledger + 双闸 | 1M-core 农场 / 专有研究 OS | CPCV-PBO、honesty 默认晋级、闭环 decay |
| 数据 | raw→bars→panel、PIT、仓库治理、跨源对账引擎 | kdb/ITCH 级 SoT | tick/LOB 可选缝、借券、日内 alpha 首例 |
| 风险 / book | F1–F5、pod allocate、gate_book | 全公司实时风险总线 | 因子预算(已有票)、realized 校准巡逻、CIO 容量资本 |
| 执行 | Nautilus e2e、LiveEngine 单 tick + `LiveHeartbeat`/`TradeDB`(G1.5)、TCA 票已开 | SOR / NBBO 最佳执行 | TCA 回填(已有票) |
| AI 进化 | scout→triage→bd、jungle、cross-modal、RD-Agent 评估票 | 用 LangGraph 重写核心 | **无人工 CLI 的 propose→gate→mutate 环** + 可审计 agent 状态机 |

**差异化不变**：继续加深「你没法骗自己」的闸门与 PIT；执行/ML 只在 propshop 需要时补，不追 LEAN/Hummingbot 厚度。对照见 [`vs-mainstream.md`](vs-mainstream.md)（原 `citadel-framework-todo.md` 勾选页已退役，开放项迁 beads：`qs-tnc`/`qs-l5z`/`qs-2al`/`qs-2xm`/`qs-s9g`/`qs-lcp`）。

## 2. 对标来源（证据级）

### 2.1 Hedge fund / MM（公开原则 → 本地映射）

| HF 原则 | 本地已有 | 缺口 |
|---|---|---|
| Research *is* the firm (Griffin) | ledger / scoreboard / ideas 闸 | agent 产出未成「可调度研究 OS」 |
| Price-first + best-ex (Zhao / Citadel Sec) | maker/taker、AC 轨迹 | TCA 三价回填 `qs-lop`；无 NBBO/SOR |
| Proprietary risk model under review | `quant.risk` F1–F5 | predicted↔realized 巡逻未常态 |
| Beta/factor neutrality mandatory | neutralize / POCS | 预算 cap `qs-2xm`；非完全中和路径 |
| Attribution = number | `attribute_pnl` | desk 投影收拢 `qs-9hj` |
| Capital follows performance | Sharpe 比例 allocate + F4 容量上界缩放（`qs-1yp.9`） | — |
| Massively parallel research | Prefect / fornax | jungle / zoo 未 cron 化无人值守 |
| Optiver/HRT 微结构深度 | Amihud、日内 bar、Nautilus | 无 tick/LOB；VPIN 等 `qs-lcp` |

### 2.2 开源主流（2026）

| 框架 | 他们强我们薄 | 我们强他们薄 |
|---|---|---|
| Qlib | Alpha158/360、GBDT/NN、online | 强制 DSR/截断；双闸 |
| Zipline | Pipeline、volume-share fill | PIT EDGAR、jungle、ledger crowding |
| VectorBT | 极速扫参 | 故意不给无纪律 hyperopt |
| freqtrade / Hummingbot | 实盘环、Trade DB、RPC | XS 闸门、pod book、因子风险 |
| Nautilus / LEAN | 平台级执行 / 多资产期权 | 研究闸包一层 |
| OpenBB | 广发现面 | 仅 facade，非 SoT（epic `qs-p45` 已交付） |

### 2.3 2026 AI / agent 栈

业界生产默认偏 **LangGraph 式状态机**（显式边、checkpoint、HITL、可回放），CrewAI/AutoGen 偏原型对话。本仓**不引入第二套研究判决 API**；应把已有 seam 编成可持久化状态机：

```
scout harvest → triage (agent) → bd ticket → jungle/AlphaDef propose
  → resolve_bundle → run_queue/run_experiment → ledger
  → (PASS) promote → papertrack → DecayMonitor patrol → alert / mutate
  → (REJECT) research/rejected + ideas page
```

当前断裂点：triage/jungle/promote 仍靠 **人工或单次 agent CLI**；无 durable checkpoint；`created_by` 身份混乱（见 §5）。

## 3. 能力差距清单（按组）

> 已有票只 **挂 related**，不重复建。新票在 §6。

### G0 — 票据卫生 / Agent 身份（本 PR 落地代码 + 规范）

| ID | 项 | 严重度 | 状态 |
|---|---|---|---|
| G0.1 | `BEADS_ACTOR` / `--actor` 注入 scout/triage/review 建票路径 | P1 | **本 PR** |
| G0.2 | triage 补 `origin:scout`（与 `file_ticket` 对齐） | P1 | **本 PR** |
| G0.3 | 标题/标签约定文档化；禁止用 assignee=`fanout-*` 冒充人 | P1 | **本 PR** |
| G0.4 | 开放票补 `module:`/`type:`；全角 `：`→半角 `:`；用户已 defer 票出 ready | P2 | 本轮 bd 卫生 |

**BD 限制**：`created_by` 在 create 时由 actor 链写入，**无一等 rename**；历史票不改写，只规范未来。

### G1 — Live honesty 闭环

| ID | 项 | 严重度 | 已有 / 新 |
|---|---|---|---|
| G1.1 | incubation→reconcile→ledger 常态 | P0 | `qs-av1` |
| G1.2 | TCA 三价回填 cost_profiles | P1 | `qs-lop` |
| G1.3 | `honesty_report` **默认** `promote(require_honesty=True)` | P1 | **新** |
| G1.4 | DecayMonitor 日巡 → 告警通道（notify） | P1 | **新**（AC 对齐 `qs-av1`） |
| G1.5 | LiveEngine 外环心跳 + Trade DB（幂等重放） | P1 | **`qs-1yp.3`**（`LiveHeartbeat` + `TradeDB`） |

### G2 — AI-evolved research OS

| ID | 项 | 严重度 | 已有 / 新 |
|---|---|---|---|
| G2.1 | RD-Agent(Q) 结构评估 | P2 | `qs-g6c` |
| G2.2 | Jungle autoloop cron：propose→queue→gate→mutate | P1 | **落地** `run_autoloop` / `quant jungle-autoloop`（`qs-1yp.4`） |
| G2.3 | 定时 triage agent（rubric→verdict→bd，带稳定 actor） | P1 | **新** |
| G2.4 | 研究状态机（checkpoint / HITL / 回放），包现有 CLI 非重写 | P1 | **落地** `quant.experiment.research_loop` + `quant research-loop`（ADR-0007） |
| G2.5 | 内部 Alpha League（vault 信号共享 + 低相关组合入口） | P2 | **落地** `quant.experiment.alpha_league`（qs-1yp.7） |
| G2.6 | zoo battery + Prefect（算力入口） | P1 | `qs-1xb` — `compute_library(n_jobs=)` + `zoo_alphas`→`run_queue` + `alpha_queue_flow`(2026-10 注:该 Prefect 包装已于 qs-6yyk.5 收拢删除) |

### G3 — Risk / capital ops

| ID | 项 | 严重度 | 已有 / 新 |
|---|---|---|---|
| G3.1 | 因子暴露预算 cap | P2 | `qs-2xm` |
| G3.2 | 换手约束 QP | P2 | `qs-l5z` |
| G3.3 | G-P 多资产矩阵 | P2 | `qs-tnc` |
| G3.4 | Michaud / mean-CVaR | P3 | `qs-s9g` |
| G3.5 | predicted↔realized 风险校准巡逻 | P1 | **新** |
| G3.6 | 容量感知 CIO 资本分配（F4 上界进 allocate） | P1 | **落地**（`apply_capacity_bounds` / `allocate`+`gate_book` 接线；`qs-1yp.9` / #442） |

### G4 — Research gates 补完

| ID | 项 | 严重度 | 已有 / 新 |
|---|---|---|---|
| G4.1 | CPCV-PBO | P2 | `qs-2al` |
| G4.2 | 模块解耦 / import-linter | P1 | `qs-9i7` 族 |

### G5 — Data / microstructure（按需）

| ID | 项 | 严重度 | 已有 / 新 |
|---|---|---|---|
| G5.1 | 日内 R2 持久化 | P2 | `qs-2f6` |
| G5.2 | 慢+快 overlay | P2 | `qs-w3l` |
| G5.3 | VPIN / Kyle / Roll | P3 | `qs-lcp` |
| G5.4 | Phase-3 **首个**日内 alpha（session_aware 双闸） | P1 | **新** |
| G5.5 | Tick/LOB 可选 DataSource 缝（非默认 SoT） | P2 | **`qs-1yp.11`**（`TickLobSource` + `RecordedTickLobSource`） |
| G5.6 | 借券 / HTB 数据轴 | P2 | **新** |

## 4. 不做（写进计划以免漂移）

1. 用 LangGraph/CrewAI **替换** `run_experiment` / ledger / promote。  
2. 自建 kdb 或全量 ITCH 回放（资本规模不匹配）。  
3. 全公司实时风险消息总线。  
4. 重开用户已裁定 defer 的 `qs-r8d` / `qs-vfx`（只移出 `bd ready`）。  
5. 平行第二套 registry / backlog md。

## 5. Agent 建票命名与身份（规范）

### 5.1 Actor（写入 `created_by`）

优先级：`bd --actor` → `$BEADS_ACTOR` → `$BD_ACTOR`(deprecated) → `git user.name` → `$USER`。

| 角色 | 推荐 `BEADS_ACTOR` | 谁设置 |
|---|---|---|
| 云 Cursor agent | `cursor-cloud` | session / environment |
| 本地 Claude Code | `claude-code` 或 git name | 人类本机 |
| scout harvest | `scout-harvest` | `file_ticket` 默认 |
| scout triage | `scout-triage:<reviewer>` | `apply_verdict` 默认 |
| review findings | `review-coord` | `file_findings` 默认 |
| 人类手工 | git email/name | 不设 BEADS_ACTOR |

**禁止**：把 `fanout-*` / `p2-*` 写进 `assignee` 除非真在 claim lease；批处理用 label `worker:fanout`。

### 5.2 标题

- 结果导向；中文默认 OK；标点用半角 `:`。  
- 批处理前缀仅限：`coverage-gap:` / `docs:` / `review pr#N:`。  
- 不把 agent 名塞进标题（身份走 actor + `origin:*` label）。

### 5.3 Labels（必填）

`module:<allowlist|package>` + `type:eng|research|docs` + 可选  
`origin:scout|review|agent|maintenance` + `group:<epic-group>` + `family:<名>`(研究)。

## 6. 票图（已建）

Epic（parent）：**`qs-1yp`** `[epic] HF×AI 架构差距计划(2026-07)`  
Spec 指针：本文件。  
Children：

| ID | Group | 标题 | P | 状态 |
|---|---|---|---|---|
| `qs-1yp.1` | live-honesty | honesty_report 默认接入 promote | 1 | closed(2026-10 核) |
| `qs-1yp.2` | live-honesty | DecayMonitor 日巡→notify | 1 | closed(2026-10 核) |
| `qs-1yp.3` | live-honesty | LiveEngine 心跳环 + Trade DB | 1 | closed(2026-10 核) |
| `qs-1yp.4` | ai-evolution | Jungle autoloop cron | 1 | closed(2026-10 核) |
| `qs-1yp.5` | ai-evolution | 定时 triage agent + 稳定 actor | 1 | closed(2026-10 核) |
| `qs-1yp.6` | ai-evolution | 研究状态机 checkpoint/HITL | 1 | **落地**(ADR-0007;关票随 PR) |
| `qs-1yp.7` | ai-evolution | Alpha League vault 共享 | 2 | closed(2026-10 核) |
| `qs-1yp.8` | risk-ops | predicted↔realized 风险校准巡逻 | 1 | closed(2026-10 核) |
| `qs-1yp.9` | risk-ops | 容量感知 CIO 资本分配 | 1 | closed(2026-10 核) |
| `qs-1yp.10` | data-plane | Phase-3 首个日内 alpha | 1 | open(2026-10 核) |
| `qs-1yp.11` | data-plane | Tick/LOB 可选 DataSource 缝 | 2 | closed(2026-10 核) |
| `qs-1yp.12` | data-plane | 借券/HTB 数据轴 | 2 | closed(2026-10 核) |
| `qs-1yp.13` | ticket-hygiene | G0 agent actor + origin 对齐 | 1 | **closed**（本 PR） |

Related（`bd dep relate`，不阻塞 ready）：`qs-av1` `qs-lop` `qs-2al` `qs-2xm` `qs-l5z` `qs-tnc` `qs-g6c` `qs-1xb` `qs-9i7` `qs-w3l` `qs-2f6` `qs-lcp`。

## 7. 验收（整 epic）

1. 本文件进 docs nav（`citadel-framework-todo.md` 已随 docs-audit 退役，开放项在 beads）。  
2. Epic + children 在 bd；`bd dolt push` + `tickets.jsonl` 镜像刷新。  
3. Python 建票路径注入 `--actor`；triage 带 `origin:scout`；测试绿。  
4. 卫生：开放孤儿补 label；`qs-9i7` 子票标题半角化；`qs-r8d`/`qs-vfx` defer 出 ready。  
5. **不**要求本 PR 实现 G1–G5 功能代码——只建可执行票 + 规范。


## 9. Wave-2 补票(2026-07-19 第二轮深挖)

第二轮对照 `execution`/`scheduler`/`papertrack`/`promote`/`qlib_lab`/`freqtrade-full-comparison` 落地零件未接线处。子票挂 `qs-1yp`。

| ID | Group | 标题 | P |
|---|---|---|---|
| `qs-1yp.14` | live-honesty | daily Prefect 切 LiveEngine 权重对账 | 1 |
| `qs-1yp.15` | live-honesty | Wallets 接入 run_track/LiveEngine | 1 |
| `qs-1yp.16` | live-honesty | ProtectionManager 接入生产调度 | 1 |
| `qs-1yp.17` | live-honesty | CCXTBroker 精度/最小名义 | 1 |
| `qs-1yp.18` | live-honesty | promote 支持 book_e2e | 1 |
| `qs-1yp.19` | research-seams | CostModel Protocol 缝 | 2 |
| `qs-1yp.20` | live-honesty | AC 轨迹接 LiveEngine 分批 | 2 |
| `qs-1yp.21` | ai-evolution | Web 投影 triage/jungle/promote (`/reports/research-os` landed local) | 2 |
| `qs-1yp.22` | ai-evolution | qlib_lab P3 无人值守环 | 1 |
| `qs-1yp.23` | live-honesty | promote/experiment 判决接 notify | 2 |

**卫生**:`qs-9zt` 软阻塞已失效(PR #187 未合关闭、`qs-n02` 已关)→ 重开为 P1,范围裁剪为 IC/IH + book_e2e + 双闸 promote。

## 8. 实施顺序（给后续 agent）

```
G0 (本 PR) → G1.3/G1.4 → G1.1(qs-av1) → G2.3/G2.2 → G2.4
→ G3.5/G3.6 → G5.4 → G4.1(qs-2al) → 其余 P2
```

并行域：`qs-9i7` 解耦与 G2 状态机文件域不相交时可并行。
