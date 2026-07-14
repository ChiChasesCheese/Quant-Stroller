# Backlog 索引 —— 按模块拆分(2026-07-09)

`research/BACKLOG.md`(104KB、423 行)混着七个工程模块的技术债、scout 产生的策略研究
选题、和历史战役流水账,长到难以定位、难以 diff、难以让一个 session 只读自己关心的
那一块。这次拆分把它按**内容性质**切成三类,`research/BACKLOG.md` 保留原路径(不破
既有引用),瘦身成一页索引;正文都在这个目录下。

## 三类,不是一类

1. **工程 backlog(6 个文件)**——按 `src/quant/<module>` 划分的技术债/待办,和"策略层
   backlog"性质完全不同:这是代码基建的缺口,不是"要不要试某个 alpha"。
2. **策略研究 backlog(1 个文件,`strategy-research.md`)**——scout 产生的研究方向清单,
   本质是 append-only 研究日志:选题→跑→回填判决。`routine.md`(12h 自动策略研究轮的
   触发 prompt)读写的正是这一份 + `done-and-rejected.md`。
3. **只读历史(2 个文件)**——`done-and-rejected.md`(防重复踩坑)、`archive.md`
   (2026-07-07 模块化重组前的时间顺序日志)。

**另见** `research/BACKLOG_OF_BACKLOG.md`——**基础设施/工程能力**的候选清单(和这里
的工程 backlog 也不同:那 6 个文件是"某个已有模块欠了什么",BACKLOG_OF_BACKLOG 是
"这类系统级能力我们完全没做",来自对一段量化开发者经验分享视频的逐点对照)。

## 模块 → 文件 → 代码 → 测试

> **⚠ 开放票已迁 beads(2026-07-13)**:接活 `bd ready --json` / 认领 `bd update <id> --claim`
> (CLAUDE.md「Backlog 票据系统」)。本目录 md 只存叙事档案;`tickets.jsonl` 是 committed 审计镜像。

| 文件 | 性质 | 对应代码 | 模块内测试 |
|---|---|---|---|
| [`PRIORITIES.md`](PRIORITIES.md) | 2026-07-13 迁移基线快照(已退役,票号对照表在此) | 全部 | — |
| [`strategy-research.md`](strategy-research.md) | 策略研究(scout 选题清单) | `research/*.py` + `src/quant/alpha/` | `pytest -k <family名>` 逐 family 挑 |
| [`deployment.md`](deployment.md) | 工程(部署线) | `src/quant/portfolio/`(sizing)+ `research/paper_track.py` | `pytest -k "paper_track or lot_allocate or zz1000"` |
| [`risk.md`](risk.md) | 工程 | `src/quant/risk/` | `pytest -k risk` |
| [`data.md`](data.md) | 工程 | `src/quant/data/` | `pytest -k "data_health or layer_discipline or source"` |
| [`experiment.md`](experiment.md) | 工程 | `src/quant/experiment/` + `src/quant/backtest/` | `pytest -k "experiment or ledger or backtest_engine or gates"` |
| [`web.md`](web.md) | 工程 | `src/quant/web/` + `frontend/` | `pytest tests/web/` + `cd frontend && npm test` |
| [`portfolio.md`](portfolio.md) | 工程 | `src/quant/portfolio/` + `src/quant/experiment/book.py` | `pytest -k "portfolio or book or erc"` |
| [`done-and-rejected.md`](done-and-rejected.md) | 只读历史 | — | — |
| [`archive.md`](archive.md) | 只读历史 | — | — |

## 多 agent 并行怎么用

每个工程模块文件顶部都标了「对应代码 / 对应测试」——一个 session 接手某个模块,应该:

1. **只读自己的模块文件**(不用打开整份 104KB 的旧 BACKLOG),`research/BACKLOG.md`
   顶部索引表一眼能看出该去哪个文件。
2. 开工前照常 `git fetch` + `gh pr list` 查在飞工作(见 CLAUDE.md 多 session 协作纪律)——
   模块文件本身天然降低了"两个 session 撞同一段文字"的概率,但分支/PR 层面的撞车检查
   仍然要做。
3. **改动阶段**:跑模块内测试(上表最后一列的 `pytest -k` 过滤,几秒到几十秒),不用等
   全量;**合并前**:必须跑 `uv run pytest`(全量)——模块边界是组织 backlog 用的,不是
   测试隔离边界,跨模块回归照样要抓。
4. **回写纪律不变**:改完这个模块的条目就地更新(`[ ]`→`[x]`,或状态说明),不用去改
   索引本身除非模块文件整个变动很大值得在索引摘要里体现。

这个约定不依赖任何新工具——`src/quant/<module>/` 的边界本来就是这个仓库的架构骨架
(见 CLAUDE.md「四大扩展点」),backlog 文件只是照着它重新分区。调研过 monorepo +
多 agent 协作的现有实践(OpenAI 主仓库 88 个 `AGENTS.md`、Nx 的 domain 分层探索模式)——
共同点是"层级化、就近读取",和这里的设计是同一个思路,不需要额外框架。

## 写入纪律

不变:数据区(`research/insights/`、`research/ledger/`、`research/catalog/`)可直推
main;这个目录属于文档区,走 PR。见 `research/README.md`。
