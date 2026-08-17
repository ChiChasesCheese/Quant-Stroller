> **Status: superseded 2026-08-16 (qs-6yyk.3)** — `quant.experiment.research_loop` 与 CLI `research-loop` 组已删除(零消费者:默认 checkpoint 从未存在、routine/skills/CI 零引用);本文保留为决策记录。

# 研究状态机:包现有 CLI 的 checkpoint / HITL / 回放(非 LangGraph 重写)

2026-07-20。对标 2026 生产默认的 LangGraph 式状态机(显式边、checkpoint、HITL、可回放),
但**禁止**引入第二套研究判决 API,也**禁止**用 LangGraph/CrewAI 替换
`run_experiment` / ledger / `promote`(见 HF×AI 差距计划 G2.4 / 票 `qs-1yp.6`)。

## 决策

在 `quant.experiment.research_loop` 落地一条**薄编排状态机**:

1. **固定漏斗相位**:`harvest → triage → propose → gate → promote → patrol`
   (`PHASES` 元组是唯一顺序 SoT)。
2. **durable checkpoint**:JSON 文件(`CheckpointStore`)记录 `phase` / `status` /
   append-only `history`,崩溃可续、可 `replay()`。
3. **HITL 节点**:`triage` / `propose` / `promote` / `patrol` 成功后停在
   `awaiting_hitl`,必须 `approve(note=…)` 才前进;`tick()` 在 HITL 上硬拒绝。
4. **包现有 CLI,不重写判决**:
   - `harvest` → `quant scout-harvest`
   - `triage` → `quant triage-queue`(apply 仍由 agent/人走 `triage-apply`)
   - `gate` → `quant experiment`(内部仍是 `run_experiment` → ledger)
   - `propose` / `promote` / `patrol` 暂无专用 CLI → 空 argv,tick 直接进入 HITL,
     由外部跑 jungle / `promote` / `DecayMonitor` 后 `approve` 留痕。
5. **CLI 入口**:`quant research-loop {status,tick,approve,replay}`。

**铁律**:本模块只看 CLI exit code / 编排状态;PASS/REJECT **永不**在状态机内产生。

## 为什么不是……

- **引入 LangGraph / CrewAI 图运行时**:本仓差异化是研究闸门,不是通用 agent 框架;
  多一个编排依赖却零判决增益,且易诱使「第二套 verdict」。
- **在状态机里写 PASS/REJECT / Sharpe 阈值**:那是第二判决 API,直接违反
  CLAUDE.md 双闸纪律。
- **把 jungle autoloop / triage agent 塞进本票**:那是 `qs-1yp.4` / `qs-1yp.5`;
  本票只提供可持久化的编排缝,供它们挂载。

## Consequences

- 新模块 `src/quant/experiment/research_loop.py` + CLI group `research-loop`。
- 默认 checkpoint:`research/ops/research_loop.json`(ops 区,可直推 main 的机器状态)。
- 测试:`tests/experiment/test_research_loop.py` + `tests/cli/test_research_loop_cli.py`
  (注入 `PhaseRunner`,零网络)。
- 后续 `qs-1yp.4`/`qs-1yp.5` 可把 propose/triage 的空相位换成真实 CLI,而不改漏斗顺序。
