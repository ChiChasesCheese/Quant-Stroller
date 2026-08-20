# 代码库收缩计划 2026-08 — 七域并行审计与票据映射

> 2026-08-16 · 审计对象 `origin/main` @ `39737f8c` · 7 个只读审计 agent(data / alpha 栈 / experiment 治理栈 /
> 交易核心 / CLI·web·scout 表面 / 横切 / research 脚本层)。beads epic **`qs-6yyk`**(26 子票)。
> 词汇遵循 `CONTEXT.md` 与 codebase-design(module / interface / depth / seam / adapter);
> 证据纪律遵循 ADR-0012:每条主张带可复现命令,表内 `grade` = PROBED / executed(跑过命令)或 READ(只读代码)。
> **行号锚点会随 main 漂移,以符号名为准。**

## 与既有裁决的关系(不重审)

- **ADR-0010**:`VectorEngine` / `BaseBroker` / `Symbol` / `BookSpec` / `order_state` / `LiveEngine` KEEP;本文不提合并引擎;
  唯一沙盘内动作是删零调用者 `engine_for` 工厂(仍在 `backtest/__init__.py:25`,归 qs-e1nu.10)。
- **ADR-0011**:`periods_per_year` 归 DecisionMoment 落地,不另提。
- **2026-08-07 解耦审计**(`2026-08-07-decoupling-and-modularity-plan.md`):依赖图健康、不再拆包、
  `TYPE_CHECKING`/惰性导入不算耦合;它的轴是「神接口 / 缺失的缝 / 守卫未接线」。**本文的轴是正交的:收缩**——
  删无用、去过度设计、并重复实现、把从未过闸的研究货架请出 `src/`。

## 一句话结论

**src 84,212 LOC 中约 20–24k(≈25%)零生产调用或重复实现;连带 tests ≈10k;research/ 277 脚本 0 断链但 30 个可删/归档。**
符号级死码几乎没有(vulture-80 仅 2 命中)——问题全在**模块级**:整包/整模块建成后没有任何生产入口调用它,
或同一概念在 3–12 处各写一份。prop-shop 标尺下的处方不是重构,而是**删除与降级**:

| 域 | LOC | 零生产调用 / 可删 | 典型 |
| --- | --- | --- | --- |
| data | 23,158 | 61 模块 5,464 零 importer;可删 2.7–3.6k | `data/feed` 整包(零 vendor transport)、4 个 bar store、5 条 alt-data 单适配器 ABC、面板构造 ≈14 入口 |
| alpha 栈 | 13,478 | 64/77 模块 9,822 零 src 消费;可迁 ≈7.3k | 21 个已 REJECT pod 因子模块 3,762、jungle 矿机 1,858(13 行 ledger 全 REJECT)、sit 876、Grinold 287 |
| experiment 治理 | 18,965 | ≈2.7k 无消费者 | 闸单入口成立;外围 8 层包装;alpha_league / research_loop / tracking / review 半数子命令零消费 |
| 交易核心 | 21,829 | ≈6.1k(28%) | 策略 zoo 1,569(第二个策略 ABC 生产子类 0)、positions.py 1,229 零构造点、优化器 zoo ~1,100、ExecutionPolicy/AC 分批 |
| 表面 | ~9k | ≈2.0k(+video 800) | CLI 体 934 行仅 24 行计算(qs-zadr 改窄)、Streamlit 422、scout social/douyin 0 idea、Settings 7 死字段 |
| 横切 | — | dedup | Sharpe 12 处、cummax 9、atomic-write 8、`_utc` 10;`import quant.experiment.ledger` 拉 100 模块 ~1s;5 零消费依赖 |
| research/ | 55,752 | DELETE 10 (1,324) / ARCHIVE 20 (2,632) | 229 根平铺;logs 21 文件违规被跟踪;ledger 无 source_script 列 |

## 2026-08-18 判据修正(用户裁决,覆盖上文「零消费者」口径)

上文审计的「零生产调用」= 静态 importer 计数 + ledger family 字面量 + 生产入口运行时载入探针。用户指出其盲区:
**本仓大量工作由 agent 临场完成——`import` 一个工具模块取结果、不留档代码**,这类用法不会出现在 importer 图里,
静态「零消费者」会把**能力型工具**误判为死代码。据此:

- 收缩/删除的合法理由只有三类:**RETIRED**(ADR/文档判退役、引擎或数据源已死、被另一实现取代)、
  **OUTDATED**(指向已死基础设施、一次性迁移已完成)、**DUPLICATE**(同概念 src 另有一份且数值等价)。
- 「零 importer + 但它是能拿来取结果的工具」= **CAPABILITY**,不删不迁,应在模块地图里登记(见 `docs/architecture/module-map.md`)。
- 迁到 `research/` 也算移出 `quant.*` 命名空间,只对 REJECT 家族 / legacy 策略适用;工具箱(优化器、Grinold、执行策略、面板原语、探针脚本)不迁。
- demo/玩具命令是灰区:默认删,报告单列供翻回。

