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

## 和 docsgov / 网站的关系

- **文档链接**:`quant.docsgov refs` 硬闸反引号引用  
- **changelog**:`quant.docsgov.changelog` 硬闸同 PR 更新  
- **网站**:文档站 = mkdocs;`更新日志` tab = FastAPI 读 `docs/changelog.md`  
  —— 所以「changelog 进 PR」=「网站近期更新有条目」。文档站 Cloudflare 发布仍按
  CLAUDE.md 手动碰 `.cf-deploy-trigger`(仅用户明确要求时)。

## 相关

- 设计: `docs/superpowers/specs/2026-07-16-cloud-review-loop-design.md`
- Skill: `.claude/skills/consume-review/SKILL.md`
- 接票流水线: [Agent 自动接票开发](agent-ticket-workflow.md)(Step 8 已指向本命令)
- Bugbot 规则: `.cursor/BUGBOT.md`
- 模块: `quant.review` / CLI: `quant review-sync`
