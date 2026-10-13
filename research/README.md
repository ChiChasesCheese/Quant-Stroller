# research/ 结构标准 —— 代码 / 数据 / 文档 三区

`research/` 是**文件夹**(仓库根下的研究工作区),不是分支。它是 main 的一等公民:
研究的代码、数据、文档都在这里扩充,只要守住本页的分区与写入纪律。

## 三区划分

### 代码区(`research/*.py`,扁平)

可复跑的研究脚本:battery / sweep / probe / e2e / factory。命名 `<方向>_<类型>.py`
(如 `library_battery.py`、`alpha2026_sweep.py`、`cn_pead_zz1000_e2e.py`)。

硬要求:**幂等**(ledger 按 exp_id 去重,重跑只补漏)、docstring 自带用法与诚实
n_trials 说明、不放库代码(可复用逻辑进 `src/quant`,脚本只做编排)。
分层纪律由 `tests/data/test_layer_discipline.py` CI 强制(raw 路径只许 data 层碰)。

代码区的两个子目录(2026-08-16 起,qs-6yyk.11;`tests/architecture/test_research_imports_resolve.py`
静态检查 `research/**/*.py` 的每个 `quant.*` import 都能解析,含这两处):

| 目录 | 内容 | 纪律 |
|---|---|---|
| `archive/` | 已出判决、无活跃消费者的 e2e / probe / demo(判决在 ledger,脚本只留可复现性)。进这里的条件:全仓 `rg -w` 只剩历史引用(changelog / tickets 镜像)。不再迭代;要复活就搬回根 | 只进不改;根下零引用且**无判决、无 sibling 产物**的脚本不归档,直接删 |
| `probes/` | 出处脚本:cost_profiles 的实测(`adhoc_measure_*.py` → `market_data/reference/cost_profiles.csv`,`core/cost_model.py` 引用)、qs-3jxz 时间戳探针(`.py` + `.json/.txt` 收据)、baseline 重建 | 被 `src/` / `tests/` docstring 点名 → **不可删**;搬家必须同步引用(探针 `test_qs_6yyk_11` 守着) |

另有若干**带代码的子目录**(同受上面的 import 静态检查):`pods/`(alpha fleet 每个 pod 一个
`pod<ID>_<name>/`,`eval.py` 自包含 + 报告;`_shared/` 为 pod 间共用的取数/事件辅助;
结构按 `fleet/POD_BRIEF.md`)、`strategies/`(qs-6yyk.14 从 `src` 退役的组合策略 zoo,
`REGISTRY` → `run_manifest.py`),以及按战役成组的目录(`crisis/`、`factor_timing_nagel/`、
`scout_labs/` …,有 README 的以其为准)。

`logs/` **不放代码**:它是本地运行产物,`.gitignore` 整体忽略,只有 `logs/README.md`
里的收据白名单被跟踪。

### 数据区(子目录,机器写入)

