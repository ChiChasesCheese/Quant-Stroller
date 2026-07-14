# scout 想法漏斗:raw idea 事件日志 → agent 复审 → 带优先级 ticket / reject

2026-07-14。把 ADR-0004 的"事件日志 vs 派生投影"原则从实验 ledger **泛化到 scout 想法漏斗**。
现状:scout 能抓 arXiv/GitHub/视频/社媒,但"蒸馏 + 落地"(CLAUDE.md 的 ③④)**全是 agent
手动**——不可复现、reject 掉的想法不留痕、重复建票、`file_ticket` 优先级恒硬编码 `-p 2`
且**零生产调用者**;`insights` 六档是关键词启发式 + **per-day 可变单文件 read-modify-write**
(ADR-0004 泛化排查时标为写竞争反模式 C)。诉求:scout 产出**更好维护、可被 AI-agent 复审、
raw idea 自动转成「带优先级 ticket / reject」**。

## 决策

按 ADR-0004 的原则,把想法漏斗固化成 **确定性轨道 + agent 判断** 的四段管线
(模块 `quant.scout.triage`):

1. **raw idea 事件日志(写模型)**:跨源规范成 `RawIdea`,`idea_id = content-hash(source +
   自然键)` → **幂等 harvest**(同一篇论文重抓 = 同 id = 跳过),一 idea 一不可变文件
   `research/ideas/raw/<idea_id>.json`。**修掉 `insights` 的可变单文件反模式**(无锁并行写、
   可直推 main,与 ledger 同构)。
2. **triage 判决日志(写模型)**:一 idea 一不可变 `Verdict` `research/ideas/verdicts/<idea_id>.json`。
   **reject 也留痕**(看过、说不、为什么)——审计 + 防重复复审。
3. **triage-queue(派生投影/读模型)**:raw 减 verdicts 的集合差 = 还没复审的想法。
4. **投影出口**:`accept` → bd ticket(**用 agent 判定的 priority,不是硬编码 2**;`idea_id`
   作 `--external-ref` 回溯到 raw 事件);`reject`/`hold` → 只留判决归档。

**seam:Python 提供动词,agent 提供判断。** `scout-harvest` / `triage-queue` / `triage-apply`
三个 CLI 是确定性且可测的轨道;中间"按 rubric 打分、定 priority、accept/reject"由(定时)
agent 做。六档关键词启发式**降级为 `RawIdea` 上的 `bucket` hint 字段**,不再是决策。

## 为什么不是……

- **继续 agent 手动蒸馏 + 落地**:不可复现、无留痕(reject 想法直接丢失)、无幂等(重复建票)、
  priority 恒 2。这正是要消除的现状。
- **让 `insights` 六档关键词分类当决策**:关键词桶是**方法论粗筛**,不是 accept/reject。真正
  的判断要读懂机制 + 接 repo 上下文(已有 tickets / ledger family 判决 / 策略图 memory),
  这是 LLM/agent 的活,不是 substring 匹配能做的。
- **把 triage 投影塞进 warehouse/dbt(ADR-0003)**:YAGNI。`triage-queue` 是两个小日志的
  集合差(与 scoreboard 同性质,见 ADR-0004),Python 里 trivial;事件日志本身**不进 dbt**。
- **定时走 GitHub Actions cron / `CronCreate`**:Actions 里没有 LLM 判断层,且云端 egress
  代理挡死 GitHub 全站搜索(会话被绑定授权仓库);`CronCreate` 是 session-only、进程退出即消失、
  不持久。选 **scheduled cloud agent(routine)**——定时跑的就是**能判断的 agent 本身**,
  arXiv/视频/社媒在云端可用,GitHub 源优雅降级为空。

**hedge-fund-with-agents 的最佳路径**:源 → analyst-agent 按 rubric 复审 → PM 队列(带优先级
的 ticket),rejects 归档可审。确定性 rails 保证可复现 + 幂等 + 留痕,agent 只做判断——本 ADR
就是这个分工落到代码。

## Consequences

- 新模块 `src/quant/scout/triage.py`(`RawIdea` / `Verdict` / 事件日志读写 / `triage_queue`
  / `apply_verdict`);新 CLI `quant scout-harvest` / `quant triage-queue` / `quant triage-apply`。
- 落 `research/ideas/{raw,verdicts}/`——机器归档、幂等、可直推 main(与 `research/ledger` 同
  待遇,CLAUDE.md 研究数据区约定)。
- `insights` 六档启发式归档**保留给 curated 路径**(`post_insight`,人/agent 手写洞见);**auto
  想法主路径迁到 raw 事件日志 + triage**。`insights` 的 per-day 可变单文件写竞争(ADR-0004 的
  C)单列 backlog 候选(粒度改 per-item 不可变追加即消除),不在本 ADR 强拆,避免动 dashboard
  与 docs.yml 对 `research/insights/**` 的现有依赖。
- 定时:**scheduled cloud agent routine**——`harvest → triage-queue → 逐条按 rubric 复审 →
  triage-apply`。这是"agent 级"自动化的落点。
- CONTEXT.md 补术语:**raw idea / triage / verdict(idea 复审版) / 想法漏斗**。
- 本 ADR 建立在 ADR-0004(ledger 事件日志/派生投影)之上,是同一原则的第二个实例——两者共同
  确立仓内"事实源做成不可变事件日志、投影别当事实源"的统一 pattern。
