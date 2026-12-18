# Claude Protocol hooks (the minimal set for this repo)

Config entry: `.claude/settings.json`. The full design is in
`docs/superpowers/specs/2026-07-18-decay-monitor-tracking-supervisor-design.md` §4.

| Hook | Purpose |
|---|---|
| `block-main-checkout-write.sh` | With `QUANT_AGENT_ROLE=orchestrator\|supervisor`, forbids Edit/Write on the primary checkout |

Environment variables:

| Variable | Default | Meaning |
|---|---|---|
| `QUANT_AGENT_TOPOLOGY` | `supervisor` | Recognizes only supervisor–worker |
| `QUANT_AGENT_PEER_SWARM` | `off` | peer / agent-teams off by default |
| `QUANT_AGENT_WIP_MAX` | `5` | Soft cap on concurrent in_progress |
| `QUANT_AGENT_ROLE` | _(unset)_ | `supervisor` / `orchestrator` / `worker` |
| `QUANT_AGENT_REQUIRE_WORKTREE` | _(unset)_ | `1` = always forbid writes on the primary checkout |
| `QUANT_AGENT_ALLOW_MAIN_WRITE` | _(unset)_ | `1` = escape hatch (docs chores) |

Worker agent: `.claude/agents/worker.md` (`isolation: worktree`).
