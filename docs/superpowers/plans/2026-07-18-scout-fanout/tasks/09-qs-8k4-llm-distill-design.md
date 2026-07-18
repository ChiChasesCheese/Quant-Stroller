# qs-8k4 — Scout LLM 蒸馏环调度设计

**Bead**: `qs-8k4`  
**Date**: 2026-07-18  
**原则**(对齐 ADR-0005): Python 给确定性轨道；agent 给判断；CI 永不调用 LLM。

## 目标

把 `origin=auto:*` 且 **tier ≤ 2** 的洞见，定期交给 agent 轮蒸馏，产物走
`post_insight(..., origin=curated)`（经现有 `commit_distill` glue）。不替代
`scout-harvest → triage` 主漏斗；本环只服务 **insights 六档 curated 叙事通道**。

## 角色分工

| 角色 | 职责 | 禁做 |
|------|------|------|
| **cron / routine** | 触发：`quant insights` 或已有日洞见落盘后，跑 `select_distill_queue` | 不调 LLM；不写 curated body |
| **Python rails** (`quant.scout.distill`) | 选队、配额、幂等键、`commit_distill` → `post_insight` | 不 import openai / 不发网络 |
| **agent** | 读候选正文 → 写蒸馏 body / `next_action` / `module` → 调 `commit_distill` | 不绕过 quota；不改 auto item |

推荐 routine 序（与 video-scout-pipeline / ADR-0005 并列，非替代）:

```
scout / daily_digest 落盘
  → select_distill_queue(quota=N)
  → agent 逐条蒸馏（仅计划内候选）
  → commit_distill(...)
  →（可选）web「建票」或 file_ticket
```

## 幂等

- **候选键** `distill_key = sha1(auto_insight_id)[:12]`（或等价：`insight_id(auto)`）。
- curated 写入时 `source = f"distill:{distill_key}"`，与 auto 的 `source`(url) 脱钩，
  避免和原始 auto item 撞 `insight_id`。
- `select_distill_queue` 扫描已有 curated 的 `source` 前缀 `distill:`，已存在则跳过。
- `commit_distill` 底层仍走 `save_insights` write-once；重复提交同 title/source → no-op。

## 配额（防无界 LLM 花费）

| 旋钮 | 默认 | 说明 |
|------|------|------|
| `quota` | `5` | 单次 routine 最多喂给 agent 的候选数 |
| `max_tier` | `2` | 只蒸馏 tier1/2；tier3 `formula_space` 永不入队 |
| `origins` | `auto:*` | 只选自动洞见；已有 curated 不当输入 |

**CI / pytest**: 只测 rails（选队 / 配额 / 幂等 / `commit_distill` 落盘）。测试里
**禁止**构造真实 LLM client、禁止网络。Agent 蒸馏本身是人工/routine 会话行为，
不进 hermetic suite。

## 与 triage 漏斗的边界

| 通道 | 写模型 | 判断者 | 出口 |
|------|--------|--------|------|
| ideas triage (ADR-0005) | `research/ideas/raw|verdicts` | agent rubric | bd accept / reject |
| insights distill (本票) | `research/insights/items` | agent 蒸馏文案 | curated + optional 建票 |

同一篇 arXiv 可同时进 raw idea **和** auto insight；两环幂等键不同，互不覆盖。

## 最小 glue（已实现）

- `quant.scout.distill.select_distill_queue`
- `quant.scout.distill.commit_distill`
- hermetic: `tests/scout/test_scout_distill.py`

LLM 调用、prompt、模型选择 **刻意不进仓库**——留给 routine / 交互式 agent。
