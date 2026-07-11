# Agent auto ticket resolver 业界调研(2026-07-11)

> 本文是 `.claude/skills/resolve-ticket` 的方法论来源:一次对主流 AI coding agent
> "认票→合并 PR" 全链路实践的网上调研蒸馏(SWE-agent / OpenHands / GitHub Copilot
> coding agent / Claude Code Actions / Devin / Cursor / Codex / Kiro 等,来源 URL 内联)。
> skill 只装进了与本仓相关的结论;完整证据与出处在这里。

## 1. 各系统一句话画像

- **SWE-agent**(arXiv 2405.15793):Agent-Computer Interface 论——接口设计与模型能力同等重要;
  小动作集、紧凑反馈、每次编辑跑 linter 拒绝坏语法(防错误滚雪球)。SWE-bench 的任务格式
  (问题陈述 + 隐藏的 fail-to-pass 测试)= "agent 可解票据"的柏拉图原型。
- **OpenHands resolver**:开源原型 —— issue 加 `fix-me` label 整票解决 / `@openhands-agent`
  评论只解决该评论(scope 控制);沙箱跑、开 PR、人在 PR 评论反馈再触发;CI 失败信息自动
  管进 agent 上下文(PR #5449);迭代上限 `OPENHANDS_MAX_ITER`。
- **Copilot coding agent**:assign issue → Actions 沙箱 → 语义检索定位 → 计划 → 实现 → 测试 →
  **draft PR**;安全闸:发起者不能自批(强制第二双眼)、CI 需人批准才跑;
  `copilot-setup-steps.yml` 预装依赖保证验证环境可靠。任务适配指南:适合 bug fix/补测试/
  文档/顺既有模式的小 feature,不适合跨仓重构/生产关键/含糊任务。
- **Claude Code best practices**(code.claude.com/docs/en/best-practices):上下文是稀缺资源;
  "给 agent 一个它自己能跑的检查"(闸门硬度阶梯:prompt 自查 < 每轮目标条件 < Stop hook <
  独立验证 subagent,"做事的 agent 不给自己判卷");Explore→Plan→Implement→Commit;
  证据不是断言;2 次修正失败重开 fresh context;fresh-context 评审不偏袒自己刚写的代码;
  评审者被 prompt 成必找 gap 会导致过度设计——只报正确性/需求 gap。
- **Devin**(18 个月实测,cognition.ai/blog/devin-annual-performance-review-2025):
  合并率 34%→67%;甜区 = "需求清楚 + 结果可验证 + 4-8 初级工时";败于含糊需求、**中途改需求**
  (scope 一次给足,别半路 coaching)、需要 stakeholder 判断的事。开 PR 后有 e2e 测试模式:
  先写测试计划(锚在源码不锚在假设)再 computer-use 驱动真实应用,截图/视频为证;
  发现的 agent 特有作弊:执行 JS 代替模拟用户点击。
- **Codex**:prompt 模板 goal/context/constraints/**done when**(完成标准是一等字段);
  AGENTS.md "命令优先于解释";反模式清单含"工作流没手动跑稳之前不要挂自动化"。
- **Kiro / spec-kit / Tessl(spec-driven dev)** + Fowler 团队批判
  (martinfowler.com/articles/exploring-gen-ai/sdd-3-tools.html):Requirements(EARS 验收
  标准)→Design→Tasks 逐段人批;翻车点 = 一刀切仪式(小 bug 膨胀成 16 条验收标准)、
  评审 markdown 负担取代评审代码负担、agent 无视自己写的 spec。结论:**仪式深度随任务
  不确定性缩放**。

## 2. 收敛出的 canonical pipeline

```
intake/triage → spec/验收标准 → plan(人批计划比人批实现便宜得多)→ 小切片实现(测试先红)
→ fresh-context 自评(正确性轴 + diff-vs-plan 轴)→ 验证(可执行检查 + 证据)
→ docs/changelog → draft PR + 证据 → PR 外环(CI 失败/评论自动回流直到 merge)
```

结构性洞见:**环不在"开出 PR"处结束** —— 合并率最高的系统都把 PR 当持续对话面,
CI 失败与 review 评论自动回流 agent。

## 3. 票据质量实证(arXiv 2512.21426,Copilot 真实 PR 合并率)

仅凭 issue 特征预测合并与否 AUC 72%。窄而自包含 scope +16.4%(最大单因子)、
步骤拆解 +7.6%、文件指针 +6.4%、建议解法 +6.1%;冗长正文 −9%、依赖外部 API −6.9%、
依赖环境配置 −9.4%。⇒ 解决率是票据工程问题,先修票再派工。

## 4. 反模式清单(全行业交集)

自己判卷(looks done)/ reward hacking(测试测错东西、压掉报错、假环境绿)/ scope creep
(企业 agent 事故最大类目)/ 修正循环污染上下文 / 中途改需求 / 验证环境缺依赖 /
无界迭代烧钱(要有 max-iter/预算上限)/ SDD 仪式反噬 / 过度评审 / instruction 文件膨胀
(规则淹没在噪音里被忽略)/ 没跑稳就挂定时。

## 5. 多 agent 编排

planner/implementer/reviewer 分离的正当性 = 上下文卫生(评审者需要没见过实现过程的干净
上下文);orchestrator-worker 提升主要来自**独立上下文窗口的 token 容量**(方差解释 ~80%),
不是 agent 数量;fan-out 前提 = 文件域不相交 + 每 agent 一个隔离 worktree(与本仓
CLAUDE.md 2026-07-04 教训完全一致);token 成本 ~15x,按票值决定是否 fan-out。

## 主要来源

SWE-agent arxiv.org/abs/2405.15793 · OpenHands docs.openhands.dev + PR #5449 ·
Copilot github.blog "assigning-and-completing-issues-with-coding-agent" +
docs.github.com "coding-agent/get-the-best-results" · 票据实证 arxiv.org/html/2512.21426v1 ·
Claude Code code.claude.com/docs/en/best-practices + anthropic.com/engineering
(multi-agent-research-system / writing-tools-for-agents / agent-skills) ·
Devin cognition.ai/blog(annual-performance-review-2025 / testing-development)·
Codex developers.openai.com/codex(best-practices / agents-md)· Kiro kiro.dev/docs/specs ·
Fowler martinfowler.com/articles/exploring-gen-ai/sdd-3-tools.html ·
Linear linear.app/changelog/2025-05-20-linear-for-agents
