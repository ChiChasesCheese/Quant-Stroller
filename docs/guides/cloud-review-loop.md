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
| Autofix | 可另起 Cloud Agent;本仓**不依赖它**——任何 agent 都可用 `python -m quant.review sync` |
| 本地预审 | Cursor 3.7+ `/review-bugbot`(与 SCM 去重);CLI 尚未 GA |

## 本仓闭环

```
Bugbot/人类/CI ──写──▶ GitHub PR
                         │
                         ▼
              uv run python -m quant.review sync --pr N --json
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
uv run python -m quant.review sync --pr 42 --json

# 只读 inbox / 重算计划
uv run python -m quant.review inbox --pr 42 --json
uv run python -m quant.review plan --pr 42 --json

# 本地结构闸(新模块:设计文档/测试/文档页/changelog/耦合)
uv run python -m quant.review rubric \
  --changed-file src/quant/newmod/__init__.py \
  --changed-file docs/changelog.md \
  --json

# push 后阻塞轮询:预期检查(默认 lint · type · test)N 分钟内没出现就报警退出非 0
# (0=已派发/仍在等待,1=从未派发的真告警,2=conflicting/dirty——先 rebase)
uv run python -m quant.review check-guard --pr 42 --timeout-minutes 10 --json
```

## 新模块硬标准(rubric = Bugbot 同款)

新增 `src/quant/<pkg>/` 时必须同时具备:

1. `docs/superpowers/specs/*<pkg>*` 设计文档  
2. `tests/test_<pkg>*.py`  
3. `docs/` 下有页面提到该包,并进 `mkdocs.yml` nav  
4. 同 PR 新增 `changelog.d/<票号或#PR>.md` 碎片(qs-t2s2 起不再直接编辑 `docs/changelog.md`;
   聚合由 `scripts/changelog_compile.sh` 手动跑;硬闸见 `quant.docsgov.changelog`)。
   注:`quant.review rubric` 的 changelog 项仍按旧口径匹配 `docs/changelog.md`,与硬闸不一致——以
   docsgov 为准  
5. 低耦合:包顶层不 import 其他 `quant.*`(注入 seam / stdlib-only)

机器入口:`quant.review.rubric.check_rubric` / `python -m quant.review rubric`。

## 合并纪律:Bugbot 永不挡合并

Bugbot 是 **usage-based** 旁路(额度/spend limit 会停)。机制必须在它缺席时仍鲁棒:

```bash
uv run python -m quant.review merge-gate --pr N --json   # 只看本仓 GitHub Actions
# merge_allowed=true → 其他 agent 照常 squash-merge
```

| 输入 | 是否挡合并 |
|---|---|
| `lint · type · test` / docs CI 红 | 是 |
| `Cursor Bugbot` NEUTRAL / failure / 缺席 | **否** |
| Bugbot「usage limit reached」评论 | **否**(入站即丢) |
| 真实 Bugbot/人类 inline finding | 不挡合并;best-effort 清 inbox |

**禁止**把 `Cursor Bugbot` 配成 branch protection required check。

## 分支保护(main)—— 需要 repo-admin 手动执行(qs-cdk7 item 3)

> **现状(2026-10-13 复核):已执行。** `GET .../branches/main/protection` 返回必需检查
> `lint · type · test`、`strict=false`、`enforce_admins=false`、禁强推/删除——与下方推荐配置一致。
> 本节以下保留为当时的诊断与 runbook。

实测(2026-07-21):`main` **无分支保护**(`GET .../branches/main/protection` → 404
Branch not protected;rulesets 0)。后果是 `gh pr merge --auto` 被 GitHub 拒绝 ——
auto-merge 只在合并**被一个必需检查阻塞**时才可用,没有必需检查就没有东西可以
"等它变绿再合",于是四条评审链反复踩 `rebase → 等 CI → main 已动 → 白等` 的竞态
(见 `docs/milestones/2026-07-21-v0.4-gate-stack-and-review-wave.md` §8.2/§10.4)。

**推荐配置**(理由随每项列出):

| 字段 | 值 | 理由 |
|---|---|---|
| 必需检查(context) | `lint · type · test` | 唯一真正门控质量的 job(见 `.github/workflows/ci.yml`);**不要**加 `Cursor Bugbot`(usage-based,会失联,见上一节) |
| `strict` | `false` | **不要求分支与 main 保持最新**——严格模式会让 main 每前进一次,所有排队 PR 的「已通过检查」失效,反而**加剧**上面那种 rebase 抖动竞态,而不是解决它 |
| `enforce_admins` | `false` | 保留紧急放行通道——当时本仓用 fornax self-hosted runner(会抖,偶发需要 `gh run rerun`),管理员需要能在 runner 卡死时不被自己的规则锁死。(2026-10-11 起 CI 已迁到 GitHub-hosted `ubuntu-latest`,self-hosted 仅作 `scripts/fornax_gha_runner.sh` 回落;放行通道仍保留) |
| 强制推送 / 删除分支 | 禁止 | 标准仓库卫生,防止历史被重写 |

