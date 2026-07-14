# Beads(bd)backlog 编排设计 —— 开放票的唯一事实来源

- 日期:2026-07-13
- 状态:设计定稿待评审
- 决策人:用户(路线 A 一步到位,2026-07-13 brainstorming 轮拍板)
- 参考:官方仓库 `github.com/steveyegge/beads`(v1.1.0,2026-07-04)、
  `docs/COMMUNITY_TOOLS.md`;调研记录见本 spec 末尾来源列表

## 1. 背景与问题

backlog 现状是 9 个 markdown 文件 + 「claimed-by」尾注 + doc-knowledge PR 回写。
2026-07-13 grooming 轮实证了三个结构性痛点:

1. **状态漂移**:风控网关三查落地 main 两天后,票面仍标 `[ ]` + claimed——票的状态
   只在有人跑 grooming 时才被动对账,平时无人维护。
2. **认领脆弱**:PEAD lead 靠一行文字尾注防撞车;session 死亡后认领永不释放,
   2026-07-04 曾因此三票并行撞车两票。
3. **无结构化查询**:"下一个该做什么"要人肉通读 9 个文件;PRIORITIES.md 是这次
   grooming 手工造的快照,本质是 `bd ready` 的人肉模拟,天然过期。

## 2. 决策

**采用 beads(bd)作为全部开放票(工程票 + 策略研究选题)的唯一事实来源。**
markdown 模块文件降级为叙事档案(历史判决、审计轨迹、机制讨论),不再承载
开放/关闭状态。监工界面用社区 UI(首选 `beads-ui`,`npx beads-ui start` 零安装
kanban),不自研 web tab。

三库边界(架构上的单一职责,单向指针、无循环依赖):

| 库 | 管什么 | 不管什么 |
|---|---|---|
| **beads** | 什么活开放、谁在干、依赖谁、优先级 | 判决数字、长篇叙事 |
| **ledger** | 判决数字(Sharpe/DSR/verdict,append-only) | 任务状态 |
| **backlog md** | 长叙事/审计轨迹/机制讨论(历史) | 开放票状态(退役) |

指针方向:ticket description 首行 → md 文件锚点;研究票 `family:<名>` label →
ledger family。反向不指。

## 3. 数据模型映射

| 我们的域 | beads 字段 | 约定 |
|---|---|---|
| P0–P2 优先级 | `-p 0..2` | P3/冻结票**不迁**(官方警告:someday/maybe 塞满 ready 查询烧 context;留在 `BACKLOG_OF_BACKLOG.md`) |
| 模块(data/risk/…) | label `module:<名>` | 与 `research/backlog/<模块>.md` 一一对应 |
| 工程票 vs 研究选题 | label `type:eng` / `type:research` | 用户裁定两者都进 |
| 研究 family | label `family:<名>` | 判决数字的事实来源**仍是 ledger**;close note 只写一行判决摘要 + family 名 |
| REJECT 判决 | 正常 `bd close`(note 带 verdict) | REJECT 是产出不是失败——语义与 done-and-rejected 一致 |
| claimed-by 尾注 | `bd update <id> --claim`(assignee + in_progress + lease) | lease 过期自动释放,治"session 死亡票卡死" |
| 票间依赖(如 R2→慢快分层) | `bd dep add <child> <parent>` | `bd ready` 只返回无阻塞票 |
| 验收标准 | ticket 正文 AC 段 | 迁移时从 PRIORITIES.md/模块文件抄录 |
| 长叙事/审计轨迹 | **不进 ticket** | description 首行指回 md 锚点 |

新术语进 `CONTEXT.md`(domain-modeling 纪律):**ticket**(开放工作单元,beads 管)、
**claim**(带 lease 的认领)、**ready**(无阻塞无认领可拿)。“backlog” 一词继续指
整个待办体系,不专指某个文件。

## 4. 同步拓扑(v1.1.0 现实,与早期文章不同)

官方 v1.1.0 的架构:source of truth = `.beads/embeddeddolt/`(Dolt 嵌入库,本地,
gitignored);跨机同步 = `bd dolt push` / `bd dolt pull`,走 git remote 上的专用 ref
`refs/dolt/data`(**不是** main 分支上的文件);`.beads/issues.jsonl` 是**导出物**
(interchange/viewer 用,非权威)。

按三类执行环境分别处理:

1. **本地 Mac(主写者)**:`bd init`(embedded 默认模式,单写者——并行 session 都是
   短命 CLI 调用,可接受;**不开** dolt sql-server,过度工程)。
2. **fornax**:普通 SSH git remote,自定义 ref 无碍;`bd dolt pull` 即同步。
3. **云 session(风险点)**:GitHub 集成代理是否放行 `refs/dolt/data` 推送**未知**,
   迁移票带一条实测验收;若被拦,退化方案 = 云 session 只读 committed `issues.jsonl`
   镜像 + 把状态变更写进 PR 描述由本地 session 应用(丑但可用;实测后定,不预建)。