复核结果:撤回 #682(.7 scout social/douyin)、#691(.15 优化器 zoo);部分回退 #684 / #686 / #687 / #689 / #683 / #685 / #690 / #698 / #696
(恢复项见各 PR body 与 bd 备注);维持 #688 / #692 / #693 / #694 / #695 / #697 / #699。灰区(demo 命令、exit_backtest/xs_exits、
策略 zoo、`data.feed`、`positions.py`)保留删除/迁移但单列。

## 票据映射(epic qs-6yyk)

| 波 | 票 | 内容 | 效力 |
| --- | --- | --- | --- |
| 1 纯删除 | .1 | data 零消费者 7 项(options/reconcile、openbb fundamental、universe_pipeline、gecko/yfinance、r2、ParquetStore、nautilus_bars) | S |
| 1 | .2 | 退役 `quant.data.feed` 整包 | M |
| 1 | .3 | experiment 零消费者(alpha_league、research_loop+CLI、tracking、xref、玩具命令、三模块下沉、两 Protocol) | S |
| 1 | .4 | review 双前门合一 + 删 check_guard/rubric + bd_cli 合并 | S |
| 1 | .5 | scheduler:triage flow、Prefect 1:1 包装、daily.py sma_demo | M |
| 1 | .6 | 表面:Streamlit app、intraday-accumulate、5 scripts、notify 辅助 | S |
| 1 | .7 | scout social/douyin 退休 | S |
| 1 | .8 | Settings 7 死字段 + CN/FORNAX_DATASET 单读口 + env 白名单 | S |
| 1 | .9 | extras 卫生(依赖 .6) | S |
| 1 | .10 | backtest/execution 零调用(policy/AC、costs 5→2、exit_backtest/xs_exits、小件) | S |
| 1 | .11 | research/ 清杂(10 删 / 20 归档 / logs / import 可解析测试) | S |
| 2 迁出 | .12 | 21 pod 因子模块 → research/pods | M |
| 2 | .13 | sit / sentiment / Grinold | S |
| 2 | .14 | 策略 zoo → research/strategies | M |
| 2 | .15 | 优化器 zoo → research/portfolio_lab | M |
| 2 | .16 | PaperOptionsBroker 继承 PaperBroker → 删 positions.py | M |
| 3 去重/收缝 | .17 | 指标去重 max_dd / rank-IC / to_utc / vol_target(依赖 .12 .13) | S |
| 3 | .18 | 横截面算子唯一化(依赖 .12 .17) | S/M |
| 3 | .19 | core.io 原子写 | S |
| 3 | .20 | `__init__` 再导出惰性化(依赖 .3 .15) | M |
| 3 | .21 | 批处理四模块折叠(依赖 .3) | M |
| 3 | .22 | data 缝收缩(alt-data ABC、panel_view、panel 合并、reconcile 诊断) | M |
| 3 | .23 | tests 根级搬家 + research 私有导入 + 零引用符号(依赖 .12 .14) | S |
| 3 | .24 | Nautilus 壳 FeeModel/RiskEngine 对齐 | M |
| 3 | .25 | ledger source_script 列 + podA/D/E 判决入账 | M |
| 裁决 | .26 | 7 项待用户拍板:jungle、factortiming、top_states、video scout、live 层 heartbeat/wallets/broker_exec_client、research/README 扁平规则、Factor ABC 退役 | — |

既有票更新:qs-zadr 改窄(24+60 行下沉 quant.reports)、qs-un46(Sharpe 12 处现值)、qs-zn6a / qs-63hw(数字刷新)、
qs-e1nu.9 / .10、qs-fgat、qs-22e7、qs-lve.14 / .15 / .17(证据追加);qs-bjn / qs-2lk / qs-6kv / qs-g6c defer 至 2026-10-01。

## 执行纪律

一票一 worktree 一 PR;每张删除票先写 `tests/probes/test_<ticket>.py`(现在红:模块可 import / 符号存在;删后绿)+ 阳性对照;
删除前 `rg -w` 复核零引用;涉 CLI 命令的重生 `tests/cli/golden/cli_help.txt`(多票并行时 rebase 后再生一次);
scoped `pytest` + `ruff` + `mypy` 绿;数值去重 atol=0 对齐并公示差异表。

## 全仓 KEEP 清单(天真审计会删、但承重)

`tick/aggregate.py`(R 实现,VectorEngine 用)· `CsvBarStore`(CI 基线唯一后端)· EODHD 家族(历史归档)· `alpha/cn_option_variance`+`deribit_variance`(sell-vol pod 活跃交付物)·
`alpha/providers.py`(唯一 raw→run_queue 缝)· `model/ensemble` + `macro/overlay`(F2 / VRP regime 门)· `test_ledger_integrity` + `check-ledger-charges` + `ledger_sync`(ADR-0009)·
`quant.probes` + `tests/probes/`(ADR-0012)· `experiment/family_aliases` + `experiment/__init__` façade(177 research 脚本)· `execution/protections.py`(daily flow 接了)·
`costs.corwin_schultz/sqrt_impact/realistic_cost_bps` + `RiskGate`(测量管线 / 结构解)· `LiveEngine`+`PaperBroker`+`order_state`(ADR-0010)· `notify.py` 主体 ·
`scripts/resolve_market_configs.py`(CI/pre-push 以 -m 调用)· `us_book_forward_track`/`sellvol_forward_track`/`pod_fleet.sh`(fornax cron 前向线)·
`research/logs/adhoc_measure_*`(cost_profiles.csv 出处)· `fx_value_holdout/robustness`、`stress_correlation`(ledger 复现臂)· `gen_golden_decisions`、`counterfactual_no_gates` ·
`_tradable_seal/_battery_seal/_boot_seal`(importlinter protected)。

