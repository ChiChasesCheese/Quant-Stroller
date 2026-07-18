# Claude Protocol hooks（本仓最小集）

配置入口:`.claude/settings.json`。设计全文见
`docs/superpowers/specs/2026-07-18-decay-monitor-tracking-supervisor-design.md` §4。

| Hook | 作用 |
|---|---|
| `block-main-checkout-write.sh` | `QUANT_AGENT_ROLE=orchestrator\|supervisor` 时禁止在主 checkout 上 Edit/Write |

环境变量:

| 变量 | 默认 | 含义 |
|---|---|---|
| `QUANT_AGENT_TOPOLOGY` | `supervisor` | 只承认 supervisor–worker |
| `QUANT_AGENT_PEER_SWARM` | `off` | peer / agent-teams 默认关 |
| `QUANT_AGENT_WIP_MAX` | `5` | 并发 in_progress 软上限 |
| `QUANT_AGENT_ROLE` | _(unset)_ | `supervisor` / `orchestrator` / `worker` |
| `QUANT_AGENT_REQUIRE_WORKTREE` | _(unset)_ | `1` = 主 checkout 一律禁写 |
| `QUANT_AGENT_ALLOW_MAIN_WRITE` | _(unset)_ | `1` = 逃生门（docs 杂务） |

工人 agent:`.claude/agents/worker.md`（`isolation: worktree`）。
