# 策略选题 BACKLOG —— 跨轮记忆（唯一事实来源）

每个 12h 执行 routine **第一步读这里**，最后一步**回写这里**。
分支不会 merge、research note 不会落 main，所以这个文件是 agent 之间唯一的记忆。

**2026-07-09 结构调整**:本文件曾长到 104KB/423 行,混着七个工程模块的技术债、scout
策略选题、历史流水账。现在按内容性质拆到 [`research/backlog/`](backlog/README.md) 目录
下的小文件,这里只留索引 + 每轮必读的关键教训。**完整索引(模块→文件→对应代码→对应
测试、多 agent 并行怎么用)见 [`research/backlog/README.md`](backlog/README.md)。**

格式不变：`## TODO`（待做，按优先级）/ `## DONE`（已落地、shippable）/ `## REJECTED / EXPLORED`（已探索，除非有新机制别重做）——这三类现在分别落在下面链接的文件里。

---

## 给执行 agent 的关键教训（读题前先内化） {#agent-critical-lessons}

1. **"低相关分散器"不再是免费过关券。** 早期 50 个 PR 里绝大多数靠 criterion 2（corr < 0.4）过关，但市场中性 pairs 和 ~80% 空仓的日历策略**机械性低相关**，那不是 alpha。新标准要求分散器本身 OOS Sharpe ≥ 0.5（net of cost）。
2. **headline 不许用单标的精选值。** 例如 "NVDA OOS Sharpe 1.30" / "EUR/GBP 1.10" —— 这些是从一篮子里挑出来的最好那个。basket / 全 universe 没达标就是没达标。
3. **抗跌要实测，不是嘴上说。** vol-managed (#45) 声称防御，实测 2008/2022 反而比买入持有更差。
4. **黑名单标的会造假信号**：EUR/CHF 2011-2015 SNB 硬顶、单一明星单票。
5. ~~数据约束：执行沙箱只放行 raw.githubusercontent.com~~ **→ 已过期(2026-07-09 核查)**:
   `research/backlog/data.md`「扩 sandbox allowlist」条目记录 2026-06-26 维护轮已**网络全放行**,
   `routine.md`「数据获取」一节同步确认("网络已全放行——不再有'沙箱只放行单域名'的限制")。
   下面原"数据可达性"表(raw.githubusercontent.com 专用镜像清单)随之整节过期,已移入
   [`research/backlog/archive.md`](backlog/archive.md) 存档,不再作为当前指导。

---

## 索引:去哪找什么

> **⚠ 开放票已迁 beads(2026-07-13)**:接活第一步 `bd ready --json`,认领 `bd update <id>
> --claim`,纪律五条见 CLAUDE.md「Backlog 票据系统」。**三库边界**:bd 管开放状态/认领/依赖,
> `research/ledger` 管判决数字,本目录 md 管长叙事(单向指针)。审计镜像
> `research/backlog/tickets.jsonl`;下表模块文件此后只作叙事档案检索。

| 我要找 | 去这里 |
|---|---|
| **下一个 session 该拿什么** | `bd ready --json`(迁移基线快照:[`backlog/PRIORITIES.md`](backlog/PRIORITIES.md)) |
| 策略研究选题(scout TODO,P0/P1/P2)—— **routine.md 第 0 步读这个** | [`backlog/strategy-research.md`](backlog/strategy-research.md) |
| 已完成 / 已否决(别重做)—— **routine.md 结束时回写这个** | [`backlog/done-and-rejected.md`](backlog/done-and-rejected.md) |
| 部署线(PaperTrack/zz1000)工程 backlog | [`backlog/deployment.md`](backlog/deployment.md) |
| 风险层(F1–F5)工程 backlog | [`backlog/risk.md`](backlog/risk.md) |
| 数据层(raw/bars/panel)工程 backlog | [`backlog/data.md`](backlog/data.md) |
| 实验/回测框架工程 backlog | [`backlog/experiment.md`](backlog/experiment.md) |
| 应用/前端(web 研究台)工程 backlog | [`backlog/web.md`](backlog/web.md) |
| 组合构造/book 工程 backlog | [`backlog/portfolio.md`](backlog/portfolio.md) |
| 2026-07-07 模块化重组前的历史流水账(只读) | [`backlog/archive.md`](backlog/archive.md) |
| 基础设施/工程能力候选清单(不同于上面 6 个工程 backlog——那是"模块欠了什么",这是"这类系统级能力完全没做") | `research/BACKLOG_OF_BACKLOG.md` |

**多 session 并行、模块级测试怎么跑、写入纪律**:见 [`research/backlog/README.md`](backlog/README.md)。