---

# 附录:七域审计原始表(agent 报告压缩版)

研究脚本分类全表(277 行 × 33 列):`research/meta/research_classification_20260816.csv`。

# D — data/ 审计（origin/main 2026-08-16）

概览：161 文件 / 23,158 LOC；`_SOURCE_BUILDERS` 6 键；15 个 DataSource 子类 9 个不在注册表；61 模块(5,464 LOC) src+research+scripts 零 importer；16 缝中 7 单/零适配器；audit/reconcile 家族≈3,900 LOC；vulture≥60 150 名 36 仅测试引用；os.environ 直读 8；Settings 6 字段零读者。

| id | kind | target(LOC) | 证据 | risk | effort | 票 | grade |
|---|---|---|---|---|---|---|---|
| D1 | DELETE/DEMOTE | data/feed/ 1,301 + tests 978 | 入站0；FeedTransport 唯一实现 ReplayTransport(测试替身)；LiveEngine 不 import；ADR-0008 归 Nautilus DataClient | med | M | 退役 quant.data.feed | PROBED |
| D2 | DELETE→research | options/reconcile.py 424 | 入站0；qs-cob2 一次性验证 | low | S | 降 research | PROBED |
| D3 | SIMPLIFY | panel_view.py 363(-300) | 自称 not-yet-wired；生产0；panel.py 只回导 _rescale_prices | med | M | 回并 _rescale_prices | PROBED |
| D4 | RETIRE-SEAM | insider/ipo/issuance/trends/sentiment base.py 280(-200) | 各 1 子类；五线均 REJECT | low | M | 折叠 5 个单适配器 ABC | PROBED |
| D5 | DELETE | openbb/fundamental_src+to_fundamentals 238 | 入站0；自述 exploration only | low | S | 删 | PROBED |
| D6 | DELETE | universe_pipeline.py 200 | 仅 research demo | low | S | 降 research | PROBED |
| D7 | DELETE | gecko_src 91 + yfinance_src 80 | 不在注册表；yfinance 与 yahoo_chart 同后端 | low | S–M | 删 | PROBED |
| D8 | DEMOTE→tests | tick/nautilus_bars.py 162 | 仅测试 oracle | low | S | 移 tests | PROBED |
| D9 | MERGE | crypto_panel/sp500_panel/UniversePanel ≈80 | 与 ohlcv_panels 同概念 | low | S | 并入 ohlcv_panels | PROBED |
| D10 | DELETE | storage/parquet_store 42 + --parquet ≈60 | 4 bar store；IntradayStore 已 parquet | low | S | 删 ParquetStore | PROBED |
| D11 | SIMPLIFY | reconcile.py 一次性 adj 诊断 ≈200 | src0 research1-2；_worst/_to_returns 重复 | low | S | 迁 research | READ |
| D12 | ALIGN | `_utc` ×9 ≈45 | core.clock.to_utc 已存在 | low | S | 统一 | PROBED |
| D13 | DELETE | storage/r2_artifacts 82 | 入站0 | low | S | 删 | PROBED |
| D14 | ALIGN | Settings 6 零读者字段 + 8 处 env 直读 ≈30 | binance_*/polygon/tushare/quant_log_level 读者0 | low | S | 收口 | PROBED |
| D15 | KEEP-BUT-ISOLATE | ib_source 482 / archive_health 683 | 归 qs-a1pi/qs-08h7 | — | — | 不立票 | READ |

数字：可删 低 2,700 src (+2,300 test) / 高 3,600 (≈15%)。单/零适配器缝 7。重复簇 6（bar store×4；面板构造≈14 入口；reconcile 6 入口 4 report；_utc×9；宇宙入口 8；tick 聚合 R/N）。
KEEP：tick/aggregate.py(R)；CsvBarStore（CI 基线唯一后端）；EODHD 家族（历史归档）。
# A — alpha/factortiming/sit/model/macro/sentiment 审计

概览：77 文件 13,478 LOC；tests 97 文件 17,317 LOC；13/77 模块被域外 src import（3,656 LOC），64 模块 9,822 LOC 零 src 消费；本地 ledger 478 行 464 REJECT / 14 PASS；vulture≥70 0 条；≥12 参 0 个。

