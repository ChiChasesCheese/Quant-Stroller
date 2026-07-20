# Cloud Review Loop —— 让任意 Agent 读到 Cloud Reviewer

> 一句话:**Cursor Bugbot / Cloud Reviewer 写在 GitHub PR 上的发现,必须能被本地
> Claude Code、Cursor Cloud Agent、fornax session 同一套命令读回来并改完。**
> 模块是 `quant.review`;skill 是 `/consume-review`。

## 为什么需要

业界合并率最高的 agent 系统都把 PR 当持续对话面(见
`research/meta/2026-07-11-agent-auto-resolver-survey.md`)。本仓 resolve-ticket
Step 8 曾写 `subscribe_pr_activity`,但只有出站评论(CI advisory),没有入站。
Cloud Reviewer 配好了,coding agent 却读不到 —— 本模块补上这条环。

## Cursor / GitHub 侧最佳实践(2026)

| 做法 | 说明 |
|---|---|
| GitHub App + Bugbot | Dashboard → Integrations 连仓库;PR 自动审或评论 `cursor review` / `bugbot run` |
| 项目规则 | 根目录 `.cursor/BUGBOT.md`(本仓已提交)—— 中立第三方、低耦合高内聚、docs/changelog/网站同步 |
| Check 名 | GitHub 上为 `Cursor Bugbot`(`success` / `neutral` / `failure`) |
| Autofix | 可另起 Cloud Agent;本仓**不依赖它**——任何 agent 都可用 `quant review-sync` |
| 本地预审 | Cursor 3.7+ `/review-bugbot`(与 SCM 去重);CLI 尚未 GA |

## 本仓闭环

```
Bugbot/人类/CI ──写──▶ GitHub PR
                         │
                         ▼
              uv run quant review-sync --pr N --json
                         │
                         ▼
              .review_inbox/pr-N.jsonl  +  ActionPlan
                         │
          ┌──────────────┼──────────────┐
          ▼              ▼              ▼
   Cursor Cloud    Claude Code      fornax session
   (修代码)         (修代码)         (重活/数据)
          │              │              │
          └──────────────┴──────────────┘
                         │
                         ▼
              可选 file_findings → beads(跨机认领)
                         │
                         ▼
              重 sync 直到 open_count=0 → CI 绿 → merge
```

## 命令

```bash
# 拉取 PR 上的 Bugbot / 人类 / CI 失败 → inbox + 计划
uv run quant review-sync --pr 42 --json

# 只读 inbox / 重算计划
uv run quant review-inbox --pr 42 --json
uv run python -m quant.review plan --pr 42 --json

# 本地结构闸(新模块:设计文档/测试/文档页/changelog/耦合)
uv run quant review-rubric \
  --changed-file src/quant/newmod/__init__.py \
  --changed-file docs/changelog.md \
  --json
```

## 新模块硬标准(rubric = Bugbot 同款)

新增 `src/quant/<pkg>/` 时必须同时具备:

1. `docs/superpowers/specs/*<pkg>*` 设计文档  
2. `tests/test_<pkg>*.py`  
3. `docs/` 下有页面提到该包,并进 `mkdocs.yml` nav  
4. 同 PR 更新 `docs/changelog.md`(Web 控制台「更新日志」原样读此文件)  
5. 低耦合:包顶层不 import 其他 `quant.*`(注入 seam / stdlib-only)

机器入口:`quant.review.rubric.check_rubric` / `quant review-rubric`。

## 合并纪律:Bugbot 永不挡合并

Bugbot 是 **usage-based** 旁路(额度/spend limit 会停)。机制必须在它缺席时仍鲁棒:

```bash
uv run quant review-merge-gate --pr N --json   # 只看本仓 GitHub Actions
# merge_allowed=true → 其他 agent 照常 squash-merge
```

| 输入 | 是否挡合并 |
|---|---|
| `lint · type · test` / docs CI 红 | 是 |
| `Cursor Bugbot` NEUTRAL / failure / 缺席 | **否** |
| Bugbot「usage limit reached」评论 | **否**(入站即丢) |
| 真实 Bugbot/人类 inline finding | 不挡合并;best-effort 清 inbox |

**禁止**把 `Cursor Bugbot` 配成 branch protection required check。

## Prop-shop 过滤(对冲基金级噪声控制)

`parse_pr_activity` 入站即丢弃:

| 过滤 | 理由 |
|---|---|
| outdated inline(`line`+`position` 皆 null) | 旧 commit 上的 Bugbot 线注不该再挡合并 |
| Bugbot infra(usage/spend limit、couldn't run、on-demand) | 计费/可用性,不是代码缺陷 |
| CI advisory 标记(`docs-sync-reminder` 等) | 本仓自己帖的提醒,不是第三方评审 |
| fluff-only(`LGTM` / `+1` / emoji) | 无行动项,烧 agent 上下文 |
| body > 4k 截断 | 保持可执行计划有限;ActionPlan 默认最多 25 条,溢出记 `overflow_count` |

## 和 docsgov / 网站的关系

- **文档链接**:`quant.docsgov refs` 硬闸反引号引用  
- **changelog**:`quant.docsgov.changelog` 硬闸同 PR 更新  
- **Web 控制台**:「更新日志」tab = FastAPI 原样读 `docs/changelog.md`(随代码部署)  
- **文档站**:mkdocs + Cloudflare;本页与 changelog 进 main 后,需碰 `.cf-deploy-trigger`
  才会刷新线上文档站(用户明确要求发布时)。

## 相关

- 设计: `docs/superpowers/specs/2026-07-16-cloud-review-loop-design.md`
- Skill: `.claude/skills/consume-review/SKILL.md`
- 接票流水线: [Agent 自动接票开发](agent-ticket-workflow.md)(Step 8 已指向本命令)
- Bugbot 规则: `.cursor/BUGBOT.md`
- 模块: `quant.review` / CLI: `quant review-sync`

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [接票工作流](agent-ticket-workflow.md) · [给 AI Agent](../for-agents.md) |
| 下游 | [在飞工作](../work-in-flight.md) |
| 同域 | [跑一个实验](run-an-experiment.md) |
| 工程 | [0 · 入职](../engineer/index.md)

## 深入阅读 / 学习 / 拓展

- **站内:** `/consume-review` skill · [能力速查 · review](../reference/capabilities.md)
- **源码:** [`quant.review`](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/review)
