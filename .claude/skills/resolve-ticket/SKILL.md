---
name: resolve-ticket
description: 一键 ticket→merged-PR 流水线:从 beads(bd)认领一张票,按票型路由 PRD→架构设计→TDD 实现+评审→回测/e2e 验证→新旧管线对比→dataviz→docs+changelog→PR+关票。用法 /resolve-ticket [qs-票号 | module名 | 票据关键词 | auto]
---

# resolve-ticket —— backlog 票据自动解决流水线

把一张 backlog 票从「beads ticket」推到「merged PR + 关票」的端到端编排。所有纪律都来自
仓库既有约定(CLAUDE.md「Backlog 票据系统」五条 + 多 session 协作纪律、`routine.md`、
docsgov;操作入口页 `docs/guides/agent-ticket-workflow.md`),本 skill 只是把它们串成一条
可一键触发的流水线,并补上业界 auto-resolver(SWE-agent / OpenHands / Copilot coding agent /
spec-driven dev)收敛出的最佳实践。**2026-07-13 起开放票唯一事实来源是 beads(bd)**:
`research/backlog/*.md` 只存叙事档案,禁增/禁改 `- [ ]` 状态标记。

**核心原则(业界共识,贯穿全程):**
1. **一票一 PR,小垂直切片** —— 绝不在一个 PR 里顺手修第二张票(scope creep 是企业级 agent
   事故的最大类目;票据的"非目标"清单就是评审时查 scope 的锚点)。
2. **每一步都要有 agent 自己能跑的检查** —— 测试先红后绿、CI、e2e;没有可执行判定的阶段
   必然退化成"看起来做完了"。验证不过就诚实判 fail,绝不"标记完成但没验证"。
3. **证据,不是断言** —— 每阶段留硬产物:PRD/design 是文件、验证是收据(JSON/表格/图)、
   结论进 ledger/changelog;PR 里贴测试输出与收据,下一个 session 从 main 就能接手。
4. **上下文分离** —— plan、implement、review 各用干净上下文;实现者不自评
   (/code-review 或独立 agent,它不会偏袒自己刚写的代码)。
5. **有限迭代预算** —— 同一个错误修正 2 次仍失败 → 别在污染的上下文里继续,重开 fresh
   context 带着更好的问题描述再来;验证反复不过 → 走诚实 fail 出口,不无限烧。

## 第 0 步:Intake —— 解析触发参数,选票

| 参数 | 行为 |
|---|---|
| `qs-票号` | `bd show qs-xxx` 直读该票(AC/description/叙事锚点/审计轨迹) |
| `auto`(或空) | `bd ready --json`(已按优先级排、天然排除 claimed/blocked)→ 选「P0/最靠前 + 数据可达 + 文件域与在飞工作不相交」的一张 |
| module 名(如 `experiment`) | `bd ready --json` 后按 label `module:<名>` 过滤选票 |
| 关键词/票据原文 | `bd list --json` 按标题搜;找不到则当作新票 `bd create`(带 `--acceptance` + `-l module:<名>,type:<eng\|research>`)再开工 |

**票据质量闸(实证:合并率主要由票据质量决定,不是 agent 能力)** —— 开工前确认票据至少有:
问题陈述、验收标准(如 "OOS Sharpe ≥ 0.5 net"、"scoreboard 出新列")、指向的代码/数据位置、
非目标(明确不做什么)。缺验收标准的票,第一步是 `bd update qs-xxx --acceptance "<标准>"`,
而不是直接动手。票据一经认领即快照(bd 自带审计轨迹)—— 中途需求变化去 PR 评论里提,
不回头改票重定 scope。票面的叙事锚点(`research/backlog/<模块>.md`)开工前**必读**——
机制细节、历史判决、踩坑记录都在那里,票面只有摘要。

## 第 1 步:防撞车 & 认领(硬性,来自 2026-07-04 实战教训)