| id | kind | target(LOC) | 证据 | risk | effort | grade |
|---|---|---|---|---|---|---|
| A1 | MOVE-TO-RESEARCH | 21 个 pod 因子模块 3,762（cn_lockup_supply 569/cn_futures_member 502/cn_call_auction 394/earnings_preannouncement×3 676/billboard_flow 214/margin_flow 158/shareholder_count 146/index_reconstitution 133/fundamental_events 120/overnight_execution 360/net_share_issuance 105/ipo_event 93/directional_change 87/intraday 41/expiry_calendar 24） | src 入向 0；仅 research/pods/pod*/eval.py + tests 4,877 LOC；ledger 全 REJECT 或 BATCH_REPORT 7 pod 全 REJECT | probes/test_qs_e1nu_7 需改 import；margin_flow→risk 边消失(利好 e1nu.12) | M | PROBED |
| A2 | MOVE(需拍板) | alpha/top_states 140 + strategy/top_overlay.py | ledger top_* PASS 4 (overlay 轴已退役)；src 入向 0 | 唯一有 PASS 行的可移对象 | S | PROBED |
| A3 | MOVE-TO-RESEARCH | sit/ 876 | src 入向 0；仅 research/sit_reproduction；ledger 3 REJECT；torch 在 src 仅 sit 用；2 条 mypy override | docs 3 处 | S | PROBED |
| A4 | RETIRE-CLI+MOVE(需拍板) | factortiming/ 990 + CLI quant allweather | 包外 src 入向 0；ledger 10 REJECT；val_months 未用；自带 _sharpe ×2 | docs 8 处；用户曾主动合 main | M | PROBED |
| A5 | MERGE | sentiment/ 126 → macro/indicators.py | src 入向 0；4 纯函数；ledger 8 REJECT | 无 | S | PROBED |
| A6 | MERGE | rank-IC ×3（model/combine.rank_ic、experiment/screen.rank_ic、alpha/breadth.information_coefficient）+2 内部 | 数值探针三者逐位相同 0.00804 | 无 | S | PROBED |
| A7 | ALIGN | xs 算子：4 residualizer（features.neutralize≡risk.neutralize_panel maxabs 0.0≡billboard/shareholder）、3 zscore 语义不同（差达 1.55）、cs_rank vs operators.rank 差 1/(n-1)、.rank(axis=1) 内联 18 处 | features.py 定为唯一 | 归宿归 e1nu.12 | S/M | PROBED |
| A8 | SIMPLIFY(需拍板) | jungle/ 1,858 + experiment/jungle_autoloop 223 + scheduler/flows/jungle_autoloop 95 + CLI | ledger aj_* 13 行全 REJECT；autoloop 无 cron/routine 调度；留 dsl/score/zoo ≈540 | docs 23 处、5 test 文件 | M | PROBED |
| A9 | MERGE(并 qs-22e7) | alpha101.py 84 手抄 vs library.load_alpha101 | ta_cn 未装；一份公式两处真相 | — | S | PROBED |
| A10 | MOVE-TO-RESEARCH | Grinold decay/orthogonalize/breadth/forecast 287 | src 入向 0；仅 grinold_pipeline_e2e；无 ledger family | __all__ 缩水 | S | PROBED |
| A11 | SIMPLIFY(L,可缓) | 三种公式方言 formulaic/jungle dsl/library FactorSpec | alpha_queue 三路分派 | 触及 catalog 1,700 行 | L | READ |
| A12 | ALIGN(执行 qs-e1nu.5 裁决) | Factor ABC 家族 229 | 7 子类 src 实例化 0；e1nu.5 已闭建议 RETIRE 待拍板 | 「四个 ABC」docs ~15 页 | S | PROBED |
| A13 | SIMPLIFY | 未用旋钮 TimingConfig.val_months / LOCKED_COLS | 并入 A1/A4 | — | S | PROBED |
备注：strategy/relief_gated_rotation.py ledger 12 REJECT，同类 MOVE 候选。
数字：可下线上界 A1+A3+A4+A5+A8(部分)+A10 ≈ 7,300 src + 6,000 tests。Sharpe 6 处(+factortiming 2)；rank-IC 3+2；residualizer 4；zscore 3；registry 形态 4。
KEEP：cn_option_variance+deribit_variance 1,051（sell-vol pod 活跃交付物）；providers.py 13 DataProvider（唯一 raw→run_queue 缝）；model/ensemble（5 src 消费方 F2）+ macro/overlay（VRP regime 门、唯一 PASS 行）。
# E — experiment/review/docsgov/scheduler/core/probes/reports 审计

概览：18,965 LOC/89 文件。run_experiment/ledger.record/promote/cost_profile 均单入口 ✔。外围 8 层包装 ≈2.7k LOC 其中 ~1.1k 无消费者。docsgov 3 执行点 KEEP；review 2 skill 消费 + 双前门 + 457 LOC 零消费子命令；scheduler = daily.py 1542 + 3 个 1:1 Prefect 包装。vulture≥70 仅 1 条 → 死代码是模块级。

