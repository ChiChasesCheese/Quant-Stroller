# Agent 自动接票开发(beads 工作流)

> 一句话:**把下面的提示词发给 Claude Code(或设成 routine),agent 就会自己从 beads 挑票、
> 认领、TDD 开发、过 CI、合并、关票**。全部纪律已固化在 CLAUDE.md「Workflows」节(beads /
> 探针先于主张 / Multi-agent / Changelog),本页只是操作入口 + 提示词模板。

## 编排拓扑(默认写死)

| 规则 | 说明 |
|---|---|
| **supervisor–worker** | 默认;supervisor 认领/派工/验收,worker 只干活 |
| **peer swarm OFF** | 禁止默认开 agent-teams / 工人互聊协商;`QUANT_AGENT_PEER_SWARM=off` |
| 一票一 worktree 一 PR | Claude Code:`isolation: worktree` / `claude --worktree`;工人见 `.claude/agents/worker.md` |
| WIP ≤ 3–5 | 并发 `in_progress` 软上限(`QUANT_AGENT_WIP_MAX=5`);超限只排不 spawn |
| orchestrator 禁写 main | `.claude/hooks/block-main-checkout-write.sh`(`QUANT_AGENT_ROLE=supervisor`) |
| 弱模型路由 | eng/docs → Auto/Composer;研究闸 / overlay / 新 family → frontier(`AGENTS.md`) |

阶段流(有阶段就用,不要扁平群聊):
`scout → triage → ticket → implement → review → ledger 回写`。

配置入口:`.claude/settings.json`;设计:
`docs/superpowers/specs/2026-07-18-decay-monitor-tracking-supervisor-design.md`。

## 单票生命周期(agent 执行的标准回路)

```bash
git fetch && gh pr list                    # ① 在飞检查(防撞车)
bd ready --json                            # ② 挑票:无阻塞、无人认领,P0 在前
bd show qs-xxx                             # ③ 读 AC + description(叙事见 research-log / ideas)
bd update qs-xxx --claim                   # ④ 认领(带 lease,session 死亡自动过期)
# ⑤ 隔离 worktree(claude --worktree / worker agent isolation: worktree)→ TDD 垂直切片
uv run pytest <scoped> && uv run mypy src && uv run ruff check .   # ⑥ 全绿(docs 票另加 mkdocs strict;改 src/quant 另加 changelog.d/ 碎片)
# ⑦ PR → python -m quant.review sync --pr N(读 Bugbot/人类/CI)→ 修到 open_count=0 → CI 全绿 → squash merge(docs-only → rebase merge;只合自己的 PR)
bd close qs-xxx --reason "一行结果"        # ⑧ 关票(研究票:数字进 ledger,这里只写摘要)
bd dolt push                               # ⑨ 同步(文档站看板构建时直读 bd;tickets.jsonl 回落镜像只在发布前用 scripts/refresh_ticket_mirror.sh 刷)
```

`bug` 票:立票前先在 `tests/probes/test_<票号>.py` 写出变红的探针(ADR-0012,闸
`uv run python -m quant.probes`;写法见 `tests/probes/README.md`)。

## 提示词模板(直接复制)

**A. 手动单票**(最常用;开一个 Claude Code 会话或 background job):

> 从 bd 接一张票开发:`bd ready --json` 挑最高优先级(或直接做 qs-xxx),按 CLAUDE.md
> 「Workflows」纪律走完整生命周期——claim → 隔离 worktree → TDD → 全量验证 →
> PR → CI 绿后 squash 合并 → close + dolt push。研究票(type:research)判决必须
> 经 run_experiment 过闸、数字落 ledger。

**B. 并行 fan-out**(supervisor 派工;前提=文件域不相交;WIP≤5):

> 你是 supervisor:`bd ready --json` 列出可拿的票,按 module label 分组挑 N≤5 张
> **文件域不相交**的(先声明每张文件域,重叠即剔除)。对每张 spawn 一个
> `worker` agent(`isolation: worktree`),**不要**开 peer swarm / agent-teams。
> 你自己设 `QUANT_AGENT_ROLE=supervisor`,不要在主 checkout 写代码。工人各自走 A;
> 你只做验证闸与合并协调。

**C. 常驻循环**(无人值守;本地 Mac 跑,bd 在 PATH):

> /loop 4h 从 bd 接一张 ready 票开发,按 A 模板走完;若 ready 为空或全被
> claim/blocked,报告一行后本轮结束。