**开启后**:`gh pr merge --auto` 变得可用(不再报错),消除上面的竞态——squash-merge
排队后自动等 `lint · type · test` 变绿再合并,agent 不再需要手工 rebase→等待→撞车重试。

### ⚠️ 必需检查与 workflow 级 `paths:` 过滤不能共存(2026-07-23 修复)

开启分支保护后暴露的死锁,**首例 #496**:`ci.yml` 当时在 `on.pull_request` 上带 `paths:` 过滤
(只覆盖 `src/**`、`tests/**`、`config/**`、`scripts/**` 等,2026-07-13 为省 runner 占用而加)。
一个只碰 `docs/**` 和 `research/**` 的 PR **根本不会调度** `lint · type · test`,于是它永远停在
"Expected — Waiting for status to be reported":**既不能合并,也没有任何操作能让它变绿**
(`gh run rerun` 无 run 可重跑;`--auto` 也只会一直等)。界面上看起来和"CI 还没跑完"一模一样。

**修法**(已落地,见 `.github/workflows/ci.yml` 头部注释):`pull_request` 上**移除 workflow 级
`paths:`**,改为 job 内第一步 `Detect core-path changes` 算出是否碰了核心路径,后续昂贵步骤全部
`if: steps.scope.outputs.core == 'true'`。于是 check **总会上报**(docs-only PR 上是秒级空转),
省下的是 runner 占用而不是 check 的存在性。`push` 侧保留 `paths:` —— main 上没有必需检查要满足。

**改 `ci.yml` 的路径清单时**,记得同步 job 内那条 `grep -qE` 正则(两处都在同一文件,注释已互相指认)。
**新增必需检查前**先确认它对应的 workflow 在**所有** PR 上都会调度,否则就是又造一个同样的死锁。

**Claude Code 曾尝试直接调用 `gh api PUT .../branches/main/protection` 但被权限分类器拦下
——这一步需要一个有 repo-admin 权限的人来跑。** 不要绕过分类器重试;把下面的命令交给
人类运营者:

```bash
gh api --method PUT repos/ChiChasesCheese/Quant-Stroller/branches/main/protection \
  -H "Accept: application/vnd.github+json" \
  --input - <<'JSON'
{
  "required_status_checks": {
    "strict": false,
    "checks": [
      {"context": "lint · type · test"}
    ]
  },
  "enforce_admins": false,
  "required_pull_request_reviews": null,
  "restrictions": null,
  "allow_force_pushes": false,
  "allow_deletions": false
}
JSON
```

跑完后用 `gh api repos/ChiChasesCheese/Quant-Stroller/branches/main/protection` 确认非
404,并实测一次 `gh pr merge <N> --auto --squash` 在一张真实 PR 上确实排队等待而不是
报 "not required to be up to date / no required checks" 之类的错误。

配套:`python -m quant.review check-guard --pr N`(qs-cdk7 item 4)在**必需检查本身迟迟
不出现**时告警——分支保护解决的是"检查存在但还没等到"的竞态,check-guard 解决的是
"检查从没被调度过"这个更危险、界面上完全看不出区别的失效模式,两者互补,见上方「命令」
小节。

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
- **changelog**:`quant.docsgov.changelog` 硬闸:改 `src/quant/**/*.py` 的 PR 同 PR 新增 `changelog.d/` 碎片  
- **Web 控制台**:「更新日志」tab = FastAPI 原样读 `docs/changelog.md`(随代码部署;碎片经
  `scripts/changelog_compile.sh` 聚合进它后才可见)  
- **文档站**:mkdocs + Cloudflare;本页与 changelog 进 main 后,需碰 `.cf-deploy-trigger`
  才会刷新线上文档站(用户明确要求发布时)。

## 相关

- 设计: `docs/superpowers/specs/2026-07-16-cloud-review-loop-design.md`
- Skill: `.claude/skills/consume-review/SKILL.md`
- 接票流水线: [Agent 自动接票开发](agent-ticket-workflow.md)(Step 8 已指向本命令)
- Bugbot 规则: `.cursor/BUGBOT.md`
- 模块: `quant.review` / CLI: `python -m quant.review sync`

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