| id | kind | target(LOC) | 证据 | risk | effort | grade |
|---|---|---|---|---|---|---|
| E1 | DELETE | experiment/alpha_league.py 298 + test 206 | 仅 __init__ 再导出；research/scripts 0 | 无 | S | PROBED |
| E2 | DELETE | experiment/research_loop.py 269 + commands.py research-loop 组 ~130 + test 136 | 默认 checkpoint 文件不存在；PhaseRunner 一适配器；无 skill/routine 调用；ADR-0007 需标 superseded；golden help 重生 | low | S | PROBED |
| E3 | DELETE/RETIRE-SEAM | experiment/tracking.py 131 + settings.tracking_backend + test 84 | mlflow/wandb 不在任何 extra；只有 Null sink 可实例化 | 无 | S | PROBED |
| E4 | DELETE | review/check_guard.py 213 + review/rubric.py 244 + 子命令 ~60 + 3 tests 326 | skills/hooks/workflows 零命中；rubric 与 scout/rubric 同名双实现 | 无 | S | PROBED |
| E5 | MERGE | review/commands.py 153 vs review/__main__.py 220 | click 层纯 argv 转发；skill 同时用两条前门 | 改 2 skill 文档 | S | PROBED |
| E6 | MERGE | review/bd_cli.py 53 ≡ core/bd_cli.py 63 | diff 仅 loguru 一行 | 放宽 review 隔离白名单 | S | PROBED |
| E7 | DELETE 或接线 | experiment/xref.py 215 + test 151 | check_xref src 消费者 0；不在 CI/hook | family_aliases 保留 | S | PROBED |
| E8 | MOVE-TO-SCRIPTS | events.py 53 / causal_audit.py 151 / qlib_gate_loop.py 219 | 各仅 1 个 research/script 消费者 | 无 | S | PROBED |
| E9 | DELETE/SIMPLIFY | scheduler/flows/triage.py 105+test 77；alpha_queue.py ~40；jungle_autoloop.py 95 + scheduler/commands.py 106 | triage 消费者 0；Prefect 1:1 包装；routine.md 零 prefect | 保留 quant jungle-autoloop CLI 直调 run_autoloop | M | PROBED |
| E10 | DELETE | daily.py sma_demo 非生产路径 ~170 + default_eodhd_yahoo_fetcher 26 | 文件自标 NON-PROD；papertrack 直走 LiveEngine；EODHD key 死 | 3 测试文件 35 处 demo 用例 | M | READ |
| E11 | DELETE | experiment/commands.py `experiment`(38)+`book`(43) 玩具命令 | 硬编码玩具信号写 ledger family cli_momentum/cli_book | golden help 重生 | S | PROBED |
| E12 | RETIRE-SEAM | DeskProjection / DecayMonitor Protocol 一适配器 | 全仓实现各 1 | 无 | S | PROBED |
| E13 | MERGE | Sharpe ×6 in experiment (capacity/tearsheet/walk_forward/reconcile/market_neutral/overfitting) | 同公式六份；stats.py 已是中心 | atol=0 对齐 | S | PROBED |
| E14 | SIMPLIFY | screen.py 240 + batch_adapt 224 + manifest_batch 135 + battery 304 = 903 | screen_then_batch 消费者 0；GateOutcome vs core.audit.GateResult 双形状 | 外部消费者 4 research 脚本 | M | PROBED |
| E15 | ALIGN | god interfaces 未票 8：promote 17 参/daily_flow 23/screen_pool 15/gate_book 15/idiosyncratic_study 14/gate_vault_factor 13/screen_then_batch 12/run_qlib_gate_loop 12 | 随 E9/E10/E11/E14 降 4 | — | — | PROBED |

qs-zadr 现值：reports/commands.py factor_report 135 LOC 中 104 行逻辑（最重）；experiment/commands.py check_ledger_charges_cmd ~30 行；scheduler jungle_autoloop_cmd ~25 行；review/commands 0 逻辑。
数字：DELETE ≈2,320 + MOVE ≈420 ≈ 2.7k src (14%)，连带 test ≈1.2k。一适配器缝 4。重复簇 7。god interface ≥12 参 10 个。
KEEP：test_ledger_integrity + check-ledger-charges + ledger_sync（ADR-0009）；quant.probes + tests/probes（ADR-0012）；family_aliases + experiment/__init__ façade（177 research 脚本依赖）。
# T — backtest/strategy/execution/broker/portfolio/risk/papertrack 审计

概览：21,829 LOC / 111 文件。生产链只有一条：daily.rebalance_book → LiveEngine.tick → RiskManager/ProtectionManager → BrokerRouter → PaperBroker（run_track 复用）。17 模块 3,461 LOC 生产零调用；+策略 zoo 1,569 + 优化器 ~1,100 ≈ 6,100 (28%)。engine_for 零调用工厂仍在（backtest/__init__.py:25，属 qs-e1nu.10）。