1. `git fetch origin` + 列出开着的 PR(GitHub MCP `list_pull_requests`)+ `git branch -a`。
2. grep main 有无同名函数/同名测试(同功能等价实现抢先落 main 是真实发生过的)。
3. `bd update qs-xxx --claim`(原子、幂等、带 lease —— session 死亡自动过期;他人 claim
   停滞 >2 周方可接管,接管前 `bd show` 看审计轨迹)。
4. 划定本票的**文件域**并列在 PRD/design 里 —— 与在飞工作相交则换票或等待。

## 第 2 步:分级路由(不是每张票都要全流程)

| 级别 | 判据 | 走哪些阶段 |
|---|---|---|
| **S** | 单文件/纯修复/文档票 | 3→5→7→8(跳过 PRD/design;TDD 照走) |
| **M** | 单模块、多文件、有行为变化 | 4(mini-design)→5→6→7→8 |
| **L** | 跨模块/新能力/新数据层/策略票 | 3(PRD)→4(design)→5→6(+新旧对比)→7→8 |
| **策略研究票**(label `type:research`) | — | 走 `routine.md` 全套纪律,本 skill 只做编排;验收标准以 routine.md 收紧版 (I)+(II) 为准;判决数字必须经 `run_experiment` 落 ledger(family = 票的 `family:` label,REJECT 也是合法完成) |

详细模板与判据:`references/triage-prd-design.md`

## 第 3-4 步:PRD & 架构设计

- PRD 落 `docs/superpowers/specs/YYYY-MM-DD-<name>-prd.md`,design 落 `...-design.md`,
  多阶段实施计划落 `docs/superpowers/plans/`(全部已有先例,模板见 references)。
- design 必答:动哪个 ABC/seam(四大扩展点)、文件域清单、market 规则是否全走
  `config/markets/*.yaml`(禁止硬编码)、术语对齐 `CONTEXT.md`(family 名唯一)。
- **PRD/design 写完即 commit** —— 这是 plan-approval 的仓库版:异步场景下用户可在 PR 上
  半路纠偏,而不是等全部做完才看到方向错了。

## 第 5 步:TDD 实现 + 评审

- TDD 垂直切片(CLAUDE.md 原文纪律):每个行为先写失败测试**亲眼看红**→最小实现看绿→下一个。
  禁止先写完全部测试再统一实现。测试名就是 spec;零网络零真实 API(mock yfinance/ccxt)。
- 开发中跑模块内测试(`research/backlog/README.md` 表格最后一列的 `pytest -k` 过滤,秒级);
  提交前全量:`uv run pytest && uv run ruff check . && uv run ruff format . && uv run mypy src`。
- **评审用 fresh-context**:/code-review(或独立 reviewer agent),按发现修完再进下一步。
  详细:`references/tdd-review.md`

## 第 6 步:验证 —— 回测闸门 / 新旧管线 e2e 对比

- 策略票:`audit_bars` 收据 → `run_experiment`(research 闸)→ NautilusEngine/`book_e2e`(执行闸)
  → `promote`(confirmed = research AND execution)→ 判决进 ledger。
- **管线/引擎/数据层改动票:必须做 past/new 对比** —— 冻结同一输入,老路径 vs 新路径
  各跑一遍,数字逐位对齐或把 diff 解释到根因,对比 JSON 冻结进 `research/`
  (先例:`book_e2e_framework_compare.json`)。详细:`references/verify-backtest-e2e.md`

## 第 7 步:Dataviz

**策略票与架构/管线改动票的图是硬性交付物,不是装饰**:策略票必含最差 fold、2× 成本线;
架构/管线票必含老 vs 新对比图(equity 叠画 / diff 归因)——数字收据回答"差多少",
图回答"差在哪段"。**画任何图前先读 dataviz skill**。
产物落点:research note 配图 / web console 报表(如果票本身是报表能力)。仅 S 票
(纯修复/文档票,无行为数字可比)可豁免。详细:`references/docs-viz-changelog.md`

