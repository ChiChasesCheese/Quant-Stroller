# DecayMonitor · TrackingSink · Supervisor 编排 —— 架构定稿

- 日期:2026-07-18
- 状态:**IMPLEMENTED**(qs-1yp.2):`DecayMonitor`/`TrackingSink`/`DefaultDecayMonitor` +
  daily patrol 常开 `promoted-decay` + `alert_decay_sink`(超阈 → notify) +
  研究台中栏 `qs-pc6`/`qs-uxg` = `#328` `/reports/desk`
- 决策人:用户确认（三栏研究台 / alpha decay monitoring / MLflow·W&B sidecar /
  supervisor–worker 默认 / Claude Protocol 可配置）
- 约束:ADR-0004（ledger 事件日志 SoT）· ADR-0001–0005 · `CONTEXT.md` 术语 ·
  不另起平行 API

## 0. 一句话

把已散落的 **alpha decay / live-vs-paper** 证据收成一个深模块
`DecayMonitor.evaluate → DecayReport`；MLflow/W&B 只做 **TrackingSink sidecar**；
agent 编排写死 **supervisor–worker + 一票一 worktree**，peer swarm 默认禁用。

## 1. 候选裁决（grilling 摘要）

| # | 候选 | 裁决 | 理由 |
|---|---|---|---|
| 1 | **DecayMonitor** | **先做** | 已有 `sharpe_decay` / `reconcile` / `incubation` / `papertrack`，缺长期监控接口；对生产诚实杠杆最高 |
| 2 | 三栏研究台 | 随后 | Desk 吃 `DecayReport` + ledger + `routine_alerts`；先有投影再铺 UI |
| 3 | TrackingSink (MLflow/W&B) | 可做、浅 | 不换 SoT；`NullSink` 默认；optional extra |
| 4 | Claude Protocol / supervisor | **本次配置** | hooks + settings 硬化纪律，不引入运行时编排框架 |
| 5 | ReportCard | 随 #2 | ledger→摘要卡；ideas 页自动摘要版 |

**术语纠正**:业界说法是 **alpha decay / live-vs-backtest monitoring**，不是小库
「2/3 投票衰减」。本仓已有半片实现——缺的是 **monitor 缝**，不是新算法。

---

## 2. DecayMonitor（深模块）

### 2.1 问题（浅 → 深）

**现在（浅）**:衰减逻辑碎在四处，无统一出口。

| 碎片 | 文件 | 回答的问题 |
|---|---|---|
| 信号半衰期 / IC 曲线 | `quant.alpha.decay` | 持仓该多长（sizing） |
| OOS 半窗 Sharpe | `capacity.sharpe_decay` / `decay_gate` | promote 时点是否在烂 |
| live vs paper | `experiment.reconcile` | 执行后边是否还在 |
| 日历孵化 | `incubation_gate` | 决策后是否活过 min_days |
| 重放 | `papertrack.run_track` | 产生 live/expected 流 |

**深模块目标**:一个窄接口吃「book + 收益流」，吐出可投影的 `DecayReport`；
promote / daily patrol / web 健康条 / notify **共享同一判决**。

### 2.2 边界（不做什么）

- **不**重写 `alpha.decay`（那是信号物理，给 GP trader；本模块是 **book 健康**）。
- **不**把 capacity(F4) 变成杀闸（propshop：capacity 只报上界）。
- **不**把 MLflow/W&B 当 verdict SoT。
- **不**在 monitor 里拉 `DataSource` / 跑回测——调用方喂 Series。

### 2.3 接口（定稿）

```python
# 拟落点: src/quant/experiment/decay_monitor.py
from dataclasses import dataclass
from typing import Literal, Protocol
import pandas as pd
from quant.experiment.reconcile import ReconcileResult

Verdict = Literal["ok", "warn", "fail"]

@dataclass(frozen=True)
class DecayReport:
    book_id: str
    verdict: Verdict
    # 点估计(可复用 capacity.sharpe_decay 字段)
    first_half_sharpe: float
    second_half_sharpe: float
    decay_ratio: float
    # 决策后孵化(可选)
    incubation_days: int | None
    incubation_sharpe: float | None
    # live vs paper(可选;有 papertrack 时填)
    reconcile: ReconcileResult | None
    # 人类可读:谁亏 / 卡在哪 / 下一步
    who_loses: str          # e.g. "second-half Sharpe < 0.5× first"
    blocked_by: tuple[str, ...]  # e.g. ("oos_decay",) / ("incubation_days",)
    next_action: str        # e.g. "archive REJECT" / "keep incubating" / "OK — continue track"
    detail: dict            # 原始数字,供 UI / TrackingSink

class DecayMonitor(Protocol):
    def evaluate(
        self,
        *,
        book_id: str,
        paper_returns: pd.Series,
        live_returns: pd.Series | None = None,
        decision_ts: pd.Timestamp | None = None,
        periods_per_year: int = 252,
        min_ratio: float = 0.5,
        incubation_min_days: int = 90,
        incubation_min_sharpe: float = 0.0,
    ) -> DecayReport: ...
```

