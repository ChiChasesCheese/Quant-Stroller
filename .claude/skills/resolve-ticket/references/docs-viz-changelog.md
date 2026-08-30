# Dataviz + Docs + Changelog + 收尾 —— 详细指引

## Dataviz

**画任何图之前先读 dataviz skill**(仓库可用 skill,含配色/形式启发式/明暗主题)。

按票型选图与落点:

| 票型 | 标配图(硬性) | 落点 |
|---|---|---|
| 策略票 | equity curve(vs benchmark)、逐 fold Sharpe 条形(标出最差 fold)、regime 分解、与已有书相关性热图 | `research/<名>.md` 配图 + PR 正文 |
| 架构/管线改动票 | 老 vs 新 equity 叠画、diff 瀑布(逐项归因)—— 与对比 JSON 同级的硬性交付 | `research/<名>_compare` 产物 + PR |
| 报表/前端票 | 遵循 web console 既有报表风格(`quant.reports` TESTED 纯层出数据,前端只渲染) | `src/quant/web/` + `frontend/` |
| S 票(纯修复/文档) | 可豁免(无行为数字可比) | — |

原则:图是**收据的可读形式**,不是装饰 —— 每张图都要能回答验收标准里的一条。
最差 fold、2× 成本线这类"不好看的数字"必须出现在图里,不许只画 headline;
架构票的图必须让"新旧差异出现在哪段/哪个环节"一眼可读,不许只贴总差一个数。

## Docs(doc-knowledge 纪律的流水线挂载点)

按知识类型路由:

1. **能力边界变化**(新闸门/新数据层/新引擎/重大修复)→ `docs/changelog.md` 顶部加条目。
   格式:日期 + 一句话"改了什么、为什么重要、去哪读细节",链到深度页/spec,不重复正文。
   **硬约定:与代码同一个 PR** —— 不存在"回头补 changelog"。
2. **策略思路**(无论 PASS/REJECT)→ `docs/ideas/<思路名>.md`,套 `docs/ideas/_template.md`
   (面向零基础读者,链 glossary,诚实写实测结论)+ `mkdocs.yml` nav + `docs/ideas/index.md`
   表格各加一行。**被拒的思路同样要写**。
3. **settled 方法论**→ `docs/concepts/`(零基础)或 `docs/deep/`(深度),链已有页而非重复。
4. **新的候选 feature**(做本票时发现的缺口)→ `bd create "<标题>" --acceptance "<验收>"
   --deps discovered-from:qs-xxx -l module:<名>,type:<eng|research>` —— 这是流水线的自我
   喂养:每张票解完应该让票据库更丰富而不是更贫瘠(禁止写回 md 的 `- [ ]`)。

闸(全绿才能进 PR 收尾):

```bash
uv run python -m quant.docsgov all                 # 引用存在性/ideas 覆盖/freshness 机器闸
uv run --extra docs mkdocs build --strict          # 站内链接零 broken
```

注意:**文档站发布是手动的**(`.cf-deploy-trigger` 哨兵),PR 合并 ≠ 站点更新;只在用户
明确要求发布时才碰哨兵文件。

## PR 正文模板

```markdown
## 票据
<qs-票号 + `bd show` 的标题/AC 摘录;叙事锚点 research/backlog/<module>.md 链接>

## 验收标准逐条勾选
- [x] <标准 1> —— <证据/收据位置>
- [x] <标准 2> —— ...

## 收据
<audit_bars JSON / 新旧对比表 / 全 fold Sharpe 表(标最差 fold)/ 2× 成本行>

## 图
<equity/fold/对比图>

## 文件域
<design 里声明的清单,实际 diff 与之一致>

## docs
changelog 条目: <链> · ideas 页: <链或 N/A> · docsgov+mkdocs strict: 绿
```

## 合并与回写(严格按 CLAUDE.md 合并纪律)

**PR 是持续对话面,不是交付终点** —— 合并率最高的系统(Copilot/Devin/OpenHands)都把
CI 失败与 review 评论自动回流给 agent 循环到 merge;票据认领后的需求变化也走 PR 评论
(票据快照语义),不回头改票。

1. push → 开 **draft** PR → `uv run python -m quant.review sync --pr <N> --json` +
   `python -m quant.review merge-gate --pr <N>`(见 `/consume-review`):本仓 CI 失败逐轮修复;
   人类评论尽量处置;Bugbot 额度/不可用当噪声,**CI 绿即可合并**(绝不卡 Bugbot)。
2. CI **全绿**(非 pending)+ 解完冲突 + 再查一次 main 无同功能实现 → 代码 PR
   **squash+merge**;docs-only PR **rebase merge**。只合自己 session 的 PR。
3. 关票:`bd close qs-xxx --reason "PR#N + 一句话结论"`(fail 票 reason 带 REJECTED +
   复活条件)→ `bd export > research/backlog/tickets.jsonl` + `bd dolt push`。判决**叙事**
   照旧进 `done-and-rejected.md` / 模块 md 档案 —— bd 管状态,md 管叙事。
4. 数据区产物(ledger parquet / insights JSON)按 `research/README.md` 可直推 main
   (幂等 + rebase 重试,绝不 force-push,commit 只含数据区文件)。