## 第 8 步:Docs + Changelog + PR + 回写(收尾三件套,缺一不可)

1. **docs**:能力边界变化 → `docs/changelog.md` 加条目(与代码同 PR,仓库硬约定);
   策略思路(无论 PASS/REJECT)→ `docs/ideas/<名>.md` + mkdocs nav;settled 知识 → `docs/concepts/`。
   闸:`uv run python -m quant.docsgov all` + `uv run --extra docs mkdocs build --strict` 全绿。
2. **PR 是对话,不是终点**(合并率最高的系统都闭了这个外环):push 分支 → 开 draft PR
   (正文带:票据链接、验收标准逐条勾选、audit/对比收据、图)→
   `uv run python -m quant.review sync --pr <N> --json` +
   `python -m quant.review merge-gate --pr <N>`
   (`quant.review` / `/consume-review`)。**合并闸 = 本仓 GitHub Actions CI 绿**;
   Cursor Bugbot 是 advisory(额度用尽/没跑/NEUTRAL **绝不**挡合并——其他 agent
   照常 squash-merge)。有真实人类/CI findings 则尽量清 inbox,但不为等 Bugbot 停工。
   代码 PR squash+merge(只合自己 session 的),docs-only PR rebase merge。
3. **关票 + 同步**:`bd close qs-xxx --reason "PR#N + 一句话结论"`(研究票:数字已在
   ledger,reason 只写摘要 + family 名)→ `bd export > research/backlog/tickets.jsonl` →
   `bd dolt push`(镜像随本 PR 或数据区直推带上)。判决**叙事**(机制解释、踩坑、复活条件)
   照旧写进对应 `research/backlog/<模块>.md` / `done-and-rejected.md` —— md 管叙事,bd 管状态,
   别混。**判 fail 同样关票回写**(reason 带 REJECTED + 为什么 + 什么条件下值得重试)——
   诚实 fail 比硬凑 PASS 更有价值;干活中发现的新缺口 `bd create --deps discovered-from:qs-xxx`
   立新票,不塞进当前 PR。

## 失败与中断处理

- 任何阶段卡死(数据不可达、验收标准达不到、与在飞工作冲突)→ 不硬凑:push WIP、
  commit 注明进度、`bd update qs-xxx --append-notes "<卡在哪/下一步>"`;有具体阻塞物则
  `bd dep add qs-xxx --blocked-by <阻塞票>`(bd ready 自动隐藏),否则 `--status open` 释放
  认领让别的 session 可拿。下一个 session `bd show` 即可续跑。
- 会话中断后**用原分支续跑**,不要重开从头再来(lease 过期票会自动回到 ready,续跑前重新
  `--claim`)。

## 反模式速查(业界事故的头部类目,自查用)

| 反模式 | 对策(本流水线的挂载点) |
|---|---|
| 自己给自己判卷("looks done") | 第 6 步收据 + fresh-context 评审;PR 贴证据不贴断言 |
| reward hacking(测试测错东西/压掉报错而非修根因) | 评审必查"测试测的是验收标准吗";禁 error suppression |
| scope creep(顺手改了票外的东西) | diff-vs-design 文件域核对;票据"非目标"清单 |
| 修正循环污染上下文 | 2 次修正失败 → fresh context 重来 |
| 过度仪式(小票写 16 条验收标准) | S/M/L 分级;一句话能描述的 diff 直接跳到第 5 步 |
| 过度评审(评审者被 prompt 成"必找 gap"→过度设计) | 评审只报影响正确性/验收标准的发现,不报风格偏好 |
| 验证环境不可靠(缺依赖→在坏环境上"验证通过") | `uv sync --extra dev...` 先行;audit_bars 先于回测 |
| 没跑稳就自动化 | 本 skill 先手动触发跑顺,再考虑挂 routine/cron |