**默认实现** `DefaultDecayMonitor`:纯组合现有函数——
`sharpe_decay` +（若有 live）`reconcile` +（若有 `decision_ts`）对 live/paper
自决策日起切片跑 `incubation_gate`。**零新数学**。

**Adapters（缝的两端）**:

| Adapter | 角色 |
|---|---|
| `FileDecaySink` | append `research/ops/decay_alerts.jsonl`（与 `routine_alerts` 同形） |
| `NotifyDecaySink` | 复用 `NotificationManager` |
| `alert_decay_sink` | 日巡:JSONL 全量 + `FilteringDecaySink(warn/fail)` → console/webhook |
| Web projection | 研究台「24h 健康」条 + book 页读 `DecayReport` |
| `NullSink` | 默认 |

**接入点（不平行新 CLI）**:

1. `papertrack.run_track` 结束后可选 `monitor.evaluate(...)`。
2. `scheduler.flows.daily` patrol **常开** `promoted-decay`(空输入 → ZERO 心跳;有
   `decay_inputs` → 超阈走 notify)。
3. desk 中栏渲染 `DecayReport` + 24h 健康条(`#328`)。

### 2.4 深度检验

| 检验 | 结果 |
|---|---|
| locality | 衰减阈值/文案只在 `decay_monitor.py` |
| leverage | promote / patrol / UI / notify 共一面 |
| 两 adapter | FileSink + Web → 缝值得存在 |
| 删除测试 | 删 MLflow sink 零痛；删 DecayMonitor = 失去生产诚实出口 |

---

## 3. TrackingSink（附属可视化，不升复杂度）

### 3.1 决策

遵守 **ADR-0004**:ledger parquet = 写模型 SoT；scoreboard / MLflow / W&B = 派生投影。
**禁止**把 verdict 权威迁到 tracker。

### 3.2 接口（定稿）

```python
# 拟落点: src/quant/experiment/tracking.py
from typing import Any, Mapping, Protocol
from pathlib import Path

class TrackingSink(Protocol):
    def record_run(
        self,
        row: Mapping[str, Any],
        *,
        artifacts: Mapping[str, Path] | None = None,
    ) -> None: ...

class NullTrackingSink:
    def record_run(self, row, *, artifacts=None) -> None: ...

# 可选 extra,懒导入:
# class MlflowTrackingSink: ...
# class WandbTrackingSink: ...
```

**接线**:仅在 `ledger.record` **成功之后** 调用一次。失败吞掉并 log（sidecar 不得
阻断研究闸）。默认 `NullTrackingSink`；`Settings.tracking_backend ∈ {null,mlflow,wandb}`。

**依赖**:`mlflow` / `wandb` 放 optional extra（可复用 `qlib_lab` 隔离经验——**主 env
不强制装**）。实现体各 ≤ ~40 行薄适配。

**复杂度上限**:一个 Protocol + Null + 至多两个 adapter；**不加**新实验 API、
**不改** `run_experiment` 签名（kwargs / settings 注入 sink 即可）。

---

## 4. Supervisor 编排与 Claude Protocol 配置

### 4.1 默认拓扑（写死）

```
Supervisor (claim / spawn / verify / merge gate)
  ├─ Worker WT₁  (qs-aaa, isolation: worktree) → PR₁
  ├─ Worker WT₂  (qs-bbb, isolation: worktree) → PR₂
  └─ ✗ 禁止写 main checkout
Peer swarm / agent-teams 自由互聊  →  默认 OFF
```

**理由**（与 `research/meta/2026-07-11-agent-auto-resolver-survey.md` 一致）:

- orchestrator–worker 增益主要来自**独立上下文窗口**，不是 agent 数量；
- peer / debate token ~15× chat，只值高杠杆研究批判；
- 本仓纪律已是「一票一 worktree 一 PR」——与 Claude Code 官方 worktree /
  `isolation: worktree` **同构**，不必另引 CrewAI。

### 4.2 开源支撑（选用什么）

| 机制 | 用途 | 本仓取舍 |
|---|---|---|
| **Claude Code `--worktree` / `isolation: worktree`** | 文件隔离 | **采用**（settings + worker agent） |
| **Claude Code hooks** (`PreToolUse`, `WorktreeCreate`) | 硬拦 main / 定制 worktree | **采用** |
| **beads claim + lease** | 任务租约、防卡死 | **已有** |
| LangGraph `create_supervisor` | 通用图编排 | **不引入**（无 Python 运行时依赖必要） |
| OpenHands / SWE-agent | 沙箱 resolver | 参考方法论；不替代 beads |
| Claude **Agent Teams**（实验互聊） | peer 协调 | **默认禁用**；仅研究批判可人手开 |

### 4.3 配置落点（本次落地）

| 文件 | 作用 |
|---|---|
| `.claude/settings.json` | `worktree.baseRef=fresh`；WIP 提示；hooks 挂载 |
| `.claude/agents/worker.md` | `isolation: worktree` 的默认工人 |
| `.claude/hooks/block-main-checkout-write.sh` | PreToolUse:主 checkout 禁 Edit/Write |
| `.worktreeinclude` | 复制 `.env` 进新 worktree |
| `.gitignore` | 忽略 `.claude/worktrees/` |
| `docs/guides/agent-ticket-workflow.md` | supervisor 默认 / peer OFF / WIP≤5 |
| `CLAUDE.md` Multi-agent 段 | 一行硬纪律 |

**WIP 上限**:并发 in_progress ≤ **5**（推荐 3）；超限 supervisor 只排不 spawn。
**弱模型路由**:继续 `AGENTS.md` 表——eng/docs → Auto/Composer；研究闸 / overlay /
新 family → frontier。

### 4.4 agent-flow（已接近，显式阶段名）

```
scout → triage → ticket → implement → review → ledger 回写
```

与 `resolve-ticket` skill / ADR-0005 scout funnel 对齐；有阶段就走
`agent-flow`，不要扁平 peer 群聊。

---

## 5. 研究台与 ReportCard（已落地 · `#328`）

中栏 evidence 已接 API + SPA(`/reports/desk`):

| 投影 | 入口 |
|---|---|
| 24h 健康条 | `GET /api/reports/desk/health` ← `DeskProjection.health` |
| DecayReport | `GET /api/reports/desk/decay?book_id=` ← `DeskProjection.decay`(不重跑 monitor) |
| ReportCard | `GET /api/reports/desk/report-card?family=` ← `DeskProjection.report_card` |

只读投影 adapter(`quant.experiment.desk_projection`,票 `qs-9hj`):path / JSONL /
ledger 细节收在 `FileDeskProjection`;web/desk 路由只依赖 `DeskProjection`
Protocol,不直接碰 `DEFAULT_DECAY_ALERT_PATH`。

`ReportCard` 字段与 `DecayReport` 对齐:
`mechanism` · `who_loses` · `n_trials` · `blocked_by` · `next_action`。
左栏 `bd ready` / 右栏 action 仍是产品面预告,未做。

---

## 6. 实现顺序（建议票）

1. **eng** `DecayMonitor` + 单测（组合现有函数）+ daily patrol 可选任务 + FileSink。
2. **eng** TrackingSink Protocol + Null +（可选）MlflowSink 薄适配；settings 开关。
3. **eng/docs** 研究台中栏接 `DecayReport` + 24h 健康条（吃 `routine_alerts.jsonl`）。
4. ReportCard 投影（随 desk）。

本设计 PR **只落配置 + 本文**，不改 `src/`（避免半实现）。

## 7. 验收（实现票用）

```bash
uv run pytest tests/experiment/test_decay_monitor.py -q
uv run pytest tests/experiment/test_tracking_sink.py -q   # 若做 #2
uv run ruff check src/quant/experiment/decay_monitor.py
uv run mypy src
```

Patrol:一次 daily flow 对 seeded papertrack 写出 `decay_alerts.jsonl` 一行且
`verdict∈{ok,warn,fail}`。