| id | kind | target(LOC) | 证据 | risk | effort | grade |
|---|---|---|---|---|---|---|
| T1 | MOVE-TO-RESEARCH | strategy/portfolio_base + 9 PortfolioStrategy 子类 + grid 1,569 | src_nonstrat=0/cli=0/config=0；ledger 无 family；docs seams.md 自称 legacy | 随迁契约测试 88 | M | PROBED |
| T2 | MOVE-TO-RESEARCH | bb_reversion 201 / overnight_anomaly 114 / relief_gated_rotation 208 / research_adapter 120 | ledger REJECT×1 / ×12；仅 research+tests | 无 | S | PROBED |
| T3 | DELETE | execution/positions.py 1,229 + tests 1,116 | 生产构造 0；与 Nautilus Position/PaperBroker 账本重复；probes qs-7hjy/9f45 引用 PositionState.apply → 先 T4 抽 helper | qs-lve.14 | M | PROBED |
| T4 | MERGE | broker/paper_options.py 659 vs paper.py 343 | 15 方法交集；均价 upsert 三份逐字拷贝 | sellvol forward track / probes | M | PROBED |
| T5 | DELETE | execution/policy 156 + optimal_execution 78 + LiveEngine policy/ac_batch 分支 + ExecutionStyleCost ≈350 + tests 208 | 生产 LiveEngine( 3 处均不传；Nautilus ExecAlgorithm/TWAP 已提供 | 无 | S | PROBED |
| T6 | DELETE | execution/heartbeat 151 + feed/marks 239 + wallets 87 + WalletsConfig | 生产 0；第三条 live 循环形状 | qs-lve.15 在该票裁决 | S | PROBED |
| T7 | SIMPLIFY | backtest/costs.py 5 CostModel 239 → Flat/Panel + cost_profile 工厂 | 三者 allclose True；Panel/Realistic 生产 0 | 无 | S | PROBED |
| T8 | MOVE-TO-RESEARCH | backtest/exit_backtest 130 + xs_exits 157 | ExitBacktest 0 引用；出场三份 | ichiV1_port 改 import | S | PROBED |
| T9 | MOVE-TO-RESEARCH | 优化器 zoo ≈1,100（construction 7 函数 295 / risk/robust 283 / black_litterman 104 / kelly 63 / dynamic_trading 196 / erc_from_cov / timing_luck 127） | src 仅 __init__ 再导出；research 0（timing_luck 2） | 无 | M | PROBED |
| T10 | ALIGN | vol_target ×3 + drawdown_guard ×2 | 同名异签名 | tail 数值对平 | S | READ |
| T11 | ALIGN | Nautilus 壳手算佣金（nautilus_engine/book_engine）不传 fee_model；RiskManager vs RiskEngine 双路径 | 金样 e2e ULP 对平 | M | READ |
| T12 | 裁决 | execution/broker_exec_client 364 + test 326 | 无 node 注册；qs-lve.17 blocked；Alpaca/Deribit 进 Nautilus live 唯一桥 | sell-vol pod | S | PROBED |
| T13 | DELETE | 小件 ≈250：slippage.py 45 / turnover.portfolio_turnover / event_window 122 / sizing 三函数 / live_arming.record_sandbox_smoke_venue / alpaca 未用 import | 各 src=0 | 无 | S | PROBED |
| T14 | SIMPLIFY | Settings 7 字段无人读（binance×3/polygon/tushare/pmdata/quant_log_level） | 与 S8/D14 同 | 无 | S | PROBED |
数字：≥12 参 3；一适配器缝 RiskGate(结构解 KEEP)/CalibrationMonitor/PositionSource/TradableBook；weights→orders 5 处；持仓 upsert 3+1；CostModel 5；风控 2 路径；vol_target 3；出场 3。
KEEP：execution/protections.py（daily flow_protection_manager 接了）；costs 的 corwin_schultz/sqrt_impact/realistic（cost_profile 测量管线）+ RiskGate；LiveEngine+PaperBroker+order_state（ADR-0010，promoted book 唯一执行环）。
# S — CLI/web/app/scout/notify/vault/config/scripts 审计

概览：cli.py 93 行 loader + 10 commands.py 3,551 行 / 43 命令 / 命令体 934 行（echo 432、计算 24 行仅在 experiment/book/factor-report）；CliRunner 15 test 文件 + 1 生产（ClickPhaseRunner）。web 1,713 + frontend 6,704 TS，23 端点全被引用；app/ Streamlit 422 无消费者。scout 3,394：146 判决 17 accept 0 confirmed；social/douyin 0 raw idea。notify 7 活消费者 KEEP；vault KEEP。Settings 23 字段 6 零消费；10 env 变量 21 文件 os.environ 直读。
qs-zadr 现值：probes/test_qs_zadr.py 3 passed 1 XFAIL(strict)（factor_report 仍绕过 reports.factor_lab ~60 行）；"820 行"主张已过时 → 改写为窄票 S4。

| id | kind | target(LOC) | 证据 | risk | effort | grade |
|---|---|---|---|---|---|---|
| S1 | DELETE | app/dashboard.py 422 + test 58 + [app] extra + CI --extra app | 唯一 import 自身；web 23 端点一一对应；4 份文档写 legacy fallback | 改 3 处文档 | S | A |
| S2 | RETIRE-SEAM | scout/social.py 232 + douyin.py 175 + scout-post ~45 + models ~60 + 2 tests 337 ≈510 | raw idea：arxiv 124/github 19/video 3/social 0/douyin 0 | 无 | S | A |
| S3 | RETIRE(待裁决) | video 线 ≈800（video/video_pipeline/video_store/video_digest/2 命令/[video] extra） | 每日 routine 在跑；72 insight 0 ticket；3 raw idea 0 accept | 需先停 scheduled agent | M | B |
| S4 | MOVE-TO-LIB (=qs-zadr 改写) | reports/commands.py factor_report ~60 + experiment/commands experiment 5 + book 12 → quant.reports | 探针 XFAIL；与 momentum_ls_book 同源 | 低 | S | A |
| S5 | MERGE | review/commands.py 153 vs review/__main__.py 220 | click→argv→argparse 双壳；skill 两种入口并用 | 改 skill 两行 | S | A |
| S6 | MERGE | review/bd_cli.py 53 vs core/bd_cli.py 63 | 三同名函数各一份 | 零 | S | A |
| S7 | DELETE | intraday-accumulate 命令 ~20 + data/intraday_accumulate.py 71 + test 79 | 0 文档 0 测试；EODHD 1m 源已死 | 无 | S | A/B |
| S8 | SIMPLIFY | Settings 6 零消费字段 + .env.example | 全零命中 | 无 | S | A |
| S9 | ALIGN | 21 文件 25 处 os.environ 直读 10 变量 | 数据面根 4 个 + QUANT_LEDGER 不在 Settings | lru_cache 与 fornax env 覆盖打架 → 只登记/白名单 | M | A |
| S10 | =qs-e1nu.9 | scoreboard --ledger default research/ledger 不存在 | 仍有效 | — | S | A |
| S11 | DELETE | scripts: ingest_top_crypto 73 / migrate_ledger 106 / seed_crypto_options_tickets.sh 120 / seed_sentiment_data 64 / video_harvest_batch.sh 41 = 404 | 0 命中 | 无 | S | A |
| S12 | SIMPLIFY | notify data_quality_alert/build_notify_manager/DEFAULT_EXPERIMENT_ALERT_PATH ~35 + research/notify_demo.py 195 | src 零消费 | 无 | S | A |
| S13 | 更新 qs-zn6a | 17 accept 判决 12/13 bd id 不存在；ticket_id 存 bd stdout 原文；hold 5 份（qs-63hw 说 3） | 不新开票 | — | S | A |
| S14 | defer 四票 | qs-bjn/qs-2lk/qs-6kv/qs-g6c 新增 scout 源 | 5 源 0 confirmed | — | — | B |
| S15 | SIMPLIFY | ClickPhaseRunner 生产用 CliRunner 自调 CLI | 唯一 src 内 CliRunner；顺带解 qs-fgat | 不动接口 | M | B |
数字：可删 ≈2,000（+video 800）；Settings 死字段 6/23；env 直读 10 名 25 处 21 文件；无引用 CLI 2；无测试 CLI 13；无引用 scripts 8；未用 API 端点 0/23。
KEEP：notify.py 主体；scripts/resolve_market_configs.py（CI/pre-push golden 闸，以 -m 调用）；us_book_forward_track/sellvol_forward_track/pod_fleet.sh（fornax cron/tmux 前向线，应在 routine.md 补归属）；data-health；vault.save_book/list_books。
# X — 横切审计

概览：479 模块 84,212 LOC；5,475 tests 0 collect error；research 256/277 import quant。公共 API=core.symbols(65)/config(40)/data.base(22)/core.types(22)/experiment.ledger(18)/core.clock(18)/harness(120 research)。vulture-80 2；vulture-60 过滤后 ≈10 真死符号 ≈130 LOC。模块级：62 仅测试可达 9,219 LOC 名义（≈4k 真未接线）。os.environ 25 处/21 文件。radon D+ 23；F 2（cn_option_variance.simulate CC56、harness.precompute CC50）；MI 最低 daily.py 18.7。

| id | kind | target | 证据 | effort | grade |
|---|---|---|---|---|---|
| X1 | (qs-un46 证据) | Sharpe 12 处：backtest/metrics + capacity/gates/reconcile/tearsheet/walk_forward/overfitting×2/market_neutral/factortiming.timing/portfolio.sleeves/timing_luck；ddof 0 vs 1 语义分叉 | — | — | A |
| X2 | DEDUP-UTIL | max drawdown cummax 9 处/6 文件 + trades._equity_drawdown → backtest.metrics | S | B |
| X3 | DELETE | review/bd_cli.py 53 ≡ core/bd_cli.py | S | A |
| X4 | SIMPLIFY | experiment/__init__ 77 名再导出（import ledger 拉 100 模块 0.85–1.09s）；portfolio 62/data.feed 30/data.options 15/data.factors 17/alpha.jungle 33；包级 vs 子模块导入 experiment 7:664 | M | A |
| X5 | DELETE | strategy/grid.py 96 GridStrategy 全仓 0 引用（GridEngine 已退役） | S | A |
| X6 | SIMPLIFY | 策略货架 8 模块 1,223 LOC（dual_momentum/v2/cs_momentum/momentum_tilted_rp/topk_momentum_rp/trend_following/overnight_anomaly/event_window + research_adapter 120）唯一 src 外导入者=契约测试；backtest CLI 只认 sma_crossover；0 research 导入 | M | B |
| X7 | DROP-DEP | python-dotenv/quantstats/lightgbm/xgboost/redis 0 import；matplotlib/sklearn 仅 research；nautilus/ib extra 空壳 | S | A |
| X8 | ALIGN | CN_DATASET/FORNAX_DATASET 各 3 处重复解析（cn_ashare 正典；crossasset.py:30 模块级 import 时读） | S | A |
| X9 | DEDUP-UTIL | atomic write os.replace 8 处/6 文件 + jsonl 读 3 → core.io | S | B |
| X10 | DEDUP-UTIL | replay_decisions._to_utc ≡ core.clock.to_utc；裸时钟 61 处/40 文件 | S | A/B |
| X11 | ALIGN | tests 根级 20 个 tests/test_*.py 违反镜像规则 | S | A |
| X12 | SIMPLIFY | live 层建好未接线：execution/positions.py 1229 + heartbeat 151 + feed/marks 239 + feed/replay 180 ≈1.8k，生产 0 构造点，docs 标 ✅ | M | A |
| X13 | DELETE | 9 个零引用符号 ≈45 LOC | S | A |
| X14 | 报 | 复杂度热点 | — | A |
| X15 | ALIGN | research 私有导入 7 处（_month_start×3/_yahoo_code×2/_run_grid/_truncate_at_discontinuity） | S | A |
仅测试可达实体清单（选）：positions 1229、options/reconcile 424、broker_exec_client 364、jungle/mcts 339、alpha_league 298、risk/robust 283、feed/marks 239、ledger_sync 237(KEEP)、social 232、incubation_feed 223、xref 215、dual_momentum_v2 207、dynamic_trading 196、crypto_universe 188、topk_momentum_rp 182、momentum_tilted_rp 181、feed/replay 180、douyin 175、dual_momentum 174、openbb/fundamental_src 172、nautilus_bars 162、heartbeat 151、openbb/source 130、risk/transient 129、trend_following 123、event_window 122、cs_momentum 120、research_adapter 120、overnight_anomaly 114、eodhd_indicator_src 105、black_litterman 104、shadow 99、overnight 98、decay 94、gecko 91、yfinance 80、r2_artifacts 82、recorded 83、price_vol 76、kelly 63。
Dedup：Sharpe 12；max dd ≥7；annualized turnover 3(+2)；rolling beta 4；zscore 4；to_utc/now；atomic write 8+3；bd CLI 2；fingerprint 4（不合并）；periods_per_year 5（ADR-0011）。
KEEP：app/dashboard（路径字符串可达；但 S1 判 DELETE—需裁决）；docsgov/__main__（ci.yml）+ probes.py（pre-push）；_tradable_seal/_battery_seal/_boot_seal（importlinter protected）；FastAPI/click/pydantic/Nautilus 回调假阳性。
# R — research/ 脚本层审计

概览：277 py 55,752 LOC；229 根平铺（39,274）；BROKEN 0（568/568 executed probe）；零引用 38；无强引用 65（33 靠 ledger family 字面量保住）；主账 ~/.quant/ledger 478 行，镜像 research/ledger_snapshot.parquet 449 行 无脚本路径列。判决：KEEP 244 (50,420) / ARCHIVE 20 (2,632) / DELETE 10 (1,324) / NEEDS-HUMAN 3 (1,376)。年龄闸：全部 ≥06-27，无 >60 天。CSV: /Users/chizhang/.claude/jobs/1e000447/tmp/research_classification.csv

DELETE 10：pm_probe_favorite 223 / pm_probe_reversal 170 / pm_probe_sweep 266 / zz1000_positions 61 / dryrun_us_momentum 121 / xsource_funding_reconcile 119 / causal_audit_demo 81 / risk_gateway_demo 129 / xs_exit_overlay_probe 112 / scoreboard_e2e 42。
ARCHIVE 20：cn_factors_refined_e2e / cn_pead_event_e2e / cn_pead_variants_e2e / cn_zoo_battery_e2e / cot_positioning_e2e / crisis_cost_stress_e2e / dsr_breakeven_e2e / fx_carry_xs_e2e / liquidity_filter_e2e / pbo_e2e / regime_e2e / risk_free_e2e / realistic_cost_demo / f1f5_full_market_report / qs_84th_book_drill / data_inventory_gate_capacity / ib_probe_round2 / round3_futures / round3b_futures / ib_live_node_smoke。
非 py 杂物：worktree_ledger_leftovers_20260704.tar.gz（10 孤儿判决先补主账再删）；aj_*.json ×5 DELETE；freqtrade_parity_iterations.md/intraday_momentum.md 归位；research/logs 21 个被跟踪文件（README 说不提交）。
MOVE：README 明文「扁平」→ 需先改 README；按前缀分组 paper_track 8/probes 15/framework_e2e 20/battery 15/cn 17/fx 9/sleeves 29/留根 86。

| id | kind | target | effort | grade |
|---|---|---|---|---|
| R1 | clutter | 10 DELETE + 5 aj json + tar.gz | S | executed |
| R2 | clutter | 20 ARCHIVE → research/archive | S | executed |
| R3 | 布局 | 修 README 分区规则 + 搬 113 脚本 | M | grep |
| R4 | 数据区违规 | research/logs 被跟踪 21 文件 | S | executed |
| R5 | 可追溯 | ledger 加 source_script 列并回填 478 行 | M | executed |
| R6 | pod 未入账 | podA/D/E family 主账 n=0 | S | executed |
| R7 | CLI 重复 | scoreboard_e2e ↔ quant scoreboard（默认根 research/ledger 空 = qs-e1nu.9） | S | — |
| R8 | 断链保险 | tests/architecture/test_research_imports_resolve.py | S | executed |
| R9 | 后缀 | round2/3/3b/refined/v2 7 个 | S | grep |
| R10 | 文档区 | 2 零引用 md + tests 6 处 backlog/risk.md 幽灵引用 | S | executed |
KEEP：logs/adhoc_measure_*（cost_profiles.csv 出处，core/cost_model 引用）；fx_value_holdout/robustness、stress_correlation（ledger 复现臂）；gen_golden_decisions（golden 再生入口）、counterfactual_no_gates（tests 引用）。
