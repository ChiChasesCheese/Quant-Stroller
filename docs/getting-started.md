# 快速开始

装环境 → 跑测试 → 拉数据 → 回测 → 跑一个带闸门的实验。全程 `uv`,不用 `pip`、不用手建 venv。

## 1. 装 + 自检

```bash
uv sync --extra dev --extra backtest --extra scheduler --extra nautilus   # 加 --extra ta 跑 freqtrade 策略
uv run pytest -q          # 全量 ~3min,看到 "xxx passed";日常跑 scoped 包(见 tests/README.md)
uv run ruff check . && uv run mypy src                              # 规范 + 严格类型
```

## 2. 数据(cache-first)

```bash
uv run quant ingest -s us.stock.AAPL --start 2020-01-01            # 美股
uv run quant ingest -s crypto.spot.BTC/USD --start 2020-01-01 --exchange coinbase   # 加密走 CCXT opt-in(okx 在当前 ccxt 有 keysort bug,勿用)
uv run quant symbols                                               # 本地有哪些
uv run quant show -s us.stock.AAPL -n 20                           # 看 K 线
```

**数据供给是自动的**:fornax 上 raw store 是唯一事实来源(US/FX/crypto 由 EODHD 归档器自动维护,CN 由 jqdata 维护);us/fx/crypto 的默认源是 `RawSource`,离开 fornax 会抛 `RawUnavailableError`(不静默回落到 vendor),所以离开 fornax 时 `us.stock` 的 `ingest` 会直接报错 —— CLI 上它没有 opt-in 源(`--exchange` 只管 crypto),美股请改用基线缓存;crypto 可像上面那样显式 `--exchange <venue>` 走 CCXT。离线/CI 基线由 `ensure_remote_baseline()`(`quant.data.provision`,需 `EODHD_API_KEY`)增量供给 gitignored `.baseline_cache/`,`CsvBarStore()` 默认就读它,多数任务不用自己 ingest。`quant ingest` 日线只落 DuckDB(旧 `--parquet` 归档开关已于 qs-6yyk.1 移除;日内 `-t 1m` 走 `IntradayStore` parquet)。详见 [当前架构与数据流](architecture/data-flow.md)。

## 3. 回测(执行保真闸)

```bash
uv run quant backtest -s us.stock.AAPL --fast 20 --slow 50        # 快慢均线,走 NautilusEngine
```

打印 Sharpe / 回撤 / CAGR。默认走 `NautilusEngine`(真实撮合/滑点/佣金);`nautilus_trader` 已是核心硬依赖([ADR-0010](adr/0010-nautilus-as-hard-dependency-retire-parallel-abstractions.md)),`--extra nautilus` 只是保留的空壳。指标读不懂 → [绩效指标大全](reference/backtest-metrics.md)。

## 4. 带闸门的实验(正经研究入口)

`quant backtest` 是简单入口。**严谨研究走 `run_experiment`**——自动跑前瞻检测 / 数据质量 / Deflated Sharpe / 拥挤度,给 PASS/REJECT 判决并落 ledger:

```bash
uv run quant scoreboard                        # 看历史实验的诚实判决记录
uv run quant check-ledger-charges              # 有没有搜索没进 canonical / pod 判决追不到 ledger
uv run quant allweather                        # 全天候因子择时书:OOS 证据 + λ 风控仪表盘 + 目标权重
uv run quant factor-report --fit gls           # Citadel 风险层 F1-F5(--ensemble 加 F2 混合)
uv run python research/benchmark_e2e.py         # 一个端到端实验示例
```

`scoreboard` 不带 `--ledger` 时读**这台机器实际拥有的那个 ledger**,按序回落:canonical
(`$QUANT_LEDGER`)→ git 快照(云端/CI 的情形:有仓库没 `~/`)→ ADR-0009 迁移前的仓内目录。
此前默认写死 `research/ledger` —— 那个目录 ADR-0009 已经搬出工作树,于是干净 checkout 上
它答「No experiments」,而 `GET /api/reports/scoreboard` 读同一份数据却报出真实 family 数:
同一个事实,两个接口,两个答案(qs-e1nu.9)。显式传 `--ledger` 仍然优先。

怎么写自己的实验 → [跑一个实验](guides/run-an-experiment.md);为什么需要这些闸门 → [为什么回测会撒谎](concepts/why-backtests-lie.md)。

记分板上会看到两样只存在于**投影**里、日志里永远没有的东西(qs-e1nu.23):`arm` 列说明榜首那一行是
申报过的候选(`strategy`)、对照(`control`),还是**没有申报**(`undeclared`);`verdict` 读作
`UNDECLARED` 表示这个方向一行可判决的候选都没有 —— 行仍然留在榜上、`n_runs` / `cum_trials` 一分不少
(工作发生过就得算多重检验的 N),但它的 `sharpe` / `verdict` 等**陈述结果**的列一律不呈现。

## 5. 研究控制台(主界面)

```bash
uv sync --extra web
uv run uvicorn quant.web.app:app --port 8000   # 后端:8000(/api/reports/* + /api/data/* + /api/docs)
cd frontend && npm install && npm run dev       # 前端:5173,代理 /api -> :8000
```

React + FastAPI 报表页——**研究台中栏**(`/reports/desk`:DecayReport + 24h 健康条 + ReportCard)
/ 行情回测与数据健康 / 因子风险实验室 / 因子库 / Scout 洞见(只读,建票走 agent/CLI)/ 信号集成优化器 /
研究记分板 / 宏观层 / 全球流动性 / 研究结论 / 更新日志 + 数据工作台(Perspective)/K 线(klinecharts)/架构页,全部离线跑在
本地基线缓存上。Web 是唯一的研究看板(迁移前的 Streamlit legacy 备用界面已在 qs-6yyk.6 删除)。