研究票(pod)的常驻无人值守编排现由 **alpha fleet** 承担:PM 章程 `research/fleet/CHARTER.md`、
pod 简报 `research/fleet/POD_BRIEF.md`、tick 入口 `scripts/fleet_tick.sh`(带 admission 闸与串行合并列车)。

也可仿照既有 12h research routine 建 cloud routine——云端 bd 可达性已判为**可达**
(票 `qs-24t`,2026-07-17 关:install.sh 装 bd + `bd dolt pull/push` 成功);若某次 session
推拉失败(如 403),回落为只读 `research/backlog/tickets.jsonl` 镜像、写操作留给本地 session 代理。

## Agent 挑票规则(嵌进提示词或让 agent 自省)

| 规则 | 说明 |
|---|---|
| P0 > P1 > P2 | `bd ready` 已按优先级排;同级挑 AC 最清晰的 |
| type 决定验收轨 | `type:eng` = 测试/CI 绿即完成;`type:research` = 必须 run_experiment 过闸 + ledger 落判决(REJECT 也是合法完成) |
| 数据依赖先自检 | 票面写 fornax 的,先确认 `ssh chi-chenheng` 可达;写 EODHD 的,确认 `.env` key |
| claimed/blocked 不碰 | assignee 非空或有未闭依赖的票跳过;**claim 停滞 >2 周可接管**(lease 语义,接管前 `bd show` 看审计轨迹) |
| 干活中发现新问题 | `bd create --deps discovered-from:<当前票>`,不要塞进当前 PR;`bug` 票先写红探针(ADR-0012) |
| 一票一 PR | 票拆得够小("one task = one context window = one PR");大票先拆子票再动手 |
| 建票身份 | 云 session 先 `export BEADS_ACTOR=cursor-cloud`(或角色名);scout/triage/review 代码路径已注入默认 actor。标题不用写 agent 名——见 [issue-tracker § Agent identity](../agents/issue-tracker.md) |

## 监工三入口

1. **本地实时看板**:仓库目录 `npx beads-ui start` → `http://127.0.0.1:3000`(Board 视图:Blocked/Ready/In Progress/Closed)
2. **文档站看板**:「研究实况 → 票据看板(bd 实时)」(构建时直读 bd,`mkdocs_hooks/live_research.py`;无 bd 的云端构建才回落 `tickets.jsonl` 镜像,新鲜度=镜像提交日)
3. **命令行**:`bd list`(全量)/ `bd ready`(可拿)/ `bd show <id>`(单票审计轨迹)

## 环境边界(现状,2026-07-13;fornax 行 2026-10-13 复核)

| 环境 | bd 可用性 | 用法 |
|---|---|---|
| 本地 Mac | (brew,库在主仓根 `.beads/`,全 worktree 共享) | 全功能:挑/认领/关/同步 |
| fornax | 已装用户空间 `~/workspace/zc/bin/bd`(票 `qs-g2y`;非交互 SSH 需显式加 PATH,见 [fornax 环境](../reference/fornax-environments.md)) | 可直接 claim/close;PATH 不通时由本地 session 代办 |
| 云 session | 可达(票 `qs-24t` 已证明);cron 需把 bd 放进 `PATH` 或跑 `install.sh` | 全功能优先;若历史 accept 曾落 `.md` fallback,用 `quant triage-reconcile` 回灌 bd |

## 三库边界(改哪里,别搞混)

**bd** = 开放状态/认领/依赖(唯一);**ledger** = 判决数字(run_experiment 落账);
**research-log / ideas** = 长叙事(机制讨论、战役结论)。
`research/backlog/*.md` **已退役并 gitignore**——勿再写 `- [ ]`。
单向指针:ticket `family:` label → ledger family。
术语规范:`CONTEXT.md`「工作流」(ticket/claim/ready)。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [给 AI Agent](../for-agents.md) · [0 · 研究总览](../quant/index.md) |
| 下游 | [Cloud Review](cloud-review-loop.md) · [在飞工作](../work-in-flight.md) |
| 同域 | [跑一个实验](run-an-experiment.md) · [ADR-0005](../adr/0005-scout-idea-funnel-event-log-agent-triage.md) |
| 实况 | 站点票据看板(构建时 bd)

## 深入阅读 / 学习 / 拓展

- **站内:** [Scout 洞见管线](../concepts/video-scout-pipeline.md)
- **源码:** `bd` CLI · [`quant.scout.triage`](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/scout)