| 目录 | 内容 | 写入者 | git |
|---|---|---|---|
| `ledger_snapshot.parquet` | 实验判决的**派生单文件快照**。主账(exp_id 一文件,append-only)住在 worktree 之外 `$QUANT_LEDGER`(默认 `~/.quant/ledger`,ADR-0009);旧 `research/ledger/` 已 gitignore | `scripts/refresh_ledger_mirror.py`(battery/sweep 写主账) | **committed**(gitignore 白名单) |
| `ideas/` | 想法漏斗事件日志(ADR-0005):`raw/<idea_id>.json` + `verdicts/` 复审判决 + `reconcile/` 映射,一 idea 一不可变文件 | `quant scout-harvest` / `triage-apply` / `triage-reconcile` | **committed** |
| `insights/` | 每日 Scout 洞见 `YYYY-MM-DD.json`(六档方法论,按标题幂等) | `quant insights` CLI / cloud routine / `post_insight` | **committed** |
| `video_scout/` | 视频源 scout 的采集/分档/蒸馏归档(见其 README) | `quant scout-video` / `video-insights` + agent 蒸馏 | **committed** |
| `catalog/` | 因子目录**实体**快照(`entries.csv`+`meta.json`,不含判决——见下) | `research/export_catalog.py`(需装 `alphas` extra 才全量) | **committed** |
| `vault/` | 因子对象 showcase(quant.vault 的 git 切片) | qlib lab / battery | **committed**(工作对象留 `/artifacts/`,ignored) |
| `fleet/` | alpha fleet 的 PM 章程 `CHARTER.md`、pod 合约 `POD_BRIEF.md`、选题池 `SCOUT.md`、逐 tick 日志 `LOG.md` | chi-mini 上的 `scripts/fleet_tick.sh`(LaunchAgent)及人工 | **committed**(判决仍只进 ledger,日志只写叙事) |
| `paper_track/` | 部署线 reconcile 摘要 + 目标持仓 | paper-track 环 | committed(equity.csv 可再生,ignored) |
| 根下 `*.json` | 种子/候选(`alpha2026_candidates.json`、`alpha_seeds_*.json`) | scout 蒸馏轮 | committed(catalog 自动收录) |
| `logs/`、`data_cache/` | 本地运行产物 | 各脚本 | **不提交**(`logs/README.md` 白名单的几份收据除外) |

**`catalog/` 只存实体,绝不存判决**:因子的公式/tags/出处需要装 `alphas` extra
(ta_cn/ta/tsfresh)才能全量枚举,值得持久化给没装这个 extra 的主机(文档站构建、
某些 web 部署)读;但判决(status/Sharpe)来自 `ledger/`,每天有新 battery 结果入账,
读者必须每次**现读现 join**(`quant.alpha.catalog.load_or_build_entries_table` +
`join_ledger_status`)——把判决焊进快照会让文档站显示几天前的过期结论。

### 文档区(`research/*.md` + `meta/` + `rejected/`)

战役/轮次报告(`factor_catalog_campaign.md`、`alpha_zoo_cn.md`、`alpha2026_report.md`)、
`meta/`(方法反思)、`rejected/`(已证否方向的死亡证明)。**开放票不在 markdown**:
用 `bd ready`;审计镜像 `backlog/tickets.jsonl`(文档站自动渲染看板)。旧
`BACKLOG.md` / `backlog/*.md` 叙事页已于 2026-07-18 退役并 gitignore。文档站从
`docs/` 构建;research 文档以代码路径形式被引用,不进 mkdocs nav。

## 写入纪律(谁能写哪、走 PR 还是直推)

- **数据区 = 可直推 main**(用户裁定 2026-07-09):小文本、幂等、不会破 CI 的机器归档
  (insights JSON、ideas JSON、ledger 快照、种子 JSON)由 routine/脚本直接 commit 到 main——
  带 `git pull --rebase` 重试护栏,绝不 force-push,commit 只含数据区文件。
  cloud routine `daily-scout-insights`(每日 01:30 UTC)即此模式。
- **代码区 + 文档区 = 走 PR**:分支 → CI 全绿 → rebase-merge(线性历史);
  docs-only / research-md-only 的 PR 按 CLAUDE.md 惯例可由发起 agent 自合。
- **二进制不进 git**(parquet 白名单仅 `ledger_snapshot.parquet` 与 `vault/`);大对象留 fornax `~/workspace/zc/quant/artifacts`。
- 多 session 并发:动手前 `git fetch` + `bd ready` / `bd update --claim`;数据区按文件名
  天然不相交(exp_id / 日期一文件),这是允许直推的结构前提。

## 扩充 main 的原则

研究产物尽量落 main(而非留在分支/本地):判决进 ledger、对象进 vault、洞见进
insights、结论进 md——**每一铲都有归档**,任何 session/前端从 main 就能看到全量
研究状态。唯一例外:探索中的半成品轮次(带临时 ledger 的实验分支)按惯例不落 main,
收敛后以判决+报告的形式落。