## 命令速查

```bash
uv run pytest -k ingest              # 关键字过滤
uv run ruff format .                 # 自动格式化(ruff 就是格式化器,不是 black)
uv run pytest -m baseline_data              # 供给/刷新基线缓存(需 EODHD_API_KEY)
uv run quant macro                   # 宏观数据目录 + 覆盖(--root 的相对路径锚在**仓根**、不随 cwd,qs-e1nu.31)
uv run quant macro-ingest -s UST3M --start 2004-01-01  # 单序列 cache-first 补数;同样仓根锚定,且这条是**写**路径
uv run quant macroflow refresh       # 全球流动性轴(Fed 净流动性/四国 M2/SOFR-IORB/稳定币/预测市场)补数
uv run quant macroflow train         # CPCV 体检(ridge/pcr/pls/LightGBM/MLP,路径分布+PBO);--protocol yearly 为旧对照
uv run quant macroflow report        # → research/macroflow/report.md
uv run quant openbb probe --snapshot path/to/providers.json  # OpenBB 发现面(离线);SDK 隔离安装见 deep/openbb-integration
uv run quant scout --json            # 实时抓 arXiv q-fin + GitHub 灵感
uv run quant scout-harvest           # 抓取 → raw idea 事件日志(content-hash 幂等,ADR-0005)
uv run quant scout-harvest --include-video  # 同上 + 视频 discovery(catalog 新增 only → triage;逐频道先落 raw 再推进去重,崩溃可重采不丢)
uv run quant triage-queue --json     # 未复审想法队列(给 agent 按 rubric 复审;默认即 JSON,`--text` 出人类可读)
uv run quant triage-run              # 定时:queue→rubric→apply(actor=scout-triage:<reviewer>)
uv run quant triage-apply --idea-id ID --decision accept --priority 1 --module strategy-research --title "…"  # 判决→bd 票(带优先级)/reject 归档
uv run quant triage-reconcile --json # 回灌曾落 legacy .md fallback 的 accept verdict → bd 票
uv run quant jungle-autoloop --dry-run  # Jungle 无人值守一轮:proposer→run_queue→REJECT 变异再提(dry-run 只规划不落账;CLI 直调 run_autoloop,qs-6yyk.5 起无 Prefect flow 中间层)
uv run quant jungle-autoloop --n-jobs 8   # 同一条判决路径,只把 run_queue 换成 8 个 loky 进程(默认 1=串行);
                                           # qs-u201 起对同 family 批次也安全并行(账本计费段永远串行、按队列序执行)
uv run python -m quant.review sync --pr N --json   # 拉取 Bugbot/人类/CI 评审 → inbox + ActionPlan
uv run python -m quant.review merge-gate --pr N --json  # 本仓 CI 绿即可合并(Bugbot 永不挡)
uv run python -m quant.review rubric --changed-file src/quant/<pkg>/foo.py --json  # 新模块结构闸
uv run python -m quant.review check-guard --pr N --timeout-minutes 10 --json  # 预期 check-suite 超时未出现则告警
uv run quant warehouse-report --inventory <inv.json> --cross-validation <xval.json>  # 状态页 + 交叉验证节
uv run quant data-contracts --json   # 数据契约目录(每个数据集的 schema/coverage/PIT/freshness)
uv run quant eodhd-health --root <archive-root> [--apply-repairs]  # 归档健康审计+幂等修复(cron)
uv run quant replay-decisions --book us_diversified --against golden  # 决策序列 replay vs golden(qs-x8s7,重构前后行为一致性证据;分歧非零退出)
uv run quant shadow-diff --shadow shadow.jsonl --replay replay.jsonl  # shadow 并跑 vs 离线 replay 分歧率报告(qs-x7u0,人读,不退出非零)
uv run quant kill                    # 独立 kill switch:撤所有已配置 broker 的挂单(cancel-only 默认)
uv run quant kill --flatten --yes    # 撤单后平掉所有持仓(reduce-only 市价单,需 --yes 二次确认)
uv run quant kill --flatten --yes --trade-db-path book_trades.db  # 平仓单落 TradeDB,book="kill"(qs-offm,审计可追溯)
```

`scout-harvest → triage-queue → triage-run/triage-apply` 是 scout 想法漏斗(ADR-0005):raw idea 事件日志 →
agent/rubric 复审 → accept 建 bd 票(优先级由判决判定)/ reject 留痕归档。`triage-reconcile` 只处理
历史 `.md` fallback accept,写独立 sidecar,不改 write-once verdict。定时由 scheduled cloud
agent routine 跑(见 ADR-0005),把原来 agent 手动的"蒸馏+落地"固化成确定性轨道 + agent 判断。

`review-sync → review-merge-gate → (有 findings 则修) → squash-merge` 是 Cloud Review 闭环:
**合并只看本仓 CI**;Bugbot 额度用尽时其他 agent 照常合并。详见
[Cloud Review 闭环](guides/cloud-review-loop.md)。

下一步:工程读 [给工程师](engineer/index.md);研究读 [给量化研究](quant/index.md)。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [首页](index.md) |
| 下游 | [0 · 工程师入职](engineer/index.md) · [跑一个实验](guides/run-an-experiment.md) |
| 同域 | [能力速查](reference/capabilities.md) · [for-agents](for-agents.md) |
| ADR / concepts / deep | [架构概念版](concepts/architecture-and-data-flow.md) · [交易 101](concepts/trading-101.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [验证方法论](reference/validation-methodology.md)
- **源码入口:** `uv run quant --help`;[`cli.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/cli.py) 只是加载器,每条命令住在拥有它的包的 `commands.py` 里(qs-e1nu.11)
- **外部:** uv 文档;本仓一律 `uv run`,禁裸 pip