**`issues.jsonl` 镜像 committed 进 main**(与 `research/ledger` 同性质的机器归档数据
区,可直推):作为人类可 diff 的审计镜像 + 云端/降级读取源。刷新时机定为 **routine/
session 收工时**(与 `bd dolt push` 同步做,JSONL 导出命令以 `bd --help` 实测为准,
不预设钩子机制)。权威通道始终是 `refs/dolt/data`。

## 5. Agent dev flow 纪律(官方最佳实践接线)

- **接线**:`bd init --skip-agents`(我们的 `AGENTS.md` 是跨工具 bootstrap 指针,
  不许工具覆写)+ `bd setup claude`(官方 Claude Code 集成)。`bd onboard` 输出的
  片段并入 **CLAUDE.md**(单一 instructions 出处不变),核心五条:
  1. session 开工:`bd ready --json` 替代通读 backlog 文件;
  2. 认领:`bd update <id> --claim`(替代 claimed-by 尾注);
  3. 干活中发现的新问题:`bd create --discovered-from <id>`(lose track 的主要
     来源就是"顺手发现没地方放");
  4. 收工:`bd close <id> "<一行结果>"` 或 update + `bd dolt push`;
  5. **禁止再往 markdown 加 `- [ ]` 任务**(官方 onboard 原话:Do not use markdown
     TODO lists for task tracking)。
- `bd prime` 加进 routine prompt 开头(workflow context 注入)。
- 多 session 协作纪律段(CLAUDE.md「开工前查在飞工作」)改写:`git fetch` +
  `gh pr list` 照旧,"重读 backlog 条目"改为 `bd ready` + `bd show <id>`。

## 6. 一次性迁移(手工批量,不写 throwaway 脚本)

1. 按 2026-07-13 PRIORITIES.md:P0 5 张(PEAD 迁入即 `--claim` 标到 PR #187)、
   P1 10 张、P2 ~37 张,`bd create` 批量导入;AC/数据依赖/md 锚点逐张带上;
   依赖边(R2→慢快分层、扩篮子→宽截面复跑等)用 `bd dep add` 显式化。
2. P3/冻结不迁(见 §3);scout 自动挖掘的新线索**入口改到 bd**(`quant.scout.backlog.
   append_backlog_entry` 的落点从 md 改为 `bd create`,是唯一一处代码改动,薄 adapter)。
3. PRIORITIES.md 退役为一页指针("开放票看 `bd ready`,本页是 2026-07-13 迁移基线
   快照");9 个模块 md 顶部加横幅"开放票已迁 beads,本文件此后只存叙事/判决"。
4. `mkdocs_hooks/live_research.py` 的 PRIORITIES live 页注册相应调整(指针页照常渲染)。

## 7. docs 改动清单(用户点名注意项)

- `CLAUDE.md`:命令段加 bd 五条纪律;多 session 协作段改写;Commands 加 bd 安装说明。
- `CONTEXT.md`:ticket/claim/ready 三词(见 §3)。
- `research/backlog/README.md` + `research/BACKLOG.md`:三库边界表 + 新接活流程。
- `docs/concepts/domain-model.md`:核心对象地图补 beads 位置(一句话级)。
- `docs/work-in-flight.md`:约定段更新(接活第一步 = bd ready)。
- 全部过 `mkdocs build --strict`。

## 8. 验收标准

1. `bd ready --json` 返回迁移后的未认领 P0 票;PEAD 票显示 assignee=PR#187。
2. 模拟双 session 抢同一票:第二个 `--claim` 失败或可见他人 assignee。
3. 本地 ↔ fornax `bd dolt push/pull` 往返后 `bd list` 一致。
4. 云 session 实测 `refs/dolt/data` 推拉可达性,结果记回迁移票(决定是否启用降级路径)。
5. scout 新洞见走 `bd create` 落库(adapter 测试:一条合成洞见 → ticket 存在且带
   module/type label)。
6. `mkdocs build --strict` 绿;全量 pytest 绿(adapter 一处代码改动)。

## 9. Out of scope

- 自研 web tab(用社区 beads-ui);dolt sql-server 多写者;GitHub Issues 镜像;
- beads 接管 ledger(判决数字永远归 ledger);
- 历史已关票的回填(md 档案已够,不为完整性付迁移成本);
- `bd remember`(项目记忆)——与 Claude 自身 memory 职责重叠,暂不启用,观察后再议。

## 来源

- [Introducing Beads(Steve Yegge)](https://steve-yegge.medium.com/introducing-beads-a-coding-agent-memory-system-637d7d92514a)
- [beads 官方仓库(v1.1.0)](https://github.com/steveyegge/beads) 与其 COMMUNITY_TOOLS.md
- [beads-ui](https://github.com/mantoni/beads-ui) / [Backlog.md(落选对照)](https://github.com/MrLesk/Backlog.md)
- 落选原因存档:Backlog.md 文化贴近但 ready/依赖语义弱;GitHub Issues 被云 session
  代理拦 api.github.com(CLAUDE.md 已记)一票否决。
