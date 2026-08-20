# 更新日志 (Changelog)

这一页是本框架的**单一事实来源变更记录**,面向研究者、工程师与未来的 AI agent:每次有能力
边界变化(新数据层、新闸门、新 alpha 品类、重大修复)时在此登记,并**链到对应的深度页/概念页**,
不重复正文。格式借鉴 [Keep a Changelog](https://keepachangelog.com):按发布日期倒序,条目分
**新增 / 变更 / 修复**;每条一句话说清"改了什么、为什么重要、去哪读细节"。

维护约定(**机器强制,不再靠自觉**;qs-t2s2 起改成碎片目录,**不再直接编辑本页**):**任何
改动 `src/quant/**/*.py` 的 PR,必须在同一 PR 新增一个 `changelog.d/<ticket-or-#PR>.md` 碎片
文件**(模板见 `changelog.d/_template.md`),新增条目须带 **PR link(`#NNN`)+ bullet 列改动**
——否则 `quant.docsgov.changelog` 硬闸让 `docsgov all` FAIL、CI 置红(2026-07-14 起硬闸,
qs-t2s2 改判据为"碎片而非本页")。旧版本(2026-07-14~2026-07-28)要求直接在本页顶部插入条
目——单文件顶部插入天生是并行开发的串行点(同时开的 PR 全部互碰同一行,一合入就集体
DIRTY),碎片目录让每个 PR 各写各的新文件,结构上零冲突。条目分 **新增 / 变更 / 修复**,
每条一句话说清"改了什么、为什么重要、去哪读细节",可追溯(链深度页 / `research/backlog` / ledger /
`#NNN`)。碎片发布时由 `scripts/changelog_compile.sh`(手动运行,产出一个 docs-only PR)按
条目日期倒序聚合进本页、并删除已聚合的碎片——本页仍是唯一事实来源产物,只是编辑现场换到了
`changelog.d/`。研究结论(哪些 alpha 活/死)不进这里——那是 [研究总账](research-log.md) 的
职责(仍走软 advisory),本页只记**能力与基础设施**的演进。

---

## 2026-08-19 · experiment 收缩再收窄:只剩三模块下沉 + 两 Protocol 收回(qs-6yyk.3,#686)

- **收窄理由(2026-08-18/19 用户判据,两轮)**:静态「0 importer」≠ 没用——agent 会临时 import
  工具模块、不留代码痕迹;shrink 只准删 RETIRED / OUTDATED / DUPLICATE,能力型模块不删不迁。
  原提交把 `alpha_league` / `research_loop`+CLI 组 / `tracking` / `xref` 当零消费者删掉,
  第一轮已恢复四者。第二轮进一步发现:CLI `quant experiment` / `quant book` 也不是灰区
  demo——`research_loop` 的 `gate` 相位就硬编码接在 `quant experiment` 上
  (`DEFAULT_PHASE_CLI["gate"]`),两条命令是 research-loop 的**真实消费者**,删了它们等于
  砍断 research_loop 唯一能自动前进(非 HITL)的相位。**两条命令也恢复**,`DEFAULT_PHASE_CLI`
  与 ADR-0007 相应备注一并复原到 `origin/main` 原样。
- 全部恢复项均与 `origin/main` **逐字节一致**:`alpha_league.py` / `research_loop.py`
  (含 `ClickPhaseRunner`)/ `tracking.py` / `xref.py` / `commands.py` 的
  `experiment`/`book`/`research-loop` 三条命令组,各自测试(含
  `tests/cli/test_cli.py` 的 3 条 e2e/synthetic 用例、`tests/experiment/test_tracking_sink.py`)、
  `experiment/__init__` 再导出、`tests/integration/test_public_api.py` pin、
  `tests/LAYOUT.tsv` 行、相关 docs 段落(ADR-0007、`CONTEXT.md`、`alpha-league.md`、
  `hf-ai-gap-plan.md`、`experiment-framework.md` tracking 小节、`06-design-patterns.md`
  Null Object 表、`for-agents.md`、`getting-started.md`、`citadel-framework-prd.md`、
  `capabilities.md`)、`family_aliases.registered_alias_pairs`。
  探针 `tests/probes/test_qs_6yyk_3.py` 四模块 + 三命令全翻阳性对照。
- **本票现在唯一站得住的变更**(真正符合 RETIRED/OUTDATED/DUPLICATE 或纯移动语义,均保留):
  - `events.py` → `research/events.py`、`causal_audit.py` → `research/causal_audit.py`、
    `qlib_gate_loop.py` → `scripts/qlib_gate_loop_lib.py`(跟唯一消费者走,不是删除)。
  - `DeskProjection` / `DecayMonitor` 两个单实现 Protocol 收回成具体类
    (`FileDeskProjection` / `DefaultDecayMonitor`)。
- CLI help golden 恢复到 `origin/main` 原样:根条目 38、screen 44(与第一轮收窄的中间态
  36/42 相比,`experiment`/`book` 回归后再涨 2/2,数值与 main 完全重合)。

## 2026-08-18 · A股基本面因子源进 catalog:填补「2271 个因子全是价量」的空白(qs-v6mg / qs-2ry9,#703)

- **新增**:`quant.alpha.fundamental_cn` + `fundamental_cn_specs` —— **73 个 A 股基本面因子、
  9 个会计维度**(Value 13 / Quality 10 / Profitability 9 / Investment 9 / ProfitGrowth 7 /
  LowLeverage 7 / DebtIssuance 7 / Accruals 6 / Size 4),接进 `catalog.build_entries()`,
  origin=`fundamental_cn`,是 catalog 九个 origin 之外**第一个非价量源**。family 按 cluster
  分而非一个大桶 —— 同一 family 会让未来每次基本面实验继承整块 trial 历史,正是 `tabat_cn`
  从 154 累到 2310 的那个效应。(#703)
- **新增**:`CnFundamentalPanels` 一次性吃掉全部 PIT 复杂度(pubDate asof 而非 statDate、
  年初至今累计转单季、TTM min_periods=4、550 天陈旧剔除),73 个因子体因此退化成一行比值。
  PIT 是唯一能悄悄毁掉研究的环节,所以它只存在于一个有测试的地方。12 个测试各钉一种真实
  错法:用未发布的数字 / 把累计当单季 / 三季度冒充 TTM / 跨缺口做差 / 死公司永远沿用最后
  一份报表 / 重述改写历史。(#703)
- **新增**:`cn_ashare` 补三个数据轴 `fin_income` / `fin_balance` / `fin_cashflow`。(#703)
- **实测(fornax 真实 jqdata,181 月 × 4933 codes)**:73/73 算出、0 skipped、覆盖率多数
  >99%;|t|>2 的 27/73。最强两个是本次新增的「增速差」构造 —— `inv_gr_sale`(存货增速−营收
  增速,t=**−5.74**)与 `ar_gr_sale`(应收增速−营收增速,t=**−5.54**),压货与虚增收入的经典
  检测,把 Accruals 维度的 |t| 中位从 1.01 提到 1.90。**归档的真正理由是正交性**:跨组
  (基本面×价量)|ρ| 中位 **0.038** vs 基本面组内 0.097。(#703)
- **裁决(qs-2ry9,REJECT)**:设计跑前写死在票上、事后未改(全量不做 IC 预筛、等权、
  grid=1、不做个股空头)。charge=**1**,n=181 月时 DSR 门槛 benchmark_SR 仅 **0.134**,
  而 45bps 下 Sharpe 只有 +0.08、dsr_prob 0.54 —— 连这个极低门槛都够不着。
  **qs-ijga 那条铁律的第三次验证:记账修正不造 alpha。** 这批因子的价值在组合构建
  (风险暴露维度、其他 sleeve 的中性化、与价量联合建模的输入),不在自己单独跑 sleeve。(#703)
- **修复(自查,如实记录)**:第一版合成器直接平均 raw rank、**未对齐因子方向**,而这个块
  混着经济符号相反的因子(`ebit_ev` IC +0.036 vs `inv_gr_sale` −0.018),等权让它们抵消、
  多数符号决定整本书方向 → 负 Sharpe。那是坏的合成器而非关于因子的证据。PIT expanding IC
  定向值 +0.12 Sharpe,IC 加权再值 +0.12;两步都用因果 expanding IC、无可调超参,charge 仍为 1。(#703)

## 2026-08-18 · ledger 加 source_script 列,script↔判决关联不再只靠字面量反查(qs-6yyk.25,#699)

- **新增**:`run_experiment` 现在把调用方脚本自动写进 ledger 行的 `source_script`
  (`__main__.__file__`/`sys.argv[0]` 相对仓根解析,解不出或不在仓内时为 `None`)。此前
  ledger 68 列里没有任何一列记录「这行是哪个脚本产出的」——反查只能靠 `exp_id`/`family`
  字面量在 `research/**/*.py` 里 grep,一次清杂审计的 33 个脚本仅靠这条脆弱链路才保住
  attribution。段 B `finish_experiment` 新增可选形参 `source_script=`(schema-tolerant,
  老行读 `NULL`);只有 `run_experiment` 自动填,直接调用 `finish_experiment` 的批跑路径
  (`alpha_queue.run_queue`)默认 `None`,除非显式传入。
- **回填**:一次性脚本 `scripts/backfill_ledger_source_script.py` —— AST 解析
  `research/**/*.py`,把每行的 `family`(优先)/`exp_id` 与脚本实际写出的字面量匹配,唯一
  命中才填,同一字面量出现在 >1 个脚本(如 `cn_ew_bench` 这类跨 pod 共享的基准 family)标
  ambiguous 留空。**只跑在 in-repo 镜像上**(`research/ledger_snapshot.parquet`):449 行
  存量里 251 填上、36 歧义、162 未匹配。canonical ledger(`~/.quant/ledger`,worktree 外)
  未动——脚本 docstring 里留了给 operator 的一行回填命令。
- **审计(part B,facts only)**:`tests/experiment/test_pod_verdicts_reach_the_ledger.py` 新增
  一套独立判据 —— AST 解析每个 `research/pods/pod*/eval.py` 实际写出的 `family=` 字面量,
  对**committed mirror**逐个断言(区别于既有 `pod_verdicts_without_ledger`:那条读 JSON
  payload、对 `readable_ledger()`——开发机上优先 canonical——断言)。17 个 (pod, family) 对
  当前追不到 mirror,标 `pytest.mark.xfail(strict=True)`:podA(`cn_vrp_overlay`)、
  podD(`margin_flow_long`/`margin_flow_ls`/`margin_flow_naked_long`)、
  podE(`billboard_flow`)、podF(`earnings_preannouncement`/`cn_ew_bench`)、
  podF2(`earnings_preannounce_neutral`/`cn_ew_bench`)、
  podI(`cn_lockup_supply`/`cn_ew_bench`)、podJ(`cn_call_auction`/`cn_ew_bench`)、
  podK(`cn_futures_member`/`cn_fut_tsmom_control`)、podL(`earnings_preannounce_neutral`/
  `cn_ew_bench`)。两套判据在 podG 上分歧(`shareholder_count` 在这套字面量判据下已入账,
  旧的 JSON 判据仍视为未计费)——如实记录,不在本票调和,归 qs-pfpf 的白名单。
- **探针**:`tests/probes/test_qs_6yyk_25.py`(ADR-0012),同 PR 内先红后绿,无 xfail
  (task 票收尾探针,往后当永久回归守卫)。

## 2026-08-18 · 17 个已 REJECT 的 pod 因子模块迁出 src/quant/alpha(qs-6yyk.12,#698)

- **变更**:`cn_lockup_supply`/`cn_futures_member`/`cn_call_auction`/
  `earnings_preannouncement{,_v2,_tail}`/`billboard_flow`/`margin_flow`/
  `shareholder_count`/`index_reconstitution`/`fundamental_events`/
  `overnight_execution`/`net_share_issuance`/`ipo_event`/`directional_change`/
  `intraday`/`expiry_calendar`(~3.7k LOC)从 `src/quant/alpha` 迁到
  `research/pods/<pod>/`(无单一 pod 归属的落 `research/pods/_shared/`)。审计
  A1(AST 入向普查)确认这 17 个模块在 `src` 里零消费者——唯一的消费方是各自
  pod 的 `eval.py` 和它们自己的 tests,且每一个都已在 ledger /
  `research/pods/BATCH_REPORT.md` 判过 REJECT。纯代码搬家,无因子逻辑/成本
  模型/闸门改动;未用旋钮 `cn_lockup_supply.LOCKED_COLS` 顺手删除;
  `.importlinter` 里 `quant.alpha.margin_flow -> quant.risk.neutralize` 的
  ignore 因边已不存在而移除(`lint-imports` 报 unused-ignore)。3.3k LOC 专属
  tests 按惯例删除(research 代码不测试),`tests/probes/test_qs_e1nu_7.py`
  改指向而非削弱。**`orthogonalize.py` 留在 `src/quant/alpha`**(用户
  2026-08-18 判据收窄:静态「零 importer」≠ 没用,收缩只准删
  RETIRED/OUTDATED/DUPLICATE,不是通用工具箱函数——`gram_schmidt_orthogonalize`/
  `symmetric_orthogonalize` 不是某个 REJECT 因子的私有实现,`alpha/__init__.py`
  的再导出保留不变);`research/pods/podF2_preannounce_neutral/
  earnings_preannouncement_v2.py` 照常 `from quant.alpha.orthogonalize import
  gram_schmidt_orthogonalize`。详见 PR #698。

## 2026-08-18 · data 缝收缩:折叠单适配器 ABC + 面板去重 + 诊断迁 research(qs-6yyk.22,#696)

- **变更**:`data/{insider,ipo,issuance,trends,sentiment}/base.py` 各自定义的
  `InsiderSource`/`IPOCalendarSource`/`IssuanceSource`/`TrendSource`/`SentimentSource`
  ABC 折叠进各自唯一的具体 `source.py`(sentiment 折进
  `sentiment/sources/alt_me_fng_src.py`)——每条只有一个同包具体子类,ABC 从未
  作为真正的缝存在过。列契约常量(`RECORD_COLS`/`empty_records`/`empty_series`/
  `is_spac`/`SentimentAccessError`)随具体类搬家;`quant.data.macro.base.MacroSource`
  (12 适配器的真实缝)不动。
- **不变更(收窄)**:`data/panel_view.py`(cadence-generic 面板原语,design:
  `docs/superpowers/specs/2026-07-28-cadence-invariant-panel-contract.md`)本轮曾一度
  连同其 5 个 test 文件一起删除,复审后按用户新判据(2026-08-18:静态「零 importer」
  不等于没用——agent/研究者常临场调用取结果、不留 import 痕迹;收缩只删
  RETIRED/OUTDATED/DUPLICATE,能力型原语不删)回退——`panel_view.py` 与其 5 个
  test 文件保留原样,`panel.py` 的 `_rescale_prices` 仍从这里回导。
- **变更**:`crypto_universe.crypto_panel`(与 `ohlcv_panels("crypto.spot", codes=…)`
  重复的面板构造器)、`panel.sp500_panel`(0 调用)、`Panel`/`UniversePanel` Protocol
  (0 nominal 实现)一并删除;`crypto_top_n` 保留。
- **变更**:`data/reconcile.py` 里 qs-thq 遗留的一次性 NVDA adj 诊断函数
  (`diagnose_adj_divergence`/`check_split_boundary`/`ohlc_close_adj_consistency`,
  ≈280 行,`src/` 消费者 0)迁到 `research/adj_diagnostics.py`;`_to_close_returns`
  与 `health._to_returns` 重复,改为直接导入后者,不再各留一份。
  `reconcile_domain`/`SourceRef`(真正的多源对账引擎,`xsource_us_eod_reconcile.py`
  在用)不动。

## 2026-08-18 · 退役 quant.data.feed 整包(qs-6yyk.2,#695)

- **删除**:`src/quant/data/feed/`(7 文件,1,301 LOC)+ `tests/data/feed/`(978
  LOC)。审计(D1 + X12,PROBED):`FeedTransport` 唯一实现是测试替身
  `ReplayTransport`;`LiveFeed` 唯一实现是 `ReconnectingFeed`;零 src/research/scripts
  消费者(仅自己的 5 个测试文件);`execution/engine.py`(`LiveEngine`,ADR-0010
  KEEP)从不 import 它;ADR-0008 把 L1 feed handler 归为 Nautilus `DataClient`
  原生。`feed/marks.py::FeedMarks`「shaped for LiveHeartbeat.run」但
  `execution/heartbeat.py` 从不 import——随包一并删除(heartbeat 自身去留是另一票
  qs-6yyk.26,未动)。`quant.data.__init__.py`(前门)本就零 feed 导出(只有
  feed 子包自己的 `__init__.py` 内部重新导出 30 个名字),前门无需改动。
- **变更**:文档随之更新——
  `docs/architecture/live-and-event-driven.md`(§1/§2.1/§5.1 标注「已退役 →
  Nautilus DataClient(ADR-0008)」)、`docs/reference/capabilities.md`(`data.feed`
  行标注已退役)、`docs/adr/0008-live-event-driven-nautilus-not-lean.md`(`qs-lve.10`
  行加一句状态注)、`tests/README.md`(live/dry-run 表格行加删除线)。
- **新增**:`tests/probes/test_qs_6yyk_2.py` 作永久回归守卫——
  `find_spec("quant.data.feed")` 及其 6 个子模块 → `None`,`quant.data.__all__`
  与 9 个前 feed 导出名不相交,阳性对照钉住 `quant.data.base`/`quant.data.tick`/
  `quant.execution.engine.LiveEngine`/`quant.execution.heartbeat` 仍可 import。

## 2026-08-18 · quant.core.io — 收敛原子写/jsonl 读(qs-6yyk.19,#694)

- **新增**:`quant.core.io.atomic_write_text/atomic_write_bytes/atomic_write_json/read_jsonl` ——
  同目录 tmp + fsync + `os.replace`(POSIX 原子)+ 失败清理 tmp 的一个深模块,收敛此前 8 处
  手写站点里的 4 处(`scout/triage.py`、`scout/insights.py` x2、`data/archive_health.py`)。
  另外 4 处(`experiment/ledger.py` x2、`experiment/ledger_sync.py`、
  `papertrack/sellvol_forward.py`)写的是 parquet(pandas/`shutil`),不是 text/JSON,刻意
  不动。`quant.review.inbox.load_inbox` 的读循环语义与 `read_jsonl` 一致但**未路由**——
  `quant.review` 被 `tests/review/test_review_module.py` 钉成 stdlib-only、零耦合于
  `quant.*`,import `quant.core` 会踩碎那道闸。(#694)
- **新增**:探针 `tests/probes/test_qs_6yyk_19.py`(ADR-0012)—— AST 扫描
  `src/quant` 下 `os.replace(` 调用点,对照显式、可校验的 4 处 parquet 白名单必须归零;
  正对照钉住 `quant.experiment.ledger` 仍可 import、`quant.review.inbox` 仍零耦合。(#694)

## 2026-08-18 · 策略 zoo 迁出 src(qs-6yyk.14,#693)

- **重构**:`PortfolioStrategy` ABC(0 生产子类)+ 9 个从未过闸的子类(cs_momentum /
  dual_momentum / dual_momentum_v2 / momentum_tilted_rp / topk_momentum_rp /
  trend_following / risk_parity / universal_rp / regime.HedgedStrategy)+ `grid.py`
  (`GridStrategy`,引擎 3553c178 已退役,0 引用)全部从 `src/quant/strategy/` 迁到
  `research/strategies/`。`regime.py` 的 helper(`apply_vol_target` / `realized_vol` /
  `ma_crossover_regime`)审计后发现只被本次一并迁走的策略消费,整文件随
  `HedgedStrategy` 一起迁。`adapter.py::portfolio_signal_fn` 迁到
  `research/strategies/adapter.py`(唯一消费者是被迁的 `PortfolioStrategy` 桥测试);
  `strategy_signal_fn` / `position_from_signal`(sma_crossover 走的路径)留在 src。(#693)
- **重构**:已 REJECT 的 `bb_reversion.py`(REJECT×1)、`overnight_anomaly.py`、
  `relief_gated_rotation.py`(REJECT×12)、`research_adapter.py`(src 调用 0)同批迁出。
  研究脚本(`research/strategy_gated_e2e.py`、`research/bb_reversion_backtest.py`、
  `research/pods/podC_relief_rotation/eval.py`)的导入随之改指 `research.strategies.*`。
  研究代码按惯例不带测试:`tests/strategy/test_bb_reversion.py`、
  `test_portfolio_strategy_contract.py`、`test_research_conforms.py`、
  `tests/test_relief_gated_rotation.py` 删除;`tests/alpha/test_overnight_anomaly.py`
  / `tests/strategy/test_strategy_adapter.py` 拆分,只留 kept-src 部分;
  `tests/strategy/test_event_window_parity.py` 里对 `event_window.verify_parity`
  的路径依赖测试换成一个自包含的合成 max-hold 策略,不再依赖被迁的 `BBReversion`。(#693)
- **依据**:审计脚本 `strat_refs.py`(`src_nonstrat=0` / `cli=0` / `config=0`)+ ledger
  查询无一个 family 命中;`quant backtest --strategy` 只认 `sma_crossover`;
  `BOOK_REGISTRY` 三本 book(`papertrack/books.py` / `cn_pead.py`)内联自己的权重函数,
  确认不引用任何被迁类。探针 `tests/probes/test_qs_6yyk_14.py`(红→绿)。(#693)

## 2026-08-17 · 均价 upsert 收敛为一份 helper,删掉常驻持仓 keeper(qs-6yyk.16,#697)

- **新增**:`quant.broker._position_math.apply_fill` —— 加权平均 / 减仓保留 / 反手贴成交价
  三格逻辑,原来在 `PaperBroker._upsert_position`、`PaperOptionsBroker._upsert`、
  `execution.positions.PositionState.apply` 里逐字拷贝了三份(qs-9f45 原话「逐字拷贝」)。
  两个 paper broker 改为调用同一份 helper,行为不变——`tests/probes/test_qs_7hjy.py` /
  `test_qs_9f45.py` 全绿,`tests/broker/test_position_math.py` 用原版 `PositionState.apply`
  生成的数字把语义钉死。(#697)
- **移除**:`src/quant/execution/positions.py`(1,229 LOC,`PositionKeeper` /
  `LivePositionMonitor` / `PositionState` / `ReconcileReport` / `PositionBreak`)+ 它的
  测试(`tests/execution/test_positions*.py`,1,116 LOC)。审计 T3/T4:生产构造点为 0
  (`rg 'PositionKeeper\(|LivePositionMonitor\('  src` 只命中 docstring),持仓 SoT 归
  broker 账本 + Nautilus `Position`(ADR-0010)。两条 bug 探针(`test_qs_7hjy.py` /
  `test_qs_9f45.py`)拿 `PositionState.apply` 当参照实现的那半改指向
  `_position_math.apply_fill`,`quant.execution.boot_reconcile`(常驻对账留下的那一半)
  不受影响。(#697)
- **跳过 step 2**(`PaperOptionsBroker` 继承 `PaperBroker`):15 个同名方法逐一读下来,
  真正字节相同的只有 `_require`/`get_order`/`positions()` 三个(共 ~10 LOC);其余
  (`submit`/`_submit_limit`/`_submit_market`/`acknowledge`/`_process_resting`/`_fill_at`/
  `set_mark`/`cancel`/`open_orders`)同名但实现结构性不同——spot 侧是单一 `mark` +
  滑点/排队近似模型,期权侧是双边 `bid`/`ask` 报价 + 保证金检查 + 结算币种换算 +
  到期结算,连 `_fill_at` 的签名都不一样(多一个 `taker: bool`,现金闸的失败语义也不同:
  "premium 付现金" vs "notional 超现金拒单")。继承进来要么把这些方法几乎全部 override
  (拿不到 200 LOC 的净删除,只多一层用不上的父类状态如 `slippage`/`queue_ahead_multiple`),
  要么强行共享两个经济模型不同的实现,埋隐患。step 1 已经把两者真正共享的那一份逻辑
  (均价 upsert)收敛掉了;剩下的重名不是重复,是两个 `BaseBroker` 兄弟实现各自领域的
  必然结构。(#697)
- **新增**:`tests/probes/test_qs_6yyk_16.py`(ADR-0012 任务探针)—— AST 指纹钉住「均价
  upsert 只剩一份实现」,`find_spec` 钉住模块存在/退休状态,五条阳性对照覆盖
  boot_reconcile / 两个 paper broker / qs-9f45 探针本身仍然是绿的。(#697)
- **文档**:`docs/architecture/live-and-event-driven.md` §2.5 三行 + §2.7b 整节、
  `docs/reference/capabilities.md` 的 `execution.positions` 行标记为「已退休,SoT =
  broker 账本 + Nautilus Position」;`docs/interview/08-market-microstructure.md` 的
  crash-recovery 叙事改成过去式;`broker/paper.py` / `broker/paper_options.py` /
  `execution/trade_db.py` / `tests/execution/test_trade_db.py` 里指向
  `quant.execution.positions` 的注释改指向新 helper 或标注已退休。`bd qs-lve.14` 收口
  留痕。(#697)

## 2026-08-17 · scheduler 收缩:删 triage flow、折叠 jungle/alpha_queue 的 Prefect 1:1 包装、daily.py 去 sma_demo 非生产路径(qs-6yyk.5,#692)

- **修复**:`scheduler/flows/triage.py` 的 `triage_flow`(Prefect `@flow`)0 个生产消费者——
  `quant triage-run` CLI 一直直调 `run_triage_agent`,从未走这层包装。整文件 + 测试删除。(#692)
- **变更**:`scheduler/flows/alpha_queue.py` 的 `alpha_queue_flow` 是 `run_queue` 的 1:1
  Prefect 包装,唯一调用方是 `research/alpha_queue_run.py --prefect`。删包装,脚本永远直调
  `run_queue`(`--prefect` 保留为 no-op 别名,兼容旧调用)。(#692)
- **变更**:`scheduler/flows/jungle_autoloop.py` 的 `jungle_autoloop_flow` 是
  `quant.experiment.jungle_autoloop.run_autoloop` 的第二层 Prefect 包装。折叠:
  `quant jungle-autoloop` CLI 直调 `run_autoloop`,provider 组装逻辑(`default_providers`)
  搬进库,CLI 保持同样的 options/help(golden 未变)。(#692)
- **修复**:`daily.py`(1,542 LOC)里自标 NON-PROD 的 SMA-crossover demo 路径整条删除
  (`generate_signals` / `signals_to_target_weights` / `demo_broker` / `place_paper_orders` /
  `sma_demo=True` 分支 / `__main__` demo 入口)——生产消费者只有 `papertrack.track` 和
  `daily_flow(book=BookSpec(...))`。`flow_risk_manager` 例外保留:它没有交易路径调用方了,
  但 `tests/probes/test_qs_t435.py` 拿它当永久回归守卫的参照基线,删掉会悄悄丢掉那条守卫。
  `default_eodhd_yahoo_fetcher`(EODHD key 自 2026-07-31 起全 401)在生产 patrol 路径上被
  调用(`run_cross_source_reconcile`),改走 `quant.data.ingest.default_source_for` 而不是
  直接删除该 patrol 检查。(#692)
- **新增**:`tests/probes/test_qs_6yyk_5.py` 作永久回归守卫,同一 PR 内验证先红后绿。3 个
  scheduler 测试文件的 demo 用例随删(~35 个),patrol 相关测试改走 `book=` 生产路径注入
  (镜像 `test_cost_drift_patrol.py` 既有模式)而不是随 demo 一起删除。(#692)

## 2026-08-17 · 小研究包迁出 src:sit / sentiment(qs-6yyk.13,#690)

- **迁移**:`quant.sit`(876 LOC,7 文件,torch 在 src 里唯一的落点)迁到
  `research/sit_reproduction/sit/`,作为 `reproduce.py` 的同级包(相对导入)。ledger
  family `sit` 3/3 REJECT,唯一消费方本就是 `research/sit_reproduction/reproduce.py`;
  删除 `pyproject.toml` 里 `quant.sit.model`/`quant.sit.train` 的 2 条 mypy override。
- **迁移**:`quant.sentiment`(126 LOC,4 个纯函数,0 src 消费方)并入
  `quant.macro.indicators`(它本就依赖后者的 `rolling_z`);包删除,测试改名到
  `tests/macro/test_macro_sentiment_indicators.py`。`quant.data.sentiment`(采集层,
  同名前缀但是另一个包)未动。
- **范围收窄**:Grinold 四模块(`quant.alpha.{decay,orthogonalize,breadth,forecast}`,
  287 LOC)原计划迁 decay/breadth/forecast 三个到 `research/grinold_*.py`(仅
  `orthogonalize` 因 `earnings_preannouncement_v2` 的真实消费而留 src)。用户新判据
  (2026-08-18):静态「零 importer」不等于「没用」——agent 常临场用工具取结果、不留档式
  import,收缩只准删 RETIRED / OUTDATED / DUPLICATE,工具箱模块不迁出 `quant.*` 命名空间。
  Grinold 四模块因此**全部回退**,原样留在 `quant.alpha`,`__all__` 不变,两个集成测
  (`test_full_pipeline_integration.py` / `test_alpha_to_book_integration.py`)的
  `quant.alpha.*` 导入不变。
- **新增**:`tests/probes/test_qs_6yyk_13.py` —— sit/sentiment 两组迁移的永久回归探针
  +Grinold 四模块「原地不动」的阳性对照(#690)。

## 2026-08-17 · 表面层零消费者清理:Streamlit dashboard / intraday-accumulate / 2 个 OUTDATED 一次性脚本(qs-6yyk.6,#689)

- **删除**:`src/quant/app/`(Streamlit legacy dashboard,422 行)+ `tests/app/test_dashboard.py`。
  web 控制台 23 个 `/api` 端点已镜像全部 6 个 dashboard tab,是唯一看板;`[app]` extra
  (streamlit/plotly/redis)从 pyproject 删除,`prefect`(`quant.scheduler.flows.*` 的硬
  import,原与 streamlit 混装同一 extra)搬到新的 `[scheduler]` extra,CI/docs 的
  `uv sync` 行同步改名。`tests/app/test_app_views.py`(测的是 UI 无关的 `quant.reports`
  计算层,非 dashboard 本身)搬到 `tests/reports/test_reports_views.py`。
- **删除**:`quant.data.intraday_accumulate`(71 行)+ CLI `intraday-accumulate` + 其测试
  ——唯一源 EODHD 1m 已死,零文档/routine/CLI 测试引用。`tests/cli/golden/cli_help.txt`
  重新生成(37 顶层入口,43 屏)。
- **删除**:2 个 OUTDATED 一次性脚本 `migrate_ledger.py`(ADR-0009 一次性迁移已完成)、
  `seed_crypto_options_tickets.sh`(票已建完)。
- **回退(用户判据 2026-08-18)**:静态「零 importer」≠ 没用——agent 常临场用工具取结果
  不留档,收缩只准删 RETIRED / OUTDATED / DUPLICATE,能力型工具不删。原提案里的
  `scripts/video_harvest_batch.sh`(视频线去留待 qs-6yyk.26 裁决)、
  `scripts/ingest_top_crypto.py`(取数工具)、`scripts/seed_sentiment_data.py`
  (数据种子工具)、`quant.notify` 的 `data_quality_alert` / `build_notify_manager` /
  `DEFAULT_EXPERIMENT_ALERT_PATH` 及其测试、`research/notify_demo.py` 全部恢复,与
  `origin/main` 逐字节一致。
- 探针 `tests/probes/test_qs_6yyk_6.py`(RED→GREEN,永久回归守卫)只钉住实际保留删除的
  四项(`quant.app`/`[app]` extra、`intraday-accumulate`、两个 OUTDATED 脚本);阳性对照
  钉住 web 23 端点 / `NotificationManager` / `data-health` / `scripts/resolve_market_configs.py`
  / 四个回退文件均须保持在。见 #689。

## 2026-08-17 · review 包收敛:单一前门 + bd_cli 去重(qs-6yyk.4,#687)

- **删除**:`quant.review.commands`(click 转发层,5 条 `quant review-*` 命令只是 argv
  拼装再转发给 `python -m quant.review`)——保留 argparse 前门(pure-stdlib 是设计目标,
  `tests/review/test_review_module.py` 硬闸),`.claude/skills` + docs 全部改用
  `python -m quant.review <sub>`。CLI help golden 同步重生成
  (`N_ROOT_ENTRIES` 38→33,`N_HELP_SCREENS` 44→39)。
- **修复**:`quant.review.bd_cli` 与 `quant.core.bd_cli` 是字节级近重复(仅差一行
  loguru warning)——`core/bd_cli.py` 去掉 loguru 依赖(改 `warnings.warn`)保持
  stdlib-only,`review/coord.py` 改用它,删掉 `review/bd_cli.py`,
  `test_review_module.py` 的零耦合闸新增一条精确 allowlist。
- **收窄(2026-08-18)**:原计划的第三步(删 `quant.review.check_guard` / `.rubric`,
  审计标记零消费者)已回退——用户新判据:静态零 importer 不等于没用,agent 常临场用
  工具取结果不留档,收缩只删 RETIRED/OUTDATED/DUPLICATE,不删能力型工具。两个模块 +
  argparse 子命令(`rubric` / `check-guard`)+ 各自 tests 与 `main` 保持一致地保留。

## 2026-08-16 · 配置收口:删 Settings 7 个零读者字段 + CN_DATASET/FORNAX_DATASET 统一走 cn_ashare(qs-6yyk.8,[#688](https://github.com/ChiChasesCheese/Quant-Stroller/pull/688))

- **变更**:`rg -w` 审计确认 `Settings` 23 字段里 `binance_api_key/secret/testnet`、
  `polygon_api_key`、`tushare_token`、`pmdata_api_key`、`quant_log_level` 共 7 个字段读者数为
  0(`pmdata_api_key` 唯一读者 `scripts/pmdata_archive.py` 改直读
  `os.environ.get("PMDATA_API_KEY")`),从 `Settings` 与 `.env.example` 删除。
- **变更**:`CN_DATASET`/`FORNAX_DATASET` 此前各有 3 处独立 `os.environ.get` 读取
  (`cn_ashare.py` 正典 + `sources/cn_stock_src.py`/`sources/spliced_cn_src.py` +
  `data/crossasset.py`/`data/options/provider.py`)。统一改调
  `cn_ashare.cn_root()`/`cn_archive_root()`;`crossasset.py` 原模块级 `DS` 常量(import 时读一次、
  不可 monkeypatch)改成按调用求值的函数调用。
- **新增**:`tests/architecture/test_env_reads_whitelist.py` —— ast 扫描全仓 `os.environ` 字面量
  读取,兜住 `Settings` 之外剩余的 10 个数据面 env 键(`QUANT_RAW_ROOT`/`QUANT_LAKE`/
  `QUANT_WAREHOUSE_INVENTORY`/`QUANT_YT_*`/`QUANT_REPO_ROOT`/`BD_BIN`/`DOCSGOV_PR_NUMBER`/
  `CN_DATASET`/`FORNAX_DATASET`),新增裸 env 读会在这里先报红;白名单登记在
  `quant/config.py` 模块 docstring。
- **探针**(ADR-0012):`tests/probes/test_qs_6yyk_8.py`。

## 2026-08-16 · research/ 清杂:删 6 零引用脚本 + 归档 20 + logs/ 收编 + import 可解析闸(qs-6yyk.11,#685)

- **2026-08-18 收窄(用户规则)**:静态「全仓 rg -w 零引用」≠ 未用 —— agent 经常临时跑
  probe 脚本做验证、不留调用痕迹;只有 RETIRED / OUTDATED / DUPLICATE 才可删,单纯的
  可复用 probe/tool 脚本一律保留。据此把 `pm_probe_{favorite,reversal,sweep}.py`
  (Polymarket 探针)与 `xs_exit_overlay_probe.py`(探针)从删除名单移出、从
  `origin/main` 原样恢复(逐字节比对为空 diff);`tests/probes/test_qs_6yyk_11.py` 对这
  四个文件的断言由「不存在」改为阳性对照「存在且未被归档」。实际删除的零引用脚本收窄到
  6 个、553 LOC。
- **删除**:`research/` 根下 6 个全仓 `rg -w` 零命中、无 sibling 产物、无 ledger family/exp_id
  字面量的脚本(zz1000_positions、dryrun_us_momentum、xsource_funding_reconcile、
  causal_audit_demo、risk_gateway_demo、scoreboard_e2e)+ 5 个 alpha-jungle 中间产物
  `aj_*.json` + `worktree_ledger_leftovers_20260704.tar.gz`(227 个 worktree ledger 里
  10 条孤儿判决 xs_momentum_sweep_0..5 / sizing_raw / sizing_capped / report_e2e /
  full_report_e2e 先经 `promote_scratch` 进 canonical、并入
  `research/ledger_snapshot.parquet`(449→459)再删)。
- **归档**:20 个已出判决、无活跃消费者的 e2e/probe/demo → `research/archive/`
  (`research/README.md` 登记纪律:只进不改,零引用且无判决的直接删)。
- **变更**:`research/logs/` 从「README 说不提交、git 跟踪 21 个」收编为 `.gitignore`
  整体忽略 + `logs/README.md` 白名单(7 份被 research-log / tests 点名的收据);8 个出处
  脚本(`adhoc_measure_*` = `cost_profiles.csv` 出处、qs-3jxz 时间戳探针、baseline 重建)上提
  到 `research/probes/`,`src/quant/core/cost_model.py` / `data/quality.py` /
  `data/sources/{ccxt_src,eodhd_intraday_src}.py` 与 4 个 tests 的 docstring 路径同步。
- **新增闸**:`tests/architecture/test_research_imports_resolve.py` 纯静态(ast)检查
  `research/**/*.py` 的每个 `quant.*` import 都能对上 `src/quant` 的模块与顶层名
  (267 脚本全过,收窄恢复 4 个后为 274;阳性对照证明检测器会响)。探针
  `tests/probes/test_qs_6yyk_11.py` 钉住终态(先红 7/8 → 后绿 8/8;收窄后新增阳性对照,
  10 项全绿)。

## 2026-08-16 · data 域重复实现清理:yfinance_src + ParquetStore 删除,探针先红后绿(qs-6yyk.1,#684)

- **变更**:代码库收缩 2026-08(qs-6yyk)第一刀。审计最初按「静态零 importer」列了七组
  模块;**用户判据(2026-08-18)收窄**——静态零 importer ≠ 没用(agent 常临场 import 工具取
  结果不留档),收缩只准删 RETIRED / OUTDATED / DUPLICATE,能力型工具不删不迁。最终只删两项
  DUP:`sources/yfinance_src.py`(与 `yahoo_chart` 同后端,从不在 `_SOURCE_BUILDERS`)、
  `storage/parquet_store.py` + `ingest.ingest(parquet=)` + `quant ingest --parquet`(四个 bar
  store 对一个概念;日内 parquet 落盘归 `IntradayStore`)。`tick/nautilus_bars.py` →
  `tests/helpers/nautilus_bars.py`(只是两个 R-vs-N 平价测试的 oracle,oracle 仍在)。
  **按判据恢复、与 main 逐字节一致**:`options/reconcile.py`、`openbb/fundamental_src.py` +
  `to_fundamentals.py`、`universe_pipeline.py`、`sources/gecko_src.py`、`storage/r2_artifacts.py`
  及各自测试。KEEP 不动:`tick/aggregate.py`、`CsvBarStore`、EODHD 家族、`yahoo` builder。
- **新增**:探针 `tests/probes/test_qs_6yyk_1.py`(ADR-0012,动手前先写):`yfinance_src` /
  `parquet_store` / `tick.nautilus_bars` 的 `find_spec` 为 None、`ingest.ingest` 无 `parquet` 参数、
  CLI 无 `--parquet`、`quant.data.__all__` 不再导出 `ParquetStore`、`tests/` 无残留导入;阳性对照
  钉住 KEEP 清单 **与恢复的五项** 仍可导入、`yahoo`/`eodhd` builder 仍注册。留下来当永久回归守卫。
- **变更(测试)**:数据源共享契约 / ts 约定登记表去掉 `yfinance`(fleet 15 → 14,tripwire
  字面量随之改);`tests/probes/test_qs_e1nu_21.py` 的远端空帧代表由 `yfinance` 换成 `ccxt`
  (主张不变);golden e2e 的 store 矩阵改为 duckdb + csv;CLI help golden 重生(`ingest` 少一个
  开关,`HELP_DIGEST` 带注释更新)。
- **文档**:`capabilities.md` / `glossary.md` / `getting-started.md` / `quant-dev-multifactor-and-infra.md`
  / 两张 drawio 同步;历史 spec 里的旧路径按历史记录保留不改。

## 2026-08-16 · backtest/execution 零调用收缩:costs 五适配器折叠(两个真收缩)、exit 回测迁 research(qs-6yyk.10,#683)

- **2026-08-18 用户规则收窄(narrowed)**:静态"0 importers"≠未用 —— agent 也会临时 import 工具
  模块,shrink 只能删 RETIRED / OUTDATED / DUPLICATE,能力模块(capability)留下。据此复核并**恢复**
  原提交里被误判为零调用的一组:`quant.execution.policy`(`ExecutionPolicy`/`OrderIntent`)、
  `quant.execution.optimal_execution`(Almgren-Chriss `optimal_execution_trajectory`)、
  `LiveEngine` 的 `policy`/`ac_batch` 分支、`costs.ExecutionStyleCost`(执行风格是能力,不是
  Nautilus `ExecAlgorithm` 在我们 `LiveEngine` 路径里的重复实现)、`strategy/event_window.py`
  (qs-lve.13 batch-vs-bar-by-bar parity prover)、`sizing.scale_to_gross`。(#683)
- **变更(backtest.costs,确认收缩)**:`ProfileCost` / `RealisticCost` 与 `FlatCost(bps)` /
  `PanelCost(realistic_cost_bps(...))` 数值同构(`np.array_equal` 全 True,us/cn/crypto x
  aggressive/central/conservative)——真重复,折叠为 `profile_cost(market, scenario, cadence=)`
  工厂;`ExecutionStyleCost` 因为是能力而非重复,单独保留为类。
  `tests/backtest/test_cost_model_protocol.py` 以 `check_exact=True`(atol=0)逐字复刻旧类公式作
  回归守卫。`corwin_schultz_spread_bps` / `sqrt_impact_bps` / `realistic_cost_bps`(cost_profile
  测量管线出处)保留。(#683)
- **变更(research,确认收缩)**:`backtest/exit_backtest.py` + `backtest/xs_exits.py` `git mv` →
  `research/`(`ExitBacktest`/`run_universe`/`apply_exit_overlay` 全仓只剩
  `research/ichiV1_port.py` 一个消费者;声明式 `quant.strategy.exits` 不动);测试随迁改 import。(#683)
- **删除(小件,确认收缩)**:`backtest/slippage.py`(`intraday_cost_bps` 内联进唯一调用方
  `research/intraday_smoke_e2e.py`)、`turnover.portfolio_turnover`(真零调用重复,`cost_drag`
  保留);`broker/alpaca.py` 的 `AlpacaPosition` 由字符串 cast 改为运行时引用(vulture 误报)。(#683)
- **保留并说明**(审计误判,ADR-0012 探针后留下):`sizing.cap_position`/`max_positions`
  (`research/ipo_first_month_model_e2e.py` #677 与 `research/sizing_e2e.py` 在用)、
  `sizing.LotAllocation`(`lot_allocate` 的返回类型,`research/zz1000_positions.py` 在用)、
  `live_arming.record_sandbox_smoke_venue`(`record_sandbox_smoke` 的实现体,且是 IB venue 唯一
  武装入口)。(#683)
- **探针**:`tests/probes/test_qs_6yyk_10.py` 收窄为三个仍退役模块(`exit_backtest`/`xs_exits`/
  `slippage`)+ `turnover.portfolio_turnover`/costs 旧类的函数级负控;`policy`/`optimal_execution`/
  `event_window`/`ExecutionStyleCost`/`scale_to_gross` 翻成阳性对照(`find_spec is not None`、
  `LiveEngine.__init__` 有 `policy`/`ac_batch`)。(#683)

## 2026-08-16 · 空头可借闸:借不到券的空头腿不是空头腿(qs-e0dc,#680)

- **新增**:`quant.experiment.gates.borrow_availability_gate` —— 校验空头腿在每根 bar 上
  **真的借得到券**。`MarketStructure` 早就能回答「这个市场可不可以做空」,其
  `short_requires_borrow` 甚至点明了机制(「做空意味着要从别人那里借入标的」),
  但没有任何东西验证借入是否存在,于是一个 book 可以在根本填不上的腿上被打分。
  覆盖率按**空头 gross 加权**而非按只数计(一个大的不可借头寸后面跟一串小的可借头寸,
  不该读成「基本没问题」);缺失/NaN 一律算不可借 —— 未知的 locate 不是获批的 locate,
  数据拉取不全**失败关闭**。报告覆盖率(总体+逐年)而非裸判定。纯多头 book 平凡通过。(#680)
- **新增**:`quant.data.cn_ashare.cn_shortable_panel` —— PIT(date × code)可借掩码,
  取 margin 轴 `kind=='sec'`(融券标的)。`kind=='cash'` 是融资买入名单、是另一种权限,
  混用等于凭空发放从未存在的 locate。发布日只前填不回填:2023 年上市的标的在 2018 年
  不可借,这与终值幸存者宇宙是同一类前视。宿主无 margin 轴时全 False(保守方向)。(#680)
- **依据**:2026-08 复核外部 A 股多空模型实测 —— **52.5% 的空头持仓在其持有当月不在
  融券标的名单内**(2018 年覆盖率 27%,2025 年 65%);仅修正可得性就把该策略从
  Sharpe 2.04 压到 1.12。改成「只在可融券池内选空头」反而更差(0.47 → 0.20):
  在 A 股,有下跌 alpha 的票与借得到券的票几乎不相交。真实数据验收见 PR。(#680)

## 2026-08-16 · DSR 计价区分「选择」与「合成」(qs-ijga,#678)

- **新增**:`quant.experiment.battery` 增加 `charge_synthesis` / `SynthesisSpec` /
  `resolve_charge` / `synthesis_provenance`——Deflated Sharpe 罚的是 `max over N trials`,
  即**比较了多少个结果**,不是**喂进去多少个输入**。此前仓内只能表达前者:154 个因子
  逐个测、报最好的 → `charge_batch(154)`;而「154 个因子作为特征进同一个模型、跑一次、
  报这一个结果」根本没有 `max` 操作,不该按 154 计价,诚实的价码是合成器自己的超参网格。
  后果有账可查:`tabat_cn` 家族 39 行全 REJECT 且全部死在 `gate_deflated_sharpe`,
  `n_trials_effective` 随家族历史从 154 累积到 **2310**——同一个因子仅仅因为跑得晚就更难
  过闸。细节见 `research/synthesis_arm.py` 与 ledger。(#678)
- **变更**:无。**不碰** DSR 数学,也**不动** `gates.py` 的 never-loosen guard——即便打开
  相关性折扣,154 次选择依然该付 154。默认路径逐字节不变:不传 `SynthesisSpec` 的调用方
  继续按选择计价(有测试钉住)。(#678)
- **新增**:合成臂脚本 `research/synthesis_arm.py`——同一批 ta 指标池改为聚合后过闸,
  刻意做成无可调参数(不做 IC 预筛,否则选择成本只是转移到特征选择;方向取 PIT expanding
  rank-IC 而非全样本搜索;等权;grid=1)。若在 charge=1 下仍不过闸,那就是因子的问题,
  记账怎么改都救不回来。(#678)
- **修复**:聚合是最容易作弊的地方,三道栅栏均有测试:价码由网格派生(无 trials 旋钮,
  对齐 qs-ctdi 的反洗单契约);任何产出多于一个结果的活动一律拒绝(比较候选就是选择,
  无论每个候选吃进多少特征);特征集必须预先声明 sha(看过单因子回测再挑因子并没有
  消除那 154 次选择,只是把它搬进了特征选择)。`external_search` 仍然叠加,且只能抬价。(#678)

## 2026-08-15 · 美股 IPO 上市事件轴:含退市的 cohort 与上市后第一个月研究(qs-ipo1m,#677)

- **新增**:`quant.data.ipo` —— 上市事件轴(symbol x ipo_date x offer price),2019+ 全量
  **含已退市/被并购发行人**。事件研究第一次需要「过去定义的 cohort」,而 Yahoo v8 对这些
  ticker 返回 Not Found、`RawSource` 只在 fornax 说话:拿它们任何一条拼队列,少掉的正好是
  失败与被收购的那一半。PIT 由 seam 强制——`delisted` 是**今天的快照**,存但绝不出
  `quant.data.ipo.pit`;SPAC 按 $10.00 发行价机械分类(代价写在 `config/data_contracts/us_ipo.yaml`)。
- **新增**:`quant.data.sources.stockanalysis_src` —— 同 vendor 日线,退市票照给。三个 vendor
  特性写进适配器而非调用方:date-only 时间戳(按构造满足 `CONTEXT.md` 的收盘时刻约定)、
  **缺上市当日 bar**(已对 Yahoo 在 UBER/LYFT/RIVN/ARM/IPSC 上逐日核对:共有日期收盘差
  <0.5%,唯一缺的就是首日)、被并购 ticker 返回 301 时抛 `SymbolRedirectedError` 而不是把
  收购方历史顶包。复用 ticker(`CYT` 是 2005 年 Cytec 而非 2021 年 Cyteir)由
  `first_bar_matches_listing` 在 cohort 侧拦——adapter 只有 ticker,没有身份。
- **新增**:`quant.alpha.ipo_event` 四个事件时间因子 + `research/ipo_first_month_e2e.py`
  (20 格预注册网格,基准是 naive cohort 而非零)。结论见
  [上市后第一个月](ideas/post-ipo-first-month.md)。长仓 only:次新股借券不可得,空腿是假成交。

## 2026-08-14 · 记分板不再让「按自融资算的比率」当成未加限定的成绩(qs-e1nu.38,#676)

- **修复**:`Tearsheet.financing_undisclosed` 与 `beta_dominated` 是同一形状的两个字段 —— 闸看见了、
  行自己记下了,但 `unreviewable_passes` 的理由表里没有它,结论到不了记分板。现在增加第五条理由
  `financing undisclosed`,读行**自己记的** `ts_financing_undisclosed`(Tearsheet 知道这本 book 是否
  demonstrably 有杠杆,而在投影层裸看 `financing_source is None` 分不出「没申报」和「真不需要融资」)。
  `gate_financing_disclosure` 仍然只 warn —— 一本真·自融资的 book 合法;但没定价的那本,它的 Sharpe
  是算在别人替它付的那条腿上的。**动投影不动日志**(ADR-0004)。
- **实测口径变化**(主账 478 行,只读投影):承 #674(qs-e1nu.34/.35)之后,榜上仅剩的两条 PASS
  现在**全部带限定** —— `multiasset_tsmom`(0.606,全榜唯一 residual alpha 为正 +0.638)因
  `financing undisclosed (no source declared)`,`risk_parity`(0.688)因
  `beta dominated (residual alpha −1.428)`。**整张榜零条未加限定的 PASS**,14 个 PASS 行全部带理由。
  这是结论不是故障:记账口径把最后一层遮挡去掉之后,主账上没有一条经得起不加限定地陈述的成绩。
- 探针:`tests/probes/test_qs_e1nu_38.py`(ADR-0012),`xfail` 已摘除,连同三个阳性对照
  (申报了来源的行不标 / 逐条钉住现有四条理由都不成立 / 抹掉 span 后检测器立刻开火)转为常驻契约。

## 2026-08-14 · 记分板不再呈现同一本 book 最便宜的那次收费,也不再让 beta 冒充 alpha(qs-e1nu.34 / qs-e1nu.35,#674)

- **修复**:同一本 book 换个 `family=` 名入账就被重新计费,而 `scoreboard` 只呈现收费最轻的那一支
  (qs-e1nu.34)。投影层新增结果指纹 —— `sharpe` 的**位模式**(17 位有效数字)加上评分窗口/参数/
  turnover/整张 tearsheet 全部逐字段相同,即判定为同一本 book —— 并按它**收费最高**的那一次的判决
  呈现(`_verdict_at_highest_charge`)。这条正是 `_cumulative_trials` 早已写死的 never-lenient 规则:
  账不许被免掉。**动投影不动日志**(ADR-0004):append-only 日志两行原样保留。
- **修复**:`harness.py` 落 `ts_*` 扁平列时写明理由是「so the scoreboard can rank on ALPHA instead of
  an absolute Sharpe that may be mostly market beta」,而这个意图从未实现(qs-e1nu.35)。现在
  `unreviewable_passes` 增加第四条理由 `beta dominated`(读行**自己记的** `ts_beta_dominated`,未记录
  的行不追认),记分板新增 `alpha_sharpe` 列,并在同一 (stack, market) 段内把自记 beta 支配的行排在
  未支配的行之后。`gate_report_beta_dominated` 仍然只 warn —— 故意的 beta 倾斜 pod 合法,那是对的;
  合法不等于可以顶着一个不是自己挣来的高度坐在真 alpha 前面,这个限定属于记分板。
- **实测口径变化**(主账 478 行,只读投影):榜上 PASS **4 → 2**。`fx_value_full`(0.609,孪生兄弟
  n_trials 3/4/9 全 REJECT)与榜首 `cn_ew_bench`(2.645,孪生收费 48 时 REJECT)双双降级;
  `risk_parity`(0.688)保留 PASS 但标记 beta dominated(residual alpha −1.428);剩下唯一未加限定的
  PASS 是 `multiasset_tsmom`(0.606),也是唯一 residual alpha 为正(+0.638)的一行。
- 探针:`tests/probes/test_qs_e1nu_34.py` / `test_qs_e1nu_35.py`(ADR-0012),三条主张的 `xfail` 标记
  已摘除,连同各自的阳性对照转为常驻契约。

## 2026-08-14 · 期权 broker 反手按成交价重开新腿,判别式是幅度不是符号(qs-9f45,#673)

- **修复**:`PaperOptionsBroker._upsert` 用 `existing.qty * qty_delta < 0` 判「减仓」,
  而这个条件对**反手**同样为真——于是多头 +10 卖出 15 之后,那条新的空头 -5 带着旧的
  多头入场价走下去(一个 venue 从没为它报过的价)。改用 qs-7hjy(#672)已在 `paper.py`
  上被变异检验证明过的同一条判据 `reverses = abs(qty_delta) > abs(existing.qty)`,注释
  也逐字对齐——同一条规则不该在两个 broker 里有两种写法。三格:同向加仓 → 加权平均,
  纯减仓 → 保留旧均价,反手 → `fill_price`。(#673)
- **修复**:期权侧的额外后果是抵押品——`_margin_of` 在腿没有 mark 时回落到 `avg_price`,
  而反手正是「产生空头腿」的那个动作,按被它替换掉的多头入场价计押金会少留保证金、把
  强平线往外推(探针里那格实测少留 19_000)。本票只修**喂给** `_margin_of` 的价,
  **公式一个字没动**。需要说明的是这条回落分支在今天的成交路径上够不着:`_upsert` 恒
  盖 mark、`submit` 又要求先有报价,所以「反手弄脏 avg_price」与「`market_price is None`」
  不共存;探针把这条不变量也钉住了,哪天有人让 `_upsert` 不再盖 mark 就会响。(#673)
- **新增**:`tests/probes/test_qs_9f45.py`(ADR-0012)——红版先行提交,2 条 strict-xfail
  主张 + 5 条阳性对照(纯减仓 / 同向加仓 / 成交路径恒盖 mark / 探针读的是 `avg_price`
  而非 mark / 本仓 `PositionState` keeper 的判决)。配套 5 个假修复变异体自检,`holes=0`:
  「只看符号就贴 `fill_price`」被纯减仓那格抓住,「一律 `fill_price`」被两格抓住,
  `>=` 那个是预期存活的等价变异(等号处 `new_qty == 0` 已按 flat pop)。(#673)
- **影响面**:没有任何已提交的数字改变,两条各自充分的独立理由——(1) 唯一由本 broker
  产出的已提交收据 `research/sellvol_ruin_boundary_results.json` 的字段全部走 equity /
  `margin_used()` / `liquidations`,无一是 `avg_price` / `unrealized_pnl` 派生量;
  (2) 那次运行根本没走到被改的分支(仓内所有期权订单都是 SELL,唯一 BUY/SELL 可变的是
  perp 对冲腿,走另一个 broker)。细节见 #673。(#673)

## 2026-08-13 · PaperBroker 反手保留旧 avg_price,给新腿贴上 venue 从没报过的价(qs-7hjy,[#672](https://github.com/ChiChasesCheese/Quant-Stroller/pull/672))

- **修复**:`PaperBroker._upsert_position` 只按**符号**分支 —— `if existing.qty * qty_delta < 0:
  avg = existing.avg_price  # shrinking`。注释说的减仓确实**对**(幸存腿的成本基础不变),
  但同一个条件对**反手**也为真,而反手时旧腿已被平掉、新腿按成交价开出。实测(`slippage_bps=0`):
  开多 100 @10 → 卖 150 @20 得到 `qty=-50 avg_price=10.0`(应为 20.0);空 100 @10 → 买 250 @5
  得到 `avg_price=10.0`(应为 5.0)。判据改成**三格**,区分点是量级不是符号
  (`abs(qty_delta) > abs(existing.qty)`):同向加仓=加权平均(未动)/ 纯减仓=保留旧均价
  (原本就对,不许弄坏)/ 反手=`fill_price`。这正是本仓常驻 keeper 已在用的语义
  (`quant.execution.positions.PositionState.apply` 的 "flipped past flat"),所以 break 一直在
  PaperBroker 这侧,不在 keeper。
- **影响面 —— 已确认没有改过任何已记录的判决数字**,两条各自充分的独立理由:(1) 仓内**没有任何
  下单路径**能对单个标的做出多↔空翻转 —— 所有订单都经 `LiveEngine.tick` 一个瓶颈,
  `residual = target_qty - cur` 在 `weight >= 0 && cur > 0` 时最差只到 flat;七本 book 里唯一
  真正长短兼有的 `cn_pead_neutral` 是**符号稳定**的(`INDEX = -1.0` 恒为空,实测 19 次再平衡 0 次
  变号),七份已提交 `target_*.csv` 里负权重只有那一行。(2) 唯一会把 PaperBroker 的 `avg_price`
  写进收据的 sink(`LivePositionMonitor` → reconcile ledger,根目录 `research/ops/reconcile_ledger`)
  **只在测试里被实例化过**(7 处调用点全在 `tests/`),该目录在磁盘上不存在、`research/ops` 下 0 个
  在版本控制的文件。收据侧另做了一次独立枚举:485 个 JSON/JSONL **全部解析成功**、递归遍历每层
  每个 key,0 个含 `avg_price|avg_cost|unrealized_pnl|breaks_json` 等字段;15 个 CSV / 12 个 parquet /
  5 个 papertrack `.txt` 亦无(后者的数字源自 `account().equity`,而 equity 走 `market_value`,
  **不读** `avg_price`)。另:`Position.market_value = qty * market_price`,所以 equity 从一开始就
  没被污染 —— 脏的是 `unrealized_pnl` 和 reconcile 的 avg-cost 判据。
- **新增证据**:`tests/execution/test_positions_e2e.py::test_e2e_a_long_to_short_reversal_still_reconciles_clean`。
  qs-lve.14 的 e2e **刻意绕开了反手**(拆仓腿用 `{AAPL: 0.0}` 平到 flat,走 pop 分支够不着缺陷;
  break 腿是同向加仓 25 股),于是「反手后对账仍在容差内」此前**没有证据**。这条测试有牙:换回
  `origin/main` 的 `paper.py` 就红在 `assert 100.0 == 110.0`。同场景下 main 的对账实测
  `BREAK price: average cost drift 909.1 bps > 25.0 bps`,且那条刚按 mark 开出的腿账面浮亏 −1850;
  修复后 clean、浮亏 0。`BreakKind.PRICE` 此前结构性地看不见:全仓仅两处断言它,两处都用手工构造的
  `FakeBroker`,没有一处让真的 `PaperBroker` 参与过这场比较。
- **探针**(ADR-0012):`tests/probes/test_qs_7hjy.py`,红版先于修复单独提交(`620e1805`),修好后
  XPASS 逼回来摘标记,现为永久回归守卫。四条阳性对照里两条专治**假修复** —— 「反号就贴成交价」会让
  主张变绿而把减仓那格弄坏,「一律贴成交价」会把加仓那格从 15.15 变成 20.2。这不是纸上推理:
  跑了变异验证,**5 个非等价变异全部被抓**(假修复 / 一律 fill_price / 还原原缺陷 / 两分支对调 /
  阈值改 2x);2 个存活变异(`>=` 换 `>`、改用 keeper 的 `new_qty` 符号式)已证明与本实现**等价** ——
  前者要求 `abs(qty_delta) == abs(existing.qty)`,那意味着 `new_qty == 0.0`(IEEE754 下 `a + (-a)`
  恒为 0,2×10⁶ 随机双精度实测最大偏差 0.0),已被上面的 flat 分支 pop 掉,不可达。
- **票面外、已另立票**:`PaperOptionsBroker._upsert`(`src/quant/broker/paper_options.py:492-496`)带着
  **逐字同形**的缺陷,且后果更重 —— `_margin_of` 只对 `qty < 0` 的腿求和、`market_price` 缺失时回落到
  `avg_price`,而反手正是**制造空头腿**的动作,于是会**少留抵押品**并把强平线往外推。实测开多 10 @500 →
  卖 15 @900 得到 `avg=500.0`(应为 900.0)。已立 **qs-9f45**(P1,`discovered-from:qs-7hjy`),
  本 PR 刻意不碰 —— 那是 margined venue,行为改动需要独立评估。

## 2026-08-10 · CN 公开取数口 + 删 14 处 layer-gate 规避 + 白名单 6→0(qs-e1nu.7,#665)

- **修复(规避)**:`tests/data/test_layer_discipline.py` 的 raw-marker 扫描按**字符串常量**匹配,
  于是 `_CN_ENV = "CN_" + "DATASET"` 把 `CN_DATASET` 拆成两个常量,谁都不命中——闸门变绿,
  访问原样。全仓 **16 处**这么拆 env key,其中 **14 处**折出来的是 `RAW_MARKERS` 里的
  `CN_DATASET`,才是真正规避了闸门(13 个 pod 文件的 `_CN_ENV` + `research/cn_industry_st_e2e.py`
  的 `_CN_ROOT_ENV`);podH:100 / podK:100 的 `"FORNAX_" + "DATASET"` 也是拆的,但 `FORNAX_DATASET`
  从来不在 `RAW_MARKERS` 里,**从来不是命中**——上一版这里写 16 是把两件事加在了一起。
  **今天 14 处全为 0**(用同一把扫描器跑 `origin/main` 得 14,跑本分支得 0)。
- **守卫加固**:`test_no_split_marker_evasion` 从「只折两段相加」改成**递归常量折叠**:任意深度
  `+` 链、`join` / `%` / `.format` / f-string、`Path(a) / b` / `os.path.join` / `os.sep`、
  `bytes.decode`、字面量切片、`chr`、以及**单次赋值的字面量名**(变量中转)。18 种绕法的命中表
  **4/18 → 18/18**(旧版连 `"CN" + "_" + "DATASET"` 都漏——外层 `BinOp.left` 是 `BinOp` 而不是
  `Constant`,整个节点被跳过)。同时加了正/负对照:`ASSEMBLY_FORMS` 十五种拼法必须全被抓,
  `RUNTIME_EXPRESSIONS` 四种普通代码必须全不报。**它抓不到什么写在 docstring 里**——只在运行期
  才存在的值(`os.environ["HOME"] + "/dataset"`、从数据文件读、base64)照样过;这道闸挡的是手滑
  复发和懒得绕,不是有意规避。豁免集与常量扫描对齐(`src/quant/data/**` + `DATA_LAYER_TOOLS`),
  否则数据层自己的诚实路径会被它报出来。
- **新增**:`quant.data.cn_ashare` 的公开取数口——`cn_root()` / `cn_archive_root()`(env key 只在
  这两处读)、`cn_index_components()` / `cn_pit_universe()`(PIT 成分长表与 date×code 掩码)、
  `cn_index_close()`、`cn_iter_price_frames()` / `cn_price_frames()` / `cn_price_panels()` /
  `cn_adjusted_close()`(`close*factor`、丢 `paused` 行、UTC 索引)、`cn_axis()` /
  `cn_axis_shards()` / `cn_axis_available()`(mtss / billboard / locked_shares / call_auction /
  margin / holder_num / fin_forecast / industry_pit / is_st / valuation / fin_indicator 十一条
  参考轴,一张表代替十六处手写路径)。`cn_axis_shards` 保留 podJ 需要的**分片流式 + 列裁剪**:
  call_auction 是 11 分片 1052 万行,一次性 concat 会把研究机打爆。`cn_mtss` / `cn_billboard` /
  `cn_fin_forecast` 改为委托 `cn_axis`,不留第二份实现。
- **变更**:20 个文件改走公开口(13 个 pod 文件 + 7 个 e2e 脚本)。原则是**只把路径解析和公共变换
  搬走,pod 自己的那几行原样留下**——podI 的 `at_limit` /流动性中位数、podF2 的 money→amount→
  volume 偏好、podB 的 `factor` 缺省与 volume/money 回退,都还在 pod 里,因为它们本来就不共用。
- **收缩**:`LEGACY_RAW_READERS` **6 → 0**(空集)。那六个 e2e 脚本各自只有**一处** marker——
  就是那行 archive-root 表达式;换成 `cn_root()` / `cn_archive_root()` 后解析到同一目录。
  `cn_ashare_smoke_e2e` / `cn_factors_e2e` 顺带把 `daily/price`、`daily/valuation`、
  `financials/indicator.parquet` 三条子路径也收进访问口,所以整个 `research/` 现在零手写 raw 路径。
- **验证(数值不变是硬判据,不是形容词)**:
  - `tests/probes/test_qs_e1nu_7.py`(32 条)把**每个旧 loader 的函数体逐字钉在测试里**,在带
    停牌行、缺 `money` 列、缺整份 parquet、多指数成分重叠的合成 jqdata 树上与新访问口
    `assert_frame_equal(check_exact=True)`。「逐字」是可核的:AST 归一化(去 docstring、模块全局
    换参数名、丢 `print`)后,13 个 `legacy_*` 里 **12 个与 `origin/main` 上 17 个 pod 函数逐一
    相等**(`legacy_pit_universe_single` 一个人对上 podF/podF2/podI/podJ/podL 五份);第 13 个
    (smoke e2e)多**一处已声明的偏离**——把 `print` 消费掉的 `fac_lo`/`fac_hi` 改成返回值,写在
    它自己的 docstring 里。**上一版有一处未披露的删改**:`legacy_pit_universe_union` 少了 podD 的
    `comp["code"].map(_norm_code)`。现已加回,并且「它在成分文件上是恒等」不再是注释而是断言
    (`test_pod_d_norm_code_is_the_identity_on_component_files`,真档案上的计数进收据)。
  - 新钉五处上一版漏掉的:**podB 的长表**(`cn_index_components` vs `_load_components`,断言行数
    ——`pivot_table` 会把重复行折成同值,去重只在长表行数上可见,所以第 113 行那句
    "the union must de-duplicate" 之前是空头支票);**podK 的取数规则**(见下);**流式缝**
    (`cn_iter_price_frames` 拉一次只读一个文件,数 `read_parquet` 调用次数);**smoke e2e 的
    factor 区间**(本轮唯一动了算术、不只是 I/O 的改写);**「有 parquet 但缺必需列」**(旧
    fixture 只有「整份文件都没有」和「缺可选列 money」两种,必需列缺席这条契约从没被验过)。
  - 变异测试:删去重 / 丢 `dtype=float` / 脏值改成 coerce / 让迭代器变 eager / 把折叠退回两段 /
    去掉字面量环境 / 丢掉 `fields` 面板 / `need` 忘掉 adjust 列 / 让成分码变裸码——**9 条改坏
    9 条被杀**。头两条在上一版是存活的;`need` 那条在补「有 parquet 但缺必需列」的档案之前也
    存活,说明那个形状原来根本没被验过。
  - fornax 真实档案(5511 只 / 2005-2026)上重跑等价性:**验证脚本本身进仓**
    (`research/qs_e1nu7_fornax_equivalence.py`),它一边放 `main` 上的 loader 原文、一边**导入
    本分支 pod 模块真身**来调,比的是交付代码路径与替换它的代码路径,而不是数据层的两种复述。
    收据 `research/logs/qs_e1nu7_fornax_equivalence.json`:**16 条全 equal**,并带 provenance
    (时间 / host=fornax / python 3.12.13 / pandas 2.3.3 / numpy 2.4.6 / pyarrow 24.0.0 /
    archive root)与**八个被认证文件的 sha256**——自报的 commit 没法核,内容哈希可以。
    (顺带:第一次跑出来的收据把 commit 写成了 `bb0e2b80 "ignore nested framework repo quant/"`
    ——纯目录部署没有 `.git`,`git` 一路往上找到了别人的仓;已改成只在 toplevel 就是本仓时才信
    git,否则退回 env 并在 `commit_source` 里讲明。)
    关键数字:podB 长表 332,886 行(去重前 345,560,**去重真的动了 12,674 行**)/ 3557 码;
    `_norm_code` 在 3557 个成分码上**恒等**(0 例外);podD (close, money) 双 [5215, 2006],
    列普查 `money_and_factor=2006, money_no_factor=0`——**「有 money 没 factor」在真档案上是 0
    个**,所以列判据那次合并确实动不了任何名字;podI zz1000 [2831, 2781] / nan 5,138,308 /
    at_limit 194,884、hs300 [5138, 939] / nan 3,326,664 / at_limit 81,726(与旧收据逐位相同);
    podJ 2782 份帧 0 处不等、七张面板 [5215, 2782];call_auction 11 分片 10,523,038 行;
    000300 收盘 `close_dtype=float64`、`n_non_numeric=0`,所以 podK 的 coerce 与新口的 raise
    在它跑过的每一个字节上同值。上一版收据是 PR 首个 commit 时代的产物,此后
    `cn_adjusted_close` 从两次调用合并成一次(turnover 那路的列判据从 `{date,paused,money}` 变成
    `{date,paused,close,factor}`),它认证的正是那对面板,所以那张收据已经不作数。
- **内存(更正上一版的说法)**:上一版写「要并排持有帧的调用方(podB/podI/podJ/podF2)显式调
  `cn_price_frames` 自己付这个代价」——**只有 podJ 在 `main` 上本来就并排持有**;podB /
  podI / podF2 / `cn_ashare_smoke_e2e` / `lot_feasibility` 在 `main` 上都是**一次一份**,是本 PR
  把它们改成了 O(n) 帧全列(podI 的 zz1000 是 2781 只 × ~2831 行 × 十几列,按模块自己的估法
  ~1GB,而且跑在**借来的**机器上)。现已把流式缝 `cn_iter_price_frames` 暴露出来,这五处回到
  一次一份;`cn_ashare_smoke_e2e` 改成一趟 `cn_price_panels(fields=("factor",))` 同时拿到面板和
  factor 区间。podJ 保留 `cn_price_frames`——它的 `_price_panels(frames)` 真的需要并排,而且它
  在 `main` 上就是这样。
- **行为变更(不是等价替换,单独记)**:
  - `research/alpha_zoo_e2e.py` 原本是 `Path(os.path.expanduser("~/dataset"))`——**硬编码、不看
    env**;现在是 `cn_archive_root()`——**读 `FORNAX_DATASET`**。实测 `FORNAX_DATASET=/mnt/other`
    时 main 仍解析 `~/dataset/stock_data/us`、本分支变 `/mnt/other/stock_data/us`。语义从「硬编码」
    变成「env 可覆盖」,这是改进,但它不属于「一行根路径替换、逐字节等价」那一类。
  - `cn_index_close()` 沿用 podH 的 `to_numpy(dtype=float)`:close 有脏值时**抛异常**;podK 原来
    是 `pd.to_numeric(errors="coerce")`(脏值→NaN)。对指数点位来说抛出是对的(NaN 会一路漏进
    beta),但对 podK 是行为变更,已钉在探针里,并在收据里记了真档案的 `close_dtype` 与
    `n_non_numeric`。
  - `cn_root()` 展开字面量 `~`(podK 原本就手工展开)。单向的「静默无数据 → 有数据」,改不动任何
    已交付数字。
- **已知边界**:pod 的 `results_synthetic.json` 与今天重跑的数字对不上,这是**本票之前**就有的
  漂移(`origin/main` 与本分支重跑得到完全相同的数字,而两者都与 committed 不同)——已单独立票
  **qs-qrrd**,不在本 PR 处理。`RAW_MARKERS` 只有五个串,全仓另有 19 处 `os.environ` 里的
  `*DATASET|ARCHIVE|_ROOT|_DIR|_PATH`(`QUANT_CN_EXT_DIR` / `FINRA_ROOT` / `QUANT_FOREX_DIR` /
  `FX_ARCHIVE` / `INSIDER_ROOT` …)不在词表里——既有问题,不在本票。

## 2026-08-09 · cli.py 从神接口拆成加载器 + 每包 commands.py::register(qs-e1nu.11,#668)

- **变更**:`quant/cli.py` 从 **2085 行 / 38 条顶层入口 / 51 个 `quant.*` 模块扇出 / 全历史
  47 个 commit 改过它(其中最近 400 个 commit 里 16 次)**,缩到一个 93 行的加载器,它
  **不知道任何一条命令的名字**。命令搬进
  各自包的 `commands.py::register(cli)`(data / backtest / execution / experiment /
  factortiming / papertrack / reports / review / scheduler / scout 十个包),形状照抄
  `quant.web.app` 的 `include_router`:`COMMAND_MODULES` 一包一行,没有扫盘、没有 entry
  point、没有导入顺序玄学。九域解耦审计的结论是「耦合不在依赖图里,在神接口」——没人错误
  import `cli.py`,问题是**每个包长新功能都得回来改它**。这条边现在断了。
- **变更**:`quant/reports.py` → `quant/reports/__init__.py`(`git mv`,内容一字未动),为了给
  `reports/commands.py` 腾位置。**落位由「契约」和「约定」共同决定,说清哪条管哪段**:契约
  真的排除了一个选项——`factor-report` 要够到 `experiment.capacity` 与 `reports.ensemble_lab`,
  两者都 import `quant.risk`,所以放 `quant.risk` 会闭出 `.importlinter` acyclic-siblings 禁止
  的环(实测 **8 kept / 1 broken**);但契约并没有唯一确定 `quant.reports`——另建一个薄包
  (如 `quant.clishell`)也是 **9 kept / 0 broken**。真正把命令按到 `reports` 的是**「命令住在
  拥有它的包里」这条约定**,不是 lint 规则。同理 `replay-decisions` / `shadow-diff` 落
  `papertrack`,`parse_date` / `load_us_stock_panels` 落 `quant.data.commands`(三个消费方
  experiment / papertrack / reports 都已经依赖 data)。鉴于 git 把这次移动认成
  **100% 纯 rename、0 行内容改动**,保留它是明显正确的;这里改的只是措辞。
  `uv run lint-imports` 前后同为 **9 kept / 0 broken**,`.importlinter` 文件本身一字未动
  (`git diff 5708c07e..HEAD -- .importlinter` 为空),shrink-only 棘轮完好。
- **新增**:`tests/cli/golden/cli_help.txt` —— 全 44 屏 `--help` 金样(root + 36 命令 + 2 组 +
  5 条子命令),固定终端宽度与 `info_name` 链渲染,digest 二次上锁。**搬运本身没有一次
  regold**:金样先立、后搬码,搬完逐字节不变——这就是「纯搬运」唯一诚实的定义。
  唯一一次 regold **不是搬运引入的**:开着这个分支期间 #666(qs-e1nu.31)合进 main,改写了
  `macro` / `macro-ingest` 两条 `--root` 的 help 文本(相对路径改为锚仓根),这是真实的用户
  可见变更,金样必须跟上。**「仍是纯搬运」是核出来的不是声称的**:把 main **自己的**
  post-#666 `cli.py` 当独立模块、用金样自己的 walker 渲染 → sha256
  `7a61342fc3e9bd51db…`,与本分支(加载器 + 各包 `commands.py`)渲染出来的**逐字节相同**;
  金样 diff 也只有 **7 insertions / 2 deletions**,全在那两条 help 上,44 屏 / 38 顶层入口不变。
- **新增**:两条验收探针,各带阳性对照。`tests/cli/test_cli_is_a_loader.py` 用 AST 断言加载器
  **不说任何命令名、不定义任何命令、不 import 任何 `quant` 模块**(精确 token 比对,不是子串
  ——子串会把 `show_default` 报成 `show`),并真的从包侧注册一条玩具命令跑通;
  `tests/cli/test_cli_import_is_cheap.py` 在**干净子进程**里断言 `import quant.cli` 不再拉
  duckdb / macro 源,`quant.*` 只剩 `quant` 与 `quant.cli` 两个。六次变异注入(改 help 文案 /
  删一条注册 / 在加载器里写命令名 / 在加载器里定义命令 / 加载器顶层 import 数据面 /
  改成 eager 注册)**全部被抓红**;复审又加了第七条(docsgov 退回只扫 `cli.py`),也红。
- **代价如实披露:import 便宜了,dispatch 变贵了**。省的那一侧很大且是真的——本机干净子进程
  实测 `import quant.cli` **202** 个模块 vs 旧 `cli.py` **1089**,少 **887** 个(绝对值随装了
  什么依赖漂移,**delta 才是稳定量**,所以测试里的断言写成比值而不是绝对数)。受益方是**只
  import 不 dispatch** 的进程:web、以及一堆为了拿 `cli` 对象建 `CliRunner` 的测试。
  但**真跑一条命令变贵了约 2.4 倍**:`quant --help` 从 1090 模块 / 0.42s 变成 1904 模块 /
  1.00s(best of 3,干净子进程;`quant symbols` 同量级)。根因是结构性的,不是疏忽:
  `_register_all()` 在 click 第一次发问时就 import 全部十个包,而重的**不是 `commands.py`
  自己,是父包的 `__init__.py`**——单独 `import quant.papertrack` 就 1721 个模块、
  `quant.reports` 1690、`quant.experiment` 1677,而各自的 `commands.py` 只再加约 28 个。
  AC2 禁止加载器知道哪个包拥有哪个命令名,所以注册只能全有或全无。
- **新增**:`test_every_commands_module_is_listed` —— 把注册表的反方向也焊死。原来只有正向
  (`COMMAND_MODULES` 里每一条都必须真注册)。反向缺口是**静默**的:某个包长出
  `commands.py` 却忘了加那一行,命令就直接死掉(`get_command` 返回 `None`、`--help` 不列),
  而 `docsgov.refs.cli_commands_from_ast` 用 `rglob("commands.py")` 找命令、**不与
  `COMMAND_MODULES` 对账**,于是它会把这条根本没注册的命令算成已注册,docs 里写
  `` `quant some-dead-cmd` `` 还能过闸。实测该场景下加载器的十条断言 + 金样 **16 passed
  全绿**,docsgov 报 45 个名字(正常 44)而 CLI `get_command` 返回 `None`。今天磁盘集合与
  `COMMAND_MODULES` 集合相等(10 == 10),所以这是**守卫缺口而非活 bug**;新测试负责让它
  保持相等,并带一条指向假包树的阳性对照证明这个扫描真会红。
- **修复(第三处「代码搬了、闸没跟上」,复审也没抓到)**:`.github/workflows/frontend.yml` 的
  触发路径里写着 `src/quant/reports.py`——本 PR 把它 rename 成了 `reports/__init__.py`,于是
  这条过滤器**匹配不到任何文件**,前端「OpenAPI → TS 类型契约无漂移」那道闸从此对
  `quant.reports` 的改动静默失效(web 层有 5 处 `from quant.reports import ...`,它的返回
  形状直接进 OpenAPI schema)。最有力的证据就是这个 PR 自己:合完 main 后它**确实改了**
  `src/quant/reports/__init__.py`,而 frontend job 不会被触发。改成 `src/quant/reports/**`。
- **修复**:两处「代码搬了、闸没跟上」。`quant.docsgov.refs.cli_commands_from_ast` 只读
  `src/quant/cli.py`,搬完只剩 1 个名字,docs 里每一处 `quant <cmd>` 反引号都会被判成
  「不是注册的子命令」——**不修的话闸会大声变红**(不是绿着什么都不守;真正「绿着什么都不
  守」的是上一条那个反方向的缺口)。现在扫加载器 + 每个包的 `commands.py`,44 个名字;
  `tests/probes/test_qs_zadr.py` 的路径同样更新,否则它会因为「函数不在那个文件里」抛断言
  而**红得理由不对**(它自己的 docstring 警告过的 qs-ge8a 失效模式),主张一行未动、仍 XFAIL。
- **合并 main 时解掉一个语义冲突**:#662(qs-e1nu.23)在 `cli.py` 的 `scoreboard_cmd` 里把
  `load_ledger(Path(ledger))` 改成了 `load_ledger(..., tolerate_unreadable=True)`,而本 PR
  把整个函数搬到了 `experiment/commands.py`。git 给的「取删除」能解掉文本、却会**静默回退**
  #662 的行为(`quant scoreboard` 重新会被一个坏文件打死)。正确解法是把那个关键字连同它的
  理由注释一起**移植到 `experiment/commands.py:113`**。两边都没有测试能抓住错误解法(main
  的两条 CLI 级 scoreboard 测试喂的都是可读 ledger),所以补了
  `test_scoreboard_degrades_past_an_unreadable_file` + 阳性对照:移植前实测红
  (`assert 1 == 0`,`InvalidInputException: No magic bytes found at end of file`),移植后绿。
- **同一个陷阱的第二次(#666)**:`main` 随后又走一步,#666(qs-e1nu.31)改了 `cli.py` 里
  `macro` / `macro-ingest` 的 `--root` help。同样地,「取删除」会**静默丢掉**这两条用户可见
  说明,所以照样移植到 `data/commands.py`(两条都保住「相对路径锚仓根」,`macro-ingest` 那条
  额外保住「它是**写**路径,`--root scratch` 会往仓里写且不被 gitignore」)。**这一次金样
  应当变**,验证方式见上。**结论**:`cli.py` 从「每个包长功能都得回来改它」变成加载器之后,
  它仍会因为**别的 PR 改命令**而与本分支冲突——但冲突的解法从此永远是
  「移植到命令的新家」,而不是二选一。
- **核过但不是缺口**:`config/docsgov-impact.json` 里 `src/quant/cli.py → getting-started /
  capabilities` 那条映射,在 cli.py 变成加载器后确实几乎不再被命令改动触发——但本 PR 已经在
  `a03fa409` 补了 `src/quant/*/commands.py` 的同款规则(**保留**旧规则而非替换:加载器变了
  ——比如 `COMMAND_MODULES` 多一行=多一族命令——也确实该看文档)。实测该规则用
  `fnmatch`(其 `*` **跨** `/`),十个 `commands.py` 全部命中,连假想的嵌套
  `src/quant/data/macro/commands.py` 也命中。**所以这不是第四个实例,无需改动。**
- **刻意没做**:`factor-report` 与 `reports.factor_lab` 的「同数据两把尺」(`market_exposures`
  vs `style_exposures`)未收敛,`ExposureSpec` 与 web 侧 20 处 cast 未动——那是行为改动,
  混进这个纯搬运 PR 会让复审无法区分搬了什么和改了什么。已切出 **qs-e1nu.37**。
  `cli.py:266` 的过期 `--ledger research/ledger` 默认值与 `cli.py:827` 的错 help 文本
  **逐字节原样搬走**:它们属于 qs-e1nu.9,在这里顺手修会夺走那张票的红探针。
- **残留(已知、未修,不假装修了)**:
  1. **dispatch 的 2.4x / 1904 vs 1090 模块是设计固有的**(见上)。优化路径清楚但需要另一张票:
     每包一份轻量 `COMMAND_NAMES` 索引(轻到不 import 包本体就能读),让 `get_command` 只
     import 命中的那一个包而不是十个。它有自己的验收标准,不该混进这次纯搬运。
  2. **新包仍需改 `cli.py` 一行**(已在 `test_cli_is_a_loader.py` 的标题与首段写准)。这是
     「显式注册」换来「参与者一屏可读」的定价,不是遗漏。
  3. **`tests/review/test_review_module.py` 用 `glob` 而非 `rglob`**,子包能逃逸:复审实测建
     `src/quant/review/_mutantpkg/__init__.py`(import adapter + click)后仍 **4 passed 存活**。
     `quant.review` 今天是扁平的,且 glob-only 是**从旧的两条测试继承**来的、不是本 PR 引入,
     所以低危;但新测试 docstring 里「包内没有任何别的模块 import 它」这句的作用域确实被
     `glob` 限窄了。
  4. **加载器里按模块路径(而非命令名)做 per-package 特判**不会被十条断言抓住,只有
     `MAX_LOADER_LINES=150` 兜底。属于设计取舍。

## 2026-08-09 · 宏观仓的相对根让每个 Sharpe 跟着 cwd 走(qs-e1nu.31,#666)

- **修复**:`short_rate_series` 建的是 `MacroStore(root="market_data/macro")` —— **相对路径**,
  按进程 cwd 解析,而 `MacroStore.__init__` 会把它 mkdir 出来,`load_macro` 随后发现是空仓就
  **从 vendor 取**。它是 `run_experiment`(`harness.py:640`)的融资费率来源,所以**从仓根以外
  的任何目录跑批 = 静默联网 + 判决数字漂移 + 在别人目录里建树**。qs-e1nu.14(#660)用真 vendor
  实测:从 `/tmp` 跑创建了 `/tmp/market_data/macro/UST3M.csv`(114KB),融资费均值
  `0.005739 → 0.000555`,每条 Sharpe 跟着动。(**这个 0.005739 量在一条 2010-2019 的 B-day
  日历索引上**,2607 天;baseline golden 钉的 `financing/mean_rate_over_panel` 走的是面板自己的
  2516 个交易日,值 `0.005734`。同一条 UST3M、两条索引,差 5.4e-06,引用时要带索引。)
  修后实测:baseline golden 三个 case(`low_vol_long` / `momentum_12_1_ls` / `high_52w_long`)
  从仓根与从临时目录跑,verdict / Sharpe / financing_rate **逐位相同**且与 #660 的 GOLDEN 钉
  一致,vendor 调用数 0/0,临时目录未被污染。
- **变更**:`MacroStore` 的相对 `root` 现在锚在 `PROJECT_ROOT`(AST 计数:仓内 18 个**字面**
  调用点都写着 `"market_data/macro"`,它们说的都是「committed 那个仓」;绝对字面调用点 0 个);
  绝对路径照旧。注意还有 43 个调用点的 root 是**变量**而非字面量 —— `quant macro` /
  `quant macro-ingest` / `scripts/seed_macro_data.py` 的三个 `--root` 默认值就在这一类里,
  grep 字面量看不见它们(所以第三个默认值第一轮被漏掉了)。建仓对象**不再 mkdir** —— 目录推迟到
  写路径(`write` / `record_fetch`)才建,只读调用方(web dataset 列表、offline 的短端利率)不会
  因为「问一句有没有」就在别人的树里留下空目录。
- **`PROJECT_ROOT` 不是无条件 cwd 无关的**:`quant.config._resolve_project_root` 在 pip 安装态
  (`parents[2]` 找不到仓标记)会回落到 `Path.cwd()`。那种宿主上换 cwd 依然拿到空仓 —— 但读已经是
  offline,于是退成 `default` 4% 兜底、标签也如实说 `default`,而不是顶着 `ust3m` 静默重取。
  锚定杀掉的是源码 checkout 里的 footgun,offline 杀掉的是它**静默**的那一半(全宿主)。
- **新增**:`load_macro` / `macro_panel` 的 `offline=` —— 只服务仓里已有的,不建 source、
  不取 gap、也**不记 fetch envelope**(记了会把没取过的窗口标成已覆盖)。判决路径要的就是
  这个模式:一个「可能被 vendor 应答、也可能没有」的数字不可复现。同时给
  `short_rate_series` 加 `store=` / `allow_network=`,默认 offline。
- **变更**:`source` 标签在 `short_rate_series` 这一层能区分缓存与网络。此前无论缓存命中还是
  联网重取都返回 `"ust3m"`(它标的是哪条**序列**应答,不是从哪个**仓**读),
  `assert source == "ust3m"` 这类守卫在重取时照样绿 —— #660 只能靠「数字动了而标签没动」反推。
  vendor 应答现在标 `"ust3m:network"`,且只有显式 `allow_network=True` 才可能发生。
  **`allow_network=` 没有生产调用方**,它存在是为了让缓存臂有个可对照的网络臂(否则「能区分」
  是句不可测的话);对 committed 仓它还是**惰性**的 —— 该仓记的 fetch envelope 是
  1970-01-01..2037-02-27,仓里任何调用方建得出的索引都落在里面,`_gaps` 恒空 ⇒ 即使传
  `allow_network=True` 也不会真取,标签仍是 `ust3m`。只有 envelope 盖不住窗口的仓(实践中=手工
  造的空仓)才走得到 `ust3m:network`。
- **文档**:`quant macro` / `quant macro-ingest` / `scripts/seed_macro_data.py` 三处 `--root` 的
  help 补上「相对路径锚在**仓根**而非 cwd」——语义变了,help 原文(`Macro CSV store root`)不变
  就等于没说。后两者是**写**路径(`load_macro` → `store.write` / `record_fetch`),故额外点名
  `--root scratch` 会往 `<repo>/scratch` 写。**故意不把 `scratch/` 加进 `.gitignore`**:根
  `.gitignore` 现在只有 `notebooks/_scratch/` 与 `/SCRATCH.md`,加一条等于默许往仓里写并把它藏起来;
  留着不忽略,`git status` 会当场喊出来,这正是想要的显眼。
- **新增**:`tests/probes/test_qs_e1nu_31.py`(ADR-0012)—— 六条主张 + 四条阳性对照,零联网
  (vendor 缝换计数桩 + socket 守卫,「零联网」是数出来的不是承诺的)。红态提交 `dbb3a9cb` 当时
  是五条主张 + 四条对照;`test_run_experiment_is_cwd_invariant_and_offline`(端到端那条)是绿态
  补的,它对 main 的 src 同样红。红态实测:11 红 / 25 绿 → 修后 36 全绿(同一 scope)。另有
  `tests/macro/` 的契约测试(相对根锚定 / 建仓不碰盘 / offline 三态)。
- **已知未修**:`run_experiment` 把这个标签**丢掉**(`harness.py:640` 的
  `_rate, _ = short_rate_series(...)`),ledger 的 `financing_source` 一律记 `"explicit"`,分不出
  「真曲线」与「4% 兜底」。更强的事实:`financing_charge()` 是 `FinancingCharge` 的唯一构造点,
  只硬编码产出 `"self-financing"` / `"default"` / `"explicit"` 三个值 ⇒ `FinancingCharge.source`
  类型注释里那个 `"ust3m"` **全仓不可达**。所以验收判据第二条只在 `short_rate_series` 这条缝上
  达成,**尚未接到 verdict/ledger 路径** —— 另立 qs-e1nu.33,因为接通它要 regold
  `test_baseline_golden.py` 的三个 `financing_source` 钉,改 golden 钉的语义该带自己的 regold
  证据单独走一条 PR。
- **未在本 PR 修的同族问题**(均已立票,非本 PR 引入):qs-i8p3 —— `rates.py:91` 的 `.ffill()`
  把最后一个已知值推满窗口,于是**尾部截断是静默的**:`covered` 仍算 1.0、标签仍是干净的
  `ust3m`。本轮独立复现(committed 仓拷到 tmp 后按季逐点截尾,同一条 IDX,零联网):16 个截点
  全部 `covered=1.0` / `source='ust3m'`,而均值落在 `0.000344`~`0.001745`,对诚实值 `0.005739`
  是 3~17 倍的漂移 —— 标签一动不动。(票里记的 `0.000458` 对应复审当时那个截点,截点日期未记录,
  故此处引自己复现的区间。)缺失 / 损坏 / 空仓 / 头部缺口都诚实标 `default` 或
  `ust3m+default(50%)`,只有尾部这条腿哑。qs-z040 —— 同一个相对根 footgun 还有
  `FactorReturnStore` / `SentimentStore` / `CsvBarStore` 三份,最后一个在 `research/` 有 33 个
  相对调用点,而它是 **bar 仓**,换仓拿到的不是「没数据」而是「另一份数据」。

## 2026-08-09 · 记分板投影诚实性:未申报的 arm 不再冒名榜首(qs-e1nu.23,[#662](https://github.com/ChiChasesCheese/Quant-Stroller/pull/662))

qs-hbo7(#650)的诚实重判在**投影侧**留了三条尾巴。共同点是**日志是对的,读法是宽松的**——
所以修的全是读模型,append-only 日志一行未动。按 ADR-0012 探针先行:先提交红版(4 条 strict
xfail 全红 + 5 条阳性对照绿),再修,主张转绿后摘除 xfail 成为回归守卫。

- **`arm` 空被 `fillna("strategy")` 静默追认成候选策略臂。** 把「不知道」读成「候选」是宽松方向,
  而宽松正是一张存在意义就是让多重检验可见的表绝不许有的。代价可数:`quant scoreboard` 至今把
  `top_overlay_rig` 的 **PASS 1.010** 排在整个 overlay 段第一 —— 那是 `research/top_overlay_e2e.py`
  自己 docstring 里写着「an upper bound proving the rig, **never a result**」的 look-ahead oracle
  行(重跑够不到它们:`n_trials_effective` 5/10 vs 同族 control 的 30-45,`benchmark_sharpe` 还停在
  旧值)。现在 `arm` 空 = **未申报**,既不是 control 也不是候选。
- **降级只落在两条窄判据上**,不是「一刀切掉整个 pre-arm 时代」(那会掏空 143 族里的 122 族,
  一张没人读的表不是更严的表):(1) **该 family 已经会申报 arm 了** —— 兄弟行都申报了而它始终沉默,
  那是陈旧不是 legacy(杀 `top_overlay_rig` 两行 oracle);(2) **stack 是 `overlay`** —— overlay 的判决
  天生是比较性的(ΔSharpe vs 裸腿),一行不说自己站哪侧就撑不起这个主张(杀 `top_cn_issuance`:
  六行 `arm` 全空,仅有的两个 PASS 是 `_base_voltarget` / `_guard_nearhigh`,而姊妹 family 里**完全
  相同的 exp_id 后缀**被显式申报为 `arm="control"`)。`benchmark_sharpe` 分辨不了这件事——rig 给对照臂
  也写 `benchmark=`。alpha 的判决是「vs 零」,是哪只臂不改变那个数字的含义,所以判据 (2) 停在 overlay。
- **候选池为空的 family 留在榜上**,`n_runs` / `cum_trials` / `aliases` 一个字不动(诚实 N 绝不缩水),
  但所有会陈述**结果**的列(`sharpe` / `verdict` / `blocked_by` / `dsr_prob` / `beats_control` /
  `deployable` / `unreviewable`)按未申报呈现:`verdict` 读作 `UNDECLARED`,`sharpe` 空。`unreviewable`
  也在里面 —— 它是**从被掩掉的那一行派生出来的 claim**(`True` 说「这个 PASS 复核不了」,`False` 更糟,
  它在说「这一行没问题」),留着会让读者以为那一行仍有判决可谈。新增 `arm` 列(CLI / web / **文档站
  `_SCOREBOARD_COLS`** 三面一致),读者一眼看得见榜首那一行到底是不是申报过的候选。
- **三个投影全部改从候选池派生,不再各判各的。** `scoreboard` 之外还有两个面在自己挑「family 的最好
  一行」,它们才是宽松被悄悄撤销的地方:
  - `report.staged_alpha_report` 的阶段一/三直接筛 `ledger[verdict=="PASS"]`,于是被降级的行在**同一份
    markdown** 里复活成「可部署 lead」——实测活账本 **14 条 PASS / 12 条 lead**,头条正是
    `top_overlay_rig` **+1.01** 那条 oracle(还有 `macro_vol_target` ×3 与其别名 `mvt_mom` ×3 各占一个
    lead 位),而阶段二的表里同一个 family 印着 `UNDECLARED`;两段走同一个 `ScoreboardResponse` /
    同一个 Streamlit tab,自相矛盾会同屏出现。改读投影后:**4 族 PASS / 4 族 lead**,三个名字全部消失,
    单位也从「条(run)」变成「族(canonical family)」,与阶段二表体同源。
  - `alpha.catalog.join_ledger_status`(喂 `/api/reports/factor-catalog` 和文档站因子目录)对 `arm` 全盲。
    **实测这不是潜在分歧而是活的**:同一份主账,目录报 **8 个 PASS** 对记分板的 4,并把 `top_overlay_rig`
    以 **1.010** 挂在头条 —— 正是记分板刚停止呈现的那一行。候选判据现在由**调用方注入**
    (`candidates=candidate_rows(ledger)`),而不是 import:`.importlinter` 的层序把 `quant.alpha` 排在
    `quant.experiment` **之下**,这个模块够不到那条规则。有行但无候选的 family 报 `UNDECLARED`(不是
    `untested` —— 搜索发生过,`n_runs` 照旧全数计),规则本身收口到 `ledger.candidate_rows`。
    `catalog_table`(同模块的 deps-light 组合入口)一并透传候选池:它没有生产调用方,但它是公开、
    有测试、且模块 docstring **曾指着它说**「web 端点原样提供这张表」的那一个 —— 而 web 端点其实
    自己组合以便传候选池。一个没收窄的公开函数正是下一个接面把宽松那版拿回去的路;现在省略候选池
    是调用点的**可见**选择。那句陈旧的 docstring 同时改掉。
- **`load_ledger` 的并发读容错,收紧成「调用点显式 opt-in」。** ADR-0004 买的是无锁并行写,代价付在读侧:
  三个脚本同时追加主账时 duckdb 抛过 `TProtocolException`(事后串行重读干净、无文件损坏)。**竞态靠重试
  消解,这条对所有调用方一视同仁**,也就是生产那个症状的全部修复。真正需要选择的是「文件**持久**读不动」
  时怎么办 —— 而那恰是计费路径最该拒绝的时刻:
  - 默认 `tolerate_unreadable=False` = **抛**(main 的行为)。在修复前的那个 commit 上、用
    `test_the_billing_path_refuses_to_charge_from_a_broken_ledger` 的同一个 fixture 实测:
    `family_history` healthy 返回 `(40, 0.129)`,弄坏其中一个文件 → **`(30, 0.100)`,不抛异常,
    只有一条 warning** —— 少收 25% 的多重检验 N,而这个被缩小的 N 会经 `finish_experiment` 永久写进
    append-only 日志;修之后同一步抛 `duckdb.Error`。(此处早先写的 `0.153` 是另一次 ad-hoc 试验的
    离散度,拿这个 fixture 复现不出来 —— 已改成能复现的数;载重的那个数 40→30 两次一致。)同理
    `scripts/refresh_ledger_mirror.py`:它把读到的东西**写成**云端读的那份镜像,静默降级 = 提交一份被
    截断的历史。
  - 展示面显式 opt-in(`quant scoreboard` / web 三个 router / docs hook 两处 / Streamlit / desk report
    card):一个坏字节不许让整页变白,而它们不给任何人计费。每个被丢掉的文件在 `LedgerReadDegraded`
    警告里**点名**。
  - 降级读改为「逐文件探明坏的 → 幸存者**一次**读回」,因为 `pd.concat` 会把 duckdb 的 `Int64` 上转成
    `float64`(`realized_beta_eligible` `boolean`→`object`),那是一条没人测过的行为分叉。实测 478 文件
    主账(3 次中位数):健康 glob 0.103s vs 降级两趟 0.517s,两条路径 `DataFrame.equals` 为 True、
    dtype 零差异。
  - 如实说明:`record()` 的临时文件是 `.{exp_id}.{pid}.tmp`,不匹配 `*.parquet`,所以生产那个异常不是读到
    半写 parquet,而是 duckdb 对 churn 中目录做 listing 的竞态;测试用截断文件覆盖的是**同一条容错路径**,
    不声称复现了那个异常。**留下的成本**:一个持久损坏的文件会让此后每一次容忍读都先付 3 次失败 glob +
    100ms backoff —— 这是重试的代价,换的是竞态自愈;它意味着坏文件必须由人清掉,而不是被读侧养着。
- **候选池收窄引入的一条新崩溃路径,两个投影都堵掉。** `idxmax` 现在跑在子集上,若某 family 的候选行
  `sharpe` 全是 NA 而非候选行有真值,`idxmax` 返回 NaN、`df.loc[[nan]]` 抛 `KeyError`(并伴随 pandas
  承诺将来改抛的 `FutureWarning`)。经 harness 不可达(`test_ledger_sharpe_is_finite` 是硬闸),但
  `union_by_name` 会把缺 `sharpe` 列的旧 parquet 读成 NULL。现在退回该候选池的第一行当元数据载体
  —— 仍然绝不去借非候选行的分数。
  **`join_ledger_status` 有完全相同的一行**(`pool.groupby("family")["sharpe"].idxmax()`),而它的
  `pool` 正是本票刚刚收窄的那个,所以同一个缺陷同一次被引入了两处;只修记分板那处等于把 bug 从一页
  挪到另一页,何况这条路上的 `KeyError` 会把整个 `/api/reports/factor-catalog` 打成 500(不是只掉一族)。
  两处各有测试,`_best_per_family` 与 `_headline_index` 是同一条规则的两侧。

**动投影不动日志(ADR-0004)**:append-only 日志一行未改,`UNDECLARED` 永不写回 parquet,
`family_history` / `_cumulative_trials` 一个字未动 —— 被降级的行照旧全额计费,搜索真的发生过,
免它的费才是宽松方向。主账里那两行 oracle 的**物理**去留(retire vs 留档标注)是 owner 对日志的决策,
不在本票;投影只负责不呈现。

**验证**(同一份数据,origin/main 投影 vs 本票投影):canonical 主账 478 行 / 143 族,
**PASS 7 → 4**(消失的三行:`top_overlay_rig` 1.010 oracle、`top_cn_issuance` 0.494 对照臂、
`macro_vol_target` 0.785),family 数 143 → 143 一族不少;**`sum(cum_trials)` 13758 → 13758、
`sum(n_runs)` 478 → 478 逐位不变,且 143 个 family 的 `family_history()` 返回值与 origin/main
逐元素相同**(每次改动后重跑)。榜首位移仅 1 例且判决不变(`xs_momentum` 0.531 → 0.287,
两端都是 REJECT)。overlay 段新的第一名是申报过的 `vrp_multihorizon_realvol` 0.987 REJECT。
staged 报告 **14 条 PASS / 12 条 lead → 4 族 PASS / 4 族 lead**;因子目录 **8 PASS → 4 PASS**。
git 镜像 `research/ledger_snapshot.parquet` 上 PASS 7 → 3(它比主账旧,三个 `top_*` 姊妹族的 arm
申报还没同步进镜像)。全量 `uv run pytest` 绿,`mypy src` 无 issue。

**明知未做,记在这里**:

- `arm=""`(空字符串,不是 NULL)`notna()` 为真,于是被当成「已申报但不是 strategy」而降级,却渲染成
  空白而不是 `undeclared`。经 harness 不可达(`run_experiment` 的校验会抛),但 `record()` 不做校验。
- `best["stack"].map(list(STACKS).index)` 在 `stack=""` 时抛 `ValueError: '' is not in list`。main 上
  同样存在,与本票无关,不在本次范围。
- 主账里那两行 oracle 的**物理**去留(retire vs 留档标注)是 owner 对日志的决策,不在本票;投影只负责
  不呈现。

## 2026-08-09 · EODHD 凭据泄漏的四条残余:异常链根治 + 第四模块设防 + 正则引号(qs-e1nu.18)

qs-wm55(#637)的 re-review 留下 N1-N4,四条都有最小复现,四条在 #637/#642 之后**全部仍活**
(本票开工时逐条复跑确认,不是照抄评审)。#637 关掉的是**顶层消息**;这四条是同一个泄漏面上
它没够到的部分。

- **N1[MED] 异常链**:`requests` 的传输失败不是一个异常,是**一串**。`HTTPAdapter.send` 在
  `except MaxRetryError as e:` **内部** `raise ConnectionError(e)` 且不带 `from` —— 于是带
  `api_token=<key>` 的 URL 住在 `__context__` 挂着的 urllib3 原件里,就地改顶层 `args` 永远够不到。
  新增 `quant.config.redact_exception_chain()`:走 `__cause__` **和** `__context__`(两者可指向
  不同异常,可达集是图不是链,带 id-set),逐个脱敏。接进 `data/provision.py` 与
  `sources/eodhd_eod_src.py` 两处。**这条泄的是活 key** —— 传输失败在 key 还有效时就会发生。
- **N1 的另一半,以及为什么不是 SecretStr**:裁决前先量。对真 requests+urllib3 失败(连一个关着的
  本地端口,适配器路径,`--tb=long`)实测,pytest 渲染里 key 出现 **12 次**;其中**只有 1 次**
  在异常消息里(`__context__` 那一跳 —— 顶层那次 #637 已经关掉),**11 次是帧实参**
  (urllib3 的 `url=`、requests 的 `params=`/`kwargs=`、以及 literal 的 HTTP 请求字节)。
  链式脱敏把 12 → 11。裸 `requests.get`(绕开所有适配器)是 13 → 加上报告 hook 后 0。
  **`SecretStr` 一次也关不掉**:`requests` 必须拿到明文
  才能鉴权,`params` 里注定是明文,URL 里注定内嵌它 —— SecretStr 关的是 `repr(settings())` /
  pydantic `ValidationError` 那条**另外**的向量(那正是 qs-08h7 note 给它的范围)。
  所以本票走链式脱敏,**不**顺手做 SecretStr;若 qs-08h7 将来要做,爆炸半径是 7 个读取点
  (`config.py:82`、`scheduler/flows/daily.py`、三个 EODHD 源、`provision.py`)+ 4 个测试 + 2 个
  research 脚本,仓内现有 `SecretStr` 用法为 0。
- **剩下那 11 次**由第二层关掉:`tests/conftest.py` 的 `pytest_runtest_makereport` wrapper 在
  **渲染出来的报告文本**上再脱敏一次。刻意只作用于 pytest —— CPython 自己的 traceback 打印器
  渲染源码行但**不**渲染帧实参,所以脚本里逃出去的异常没有这条向量,pytest(以及
  `--showlocals`、IDE 调试器)才有。只在文本真的变了时才改写,普通失败保留 pytest 的富对象
  (把每份报告拍平成字符串是整套失败诊断的实打实降级),并附一行说明,免得谁的测试主题本来就是
  token 值时对着被编辑过的 diff 猜。
  **据实说清覆盖面**:结构性根治是把凭据移出 query string(需要 vendor 支持 header 鉴权),
  这不在本仓可及范围内;本票关掉的是「凭据进入人会读到的文本」这条路,不是「凭据不在内存里」。
- **N2[LOW-MED] 第四个持凭据模块**:`macro/sources/eodhd_indicator_src.py:72` 的 `requests.get`
  (params 含 `api_token`)**没有 try**,传输异常原样带着 query string 逃逸。另外三个 EODHD 模块
  自 qs-wm55 起都设了防,这个漏了。现在包 try → 脱敏整链 → 抛 `MacroAccessError` 保住该模块
  「每个失败都点名 endpoint」的契约,`from exc` 保住(已脱敏的)传输细节。
- **N3[LOW] 正则的引号盲区**:值字符类 `[^&\s"'<>]+` 把引号排除掉,又只认 `=` 分隔 ⇒
  `eodhd_api_key='SECRET'`(**pydantic 真 repr 的形态**)与 JSON / dict 形态**一个字符都不匹配**,
  整条原样透出。改成五个捕获组(标识符 / 分隔符 / 开引号 / 值 / 闭引号),分隔符与引号原样保留
  ⇒ 脱敏后的行仍读得出它本来是 JSON 还是 repr。分隔符收紧成两形(见下面的 F2)。
  值段保持 `+` 而非 `*`:`eodhd_api_key=''` 因此**原样保留**,不会被打扮成 `'***'` ——
  「没配」和「配了是秘密」是两种诊断,只有后者值得藏。
- **N3 的另一半在测试里**:`tests/core/test_config.py::test_a_prefixed_identifier_is_covered` 的
  docstring 声称覆盖「config repr」,喂的却是 `Settings(EODHD_API_KEY=s3cr3t-live, …)`
  —— 大写 + 无引号,**真 repr 永远不会产出这个形态**。假信心:它承诺的那个形态,当时正好是
  唯一漏的那个。docstring 收窄成它真正测的东西(env dump),真 repr 形态改由探针从
  `repr(Settings(...))` **取材**断言,再也无法与 pydantic 的实际输出漂移。
- **N4[LOW] 记录性**:`requests.RequestException` 继承 `OSError`,而 `OSError` 用 **>=2 个位置参**
  构造时把前两个缓存进 `errno`/`strerror`,`__str__` 读的是**那两个属性**不是 `args` ⇒
  「改 args 来脱敏」这个惯用法**一声不响地什么都没做**。`requests` 今天恒用单个位置参构造,
  **没有活的泄漏路径**,所以不硬造一条:探针钉住机制本身,`redact_exception_chain` 顺带把
  `errno`/`strerror`/`filename`/`filename2`(为 str 时)一并重建。只重建这四个、不遍历所有字符串
  属性:vendor 异常的 `url`/`request` 是重试逻辑要用的,悄悄改写它会把一个泄密 bug 变成行为 bug。
  **复审点出的一处不对称,如实记录**:同一个函数**确实**把链上每个异常(包括 urllib3 / requests
  这些我们不拥有的)的 `args` 里的非 str 成员 `str()` 化了 —— 那和它拒绝改写 `url`/`request` 时
  援引的顾虑是同一类附带损伤。取舍理由:`args` 里塞异常对象正是 #637 第一版被绕过的方式(不改
  就漏),而 `url`/`request` 是 urllib3 重试逻辑**要读**的(改了就坏)。已扫过仓内的读取点:
  `src/` 里读 `.args` 的只有 `cli.py:1908`(读的是 `KeyError`,不在这条链上)与本函数自己,
  没有代码依赖 vendor 异常 `args` 的成员类型。风险记在这里而不是靠沉默。
- **探针**:`tests/probes/test_qs_e1nu_18.py`(ADR-0012),零网络。红版是独立的一个 commit:
  实跑 **12 failed / 4 passed** —— 每条缺陷主张都红过,每条阳性对照当时就绿。阳性对照钉住边界:
  401 顶层路径仍 0 次(**#637 不回归**)、indicator 的 403 仍点名 endpoint、无凭据的文本逐字保留、
  不含凭据的失败报告保留原对象不被拍平、以及「不脱敏时帧实参确实印得出来」(否则那条测试
  从来没有能力答错)。

### 修复轮:独立复审的 F1-F7(两个头牌机制在**默认开发环境**下都失效)

上面那一版的两条 HIGH 都不是「没做」,是「做了但在真实环境里不成立」。逐条都有修复前/修复后的
实测,不是照抄评审。

- **F1[HIGH] 漏脱敏 —— ANSI 转义把 token 切开**。pytest 对断言比较解释做**语法高亮**,转义码在
  *构造期*就烙进 `ExceptionChainRepr.lines`,`str(longrepr)` 原样带出来;`TerminalRepr.__str__`
  自建的 `TerminalWriter` 还会在*渲染期*再加一层,而它的 `hasmarkup` 来自
  `_pytest._io.terminalwriter.should_do_markup` —— **无视 `--color`**,只读
  `PY_COLORS`/`NO_COLOR`/`FORCE_COLOR`/`isatty`。于是分隔符组跨不过 `\x1b[39;49;00m`,key 逐字打印。
  修法:新增 `quant.config.redact_terminal_text()`,在**剥掉转义的投影**上匹配;只有确实命中凭据
  时才返回(无色的)脱敏文本,否则**原样返回**,普通失败的颜色一个字节不掉。
  **实测颜色矩阵**(11 条泄漏探针 —— 断言 diff / 帧实参 / 异常消息 / `__context__` /
  捕获日志 / 捕获 stdout / `--showlocals` / xfail reason / skip reason / 真 urllib3 —— 覆盖
  `--color=no|yes`、`PY_COLORS=1`、`FORCE_COLOR=1`、`PY_COLORS=1 --color=yes -vv` × 5 种 tb 风格,
  外加 `--showlocals` 与 `script -q` 真 pty):`origin/main` 每格 **2–43 次**(`--showlocals` 43、
  `--tb=long` 23);修复前的本分支 `--color=no` **2** 次 / 开色 **3** 次 / 真 pty **3** 次;
  修复后 **31 个格子全 0**,真 pty 那一格确认渲染里有 263 个转义(颜色确实是开的)。
- **F2[HIGH] 过脱敏 —— 加宽的分隔符把普通 traceback 改烂**。`['\"]?\s*[=:]\s*` 里的 `\s`
  **能匹配换行**、又接受裸 `:`,于是普通源码被静默改写:`api_key: str` → `api_key: ***`、
  `token = str(api_key)` → `token = ***`、`if not settings().eodhd_api_key:\n    raise RuntimeError(`
  → `…:\n    *** RuntimeError(`(**吞掉下一行第一个词**)。以 `origin/main` 的 `src/` + `tests/`
  (17 万行)为固定语料实测(python 扫,不用 grep —— bash grep 在本环境会静默截断):**113 行**
  只要出现在 traceback 里就被改写,而 main 的 `=`-only 正则只中 20 行。
  中招的里面就有死 key CI 金丝雀(qs-e1nu.15)自己的源码行 —— **最需要读懂的那次失败,被这个
  「保护」它的东西改烂了**。修法:分隔符收紧成两形 —— (a) **裸 `=`**(两侧不许空白):query
  string / env dump / pydantic repr 都是这个写法;(b) `=` 或 `:` 带**水平**空白,**且后面必须
  跟引号**(lookahead):映射形态(JSON / dict repr / `params=` 帧实参)。收紧后 **65 行**,
  比 main 多出来的 45 行**全部**是 `api_key="…"`(带引号的凭据赋值),正是 N3 要覆盖的形态,
  不是结构性损伤。
  **拿真金丝雀当判据**:把 `QUANT_BASELINE_STRICT=1` 跑出来的**那份真实报告**(561 行,
  生产代码已把 URL 脱成 `api_token=***`,所以整份不含凭据)喂给四个变体 ——
  main 的 `=`-only **0 行**、加宽版 **10 行**(含 `raise RuntimeError(` → `*** RuntimeError(`
  这条吞词)、复审建议版 **2 行**(`"api_token": self.api_key,` 中招)、**本版 0 行**。
  只有 0 行才意味着报告 hook **根本不触发**,金丝雀保住 pytest 原生的富对象、颜色和 `-ra` 摘要
  (实测该摘要正是 `ERROR … - quant.data.provision.BaselineAuthError: the vendor rejected the
  credential (HTTP 401) …`,而报告里一次凭据都没出现)。
  **偏离复审建议**:复审给的是 `((?:['\"]\s*:\s*)|=)`(引号必须在冒号**前**)。本轮改成引号必须在
  分隔符**后**,理由是同一张对照表跑下来更好:复审版仍会把 `"api_token": self.api_key` 和
  `"apiKey": api_key,`(仓内活代码)改写成 `***`,本版不会 —— 上面那份真金丝雀就是它俩的分水岭;
  本版还顺带覆盖了 `api_key = "SECRET"` 这种带空格写法(以及 `--showlocals` 的列对齐写法),
  复审版漏掉它。同一语料计数:复审版 72 行,本版 65 行。
  **刻意没做**的一步:再要求开闭引号配对(`(\3)` 反向引用)能再省几行 prose 误伤,但会让被截断的
  `'api_token': 'LIVE-KEY…`(缺闭引号)**漏掉** —— 与本模块「宁可过度脱敏」的既定取向相反,不做。
  **残留(与 main 一致,非本 PR 引入)**:`EODHDEODSource(api_key=api_key)` 这种关键字实参仍被写成
  `api_key=***`,main 的 `=`-only 正则同样如此。

  **同类残留,supervisor 复核时补记**:`:` 那一支要求分隔符**后**跟引号,所以**无引号的冒号写法**
  `api_token: LIVE-KEY-…` 不被脱敏。与 main 一致(main 的 `=`-only 正则同样漏它),复审建议的变体
  也漏它 —— 三个版本无一覆盖,**不是本 PR 的回归**。可达性低:仓内 adapter 走
  `params={"api_token": key}`(repr 自带引号)与 `?api_token=KEY`(`=` 形态),都不产生这个形状;
  能产生它的是有人手写 `logger.info("api_token: %s", key)` 这类日志。要覆盖它就得让 `:` 分支
  接受无引号值,而那会把 `Missing token: see docs` 这类散文也吃掉 —— 与本模块
  「宁可过度脱敏、但不许改烂无凭据源码」的取向冲突,故如实记录而不修。
  **本 PR 引入的那一类残留,如实记录**:分隔符容忍**水平空白**,所以任何「凭据命名的标识符 +
  空格 + `=` + 空格 + **带引号**的值」都会被脱敏,包括无辜的 `token      = 'none'` /
  `csrf_token = 'abc123'`。这不是疏忽,是这条分支存在的**理由**:`--showlocals` 就是把帧局部
  变量按列对齐印成这个样子,`api_token  = '<key>'` 正是这么进报告的。实测一份真的
  `--showlocals` 报告:原文 43 次 → 本版正则 **0** 次 → 复审建议的「引号在分隔符前」变体
  **1** 次,而当时**整套测试无一变红**。已补两条断言(`test_config.py` 的正则级 +
  探针文件里用 pytest 自己的渲染器跑 `showlocals=True` 的载体级,自带阳性对照),变体一进来
  五条一起红。以 `origin/main` 的 `src/`+`tests/` 为语料,这条空白分支的附带损伤是 **0 行**
  ——多出来的 45 行全部来自引号支持,与空白无关。
  **代价说全**:这类命中会让整份报告走进脱敏分支,于是连带付掉 F4(ii)(iii) 的账
  (拍平 + 掉颜色 + 首行缩进)。实测把五种模式的**无凭据**失败报告与 `origin/main` 逐字节对比:
  `--color=no/yes` × `--tb=long/short`、`-vv` **四种全部逐字节相同**;唯一不同的是
  `--showlocals` 且帧里有个叫 `token` 的局部变量装着带引号的字符串 —— 那份报告确实被拍平了。
- **修复轮复跑时自查发现之四:这个正则是二次的,而本 PR 刚把它的输入量放大了两个数量级。**
  标识符前缀 `[\w.\-]*` 让整条正则对**一段不间断的 `[\w.-]` 串**长度呈二次:每个起始位置都要
  把整段重走一遍找可以收尾的凭据词。实测(一段无分隔符、注定不匹配的串):1k 字符 14 ms、
  4k 221 ms、16k **3.7 s**、32k **14.4 s**;120k 时 **204 秒**。
  **这条二次不是本 PR 引入的** —— `origin/main` 的 `=`-only 版本逐点同速(32k 时 14.6 s)——
  但在 main 上它只跑在**异常消息**上(几十到几百字符)。本 PR 让 `tests/conftest.py` 把
  **整份渲染出来的报告**喂给它:实测真报告 30–75 KB,而捕获输出里一段 base64url blob 或一个长
  `repr` 正好就是那种不间断串。也就是说,**一份泄漏的报告可能把它本该保护的那次跑挂死**。
  修法:前缀改成有界的 `{0,64}?`。64 远超任何真实拼法(`EODHD_` / `self.` / `binance_`),
  而且这个界**改不了输出** —— 第 1 组是原样回写的,被挡在匹配之外的前缀照样作为周围文本留下来。
  实测:11 个必脱敏 + 9 个必逐字形态**零差异**,全仓爆炸半径仍是 65 行,颜色矩阵 28 格 + 真 pty
  3 格仍全 0;性能 120k 从 204 s → **233 ms**,32k 从 14.4 s → 63 ms,真报告不变(5 ms / 9 ms)。
  回归闸:`test_a_long_unbroken_token_does_not_take_the_run_down`(32k 字符,阈值 2 s ——
  实测 63 ms 的 **32 倍**、无界版 14.4 s 的 **1/7**,只区分「有界/二次」,不当 benchmark 用)。
- **F3[MED] reason 长得像凭据的 skip 会崩整个 run**。skip 的 `longrepr` 是三元组
  `(path, lineno, reason)`,拍平成 `str` 会打爆 pytest 自己的断言。实测**两个**断言点,比复审报的
  更严重:`-ra` 路径的 `_folded_skips`(本仓 addopts 默认带 `-ra`)是收尾时的未捕获 `AssertionError`;
  `-v`/`-vv` 路径的 `_get_raw_skip_reason` 是 **INTERNALERROR,整跑在 skip 那一刻中途夭折**,后面的
  失败一条都不再渲染。修法:三元组按三元组重建。探针把报告喂给 pytest **自己的** `_folded_skips`,
  断言的是 pytest 的要求而不只是我们的输出形状,并带一条阳性对照证明那个不变量确实是硬的。
- **F4(i) 已修**:拍平成 `str` 会让 `-ra` 摘要退化 —— `_get_line_with_reprcrash_message` 对
  `isinstance(longrepr, str)` 特判,把**整条 traceback** 当摘要按终端宽度截断。改成一个只带
  `__str__`/`toterminal`/`reprcrash` 的小壳。**证据来自 CI 上同一个 job 的前后两跑**
  (`baseline` workflow,死 key 金丝雀):
  修复前 `ERROR tests/cli/test_cli.py::test_experiment_end_to_end_on_baseline_data - root =
  PosixPath('/home/chenheng/.../.baseline_cache')`;
  修复后 `… - quant.data.provision.BaselineAuthError: the vendor rejected the credential
  (HTTP 401) while provisioning the bars baseline — the key is missing, expired or
  unentitled; rotate EODHD_API_KEY`。**刻意不带 `reprtraceback`** —— `_report_to_json`
  只在两个属性都在时才做结构化序列化,否则回落 `str(longrepr)`,而结构化的那份正是刚拍平掉的。
- **F4(ii)(iii) 残留,如实记录**:被脱敏的报告仍然会丢**首行缩进**(`TerminalRepr.__str__` 结尾
  `.strip()`,信息在取文本那一刻就没了)和**渲染期加的颜色**(F1 的代价:要匹配就得先剥转义)。
  两者都只发生在**确实带凭据**的那份报告上;不修的理由是替代方案要自建
  `_pytest._io.TerminalWriter` 渲染路径,拿私有 API 换一行缩进不划算,而 `str(longrepr)` 是
  pytest-xdist 自己都在用的那条稳定路径。
- **F5[LOW] docstring 过度声称 —— 选择「把遍历补上」而不是「把话说小」**。`__notes__`(PEP 678)
  与 `ExceptionGroup.exceptions` 都会被 `traceback` 渲染、都会漏。两者都补进遍历(各带一条探针)。
  唯独 group **自己的** message 补不上:它在构造时被缓存进一个**只读**属性,`derive()` 又原样复制
  —— 改 `args` 是静默无效的,和 N4 的 OSError 是同一个机制。探针把这条机制钉住,docstring 改成
  与之一致的说法(「everything `traceback` would print」+ 明确点名够不到的那一处),不再说
  「every exception reachable from it」。
- **F6[LOW] xfail reason 绕过 hook —— 已修**(复审列为残留)。xfail/xpass 的短摘要打的是
  `rep.wasxfail`,不经过 `longrepr`。既然这个 hook 对外宣称的是「报告级覆盖」,那就让它成立:
  `wasxfail` 也过一遍脱敏。
- **本轮自查发现,不在复审清单里:`report.sections`(捕获的 stdout/stderr/log)从来没被脱敏过。**
  这不是理论上的 —— `urllib3.connectionpool` 打的日志里就带着完整 query string,任何一条在 debug
  日志开着时失败的测试,都会在「Captured log call」里把 key 重新印一遍;`print` 出来的 URL 同理。
  三种捕获(stdout / stderr / log)实测都漏,现在一并脱敏。**仍然够不到的**:`--log-cli-level` 的
  实时日志走 logging handler 直接写终端,从不变成报告文本;`-s` 关掉捕获时同理。已写进 hook 的
  docstring。
- **修复轮复跑时自查发现之三:收集期的报告根本不经过这个 hook。** 一个测试模块在 **import**
  期炸掉产出的是 `CollectReport`,由 `pytest_make_collect_report` 造 —— `pytest_runtest_makereport`
  对它一次都不会被调。实测(import 期 `raise RuntimeError(f"… {带 key 的 URL}")`,**key 从环境
  变量取**——不让源码里的字面量把计数灌水,真 key 也正是这么来的):收集错误段
  `origin/main` **1** 次 → 接线后 **0** 次(`-ra` 摘要仍是
  `ERROR … - RuntimeError: import-time trans…`,`reprcrash` 保住了)。
  (更正:本轮第一版 commit message 写的是「2 → 0」,那是用一个把 key 写成源码字面量的探针量的,
  「2」里有 1 次是那行字面量本身、接线后也不会消失 —— 名字不像凭据的标识符本来就不在这条正则的
  射程内。真实形态的数是 1 → 0。)
  scrub 逻辑抽成模块级 `_scrub_report`,两条 hook 共用同一套规则和同一套
  失败模式。今天仓里没有 import 期发网络请求的模块,所以是**地雷不是活故障**;补它是因为 hook
  对外宣称的是「报告级覆盖」。
  **同时确认够不到、如实记录的第三条残留:warnings summary。** `UserWarning` 的消息带 URL 时,
  它由 `pytest_terminal_summary` 从记录下来的 `warning_message` 对象渲染,**不经过任何 report**
  —— 实测 `origin/main` 与本分支都是 1 次,接线前后不变。关它要去改写警告对象而不是报告,
  与本 hook 的边界不同,不半修,写进 docstring。
- **本轮自查发现之二:F3 的失败模式还有一个更宽的同类。** hook 对 `longrepr` 无条件 `str()`,
  而 pytest 自己**是设防的**(`TestReport.toterminal` 把 `str(longrepr)` 包在 try 里,失败回落
  `<unprintable longrepr>`)—— 我们在更早一步碰它,异常从报告 hook 逃出去就是整跑夭折。
  今天仓里没有这种 repr(所以是地雷不是活故障),但失败方向必须选**闭**:读不出来的文本就是
  脱不了敏的文本,不渲染它。同时把 11 种畸形报告(None / 纯 str / 非 dataclass 的 `reprcrash` /
  没有 `message` 的 crash / 2 元组 / bytes section / 非 str 的 `wasxfail` / 没有 `sections` 属性 …)
  逐个喂给 hook 实测:**无一抛异常,无一泄漏**。
- **F7[INFO] changelog 算术已按实测改正**(见上面 N1 那条):`origin/main` 12 次 → 本分支链式脱敏
  11 次 → 加报告 hook 0 次;裸 `requests.get` 13 → 0。旧文写的「14 次,其中 2 次在异常消息里」
  两个数都不对 —— 那 2 次里有 1 次 #637 早就关掉了。`eodhd_eod_src.py` 里「整链 2 次」的注释同步
  改成实测的 1 次。

PR link: #661

## 2026-08-09 · npz 数据契约的假 `pit: true` + crossasset 第二读者零警示(qs-e1nu.17,#659)

- **修复**:三份读**同一批** fornax npz 矩阵的契约 —— `global.equity`(`stock_data/{country}`)、
  `crypto.prices`(`crypto_data`)、`fx.rates`(`fx_data`)—— 都声明 `pit: true` 且 `notes` 对
  宇宙怎么来的只字未提。`_TEMPLATE.yaml:28` 把 `pit` 定义为「point-in-time correct (no
  lookahead)」,而 `pairs.txt` 是 vendor **今日在市名单向前回填**:在**宇宙构造**这一维就是
  前视,退市/下架的名字根本不在矩阵里。按模板自己的定义,这个布尔是假的 ⇒ 翻成 `pit: false`,
  真事实(构造、实测状态、用途边界)写进 `notes`。
- **第二读者**:`quant.data.crossasset` 的 `global_equity_panel` / `fx_panel` / `crypto_panel`
  绕开 qs-5kkj 已修的 `NpzMatrixSource`,读同一批 npz 而 docstring **零警示** —— 后两个根本
  没有 docstring。一个人可以读完契约(`pit: true`)、调完 loader(无警示),全程没被告知任何
  事。三个 loader、公共缝 `_npz_panel`、模块 docstring 都补上警示并指回 `NpzMatrixSource`。
- **schema 裁决(本票 AC 第三问):不新增 `survivorship_free` 字段。** `Contract` 是固定字段
  列表,`from_dict` 按硬编码 `known` 集**过滤**未知键 —— 只在 YAML 里加而不同时改
  `contract.py` / `_TEMPLATE` / `to_dict` / `warehouse_report`,会被**静默丢弃**(YAML 里看着
  有、代码里没有,比不写更坏)。而 `pit` 全仓只有两个消费方(`cli.py:1471` 打印 yes/no、
  `warehouse_report.py:269` 拷进报告),**零闸依赖它**。零闸消费者的新字段不值那四处改动 ⇒
  走轻量:布尔翻正 + notes 写实。裁决由
  `test_an_unknown_contract_field_is_silently_dropped_schema_ruling` 钉成可执行事实。
- **范围纪律(本次最容易出错的地方)**:只有 `stock_data/us` 被实测过(qs-5kkj,2026-08-02,
  64 年零退市)。`fx_data` 是货币对宇宙、`crypto_data` 是交易对宇宙,**都不是股票退市宇宙,
  谁也没量过**。所以它们只说「同款 currently-listed-snapshot 构造,**未实测**」,`pit: false`
  记录的是**「PIT 这个主张没有证据」**,不是「偏差已被量化」。FX 尤其:货币对因改制/换锚/
  欧元 legacy 退役离场而非破产,效应的大小甚至方向都未知。探针的 `borrows_us_evidence` 硬性
  禁止把 ENRN / 51 687 那批 us 专属证据冒领过去 —— 用一次修复制造一条新的假事实,是**更难
  发现**的那种,因为它长得像刚被核实过。
- **探针**(`tests/probes/test_qs_e1nu_17.py`,ADR-0012):红版单独 commit,**4 xfail(strict)
  + 5 阳性对照绿**;修复后摘标记,9 全绿。数据在 fornax、CI 摸不到,所以钉的是**规格文本**
  而非数据(qs-5kkj 同款约束)。守卫**双向**:既要求真警示在(`warns_about_the_universe`),
  也禁止越界主张回来(`borrows_us_evidence`)。检测器是**双语**的 —— 契约 notes 是英文、
  `crossasset` docstring 是中文,一个只认英文的检测器等于在规定散文用哪种语言。
- **防误伤的阳性对照**:全仓 32 份契约声明 `pit: true`,其中 `cn.index_components` /
  `us.edgar_fundamentals` / `macro.vintage` 是**真 PIT**,探针要求它们**保持 `true`** ——
  没有这条,「三份 npz 变 False」也可能只是有人把 `pit` 这个字段整体废掉了,而那不是诚实,
  是把仪表拆了。探针还在修复过程中抓到了**本次修复自己的一个洞**:`global.equity` 的 notes
  初稿说了构造、说了后果,却漏了 `survivor-biased` 这个词,读者搜不到也连不上那份实测。
- **顺带**:`crossasset.py` 按 qs-5kkj 白名单注释的要求(「任何新的 npz 面板消费方都要加进
  来」)加进 `test_qs_5kkj.py` 的 `_NOTES` —— 它此前一直因为**沉默**而在那条闸上是绿的;同时
  删掉该测试 docstring 里写死的「五份抄本」计数(清单要随消费方增长,抄进散文的计数下次增长
  就静默变成假话)。`docs/reference/capabilities.md` 的 `data.crossasset` 行补上同一句警示 ——
  docsgov impact 硬闸点名,且它是对的:该行把三个 npz loader 与期货/期权/商品并列成同质能力,
  而**紧挨着的下一行** `data.universe` 写着「去幸存者偏差 PIT S&P 500」。
- **未跟进**:npz 数据本身与消费方逻辑(`alpha101` / `systematic` / 横截面实验的影响面)不在
  本票,归 qs-22e7。`docs/deep/data-warehouse.md` 的 pit 列仍显示旧的 `yes` —— 那是生成器
  (`quant warehouse-report`)的产物,需要一次 fornax 库存扫描才能重生成,离机重跑会把可达性
  列清空,故留给下一次在 fornax 上的刷新。

## 2026-08-09 · quant.data 正门 + TYPE_CHECKING 耦合守卫 + 三条待切缝金样(qs-e1nu.20,#658)

- **变更**:`quant.data` 有正门了。150 文件的包此前 `__all__` 长度 1——没有接口,只有实现,
  于是每个调用方都伸手进子模块,内部文件布局全部变成承重结构。现在钉 17 个符号
  (`load_bars` / `ohlcv_panels` / `audit_bars` / `CsvBarStore` / `RawSource` +
  `RawUnavailableError` / `ensure_remote_baseline` / `SP500Universe` / `DataSource` 缝等),
  契约测试除存在性外还断言 **identity**(re-export 必须*就是*规范定义本身),并有反向的
  curated 断言防止过度导出。刻意不导出 `ingest()` 函数——它与子模块同名,包级绑定会让
  `from quant.data import ingest` 的返回值取决于导入顺序。
- **新增**:TYPE_CHECKING 耦合守卫(`tests/architecture/test_type_checking_coupling.py`)。
  `.importlinter` 的 `exclude_type_checking_imports = True` 开了个安静的洞:禁边塞进
  `if TYPE_CHECKING:` 就能让 `lint-imports` 变绿而耦合分毫未动。已实证——注入
  `data → experiment` 的类型级逃逸后 `lint-imports` 仍报 9 kept / 0 broken,本守卫红。
  禁边从 `.importlinter` 契约派生而非硬编码。现状零违规,故是棘轮而非修复。
- **修复(守卫自身,接手复审补)**:上述守卫的相对导入解析对**包根**少剥了一层。
  `_module_name` 已把 `quant/data/__init__.py` 归一成 `quant.data`,`_resolve` 却仍按普通模块
  再剥一层,于是该文件里的 `from ..experiment import gates` 解析成裸名 `experiment`,匹配不上
  任何禁边——**假阴性**,守卫最不该有的失效方式。改为按 `is_pkg` 决定剥几层
  (`node.level - 1 if is_pkg else node.level`),并补
  `test_scanner_resolves_relative_imports_from_a_package_root` 钉死。这条恰好不是假想:
  本票刚给 `quant/data/__init__.py` 写了正门,它现在是全仓最可能长出类型级导入的那个包根。
- **变更(接手复审补)**:禁边集合补上 `acyclic` 契约的 shrink-only `ignore_imports`
  四条(票据 AC 点名的「既有 ignore 边」)。它们比硬契约更需要这层保护:把 ignore 列表
  「缩短」最省事的**假**做法,就是把那条导入塞进 `if TYPE_CHECKING:`——运行时图里的环消失、
  ignore 行作为「已完成」被删掉、耦合原样还在。四条今天都是普通运行时导入,故新增零命中,
  只在那种不诚实的收缩发生时才响;另加一条对应的注入式反例。
- **新增**:三条待切缝的 digest 金样——`alpha→portfolio→book`、
  `strategy→execution→broker`、`data→macro`。既有集成测试断的全是不等式且输入随机,
  扛得过几乎任何重构;金样在冻结输入上钉住数字本身。
- **新增**:`tests/fixtures/macro_store/` 冻结 macro 切片(五条规范序列
  2019-01-02→2020-06-30,逐字节抄自 `market_data/macro/`)。**`data→macro` 此前没有数值
  守卫的原因就是仓里没有冻结 fixture**;窗口含 2019-08 曲线倒挂 + COVID 崩盘 + 平静期,
  使 `macro_risk_off_score` 真正走遍四档而非停在常数。刻意保留五条序列的日历不一致
  (NaN 洞被静默映射成「非 risk-off」),冻住它正是重点。

## 2026-08-09 · venue_mode 接进生产 book 路径 + 心跳保护 + 账户聚合 + clearance 加固(qs-e1nu.8,[#655](https://github.com/ChiChasesCheese/Quant-Stroller/pull/655))

- **修复(主项)**:ADR-0008 的**唯一** venue 开关在唯一的生产 book 例程上**不可达**。
  `scheduler/flows/daily._run_book_path`(`daily_flow(book=...)` 的全部实体)两个分支都直写
  `PaperBroker(...)`;`resolve_brokers` 在该模块的唯一触达点 `book_engine` 只被
  `rebalance_book` 的 `broker is None` 分支调用,而生产总是把自己 new 的 broker 传下去 ——
  于是把 `VENUE_MODE` 设成 `sandbox`/`live` 的操作员得到的不是拒绝、不是告警,而是**一次读起来
  完全成功的内存模拟成交**。装配改走新的 `_book_venue`:paper 由工厂给出模拟 venue、qs-1kr 快照
  照旧种回、具名豁免照旧;`sandbox`/`live` 不种快照、无豁免、必须 `require_aligned_boot` 的真
  clearance,且必须有 `trade_db_path`(「对着空气对完的账」与「从没对过账」是同一个主张)。
  拒绝一律以 `ok=False` 的 `RoutineResult` 回报而非抛出流程外 —— 抛出会跳过
  `publish_routine_alerts`,让漂移比 fail-closed 设计意图更不可见。
- **不变量**:paper 模式**逐位不变**。`tests/scheduler/test_daily_venue_mode.py` 用改动前那份装配
  逐字重建孪生体,跨两天(冷启 + 快照重建、mark 翻倍造成真实缩仓)比对 `TickResult` 的**每一个
  字段**(仅剔除 uuid4 的 `order.id` 与墙钟 `created_at`)、`TradeDB` 快照与订单流水。
- **变更**:`daily` 里**第三处也是最后一处**直构 `PaperBroker` —— NON-PROD SMA demo —— 也走开关
  (新 `demo_broker`):resolve 之后**硬拒**任何非 paper venue。demo 拿玩具信号下单,此前挡在它
  和真 venue 之间的只有「那一行写着 `PaperBroker(...)`」——那是关于**代码怎么写**的保证,不是
  关于**它跑在什么配置下**的保证。`place_paper_orders` 同时补上运行时 `isinstance` 检查:
  `boot_reconcile` 那份「五个豁免用户」清单管它叫「五个里最弱的一个」,正因为 `broker:
  PaperBroker` 只是个**注解**,而注解对运行时调用者不构成任何保证。
- **变更**:`place_book_orders` 对非 `PaperBroker` 的硬 `TypeError` 是把整条路径钉死在 paper 的
  那一行,收成 `BaseBroker` 检查 + `_venue_clearance`:非模拟 venue 必须携带 `require_reconciled`
  认可的 clearance —— **比原来的 isinstance 更强,不是更松**。`resolve_brokers` 新增
  `positions=`(只给模拟 venue 种持仓;对真 venue 硬拒 —— 真 venue 的持仓就是真相,拿本地状态
  去种它等于伪造 `boot_reconcile` 要检验的那个一致性)。
- **修复(clearance 加固,#649 复审 F4 移交)**:`assert clearance.reconciled` —— 本票被预告会写的
  那个自然拼法 —— 会放过三种「真的但是错的」clearance。三个洞一起关:(1) **per-mint token**
  (`_boot_seal._MintToken`):封印只证明「铸造发生过」,token 证明「铸的就是这几个值」,
  `dataclasses.replace` 改写出来的副本带着对不上的 token —— qs-e1nu.1 留下的 `known_limit`
  测试按当时的约定**反转**;`__post_init__` 与 `require_reconciled` 各查一次,因为
  `frozen=True, slots=True` 仍挡不住构造后的 `object.__setattr__`,那个只有读时检查抓得到。
  (2) **venue 绑定**用对象身份而非指纹字符串(两个 `PaperBroker` 的类名与 `name` 完全相同,
  字符串指纹会放行);token 持有 broker 对象,顺带消掉 `id()` 复用的隐患。(3) **新鲜度**:
  `cleared_at` 从此有人读,默认上限 24h —— 宽松是有理由的(跨整个交易时段的长驻会话合法地
  持有同一张),它要挡的是「上周对的账清今天第一单」。新增 `require_reconciled` /
  `BootClearanceError` / `DEFAULT_CLEARANCE_MAX_AGE`。
- **修复(#649 复审 F5 移交)**:「挂单」两个定义不对称。`BaseBroker.open_orders` 的 ABC docstring
  写的是 "resting / **in-flight** orders — the set startup boot-reconcile diffs against the local
  TradeDB",`CCXTBroker` 与 `TradeDB.open_orders` 都是「非终态」,**出格的是 `PaperBroker`**
  (只报 `OPEN`)。后果:一张停在 `SUBMITTED` 等 ack 的 LIMIT 单,本地记为在途、venue 侧不报,
  被判成 `missing_venue_orders` —— 为一张**就躺在这个 broker 自己 dict 里**的单每 tick 假 HALT
  (上 `ExecutionPolicy` 或两书共用 `trade_db_path` 之日起)。`PaperBroker.open_orders` 收敛到
  非终态;「能不能撤」是另一个问题,由在途屏障回答 —— `quant kill` 现在**看得见**这张在途单
  并如实报「撤不掉」,严格优于此前的看不见。
- **修复**:`TradeDB.open_orders(book=...)` —— qs-offm 给了 `book` 列却没给读侧过滤,共用一个
  sqlite 的两本书互相把对方的在途单读成自己的漂移。过滤保留 **NULL 归属行**,这半边才是承重的:
  qs-offm 的裁决是 NULL 诚实表示「无归属」(迁移前的行,或 `LiveHeartbeat` 这类不知道自己属于
  哪本书的通用驱动),而 `book = ?` 会恰好滤掉最可能是真孤儿的那些行 —— 把一道靠多疑吃饭的闸
  自己的输入收窄。把别人的单**留进来**是安全的,把无主的单**滤出去**不是。
- **修复**:`execution/heartbeat.py` 直调 `engine.tick`,于是唯一为长驻实盘进程准备的驱动器,
  是唯一前面没有 `ProtectionManager` 的驱动器(papertrack 与 daily 两条路径都走
  `protected_tick`)—— 同一个引擎,换个循环就少一层保护。`LiveHeartbeat` 新增 `protections=`,
  走 `protected_tick`;保护所需的权益历史读写 `TradeDB`(qs-84th 的家)—— 只读不写的 manager
  是「接上了但不起作用」,正是 qs-84th 在 book 路径上抓到的形状。默认 `None` 下 tick 与
  TradeDB 内容与改前一致。`protected_tick` 新增 `locked=`:调用方的锁集与 manager 的锁集取
  **并集**,两者都是为了阻止敞口上升,fail-closed 合并是唯一不会让其中一个悄悄失效的合并方式。
- **修复**:`BrokerRouter.account()` 跨币种静默相加、`currency` 最后写者赢 —— USD + JPY 得到一个
  数值加总、币种随机的 `Account`,而 `LiveEngine.tick`(每个目标的名义金额)与 `RiskManager`
  (敞口百分比)都拿它算数。同币种聚合照旧,异币种抛 `MixedCurrencyAccountError`:**换算需要
  汇率,汇率需要来源和 as-of**,在 broker router 这层现编一个等于把未经审计的价格放进 sizing
  路径。跨币种的书应当一个币种一个 router(或在本缝之上加换算层)—— 显式拒绝把这个选择摆到
  台面上,而不是藏进一个数里。
- **新增**:HALT 日的 flow 级信号。boot-reconcile HALT 此前只落在 `book-rebalance` 一条
  `RoutineResult` 上,Prefect run 仍以 Completed 结束 —— 值班看 flow 状态是绿的,必须**已经知道**
  要去 grep 告警 JSONL。新增 `summarize_trading_failures`:交易半场失败时追加一条
  `flow-summary`(ERROR 级,进控制台/JSONL/webhook)+ flow 级 `logger.error`。正常日**不追加
  任何东西**,绿色日的返回值与告警流与改前逐字一致。**Prefect 状态语义默认不改**,理由写在函数
  docstring 里:(1) 返回 `list[RoutineResult]` 是全仓调用方和测试依赖的契约;(2) 该失败已经
  fail-closed(一单未发),红色 flow 状态是**告警偏好**而非安全属性。想要红灯的部署设
  `raise_on_trading_failure=True`,在**告警发布之后**抛 `TradingHaltedError`。
- **独立复审(#655)后的修补**:(1) sma_demo 分支里 `demo_broker` 的拒绝原先**抛出** `daily_flow`,
  于是它成了本 flow 里**唯一到不了告警流**的结局 —— 正是本碎片替 book 路径否掉的那条(抛出
  跳过 `publish_routine_alerts`)。改为同款「回报不抛出」,并入 `flow-summary`。(2) 金标的
  `_comparable` 原先还悄悄 pop 掉 `arrival_price`,与「仅剔除 id 与 created_at」的说法不符;
  复审证明该 pop 不必要,而 `arrival_price` 恰是 `Order` 上唯一会被 venue 构造改动的执行质量
  字段 —— 最不该静默丢的那个,已删。(3)「真 venue 绝不种本地持仓」此前只在**工厂**上有测,
  **调用点**没有:给非 paper 分支加 `positions=` 能让全套测试保持绿(stub 吞 `**kw` 看不见),
  而运行时首次 live(`snap_positions=None`)恰好静默过船 —— 现在断言在**入参**上。
  (4) `_MintToken` 自身可变且经 `clearance._token` 可达,honest-limits 补一条:它把伪造从
  「一行 `dataclasses.replace`(看起来像普通库用法)」变成「对私有字段做蓄意手术」,那是评审
  能不能漏掉的真实差别,**不是**防篡改。
- 探针:`tests/probes/test_qs_e1nu_8.py` —— 九条缺陷主张 + 九条阳性对照(红版在提交历史里,
  修复后全部转绿并留作常绿回归守卫)。阳性对照守住两个方向:paper 模式下这条路径确实会成交
  (否则「没成交」是同义反复),以及 venue 手上真没有的本地在途单必须**仍然**算漂移。

## 2026-08-09 · DataSource 契约六件套:spliced_cn 崩溃 / 排序 / 域外守卫 / typed empty / 去重与 volume dtype(qs-e1nu.21,#653)

- **修复(P1)**:`cn_splice.splice_bars` 遇重复 `ts` 抛 `TypeError`。它用
  `float(j.loc[anchor, "close"])` 取 rebase 锚点,而锚点日重复时 `.loc` 回的是 Series。
  `SplicedCnSource` 自称 **THE single A-share bars seam**,两个构件(`cn_stock` / `akshare_cn`)
  当时都不去重,所以 jqdata parquet 里重复的一行、或 AkShare 重发的一天,能把**每一个** CN
  消费方打崩。**取舍写在代码里**:另一半修法(把 `splice_bars` 挪进 `fetch_bars` 已有的
  `except Exception: return hist`)只要两行且更省事,被**拒绝** —— 那个 fallback 只包住
  AkShare 取数是有意的(端点不可达是 outage,退回许可档案只损失新鲜度),而重复 `ts` 是这个
  函数完全处理得了的数据**形状**;降级会静默丢掉增量,CN paper track 的 OOS 时钟就此停走而
  无人报错。改成双侧按 `ts` 去重(后到的赢),与紧邻的 `splice_guidance` 一致 —— 遗漏本来
  就只发生在价格这条路上。**`SpliceError` 是另一件事,本票不裁**:重复 ts 是这个函数修得了的
  数据**形状**,必须响;而「无重叠」是它修不了的数据**条件**(复审 #653 用一只跨整个 overlap
  窗停牌的票就复现了),该不该显式 `except SpliceError` 降级归另一张票。
- **修复(复审 #653 追加,同级严重)**:`cn_stock` 的去重位置。第一轮我把 `drop_duplicates`
  放在 `_adjust` **之后** —— 而 `_adjust` 在 fornax 真实 schema 下走 `pre_close` 分支,把
  `close/pre_close-1` 反向**累乘**成总收益指数,于是重复的一行把那天的收益放进 cumprod 两次:
  10 → 11 → 12.1(+10%/天)的档案把中间那天写两遍,输出成 10.00 / 12.10 / 13.31,那天变 +21%
  且**整条尾巴**被抬高。最坏的地方是它**形状完美**(有序、无重复 ts、dtype 全对),只断形状的
  测试一律抓不到,而 `splice_bars` 会拿这个虚高锚点去重定基整条 AkShare 尾巴。去重移到
  `_adjust` 之前,并补**值**断言(重复档案行不得改变任何 adjusted close)。
  漏掉它的原因值得记:原探针 fixture 只写 `factor`,而 `factor` 分支是逐行相乘、对重复免疫 ——
  探针从来没走过生产数据实际走的那条分支。新增 `_write_fornax_jqdata_parquet`(`pre_close`
  有值、`factor` 恒 1.0)专门走它。
- **修复(复审 #653 追加)**:`raw_bars` 的去重从 pandas 默认的 `keep="first"` 翻成
  `keep="last"`。raw 区是会被**重摄入**的本地档案,EODHD 会在公司行动后重述 `adjusted_close`,
  所以那里的重复行确实可能不同,默认留下的是陈旧那行;而且它与 `raw_adjustment_scale` 的
  `keep="last"` 在同一份文件上选不同行 —— qs-spuj §2.2「复权乘数只在一处算出、绝不二次推导」
  在有差异的重复行上早就是假的。两者现在按同一个(文件)顺序取同一行,并有断言钉住。
- **修复**:`npz_matrix` 从不排序,原样按 `timestamps.npy` 的**文件序**返回。它至今没出事
  靠的是 fornax 那条管线碰巧把日期轴写成单调且唯一的 —— 一个本仓不产出、也从不检查的文件的
  性质。另:`supported_markets` 原本只在 `__init__` 里设,类级 introspection 扫到空 tuple。
- **修复**:域外 symbol 静默回空(`cn_stock` / `akshare_cn` / `spliced_cn` / `npz_matrix`)。
  这四个既不查 `supports()` 也不做 symbol 映射,于是一个 US ticker 就是一个缺失的文件,与
  「这只 A 股确实没数据」不可区分,调用方把**路由 bug** 记成事实。现在抛 `ValueError`;
  `spliced_cn` 的守卫刻意放在自己这一层,否则构件的拒绝会从 AkShare 那条腿的 best-effort
  `try` 里出来、被洗成一次「增量暂时不可用」。
- **修复**:14/14 适配器的空 frame 是 object dtype —— 空结果的 `ts` **不是**非空结果那个
  `datetime64[ns, UTC]`。`df["ts"].dt` 因此在空结果上抛 `AttributeError`,而
  `pd.concat([empty, populated])` 触发 pandas 2 关于「空条目参与 dtype 决议」的 FutureWarning,
  文档明说未来版本要改行为 —— 本仓每个横截面面板都是这样按 symbol 扇入建起来的。单缝修:
  新增 `quant.data.base.empty_bars()`,14 个手写构造全部改为调它。
- **变更**:去重与 `volume` dtype **先写进契约再让适配器就范**(`quant.data.base.DataSource`
  的 docstring),而不是「多数派怎么做就叫标准」。① 一个 `ts` 一行,且**后到的那份赢**
  (重发要么完全相同、要么是修订);`ccxt`/`gecko`/`eodhd_eod`/`raw`/`openbb` 用
  `keep="first"` 的既有写法在契约里点名说清为何不可观测,免得下一个人拿「统一」去动它们。
  ② `volume` 一律 `float64`:int64 没有 NaN 的表示,于是「这根 bar 没有量的数字」唯一能写的
  是 `0.0`,而 `0.0` 已经有含义(停牌 / 无成交)—— 恰好是流动性筛、成本模型、capacity 上界
  要分的那件事。**只走了一步不是两步**:dtype 现在**装得下** NaN,但仍有四处主动写 `0.0` 表
  「无量信息」(`openbb.to_bars` 的 `fillna(0.0)` / `polymarket`(端点根本没有量)/ `npz_matrix`
  的 `np.zeros` / `cn_stock` 无 volume 列时)—— 歧义变成**可表达**,尚未**消除**;让这四处
  改说 NaN 会动下游流动性筛看到的东西,归另一张票。`yahoo_chart` 的去重单独说:必须加在 `.dt.normalize()` **之后**,加在
  `_parse` 的 `sort_values` 旁边删 0 行(那时两根 bar 还各自带着 14:30 / 20:00,重复是
  normalize 才制造出来的)。
- **探针**:`tests/probes/test_qs_e1nu_21.py`(ADR-0012)。25 条 strict-xfail 主张先落红版、
  单独一个 commit,再逐条修到摘标记;10 条阳性对照分别证明 `float()` 作用在 `.loc[重复标签]`
  上确实抛、npz fixture 的日期轴确实非单调、老写法的空 frame 确实让 `concat` 报警、int64 列
  存 NaN 确实要么抛要么静默升型、四个适配器对**自家**市场里没数据的代码仍须回空 frame
  (守卫不能宽到挡住自己),以及 `yahoo_chart` 的重复在 `_parse` 出口处**尚不存在** ——
  最后这条同时是指路,让那个最自然的错误修法当场露馅。
- **契约测试同步翻面**:`tests/data/test_datasource_contract.py`(qs-e1nu.4)是这条缝的可执行
  证据层,五个「反向 pin」注册表(`CRASHES_ON_DUPLICATE_TS` / `DOES_NOT_SORT` /
  `PASSES_DUPLICATE_TS_THROUGH` / `VOLUME_PASSES_VENDOR_DTYPE_THROUGH` /
  `RETURNS_EMPTY_FOR_FOREIGN_MARKET`)连同它们的反向分支全部删除,14/14 一律走规范侧。
  金样 `test_store_backend_must_not_change_the_report` 与 `test_source_swap_equivalence`
  原样绿。PR #653
- **已知残留(不在本票范围,列出而非静默)**:`data/storage/*` 的 BarStore 空 frame 仍是
  object dtype;`data/tick/` 另有三处自己的空 frame —— `aggregate.py:55` 的私有 `_empty_bars`
  与 `base.empty_bars()` 近乎重复(已带 dtype,但是第二份定义)、`histdata.py:167` 仍是裸
  `pd.DataFrame(columns=...)`、`quotes.py:204` 是另一套 schema(`n_quotes`,不能直接并进来);
  `openbb.to_bars` 的 `volume` 仍 `fillna(0.0)`;`ccxt`/`gecko`/`eodhd_eod`/`openbb` 的去重仍
  用 `keep="first"`(它们对的是活的分页端点,重复是重发的已收盘蜡烛,内容相同)。

## 2026-08-09 · 探针闸自身硬化:点号 id 映射 + 哑探针形状检测(qs-e1nu.22,#652)

ADR-0012 的探针闸守着每一张缺陷票,但没有人守着它。qs-e1nu.19(PR #642)的实测暴露两条洞,
共同点是**闸看起来是绿的,而它守的东西已经不在了**。两条都按 ADR-0012 探针先行:
先提交红版(7 条 strict xfail 全红 + 3 条阳性对照绿),再修,主张转绿后摘除 xfail 成为回归守卫。

- **`probe_path` 装不下带点号的票 id。** 它只把 `-` 换 `_`,于是 `qs-e1nu.19` 映射到
  `test_qs_e1nu.19.py` —— pytest 默认 import 模式拿 basename 去 `import_module`,点号是**包分隔符**,
  它会被读成「包 `test_qs_e1nu` 下的模块 `19`」,实测 `ModuleNotFoundError`。今天无害(闸只门
  `bug` 型票,而带点号的 id 目前都是 `task`),但它是定时哑弹:出现一张带点号的**缺陷**票时,
  闸会一边报 `missing`、一边要求一个装不进 pytest 的文件名,唯一的出路是绕过闸。
  现在标识符以外的字符**一律**归一成 `_`,与人手先例 `tests/probes/test_qs_e1nu_19.py` 一致 ——
  方向是**让代码追上先例**,`audit_probes` 的 `missing` 判定随之认得已存在的下划线命名。
- **`Skipped` 逃逸让探针静默变哑。** `strict=True` 的 xfail 只裁决红(吸收)与绿(XPASS,逼你收尾),
  **`skipped` 是它唯一不管的那一种** —— 一条会把自己变成 skip 的探针在 CI 上永远是一行安静的绿,
  和「查过了、没问题」长得一模一样(qs-ge8a 的失败模式换了身衣服)。而 `Skipped` 继承
  `BaseException` 不是 `Exception`,`pytest.raises` 拦不住它。新增两道**分工刻意**的检查:
  - `quant.probes.probe_shape`(公开,gap kind `silent-skip`)—— AST 判据,抓探针文件**自己写得出来**
    的形状:`except BaseException` / 裸 `except`(探针的裁决本身走 `BaseException`:`Skipped` 与
    `pytest.fail()` 的 `Failed` 都不是 `Exception` 子类)、`pytest.skip()` / `importorskip()`
    (模块级那种最狠:整个文件一次性消失,而 AST 上它仍是形状完美的探针)、压在主张上的
    `mark.skip(if)`(skip 先于 xfail 结算,主张根本不被裁决)。
  - `tests/probes/conftest.py` 的**结局守卫** —— 任何探针把自己报成 `skipped` 就地变失败
    (xfail 的那种除外)。这一半补上 AST 的盲区:`Skipped` 由被调用的**生产代码**抛出、
    穿过 `pytest.raises` 逃出探针体,正是 qs-e1nu.19 实测的那一种,静态不可见。
    **刻意没有豁免开关** —— 一个「这条可以 skip」的标记会立刻变成下一条哑探针的藏身处。

**验证**:`tests/probes` + `tests/architecture` 262 passed / 15 xfailed / **0 skipped**;
既有 15 条 xfail 探针一条未动(证明结局守卫分得清 xfail 与真 skip);全量 18 个探针文件零误报,
其中把仓里**最纠缠 skip 的真探针**(`test_qs_e1nu_19.py`:就地翻译 + 四处
`pytest.raises(pytest.skip.Exception)`)当假阳性对照钉住 —— 这道闸的第一个受害者绝不能是
仓里唯一一份写对了的先例。`uv run python -m quant.probes` 仍退出 0。

判据的边界写在 `probe_shape` 的 docstring 和 `tests/probes/README.md` 的经验区里:
**文件里写得出来的形状归 AST,跑出来才知道的归结局。**

## 2026-08-09 · BootClearance:开机对账从「有人记得调」变成「不调就构造不出引擎」(qs-e1nu.1,[#649](https://github.com/ChiChasesCheese/Quant-Stroller/pull/649))

- **修复**:`require_aligned_boot`(重启后发第一单前拉 venue 真实持仓/挂单与本地 `TradeDB`
  对账、漂移即 HALT 的那道闸)**生产调用者为 0**,而 `LiveEngine.tick` 没有任何 boot gate ——
  一道正确、被 19 条测试钉着、但从来没有跑在生产路径上的守卫。修法是**类型,不是规矩**:
  `require_aligned_boot()` 现在铸造一枚 `BootClearance`,`LiveEngine` 把它设成**无默认值的
  kw-only 必填字段**,「没对过账的引擎」从此不是一个能构造出来的状态。探针
  `tests/probes/test_qs_e1nu_1.py` 记录了这条主张(立票时红),现已转绿并留作常绿回归守卫。
- **变更**:闸的签名从单个 `BaseBroker` 收成 `BrokerRouter`(引擎是通过 router 交易的,只清一个
  broker 等于清错了东西)。聚合按 **union** 而非逐 broker:本地账本跨所有 venue,一次只 diff
  一个 venue 会把其它 venue 的在途单误判成 `missing_venue_orders` —— 在一本完全对齐的账上
  凭空造出漂移并 fail-closed。单 broker 时新旧路径逐位一致,由
  `tests/execution/test_boot_reconcile.py` 重放 `tests/broker` 既有录制的 Alpaca/ccxt 载荷钉住。
  `reconcile_boot`(单 venue 原语)保留;新增 `reconcile_boot_router`。
- **新增**:`BootClearance.for_simulated_venue(reason)` —— 唯一的合法旁路,给「venue 是自己三行前
  new 出来的进程内 `PaperBroker`」那些驱动(`papertrack.track._replay` / `daily.book_engine`,
  两者都对非 paper broker 硬拒)。刻意**不是** `Optional[BootClearance]`:可选字段会让「未对账」
  重新变成安静的默认值,而具名构造器强迫每次豁免写下理由、且全部可 grep。
- **新增**:铸造能力落在 import-linter `protected` 模块 `quant.execution._boot_seal`
  (契约 `protect-boot-seal`,照抄 `_battery_seal` 的纪律),符号级 `from boot_reconcile import _SEAL`
  由 `tests/architecture/test_import_linter_contract.py` 的 AST 闸挡住 —— 该闸同时被参数化,
  新增一枚封印只是往 `SEALS` 加一行,不会被漏掉。**已知限制**(评审发现,写进模块 docstring
  并由 `test_replace_can_upgrade_an_exemption_to_a_forged_clearance_known_limit` 钉住):
  `dataclasses.replace` 会把真封印原样带过,因此能把一枚豁免改写成 `reconciled is True`
  的伪币,且全程不 import 封印、两道闸都看不见。今天无活体利用(src 里没人读
  `.reconciled`/`.venue_snapshot`),但 qs-e1nu.8 接真 venue 后自然会写的
  `assert clearance.reconciled` 会让它变成真旁路 —— 彻底修法(per-mint nonce,读时校验)
  随那张票落地。
- **接线**:`scheduler/flows/daily._run_book_path` 在有 `trade_db_path`(唯一有持久化本地状态的
  生产路径)时走**真闸**,clearance 经 `place_book_orders` → `rebalance_book` 下传;
  papertrack replay / `book_engine` / `place_paper_orders` 用具名豁免。术语进 `CONTEXT.md`。

## 2026-08-09 · 市场强制不再被自定义 construct 静默关闭:construct 从"槽位"改成"组合"(qs-e1nu.2,#647)

- **修复**:`run_experiment(market="cn.stock", construct=<任意函数>)` 此前会**静默关掉** A 股
  禁做空 / 涨跌停强制 —— harness 里两处条件都写成 `market is not None and construct is None`
  (冻结分支的 `effective_signal`、walk-forward 重估分支的 `_ms_re` 三元式)。后果不是"少了一层
  保护":实际成交簿里躺着散户借不到的空头,而 `trade_mode` 闸读的是**强制前**的 intended 簿,
  所以它照样报 ok/fail,两边都不会说出「你真正成交的那个簿不合法」。ledger 行上还端端正正写着
  `market=cn.stock`。现在 `market` 非空时,市场自己的强制**永远**追加在调用者 construct 之后。
- **新增**:`quant.core.market_structure.compose_constructs(*fns)` —— construct 钩子的左到右
  组合(`None` 跳过、空参即 identity)。construct 因此不再是一个两方要抢的**槽位**,而是一条
  可以叠的链:调用者层在前、市场物理在最后。`MarketStructure.as_construct()` 同时收
  `hedge_cols=`,把"申报对冲腿豁免单名规则"这条语义从 harness 的两份内联闭包收回到市场结构层
  自己身上(默认空参与原来那一行**逐字节**相同)。
- **变更(向后兼容)**:`run_experiment` / `precompute_experiment` 的 `construct=` 类型放宽为
  `ConstructFn | Sequence[ConstructFn] | None`,可以直接传一叠钩子而不必手写嵌套(顺序因此也
  不会写反)。关键字参数,现有调用者零改动。
- **可执行形式**:`tests/probes/test_qs_e1nu_2.py`(ADR-0012)。两条主张各钉一处分支 —— 单点修
  会让另一路径继续静默漏 —— 立票时红,修好后 XPASS 摘 strict xfail,文件留作永久回归守卫;
  四个阳性对照锁住"探测器会响"和"没有过度强制"(无 `market=` 不强制、`us.stock` 仍可做空)。
  金样 `tests/integration/test_strategy_golden_e2e.py` **零改动**九条全绿(`construct=None`
  路径逐字节不变是本次修法的判据)。
- **可删的补课(不在本票范围)**:`alpha/earnings_preannouncement_tail.as_construct(market=)`
  与 `alpha/cn_lockup_supply.limit_aware_construct` 里手工重放 `ms.enforce` 的那一步现已冗余,
  两处已就地注释标记 obsolete;删除归各自维护者。`limit_aware_construct` 的 `at_limit` 那一半
  **不冗余**——那是推断规则复现不了的真实交易所涨跌停旗标。

PR link: #647

## 2026-08-08 · fold 几何随结果携带:同一个量不再被推导十一次(qs-shaj,#638)

- **新增**:`quant.experiment.harness.FoldStats`(frozen、picklable)—— `spans` 逐折 OOS 测试窗
  首末日 / `sharpes` 逐折年化 Sharpe / `worst_idx` / `n_folds` / `embargo`,挂在
  `run_experiment` 结果的 `detail["folds"]`。折在段 A(`precompute_experiment`,`embargo =
  max(lookback, holding)` 被推导出来的那一处)用 `purged_embargo_split` 按引擎拿到的同一组
  `n_folds`/`embargo` 切,经 `PrecomputedExperiment` 新增字段传到段 B。`run_experiment` 签名
  一字未动,金样 `tests/integration/test_strategy_golden_e2e.py` 零改动全绿。细节见
  [实验框架](reference/experiment-framework.md)。
- **修复(本 PR 评审轮自身发现)**:`_fold_stats` 原本用 `oos.reindex(test)`,对**重复时间戳**
  索引抛 `ValueError` —— 而 `VectorEngine` 容得下重复戳、`data_quality_gate` 也不查索引唯一性,
  于是这一处会让**此前跑得通**的手搓/重采样 bundle 在强制隘口上新崩。改为按标签切片(折是连续的)。
  同时拒绝非 `DatetimeIndex`:`pd.DatetimeIndex(RangeIndex(5))` 不报错,它把 int 当纳秒纪元,
  造出五个 1970-01-01 —— 那是**读起来像数据的虚构**,比崩溃更坏。
- **记录(未修)**:十一个自己重切折的 pod 里**五个**推出了与 harness 不同的 embargo ——
  podD `max(max(RET_WINDOWS), HOLDING)`=60 vs 20、podE `max(HOLD_DAYS, 20)`=20 vs 5、
  podF/podF2/podL `max(LOOKBACK, HOLDING, STALE_DAYS//3)`=30 vs 20。可执行形式在
  `tests/probes/test_qs_shaj.py`(ADR-0012;五条 strict xfail + 六个几何一致 pod 作阳性对照,
  探针用 `ast` 读 pod 源文件,不 import fornax 侧依赖)。
- **叙事更正(实测推翻了本 PR 的初版说法)**:初版声称这些 pod「量的是 OOS 从来没有按其生成的
  窗口」「harness 侧欠 embargo」。**两句都不成立**:`purged_embargo_split` 的 embargo 只作用于
  train,test 折位置只由 `n_folds`+索引长度决定,而冻结路径(这十一个 pod 全在上面)的
  `VectorEngine.oos_returns` 根本不消费 train。实测 embargo 5/20/60/90 → OOS 逐字节相同;
  lookback 5/20/60 → Sharpe / 逐折 Sharpe / spans 全同。真实缺陷是**漂移隐患**(一个量、十一处
  推导、五处已不一致),外加两条会让它咬人的通道:**丢折**(120 根索引:embargo 5→5 折、60→4、
  90→2,逐折清单与收益来源不再一一对应)与 **walk-forward 路径**(`reestimate != "none"` 时
  `select_params` 确实在 train 上拟合,那里是真 purge)。podD 申报 `lookback=5` 而残差化真的回看
  60 日,是 **ledger 行里的失实披露**,并会在改用 `reestimate` 的那天变成真漏 —— 不是今天的数值
  错误。pod 侧迁移与该申报修正归后续票,所以探针现在是红的,这正是它该有的颜色。

PR link:#638

## 2026-08-08 · 一把失效的 key 曾让整条 baseline 闸报 ERROR,并把自己印进错误消息(qs-wm55,#637)

- **修复**:`tests/conftest.py` 的 `baseline_data` 闸只认「**没有** key」这一种缺席。`.env` 里躺着
  一把已失效的 key 时(qs-08h7:23/23 路由 401),`settings().eodhd_api_key` 非空 ⇒ 守卫放行 ⇒
  `ensure_remote_baseline()` 撞上 401 ⇒ 异常从 `pytest_runtest_setup` 里逃出去 ⇒
  `tests/cli/test_cli.py` 两条 e2e **collection ERROR**。缺席和被拒是**同一种处境**:缓存供给不上,
  该 skip 并说明原因;报 ERROR 只是把一张过期账单翻译成了一次代码故障。
- **变更**:`quant.data.provision` 新增 `BaselineAuthError`(带 `status`)——401/403 转它,其余照旧抛。
  用**类型**而不是布尔来分流,因为调用点要据此做不同的事;一个「什么都算」的异常会让**损坏的数据**
  也被 skip 掉,那比原来的 ERROR 更坏。闸只捕这一类,并把结论记在 session 里,不为同一把死 key 二次问价。
- **修复(泄密)**:`requests` 的异常消息带**完整请求 URL**,而我们的 URL 带 `api_token=<key>`
  —— 于是一把被拒的 key 变成一把**被公开的** key,落进 pytest 输出、CI 日志、和任何一次粘贴出去的
  traceback。新增 `quant.config.redact_secrets()`(持有凭据的模块负责让它不进文本),在 EODHD 适配器的
  抛出点与 provision 的循环上**就地**脱敏 `args`。
- **更重的那一半是复审补上的**:第一版只捕 `HTTPError` 且只过滤字符串 `args`。而**传输类**失败
  (`ConnectionError` 包着 urllib3 的 `MaxRetryError`)同样带完整 query,却把它藏在一个**异常对象**里,
  字符串过滤器原样放行 —— 且这条路径在 key **还活着**时就会走(网络抖动、CI 出网受限),泄的是
  当前有效凭据,比 401 泄死 key 更重。现在两处都捕 `requests.RequestException` 并对每个 arg 取 `str`。
  同一轮补上全仓唯二把 vendor 异常写进 **log sink** 的地方(`macro/sources/eodhd_src.py`、
  `eodhd_intraday_src.py`)。
- **覆盖面(据实,别读宽了)**:脱敏覆盖的是**顶层异常消息**与 **log sink**。
  **异常链(`__cause__` / `__context__`)与 traceback 帧实参不在覆盖面内。**
  实测:401 路径整条 traceback **0 次**泄漏;而传输路径顶层干净、`__context__` 里那个 urllib3
  原件仍持有活 key(`exc.request.url` 同理),于是它仍会随 traceback 打印出去。
  就地改 `args` 只能管住我们**自己**抛的那一层,管不了 `requests` 在 `except` 里替我们
  链上的上一层。根治要么把 key 移出 query、要么 `SecretStr`,随 qs-08h7 与 follow-up 票走。
- **正则也漏了一种拼法**:`\b` 挡在 `_` 上,于是 `EODHD_API_KEY=<key>`(env dump 里最可能的写法)
  完全不被匹配。改成吸收前缀标识符,并接受「宁可多脱敏」——少脱一次是公开凭据,多脱一次只是少一段诊断串。
- **「就地」是有代价换来的**:第一版写的是 `raise 新异常 from None`。探针的第二条主张当场抓到——
  `from None` 只是让默认打印器**不显示**原件,未脱敏的原文仍然挂在 `__context__` 上,任何走异常链的
  工具(错误上报、调试器)照样读得出来。就地改 `args` + 裸 `raise` 则不再**自己**造原件,
  且保住完整 traceback ——但管不住 `requests` 替我们链上的那一层,见上条「覆盖面」。
- **探针**:`tests/probes/test_qs_wm55.py`(ADR-0012)。零网络——在 `requests.get` 的缝上塞 401 应答,
  真 `EODHDEODSource` → 真 `load_bars` → 真 `ensure_remote_baseline` → 真 conftest 闸整条跑一遍。
  两条主张下红上绿(红的那一版在提交历史里),多条阳性对照钉住边界:无 key 照旧 skip / 无标记的测试
  不受影响 / **非 auth 的 500 与传输类失败必须继续响亮地抛** / 泄漏检测器对已知泄漏真的会响。
  **已知盲区**:探针构造异常时不在 `except` 块里,于是 `__context__` 恒为空 —— 上面那条
  链式残留正因此逃过了探针,是 re-review 实测抓出来的。
- **CI 假绿已在本票堵上一半**:`baseline-remote` job 是全仓唯一的死 key 探测器(周二 cron 金丝雀),
  而 401→skip 会把它从红变绿。conftest 现在认 `QUANT_BASELINE_STRICT`:设了就对 auth 失败照旧抛。
  workflow 里加那一行环境变量归 **qs-e1nu.15**(本 PR 不改 workflow)。「marker 收集为 0 ⇒ exit 5」
  的既有机制不受影响(实测仍为 5)。

## 2026-08-08 · npz 全球面板不是 survivorship-free,而 docstring 把它写成了规格(qs-5kkj,#636)

- **修复**:`NpzMatrixSource` 的 `close_panel` / `ohlcv_panels` / `fetch_bars` 曾在四行里声明
  「survivorship-free by construction」。实测(2026-08-02,fornax `~/dataset/stock_data/us`,
  51 687 ticker × 16 778 日,1962→2026):在有 ≥250 观测的 46 657 只里,**末次观测年份只有 6 个
  不同取值且全部 ≥2021 —— 64 年零退市记录**;ENRN / LEH / WCOM / TWTR / ATVI / SIVB / FRC
  一只都不在 `pairs.txt` 里。改为如实描述:当前在市 ticker 快照 + 向前回填,幸存者偏差极重。
- **根因**:把「NaN 单元被保留、没有前向填充」读成了「退市的名字在矩阵里」—— 前者是**填充
  规则**,后者是**覆盖范围**。五处抄本(adapter + `research/fornax_data_cache.md` /
  `fornax_data_prep.py` / `intl_cross_section_e2e.py` + `qlib_lab/configs/us_dev25_demo.yaml`
  ——最后这份经 `stage_close_panel` 吃的正是同一张 3000 名面板)全是这同一个误读的复制,
  已同步修正。
- **判据方向**:偏差是让结果变好看,所以该面板**安全地站在一个已经为负的判决背后,但不能站在
  一个为正的判决背后** —— 既有 REJECT 仍然成立(甚至被低估),而任何 PASS 在换成含退市的宇宙
  重跑之前都不可采信。新的类 docstring 把用途边界写死:对冲腿 / 机制原型 / 管道测试可用,
  横截面选股判决不可用。
- **探针**(ADR-0012):数据在 fornax、CI 摸不到,所以 `tests/probes/test_qs_5kkj.py` 钉的是
  **假规格本身** —— 读 adapter 源码(AST 取 docstring,全文取注释),问它还有没有这条主张。
  立票时 2 xfail,修好后 8 passed 并摘掉 xfail,留仓作永久回归守卫。守卫是**双向**的:既禁止
  假话回来,也**要求真话留着**(类 docstring 必须含 survivor-biased + 票号)—— 这个缺陷活了
  几个月靠的不是有人写错,是没人被告知,而沉默的 docstring 和骗人的 docstring 对读者是同一
  件事。五个阳性对照里有两个是探针自己踩的坑:第一版逐行匹配,对 `intl_cross_section_e2e.py:7`
  报了「干净」,因为那行把 `survivorship-` / `free:` 断在了行尾;「真话在吗」那条最初大小写
  敏感,一句以句首 `Survivor-biased` 开头的合规警告会被误判成不存在。两个形状都已钉死。
- **闸的边界是白名单,不是全仓扫**:实测检测器跑遍全仓命中 **74 文件 / 127 行**,绝大多数是
  **合法**主张(EODHD SP500-PIT 与 CN-PIT 宇宙**确实**含退市名)。改成全仓扫会立刻常亮,
  而常亮的闸等于没有闸。要扩的是消费方清单本身。
- **未跟进**:消费方影响面(`alpha101` / `systematic` 及 us + 10 国的横截面工作)、
  `data_quality` 里的 survivorship 自检、ledger 正结果复查,均留在 qs-5kkj 的 note 里。

## 2026-08-08 · 订单状态单调化:迟到的 OPEN 不再把 FILLED 退回未成交(qs-p6sx,#635)

- **修复**:`TradeDB.record()` 的 `orders` 表接上单调守卫。此前它的
  `ON CONFLICT(order_id) DO UPDATE SET status=excluded.status` **无条件覆盖**,而
  `daily.py:1044`(book 换仓)、`heartbeat.py:51`(心跳循环)、`router.py:205`(kill sweep)
  三个生产写入点走的全是它。
- **范围要说准:这是潜伏缺陷,不是正在发生的生产回归。** 今天没有生产路径会对同一个
  `order_id` 调两次 `record()`(每个 tick 记的是当 tick 新建的单)。要打响它,需要的正是这本账
  **存在的理由**那几条路径:崩溃重放、boot-reconcile 对账、将来回写 venue 状态的轮询循环。
  判据因此是「账本不可被倒退」,不是「已经被倒退过」—— 这本账被写下来就是为了在崩溃之后
  被信任。后果也不止记账难看:`open_orders` 用 status 判在途集,被退回 OPEN 的已成交单会被
  boot-reconcile 当成还挂在场上的活单。这正是 `CONTEXT.md`「order lifecycle」那条 _Avoid_。
- **守卫存在,只是装错了地方**:`record_submit()`(`order_lifecycle` 表,`client_id` 键)
  有 rank 守卫、19 条测试钉着,**生产调用者 0 个**。合并逻辑抽成共享的
  `_monotonic_merge()`,两个入口同一个函数,两本账不可能对同一条乱序消息给出两个答案。
- **为什么放在账本里而不是三个调用点**:改调用点走 `record_submit` 会写到另一张表,
  `orders`/`fills`(TCA 与 kill sweep 的审计线)直接断供;而「乱序 venue 消息不能倒退持久化
  状态」本就是这本账的不变量,不是每个写入者要记得的礼节 —— 挂在调用点上等于把同一个错误
  形状复制三份,下一个新调用者照样漏。
- **变更**:被守卫判负的消息**不再贡献它自己的 `avg_fill_price`**,终态之后任何消息都不再改价。
  只冻 status 会造出比原缺陷更坏的东西:`FILLED 10@100` 后迟到 `PARTIAL 5@99` 会留下一行
  内部自洽(仍 filled、仍 10)但成交价是陈旧的 99 —— 自洽的行读起来像一笔真实执行,原来那行
  至少还自己嚷嚷。冻价与「先到的终态胜出」「终态后 `updated_at` 不再跳」是同一个判断:终态之后
  这行就完了;venue 重报价是**更正**,而静默覆盖已执行价格正是账本不能做的事。
- **变更**:`fills` 行跟随**合并后**的 status,不是消息自己的。CANCELED 之后迟到的 FILLED
  不是这张单的结局,照写会让 `fills` 与 `orders` 互相打脸 —— 而
  `PositionKeeper.sync_from_trade_db` 崩溃恢复时从 `fills()` 重建整本账,会为一张本账判定
  已撤销的单复活一个持仓。`created_at` 改 `COALESCE`(迟到的纯状态消息不带它,不该抹掉创建时间)。
- **新增**:`quant.broker.order_state.advance()`,`alpaca.py` / `ccxt_broker.py` 的 venue 状态
  映射改经它(两文件此前零 `transition()` 调用)。映射表保留(回答"venue 这个字符串什么意思"),
  `advance` 回答"生命周期能不能从当前状态走到那儿":合法单跳直接过;venue 把
  `submitted→open→filled` 压成一条同步应答时按**可达性**放行;既非法又不可达的吞掉返回原状态
  而不抛 —— 乱序 venue 消息是常态,不该在下单中途把进程带走。
  **诚实标注:这两处是 defense-in-depth,今天不是活着的闸** —— 订单进 `submit()` 恒为 `PENDING`,
  两张映射表的整个值域都从 `PENDING` 可达,所以生产上 `advance` 恒等。接线的理由是真正的防线在
  账本里,而将来订单携带前序状态到达时(reconcile/轮询循环重发已恢复的单)这处已经是对的。
- **新增**:`advance` 的安全性依赖 `_ALLOWED` 的可达闭包对 `_STATE_RANK`(在另一个模块)单调 ——
  一个没人强制的跨模块巧合。补了覆盖全部 8×8 状态对的 property 测试:秩不许下降、终态不许移动。
  实测它认得复审者假设的退化路径(给 `_ALLOWED[PARTIAL]` 加 `OPEN` ⇒
  `advance(partial, open) = open lowered the rank`)。
- **探针**:`tests/probes/test_qs_p6sx.py`(ADR-0012)。主张走生产写入路径 `record()`
  重放「FILLED 后迟到 OPEN」;阳性对照分别证明该序列确是倒退、正向推进仍照常落库
  (防止"修复"退化成不再更新 status)、以及 `LiveHeartbeat.run_once` 落的正是这张表。
  红 → `XPASS(strict)` → 摘 xfail 转常绿回归守卫。

## 2026-08-01 · FX 数据面:可交易 universe、quote-bounce 闸、HistData 第二源

外汇 transformer replay 的地基。起因是一次数据真相普查:EODHD `FOREX` 档案的 994 条"货币对"
里,只有个位数是能下单的标的,而档案本身是**至少两个 vendor feed 的拼接**——同一标的两个方向
(`EURUSD` / `USDEUR`,6288 个重叠日)的日收益相关只有 **0.17**(`USDCHF`/`CHFUSD` 是 0.9988,
所以这不是倒数运算的问题,是序列本身的问题),且 `EURUSD` 有 **12.9% 的日线 `high == low`**。

**新增**

- `quant.data.fx`:FX 参考数据的单一落点。`fx_tradeable_universe(tier)` 给出去重、按市场惯例
  定向的可交易 universe;`canonical_pair` 把 `USDEUR` 归一到 `EURUSD`(档案两个方向都存,直接
  用会把同一笔敞口当成两个独立押注);`tradeable_start` 给出**双腿都存在且都自由浮动**的最早
  日期(EUR 1999-01-04、NZD 1985-03-04、其余 1973-03-19 史密森协定瓦解),挡住回填代理与钉住
  期——钉住期的序列近零波动加左尾,会系统性美化一切风险调整指标。
- `quant.data.tick.histdata.HistDataQuoteSource`:独立于 EODHD 的第二个 FX 源,按月 zip 的
  **真实 bid/ask 报价流**。时间戳是 US/Eastern 含夏令时且无 tz 标记(这个数据集最常见的坏法),
  显式 DST 处理后转 UTC。这是个 **quote** 源不是成交源:vendor 的 `vol` 恒为 0,`fetch_ticks`
  只是为满足 ABC 而合成 mid 打点,拿它做 volume bar 没有意义。
- `quant.data.tick.quotes`:`quote_bars` 从 L1 报价流切 bar,并把 `spread_bps_{mean,median,p95}`
  **和价格放在同一行**;`measured_spread_bps(by="hour")` 给出成本档的输入。成本假设放在三级目录
  外的 YAML 里会静默漂移,放在 close 隔壁的列里不会。与 qs-cob4 对 Deribit 做的是同一件事,这里
  是它与市场无关的形式(任何 L1 源都能用)。

**变更**

- `audit_bars` 增加 `quote_bounce` 检查:逐序列 lag-1 收益自相关 + 周末打点占比。
  `_check_staleness` 抓的是"价格不动",这条抓的是相反且更危险的一种——价格来回跳。当打点在
  买卖价之间交替(或一个"货币对"其实是两条陈旧腿的商),相邻收益机械负相关,均值回复模型就能
  在回测里赚到一笔**它要付的价差本身制造出来的**收益。我们所有统计闸都放行过这类序列
  (PSR 1.00、PBO 0.00),因为信号确实在数据里,只是不在市场里。严重度沿用
  `_check_ccxt_exchange_verified` 的先例:探索时 WARN,`weight_bearing=True` 时 FAIL。

- `quant.data.fx.EODHD_FX_SNAPSHOT_HOUR_UTC` + `snapshot_hours()`:**实测**的逐对快照时刻。
  把我们自己的日线在 24 个 UTC 切点上逐一对齐档案,取相关最高的小时:`EURUSD`/`GBPUSD` 落在
  **22:00**(0.994/0.992),其余七对落在 **00:00**(0.87-0.98),`AUDUSD` **24 小时全平没有峰**
  (0.42-0.73)。对齐后 0.94-0.99,对错了掉到 0.12-0.30。也就是说档案数据本身是好的,但同一个
  目录、同一套 schema 下面 EUR/GBP 比其余七对早两小时快照,而那两小时正好夹着纽约收盘。
  横截面排序跨这两个时钟 = 部分在给时钟排序:21 日横截面反转在档案上读 **+0.60** Sharpe,
  在按单一时钟切的 bar 上是 **+0.30**。`AUDUSD` 记 `None` 是判决而非未知——没有一致快照时刻的
  序列不该在书里带权重。
- `quant.data.fx.usd_per_unit` / `usd_per_unit_panel`:报价惯例归一(`USDJPY` 是 JPY-per-USD,
  `EURUSD` 是 USD-per-EUR)。此前这条领域规则在 **11 个 `research/fx_*.py` 里各写了一遍**,
  即十一次独立出错的机会且无任何测试。不归一直接排序,九个主流对里有四个是反着进的。
- `quant.data.tick.quotes.resample_quote_bars`:把 quote bar 粗化到更宽的区间,点差按 `n_quotes`
  加权(平均数会把只有 3 个报价的清淡分钟和 800 个报价的活跃分钟同等对待)。

**修复**

- `parse_tick_csv` 按文件实测交叉率识别 **vendor 列序颠倒**:HistData 2007-2009 的 tick 文件把
  ask 写在 bid 前面(EURUSD 2007-01 的 156,836 行 **100%** ask<bid)。原先按"交叉报价=坏 tick,
  丢弃"处理,于是**整整三年的点差静默变成 NaN,而 OHLC 完好无损**——只毁掉你要*测量*的东西、
  不动你会*看*的东西,这种缺陷能活很多年。用实测阈值而非日期分界,因为后者是对 vendor 历史的
  猜测,前者是对手上字节的观察。已修 214 个存量月份(`fetch_histdata.py --repair`)。
- `quote_bars` 增加 `crossed_share` 列,让上面那种窟窿可数。

关联:qs-m8ez · 后续票 qs-jmcq(FX 融资口径)/ qs-sbws(Yahoo FX 源缺陷标注)· 首发 PR #630,
经 fornax 回收线合入 PR #641

## 2026-08-01 · v0.8 架构评审的每一条缺陷主张现在都有可执行探针(#628)

- **新增**:`tests/probes/` 下 10 个探针,覆盖 v0.8 评审候选 A2/C/D/E/G/H 及 qs-pg3r /
  qs-sa5e / qs-q3dn / qs-g8ml。每个 = 一个 `xfail(strict=True)` 主张 + 阳性对照(ADR-0012)。
  `LEGACY_UNPROBED_BUGS` 由 11 清零;那条「白名单不许为空」的守卫**反向**改为
  「存量为零,再出现要交代」—— 强度只增不减。
- **报告的三处不准,探针按事实写**:(1) Yahoo 构造点是 **28** 个不是 32,传 `adjusted=` 的是
  **0** 个不是 2(那 2 个是 `EODHDEODSource`);(2) Yahoo **在** `_SOURCE_BUILDERS` 里,
  所以「被排除不是闸」的论证不成立 —— 真缺陷更锐利:它是唯一默认不复权**且忽略**
  `data.adjusted` 配置键的价格源,同一个 yaml 键在不同 vendor 上意思相反;
  (3) `ts_sharpe` 在 src/ 里 grep 不到,一度看似证伪了 D,实际是 f-string 拼列名,主张成立。
- **两次被机制当场抓住**:qs-3dwd 的配置键判据最初写成 `{"adjusted": False} -> False`,
  在默认已是 False 时**恒真** —— strict xfail 立刻 XPASS;qs-t435 的两条主张一度因
  `Order`/`Account` 构造错误而红,阳性对照同时挂掉,正是它们存在的意义。
  qs-pj1g 的对照也修过一次:`_realized_dispersion` 不足三行返回 `None`,两行的对照量到的是
  那个阈值而不是 book 行的可见性 —— 与 qs-ge8a 被撤回同一类错误。
- **几条探针把后果钉成了断言**,不再只是叙述:三行纯 `gate_book` 行足以定出 family 的 DSR
  离散度而 `prior_trials == 0`(qs-pj1g);生产 book 网关放行 5 倍胖手指而自称 NON-PROD demo
  的网关拒了它(qs-t435);成本档混入离散度后门槛 >4.0,**没有任何真实策略在这条线之上**
  (qs-pg3r);同一批标的、同一只退市股,只改档案是否按日历填充,survivorship 判据就翻面
  (qs-g8ml)。
- **全部离线可跑**:raw 读盘、CLI 数据缓存、ledger 都用桩或合成数据,fornax 不是前置条件。
  一条会在没有数据的机器上因**别的原因**变红的探针,和一条量错东西的探针一样坏。

## 2026-08-01 · 每一条缺陷主张都必须携带可执行的证伪探针(qs-fpy1,#627)

- **新增**:`quant.probes` + `tests/architecture/test_every_bug_claim_has_a_probe.py` ——
  一道仓库级的闸,要求**每一张开放的 `bug` 票**在 `tests/probes/test_<票号>.py` 里有一个探针。
  接进 `.githooks/pre-push`(无条件跑,因为它判的是票据状态而不是代码)。
- **为什么**:2026-08-01 那轮 v0.8 架构评审里,**跑过证伪检查的 8 条主张有 3 条被证伪、
  2 条被修正 —— 62% 需要改**(ADR-0012 逐条记录)。每一条被证伪的主张都离一次廉价的证伪
  检查只差一步:「A股宇宙有幸存者偏差」只需要拿一只已知退市股看它的行长什么样。
  失败模式不是判断力,而是**在跑那一步之前就先报了** —— 而没有长期记忆时它会反复发生。
- **探针的形状**:一个 `xfail(strict=True)` 的**主张** + 一个 `positive_control` 的**阳性对照**。
  strict xfail 让三件事同时成立且不需要任何人记得:立票时 CI 绿(主张已记录且可复跑)、
  修好时 **XPASS ⇒ CI 红**(强制回来关票)、伪造的缺陷立刻 XPASS(写不出红探针 ⇒ 证明不了
  缺陷存在)。**探针因此同时是主张、验收判据和永久的回归守卫。**
- **阳性对照不是形式主义**:已撤回的 qs-ge8a 用 `max(date)` 检验幸存者偏差,而档案是
  **按完整日历填充**的 —— 那个探针**从来没有能力答对**,却看起来完全正常。
- **刻意不做**:(1) 不门 task/feature —— 它们说「应该有 X」不说「X 是坏的」,门它们会让这道
  闸对所有在建工作常亮,而常亮的闸等于没有闸;(2) 不覆盖 refactor —— 「行为不变」的可执行
  形式是 characterization test,形状不同,且无法从 diff 可靠判断一次改动是不是 refactor;
  (3) `stale-allow` 只建立在**探针文件存在**这个正向事实上,不判「票已不在开放集」——
  云端 CI 读的是滞后镜像,拿缺席当证据会在唯一没人能绕过的地方给出整批假红。
- **存量**:落地时 10 张既有缺陷票进 `LEGACY_UNPROBED_BUGS`,**只能变短** —— 一张已经有探针
  却留在白名单里的票会被闸自己报出来。与 `LEGACY_RAW_READERS` / `LEGACY_UNCHARGED_PODS`
  同一条纪律。约定与写法见 `tests/probes/README.md`。

## 2026-08-01 · fill 日志现在能读回它自己写出去的东西(qs-eqnr,#626)

- **修复**:`fill_log._decode` 尊重 `arrival_price: float | None`。
  `None` 是**只在实盘出现**的值 —— 引擎在场馆不戳到达价时刻意保留它
  (`engine.py`:"Do NOT fall back to decision_price"),而只有 paper broker 会戳。
  编码端写成 JSON `null`(正确),解码端却做 `float(...)` ⇒ **`TypeError`**,
  而 `load_fills` 的 guard 只捕 `(JSONDecodeError, KeyError, ValueError)`。
- **后果**:`fills.jsonl` 是 append-only 且无修复路径,`daily_flow` 无条件调 `load_fills`
  ⇒ **一笔实盘成交写进去,此后每次 daily flow 都崩,不可逆。** 已端到端复现,修复后正常读回。
- **没有选择放宽 guard**:那会**静默丢掉**这笔成交。一条没有 arrival 的实盘成交仍然是一笔成交,
  丢掉它会低估成交数并污染 TCA 样本量。guard 的职责是「最后一行写坏了别把整段历史带走」,
  不是「解码写错了就假装没这条」。
- **领域层本来就是对的**:`FillTCA` 标注 `float | None`,且 `arrival_known` / `delay_bps` /
  `trading_bps` / `is_bps` 四个属性全部显式处理 None —— 缺 arrival 时 delay **不可测**(报 0 并标
  unknown,不是「零延迟」),而 IS 依然可信。只有解码端违反了它自己的类型。
- **根因记档**:唯一的 broker fake 是 `PaperBroker`,而它拥有真实 adapter 没有的能力
  (`set_mark`/`charge_fee`/瞬时 arrival)。所以「只在实盘出现的形状」从未被测试触达。
  新测试显式构造**实盘形状**,而不是又一次用 paper 的形状。

## 2026-08-01 · IB 实盘武装闸移到构造入口:守卫从「可选」变「结构性」(qs-qi6c,#625)

- **修复**:`require_live_armed_venue` 现在在 `build_ib_node_config` **入口**执行,条件仅为
  `trading_mode == "live"`,**与 `dockerized` 无关**。此前它位于 `build_ib_gateway_config` 内,
  而后者只在 `dockerized=True` 时构造 —— 三处默认值都是 `False`(本模块刻意跑自己的容器),
  于是**门是真的、却装在一条默认不走的岔路上**。
- **复现(修复前,未武装、磁盘无 attestation)**:
  `build_ib_node_config(trading_mode="live", orders_enabled=True)` 成功构造出连
  **4001 实盘端口**、允许下单的执行客户端。修复后抛 `LiveArmingError`。
- **只读也拦**:只读会话同样连实盘账户,而下一次改动只需把 `orders_enabled` 翻成 True ——
  fail-closed 不就「这次不下单」讨价还价。
- **测试此前测错了函数**:五个既有调用点全部指向 `build_ib_gateway_config`,
  它们证明的是「没人走的那扇门是锁着的」。新增五条测试钉住**所有实盘路径必经的构造点**,
  其中一条专门钉住**成因**(守卫不得只在 `dockerized=True` 时生效)。
- **文档从负债变回资产**:模块 docstring 此前断言 IB 走了这道门 —— 那是假的。
  现在它成立了,并且**点名了调用位置**,让读者能去核对而不是只能相信。

精确定级:这是 **API 层的潜在 fail-open,不是当时活着的实盘通路**
(`trading_mode` 默认 `"paper"`,唯一生产调用方不传它)。但 fail-closed 的全部意义
就是下一个调用方绕不过去。

## 2026-08-08 · 更正:IBKR 10141 免责声明不是勾选项,是首次连接时的模态框 (#639)

**修复(文档错误,但会让人白费时间)**
- `scripts/ib_gateway.sh` 原注释指引「Configure → Settings → API → Settings → 勾选那个免责声明」。
  **整页翻完根本没有那个选项**——是我写错了,而且它把人送去找一个不存在的东西。
- 10141 的免责声明是**首次 API 连接时弹出的模态框**,headless 容器无法向任何人展示它。
  所以顺序是反的:**先开 VNC 并让窗口开着,再发起连接,框出现时点掉**。
- 症状说明也补了:接受之前的表现是**连接短暂成功随即被切**,读起来像网络不稳,而不是「有个框等着点」。
  2026-07-28 实测该账户已经过了这一关(连接成功、无弹框),所以这可能是**每个账户一次性**的事。

## 2026-08-01 · pod 出了判决就必须追得到 ledger:静默漏计费的最后一种形态(qs-pfpf,#623)

- **新增**:`pod_verdicts_without_ledger()`,接进 `quant check-ledger-charges`(新增 `--pods`)。
  `unpromoted_charges`(qs-rl86)抓的是「scratch **目录**里有 canonical 没见过的行」;这条抓的是
  更彻底的一种 —— **压根没写过任何 ledger**。
- **根因比「有人忘了」更结构性**:老 pod 的 results JSON **根本没有 `family` 字段**
  (只有 `label` / `verdict_gates` / `headline_sharpe_5fold_oos`),而 pod 的 ledger 目录是
  gitignored 的(实体在 fornax)。**没有任何东西把 pod 的产出绑到一个 family 上**,所以计费漏了
  也无从发现。判据因此分两段:出了判决**必须声明 family**;声明了却零行 ⇒ FAIL。
- **只依赖已提交文件**,所以这是这一族闸里**唯一在云端 CI 也成立**的一道
  (pod ledger 在 fornax、CI 看不见,但 results JSON 是提交的)。
- **实测抓到 9 个 pod**(5 个未声明 family + 4 个声明了却零行)。存量进
  `LEGACY_UNCHARGED_PODS` 白名单,**只能变短**:已修好却留在名单里的条目会被自身报出来
  (与 `test_legacy_allowlist_only_shrinks` 同一纪律),新增 pod 则立刻红。
- **顺带修好一个陈旧**:这道闸暴露了 git 跟踪的 `research/ledger_snapshot.parquet` **落后 65 行**
  (384 vs 449)。云端 CI 和文档站记分板读的都是它 —— 已用 `scripts/refresh_ledger_mirror.py` 刷新。

## 2026-08-01 · 无法复核的 PASS 不再冒充成果(qs-tuyo + qs-4hvf,#621)

- **新增**:`quant.experiment.ledger.unreviewable_passes()`,并在 `scoreboard` 增加
  `unreviewable` 列。三个判据合并汇报(一行可能三样都缺,一次只报一条会让人白修一轮):
  **无对照**(overlay 声明的是相对裸腿的增量,没有裸腿则该主张从未被检验;alpha 栈判据是
  DSR-vs-零,豁免)、**无跨度**(闸的严格程度完全由样本长度决定,不知道长度就无法重推判决)、
  **低于绝对下限**(`MIN_DEPLOYABLE_SHARPE = 0.3`;ΔSharpe 过闸不代表绝对水平可部署)。
- **为什么在读取侧**:写入侧已经堵上了(overlay 无 `benchmark=` 会 raise,且注释点名了
  `macro_vol_target` 与 0.879 vs 0.900),但**历史行还挂在 ledger 上**,记分板照样把它们当成果。
  **沉默地展示它们,和当初沉默地跳过闸门是同一个错误的第二幕。**
- **实测**:live ledger 的 **15 条 PASS 里 13 条**被标记,与反事实审计
  (`research/counterfactual_no_gates.py`)完全吻合;唯二未被标的
  `risk_parity_sleeve` / `multiasset_tsmom` 正是审计里仅有的两条有跨度的行。
  含 `top_funding_saturation` 那两条 Sharpe 0.102 / 0.189 —— 它们只因基准是 0.087 才过闸。
- 一并了结 **qs-4hvf** 的处置:legacy 行的跨度不可回填,所以按票里的方案二 ——
  **显式标成不可复核,而不是留空**。

## 2026-08-01 · 试验离散度只由「测量」贡献:一行 −118 不再让整个 family 永久死掉(qs-e6wi,#620)

- **修复**:`family_history` 的 `sr_std` 现在排除**不是测量**的行 —— 爆仓 book(净值近零 ⇒
  mean/vol 是分母坍缩的产物)、非有限值、以及 runner 已显式标记的 `degenerate`。
  实测效果:`cn_option_var_harvest` 的 sr_std **17.577 → 1.019**、基准 **39.296 → 2.277**。
  该 family 最好的一行 1.142 **仍然 REJECT** —— 这不是把结果救回来,是让它**输在实力上而不是
  输给一行垃圾数**。过度收费不只是抬高门槛,它**销毁信息**(family 永久无法分辨真假)。
- **排除只针对离散度,绝不针对计费**:degenerate 行照样计入 `n_trials`(搜索发生了)。
  用少收费去修过度收费,是把吵闹的错误换成静默的错误,严格更差。
- **规则刻意收窄,并有反例钉死**:排除的判据是「**这不是一次测量**」,不是「我觉得这是另一个
  问题」。同一段计算在 `cn_fut_carry` 上显示:排除它的 `oi_slope` 定义(−1.46)会把基准从
  1.287 压到 0.242、把 `tranche4` 从 REJECT 变 PASS —— **那是洗试验数**。研究者确实试了三种
  carry 定义并挑了最好的,那正是多重检验要收的费。该反例已写成测试
  (`test_genuinely_different_attempts_must_still_count`),防止实现被放宽。

## 2026-08-01 · 未提升的计费从静默变成红灯(qs-rl86,#619)

- **新增**:`quant.experiment.ledger.unpromoted_charges()` + CLI `quant check-ledger-charges` ——
  扫描 scratch/pod ledger,报出 canonical **从未见过**的行,退出码 1。
- **为什么不是「让计费自动落 canonical」**:`promote_scratch` 的显式性是**刻意**的
  (`family_history` 文档明写「绝不隐式」),而且 scratch 读取时已经会合并 canonical ——
  少收费的洞是**单向**的。坏的不是这个设计,是**漏做它不产生任何信号**:pod H 的 45 次搜索
  只活在 pod 私有 ledger 里,后来者读到 `prior=0`,拿到一个建立在过低闸上的正常 PASS。
  收费太多是吵闹的(什么都过不了,你会去查),收费太少是静默的 —— 所以修法是把遗漏变成
  CI 抓得到的东西,而不是推翻一个可审计的决定。
- **实测**:在 fornax(pod 真正执行的机器)上 shadow 运行,立刻抓到第二个真实案例 ——
  `podC_relief_rotation` **12 行未提升**(family `relief_gated_rotation`)。核查后
  (Sharpe +0.733~+0.789、全 REJECT、无爆仓行)提升入账,该 family 累计试验 0 → **120**,
  闸门基准从 ~0.17 抬到 **0.824**(n_obs≈2500),最好的一行 0.789 **仍然 REJECT**。
- **作用域说明**(写进 CLI docstring):它只看得见**运行所在机器**上的 ledger。pod 在 fornax
  执行,所以那里才是它发挥作用的地方;云端 CI 只看得到已提交的部分。

## 2026-07-31 · 会员持仓 loader 补上数据层缺口,研究脚本不再直读 vendor 文件(#615)

- **新增**:`quant.data.crossasset.cn_futures_member_positions()` —— 把交易所每日公布的
  **会员持仓排名**(`~/dataset/cn_futures/member_rank`,21.5 年、每年 200 万行)聚成
  (date x 品种) 的净持仓占比:`(上榜多头 - 上榜空头) / 上榜总持仓`。只用两张**带方向**的
  排名表(持买单量 / 持卖单量),成交量排名不含方向、计入会把净额稀释成噪音。
- **为什么加在数据层而不是给脚本开白名单**:`member_rank` 是一条真实数据层,不是某个实验的
  私有读法。首个用它的研究脚本原本直接 glob `~/dataset`,被
  `tests/data/test_layer_discipline::test_research_reads_l2_not_l0` 正确挡下——那道闸要的是
  「补 loader」,不是「加豁免」。同批只把 `research/jqdata_inventory_probe.py` 列入
  `DATA_LAYER_TOOLS`:它的全部工作就是**测量 raw 档案本身**(逐层跨度与 schema),走面板会
  回答另一个问题;并且刻意零依赖以便 ssh 管道跑在借用主机上,只读不写。
- 首次使用的结论(预注册方向被证否)见 [研究总账](research-log.md) 2026-07-31 条与
  [EODHD 与 jqdata 实测清单](reference/cn-and-eodhd-data-inventory.md)。

## 2026-07-30 · 更正:融资实测证否了「risk_parity 本该 REJECT」的预测 (qs-be5w,#614)

- **变更**:qs-be5w 落地时,多处文档写着「`risk_parity` 按 4%/yr 扣完 0.507 < 门槛 0.678,
  **本该 REJECT**」。**收费上线后实测证否了这个预测**:真实 UST3M 在它自己 2016–2026 的计分窗内
  只有 **2.35%**(那十年大半是零利率),拖累因此是 **0.25 而非 0.44** Sharpe —— `0.944 → 0.69`,
  `dsr_prob` 恰好 **0.95**,**它仍然过闸**。同时 IR 从 −0.407 掉到 **−1.43**(融资打在账本上、
  不打在它的基准上),`report_beta_dominated` 照旧 WARN:它仍是一本 94% 市场 beta、alpha 为负的书,
  只是这一条不是靠融资费判死的。

- **变更**:**这正是利率必须时变的理由 —— 拍死的 4% 会错杀一个真实曲线不会杀的账本。** 记为
  playbook 教训十二:**用假设的参数去预测一个判决,和用它去做那个判决,是同一种错误**,前者只是
  暂时没人查。三处(`quant/core/financing.py` docstring、`docs/reference/experiment-framework.md`、
  playbook §6c)已按实测更正并保留原说法作为记录。

## 2026-07-30 · 融资从 WARN 变成真费用:净敞口书的 Sharpe 现在是超额 Sharpe (qs-be5w,#613)

- **变更**:`run_experiment` 现在把**融资成本扣进 OOS 收益**,在任何闸门给它打分**之前**。
  `financing_gate` 从 qs-mrf2 起就用文字说对了这件事(「Sharpe +0.61 is NOT an excess Sharpe」),
  但它只是 **WARN**,**从未改变过任何判决**。实测代价:`risk_parity` 以 **PASS / Sharpe 0.944**
  躺在 ledger 里,同时跑着 **+1.00 净敞口** —— 4%/yr 打在 9.21% 波动上是 **0.437 的 Sharpe**,
  比这个仓库在找的多数 alpha 都大;扣完 0.507 而它自己 10.2 年样本的门槛是 0.678,**本该 REJECT**
  (`ts_beta` 0.939、IR **−0.407**:它就是市场,带着负 alpha)。可交易趋势书同理:0.590 →
  0.39–0.46,从「差 0.07」变成「差 0.20–0.27」。

- **新增**:`quant.core.financing`(**纯算术**:拿一个利率,收一笔费)+
  `quant.data.macro.rates.short_rate_series`(**数据层**:那天的利率是多少,读
  `market_data/macro/UST3M.csv`,1990 起日度)。分成两半不是洁癖 —— `core` import `data` 会让顶层
  包成环,`lint-imports` 拒绝,而它拒绝得对:一个计费原语没有理由知道价格从哪来。利率**时变**,
  因为拍死 4% 在 2009 和 2023 各错约 400bp,而这笔费用大到那个误差本身就值好几个 alpha。

- **变更**:**收费与净敞口成正比**,所以美元中性的书按构造付近乎零、不需要豁免。逃生口
  (`financing_rate=0.0`)仍在,但**零不再是默认值,而是一个被写出来、且被 ledger 记录的选择**
  (`financing_source="explicit"`)—— 旧的零是你不去想它就会得到的东西,这是全部区别。合法用途:
  受控对照(见 `tests/experiment/test_minute_cadence_gate_demo.py`,它要隔离成本档轴)。

- **变更**:三处 golden/语义钉按新语义更新,每处都写明理由。最能说明问题的是
  `test_strategy_golden_e2e` 的 **0.585771 → 0.357108** —— 一个**没人觉得它加了杠杆**的 long-only
  fixture,**融资吃掉 0.229 Sharpe**。那笔钱一直在花,只是从来没被记账。
  `tests/experiment/test_experiment_harness.py` 里那段断言更直接:它原先钉的是「净多头书
  `financing_rate == 0.0` 且 gate WARN」—— **钉住的正是缺陷本身**,现在钉住修复。

### 同批交付:降险 overlay 的尾部闸(qs-32gd,用户同批拍板)

- **新增**:`quant.experiment.gates.tail_gain_gate` —— 按**尾部**而非 ΔSharpe 判一个降险 overlay,
  并且**必须显式声明**才走这条路(`run_experiment(..., overlay_claim="tail")`)。为什么要第二道闸而
  不是把第一道放松:ledger 里每个 overlay 的 ΔSharpe 都在 **[−0.09, +0.18]**,而 22.6 年只能建立
  ≥0.455 —— **把 ΔSharpe 0.18 建立成显著要 ~320 年**;而同一批 overlay 砍回撤又大又可复现
  (`macro_vt` 把 SPX 最大回撤 −33.7% → −19.2%,COVID −9.2% → **−4.7%**)。主张在尾部,就该有自己
  的判据。

- **变更**:零假设 = 「拥有该 overlay 自身边际分布与持续性、但**没有真实择时**的敞口计划」,实现为
  已实现敞口序列的**循环位移**。两条性质在写这道闸**之前**就已实测(见
  `research/overlay_tail_resolvability.py`):**特异性** —— 同一计划刻意错位后判不显著
  (p 0.94 / 0.41 / 0.52),而真实择时是 0.019,否则它测的只是「这个 overlay 平均持股少不少」;
  **零分布均值为正**(+2.0% / +3.3%),因为低敞口本身就机械地改善回撤 —— 所以观测值必须**和零分布
  比、绝不和 0 比**。

- **变更**:它**付同一套多重检验账**(Bonferroni),这正是它不是后门的原因:23.7 年上尾部主张对
  **一次预注册**假设显著(p 0.018–0.025),而在现有 overlay 家族已经花掉的 **6+ 次**搜索下**不显著**
  (0.108–0.153)。**已经被搜索过的东西不能靠换一条判据重新变成 PASS。** 加上「必须先声明」的顺序
  约束(不能在 Sharpe 问题答错之后切过来),两条一起才让它成为一道闸而不是一扇软门。
  `overlay_claim` 进 ledger,便于记分板区分两类主张。

## 2026-07-30 · ohlc_sanity 的浮点尘埃 + 可交易趋势书按真月频重测 (qs-ohlctol,qs-igbe,#612)

- **修复**:`ohlc_sanity` 不再因浮点尘埃而 FAIL(qs-ohlctol)。原先用**无容差**的精确比较,而复权价格
  到达四个字段的算术路径不同(close 是复权锚点,open/high/low 被缩放),于是 `high` 与 `close` 数学
  上相等的 bar 会因一两个 ULP 而"违规"。raw 美股区实测:**SPY / QQQ / EEM / LQD / IEF / TLT / DBC /
  VNQ 全部 FAIL**,幅度 **1e-15 绝对 / 1e-16 相对** —— 而 `raise_if_failed` 是致命的,所以**宇宙里
  最流动的那批标的在任何走 `audit_bars` 的路径上都不可用**,原因只是舍入噪声。改用按 bar 价格水平
  缩放的相对容差(`1e-9`)。**这不是放宽判据**:真实违规(供应商误印、未复权字段)是 1e-4 相对量级
  或更大,比这个地板高十几个数量级,`tests/data/test_ohlc_tolerance.py` 同时钉住「尘埃不 FAIL」与
  「真违规照样 FAIL」,并验证容差在 $3 与 $600 两个价位含义一致。

- **变更**:趋势的**可交易**代理按真月频重测(qs-igbe 第 3 项)。ledger 那行 **0.139** 是趋势进不了
  dry-run 的唯一原因,所以它是最该重测而不是重新争论的一个数。同宇宙(原来那 12 只 ETF 逐字不变)、
  同发表信号、同成本,只把再平衡改成它一直声称的样子(权重每 21 根采样并持住),两臂都跑:

  | 臂 | Sharpe | 年化换手 | DSR | 门槛 |
  | --- | --- | --- | --- | --- |
  | daily_drift(control) | +0.520 | **13.6x** | 0.85 | 0.660 |
  | true_monthly | **+0.590** | **3.2x** | 0.88 | 0.660 |

  **换手修复的价值是实测的 +0.070**(两臂同数据,归因干净)。但**不能**把 0.139 → 0.590 都算给换手:
  那次是 Yahoo 2007–2025,这次是 raw 美股区 1993–2026(OOS 从 2009 起 16.7 年),数据源与窗口都不同。

- **变更**:**判决仍是 REJECT,而融资费是决定性的**。`financing_disclosure` 报净敞口 **+0.40** →
  **1.61%/yr 未计**,在 8–12% 年化波动上是 **0.13–0.20 Sharpe**,扣完 **0.39–0.46** vs 门槛 0.660 ——
  从「差 0.07」变成「差 0.20–0.27」。即便 OOS 覆盖全部 33.4 年(门槛降到 0.491)也不够。这让
  **qs-be5w(融资应当是硬费用而非 WARN)从学术问题变成判决问题**。

## 2026-07-30 · 宽度轴:枚举交易所代码 + 三块横截面动量 (qs-kuuy,#610)

- **新增**:`quant.data.raw.raw_exchange_codes(exchange)` —— `raw_has_exchange` 答「这个交易所在不在」,
  缺一个答「**有哪些序列**」的兄弟。它读目录而非符号清单,因为 `raw/eodhd/symbol_lists` **只覆盖
  `US`** —— INDX / GBOND 研究没有 manifest 可读,而枚举篮子正是一个横截面研究**声明宇宙之前必须做的
  第一步**。放在 data 层是因为 glob raw 区是数据层特权(`tests/data/test_layer_discipline.py` 禁止
  research 代码碰那些路径)。宽度实验的首版从符号清单枚举 INDX,**静默得到两个空 block** —— 这就是
  它存在的理由。

- **新增**:`research/deep_breadth_xs_momentum_e2e.py` —— 补上此前漏掉的**宽度轴**。
  `deep_country_xs_momentum_e2e.py` 只用 **11 个名字**(每腿约 4 个),落在 Sharpe 0.287 / 门槛 0.297,
  差 0.01;它探了信号轴(时序 vs 横截面)却没探宽度,而 Grinold 基本法则说宽度不是细节
  (`IR ≈ IC·√N`)。raw 区其实有 **244 条 ≥30 年**的 INDX 序列,其中三块是本仓从未测过的正典横截面:
  **18 个 BCOM 单品种商品**(Erb-Harvey / Miffre-Rallis 宇宙,文献效应量 0.5–0.9,三块里最高)、
  **9 个 SP500 GICS 行业**、**9 个国别股指**。按 Asness-Moskowitz-Pedersen 的做法**块内排序、块间等
  风险合并**(把天然气收益和标普行业收益放进同一个排名是另一个、且动机更差的赌注)。

- **变更**:一次预注册、零参数搜索,**仍保守记在已有 family `xs_momentum` 名下并付满历史账** ——
  看到近失之后再放宽宇宙**本身就是搜索**,所以它是第 13 次 trial 而不是第 1 次。门槛按 playbook
  §6c **先算再跑**:13 trials × 33–35 年 = **0.57–0.58**(若 OOS 短于面板则 0.60–0.65),与文献
  0.5–0.9 有重叠,所以值得**恰好一枪**。披露的杂质:`BCOMPR` 是贵金属小合成而非单品种,机械正则会
  捞进来,留着不改规则,代价是多一个与 `BCOMGO` 相关的名字。

- **变更**:**判决 REJECT,Sharpe 0.105**(53.1y OOS,门槛 0.464)—— 但逐块归因给出完全不同的
  故事:country(9)毛 **+0.226** · **commodity(17)毛 +0.290** · sector(9)毛 **−0.043**,
  而**块间相关只有 0.020 / 0.041 / 0.027 —— 近乎完全正交**(整轮唯一找到的真正正交腿,对比趋势/
  横截面那对的 0.46)。三块合并的**毛** Sharpe 是 **+0.296**,高于任何单块。0.296 → 0.105 **全是
  换手成本**,已实测:`gross(0bps) 0.296 / net(3bps) 0.105,年化换手 23.9×`。

- **修复**:那 23.9× 是**构造错误而非策略性质** —— 脚本把 `holding=21` 传给引擎、意在月度再平衡,
  但信号里的逆波动权重**每天重算**,于是这本账天天在漂(名义月频、实际日频)。`holding=` 只告诉
  引擎多久**允许**换,不会替你把权重钉住。下一次预注册应当是同一信号 + 权重真正持满 21 天。
  playbook 记为 §6f + **教训十一:换手不是参数,是构造出来的性质——报 net Sharpe 之前先把年化
  换手打出来。** 同节保留了我自己两个被否掉的先验(「宽度有害」、「问题在等 gross 合并」),因为
  逐块归因和成本归因各花一次运行就把它们否了。

- **新增**:每个判决现在都带**年化换手**(`turnover_ann`,进 ledger 行)—— 在此之前换手在 ledger、
  报告、tearsheet 里**全都没有被记录过**(只有成交笔数与胜率),所以「名义月频、实际日频」这种错位
  无处可查,那 23.9× 只能靠手算才浮出来。**一个没有报出换手的 net Sharpe 是不可读的**:读者分不清
  「信号弱」和「构造把边际交易掉了」。测试钉住它的判别力(churn 书 > 10× hold 书)与单位
  (buy-and-hold ≈ 0,而不是它的 gross)。

## 2026-07-30 · 尾部闸的门槛也算出来了:可建,但只够一次预注册 (qs-32gd,#609)

- **新增**:`research/overlay_tail_resolvability.py` —— playbook §6c 退役了 overlay 的 **Sharpe**
  判据(ΔSharpe 0.18 要 320 年),那自然的提议是换一道按**尾部**判的闸。但提议欠一笔算术:
  **尾部改善能不能在 23.7 年上被建立?** MaxDD 不是 i.i.d. 均值,没有 PSR 那样的闭式,所以用**经验
  零分布** —— 零假设选得很具体:「拥有该 overlay 自身边际分布与持续性、但**没有真实择时**的敞口
  计划」,实现为把已实现敞口序列做**循环位移**(换个起点重放同一串仓位),保留换手/平均敞口/自相关,
  只破坏「现在减仓」与「现在崩盘」之间的对齐 —— 而那正是被检验的主张。

- **变更**:结果(SPX,23.7 年,基准 MaxDD −55.2%,2000 次抽样):`reactive_vt` 观测 ΔMaxDD
  **+26.9%**(零分布 mean +2.0% / sd 10.9%,`p_tail` **0.018**)、`macro_vt` **+25.5%**
  (+3.3% / 11.2%,**0.025**);**分辨力 ≈ 18pt**。加上和 Sharpe 闸同一套多重检验账后:
  1 trial → 显著;**6 trials(`macro_vol_target` 的实际累计)→ 0.108 不显著**;10/25 → 无望。

- **新增**:**阴性对照**并入同一脚本(不是一次性检查)—— 同一计划按固定偏移错位后必须**不显著**,
  实测 +500d/+1500d/+2500d 的 `p_tail` 分别是 0.936 / 0.412 / 0.516,而真实择时是 0.019。所以检验
  测的是**择时**而非敞口形状;一个会把错位计划也判显著的版本实际在测「这个 overlay 平均持股少不少」,
  整节结论就会是空的。**没有阴性对照,「p=0.019」只是一个数字,不是一个证据。**

- **变更**:所以结论有三层 ——(1)**尾部闸可建**,不是 320 年的死局,23.7 年恰好够**一次**预注册
  检验;(2)**它救不了现有 overlay**,尾部同样要付多重检验账,而这些家族已花 6–25 次 ——
  **已经搜索过的东西不能靠换一条判据重新变成 PASS,那才是真正的后门**;(3)因此它只对**新的、
  事前预注册的**降险 overlay 有意义。拍板问题随之变精确:不是「要不要尾部闸」,而是「是否打算预注册
  新的降险 overlay」。诚实边界:ΔMaxDD 依赖样本里有没有 GFC 级事件(同一 overlay 在 purged-CV
  OOS 切片上只报 +14.5pt),**尾部门槛必须按「样本里有几次真危机」读,不可跨样本搬数字**。

## 2026-07-29 · 对照臂不再冒充家族成果;overlay 必须声明裸腿 (qs-9fp2,#607)

- **修复**:e2e 脚本习惯把**策略臂**和**对照臂**(buy-and-hold、未叠加的 `raw` 腿、MA200
  过滤器)写进同一个 `family`,而 `scoreboard` 取的是家族内 max Sharpe。审计 384 行 ledger 的实测
  代价:**8 个家族的「最佳一行」就是它自己的对照**;**31 个 PASS 里 7 行本身是基准**
  (`e2e_mvt_raw`、`e2e_mov_raw_raw`、`e2e_vrp_buy_hold`、`top_funding_saturation_base_ma200` …);
  `macro_vol_target` / `macro_overlay` / `mvt_` / `macro_vol_target_SPX` /
  `macro_vol_target_momentum` / `high52w_timing` 六族的**策略臂打不过自己声明的对照**
  (0.782 vs 0.785、0.796 vs 0.813、0.879 vs 0.900、0.832 vs 0.887),却全部记着 PASS —— 而
  `high52w_timing` 的思路闸原文就写着「必须打败 MA200」。

- **修复**:根因分两层。**报告层** ledger 没有 `arm` 维度,读者(人或 agent)分不出策略与
  对照;**正确性层** qs-oqi 建的 `overlay_net_gain_gate` 是对的,却留成 opt-in —— 而它明确要治的
  那两个脚本(`research/high52w_timing_e2e.py` 的 guard 原型、`research/macro_vol_target_e2e.py`)
  一个都没接上。不传 `benchmark=` 的 overlay 静默回落到 DSR-vs-零,而一条按波动率缩放的多头股票
  敞口靠 beta 就能过 —— **一道谁都能过的闸等于没有闸**。修法:`ledger.ARMS` + `arm` 列贯穿
  `run_experiment` → ledger;`scoreboard` 只用策略臂做家族头条,并新增 `control_sharpe` /
  `beats_control`(**未声明对照 = `<NA>`,不是 `True`**);`stack="overlay"` 且
  `arm != "control"` 时必须声明 `benchmark=`。

- **变更**:刻意**不**改 trial 计费 —— 对照臂照旧计入 `family_history`。剔除它会让闸门变松,
  而 `family_history` 的契约是「绝不放宽」;多收一点费是保守方向,有测试钉住。历史行也不做静默追认
  标注:受影响脚本显式声明 `arm` 后重跑,行按 `exp_id` 自愈。重判后的诚实判决:
  `macro_vol_target_SPX`(raw 0.81 vs reactive 0.77 / macro_vt 0.78)、
  `macro_vol_target_momentum`(raw 0.95 vs 0.92 / 0.94)、`macro_overlay`(raw 0.95 vs 0.95 / 0.86)、
  `vrp_timing`(buy_hold 0.81 vs 0.82 / 0.83)、`high52w_timing`(MA200 0.85 vs 0.79 / 0.74)
  —— **全部 REJECT**。一致结论:macro/vol overlay 簇是**降险工具不是 alpha 工具**,
  ΔSharpe ∈ [−0.09, +0.02] 而 ΔMaxDD +7…+18pt(COVID −8.0% → −2.9%)。

## 2026-07-29 · minimum_gate_length — 把闸门的「还差多少」反解成年数 (qs-jniu,#607)

- **新增**:`quant.experiment.stats.minimum_gate_length(n_trials, sr, …)` ——
  `deflated_sharpe_gate` 对**样本长度**的精确反解,补上三角形缺的一角(`max_trials` 解 N、
  `breakeven_sharpe` 解 SR、这个解 T)。已有的 `minimum_backtest_length` 是 2014 论文的经验闭式,
  假定 trial 离散度为 1 且从不计算 PSR,**把本仓闸门的真实要求低估 2.4 倍(386 trials)到 17 倍
  (1 trial)** —— 两个函数都留,并各自在 docstring 里指向对方;有测试钉住这个倍数,一旦收敛就该
  删掉一个。它求解的是一个**不动点**而非公式:expected-max benchmark 由 `√(ppy/n_obs)` 构成,
  所以加长记录同时降低门槛并锐化估计 —— **加长样本买两次证据**。契约是「最小的、够用的整数根数」
  (这么多根过闸,少一根不过),用整数二分求解,因为条件是阶梯函数,连续求根器会落在平台内部并朝
  错误一侧取整。

- **新增**:`research/dsr_frontier_scan.py` 把它扫过整本 ledger,把 REJECT 分成三类 ——
  **sample-bound**(窗口太短,信号从未被真正检验)/ **discipline-bound**(预注册能过,被自己的
  搜索淹没)/ **signal-bound**(需要换机制,不是再扫一遍)。137 个家族的结论是 5 / 22 / 97,
  而中位 REJECT 家族按实际搜索量需要 49.7 年、预注册只需 24.4 年(2.0×)。

## 2026-07-29 · Deflated Sharpe 闸门在非日频下失去校准 (qs-jniu,#607)

- **修复**:`probabilistic_sharpe_ratio` 建立在**每根 bar 的** Sharpe 上,却把年化输入用硬编码
  `√252` 反年化;而 `deflated_sharpe_gate` 是按 market 日历年化的(`crypto 365` / `A股 242` /
  `1min ≈ 98280`)。两个日历不一致时整个 `z` 被 `√(ppy/252)` 重缩放 —— 闸门不是变松也不是变紧,
  **是失去校准**:`sr = 1.1×bench` 时 daily 报 0.5625(正确值),5min 报 0.9175,1min 报
  **0.9990**。也就是说分钟频下 DSR 退化成「Sharpe 是否比 benchmark 高一点点」,多重检验 haircut
  实质失效 —— 一个只会输出 0 或 1 的闸门没有判别力。`breakeven_sharpe` 更是在**同一个函数内部**
  自相矛盾:用 `periods_per_year` 计算 `trials_sr_std`,却调用硬编码 252 的 PSR 打分,于是它返回的
  「刚好过闸的 Sharpe」实际过不了闸。修法是把 `periods_per_year` 贯穿
  `probabilistic_sharpe_ratio` / `minimum_track_record_length` / `breakeven_sharpe` /
  `max_trials` / `honesty_report` 与闸门本身,默认仍是 252。

- **变更**:**历史判决零位移**,已逐行核对而非声称 —— `us.stock`/`fx.spot` 本来就是 252
  (硬编码假设的正是这个值),`cn.stock` 242 与 `crypto.spot` 365 的方向是**收紧**,且 384 行里
  无一行跨越 0.95 阈值(两个方向的翻转数均为 0)。顺带补上一个可审计性缺口:ledger 现在记录
  `periods_per_year`。这次修正不得不靠 `market` 列反推每行用了哪个日历,而 31 个 PASS 里有 25 行
  (旧 schema 的 overlay 路径)既无 market 又无 `dsr_prob`,永久不可审计。

## 2026-07-29 · 研究判决终于写进 canonical ledger + 补上缺失的基线取数入口 (qs-z9pd,qs-q3dn,#607)

- **修复**:ADR-0009 把 ledger 搬出了 git 工作树,理由写得很清楚 —— 累计多重检验计费
  (`family_history`)就是从那份历史推出来的,**账本碎片化 = 静默少收费**。但迁移只改了库,
  **没改调用点**:81 个 `research/*.py` 仍硬编码 `LEDGER = Path("research/ledger")`,于是每次研究
  运行又把判决写回 per-worktree 的 gitignored 目录,把 ADR 治好的病重新种回去 —— 判决随 worktree
  被删而消失(本仓一度积压 ~142 个 worktree),worktree A 的判决对 worktree B 不可见(跨 worktree
  少收费),于是 canonical 那 384 行其实是**旧快照**:它既没有 `oos_n_bars` 也几乎没有 `ts_n_obs`,
  而这两列是后来才加的,即近期研究一行都没落进 SoT。全部改为 `LedgerRoot.canonical()`
  (`os.environ` 兜底的 smoke 账本作为显式沙箱保留),并加 CI 守卫
  `tests/experiment/test_research_writes_canonical_ledger.py` 防回退。

- **新增**:`quant.data.provision.baseline_close_panel(*, provision=True)` —— 读 bars 基线的
  **单一入口**。committed 基线 `market_data/us/stock` 于 2026-07-11 退役,而 **24 个脚本手抄了
  逐字节相同的两行读盘循环**,路径一搬就集体 `FileNotFoundError`(已实测 fornax 上该目录同样不
  存在),它们再也无法重跑以复现自己的 ledger 行。主线上的两个脚本已切换,其余 23 个列在
  qs-q3dn。**重复一个常量是麻烦,重复一个取数循环是一队脚本一起腐烂。**

## 2026-07-29 · Nautilus 1.221→1.230 升级评估:裁决不升,Deribit 期权覆盖判词更正(qs-lwdv,#605)

- **裁决**:隔离 py3.12 venv(不碰仓库 pin,`pyproject.toml`/`uv.lock` 全程未动)实测
  `nautilus_trader==1.230.0`(PyPI latest,2026-06-29)。三档对照(1.221→1.224→1.230,只换
  nautilus 一个包,pandas 2.3.3/numpy 2.4.6 与 `uv.lock` 完全一致)把破坏面精确拆成三类:
  (a) 环境 artifact(`lint-imports` PATH 问题,不算数);(b) py3.12 环境本身的问题,与
  nautilus 版本无关(prefect `GatherTaskGroup` abstract class × 19、`test_replay_matches_
  committed_golden[us_diversified]` 的 cp311→cp312 wheel ABI 浮点求和顺序噪声
  `max_abs_deviation≈2.78e-17`——已用真实生产环境 py3.11.5+nautilus 1.221.0 核实该测试
  2/2 全绿,证明与 nautilus 无关);(c) **真正可归因于 nautilus 版本本身的回归**——
  `nautilus_time_bars()`(`src/quant/data/tick/nautilus_bars.py`)与 `panel_view` 的
  `aggregated_N` 路径在 1.221 下全绿、1.224/1.230 下逐字节相同失败(`TestClock.
  advance_time_c` 抛 `to_time_ns was < time_ns (not monotonic)`,drop_partial 场景产出
  0 根 bar)。另外发现 `nautilus_trader>=1.222`(Deribit adapter 首次出现的版本)起
  `requires-python` 变成 `>=3.12`——升级即项目 python 下限跟着提升,是比"换个依赖版本"
  大得多的决定。**裁决:不升,等 X**(qs-eiy0 py3.12 floor 决定 + qs-bwsq bar 聚合器回归
  排查两票都过前继续钉 1.221.0)。
- **判词更正**:`docs/adr/0010-nautilus-as-hard-dependency-retire-parallel-abstractions.md`
  的「Deribit 无原生适配器」判词已证伪并更正——源码 + 运行时实测确认 `DeribitProductType.
  OPTION`/`OPTION_COMBO` 存在,`instruments_from_pyo3` 能把期权 instrument load 成
  `CryptoOption`/`CryptoOptionSpread`,`adapters/deribit/data.py` 有期权专属的
  `_subscribe_option_greeks`,订单簿/下单路径通用不按品类过滤。qs-y1na 的 `BaseBroker`
  桥保留理由从「无原生适配器可选」改为「原生适配器存在但迁移没有紧迫性,桥已建好在用」。
  `OrderStatus` 的 `VOIDED` 枚举分歧(jao4 记录的风险)核实仍未出现——1.230.0 里 Python/
  Rust 两侧都还是 14 态。
- **产出**:`bd show qs-lwdv` notes(完整三档对照数据 + Deribit 源码取证)、跟进票
  qs-eiy0(py3.12 floor 决定)、qs-bwsq(bar 聚合器回归排查)。本票零 pin 变更;收工前
  `uv sync` 确认仓库环境回到 1.221.0 且全量测试仍绿。

## 2026-07-29 · P3 机械批:四张小票打包(qs-6y5a/qs-rueg/qs-08jf/qs-ip49,#604)

- **修复**:`nautilus_engine.py` 残留 7 处函数体内 `nautilus_trader` import 提升为模块
  顶层(qs-6y5a)——jao4(#575)清单遗漏,qs-l8e2 评审记录待后续票清理。纯形态迁移,决策
  路径零改动;`test_nautilus_fill_model.py` 两处 `mock.patch` 目标同步改为
  `quant.backtest.nautilus_engine.FillModel`(patch where it's used——顶层 import 后源
  模块补丁不再生效)。
- **修复**:`test_dryrun_book_suite.py` 的 `_CACHE_PRESENT` 缓存探测从「目录非空」精确到
  「`SLEEVE_UNIVERSE` 20 名 + 每个 `BOOK_REGISTRY` book 自己 universe 的 ticker 逐一核实
  归档」(qs-rueg)——全量 `uv run pytest -q` 跑批下,某个无关测试只补全 `BOOK_REGISTRY`
  自身 ticker(VZ/AMZN/SPY/...)时旧探针被骗过,`test_suite_has_no_unexplained_problems`
  撞上 `_run_suite()` 的「no baseline data」路径报 `AssertionError`——这是本批修复后在
  全量跑批里消失的可见收益(改为精确 skip 并带缺失清单)。
- **重构**:`panel.py`(503 行)拆分——`panel_view` + 七个私有 helper 移到新文件
  `src/quant/data/panel_view.py`,纯移动零行为改动(qs-08jf ①);`audit_panels` 新增
  `max_abs_overnight_bias` kwarg,对称 `audit_bars` 同名参数,透传给
  `_check_panel_field_basis_consistency`(②);`panel_view` 新增 double-apply 运行时
  守卫——`adjustment_scale` 非空且请求 `close` 字段时,拒绝「rescale 在 scale 自己记录
  真实阶跃的日期又重新引入可比量级跳变」这一可检测的双重复权情形(③);Protocol 解环
  惯用法(结构类型绕开 import-linter acyclic-siblings 环)在本仓第四次独立出现
  (`TradableBook`/`_TokenSpec`、`ReplayableBook`、`_MomentLike`、`RiskGate`)——
  `CONTEXT.md` 新增"工程惯用法"一节一次写清论证,四处 docstring 改为引用它(④)。
- **新增**:`audit_bars` 新增 `source`/`exchange`/`weight_bearing` 三个 kwarg,加 ccxt
  交易所白名单闸(qs-ip49)——qs-3jxz(#599)裁决遗留:仅 okx 经真实探针实证归一 K 线
  时间戳语义,其余 150+ ccxt 交易所 unverified。白名单复用 `ccxt_src.py` 已有的
  `_OPEN_STAMPED_VERIFIED_EXCHANGES`(同一常量,不建第二份拷贝);非白名单交易所在
  `weight_bearing=False`(默认,研究/探索路径)降级为 WARN,`weight_bearing=True`
  (调用方在建/promote 真书)FAIL。
- **验证**:每票 `uv run pytest`(scoped)全绿;批次收工前 `uv run pytest -q`(全量,
  4361 passed / 42 skipped,零 fail)+ ruff + ruff format + mypy src(454 files)+
  lint-imports(8/8)+ `uv run --extra docs mkdocs build --strict` 全绿。

## 2026-07-29 · 旗舰 onboarding 文档:v0.5→v0.7 演进史 + 架构导览(#603)

- 新增 `docs/onboarding/v05-to-v07-evolution.md`——按「病—诊断—药—证据」结构讲清 v0.5(研究
  漏斗成熟)→v0.6(ADR-0008 实盘路线定案/ADR-0009 ledger 出 worktree/IBKR 10141 三次误诊/
  overnight_etf 分叉事故)→v0.7(qs-x8s7 证据工具、ADR-0010 平行抽象审计、ADR-0011 时点原语、
  bar 时间戳逐 vendor 实证、cadence 不变性五连、BookStrategy 去重、六张风控票、run_experiment
  两段拆分、changelog 碎片化、v0.7 全流程验收 e2e)全部十条依赖序工作,每条决定带实测数字与
  ADR/PR 号,末尾五条方法论各配一个本轮真实战例。
- 新增 `docs/onboarding/architecture-tour.md`——以 `overnight_etf` 一本书为主线走完数据面
  (raw→bars→panel、vendor 时间戳表、复权、audit 闸、panel_view/cadence 不变性 mermaid 图)→
  时间(moments 三形状)→策略生命周期全程(mermaid 图 + 每道闸的判据/绕过后果表)→两壳三表
  (BookStrategy vs LiveEngine)→仓库导航(四 ABC/Symbol/yaml/import-linter 8 契约/四段食谱)→
  真实事故博物馆(幽灵股息/left-labelled/set() 非确定性/跨架构 float/惰性 import/HALTED 冻
  出场/SELL 绕帽/决策匹配但没成交/IBKR 10141),文件:行号与命令均可核。
- mkdocs nav 挂载两页至「给工程师」section("0a"/"0b");`uv run --extra docs mkdocs build
  --strict` 绿。零 `src/` 改动(纯 docs 轮)。

## 2026-07-29 · shadow 并跑:新旧路径同消费实时流,新路径只记录不下单(qs-x7u0,#602)

- **新增**: `quant.strategy.shadow_recorder.ShadowRecorder` —
  `BookStrategy`(qs-wnok)的记录模式变体:每个 moment 照常算 `target_weights`,但
  `_rebalance` 被**替换**(不是 `if shadow: skip`)成只转发给注入的 `on_decision`
  回调,`_market` 额外兜底 raise——结构上不可能下单,不是"记得别下"。`BookStrategy`
  自身新增 `_on_decision` 钩子(每次评估的决策,含 warm-up `None`,都会调用一次;
  `BookStrategy` 本身是 no-op),是这个变体的唯一侵入点。
- **新增**: `quant.experiment.replay_decisions.DecisionRecorder` /
  `diff_shadow_replay` / `ShadowDiffReport` —
  录制格式复用 `Decision`(同一词汇,`SHADOW_PANEL_FINGERPRINT` 哨兵值让误用
  `diff_sequences`(qs-x8s7,同路径重构等价,`atol=0`)立刻报错指向正确工具);新比对器
  按 `(moment_utc, mark_field)` 键比对(默认 `weight_atol=1e-9`),报分歧率而不是
  真假判据——诚实划界:shadow 只证明跑过的那段行情上一致,不证明所有情形(spec §5)。
- **新增**: `quant.execution.trading_node.build_sandbox_node` 扩 `live_strategies=`
  参数(不新起平行函数)——接一个已构造的 Nautilus `Strategy` 对象(而非声明式
  `ImportableStrategyConfig`),`node.trader.add_strategy(...)` 是
  `scripts/ib_overnight_node.py` 已用的同一机制。`quant.papertrack.shadow.
  build_shadow_node(book, venue=...)` 是并跑组装:`BOOK_REGISTRY` 证书 + `ShadowRecorder`
  + `DecisionRecorder` + `build_sandbox_node`,一步到位;真连接的手动 runbook 在其模块
  docstring。
- **新增**: `quant shadow-diff --shadow <jsonl> --replay <jsonl>` CLI(#602)——**从不非零
  退出**(与 `replay-decisions` 的硬闸相反),打印分歧率报告给人读。
- hermetic 测试全绿:`tests/strategy/test_shadow_recorder.py` /
  `tests/strategy/test_book_strategy.py::TestOnDecisionHook` /
  `tests/experiment/test_replay_decisions.py::TestDecisionRecorder`/
  `TestDiffShadowReplay` / `tests/execution/test_trading_node.py::TestLiveStrategies` /
  `tests/papertrack/test_shadow.py` / `tests/cli/test_shadow_diff_cli.py`——全部 mock 数据流,
  不需要真沙盒连接。

## 2026-07-29 · book_e2e 风控归属裁决:venue 帽豁免,spec 风控可选接入(qs-snpp,#601)

- **裁决**: `BookNautilusEngine`(`src/quant/backtest/book_engine.py`)/`book_e2e_check`
  (`src/quant/experiment/book_e2e.py`)此前对 Nautilus `RiskEngine` 和本仓
  `RiskManager` 两套风控**都不接**——qs-p8js 的两壳表把这记成"`ib_node.py` /
  `book_e2e.py` 都没建过一个"，本票把这半条残留裁清楚，按机制分别裁决而不是一刀切:
  - **IB TradingNode 壳的 `$125k` fat-finger 名义帽**（`settings().
    ib_max_notional_per_order_usd`，qs-9d0t）**显式豁免**：这是单一 venue（IB）的
    兜底常数，book_e2e 要跑遍本仓支持的每个市场（cn.stock/crypto/fx/...），多数根本
    不碰 IB——把一个 venue 的常数焊进 market-agnostic 的执行闸，正是 CLAUDE.md 警告
    的平行 API 问题。
  - 本仓自家 `RiskManager` 的 **`max_position_pct`/`max_gross_exposure`（spec 级仓位
    风控）改为可选接入**：`BookNautilusEngine(risk=...)` /
    `book_e2e_check(..., risk=...)`，默认 `risk=None`（不改变任何既有调用行为）。
    取证发现这两个 cap **不是**烘进 `target_weights()` 输出的（没有任何 book 的权重
    函数按自己 spec 的 cap 做过 clip）——`RiskManager.check()` 是唯一真正执行它们的
    地方，而且 `run_track` 的实盘路径每单都过这一关。不给 book_e2e 接的话，这道闸会
    放行一个实盘会被部分拒单的决策，静默测量一个根本不会真正部署的场景。
  - 传入方式：结构化 `RiskGate` Protocol（`quant.backtest.book_engine.RiskGate`），
    不是具体 import——`quant.execution.policy` 已经反向 import
    `quant.backtest.execution`，真正 import `RiskManager` 会闭合
    `quant-acyclic-siblings`（`.importlinter`）禁止的兄弟包环。调用方传一个真正的
    `RiskManager` 实例即满足该 Protocol。拒单记录进 `BookBacktestResult.skipped`，
    `reason="risk_denied"`，与既有的 `"lot"`/`"price_limit"` 审计记录同一套约定。
  - `BookStrategy._market()`（`src/quant/strategy/book_strategy.py`）归属一并写死：
    这条路径是 Nautilus-native，风控完全委托给它注册的那个
    TradingNode/BacktestEngine 自带的 Nautilus RiskEngine（当前唯一调用方
    `scripts/ib_overnight_node.py` 用的是 `build_ib_node_config` 的
    `LiveRiskEngineConfig`），从不直调 `RiskManager`——docstring 指向
    `ib_node.py` 的三壳表。
- 完整裁决理由写进 `ib_node.py` 模块 docstring 的三壳表（LiveEngine/BrokerRouter、
  Nautilus TradingNode、BookNautilusEngine 各一行）+
  `BookNautilusEngine`/`book_e2e_check` 的类/函数 docstring。
- 新增测试：`tests/backtest/test_book_engine.py::TestRiskGate`（默认 `risk=None` 不变、
  宽松 cap 不失真、`max_position_pct` 拒单并审计、IB 名义帽豁免的守卫测试）、
  `tests/experiment/test_book_e2e.py::TestRiskGateThreading`（`risk=` 接进默认引擎、
  `engine=` 显式传入时 `risk` 被忽略）。见 `bd show qs-snpp`。

## 2026-07-29 · Nautilus Instrument 手数/tick 接对 instrument_spec,发现原生强制的上限(qs-30mv,#600)

- **修复**:`NautilusEngine._instrument_for`(`src/quant/backtest/nautilus_engine.py`)
  的 us.stock / cn.stock 分支不再用 `TestInstrumentProvider.equity()`——那个夹具无论
  传入什么 venue 都返回 `lot_size=100`，cn.stock 的 100 手是**撞对**（yaml 恰好也是
  100），us.stock 却悄悄读到错的 100（yaml 是 1），只是没有测试响亮到让人注意。新增
  `_equity_from_spec()` 从 `instrument_spec(market)`（`config/markets/*.yaml`）构造真实
  `Equity`（`price_increment`/`lot_size` 都对，与 `target_shares` 同一个 source of
  truth）。
- **裁决（二选一，票面倾向 1，实测后为混合结果）**：**构造侧**采用裁决 1——
  instrument 现在从 spec 建，不再是夹具巧合。**强制侧**降级为裁决 2——实测证明
  nautilus-trader 1.221.0 的 `Instrument.make_qty` 只按 `size_increment` 的**小数精度**
  取整（整数增量精度为 0），从不按整数倍/步长量化，`Equity` 类还硬编码
  `size_increment=1`；一张 lot_size=100 的 instrument 上下 150 股订单会被原样接受，不
  取整（`test_nautilus_lot_size_is_documented_decorative_not_enforced` 钉死这一行为，
  代码里附 `equity.pyx`/`base.pyx` 出处）。这是 nautilus-trader 这个版本的上游限制，
  不是我们的设计选择——`target_shares`（`quant.portfolio.sizing`）因此仍是唯一板手数
  强制层，`book_engine.py` 加了注释说明二者绝不能失联。
- **测试**：`tests/backtest/test_nautilus_engine.py` 新增 us.stock/cn.stock 的
  lot/tick 对齐测试 + 一条 decorative 守卫测试；`tests/backtest/test_book_engine.py`
  新增跨市场 `spec.lot_size == instrument.lot_size` 一致性测试（不再靠夹具巧合钉死
  cn.stock）。`uv run quant replay-decisions --book {us_diversified,overnight_etf}
  --against golden` 两 book 决策序列逐位 identical（预期如此：决策序列纯粹来自
  `spec.target_weights`，从不触达 Nautilus instrument 构造，这次改动的作用域完全在
  决策序列之外）。
- **范围外发现**：`config/markets/crypto_option.yaml` 的 `contract_size` 从未映射到
  Nautilus `OptionContract`/`CryptoOption`（两类已在 1.221.0 确认存在）——期权
  instrument 构造（strike/expiry/underlying/settlement）代价远超本票的 equity 小修，
  另立 qs-odmp。

## 2026-07-29 · 逐 vendor 核实 bar 时间戳语义:ib_source/ccxt(okx)/eodhd_intraday 归一,yahoo/gecko 禁入(qs-3jxz,#599)

- **修复**:`ib_source.py` 改读 `ts_init`(收盘,Nautilus 自己的 IB 集成语义)而非
  `ts_event`(开盘)——对照已安装的 `nautilus_trader` 包里
  `_ib_bar_to_ts_event`/`_ib_bar_to_ts_init` 实证,IB 原始 bar 戳的是**起始**,此前
  `fetch_bars`/`bars_to_close_panel`/`bars_to_panels` 全部读错了字段,每根 IB bar 早了
  一个 bar 宽度。无 golden 需要重生成(没有已注册 book 的 golden 决策读 IB 数据)。
- **修复**:`ccxt_src.py` 给 `okx`(crypto.perp 的唯一数据面,非 opt-in)加 +1 bar
  宽度归一——实测(`research/logs/qs-3jxz_okx_ts_probe.*`)okx 的 1m/1d 蜡烛戳的是**开
  盘**(抓到仍在成型的当前 bucket 用起始时刻当 ts)。其余 ccxt 交易所维持原样、标记
  unverified;`audit_bars` 层的白名单拒绝是后续票,本票未实现。
- **修复**:`eodhd_intraday_src.py` 同样 +1 bar 宽度归一——用"开盘量能尖峰落在哪根
  bar"实测(`research/logs/qs-3jxz_eodhd_intraday_probe.*`)确认 vendor `timestamp`
  戳开盘,不影响 `.baseline_cache`(那是 `EODHDEODSource`/日线专用)。
- **决策**:`yahoo_chart_src.py`(日线+分钟线均已违约)/`gecko_src.py` 显式禁入承重
  路径——两者都确认从未被任何 `config/markets/*.yaml` 设为 `data.source`,禁入零代价。
- **结论**:`eodhd_eod`/`raw_src`(核对 `scripts/eodhd_archive.py` 的 tz-naive 断言)/
  `cn_stock`(jqdata)/`akshare_cn`/`yfinance` 的 date-only 字段落在 UTC 午夜是全链路
  一致的既定编码,不是收盘时刻约定的违反(没有时:分:秒可供选边)。
- **测试**:`tests/data/test_bar_timestamp_convention.py`(qs-6gv8 固化门)逐 vendor
  更新为可核查结论;`uv run pytest`(全量 831+ 用例)+ ruff + mypy src + lint-imports
  全绿。

## 2026-07-29 · 订单归属可追溯:TradeDB 加 `book` 列(qs-offm,closing qs-p8js Q4,#598)

- **新增**:`TradeDB`（`src/quant/execution/trade_db.py`）的 `orders` / `order_lifecycle`
  两张表各加一列可空 `book TEXT`——之前"哪个 book 下的单"纯粹是 `trade_db_path`
  指向哪个 sqlite 文件这个**外部约定**，库里没有任何字段能查询/约束它，两个 book
  不小心传了同一个路径也发现不了（qs-p8js 取证）。`record()` / `record_submit()`
  新增可选 `book=` 参数落列；已存在的 DB 文件在 `TradeDB.__init__` 走一次性
  `ALTER TABLE ... ADD COLUMN`（`_ensure_book_column`，PRAGMA table_info 探测后按需
  执行）迁移——sqlite 加一列无默认值的可空列是纯元数据操作、不重写表，比在每个读
  路径加兼容分支更简单；迁移前的旧行 `book` 落地为 `NULL`，是诚实的"归属未知"而非
  编造默认值。同一 `order_id`/`client_id` 重复 `record`（幂等重放）用 `COALESCE`
  保留先记录的 book，后一次不带 `book=` 的调用不会把已知归属清空。新增
  `TradeDB.book_of(order_id)` 只读访问器。
- **变更**:`scheduler/flows/daily.py::_run_book_path` 在 `db.record(order)` 调用点
  穿透 `book=book.name`（`BookSpec.name`）——`place_book_orders`/`rebalance_book`
  产生的每笔单落库时即带 book 归属。`BrokerRouter.flatten_all()`
  （`src/quant/execution/router.py`，qs-nl2f/#597）新增可选 `trade_db=` 参数，传入时
  把每笔真正提交成功（非 REJECTED）的平仓单以 `book="kill"` 显式标注写入——kill 出场
  产生的单能在同一份审计轨迹里被认出"这是 kill 触发的"，而不是与正常 book 的单混在
  一起靠猜。`quant kill` CLI 新增可选 `--trade-db-path`（仅在 `--flatten` 时生效，
  cancel-only 不产新单，无需落库）打通到 `flatten_all(trade_db=...)`。
- **权衡（票据要求核实/说明）**:`client_id` 保持不变（仍是 `f"live-{key}"`），book
  走独立列而非拼进 `client_id`——`client_id` 是 broker 侧幂等标识，对账
  （`BrokerRouter._order_broker` / `TradeDB.record_submit` 的 client_id 主键）已经在
  用它做 key，改动它的格式有牵连既有对账路径的风险；独立列是纯新增，不动任何既有
  字段语义。同标的跨天 `client_id` 撞名（票据里提到的次要问题）本票不处理。
- **不做（stretch，见代码内 TODO）**:与 `qs-x8s7` `DecisionSequence` 的关联——那是
  研究侧对历史 panel 的纯函数重放/比对工具，不是执行侧持久化状态，强行耦合会让
  `TradeDB` 依赖研究重放的确定性；需要时另开票。
- **测试**:`tests/execution/test_trade_db.py`（新库直建 + 旧库迁移两条路径、
  COALESCE 幂等重放、`book_of` 未知 order_id）、`tests/execution/test_broker_router_kill.py`
  （`flatten_all(trade_db=...)` 落库 `book="kill"`、REJECTED 不落库、无 `trade_db=`
  不写入）、`tests/cli/test_kill_cli.py`（`--trade-db-path` 端到端、cancel-only 忽略该
  选项）、`tests/scheduler/test_daily_book_live.py` 扩展既有的
  `test_daily_flow_book_path_persists_broker_across_calls` 断言两天落库的每笔单
  `book == spec.name`。全 hermetic。见 `bd show qs-offm`。

## 2026-07-29 · 跨 broker 聚合撤单/清仓入口 + 独立 `quant kill` CLI(qs-nl2f,#597)

- **新增**:`BrokerRouter.cancel_all()` / `flatten_all()`(`src/quant/execution/router.py`)
  ——qs-p8js 取证发现 `BrokerRouter` 只有单笔 `cancel(order_id)`,要求 order_id
  先在进程内 `_order_broker` 字典里(只有本进程 submit 过的订单才记得住,重启/新
  进程里的挂单发现不了)。`cancel_all()` 改为遍历**每个已配置 broker**,用
  `broker.open_orders()`(与 `boot_reconcile` 同一个 venue-truth 源)发现挂单再逐笔
  cancel;`flatten_all()` 先 `cancel_all()` 再对每个 broker 的持仓复用
  `RiskManager.flatten_orders()`(qs-lve.4 落地时是纯生成器、零调用点,这是它第一个
  生产调用点)生成 reduce-only 市价单,**直接对持仓所在的那个 broker 提交**(不走
  `for_symbol` 按 symbol 路由——两个 broker 可能都"支持"同一市场,按 symbol 路由可能
  把平仓单发给一个根本没有该仓位的 broker)。两个方法都是**尽力而为**:一个 broker
  抛错不影响其余 broker 继续处理,每笔订单的成功/失败都在 `BrokerActionResult`
  里逐条报出,不是原子跨 venue 事务。`flatten_all` 生成的平仓单**不经过**
  `RiskManager.check`/`LiveEngine`——kill 触发的出场必须不受它自己想绕开的敞口/频率
  /回撤闸阻拦(qs-cyre / #591:REDUCING 与 HALTED 都留着出场门敞开着)。
- **新增**:`BaseBroker.open_orders()` 补齐 `PaperBroker`(仅报告已 ack 的 `OPEN`
  挂单,`SUBMITTED` 在途单本就不可撤)与 `CCXTBroker`(`fetch_open_orders()`,状态
  映射与 `submit()` 共用 `_status_from_ccxt` 避免两条读路径解释不一致)——`AlpacaBroker`
  此前已实现。`execution/broker_factory.build_kill_router()` 把这些装进一个专给
  kill 用的 router:`paper` 模式只建**一个** `PaperBroker`(避免同市场建两个实例互相
  打架);`sandbox`/`live` 走与正常下单相同的 key 门(`resolve_brokers`),kill 不会拿
  到比正常下单更松的凭证校验。
- **新增**:独立 `quant kill` 子命令(`--cancel-only` 默认 / `--flatten` 需 `--yes` 二次
  确认 / `--json`)——不依赖 Prefect/`daily_flow`/`LiveEngine` 心跳,一个卡死的
  scheduler 进程杀不掉这条命令能不能跑。人类可读报告逐 broker 打印
  attempted/succeeded/failed,任何失败非零退出。CLI docstring 与报告输出都**总是**
  显式列出 Nautilus TradingNode/IBKR 壳(`execution/ib_node.py`)为"未覆盖 venue"——
  它是完全独立的进程/message-bus,`BrokerRouter` 够不到,绝不能假装已经撤了。明确
  不做:不建真带外网络通道/备用 API key——真实的网络分区/key 失效故障下,进程内任何
  "第二连接"都无效,唯一有效应急预案是交易所侧手动操作(runbook 问题,非代码问题,
  qs-p8js 已核对裁决)。`tests/execution/test_broker_router_kill.py` /
  `tests/execution/test_broker_factory.py` / `tests/broker/test_broker_paper.py` /
  `tests/broker/test_broker_adapters.py` / `tests/cli/test_kill_cli.py` 全 hermetic
  (mock broker,含部分失败场景)。见 `bd show qs-nl2f`。

## 2026-07-28 · run_experiment 拆两段根修 run_queue 同 family 并行少计 n_trials(qs-u201,#596)

- **修复**:`run_experiment` 内部拆成 `precompute_experiment`(段 A——OOS 收益 + 全部不读
  ledger 的闸,embarrassingly parallel,占 ~99% CPU)+ `finish_experiment`(段
  B——`family_history` 计费、DSR/net-gain 闸、落 ledger,串行、廉价)。`run_experiment`
  自身签名与单跑行为**零变化**(即 `finish_experiment(precompute_experiment(...))`,几十处
  调用点不用改)。`run_queue(n_jobs>1)` 现在把段 A 丢进 worker 池(任意完成序),段 B 永远在
  主进程按**队列序**(不是完成序)逐个串行跑——同 family 批次并行的 `n_trials_effective`/
  `dsr_prob`/`verdict` 现在与 `n_jobs=1` 逐字段相同,且两次并行跑之间也相同(票面实测过的
  「同输入两次并行给出不同 effective 序列」不可复现问题一并解决)。
- **变更**:`#558` 的止血护栏 `SameFamilyParallelError`(检测到同 family 批次 `n_jobs>1` 直接
  拒跑)不再触发——它存在的理由(段 A/B 混在一个函数里,worker 读 ledger 的时机不可控)已被
  拆分消除;类保留(CLI 的 `except` 分支仍引用它)但不再被构造。`quant jungle-autoloop
  --n-jobs` 与 alpha zoo `run_queue(--n-jobs)` 现在对同 family 批次也安全并行。
- **测试**:`tests/experiment/test_cumulative_dsr.py` 新增段 A/B 等价 + 乱序 stage-A 仍与队列序
  串行逐字段一致 + 两次并行互相一致三条;`tests/alpha/test_alpha_sources.py` /
  `tests/alpha/test_zoo_queue.py`(8 候选同 family,`n_jobs=4`)/ `tests/test_jungle_autoloop.py`
  的拒跑测试改写为并行≡串行等价测试(测试资产转化,不是删除)。

## 2026-07-28 · v0.7 聚合 review·实验层 修复批次:changelog 自引用 + 同日碎片排序 + PR-link 硬闸加固(#595)

- **修复**:`changelog.d/qs-uou4.md` 标题缺自己的 PR 号 —— 全文唯一 `#\d+` 是误引 qs-spuj
  的 #587,靠它蒙混过了 docsgov 的 changelog-malformed 闸;标题改成
  `(qs-uou4,#588)`(真实 PR 号,`git log --grep qs-uou4` 可证)(#595)。
- **修复**:`scripts/changelog_compile.py` 同日多碎片排序退化成按文件名倒序 —— 与合并序
  无关,当前 `changelog.d/` 下 10 个碎片全同日 2026-07-28,实测编译序混乱。改成从碎片正文
  解析的最大 PR 号(`_pr_number`,复用 `_PR_REF` 语义)降序 tie-break;PR 号缺失的碎片排
  在其日期分组最后并打印 warning。新增
  `test_same_day_fragments_sorted_by_pr_number_not_filename` /
  `test_same_day_fragment_missing_pr_number_sorts_last_and_warns` /
  `test_pr_number_takes_max_of_multiple_references` /
  `test_pr_number_none_when_absent`(`tests/docsgov/test_changelog_compile.py`)(#595)。
- **加固**:`quant.docsgov.changelog.check_changelog` 新增 `expected_pr` 参数 —— 有值时
  PR-link 判据从"碎片新增行里出现任意 `#\d+`"收紧成"必须是本 PR 自己的号",不能靠引用
  别的票的 PR 号(如 qs-uou4 那次)蒙混过关;没有值(本地跑 / push 事件)时退回原宽松
  判据。CI 的 `pull_request` 事件在 "Docs governance gates" 步骤里把
  `github.event.pull_request.number` 通过 `DOCSGOV_PR_NUMBER` env var 传给
  `python -m quant.docsgov`(`.github/workflows/ci.yml`),`__main__.py` 读取后传入
  `check_changelog`。新增 5 条测试覆盖自引用通过/跨票引用被拒/无 PR 号回退宽松/pull-URL
  形式匹配/子串误判防护(`tests/docsgov/test_docsgov_changelog.py`)(#595)。
- **文档**:`PanelFingerprintMismatchError` 的报错信息(`src/quant/experiment/
  replay_decisions.py`)追加一句排查线索 —— 若两侧代码未变,先检查 `.baseline_cache` 是否
  被冷重建/重新 provision:vendor 复权序列随新拆股/分红整体偏移会触发本错误,参见
  `csv_store.py` 的跨平台浮点解析先例(qs-3qyx)——同一类"外部原因导致虚假 fingerprint
  不一致,不是真回归"。`research/gen_golden_decisions.py` 与
  `src/quant/papertrack/golden_decisions.py` 的 docstring 同步补上冷缓存分支说明(#595)。
- **验证**:`uv run pytest tests/docsgov -q`(80 passed / 2 skipped,docs extra 未装的
  两条 live-board 测试跳过)+ `tests/experiment/test_replay_decisions.py` +
  `tests/experiment/test_replay_decisions_golden.py` 全绿 + ruff check/format + `mypy src`
  全绿(#595)。

## 2026-07-28 · IB TradingNode 壳补 max_notional_per_order fat-finger 帽(qs-9d0t,#593)

- **修复**: `build_ib_node_config`(`src/quant/execution/ib_node.py`)现在给 Nautilus
  `RiskEngineConfig.max_notional_per_order` 显式赋值——qs-p8js 取证发现 IB
  TradingNode 壳(真钱路径,IBKR)此前从未传 `risk_engine=`,库默认的空 `{}` 等于
  **无上限**,而 BrokerRouter 壳至少还有 `RiskManager.max_order_notional` 兜底;
  两壳风控覆盖不对称,不对称的一半正是真钱壳。新增
  `default_ib_max_notional_per_order(load_ids, cap_usd=...)`:按 `load_ids`(节点实际
  加载的 instrument id 集合)逐标的给同一个扁平美元帽,不在本模块里硬编码
  `us_diversified` 25 标的名单第二份拷贝——节点为哪个 book 建就自动覆盖哪个 book 的
  全部标的,不会因为忘记同步而漏保。默认值 `Settings.ib_max_notional_per_order_usd
  = 125_000`(USD,整数,对齐 Nautilus 自己 `RiskEngineConfig.max_notional_per_order`
  的 `dict[str, int]` 类型):propshop AUM 上限 <$0.5M(`CLAUDE.md`「资金规模」)×
  `flow_production_risk_manager()` 在 BrokerRouter 壳上已经在用的
  `max_symbol_position_pct=0.25`(`quant.scheduler.flows.daily`)——借用一个已经过审
  的比例,而不是另挑一个不相关的数字。
- **Fail-closed**: `orders_enabled=True` 时若 `max_notional_per_order` 解析结果为空
  (显式传 `{}`,或 `load_ids` 为空/未传导致默认也是空),`build_ib_node_config` 抛
  `LiveBrokerConfigError` 拒绝构建——不区分 paper/live,与模块里
  `read_only_api` 默认关闭同一套"宁可拒绝启动,不默默无帽运行"姿态。仅
  `orders_enabled=False`(只读观察节点)才允许空帽,因为观察节点本就不下单,无帽
  不构成风险。
- 模块 docstring 补了 qs-p8js 取证的"两壳风控覆盖对照表"(Nautilus `RiskEngine` vs
  自家 `RiskManager`,各覆盖哪个壳),免得下次又要重新读源码取证一遍。不把两套风控
  合并——qs-df69 的裁决维持,超出本票范围。
  `tests/execution/test_ib_node.py` 新增 5 条(默认值来自 `load_ids`、覆盖
  `us_diversified` 25 标的、显式空帽 fail-closed、空 `load_ids` fail-closed、只读节点
  允许空帽)。见 `bd show qs-9d0t`。

## 2026-07-28 · RiskManager 补 SELL 开空敞口上限——单笔/gross 两 cap 不再仅查 BUY (qs-243k,#592)

- **修复**: `RiskManager.check` 的 `max_position_pct`（单笔名义）与 `max_gross_exposure`
  （总敞口）两个 cap 此前被 `order.side == OrderSide.BUY` 包着——任何 SELL 单完全绕过，
  包括「无持仓时 SELL = 开空」。默认配置（papertrack `max_position_pct=0.25` /
  `max_gross_exposure=0.95`）下，做空敞口在所有 live/paper 路径上事实无上限
  （`src/quant/execution/risk.py`）。这是 qs-5hjo 审计出的镜像反方向缺口：qs-5hjo 修的是
  "cap 挡住了出场"（该松的地方太紧），本票修的是"开空根本没 cap"（该拦的地方完全没拦）。
  改为按 `_exposure_split()` 的 `opening_qty`（是否新增 `|net position|`）门控，而非
  `order.side`——BUY/SELL 对称：开多/加多/开空/加空一律受 cap，reduce-only 出场
  （SELL 平多、BUY 平空）继续豁免（qs-5hjo 先例不回退，全部既有测试仍绿）。
  翻仓单（long↔short 穿零）沿用文件里已有的 `_exposure_split` 拆分口径——只charge 过 flat
  之后新开的那一段，不是整单notional，与 `max_symbol_position_pct`/`max_order_notional`
  两个 cap 已经在用的口径保持一致，不另立第三套规则。gross 的分子 `sum(abs(market_value))`
  本就是逐腿取绝对值（早已正确，验证补了 pin 测试，多空 0.5+0.5 记 1.0 gross，不会净成 0）,
  真正的 bug 只在 BUY-only 的门控条件上。
  行为变更：`tests/risk/test_risk_router.py::test_risk_allows_sell_without_exposure_check`
  （原来钉的就是这个 bug——SELL 从空仓开空绕过 cap）改写为
  `test_sell_opening_a_short_is_capped_by_max_position_pct`（断言反转为拒绝），新增
  `test_sell_reducing_a_long_still_bypasses_max_position_pct` 钉住 qs-5hjo 出场豁免没被
  误伤。`tests/execution/test_risk_trading_state.py` 新增 7 条：开空超/未超 cap、
  加空超 gross、多空并存 gross 用绝对值不是净值、翻仓单只 charge 开仓段（含放行与拒绝
  两个边界）。唯一受影响的已注册 book：`cn_pead_neutral_book`
  （`src/quant/papertrack/cn_pead.py`）的 `-1.0 INDEX` 空头对冲腿此前完全不受这两个 cap
  约束（注释原文"ceiling only bites BUYs"）——目标 gross 长~1.0+短~1.0=~2.0，旧默认
  `max_gross_exposure=1.5` 现在会真的削这条腿，已同步把默认改为
  `max_position_pct=1.05` / `max_gross_exposure=2.5`（headroom 覆盖单腿满仓 + 目标总
  gross），并加 `tests/alpha/test_cn_pead_book.py::
  test_book_risk_caps_have_headroom_for_the_now_charged_short_leg` 钉死。已跑
  `tests/papertrack`/`tests/scheduler` 全绿确认两个 long-only golden book
  （`overnight_etf_book`/`us_diversified_book`）trivially 不变。`sell_vol.py`
  （期权卖方 short-vol pod）的执行路径经 `sellvol_forward.py → PaperOptionsBroker`，
  从不经过 `RiskManager`（独立 margin 模型把关），本票不影响，不需要显式豁免通道。
  `CLAUDE.md` 架构图与 tests-as-spec 条目、`docs/architecture/{data-flow,
  live-and-event-driven}.md` 同步去掉"仅 BUY"的过时描述。见 `bd show qs-243k`。

## 2026-07-28 · v0.7 全流程验收 e2e:合成宇宙串起 panel_view→certify_book→replay_decisions→run_track→RiskManager→cost cadence

- **新增**:`tests/integration/test_v07_pipeline_e2e.py` —— 贯穿式验收测试,把 v0.7 当日落地的
  几条缝(#584/#585/#586/#587 `panel_view`+`adjustment_scale`、#588 cadence 不变性、#589
  `moments`+`certify_book`、#590 分钟档 `cost_profile`、#591 回撤闸latch到REDUCING、#592 开空敞口
  上限)在**同一个合成宇宙**上串起来,断言缝与缝之间是否自洽——单元测试各自验过自己的缝,这条测试
  验的是组合。链路:合成 raw bars(细节奏"1m"含真实拆股,诱饵行+真值行的 as-of 判别discipline)→
  `panel_view` 日频视图(`adjustment_scale` 走 #587 的 `raw_adjustment_scale`/
  `eodhd_adjustment_scale` 查表)→ `audit_panels`(未复权版本必须 FAIL——证明 fixture 里真的埋了
  拆股,不是空转;复权后必须 PASS)→ 声明 `moments` 的 `BookSpec` + `certify_tradable`(测试局部
  sanctioned 表,不污染生产 `BOOK_REGISTRY`)→ `replay_decisions` 两遍验确定性 + 日频原生面板 vs
  1m 聚合面板的决策序列逐位比对(#588 的性质在一本真实组合出的 book 上再走一遍,不是复用
  registry 自带的 fixture)→ `run_track` 用同一面板跑,其记录的目标权重序列与
  `replay_decisions` 的决策序列同源逐位核对(双向:不多不少)→ RiskManager 全闸组合(开空超
  `max_position_pct` 拒 #592、回撤触发 latch 到 REDUCING 后平仓放行开仓拒 #591、price_band 拒
  离谱限价),风险参数直接读自被 certify 的 book 自己的 `max_position_pct`/`max_gross_exposure`
  → cost cadence(#590):同一 book 的 `market`/`cost_scenario` 下 daily vs minute
  `cost_bps` 对比,并核实 `run_track` 隐式走的正是 daily 档(`resolved_cadence is DAILY` 才可能
  跑到这里,`periods_per_year_for` 会先拒绝任何非 daily book)。
  过程中抓到两个测试自身的 fixture bug(非生产代码缺陷,记录以防复现):①连续趋势下精确 2:1
  拆股当日收益幅度被自身漂移稀释到刚好低于 `audit_panels` 的 0.50 phantom-move 阈值(实测
  -0.4919),改用 2.2x 换取安全余量;②测试 book 的单标的权重(0.3)超过自身声明的
  `max_position_pct`(0.25),导致 RiskManager 静默拒绝每一笔开仓单、账本全程冻结在纯现金
  (`live_returns.std()==0`,触发 `reconcile()` 内 `Series.corr` 对零方差序列的
  `RuntimeWarning`)——这正是 `execution/engine.py` 自己文档里点名的 qs-8zjb 失败模式("被拒单
  没有任何地方报告"),改为 0.2 后修复;并新增显式断言(`result.fills`/`realized_weights` 非空、
  `live_returns.std()>0`)防止这类"决策对得上但从未真正成交"的空转回归。
- **验证**:`uv run pytest tests/integration/test_v07_pipeline_e2e.py -v`(13 passed,1.3s,零
  warning)+ 全量 `uv run pytest -q`(4169 passed / 44 skipped,无新增失败)+
  `ruff check . && ruff format --check`全绿。未改动 `src/`,故不需要 `mypy src`。

## 2026-07-28 · drawdown breaker latches to REDUCING, not HALTED (qs-cyre,#591)

- **变更**: `RiskManager.max_intraday_drawdown_pct` 的 AUTOMATIC circuit breaker 触发后，
  `TradingState` latch 目标从 `HALTED` 改为 `REDUCING`（`src/quant/execution/risk.py`）——
  止损后出场门保持敞开（reduce-only 放行），加仓/开仓一律拒；`HALTED` 保留给
  `RiskManager.halt()` 的手动"停且冻"，语义完全不变（连 reduce-only 都拒）。裁决依据：
  Nautilus `risk/engine.pyx`（v1.221.0）实证 HALTED 拒绝一切 Submit/Modify 含
  reduce-only，REDUCING 放行 reduce-only、拒绝加仓——我们复刻的 `TradingState` 三态本就是
  Nautilus 的 analog，这个 latch 目标的选择此前选错了。旧行为下一次自动触发的回撤断路
  会让整本 book 在人工 `resume()` 之前连自己的仓位都平不掉；新行为下止损后仍可减仓/平仓，
  只是不能再开新仓或加仓。断路器只从 `ACTIVE` 升级，不会把已存在的手动 `HALTED` 降级为
  `REDUCING`。解除路径未变：仍是显式 `resume()` 回 `ACTIVE`，本票不涉及。
  `tests/execution/test_risk_trading_state.py` 逐条改写/新增（每条 docstring 引用
  Nautilus 证据），`replay-decisions` golden 照跑不变（风控在权重下游，必要不充分，
  真正验收看语义测试）。见 `bd show qs-cyre`。

## 2026-07-28 · 分钟档成本 cadence + LatencyModel 接线——v0.7 分钟研究闸的钥匙(qs-uci7, ADR-0011, #590)

- **新增**:`quant.core.cost_model.cost_profile`/`cost_bps` 加 `cadence: str = "daily"` 轴(默认
  值保证既有调用零变化)。`market_data/reference/cost_profiles.csv` 加 `cadence` 列,同一 seam
  里补 `us.stock`/`crypto.spot` 的 `minute` 档(不另起平行结构)。标定**有实测出处,不拍脑袋**:
  真实 EODHD 1m 数据(SPY/AAPL,55 天)实测 Corwin-Schultz 半价差呈经典 U 型——开盘 30 分钟价差是
  午盘的 1.63x(SPY)/2.65x(AAPL)(`research/logs/adhoc_measure_ushape.py`),分钟档对 spread+impact
  两腿取 2.0x(留有余量,低于实测比值);crypto 分钟档 aggressive 档 fee 从 maker 2.0bps 改判 taker
  10.0bps(分钟紧迫性等不及被动单成交),spread 同样 x2.0(自家 BTC/ETH 周末 vs 工作日价差探测未见
  crypto 特有的流动性周期溢价,`research/logs/adhoc_measure_crypto_cycle.py`,故沿用跨市场先验而非
  编一个 crypto 专属数);us.stock central 5.4bps vs 日频 2.8bps(1.93x),crypto central 14.0bps vs
  日频 12.0bps(1.17x,较小是因为 crypto 日频档本就假设 taker/紧迫执行,分钟惩罚主要体现在假设"耐心
  执行"的股票日频基线上)。`cn.stock`/`fx.spot` 分钟档**显式缺失**(cn: fornax jqdata 只有日线,
  没有分钟数据源;fx: Corwin-Schultz 对做市商报价的 FX 日频已经没意义,分钟更没有可用 tick 数据)——
  `cost_profile(market, cadence="minute")` 对未测市场**抛错**而不是静默退化成便宜的 flat fee,这正是
  这条 cadence 轴存在的理由。`quant.backtest.costs.ProfileCost` 加 `cadence=` kwarg 转发。
- **新增**:`NautilusEngine` 接 `LatencyModel`(`_make_latency_model`,旁接在既有 `_make_fill_model`
  边上)。默认 `latency_model_base_nanos=0` → 不挂任何 LatencyModel 对象(Nautilus 自身的零延迟路径,
  不是 `LatencyModel()` 自己的默认值——那是整整 1 秒,会悄悄改掉每一个既有回测),日频行为
  byte-for-byte 不变。IB 网关本身本仓库没有(no ib_insync/ibapi 依赖、无 gateway 启停脚本,票据 notes
  里"已有 IB 往返延迟数据"的断言核实后是不准的)——改用本仓库真实接入的 broker(Alpaca 分纸面 API)
  做同类真实网络往返测量:warm/keep-alive ~75ms,cold(全新 TCP+TLS)~235ms(8 次 curl 探测,
  2026-07-28,没起本地进程所以没有"测完关掉"这一步)。
- **验证**:`uv run quant replay-decisions --book {us_diversified,overnight_etf} --against golden`
  两本 book 逐位匹配(日频判决零变化,硬验收);新测试
  `tests/backtest/test_cost_model_minute.py`(cadence 守卫:分钟档全场景严格高于日频且 ≥1.1x,
  us.stock central 有 ≥1.8x 的实测余量;未测市场抛错)、
  `tests/backtest/test_nautilus_engine_latency.py`(默认零延迟不挂模型 + golden 不变 + 大延迟确实
  推迟成交价)、`tests/experiment/test_minute_cadence_gate_demo.py`(同一合成全换手信号,过真实
  `run_experiment` 闸:日频成本下 PASS,分钟成本下 REJECT——这正是不做分钟档会得到的假通过)。
  `uv run pytest`(1195+ passed,唯一失败是既有已记录的 `.baseline_cache` 状态 flake
  `test_dryrun_book_suite.py::test_suite_has_no_unexplained_problems`,stash 本票 diff 后在 main
  上同样复现,与本票无关)+ ruff check/format + `mypy src`(451 files 全绿)+ `lint-imports`
  (8 kept / 0 broken)。

## 2026-07-28 · moments 原语落地:SessionMoment/PeriodicMoment 两层结构 + 注册 book 迁移(qs-ohjv,#589)

- **新增**:`quant.strategy.contract` 落地 ADR-0011 决定 1——`DecisionMoment` 拆成两层结构,
  `TimerMoment = SessionMoment | PeriodicMoment`(`EventMoment` 明确不在本票范围,`throttle`
  成本模型待 `qs-uci7`)。`SessionMoment(anchor, field, at, tz, inset)` 是原
  `DecisionMoment` 的原样搬迁 + `inset` 升级为该 moment 自己声明的字段(**修复潜伏
  bug**:旧 `moments_from_anchors` 无条件把 `OPEN→EXIT_INSET`/`CLOSE→ENTRY_INSET` 焊死在
  共享构造器里,把 `overnight_etf_book` 一本书的方向假设当成了市场/锚点本身的性质——一本反向的
  「开盘进场」书会静默拿到反的 inset,今天零测试覆盖;`session_moment(market, anchor,
  *, inset=None)` 是新的市场感知构造器,`inset=None` 才落回锚点默认值,显式传入即覆盖)。
  `DecisionMoment` 保留为 `SessionMoment` 的向后兼容别名(不是新定义),`decision_moments`/
  `moments_from_anchors`/`bar_fields_for` 全部保留原签名行为。`PeriodicMoment(every, within)`
  新增(`within: "session"|"24x7"`),让 crypto 一类无 session 市场第一次有路可走——
  `SessionMoment` 对无 session 市场继续报错(诚实,不是 bug)。`moments_from_cadence(cadence,
  market)` 落地 ADR-0011 决定 2(`Cadence` 降为构造器):`daily→SessionMoment(CLOSE)`,
  `minute`/`second→PeriodicMoment(every=Δ, within=...)`(严格覆盖旧 4 档查表,`every=5min` 是
  旧模型表达不了的形状),`tick` 显式拒绝(irregular arrivals 是 `EventMoment` 的形状)。
- **变更**:`BookSpec.moments` 升为一等字段(ADR-0011 决定 3),`mark_fields` 降级为纯派生
  `@property`(`moments=None`→`("close",)`;声明 `moments` 则走
  `bar_fields_for()`,对 `PeriodicMoment` 诚实拒绝——不再接受手写)。`overnight_etf_book`/
  `us_diversified_book`(两个注册 book)改为直接声明 `moments=(session_moment(...), ...)`,
  `overnight_etf_book` 显式写 `inset=EXIT_INSET`(OPEN)/`inset=ENTRY_INSET`(CLOSE),不再依赖
  隐藏映射表。**迁移安全网**(`qs-x8s7`)验证逐位不变:`uv run quant replay-decisions --book
  overnight_etf --against golden`(500 decisions,matches)、`--book us_diversified --against
  golden`(12 decisions,matches)——两本书迁移前后决策序列字节级相同。`BookStrategy.on_start`
  (`quant.strategy.book_strategy`)不再硬编码「恒 1 天」的 timer interval,新增
  `_timer_kwargs`/`_align_to_boundary` 把 `SessionMoment`/`PeriodicMoment` 编译到
  `Clock.set_timer(interval=, start_time=, stop_time=)`(ADR-0011 决定 4)——
  `PeriodicMoment(within="session")` 的 RTH 窗口用 `stop_time` 原生裁剪,不自建遮罩;
  `within="24x7"` 对齐到下一个 `every` 边界,不触碰市场 session 配置,`EventMoment` 形状的
  moment 显式拒绝而非静默忽略。`quant.core.cadence.CadencePlan` 内部实现未改动(设计矛盾说明见
  PR 描述:`quant.core` 不能依赖 `quant.strategy` 类型,`moments_from_cadence` 因此落在
  strategy 层,不是 core 层)。
- **验证**:`uv run pytest tests/strategy tests/papertrack tests/experiment tests/core -q`
  (803 passed / 1 pre-existing 无关失败 `test_dryrun_book_suite.py::
  test_suite_has_no_unexplained_problems`,clean checkout 上同样失败,与本票无关)+ 全量
  `uv run pytest -q`(4185+ passed,同一个 pre-existing 失败 + `lint-imports` 二进制路径问题
  已用 `.venv/bin/lint-imports` 单独确认 8 kept / 0 broken)+ ruff check/format + `mypy src`
  (451 files 全绿)+ inset 守卫测试 mutation 验证(手工还原旧的硬编码映射,确认
  `test_session_moment_inset_is_the_books_own_choice_not_the_anchors` 变红,还原修复后复绿)。

## 2026-07-28 · cadence 不变性 CI 测试矩阵:book x 节奏对 x hermetic 样本(qs-uou4,#588)

- **新增**:`tests/experiment/test_cadence_invariance.py` —— 落地 cadence 不变性契约设计
  (`docs/superpowers/specs/2026-07-28-cadence-invariant-panel-contract.md` §4)的完整测试矩阵,
  T7(收尾票):真实 `BOOK_REGISTRY` 的 `us_diversified`/`overnight_etf` 各跑一遍「日频面板
  replay」vs「1m 聚合到日频面板 replay」,`replay_decisions`/`diff_sequences`(qs-x8s7,复用不
  重写)逐位比对决策序列(`weight_atol=0.0`);外加一本**最小、测试局部**的 crypto.spot book
  (不注册进 `BOOK_REGISTRY`,注册是产品决策不是测试需要)。合成 1m/daily fixture(自造,不联网、
  不读 `.baseline_cache`)按 `panel_view` 自身的 as-of 规则构造 —— 每天两根 fine bar(离指定
  moment 前 3 分钟的"毒丸"诱饵行 + 恰好落在 moment 瞬时的真值行),证明比对不是靠"只有一行所以
  随便选都对"的空转,而是真的在验证 as-of 选行逻辑。`_KNOWN_CADENCE_EXEMPTIONS: dict[tuple[str,
  str], str]` 沿用 `tests/papertrack/test_dryrun_book_suite.py` 的 `_KNOWN_FINDINGS` 格式,通过
  `pytest.param(..., marks=pytest.mark.xfail(strict=True))` 在收集期静态挂载(不是运行期
  imperative `pytest.xfail()`)—— 真正的 strict 语义:一旦某行意外转绿,CI 直接报红,不是悄悄
  passing。**该表目前为空**:两本股票 book 都只在 session 边界(open/close)决策,从不落在盘中,
  §2.3 的除权日模糊性只发生在盘中 moment(如 15 分钟一档的 PeriodicMoment);另用
  `ex_date_free_window`(qs-spuj,#587)显式核实合成 fixture 的窗口不含任何已知 ex-date —— 两条
  独立证据,不是"恰好没撞见"。crypto 行结构上不可能出现在该表(无拆股分红概念),用一条独立断言
  测试直接钉死这条契约("零豁免全绿"是本契约唯一无条件绿的一行)。crypto book 的决策 moment 用
  固定 UTC 23:59 的日频锚点(不走 `moments_of`/`market_config`——`crypto.spot` 无 regular
  session,`moments_from_anchors` 会抛"declares no regular session")。us_diversified 用 290
  天合成窗口(覆盖两个真实的月度 `schedule.fires` 事件,越过 12-1 动量的 240 天预热门槛,避免序列
  全是 `weights=None` 的空转比对——单独一条测试钉住这一点)。附带随手核实:构造一个恶意破坏的 fine
  bars 副本手动跑 `_cadence_diff`,确认比对确实会报错(`PanelFingerprintMismatchError`,
  `diff_sequences` 自身的语义,不是新错误路径)——矩阵测试有牙齿,不是形式正确但测不出真分歧的
  空转。派生 P3 票:qs-cgfv(真实 fornax 1m 数据的 research 级对照,不进 hermetic CI)、qs-rueg
  (跑批中发现的、与本票无关的 `test_dryrun_book_suite.py` `_CACHE_PRESENT` 粗粒度判定问题)。
- **验证**:`uv run pytest tests/data tests/experiment tests/papertrack -q`(1321 passed / 9
  skipped,干净跑批下无失败)+ 全量 `uv run pytest -q`(4185 passed;唯一一个失败项是上述
  `test_dryrun_book_suite.py` 的既有缓存粗粒度问题,由全量跑批期间某个无关用例把
  `.baseline_cache` 写成部分归档触发,与本票新增文件无关联——已单独记录为 qs-rueg,零 `src/`
  改动)+ ruff check/format + `mypy src`(451 files 全绿,需 `--extra web`)+ `lint-imports`
  (8 kept / 0 broken)全绿。

## 2026-07-28 · 复权缝落地:panel_view 聚合后处理 + ex-date 窗口豁免 + 面板级基准一致性闸(qs-spuj,#587)

- **新增(§2.2 scale 查表)**:`quant.data.raw.raw_adjustment_scale(exchange, code, ...)`——
  按 (code, 交易日) 查表返回 `adjusted_close/close` 这一个乘子,复用 `raw_bars` 内部已经在
  算的同一行公式(抽成 `_vendor_adjustment_scale`/`_eod_path` 共享 helper,不新写第二套推
  导);`quant.data.panel.eodhd_adjustment_scale(symbols, ...)` 把它桥接成
  `panel_view(..., adjustment_scale=...)` 需要的 `Symbol -> Series` 形状。qs-v1nr(#584)已经
  把 `adjustment_scale` 参数位、以及"复用 `_rescale_prices` 应用同一乘子"这一步接好——本票
  只补上那个参数的**查表来源**(qs-v1nr 测试注释原话:"deriving a real vendor scale from
  raw.py is qs-spuj's job")。端到端测试(`tests/data/test_panel_view_adjustment_scale.py`):
  合成一个真实跨越 2:1 拆股的 fixture,`panel_view(as-traded bars, adjustment_scale=查表结果)`
  与 `panel_view(vendor 已复权 daily bars)` 逐位相同(`check_exact=True`)。
- **新增(§2.3 ex-date 窗口豁免)**:`quant.data.raw.raw_ex_dates`(splits+dividends 并集)、
  `ex_date_free_window(codes, start, end, ...)` → `dict[str, ExDateWindowCheck]`——在**窗口选
  择时**显式判定某个 (code, 窗口) 是否含已知 ex-date,不是运行时静默跳过;供 qs-uou4 的 CI
  矩阵直接复用（`ExDateWindowCheck.eligible` + 具名的 `ex_dates`，便于写
  `_KNOWN_CADENCE_EXEMPTIONS[...] = "理由字符串"` + `xfail(strict=True)`）。正反测试见
  `tests/data/test_ex_date_window.py`（含窗口边界闭合的回归钉）。
- **新增(§2.4 基准一致性闸,不可豁免)**:`quant.data.quality._check_panel_field_basis_
  consistency` 把 qs-3qyx 交付的单标的 `ohlc_basis_consistency`(`audit_bars`)按列复用、推
  广到面板形状(`Mapping[str, DataFrame]`),接入 `audit_panels` 的检查电池,`panel_field_
  basis_consistency` 为 FAIL 级、无条件跑(不受 broad-universe 分支影响)。坏 fixture(开盘
  raw 基准 vs 收盘复权基准不一致,SPY/QQQ/IWM/DIA 幽灵股息同款)必 FAIL + `raise_if_failed()`
  必抛;好 fixture 必 OK。cadence 不变性比较前置调用 `audit_panels(...).raise_if_failed()`
  即可拿到这道闸——端到端测试里也这样示范用法。
- **验证**:`uv run pytest tests/data -q`(825 passed / 9 skipped，跳过项均为既有
  `--extra options`/composite-adapter 原因，与本票无关）+ ruff + ruff format +
  `mypy src`(补装 `--extra web` 后 451 files 全绿，之前缺该 extra 时 `src/quant/web/**`
  报 24 个既有 `untyped-decorator` 底噪，与本票文件无关）+ `lint-imports`（8 kept /
  0 broken）全绿。

## 2026-07-28 · panel_view as-of 语义断言测试 — 已完成 bar,批量/增量同一判定(qs-6vwx,#586)

- **新增**:`tests/data/test_panel_view_asof_canary.py` —— 把 cadence 不变性设计
  (`docs/superpowers/specs/2026-07-28-cadence-invariant-panel-contract.md` §3)"已完成 bar,不用
  部分 bar" 的规则钉成参数化金丝雀测试(风格同 qs-6gv8):moment 恰落在 bar 收盘时刻(右闭边界
  可见)、moment 落在尚未收盘的 bucket 内(只能看到上一根已闭合的 bar)、moment 早于第一根 bar
  收盘(NaN,不是部分行)、moment 落在一根永远不会收盘的 bucket 内(即使远远过了它的起点,依旧
  只看到最后一根真正收盘的 bar)—— 每种情形都对三种 bars 来源(直接写死的粗节奏 bar、
  `time_bars` R 实现聚合、`nautilus_time_bars` N 实现聚合,qs-l8e2)各跑一遍,并用同一段断言
  代码同时套批量(全量历史一次调用)与增量(bars 截断到"moment 之前已收盘"的前缀)两条路径 ——
  不分叉判定逻辑。另加一条测试直接逐位比较三种 bars 来源的 `panel_view` 输出完全一致(§4 的
  cadence 不变性主张),以及一条测试用 `drop_partial=False` 强制吐出未收盘 bucket、验证
  `panel_view` 对"这行是否真收盘"没有第二套隐藏检查(只信任 `bars` 自身的 `ts`)。用
  `side="right"`→`side="left"` 的变异测试验证过这套断言确实会在右闭边界被破坏时报红,不是形式
  正确但测不出真 bug 的空转测试。核查 `panel.py` 现有的 `_asof_series`(`searchsorted(...,
  side="right") - 1`)本身语义正确,**没有发现 #584 的实现 bug**,本票零 `src/` 改动。

## 2026-07-28 · 聚合子步骤双实现 + parity 测试:time_bars 推广 + Nautilus BarType INTERNAL 候选(qs-l8e2,#585)

- **变更**:`quant.data.tick.aggregate.time_bars` 的 `freq` 参数推广为
  `BarFreq = str | pd.Timedelta | datetime.timedelta`——不再局限于字面量字符串
  (`"1min"`/`"1s"`),任意 `pd.Timedelta`/`datetime.timedelta` 都可以直接传入,不需要先
  转成 pandas offset-alias 字符串(`pd.Timedelta(freq)`/`.dt.floor(delta)` 本来就原生支持
  这三种形状,这是类型放宽而非行为变更——所有既有 `str` 调用方不受影响)。这是未来
  `PeriodicMoment(every: timedelta)`(ADR-0011/qs-r03j,尚未落地代码)将直接传入的形状。
- **新增**:`quant.data.tick.nautilus_bars.nautilus_time_bars`——细→粗聚合子步骤的候选
  实现 N(cadence 不变性设计 §1.2,`docs/superpowers/specs/2026-07-28-cadence-invariant-
  panel-contract.md`):一个薄驱动层,直接复用 NautilusTrader 自己的
  `TimeBarAggregator`(`BarType` 聚合来源 `INTERNAL`,已核实
  `nautilus-trader==1.221.0` 的 `is_internally_aggregated()==True`)——"照单采用,不重
  实现"(qs-jcra notes)。用 `TestClock` + `advance_time()`/`handle()` 手动驱动(没有
  batch DataFrame 入口,这是 hermetic 驱动 Nautilus 自带聚合器最小的路径)。全部
  `nautilus_trader` import 在模块顶层(qs-jao4/#575 之后 `nautilus_trader` 已是硬依赖,
  `[nautilus]` extra 只剩空壳,函数体内惰性 import 正是 jao4 系统性消灭的形态——评审
  发现后修正,不能在新代码回潮)。**顺带记录(只记不改,不扩本票 diff)**:
  `src/quant/backtest/nautilus_engine.py` 里还残留 7 处函数体内 `nautilus_trader`
  import(:92,137-144,404),是 jao4 清单遗漏,留给后续票清理。
- **验证(canary parity)**:扩展 `tests/data/test_bar_timestamp_convention.py`(新增
  `tick_aggregator` case,不重复 `test_tick_aggregate.py` 已有的完整 pin)与
  `tests/backtest/test_bar_timestamp_convention.py`(新增 R vs N 五维度逐项比对 +
  任意 freq parity)。**结果:五个维度(bar 时间戳/区间开闭/未完成桶/无成交区间/OHLC
  计算)全部一致,零需要归一的差异**——`TimeBarAggregator` 的默认参数
  (`interval_type="left-open"`, `timestamp_on_close=True`)恰好就是 qs-6gv8/qs-uupk
  钉死的收盘时刻 `(start,end]` 约定,`build_with_no_updates=False` 复现"无成交区间不产生
  合成 bar"的纪律;未完成桶的处理通过"只推进 clock 到已见 tick 的时刻"自然对齐 R 的
  `drop_partial` 语义,不需要额外分支。`uv run pytest tests/data tests/backtest -q`
  (991 passed / 9 skipped,均为既有 `--extra options` 跳过项)+ ruff + mypy src + 
  lint-imports 全绿。

## 2026-07-28 · panel_view — cadence-generic field-panel primitive (qs-v1nr,#584)

- **新增**:`quant.data.panel.panel_view(bars, moments, fields, *, adjustment_scale=None)` ——
  the cadence-generic `field -> (moment x code) DataFrame` builder the cadence-invariance design
  (`docs/superpowers/specs/2026-07-28-cadence-invariant-panel-contract.md` §1.1) calls for: one
  pure, deterministic function both a batch `VectorEngine` window and an incremental
  `BookStrategy`/papertrack replay can call, with an "already-completed bar" as-of rule (§3) and
  an `adjustment_scale` parameter shaped for §2.2's later scale-lookup wiring (qs-spuj) without
  deriving the factor itself here. `ohlcv_panels`/`us_ohlcv_panels` are unchanged — a regression
  test pins `panel_view` on daily bars + a single CLOSE moment reproducing their own
  open/high/low/close/volume output bit-for-bit, and a second test pins batch-vs-incremental
  agreement at every cutoff, so the two entry points cannot silently drift apart.

## 2026-07-28 · changelog 改成 towncrier 式碎片目录(qs-t2s2,#583)

- **变更**:`docs/changelog.md` 不再是编辑现场——任何改 `src/quant/**/*.py` 的 PR 现在
  在 `changelog.d/<ticket-or-#PR>.md` 新增一个碎片文件(模板 `changelog.d/_template.md`),
  `quant.docsgov.changelog` 硬闸判据从"改了 docs/changelog.md"改成"新增了非模板碎片
  (`is_changelog_fragment`)+ 碎片新增行带 bullet + PR link"(`check_changelog`/
  `added_fragment_lines`,强度不降)。根因:单文件顶部插入是并行开发的结构性串行点
  ——2026-07-27 通宵清票实测 11 个并行 PR、7 次 rebase 往返,CI 成本 O(N²)。
- **新增**:`scripts/changelog_compile.py`(+ `scripts/changelog_compile.sh` 手动入口)
  —— 纯 stdlib 聚合脚本,把 `changelog.d/*.md` 按条目日期倒序拼进 `docs/changelog.md`
  的既有条目之前,聚合完删除已聚合的碎片。评估过直接用 towncrier:`docsgov` 包被
  `tests/docsgov/test_docsgov_module.py` 强制 stdlib-only + 零 `uv sync`,towncrier
  作为第三方包无论 import 还是 subprocess 调用都要求先装进某个 env,直接违反这条
  "零依赖硬闸"的架构不变量(同类问题另一实例:griffe/prefect 撞版本的污染票),故未采用。
- **修复**:`docs/changelog.md` 维护约定段落 / `CLAUDE.md` Doc-knowledge rounds 一并
  更新,指向新的碎片流程。

## 2026-07-28 · 修 `quant.data.tick.aggregate` bar 时间戳基准(qs-uupk,#580)

- `time_bars`/`tick_bars`/`volume_bars` 的 `ts` 从 bucket **起点**(left-labelled)改为**收盘
  时刻**——`time_bars` 用桶终点(`floor(ts)+freq`),`tick_bars`/`volume_bars` 用触发闭桶的**最后
  一笔** tick 时刻,对齐 CONTEXT.md「bar 时刻」`(start,end]` 约定与 qs-6gv8 钉死的仓库级规则。这
  是 qs-jcra cadence 设计核查(`docs/superpowers/specs/2026-07-28-cadence-invariant-panel-contract.md`
  §1.2)坐实的一个具体不一致——旧实现会让聚合出的粗节奏 bar 与 moment/panel 网格错位一根 bar。
  `tests/data/test_tick_aggregate.py` 断言随之改为收盘时刻语义(不是迁就实现改约定),并新增三条
  显式守卫(`ts == 收盘,永不 == 开盘`)。消费者排查(`grep -rn time_bars|tick_bars|volume_bars
  src/ tests/`):仅 `tests/papertrack/test_cadence_book.py`(时间戳未做字面断言,session mask 校
  验仍绿)与 `src/quant/core/cadence.py`(docstring 引用,无行为依赖)——均不依赖旧的桶起点语义,
  无需改动。Golden/注册 book 面板不经过这条聚合路径(日频面板走 `ohlcv_panels`,不走 tick 聚合),
  不受影响。阻塞 `qs-6vwx`/`qs-spuj`/`qs-v1nr`/`qs-l8e2` 等 cadence 派生实现票。

## 2026-07-28 · `OrderStatus` 补 `EXPIRED`——三处 adapter + paper_options 对称修复(qs-2c17,#581)

- 落地 qs-df69 裁决:`OrderStatus` 加 `EXPIRED` 成员,`alpaca.py`/`ccxt_broker.py`/`paper.py`
  三处把「过期」窄化成 `CANCELED` 的 adapter 改为 `EXPIRED`;`order_state.py` TERMINAL
  +1(`SUBMITTED`/`OPEN`/`PARTIAL` → `EXPIRED`);`broker_exec_client.to_nautilus_order_status`
  映射表 +1 行(完全性测试强制);`trade_db.py` `_TERMINAL_STATUS`/`_STATE_RANK` +1(TEXT 列无
  迁移)。**消费者核查新增发现**:`paper_options.py` 的限价单超时(:405)与到期合约强制清仓
  未成交挂单(:584,`settle_expiries`)两处也把「过期」记成 `CANCELED`——df69 的踩点只查了
  `paper.py`,漏了 `paper_options.py` 这一个内存撮合的同构分支,而这恰是本票动机点名的
  Deribit 期权(qs-y1na)最高风险路径,一并修正(两处既有测试的名字本就叫
  `..._is_expired_...`,断言却是 `CANCELED`——名实不符,现已对齐)。验收=语义消费者清单核查
  （详见 PR），不是单挂 replay 比对(replay 发生在记账上游,对本票 trivially 零 diff)。

## 2026-07-28 · .baseline_cache open/close 复权基准修复 + audit 断言 + CI 持久缓存修复(qs-3qyx,#582)

- **修复**:`.baseline_cache` 里 SPY/QQQ/IWM/DIA 的 `open` 停在 vendor 原始价、`close` 已按
  `adjusted_close` 重标,基准不一致产生幻影隔夜收益(4y 窗口均值 +1.2%~+3.3%/天,SPY 2004-01-02
  `open=111.74` vs `close=73.6416` 是具体实例)。根因:vendor 侧 bug 已在 commit `8423f164` 修
  好(`EODHDEODSource(adjusted=True)` 现在把 `open/high/low` 按 `adjusted_close/close` 同基准重
  标),但 `ensure_remote_baseline`/`load_bars` 只增量补 head/tail,该修复前写入的历史行从未被
  重写。用已修好的 source 重建了这四个代码的缓存(脚本见 `research/logs/qs3qyx_rebuild_baseline.py`),
  4y 窗口均值降到 +0.02%~+0.06%/天。
- **新增**:`audit_bars`(`src/quant/data/quality.py`)新增 `ohlc_basis_consistency` 断言——median
  close→open return 超过 50bps/天(~10x 真实溢价、~1/5 最小观测 bug 量级)即 FAIL,同面板字段间
  复权基准不一致下次在数据入口就被抓,不必等到 dry-run 的 residual 判据里显形
  (`docs/superpowers/specs/2026-07-28-cadence-invariant-panel-contract.md` §复权缝)。
- **修复**:`tests/papertrack/test_dryrun_book_suite.py` 的 `_KNOWN_FINDINGS["overnight_etf"]`
  (qs-n5ud 的幽灵股息条目)删除;数据修复后 `research/golden/decisions/overnight_etf.jsonl`
  显式重生成(150/500 决策变化——修复前幽灵偏置让 4 个名字每天动量都"虚假为正",book 恒定满仓
  四标的,修复后动量真实分选出子集,是预期的行为变化)。`us_diversified.jsonl` 只有
  `panel_fingerprint` 变了(DIA `adjusted_close` 因两次抓取间隔的正常股息重算漂移约 $0.15,
  决策序列逐位相同,不是回归)。
- **发现(未解,已开票 qs-5lya)**:数据修好后 `overnight_etf` 仍触发 residual-vs-cost 判据
  (32% vs `RESIDUAL_VS_COST=0.25`),但四条合成滑点探针 + `us_diversified` 全部通过——
  `overnight_etf` 是这个判据第一次跑在一个 `Schedule.daily()` 的注册 book 上(其余全是
  `Schedule.monthly()`),疑似 cadence 依赖而非新数据 bug。`_KNOWN_FINDINGS["overnight_etf"]`
  换成这条新发现的诚实记录;`RESIDUAL_VS_COST`/`RESIDUAL_ABS_FLOOR` 数值未动。
- **修复(CI 基础设施)**:`.baseline_cache` 曾被误提交为指向本机 Mac 绝对路径的符号链接
  blob(qs-lve.13,#554——`.gitignore` 的 `.baseline_cache/`只匹配目录,漏过了符号链接文件),
  导致所有 4 个 fornax self-hosted CI runner 的 `.baseline_cache` 都是指向不存在路径的死链接。
  已 `git rm --cached` 并把 `.gitignore` 改成同时匹配文件/目录;`ci.yml` 新增一步在
  `actions/checkout`(默认 `clean: true` 会 `git clean -ffdx`,连 gitignore 的路径也一并清掉)
  之后,把 `.baseline_cache` 重新链到 runner 磁盘上、checkout 目录之外的持久缓存
  (`~/workspace/zc/baseline_cache_shared`——borrowed-fornax 铁律只准碰 `~/workspace/zc`,
  不留 home 顶层污染),每次 job 都会重建,不再依赖它在树里存活。fornax 侧已手动用本 PR 验证
  过的 25 个 `us_diversified`/`overnight_etf` 代码重建了该持久缓存(与本 PR 的新 golden 同源,
  逐字节一致)。
- **修复(CI 第二轮红,三个独立根因)**:
  1. `tests/integration/test_strategy_golden_e2e.py::test_audit_layer_golden`——`audit_bars`
     新增 `ohlc_basis_consistency` 检查项后遗漏重铸,已显式重铸(fixture 一致返回
     `("ohlc_basis_consistency", "ok")`,新检查项加入是预期行为变更,不是回归)。
  2. `test_replay_matches_committed_golden[overnight_etf]` fingerprint 不匹配——**根因不是
     缓存陈旧也不是 CI 拉网**(EODHD_API_KEY 在 CI 里未设置,逐字节 sha256 核对过本地与 fornax
     的 SPY/QQQ/IWM/DIA `bars.csv` 完全一致),是 **`pandas.read_csv` 默认 C 解析器的浮点精度
     不跨平台确定**:同一段 CSV 文本,x86_64 Linux(fornax)与 ARM64 macOS 对约 15% 的
     `open`/`high`/`low`(`close` 恰好未中招)解析出不同的最后一位 float64 比特(用 Python
     内建 `float()`/`numpy.float64()` 解析同一字符串两端结果一致,证明不是平台级浮点运算差异,
     是 pandas C 解析器自身的问题)。`CsvBarStore._read_raw` 加 `float_precision="round_trip"`
     (委托给 Python 自带、跨平台确定的 `float()`),两端 fingerprint 现已在 fornax 上直接验证
     逐位相同。`overnight_etf`/`us_diversified` golden 相应重铸(决策序列逐位不变,只有
     `us_diversified` 的 fingerprint 因只读 `close` 字段而未受影响;`overnight_etf` fingerprint
     变了但 500 条决策全部逐位相同——纯粹是过去用的是"某台机器恰好解析对的"浮点值,现在两端都
     用可复现的正确值)。
  3. 四条合成滑点探针在 runner 上超阈、本地全绿——`research/dryrun_book_suite.py` 的宇宙曾是
     "`.baseline_cache` 里按字母序排前 20 个名字"(环境依赖):本地(90+ 名缓存)选出全
     A 开头 20 个名字,fornax(仅 25 个 registry 代码)按字母序选出完全不同的 20 个,同一套
     判据从全绿变全红(29%-37% vs 25%)。宇宙显式钉死为 `SLEEVE_UNIVERSE`(本地跑绿的那 20
     个代码),fornax 共享缓存补齐这 20 个。`RESIDUAL_VS_COST`/`RESIDUAL_ABS_FLOOR` 全程一个
     数字未动;「残差判据对宇宙选取敏感」追加进 qs-5lya 的 notes,作为 cadence 依赖之外的第二
     个判据鲁棒性数据点。

## 2026-07-28 · 平行抽象裁决:Order 状态映射留、LiveEngine 收窄(qs-df69,零 src 改动)

- ADR-0010 两处"待审,疑似退"给出终裁:`core.types.Order`+`to_nautilus_order_status` 映射表
  = **留**(单向窄化翻译 + 完全性测试兜底,推翻 ADR-0010 原「两套模型」的错误依据);
  `LiveEngine` = **收窄为 `BaseBroker` venue 专用执行壳**,长期与 qs-wnok 的通用 `BookStrategy`
  按 venue 能力分岔并存,不收敛成一条——详见
  `docs/superpowers/specs/2026-07-28-parallel-abstraction-audit.md`。
  `EXPIRED` 信息损失(`alpaca.py:25`/`ccxt_broker.py:14`/`paper.py:201` 把「过期」和「我们主动
  撤单」塌成同一状态)裁为**补**,开执行票 qs-2c17(独立行为变更,验收=语义消费者核查,不是
  单挂 replay 比对)。`PENDING_CANCEL`/`PENDING_REPLACE` 因零生产者暂不扩态。

## 2026-07-28 · cadence 不变性契约设计:panel_view + 复权缝 + as-of 语义(qs-jcra,设计票)

- `docs/superpowers/specs/2026-07-28-cadence-invariant-panel-contract.md`:一个 `panel_view` 纯
  函数同时服务 `VectorEngine`(批量)与 papertrack(增量);细→粗聚合子步骤才是真正需要「双实现
  + parity 守卫」的地方(`quant.data.tick.aggregate.time_bars` vs Nautilus BarType INTERNAL)——
  核查中发现前者当前 bar 时间戳是 bucket 起点(left-labelled),与 qs-6gv8 刚钉死的收盘时刻
  `(start,end]` 约定矛盾,派生实现票修复(不在本票改)。复权缝结论:因子只在 `data/raw.py`
  (vendor 折算)+ `data/panel.py`(`_rescale_prices`/`repair_adjustment_artifacts`,qs-yhs1 残留
  修复)两层持有,IB/tick 侧永远原始价,细节奏路径借用同一 `(code,date)` 因子并复用同一函数;
  股票日内跨除权日显式豁免(不假装无缝),同面板字段间基准一致性(qs-3qyx)不可豁免。as-of 裁决:
  已完成 bar,不用部分 bar,VectorEngine/Nautilus 两侧同一种。性能边界直引 ADR-0011 实测
  (9.6x→56.9x)。派生 6 张实现票(`qs-uupk`/`qs-v1nr`/`qs-l8e2`/`qs-spuj`/`qs-6vwx`/`qs-uou4`,
  依赖顺序见 spec §7)。零 `src/` 改动。

## 2026-07-28 · 通用 BookStrategy:消除最后一处双实现(qs-wnok,#579)

- 新增 `quant.strategy.book_strategy.BookStrategy`——吃 `TradableToken`,按 `token.moments` 设
  timer,每个时点直接调 `spec.target_weights(panel, asof, field)` 定量下单(`target_shares`,与
  `LiveEngine`/`BookNautilusEngine` 共享的 sizing 原语)。删除 `OvernightEtfStrategy` 手写实现
  (`select_longs`/`target_qty`/死代码 `next_fire_utc`)及 `UNIVERSE`/`window=40`/`gross=0.95`
  三处常量重复;`scripts/ib_overnight_node.py` 改用通用类。`quant replay-decisions --against
  golden` 对两个注册 book 逐条相同,证明行为未变。

## 2026-07-28 · `[ib]` extra 提为硬依赖,消除 ib_source/ib_node 剩余惰性 import(qs-k3ob,#578)

- 用户拍板:`nautilus_trader[ib,docker]` 从 qs-jao4(#575)留下的可选 `[ib]` extra 提为核心硬
  依赖;该 extra 改为空壳(与 `[nautilus]` 同款处理)。`ib_source._request_panels` 与
  `ib_node.py` 全部 8 处函数体懒 import(`ibapi` + `nautilus_trader.adapters.interactive_
  brokers.*`)提升到模块顶层,`ib_node.py` 的 `TYPE_CHECKING` 类型块随之移除。
  `tests/execution/test_ib_node.py` 原 `[ib]`-gated 的 `skipif` 门去掉,9 条测试在默认环境
  常跑。纯 import 形态迁移,不碰任何决策路径,故未跑决策序列 replay 比对。

## 2026-07-28 · nautilus_trader 提为硬依赖,消除三处惰性工厂(qs-jao4,#575)

- ADR-0010:`[nautilus]` extra 提为核心硬依赖(版本下限仍 `>=1.220`);
  `broker_exec_client._client_class()` / `overnight_etf.build_strategy_class()` 两处惰性类
  工厂改回模块级类定义,`ib_node.py` 8 处 `-> Any` 换成真实 Nautilus/IB 类型
  (`TYPE_CHECKING` 解析,函数体运行时 import 因 `ibapi`([ib] extra)仍可选而保持惰性),
  `ib_source.py` 的 `Sequence[Any]` 换成结构化 `Protocol`(`_RawBar`/`_TaggedBar`)。
  `src/quant/execution/` + `data/sources/ib_source.py` 的 `Any` 出现次数 61 → 31。
  `quant replay-decisions --against golden` 对 `BOOK_REGISTRY` 全体 book 逐条相同,证明行为
  未变;顺手修正 ADR-0010 一处取证错误(`_client_class()` 的真实文件位置)。

## 2026-07-28 · 决策序列 replay + 比对器:重构前后行为一致性证据(qs-x8s7,#572)

- `quant.experiment.replay_decisions`(纯函数 replay + `diff_sequences` 比对器,默认精确相等)
  + `quant.papertrack.golden_decisions` + `research/golden/decisions/*.jsonl` + `quant replay-decisions`
  CLI——qs-jao4/qs-wnok/qs-df69 三张执行层重构票的验收判据。

## 2026-07-28 · IBKR 常驻节点只读跑通:契约在真链路上端到端成立 (qs-lve.19, #570)

**修复(三个,都是「真把节点对着 live gateway 起起来」才发现的)**
- **就绪探测把 Nautilus 日志占了**:探测用 `fetch_ib_panels`,它**构造 Nautilus client 就初始化
  Rust 日志**,而那一个进程只能做一次 —— 于是 `TradingNode` 根本起不来
  (`attempted to set a logger after the logging system was already initialized`)。
  改用**原生 ibapi** 探测:只回答唯一要紧的问题(IB 回不回应),既不碰 Nautilus 也不碰它的日志。
- **类体不闭包外层局部变量**:`class _Cfg: bar_types = tuple(bar_types)` 抛 `NameError` ——
  类体读不到外层函数的同名变量。
- **book 不该塞进 Nautilus 的 config**:`Strategy.__init__` 强制 `config` 必须是 `StrategyConfig`,
  那个位置是 **Nautilus 的契约**,不是通用口袋。book 改为普通属性注入。

**只读实测,端到端**
```
book certified: overnight_etf · moments open@09:31:00, close@15:55:00
OvernightEtfStrategy: READY · Registered
open  moment 09:31 America/New_York → 2026-07-28T13:31:00+00:00
close moment 15:55 America/New_York → 2026-07-28T19:55:00+00:00
Subscribed SPY.ARCA / QQQ.NASDAQ 日线 bars **且** quotes
DataClient + ExecClient: Connected
AccountState(DUR308300, MARGIN, 250,000.00 USD)   ← IB 自报
```
**时点从 book 声明推导 → 换算 UTC → 装成真实 timer**,契约层在真链路上成立。
bar 与 quote 都订:**bar 说发生了什么,quote 说现在能成交在哪** —— 那个差就是回测成交与实盘成交的距离。

**另记**:error 10141 的免责声明**不是 API Settings 里的勾选项**(翻完整页没有),
它是**首次 API 连接时弹出的模态框**,现已不再拦截。先前的指引是错的。

## 2026-07-28 · ADR-0011:DecisionMoment 统一时间原语,Cadence 降为构造器(设计,qs-r03j)

**设计(不含 `src/` 改动)**
- `SessionAnchor`/`DecisionMoment`(`strategy/contract.py`)与 `Cadence`/`CadencePlan`
  (`core/cadence.py`)是两套彼此零引用的时间模型;`BookSpec` 至今没有 `moments` 字段,声明式
  路径存在但消费者是零。ADR-0011 判定合并成立(两张差异对照表,见 spec),`DecisionMoment`
  两层结构:`TimerMoment`(`SessionMoment`/`PeriodicMoment`,编译到 Nautilus `Clock.set_timer`)
  + `EventMoment`(反应型,编译到订阅+节流回调,不假装是定时器)。
- 实测 tick 尺度下 VectorEngine vs NautilusEngine 的比值随数据量单调恶化(9.6x→56.9x,
  2.5k→500k 行/标的),确认 tick 原生支持只到执行层,永不到研究闸。详见
  `docs/adr/0011-*.md` + `docs/superpowers/specs/2026-07-28-moment-primitive-unification.md`。
- `CONTEXT.md` 补齐 moment / cadence / decision sequence / tradable token 术语。
## 2026-07-28 · dry-run 套件改走 BOOK_REGISTRY + certify_book,接进 CI (qs-n5ud, #573)

- `research/dryrun_book_suite.py` 不再就地构造 `BookSpec` 绕过认证:改为遍历
  `BOOK_REGISTRY` 经 `certify_book` 拿 token 再跑(合成 sleeve 探针保留,报告里标注非认证路径);
  新增 `tests/papertrack/test_dryrun_book_suite.py` 接入 CI。接上真实 book 后发现
  `overnight_etf` 在本地 `.baseline_cache` 上因 open/close 复权基准不一致而爆表——诊断见 PR,
  未在此修(不是执行层 bug),已用 `xfail` 诚实标注而非放宽阈值。

## 2026-07-28 · bar 时间戳约定钉死:CONTEXT.md 术语 + 断言测试 (qs-6gv8) (#574)

**新增**
- `CONTEXT.md` 新增术语「bar 时刻(bar timestamp convention)」:bar 的时间戳 = **收盘**
  时刻,区间左开右闭 `(start, end]`,对齐 NautilusTrader 的 `ts_init` 语义;
  `src/quant/data/base.py`(`DataSource.fetch_bars` 契约)同步落一处代码级 docstring。
- `tests/backtest/test_bar_timestamp_convention.py`:钉死 NautilusTrader 的
  `BarDataWrangler` 对我们给的索引**不做任何验证/位移**(ts_event=ts_init=原样);
  钉死 `book_engine.py` 键在 `bar.ts_event` 上的目标查找与面板索引一致时才生效,
  并用一条 canary 测试证实——面板索引与 bar 时间戳一旦错位,`BookNautilusEngine`
  会**静默**把整本 book 归零重仓为"从未成交",不报错不告警。
- `tests/data/test_bar_timestamp_convention.py`:参数化遍历 `data/sources/*.py` 全部
  12 个 adapter(+ `spliced_cn_src` 显式 skip + 理由),逐个钉死"该 vendor 归一到什么、
  已知/未知程度如何"。**发现**:多数 adapter 是未经验证的原样透传(vendor 真实开/收盘
  语义 UNDOCUMENTED);`yahoo_chart_src.py` 是唯一显式声明语义的 adapter,且它自己的
  注释承认 daily/intraday 都是**开盘**时刻,与本票钉的收盘约定**矛盾**——`.dt.normalize()`
  只是把它 floor 到日期做去重键,不是转收盘;ccxt 更严重,同一适配器下不同交易所
  connect 到底是开盘还是收盘时刻**没有统一约定**(ccxt 自己的 issue 追踪器已确认)。
  以上均**未修正**(会静默改变历史回测结果),留给人判断,详见 PR #574 描述。

## 2026-07-28 · ADR-0010 更正:BaseBroker 是一等扩展点,不是债 (#568)

**更正**
- 初判把 `BaseBroker` + 桥列为「疑似退」,理由是它和状态映射表看起来是同一症状。**判断错了。**
  **「重复」和「翻译」不是一回事**:映射表是同一概念**两套模型**(该退);桥是**两个层之间的
  翻译**,而两个层各自都必须存在(该留)。
- **Nautilus 永远不会覆盖所有场所**,而我们要的恰好包括它没覆盖的——**Deribit 无原生适配器,
  crypto 期权 sell-vol pod(qs-y1na)必须走它**。结构定为「原生适配器有就用,没有就
  BaseBroker + 桥」,**对策略完全一样**。`BaseBroker` 因此是扩展点,和四个 ABC 同性质。
- 平行抽象待审项收窄为两条:`core.types.Order` + 映射表;`LiveEngine`(与 Nautilus 执行引擎重叠,
  **但承载 `rejected` 可见性与可支付性裁剪**——两个真钱 bug 的修复,所以问题是「这些闸在
  Nautilus 里有没有位置」,不是「删不删」)。

**另一处更正**:我先前说「没有分钟数据」是错的。fornax 上有 **1m 543 标的 / 5m 545 / 1h 545**,
`IBSource` 也已支持这些档位。**缺的是接线不是采购**——`SessionAnchor` 只有 OPEN/CLOSE,
成本模型无分钟档。**顺序:成本先行**,否则先接时点会产出看起来能过闸的假结果。

## 2026-07-28 · ADR-0010:Nautilus 提为硬依赖,并逐个退役平行抽象 (#566)

**决定**
- ADR-0008 选了 Nautilus 却把它留在 `[nautilus]` extra。接入 IBKR 的过程给了这条决定一次实测,
  **「可选」的代价有三处实证,都是规避而非设计**:`_client_class()` 惰性类工厂、
  `build_strategy_class()` 同样的花招、`ib_node.py` 通篇 `-> Any` ——
  **mypy 因此在执行层基本失明,而那恰是最该被检查的一层**。
  买到的那点轻量核心安装**没有消费者**(CI 本就装该 extra,使用者只有 fornax 和一台 mac)。
- 平行抽象的判据定为「**删掉它,Nautilus 能否原生做到,代价是什么**」,不是「看起来重复」。

**留下的,附依据**
- `VectorEngine`:实测 **5.6ms(20 标的 × 5 折 purged-CV)vs NautilusEngine 417ms(1 标的)= 74x**。
  研究闸必须便宜到能诚实跑几千次,否则 `n_trials` 开始撒谎——**那比慢严重得多**。双闸的独立性
  是特性不是冗余。
- `BookSpec`(一份定义多种执行的载体)· `Symbol`(Nautilus 不建模 cn.stock 一类)。

**待审的,附症状**
`core.types.Order` + `to_nautilus_order_status` 映射表(映射表的存在本身就是两套模型的证据)·
`BaseBroker` + 桥(**但 Deribit 无原生适配器**,退役前必须先答 crypto 期权怎么走)·
`LiveEngine`(与 Nautilus 执行引擎重叠,**但它承载了 `rejected` 可见性与可支付性裁剪**——
2026-07-27 那两个真钱 bug 的修复)。

**明确不做**:不引第三个引擎;不把研究闸并进 Nautilus(74x 不是「慢一点」,是没人会再跑全量)。

**每一步的验收都是决策序列逐条比对** —— 退役平行抽象会改动通往真钱的路径,
「测试都绿」是间接证据,不够。

## 2026-07-28 · 策略生命周期契约:一份定义多种执行 + 频率从形状变回参数 (qs-lve.19, #566)

**新增**
- `quant.strategy.contract`:**时点是声明,bar 字段是渲染**。`mark_fields=("open","close")` 原本
  是关于 **bar** 的陈述,实盘要反推墙钟时刻——日线能用,分钟/tick 就塌(**tick 没有「open 字段」**)。
  翻转后 book 声明 `SessionAnchor`,每个引擎自己渲染:日线→bar 字段、分钟→覆盖该分钟的 bar、
  **tick/实盘→时点本身,价格取当时报价**。一份声明三种实现,**频率从形状变回参数**。
- `BOOK_REGISTRY` + 枚举契约、import-linter 禁 research→execution、`TradableToken` 凭证、
  `quant.strategy.research_adapter`(研究信号默认可上实盘 + `assert_causal` 抓前视)。
- 设计与重构路线:`docs/superpowers/specs/2026-07-28-strategy-lifecycle-contract-design.md`。

**为什么会走成这样**(写进 spec,否则重构只治表面):研究漏斗先成熟,围绕
`SignalFn=(bundle)->DataFrame`(全历史、向量化);执行侧后长出来,是
`(panel, asof, field)->dict`(单时点、结构因果)。**两个形状各自都对,但没人负责让它们相等** ——
于是上实盘 = 重写,而重写就是分叉入口。

**行业对照**:一线做法是**同一个交易二进制换 venue**,仿真时接假交易所回放原始带时间戳数据,
**差异在结构上不可能存在**。Nautilus 本就提供这个性质,我们在它上面却没用到。

**迁移安全性质**:整个注册表上断言「推导出的时点 == 直接声明的时点」——若不等,迁移一个 book
会**悄悄改变它的交易时刻**,正是本契约要防的那类 bug。

## 2026-07-28 · IB 取数改回 Nautilus 原生批量:一次请求拿整个 universe;us_diversified 进入前推 dry-run (qs-lve.19, #566)
## 2026-07-28 · IB 取数改回 Nautilus 原生批量:一次请求拿整个 universe;us_diversified 进入前推 dry-run (qs-lve.19, #570)

**变更:删掉手搓的 async→sync 桥**
- `DataSource.fetch_bars` 契约是**同步**的,Nautilus 的 IB 客户端是**异步**的。此前在 adapter 里
  手搓了一个同步包装器,今晚所有故障**全都住在里面**,而且**每一种都表现为「返回空列表」**——
  与「IB 那段时间没数据」不可区分,是数据适配器最坏的失败形态:
  ①**农场未就绪**(API 端口开 ≠ 可用;IB 后端农场 2104/2106/2158 在 socket 之后才连上,
  之前发的请求挂约 4 分钟后报 `Unable to resolve contract details` —— 一条关于**合约**的消息,
  而问题是**就绪**,这把一次诊断带进了「限流」死胡同);②**事件循环绑定**(client 绑定到构造时的
  当前循环,用另一个循环驱动则协程永不完成);③循环已关闭(修 ② 时引入)。
- 决定性对照:同样参数用**文档写法**(`asyncio.run` 内 `connect` → `sleep` → `request_bars`)
  **全部成功**(90/88/115 根,含近期数据)。所以 Nautilus 和 IB 都没问题,是那座桥的问题。

**新增:`fetch_ib_close_panel` —— 一次请求拿整个 universe**
- `request_bars` 接受 `instrument_ids` **列表**。一次请求同时解决三件事:**不触发限流**
  (1 个请求而非 N 个;IB 对限流的回应是**沉默**不是报错)、**没有跨循环绑定**
  (单个 `asyncio.run` 拥有 connect/request/disconnect 全程)、**只 settle 一次**。
- `bars_to_close_panel` 保留了原先真正有价值的那一半:裁掉 IB 的 padding(它按自己的 duration
  单位向上取整,会返回声明起点**之前**的 bar —— 引擎看不见的前视),以及「IB 没给数据的标的
  **缺列而非全 NaN 列**」(静默的 NaN 列会让 book 带着零权重的名字跑而无人察觉)。

**前推 dry-run 启动**:`scripts/us_book_forward_track.py` + `us_diversified` book(25 标的,
低波×动量混合,月频,2bps)。首跑用真 IB 数据 **25/25 标的 · 615 根 · 2024-02-12→2026-07-27**:
equity 1,138,162.93 · Sharpe +0.578 · CAGR +5.45% · MaxDD −16.01%;
gap −0.00392,归因 trading −0.00069 / **unfilled −0.00212** / residual −0.00111 → 主因 `unfilled`
(手数取整 + 500 美元调仓带宽的敞口差),量级与 2bps 月频调仓相符。

## 2026-07-27 · changelog/research-log 改 append-only 合并——并行 PR 的 CI 成本从 O(N²) 降回 O(N) (#562)

**变更**
- 新增 `.gitattributes`:`docs/changelog.md` 与 `docs/research-log.md` 标 **`merge=union`**。
- **为什么**(实测,不是推测):main 最近 80 个 commit 里 changelog 被改了 **53 次**、research-log
  **17 次**。两者都是「新条目插在顶部」的日志,于是**任意两个并发 PR 必然撞同一处 hunk**。合入
  一个就把在飞的其余 N−1 个全部打成 DIRTY,每个都要 rebase + 重跑完整 CI ⇒ **N 个并行 PR 要烧
  O(N²) 次 CI 做 O(N) 的活**。在 4 个自托管 runner 上,这就是并行吞吐的硬上限(本轮 11 个 PR
  排队时暴露;单个 worker 为此 rebase 了三次)。
- `merge=union` 是 git 内建解法:冲突 hunk **两边都留**。对 append-only 日志这不是启发式,**它就是
  正确的合并**——两条独立条目确实都被加了。

**刻意不做的**(union 极易被过度应用,故在测试里钉死)
- `config/docsgov.json` / `mkdocs.yml` / `pyproject.toml`:union 会产出**不再可解析**的 JSON/YAML/TOML。
- `research/backlog/tickets.jsonl`:同一 ticket id 出现在两行,**没有任何读取方会报警**——它只会把
  一张票显示两次,甚至带着两个不同状态。
- `CONTEXT.md`:重复的术语条目正是**应该由人裁决**的东西。

**测试写了什么**(`tests/architecture/test_merge_attributes.py`,10 条)
- 不只断言属性设了值,而是**跑一次真实的冲突合并**证明 union 确实两边都留、且无冲突标记。
- 反向也证明:一条测试演示 JSON 在 union 下**真的会坏**。这里有个「近失手」值得记下——两边各
  **前插**一整行完整的 `"key": value,`,union 拼出来**恰好仍是合法 JSON**;真正会坏的是在对象
  **末尾追加**(需要给前一行补逗号,union 于是留下两份)。**危险是间歇性的**,试一次简单情形会
  误以为 union 对 JSON 安全——这正是这条规则值得一条测试而不是一句断言的原因。
## 2026-07-26 · 修好一道空转的硬闸:docsgov ideas 改读 ledger git 镜像 (#545)

**修复**
- `quant.docsgov.ideas.collect_families` 一直在 glob **已废弃的** `research/ledger/` 目录。
  自 ADR-0009 把规范 ledger 迁出 worktree(`$QUANT_LEDGER`,默认 `~/.quant/ledger`)之后,
  那个目录在仓库里根本不存在 → 收集到 **0 个 family** → 「每个 ledger family 必须有讲解页」
  这道硬闸**空转恒绿**,新 family 全部漏检。
- 改读 git 镜像 `research/ledger_snapshot.parquet`(CI 与文档站唯一拿得到的形态,正是 ADR-0009
  给云端消费者的设计),并让 `collect_families` 同时接受**单文件镜像或目录**——与
  `quant.experiment.ledger.load_ledger` 读的两种形态一致。
- **零破坏**:恢复效力后存量 136 个 family 均已在 `config/docsgov.json` 登记,唯一未登记的
  就是同 PR 新增的 `crossasset_factor_sleeve`。闸门失效期间没有积累债务。
## 2026-07-27 · 评分窗覆盖守卫:面板跨度 ≠ 评分跨度 (qs-qqk, #557)

**新增**
- `quant.experiment.gates.scoring_coverage_gate()`:危机/顶部类研究**声明**自己打的是哪个事件,
  守卫验证它确实落在 OOS 半区。落在训练半区 → **FAIL**(经 `run_experiment` 变成 REJECT),
  且明确区分 `train half`(数据在、切分没测到 → 改切面板)与 `outside panel`(数据不在 →
  另一个问题)。事件名取自 `DEFAULT_REGIMES`,或直接给 `{name: (start, end)}` 显式窗口。
- `run_experiment(..., target_events=)`:守卫挂在 harness 这条缝上——它是唯一同时知道**面板**
  和**引擎实际产出的 OOS index** 的地方,也已经是"FAIL 闸 → REJECT 裁决 → 写 ledger"的
  chokepoint。挂在压力表渲染处就晚了:裁决那时已经落账。

**变更**
- `regime_breakdown` / `stress_report` 新增 **`status`** 列 + 可选 `data_index=`。此前一行全 NaN
  同时意味着两件事:「切分从没评分这段」和「这段根本不在数据里」——只有前者是必须先修的方法论
  bug。取值:`graded` / `not graded (train half)` / `no data` / `not graded (coverage unknown)`
  (没传 `data_index` 时如实承认无法分辨,而不是暗示更强的结论)。
- ledger 行 + `result.detail["oos_coverage"]` 无条件带上 `oos_start` / `oos_end` /
  `oos_n_bars`(**实际**评分区间)。不声明 target_events 也照记——报告从此无法拿面板跨度冒充
  评分跨度。
- 文档:`docs/reference/validation-methodology.md` §6.1 写清做危机类研究前的四步。

**背景**:`purged_embargo_split` 的测试折按设计只铺后半段(`splits.py:32`,
`test_starts = linspace(n // 2, n, ...)`),所以 US 面板 2004→2026 的 OOS 实为 2015→2026,
**2008 GFC 从未被评分**,所有压力表里 `gfc_2008` 恒为 n/a——而 PR #399 第一版报告把面板范围
当成了评分范围。一个从没评分过自己主题的实验,不能对那个主题发言。
## 2026-07-27 · ledger 跨机同步:先证伪「rsync 永不冲突」,再落 conflict-detecting 的同步 (qs-kuuy.8, #560)

**新增**
- `quant.experiment.ledger_sync`:两个 ledger 目录的**双向合并**。只有一侧有的行直接互补(99% 的
  情况,幂等、无序),同 `exp_id` 两侧都有则**比内容**(丢 null 格再哈希——`load_ledger` 用
  `union_by_name` 读,「列缺失」与「列为 NULL」是同一句话,必须同哈希;比字节会把不同 pyarrow
  版本写的同一行都误报成冲突)。
- `scripts/sync_ledger.sh`:本地 ↔ fornax 双向同步。rsync 只做**运输**(拉对端到 staging、把新行推
  回),裁决全部在 `ledger_sync` 里,所以能用两个临时目录在本地跑完验收、不必碰那台借来的机器。
  `--peer-dir` 让同一条路径也能对着 rclone/S3 挂载点跑(ADR-0009 说的对象存储 adapter 的接口)。

**修复**
- **ADR-0009 里「文件不可变且按 `exp_id` 定名 → rsync 永不冲突」是错的**,`tests/experiment/
  test_ledger_sync.py` 对着生产代码钉住了两条反例:(1) `ledger.record()` 的 `ledger_scope` 按
  **传入的 root** 盖章,同一次实验在本地 canonical 与 fornax scratch 下写出的字节不同;
  (2) `search._record_plateau()` 会**重写已存在的 `exp_id`** 追加 sweep 列,所以 ledger 文件
  「每次跑批写一次」但**不是不可变**。前提一旦不成立,`rsync --ignore-existing` 不是「避免冲突」
  而是**按到达顺序静默裁决冲突**、丢掉一条判决——累计 DSR 计费最不能承受的失败模式(qs-ldg 同类,
  换成从复制路径进来)。
- 因此:`ledger_scope` 归 provenance(单独报告、不算冲突——`promote_scratch` 本来就把 scratch 盖章
  的行留在主账里),其余不一致 = 真冲突 → **两份都留**(对端副本进 `_conflicts/` 子目录,
  `load_ledger` 非递归 glob 看不见,重复 `exp_id` 永不虚增 `n_runs`/计费)+ 报警 + 非零退出。
- `scripts/fornax` 现在给远端跑批导出 `QUANT_LEDGER=$HOME/workspace/zc/.quant/ledger`(仍在
  `~/workspace/zc` 内,合借用机铁律),落在 checkout 之外 → CI `git clean` 再也吃不掉一轮判决
  (它已经吃过 33 条)。细节见 [ADR-0009](adr/0009-canonical-ledger-outside-worktree-git-mirror.md)。
## 2026-07-27 · RiskManager 全量 cap 的 reduce-only 豁免审计——出场门必须永远开着 (qs-5hjo, #552)

**修复**
- `RiskManager` 的**绝对 fat-finger 名义上限** `max_order_notional` 此前对**所有**订单
  一视同仁,没有 reduce-only 豁免:一旦持仓本身大于该上限(健康权益时建的仓、或做空后标的
  上涨),**平仓单永远发不出去**——和 PR #483 修掉的 `max_position_pct` 是同一类灾难
  (仓位卡死无法退出)。现在只对订单中**增加敞口的那部分**计费。
- **跨零订单**(用 BUY 700 覆盖 500 的空头 = 减 500 + 开 200)此前按「整笔非减仓」处理,
  把出场的那一半也算成新敞口:`max_position_pct`(单笔名义)与 `max_gross_exposure`
  (总敞口)都会误拒一个**降低**该标的风险的订单。三个 cap 现在统一按新的
  `RiskManager._exposure_split()` 只对 opening 部分计费;gross 改用**成交后的 gross**
  (`current_gross + (|resulting| - |cur|) * mark`),纯开仓时与旧式恒等。

**变更**
- reduce-only 判定收敛到**单一定义**(`_exposure_split` → `_is_reducing`),不再由
  `max_symbol_position_pct` 各自内联一份;判定依据是「该标的绝对敞口是否变小」,
  **不看 `order.side`**。

**新增**
- `tests/execution/test_risk_reduce_only_audit.py`:逐 cap 的系统性回归审计——每个
  「防建仓过大」的 cap 都有「超限持仓可以全平」+「跨零订单的开仓部分仍受限」两个方向的
  测试;并**显式钉死**那几个刻意不豁免的门(blacklist / 限速 / price band / 非正 mark /
  `halt()` 硬冻结)的语义,避免下次审计时误以为是漏洞。

---
## 2026-07-27 · 闸门数值稳健性四则:PBO 死列 / 折入场换手 / 预算箱去均值 / plateau 静默 NaN (qs-pbbj, #555)

**修复**
- `_col_sharpe`(`quant.experiment.overfitting`)对**零方差列**返回 `-inf` 而非 `0.0`。此前一个
  恒零的「现金」列(网格里任何退化成平账本的配置都会产生)在每个分割上既是 IS 最优又是 OOS 最优,
  于是**一整片全亏配置的 sweep 报 `pbo = 0.0`**——看起来毫无过拟合。复现见
  `tests/experiment/test_overfitting.py`:4 个全负配置 + 1 个恒零列,CSCV 与 CPCV 都从 0.0 回到
  去掉该列时的 ~0.39/0.40。**不动策略的列不该改变 sweep 的过拟合判决。**
- `VectorEngine` 的**折入场换手不再免费**(`quant.backtest.engine`)。`w_test.diff().fillna(0)`
  把每个 OOS 折首个 bar 的 NaN 填成 0,建仓/跨折换仓 5 次一分钱不收;换手现在对**跨折结转的账本**
  计量(第 1 折从现金进场,后续折按上一折收盘仓位换手)。低换手账本此前被系统性高估。
- `factor_budget_cap` / `factor_budget` 新增 `demean=`(`quant.portfolio.factor_risk`)。box 投影
  每步沿 `b_j` 移动,`sum(w)` 随之偏移 `-λ·Σb_j`——全横截面 z-score 后 reindex 到持仓子集的
  暴露列**不再零均值**,于是「beta 中性」的美元中性账本悄悄带上净敞口。`demean=True` 在被投影的
  名单内重新中心化(box 版的 `factor_neutralize(add_intercept=True)`);对美元中性账本压的是
  **同一个暴露**,故 opt-in 而非默认。已发布的 qs-5cu `cap_0.0` 净敞口 −0.0081/−0.0055/−0.0580
  即此故,更正见 `research/scout_gate_report.md`(**三候选判决不变**,变的是措辞)。
- `plateau_ratio` 的 NaN 不再静默:`_plateau_gate` 的 detail / sweep frame / ledger / report 一律
  带 `plateau_reason`(`measured` / `best_sharpe_not_positive` / `no_neighbors` / …)。此前两个
  已发布 sweep 每一行都是 `NaN` + 严重度 `ok`,「量过且没问题」与「根本没量」无法区分。

**变更**
- PBO 报告(CSCV 与 CPCV)新增 `pbo_rank_resolution = 1/(n_configs+1)` 与
  `pbo_interpretable`(阈值 `MIN_INTERPRETABLE_CONFIGS = 8`):4 列网格上的 PBO 只是 5 档阶梯,
  再拿它当「两套工具交叉验证通过」就是高估一致性。
- 两处 golden 重新 gold(`tests/experiment/test_experiment_bundle.py`、
  `tests/integration/test_strategy_golden_e2e.py`),差异**全部来自入场计费**且方向唯一——成本
  只增不减(xs 总收益 0.42999 → 0.42856;SMA 0.00285 → 0.00185,权重摘要不变)。回测停止补贴
  自己的建仓是管线增益,不是回归。

## 2026-07-27 · cost_drift 巡逻接上日巡 —— 顺带发现纸面成交的「成本」是配置不是测量 (qs-ddil, #563)

**新增**
- `quant.execution.fill_log`:成交的**持久化**日志(`research/ops/fills.jsonl`,一行一笔)。
  qs-2cm8(#480)的 `run_cost_drift_patrol` 之所以「交付了但没接调度」,缺的就是数据源——
  `TickResult.fills` 只活在内存里,而 Prefect 每天是**全新进程**,一本 book 一天的成交也远
  不够重估一档成本。行里**逐字**存 `FillTCA` 的每个字段(含 `ts`),不预先算 bps:存
  `delay_bps` 而丢掉它背后的两个价,会让 `evaluate_cost_drift` 与 #554 的 `attribute_drift`
  从同一笔成交算出不同的数、且**谁都不会发现**。
- `daily_flow` 的 `cost-drift` 日巡(`evaluate_cost_drift_routine` + `@task run_cost_drift`),
  照 `promoted-decay` 的三层形状(纯评估器 → Prefect task → patrol block)。**常开**——桌面
  必须能区分「成本在带内」和「没人重估过」。仍是 report-only:上了 cron 也绝不改 tier。

**修复**
- `daily_flow` 的生产 book 路径(`_run_book_path`)一直把 `tick.fills` **丢在地上**——三价
  齐全的 TCA 记录跑完即焚,既喂不了成本巡逻,也喂不了 #554 的漂移归因。现在落盘。
- **纸面成交不能当成本测量,巡逻显式拒收**(`SYNTHETIC_SOURCES`)。`LiveEngine` 盖
  `decision_price = mark`,`PaperBroker` 盖 `arrival_price = mark`(纸面是瞬时的)、成交在
  `mark*(1 ± slippage)` —— 所以 `delay_bps` 是**结构性的 0**、`trading_bps` **恒等于配置的
  `slippage_bps`**。把这些聚合成「实测成本」去对 committed tier,是拿我们自己选的两个数互比:
  永远测不到真实漂移,却会在有人调 `slippage_bps` 的那天**报一次假警**。测试
  `test_paper_fill_cost_is_the_config_not_a_measurement` 对着真 broker 钉住了这一点。
  纸面成交仍然入库(它是真实执行记录,#554 的 live-vs-paper 归因要用),只是不算价格发现。
- 每笔成交按 **broker 类**盖 `source`(`broker_source()`)而不是在调用点写死字面量:写死
  `"paper"` 会在这条路径接上真实 venue 的那天继续自称 paper,于是**真实测量被静默剔除**、
  巡逻看着健康实则什么都没测。
- `tests/conftest.py` 加 autouse fixture 把 `$QUANT_FILL_LOG` 指向 tmp —— 与 `$QUANT_LEDGER`
  同一类 bug:跑一次测试就往桌面真实成本样本里注入假成交,是不行的。
- 巡逻窗口 `DEFAULT_COST_DRIFT_LOOKBACK_DAYS = 63`(一个交易季):tier 是关于**当下**市场的
  论断,窗口太短每天几笔全是噪声,太长则一次已经消失的漂移警报永远不会自己解除。
## 2026-07-27 · IBKR 接入打通:Nautilus 原生适配器 + 自管 headless gateway (qs-lve.19, #566)
## 2026-07-27 · IBKR 接入打通:Nautilus 原生适配器 + 自管 headless gateway (qs-lve.19, #)
## 2026-07-27 · IBKR 接入打通:Nautilus 原生适配器 + 自管 headless gateway (qs-lve.19, #565)
## 2026-07-27 · warehouse-report:数据轴新鲜度 SLA ——「轴 ≠ 归档端点」(qs-2fgw, #564)

**修复**
- `quant.data.warehouse_report`:新鲜度**只**由轴上最新观测(`max_date`)判定,
  `AxisInventory.last_obs_date()` **不再回落到 `last_fetched`**。抓取时间只证明 cron 跑过,
  不证明数据还在更新;两者背离(端点昨天刚拉、轴上数据停在三个月前)恰恰是最危险的情形。
  这在**当前已发布的状态页上就有实例**:`us.edgar_fundamentals` 显示「🟢 fresh · lag 5 ·
  max_date —」,那个 lag 是**抓取时间**算出来的,而它的 SLA 是 240 天 —— vendor 真停发也能
  绿上很久。修复后该轴记 🟠 `endpoint-only`。

**新增**
- 新分类 `ENDPOINT_ONLY`(🟠 endpoint-only)+ `monitoring.endpoint_only` /
  `summary.n_endpoint_only` / 页面「SLA 未验证」小节:**未被验证的 SLA 不算达标**。
- **身份维度的同一区分**:被多个契约桥接到的库存 key 是**归档目录(端点)**而不是一条轴
  (`scripts/finra_archive.py` 把日频 Reg SHO short volume 与半月频 short interest 都写在
  `raw/finra/` 下,目录级扫描只出一个 `finra` key)——其日期不再被算到任一契约头上,
  否则还在跑的流量归档会替一条已死的存量轴担保。id 精确匹配不受影响。
- 监控表补 `SLA(d)` / `max_date(轴)` / `last_fetched(端点)` 三列,并写明 `declared-only`
  = 声明了 SLA 但 fornax 上没落盘、**同样未被验证**。FINRA short(5d / 30d)与 EDGAR
  (240d)两条轴的 SLA 从此在页面上与判定并排可见。
## 2026-07-27 · 标准报告强制披露净敞口与融资假设(qs-mrf2, #561)

**新增**
- `quant.experiment.tearsheet`:`Tearsheet` 增两个**必填**字段 `net_exposure` / `financing_rate`,
  外加 `financing_undisclosed` 标志与新闸 `financing_gate`(闸名 `financing_disclosure`,**WARN-only**,
  与 `report_beta_dominated` 同级,永不翻判决)。`net_exposure` 默认 **NaN = 未披露**并同样报警——
  **沉默不算「自融资」声明**。堵的洞:`compute_metrics` 的 docstring 早写明 `risk_free=0.0` 只对
  **自融资市场中性**账本成立,但没有任何东西检查它;C7 FP-BAB 那条 weak-lead 就是拿 +0.635 的净多头
  按 0 融资报 +4.88%/yr,要人去翻 `research/scout_gate_qs5cu_results.json` 才看得见。

**变更**
- `run_experiment`:从**实际 OOS 权重**量净敞口(`quant.portfolio.allocation.net_exposure` 的均值,
  不由调用方申报)写进标准报告与账本列 `ts_net_exposure`,并追加 `financing_disclosure` 闸。
  刻意**不**在此处收融资费——那会改动 DSR 闸所依据的 Sharpe 本身、静默移动全账本的历史判决;
  本轮只让「没收这笔费」这件事显式上账。净多头账本因此会稳定看到一条 WARN:那是实情,不是回归。
- 研究记录更正:`research/scout_gate_report.md` 结果总表补 **净敞口 Σw** 列 + 新增「净敞口与融资
  成本」一节(FP-BAB 原式跑在 `r−r_f` 上正是为了收这笔费;美元+beta 双中性对照组 `cap_0.0` 是
  −0.06%/yr);[研究总账](research-log.md) BAB 行同步更正。
## 2026-07-27 · `jungle-autoloop --n-jobs`;并写下 run_batch/screen_pool 不能并行的证据 (qs-nglo/qs-vjlk/qs-fgat, #558)
## 2026-07-27 · `run_queue` 同 family 并行护栏(止血 qs-u201);`jungle-autoloop --n-jobs` (qs-nglo/qs-vjlk/qs-fgat, #558)

**修复**
- **`run_queue(n_jobs>1)` 在同 family 批次上会静默放宽 DSR 闸门**——`run_experiment` 每次读
  `family_history` 把**同 family 已落盘兄弟行**加进 `effective_trials`,串行收费 `N, 2N, 3N, 4N`
  且第 3 个兄弟起从解析零假设切到已实现 Sharpe 离散度;并行 worker 在兄弟落盘前读账本,每个只收
  `N` + 解析零假设(实测 4 候选 campaign:DSR `prob` 0.268 vs 0.086,**松 ~3 倍**)。更糟的是
  **不可复现**:8 个同 family 候选,串行收 `[8,16,24,32,40,48,56,64]`,两次完全相同的并行跑分别收
  `[8,8,8,8,16,24,24,24]` 与 `[8,8,8,8,16,16,24,24]`——同一份输入被两个不同的闸门判。
  新增 `SameFamilyParallelError`:队列里若有多个候选共享账本 family(按 `aq_<family or name>`
  + `canonical_family` 折别名),`n_jobs>1` **直接拒跑**并指向 qs-u201;跨 family 队列照常并行。
  检查放在幂等跳过之后、任何闸门工作之前——被拒的批次不会在盘上留下半个 campaign。
  **原则:宁可不并行,不可静默放宽闸门。**
- `tests/alpha/test_alpha_sources.py::test_run_queue_parallel_equals_serial` 的**覆盖盲区**已写明:
  它用三个**不同** family,永远碰不到这条路径(这正是 bug 活到今天的原因),且只比 local `n_trials`
  而非 `n_trials_effective`。补了同 family 拒跑 / 跨 family 放行 / `family=None` 回落到 name 三条用例。
- `tests/alpha/test_zoo_queue.py::test_zoo_run_queue_parallel_equals_serial` 同样是假绿(3 个 alpha
  被 joblib 打成一个 worker 调用,根本没并发),改写成拒跑测试。**alpha zoo 是这条 bug 的最坏受害者**:
  `zoo_alphas` 从 `FactorSpec.family` 取 family,2321 个因子塌成 `alpha101`/`alpha191` 两个 family,
  正是 qs-1xb 想用 `--n-jobs 8` 跑的那条路。

**新增**
- `quant jungle-autoloop --n-jobs`(默认 1)把 loky 并行档位透传到 `run_queue`——
  `jungle_autoloop_flow(n_jobs=)` → `run_autoloop(**queue_kwargs)` → `run_queue(n_jobs=)`,
  判决路径一条不变(每个 alpha 仍写自己的 `<content_id>.parquet` 账本行)。**注意**:autoloop
  把整轮候选都盖上同一个 `config.family`,所以本命令的 `--n-jobs>1` 目前**必被拒**(渲染成干净的
  CLI 错误而非 traceback),等 qs-u201 修好 harness 才可用——已在 `--help` 与 docstring 写明。
- 累计 DSR 新增两条**刻画测试**:同 family 批次的收费是**写入顺序的强数据依赖**
  (`N, 2N, 3N, 4N`,且第 3 个兄弟起闸门从解析零假设切到已实现 Sharpe 离散度),
  空账本上的同一候选只被收 `N`——即**天真并行只会让闸门更松**。这是 qs-vjlk
  (`run_batch` / `screen_pool` 并行)标 blocked 的证据,不是性能问题而是研究诚实问题。
- `research-loop` 新增守卫测试:`DEFAULT_PHASE_CLI` 里任何**非空** argv 必须对应真实存在的
  `quant` 子命令。`quant promote` / `quant patrol` 目前**都不存在**,把 phase 指过去只会让
  `tick()` 拿到 exit code 2 → `status="failed"`,比现在的 HITL 停靠更差(qs-fgat 因此 blocked)。
## 2026-07-27 · FIELD_CARDS 迁到 provider 自己身上——28 个字段里 12 个早已漏卡 (qs-06b, #559)

**变更**
- LLM proposer 的字段语义卡(单位/频率/PIT/符号)不再住在 `alpha/jungle/proposer.py` 的中心
  dict 里,而是挂到**发出该字段的 provider 类**上(`CARDS: ClassVar[dict[str, str]]`),
  新增 `quant.alpha.field_catalog` 只做聚合(`card_for` / `known_fields` / `render_cards` /
  `owner_of`)。名字和卡片同居一处,改名是一处编辑。
- 顺带补齐 12 张一直缺的卡:`ps` / `npgrowth` / `fin_flow` / `guidance` / `hot_net` /
  `borrow_fee_bps` / `utilization` / `sentiment_norm` / `sentiment_count` / `div_ttm` /
  `issuance_z` / `search_saturation`。

**修复**
- 静默 desync:字段名归 providers 所有、卡片归 proposer 所有,两边没有任何东西把它们绑在
  一起。漏卡不报错——`_card_for` 回落成 `"a supplied panel"`,模型拿到一个没有单位、没有
  频率、没有符号约定的裸名字,提案照样返回,日志里什么都没有。票面记的 `short_int` 只是第一
  例;实测下来**28 个 provider 真实吐出的字段里有 12 个(43%)没有卡**——自那以后新加的 7 个
  provider 无一补卡。
- 新增 `tests/alpha/test_field_catalog.py` 让 desync 不再可能,两道互补的闸:
  ①**运行**每个 provider 拿真实 `panels()` 键,双向断言「卡集合 == 字段集合」(捕捉动态
  `_US_MAP`/`_CN_MAP` 改名);②**AST 扫描** `providers.py`,把每个 provider 所有 return 分支上
  的字面 panel key 都断言有卡——因为喂空数据的 fixture 只会走 degenerate 早返回,`short_int`
  当年正是这样溜过去的。两条闸各用一个变异实测确认会挂。
## 2026-07-27 · 执行漂移归因:把 sim→live 的差距拆成能动手的原因 (qs-lve.13 AC3, #NNN)
## 2026-07-27 · 执行漂移归因:把 sim→live 的差距拆成能动手的原因 (qs-lve.13 AC3, #554)

**新增**
- `quant.execution.drift_attribution`:`attribute_drift()` / `DriftAttribution`。
  `experiment.reconcile` 已经**度量**了 sim→live 差距(tracking error / mean drift / Sharpe 衰减),
  但说不出**为什么**——而运维上那才是全部问题:滑点造成的漂移靠改交易方式修,alpha 衰减造成的
  漂移再怎么改执行都没用、book 该下线。**一个既可能是这个又可能是那个的数字,正是死策略能一直
  跑下去的原因。**
- 五个桶,每个对应一根可动的杠杆:`delay`(决策价→到达价:缩短决策到下单的链路)、
  `trading`(到达价→成交价:换交易方式/规模/紧迫度)、`fees`(换场所,不是靠手艺谈下来的)、
  `unfilled`(下单规模/手数取整/被拒)、`residual`(**edge 本身**——alpha 衰减)。
- **各项精确加总到总差距**:`residual` 定义为总额减去所有具名项,恒等式按构造成立,报告可审计。
  这是刻意的弱主张;强主张是**具名项全部由实测价量算出**,所以换算错了会让残差**鼓起来**而不是
  藏进余量里。测试正钉这一点:用手算的滑点造出漂移,必须落进 `trading` 且残差 ≈ 0。
- `dominant_cause` **把 residual 一起参与排名**——「这笔差距我们大部分解释不了」是对账能告诉
  运维的最重要的一句话,只排具名项会把它埋掉。

**修复(实现中被测试抓出)**
- 逐笔 bps→组合收益的换算必须**用各分量自己的基准价**:`delay_bps` 除以决策价、`trading_bps`
  除以到达价。统一按决策价加权会差一个 delay 本身的量(20bps 移动上差 0.2%)——小到像舍入误差,
  错得恰好是本模块存在的理由。

- **residual 是上界,不是测量值**(#563 worker 对抗式复核揪出):`engine._fill_tca` 在 broker 没盖
  mid 时会把 `arrival_price` 回落成 `decision_price`,于是「真的没延迟」与「延迟没测」**长得一模一样**,
  那份未观测的延迟成本会落进 `residual`——也就是被标成「alpha 衰减」的那个桶。**静默这样报,等于把
  数据缺口归咎于 edge 已死,让人为错误的理由撤下一个活着的 book**,恰是本模块存在要防的误归因。
  新增 `n_fills_without_arrival` / `delay_is_measured`,并在 caveat 里明说「residual 是 alpha 衰减的
  上界,别只凭这个数退役一个 book」。

- **接进 papertrack,闭合 dry-run 主链**:`TrackResult` 新增 `drift` 字段。`run_track` 此前**已经**
  测出差距(`reconcile`)、**也已经**收集了解释差距所需的三价成交(`FillTCA`),但**两半从未接上**——
  于是一条 paper track 能告诉运维「book 跑输了回测」,却说不出该拉哪根杠杆。而两根杠杆的方向是
  相反的:滑点靠改交易方式修,残差意味着 edge 衰减、**再怎么改执行都没用,book 该下线**。
  归因就是那个 join;不接上,收集来的成交就没有任何人读。
- 没有时间戳的成交**被丢弃而不是猜一个周期**:猜错会把一笔真实成本挪到错误的日子,在调仓边界上
  还会挪到差距的另一侧。

**修复:venue 拒单不再静默消失**(dry-run 首跑抓到,qs-8zjb)
- `TickResult` 新增 `rejected`。此前它只有 `blocked`(**我们的**风控拒了)和 `skipped`(低于调仓带宽),
  **没有任何位置装「venue 拒了」** —— 于是 `PaperBroker` 因现金不足产生的拒单彻底消失:没成交、
  没被拦、没被跳过,就是不存在。
- 实测(首次端到端 dry-run):一个满仓两标的 book 在 10bps 滑点下 **submitted=490 / fills=240**,
  另外 250 笔全部因现金不足被拒。根因是引擎按**权益**定量,而成交发生在 `mark x (1+滑点)`,
  所以满仓 book 的**最后一笔必然透支恰好一个滑点**。结果这个 book 全程躺着约 30% 现金,
  **而结果里没有任何地方说出来** —— 在下跌市里它甚至看起来像跑赢了。
- 「订单去哪了」现在必须闭合:`fills + blocked + skipped + rejected == submitted`(写进测试)。

**修复:BUY 按现金裁剪,不再提交付不起的单**(同一根因的另一半)
- 按**权益**定量对目标权重是对的,但订单要用**现金**支付,而成交价高于 mark 一个滑点。
  于是满仓 book 的**最后一腿必然透支恰好一个滑点**,整条腿被 venue 拒掉。
- 改为**裁剪到付得起的整手**:少一个舍入零头的腿,比完全没有这条腿离目标近得多。
  连一手都买不起时如实报告,而不是发一张注定被拒的单(那只是把沉默换个地方)。
- **修复前后对比**(同一价格路径、静态 0.7/0.3):

  | slippage | 成交 | 期末权益 |
  |---|---|---|
  | 修前 0bps | 369 | 746,566 |
  | 修前 10bps | **240** | **785,842**(加了成本反而多赚 5.3%) |
  | 修后 0bps | 454 | 746,449 |
  | 修后 10bps | 440 | **745,088**(更低,方向正确) |

- 主链三档验收:差距随滑点**单调变负**;`trading` 桶 10→30bps 恰好 **2.98 倍**(线性);
  主因从 `residual` 正确翻转为 `trading`。**管线现在说真话了。**
- 341 条(执行 + papertrack + integration golden)零回归——说明既有账本没有跑在拒单路径上,
  历史判决不受影响。

**修复:未盖章的 arrival 不再被伪造成 decision**(根因,连带纠正一个我自己的假警报)
- `engine._fill_tca` 此前把缺失的 `arrival_price` 填成 `decision_price`,于是「延迟**未测**」和
  「延迟**确实为零**」变得一模一样(都是 `delay_bps == 0`)。两个消费者以不同方式读到同一个谎:
  成本漂移巡逻少报延迟;漂移归因把未观测的延迟成本放进 `residual`——它标成 **alpha 衰减**的那个桶。
- `FillTCA.arrival_price` 改为 `float | None` + 新增 `arrival_known`。**None = venue 没告诉我们**。
  丢了延迟不能连滑点一起丢:无 arrival 时 `trading_bps` 报**整段 decision→fill**,而不是归零。
  `is_bps`(实施缺口)不依赖 arrival,所以在 venue 什么都不盖时仍然可信。
- **连带纠正**:`PaperBroker` **确实**盖 `arrival = mark`(paper 是瞬时成交),所以那些
  `arrival == decision` 是**真实测量出的零**。我先前用 `==` 当判据,在**每一条 paper track 上都
  误报**「延迟未测」。改用 `arrival_known` 后,真数据 dry-run 的 `delay_measured` 从 False 变 True,
  **归因数值一字未变** —— 这正是纠正一个报告缺陷该有的样子。

**修复:IBSource 自带节流,并且不把「被限流的沉默」读成「没有数据」**
- 实测(2026-07-27):连打若干历史请求后 IB **停止应答**。之后每个请求挂约 2 分钟,然后浮出
  `Unable to resolve contract details` —— 一条关于**合约**的消息,而问题出在**速率**上。
  `request_bars` 把它变成空列表,而空列表在下游读起来是「这个标的那段时间没交易」。
  **回测看到的是一个数据缺口,而不是一次故障。**
- 两条性质,第二条才是要害:
  ①请求间隔 `DEFAULT_MIN_REQUEST_INTERVAL=11s`(IB 文档约 60 请求/10 分钟,留余量)——
  越限时 IB **不报错**,所以间隔只能由我们自己保证;
  ②连续空响应达阈值抛 `IBPacingSuspected` 而**不是返回空**。两者在数据里无法区分,但后果相反:
  空窗口是回测**该建模**的事实,被限流是它**绝不能误当成事实**的故障。一次成功即清零,
  否则长跑里零散的假期最终也会把守卫触发,把一次正常拉取变成假故障。
- 节流的时钟与 sleep 可注入,所以测试不用真花墙钟时间。

**修复:敞口差归位到 `unfilled`,residual 恢复成它声称的东西**
- dry-run 套件(5 配置 x 3 滑点档)抓到归因的**核心前提在高换手策略上失效**:`residual` 随滑点漂移
  (reversal 0.0041、BOOK 0.0030,约为其自身量级的一半),而滑点是纯成本、本该整个落进 `trading`。
- 机制不是记账错误:**成本改变的是成交路径本身** —— 滑点改变成交价 ⇒ 改变持仓量 ⇒ 改变下一期
  delta ⇒ 在 `min_trade_notional` 带宽附近翻转「交易/跳过」。于是 live 腿**真的**持有了不同的东西,
  而那是一个**敞口差**——`unfilled` 桶的定义正是「paper 有而 live 没建上的敞口」。它此前恒为 0,
  因为从没人去算,于是差额无处可归、落进标着 alpha 衰减的 `residual`。
- `_replay` 现在记录**实际持仓权重**(`TrackResult.realized_weights`):`weights` 说的是要什么,
  只有它说得出拿到了什么。`_attribute` 用两者之差 x 次期收益填 `unfilled`。
- **决定性验证:0bps 时 residual 恰好为 0.00000**(全部 5 个配置)。零成本下 live 与 paper 的
  唯一差异就是敞口,归因现在精确地这么说。
- 符号错过一次并被数字抓回来:第一版取成 `(target - realized)`,于是 residual 变成 gap 的**两倍**,
  而自洽检查**仍然通过**——稳定且错误。正确的是 `(realized - target)`,因为每个桶都是对
  `live - paper` 的贡献。

**测试卫生(顺带发现)**:`100.0 + pd.Series(range(n))` 产生**整数索引**的 Series,放进
`DataFrame(index=日期)` 时按索引对齐 ⇒ **整列 NaN**,半个 universe 静默消失而断言照样通过。
本仓既有的 `test_wallets_run_track.py` fixture 用的是同一模式。

**新增:阴性对照闸常驻测试套件**
- 一个**已知零 edge** 的信号必须从管线里出来仍是零。这是唯一能抓到管线**凭空造收益**的测试
  (前视 / 成本未计 / 撮合过宽)—— 活策略当不了这个对照:它赚钱时你分不清是 edge 还是假象。
- **断言方向就是全部要点**:这里出现可观正 Sharpe 是**失败**,不是发现。
- 三条:①零 edge 信号跑完 10bps 成本后 |Sharpe| < 1.0;②Sharpe **绝不随成本上升**
  (成本不可能让人赚钱,若看起来会,那是成本在改变收益水平之外的东西);
  ③无 edge 可衰减时,`residual` 必须小于实测 `trading` 成本——否则归因是在把它解释不了的东西
  算成 alpha 衰减。
- 这条闸的现实依据见 `research/fx_negative_control.py`:forex 模型在 G10 主流对上命中率
  **恰好 0.5000**,可交易期望已知为零。

**诚实划界**:这只交付 qs-lve.13 的 **AC③**。AC①(日内策略过双闸后在 paper 跑通)缺一个过闸的
日内 alpha(qs-1yp.10 至今没有),AC②(realized vs expected 对账)需要真跑;AC④ 已由 #544
`verify_parity` 交付。票据保持 blocked 而非宣布完成。
## 2026-07-27 · 删掉 `LiveEngine.dry_run` 死字段——一个"以为在空跑"的假开关 (qs-v7m0, #556)

**变更**
- `LiveEngine` 不再有 `dry_run` 字段。它被 4 个生产点(`papertrack/track.py`、
  `scheduler/flows/daily.py` ×3)+ 1 测试 + 3 个 `research/*_dryrun.py` 脚本设置,但 `tick()`
  **从不读它**——一个名叫 dry_run 的旗子挂在那里却零效力(ADR-0008 已记为 vestigial)。
  调查结论:那 4 个生产点并非"以为不会真下单"——它们**依赖**订单真的打到 broker(papertrack
  的净值曲线就是纸面成交堆出来的),`dry_run=True` 只是对"我走的是 paper 路"的冗余复述,
  而那件事早已由 `broker_factory.resolve_brokers` / `venue_mode` 结构性保证(4 处全部静态
  绑定 `PaperBroker`,不是就 `LiveBrokerConfigError`)。故删而非接线:接线反而会让默认
  (`dry_run=True`)的引擎从此不下单,而仓内**没有任何**调用点传过 `dry_run=False`。
- 唯一的 paper↔live 缝仍是 **router 后面挂哪个 broker**;"这一 tick 什么都别提交"写作
  `risk.halt(...)`(照旧报进 `TickResult.blocked`,不静默吞)。契约钉在
  `tests/execution/test_live_engine.py::test_no_dry_run_flag_the_broker_behind_the_router_is_the_only_seam`
  ——再传 `dry_run=` 会 `TypeError` 大声失败,不再悄悄说谎。细节见
  [13 · 实盘 & event-driven 引擎](architecture/live-and-event-driven.md)。

**新增**
- `quant.execution.ib_node` + `scripts/ib_gateway.sh` + `research/ib_smoke.py`,`[ib]` opt-in extra。
  **真账户实测通过**:paper 账户 `DUR308300`(净值 $250k / 购买力 $1M),从真 IB 拉回真合约——
  SPY.ARCA tick=0.01、AAPL.NASDAQ tick=0.01、EUR/USD.IDEALPRO tick=0.00005 lot=0.01。
- **live 走既有武装闸,不另开门**:`live_arming`(qs-lve.6)抽出 venue 形式
  (`require_live_armed_venue` / `record_sandbox_smoke_venue`),`require_live_armed(market)` 委托给它,
  于是**通往真钱的门只有一扇**。原 market→venue 映射是单值的,IB 与 Alpaca 都做 us.stock 后不够用了。
  存证仍是**按 venue** 的:Alpaca 的 sandbox 往返不会解锁 IB。
- **默认禁单**:`read_only_api=True`,要下单必须显式 `orders_enabled=True`。
- **账号是发现的不是猜的**:`account_id=None` 表示问 gateway;编一个号会在连接时报「账户不符」,
  而不是报「你编的」。

**变更:gateway 容器由我们管,不用 Nautilus 的**(`dockerized=False` 默认)
Nautilus 的 `DockerizedIBGateway` **把容器环境写死**,而我们需要的三个设置都不在其中:
- `EXISTING_SESSION_DETECTED_ACTION` —— IBKR **一个用户名只允许一个会话**。别处有会话时 IBC 弹模态框,
  默认 `manual` 就**永远等下去**。实测表现极具误导性:gateway 报告自己已登录、`is_logged_in()` 返回
  True,但 **API 端口永不打开**,客户端只看到一句光秃秃的 connection refused。
- `TZ=UTC` —— IB 文档要求 gateway 以 UTC 输出行情时间戳,容器用本地时区会产生**静默偏移的 bar**,
  回测看不出来。
- `restart_policy` —— Nautilus 设 `always`;在**借来的** fornax 上,一个「停掉后自己复活」的容器
  正是我们承诺不留下的污染。改 `--restart no`,并打 watchtower 排除标签(该机上有别人的 watchtower)。

**修复(自查揪出)**
- 客户端键**从库常量读,不手写**:我第一版写 `"InteractiveBrokers"`,库里是 `"INTERACTIVE_BROKERS"`。
  测试之所以绿,是因为它断言的是**我自己定义的那个常量**——自洽,且自洽地错。现在断言库的 `IB`。
- `connect_ib_provider()` 把一个**静默失败**封成缝:`client.start()` 才启动请求任务,
  `wait_until_ready()` 只等 socket。**不 start 则每个请求静默空转**——`load_ids_async` 正常返回、
  provider 零合约、不抛不记日志。实测绕了三种 id 格式、两个 loader 方法才定位到(同端口的原生
  `ibapi` 当即答复 `reqContractDetails`,证明 gateway 健康)。TradingNode 内由 factory 代劳,
  所以文档路径永远碰不到,而任何直接驱动 client 的人每次都会踩。

- **IB 进 `DataSource` 缝**(`quant.data.sources.ib_source.IBSource`):IB 行情走和其他 vendor
  同一条缝,ingest/panel/两个引擎都能用,不必各自知道 IB 存在。两个 IB 特有的坑都是**静默**的:
  ① **IB 会把请求窗口撑大** —— 要 2025 年 1–3 月,回来的数据从 **2024-11-20** 开始(它按自己的
  duration 单位向上取整)。原样透传等于给回测喂了声明起点**之前**的 bar,这是引擎看不见的前视,
  因为那些多出来的 bar 长得完全正常。现已裁剪到请求区间并有测试钉死。
  ② **交易所是合约身份的一部分** —— `AAPL` 不是 IB 的合约,`AAPL.NASDAQ` 才是;SPY 在 ARCA。
  从 ticker 推不出交易所,所以未登记的代码**直接报错**,而不是解析成一个看起来合理的猜测
  (猜错不会报错,只会返回空序列,而空序列在下游读起来像「那周没交易」)。
- **client 每个 source 建一次,不是每次调用建一次**:Nautilus 在构造 client 时初始化 Rust 日志
  子系统,而那一个进程只能做一次——第二次构造直接 panic。所以「建 client → 跑 → 丢掉」这个最自然
  的写法**只对第一个标的有效,第二个就把进程带走**。是连续取两个标的时真跑出来的,任何 mock 都
  复现不了。

**诚实划界**:mac 与 fornax 可**都配置好,但不能同时跑**——IBKR 会把先登录的踢掉。这是账户属性,
本模块无法遮掩。

## 2026-07-27 · BaseBroker→Nautilus 执行客户端桥:Deribit/Alpaca 装进 TradingNode (qs-lve.18, #NNN)
## 2026-07-27 · BaseBroker→Nautilus 执行客户端桥:Deribit/Alpaca 装进 TradingNode (qs-lve.18, #550)

**新增**
- `quant.execution.broker_exec_client`:把任意 `BaseBroker` 包成真正的 Nautilus
  `LiveExecutionClient`。ADR-0008 把实盘押在 Nautilus,但它只对 okx/binance/bybit/IB/polymarket
  有原生适配器——**没有 Alpaca、没有 Deribit**。Deribit 不是边角:那是 crypto sell-vol pod
  (qs-y1na) 必须交易的场所。没有这座桥,我们的 broker 与 Nautilus 就是两条永不相交的执行路径,
  要么 v0.6 白干,要么静默分叉(正是 `verify_parity` 要抓的危险)。
- **承重的一半是对账,不是转单**。转单几行就完了;决定实盘 book 安不安全的是 Nautilus 在开机与
  按需时问的三个问题——venue 上挂着什么 / 这一单现在什么状态 / 有哪些仓位——它们正落在
  `open_orders` / `acknowledge` / `positions` 上(同日 #548 修的两个洞就是这层的承重墙)。
  这些答案**必须来自 venue**:对着自己的 cache 对账永远自洽,一文不值。
- **拒绝猜测**:`InstrumentId` 带 venue 和 code,**不带我们的市场分类**。Alpaca 同时服务
  us.stock 和 crypto.spot,按 code 形状猜(「有 `/` 就是 crypto」)会静默把单发到错的市场。
  多市场 broker 必须显式传 `symbol_resolver=`,否则报错并指名解法。解析失败发
  **OrderDenied**(我们这侧拒绝)而非 OrderRejected(venue 拒绝)——Nautilus 分得清,运维读起来
  是两回事;让异常逃出去则会连坐这个 client 管的所有订单。
- 状态映射**全覆盖且显式**:`OrderStatus` 每个成员都在表里,漏一个就抛,不做
  `dict.get(x, DEFAULT)`——静默默认会让新增状态在实盘里对账成任意值。
- `client_id` 含 `-` 时在**我们的语言里**拒绝:Nautilus 用 `-` 切 `AccountId` 的 issuer 并断言它
  等于 client_id,`ClientId("QUANT-BRIDGE")` 会在 Cython 深处炸出一条只说 `id.value` 的谜语。

**诚实划界**(写进 docstring 与测试,不糊过去):
- `BaseBroker` **没有成交历史缝**,故 `generate_fill_reports` 返回空,Nautilus 退回用订单状态
  (`filled_qty` + `avg_px`)对账——这对多笔成交是**有损的**:逐笔价格与佣金通过本接口拿不到。
  用均价合成一笔假成交会看起来像数据。
- 测试跑在**真缝**上:真的 `LiveExecutionClient` + 真 Nautilus msgbus/cache/clock,不 mock 基类
  (mock 被测对象只能证明我们对 Nautilus 形状的臆想)。9 条测试;Nautilus 全程懒导入,
  `[nautilus]` extra 保持真可选。
## 2026-07-27 · 面板 artifact 改为**按日期局部修复**,不再整名剔除 (qs-yhs1, #551)

**新增**
- `quant.data.artifacts.repair_adjustment_artifacts()`:把漏进「已复权」面板的 split / spinoff
  台阶、并购退市末日垃圾印**按日期**修掉,而不是删掉整个标的。三种修法:`step`(可信公司行动
  比例 → 把该日之前的价格整体乘以比例,和 vendor 后复权一模一样,只有那一条虚构收益消失)、
  `terminal`(后面没有续存历史 → 只 NaN 掉末尾几根)、`drop_bar`(比例极端到不可能是任何公司
  行动 → 只 NaN 那一根)。返回 `(repaired, price_scale, repairs)`,`price_scale` 是
  (date x code) 乘数面板,`open/high/low` 用同一乘数缩放,OHLC 不会自相矛盾。
- `quant.data.artifacts.volume_corroborated()`:成交量佐证(qs-1i0 的判据)抽成**唯一实现**,
  `audit_panels` 的探测端与 `clean_panel` 的修复端共用它——闸门认定的 artifact 和清洗器修的
  东西从此不可能是两套定义。

**变更**
- `clean_panel(..., volume=)` 新增第 0 号机制,在原有三条之前跑局部修复。**成交量就是区分
  artifact 与真实事件的证据**,不传 volume 就不修——所有旧调用方逐字节不变。
- `us_ohlcv_panels` / `_raw_basket_panels` 现在把 volume 面板喂给清洗器,并把 `price_scale`
  应用到 `open/high/low`。

**修复**
- `research/scout_gate_stack_e2e.py` 删掉 `EXCLUDE_ARTIFACT_NAMES`(8 名从 2010-2026 **整段**
  历史剔除)与硬编码的 `KNOWN_GENUINE_MOVES` 白名单。前者的剔除准则(「>50% 单日移动」)是
  **实现收益的函数** → outcome-correlated 选择,而被删的八个里 CBE/MYL/NBL 恰是并购退市名字
  ——正是 survivorship-free 面板存在的理由,DHR 更是只因 2016 spinoff 台阶就丢掉 16 年历史;
  后者把一份 lake 快照冻进字面量,面板一刷新脚本就 abort 直到有人手改。两件事都下沉到数据层。
- 边界由测试钉死(`tests/data/test_panel_artifact_repair.py`):只有一天是 artifact 的标的
  **其余历史必须还在**;而 COVID 级别、有 10x 成交量佐证的真实 -50% 崩盘**不许被抹掉**。

## 2026-07-27 · `annual_turnover` 两处近重复实现合一——先对齐 NaN 语义(数值有小幅变动,如实登记) (qs-1vg6, #553)

**变更**
- `quant.alpha.combo.annual_turnover` 与 `quant.experiment.capacity.annual_turnover` 是两份
  DataFrame→float 单边换手实现,**同一本账按你 import 哪个会给出不同的数**。合并成一份,定义放
  `quant.alpha.combo`(module-graph 里 experiment 在 alpha 之上,只能这个方向),`capacity` 改为
  re-export,历史 import 路径不变。
- **合并前先对齐 NaN 语义**——两者的分歧远不止「NaN 处理不同」,连**一个 NaN 都没有**的面板都不同:
  旧 combo 把首行(diff 全 NaN)算成「0 换手的一根 bar」计入均值,使结果被系统性拉低 `(N-1)/N`
  (4 行的全翻转账本:combo 189 vs capacity 252,真值 252)。
- 定下的语义(权重面板有两种「洞」,计费方式不同):
  1. **有数据的 bar 上的 NaN 格** = 该名字不在当日 PIT 成分内,即**一股不持有**。填 0 并照常计费——
     名字进出成分是真要下的单。旧 capacity 跳过该格,等于**把建仓当成免费的**(测例:B 从成分外
     直接买满,capacity 记 42、真值 84)。
  2. **整行 NaN 的 bar** = 当天根本没有观测。**丢弃该行**,不填 0——把数据洞读成「空仓」会凭空造出
     一次清仓 + 一次重建(测例:一本从不调仓的账本,旧 combo 记 63、真值 0)。
  3. **首个存活 bar** 无前一日账本可差分,**排除**出均值而非记 0。
  少于两根可观测 bar 的账本返回 `nan`(旧 capacity 已是此行为)。
- **数值影响,如实登记**:在一个仿 PIT 的面板(252×50、月度调仓、10 个名字中途入池)上,
  `capacity` 7.8813 → **7.9315**(+0.6%),`combo` 7.9000 → **7.9315**(+0.4%)。方向一致——旧实现
  **低估**换手/成本。已存 ledger / scoreboard 里的历史 `annual_turnover` 数字未重算,重跑会略高。
  `promote` / `deployability_metrics` / web `Deployability` / dashboard 的调用签名与字段不变。
## 2026-07-27 · IV 反解换成 vollib(Jäckel 有理逼近)——手写定点 Newton 在短到期高波翼上返回**种子值** (qs-o5l1, #549)

**修复**
- `quant.data.options.black_scholes.implied_vol` 此前是 **50 次定点 vega-Newton**,种子 σ₀=0.8、
  结果钳在 `[1e-4, 5.0]`,vega≈0 处「冻结」该元素。冻结的后果不是「精度差一点」,而是**把种子当
  答案返回**:红测试钉死的一组真实报价——forward=100、1 天到期、K=150、真实 σ=3.0(事件前的 1D
  crypto 完全正常)、权利金 0.0297(远高于一个 tick)——旧实现返回 **0.800000**,误差 2.2 个波动率单位;
  K=200/σ=4.0、K=50 put/σ=4.0 同样返回 0.8。原因是在种子 σ=0.8 处 d₁≈-9.7,vega≈1e-21 < 阈值 1e-10,
  Newton 步长恒为 0,50 次迭代一步没动。
- 改为委托 **vollib**(Peter Jäckel "Let's be rational" 有理逼近,一次到机器精度,不 stall)。
  BSM(spot, r) 与 Black-76 的等价关系是精确的——把 forward `spot·e^{rt}` 交给库即可,正好匹配
  本仓 Deribit 的 forward 口径。上述全部 case 误差降到 ~1e-16。

**变更**(行为差异,调用点已对齐)
- **无解 → `NaN`,不再是钳住的数**:权利金低于内在价值、高于 forward、非正、或已到期的元素,
  库抛 `VolatilityValueException`,我们**逐元素**捕获后写 `NaN`——一行套利违反不会中断整条 chain 的
  向量化反解。这与同仓的姊妹反解器 `quant.alpha.cn_option_variance.implied_vol`(早已返回 NaN)对齐。
  旧行为返回 `1e-4` / `5.0`,下游有把它误读成「0.01% 波动率合约」的风险。`reconcile.chain_implied_vol`
  的 `converged` 判据对 NaN 天然为 False,故 `invertible` 结果不变(reconcile 测试全绿,数值未动)。
- `implied_vol` 去掉已无意义的 `n_iter` / `sigma0` 形参;`chain_implied_vol` 同步去掉 `n_iter`
  (此前无任何调用点传过非默认值)。
- 新增 `[options]` 可选 extra(`vollib>=1.0.11`,纯 Python ~1MB,依赖的 numpy/scipy 已在核心),
  lazy-import,缺失时抛指向 `uv sync --extra options` 的 `RuntimeError`(同 cvxpy `[opt]` 惯例)。
  **CI 装这个 extra**——IV 反解在 crypto options book 的主路径上,不装会让 ~15 个 reconcile 契约测试
  静默跳过;本地不装 extra 时相关测试 `importorskip` 干净跳过。
- **未动**:`black_scholes_greeks` 保留手写闭式实现——它是向量化的、已被解析恒等式测死,而 vollib 的
  greeks 只有标量接口,折进去是无缺陷可修的性能倒退。

## 2026-07-27 · Alpaca 补上 `acknowledge` / `open_orders`——真账户探测抓出的重复下单风险 (qs-lve, #548)

**修复**
- `AlpacaBroker.open_orders()` 此前**继承 base 的空默认**:真账户探测发现,盘前提交的限价单在
  venue 侧停在 `accepted` 状态,而这里返回空列表——**单子活着却看不见**。boot-reconcile(qs-lve.3)
  正是拿这个集合与本地 TradeDB 对差后才放行第一个 tick,所以「venue 挂着我们查不到」就是实盘
  **重复下单**的成因(真钱风险)。改为向 venue 查询 `QueryOrderStatus.OPEN`(覆盖
  new/accepted/partially_filled),而不是本地过滤后自欺。
- `AlpacaBroker.acknowledge()` 此前直接抛 `NotImplementedError`:挂单在 venue 的时钟上成交,
  不轮询状态,live loop 根本闭不上环。改为 `get_order_by_id` 回读。
- 两条读路径与 `submit` **共用 `_ALPACA_STATUS_MAP`**,避免同一状态在两处被解释成两个含义;
  symbol 反解抽出 `_from_alpaca_symbol`,与 `positions()` 共用同一条启发式。

**诚实划界**:这两个洞 **hermetic 测试抓不到**——本地从没向 venue 问过任何问题,是拿真 paper
账户探测才暴露的。补的两条测试把症状钉死(`accepted` 必须出现在 `open_orders`、`acknowledge`
必须回读到 filled 明细),并在真账户上端到端验过一轮:submit → acknowledge(`open`)→
open_orders 可见 → cancel → acknowledge(`canceled`),账户复原为 0 挂单。

## 2026-07-27 · TradingNode 组装:无凭据闭合 ADR-0008 的 sandbox 层 (qs-lve.17, #547)

**新增**
- `quant.execution.trading_node`:`build_sandbox_node_config` / `build_sandbox_node` —— 把策略装进
  **真正的 Nautilus live `TradingNode`**(1.221),执行端用 Nautilus 自带的 **credential-free**
  `SandboxExecutionClient`(节点内模拟撮合)。ADR-0008 gating checklist 里「sandbox socket 实测」
  这一项此前因 qs-lve.7 spike 无凭据而空缺,**sandbox 层现在无需任何 API key 即可 build 到 READY**。
- **诚实划界**(写进模块 docstring 与测试):本层证明的是**节点组装**——config 合法、factory 解析、
  strategy 到达 trader、节点 build 成功。把 DATA client 指向真实交易所 socket 仍需 testnet 凭据,
  **该部分在票上保持 open**,不悄悄宣布完成。
- **venue adapter 分叉刻意不在此处定案**:Nautilus 自带 okx/binance/bybit/IB/polymarket 适配器,与
  我们的 `BaseBroker` 实现重叠。「包 BaseBroker 做 ExecutionClient」(单执行缝、自维护 venue 代码)
  vs「用 Nautilus 原生适配器」(复用、但**两条执行路径可能静默分叉**——正是 `verify_parity` 要抓的
  危险)——两者都需要 live 凭据才能验证,现在定就是**没有证据的猜测冒充架构**。
- venue 必须显式命名(空值 `ValueError`):静默默认会让节点对着没人选的 venue 报价成交,而 venue
  身份决定合约解析/费率/OMS 语义。

4 条测试(nautilus 缺失时 skip):config 合法 · **无凭据** · 节点 build 且 strategy 已注册 ·
未知 venue 被拒。ruff/mypy(437)/lint-imports(6 契约)绿。

## 2026-07-27 · cadence 轴:频率阶梯(日→分→秒→tick)进 config,驱动引擎路径+年化+session (qs-lve.12, #534)

**新增**
- `quant.core.cadence`:`Cadence`(`daily`/`minute`/`second`/`tick`,含解析、别名、**按阶梯排序**
  ——拒绝与裸字符串比较,免得继承自 `str` 的字典序碰巧「看着对」)+ `EnginePath` +
  `CadencePlan.resolve(market, cadence=)`。**一个配置字段同时定死三件事**:live 引擎路径、
  回测年化因子、session 边界——它们因此不可能各自漂移。详见
  [13 · 实盘 & event-driven §4](architecture/live-and-event-driven.md)。
- **config 轴**:`config/markets/<market>.yaml` 增顶层 `cadence:`(六个 market 全部显式写
  `daily` + `config/markets/resolved/` 快照同步);`BookSpec.cadence` 可覆盖。
  **优先级:`BookSpec.cadence` > market yaml > `daily`**;非法档位在构造/校验期就炸。
- `quant.core.clock.trading_minutes_per_year`:数日历的**真实可交易分钟**(含午休、含半日市)。
  XNYS 2024 = **97 740**(不是 `365*24*60=525 600`,也不是名义 `390*252=98 280`——三个 13:00 半日);
  XSHG = 242x240 = **58 080**(午休被扣掉);24x7 = **525 600**;24x5 = **362 880**。
- `compute_metrics(equity, cadence=, market=)`:年化因子从市场真实日历导出,取代裸 `252`。
- 测试:**99 例**——`tests/core/test_cadence.py`(54)、`tests/core/test_cadence_config.py`(20,schema/resolved 快照)、
  `tests/backtest/test_metrics_cadence.py`(13,**日频逐位回归钉子**)、`tests/papertrack/test_cadence_book.py`(12)
  (e2e:分钟 book → `time_bars` → `Strategy.on_bar` 事件路径;日频 book → `run_track` reconcile-tick)。

**变更**
- `quant.core.clock.bars_per_year` 日内档改走 `trading_minutes_per_year`(原实现按
  `session_close - session_open` 取一根「代表性 session」,**吞掉午休**:XSHG `1m` 从 79 860 →
  **58 080**,原值高估 37.5%、把年化 Sharpe 吹高 ~17%;XNYS `1m` 98 280 → 97 740,`1h` 1638 → 1629)。
  `1d` 档与 24x7 全部档位数值不变;src 内唯一消费者是 24x7 研究脚本,因此**无既有净值/指标位移**。
  同时删掉被取代的私有 `_equity_session_minutes`。
- `papertrack.track.periods_per_year_for`:非 daily 的 `BookSpec` 直接 `NotImplementedError`
  ——用日历年化一条分钟 book 会把 Sharpe 悄悄吹 ~20x。日内重放是 `qs-lve.13`。
- **日频行为零回归**:`daily` 委托既有 `daily_periods_per_year`;`compute_metrics()` 不传参
  仍是 `DEFAULT_PERIODS_PER_YEAR = 252`,与显式 `252` **逐位(`float.hex()`)相同**,有测试钉住。
- cadence 词表(合法档位+别名)落在 `quant.config_markets`(schema 模块)、行为落在
  `quant.core.cadence`——反向会闭合 `core → config → config_markets` 导入环(import-linter 闸)。

**诚实边界**
- **`tick` 档没有年化因子**:tick 到达不规则,「每年多少 tick」是行情带属性不是日历属性,
  `periods_per_year` 直接抛 `CadenceAnnualizationError`,`CadencePlan.periods_per_year` 记 `None`
  (「不存在诚实因子」),不是 0、不是猜。日内 cadence 落在无法解析的日历上同样 raise。
- 本票**只解析决策**,不重写 `LiveEngine`/`LiveHeartbeat`;真正把 `plan.engine_path` 接到
  Nautilus `TradingNode` 是 `qs-lve.17`,首条日内 book 跑到 paper 是 `qs-lve.13`。六个 market
  今天**全是 `daily`**——有测试钉住这个「现状声明」。

## 2026-07-27 · batch↔event parity 验证器:静默分叉变成部署前的大声失败 (qs-lve.13, #544)

**新增**
- `quant.strategy.event_window`:`EventWindowStrategy`(用有界滚动窗把批量策略逐 bar 驱动)
  + **`verify_parity(strategy, bars, window) -> ParityReport`**。
- **它刻意不承诺 parity,而是为具体的 (策略, 窗口) 在真实 bar 上*证明或证伪*它**。v0.6
  event-driven 重写的全部承诺是「**上线交易的策略 = 过闸的那个策略**」,而破坏它是**静默的**:
  不报错,回测只是悄悄不再描述在交易的那个 book。
- **TDD 过程中被自己的测试打脸(值得记)**:最初的适配器「滚动窗重跑 signals()」看似能保证
  parity,首轮测试还全绿——但那份 fixture 上策略**一个信号都没触发**,断言全是 `False == False`
  的空洞比较。换成真会触发的数据后,**立刻在 bar 53 抓到真分叉**:`BBReversion` 用 `ffill` 把
  持仓状态跨全历史前推、又用 `max_hold` 数持有 bar 数,**记忆长于任何固定窗口**,50 根窗口
  重现不了窗口之前种下的状态。于是设计从「假装能保证」改成「能证明就证明,不能就大声拒绝」。
- `ParityReport.informative` 把「这次比较有没有意义」摆上台面(批量路径一个信号都没发时,
  agreement 是空洞的),免得下一个人重犯同样的空洞测试。

5 条 hermetic 测试:窗口纯策略**证明** parity;路径依赖策略**被抓到**(不是静默错);预热不
乱答;窗口有界(常驻进程不泄漏)。ruff/mypy(426)绿。

## 2026-07-27 · 常驻实时持仓/PnL + reconcile→ledger 自动告警 (qs-lve.14, #533)

**新增**
- `quant.execution.positions`:`PositionKeeper` 把 `LiveEngine`/`TradeDB` 的成交按
  **平均成本**增量折进常驻持仓(部分平仓不动均价、反手先了结再按成交价重开),以
  `fill_id`(venue id → `client_id`,qs-lve.5 幂等键)去重——崩溃重放/重复 venue 消息
  **不重复计数**。
- `mark_to_market`:已实现/未实现拆分 + 多币种。**缺 mark 不是 0、陈旧 mark 不是 mark**
  ——`missing_mark`/`stale_mark`/`undated_mark`/`bad_mark` 一律报 `unmarkable`,该腿
  未实现 PnL 与账面总额均为 `None`,绝不按成本充数;跨币种必须经注入的 FX 才聚合,
  缺汇率进 `missing_fx` 并**拒绝**给报告币种总额(可 `raise_if_incomplete()` 硬报错),
  永不默认 1.0。
- `LivePositionMonitor.reconcile`:内部账 vs broker `positions()`/`account()` 的常驻对账,
  产出**带类型**的 `ReconcileReport`(`BreakKind` = quantity / price / unknown_position /
  pnl / unmarkable / missing_fx),不是 bool。阈值是显式 `ReconcileTolerance`
  (`qty_abs` 与 `boot_reconcile._QTY_TOL` 同源,不另立一套「相等」)。
- **对账结果常态落 ledger**:复用 `quant.experiment.ledger.record` 写进独立 root
  `research/ops/reconcile_ledger`(不与研究判决同表),**clean 也写**——没有偏差是证据
  而非沉默;这正是 `qs-av1` 缺的 live/paper reconcile→ledger 闭环。超阈值经既有
  `NotificationManager` 发 `live_reconcile` 告警(clean 默认静默,`notify_clean=` 可开)。
- 成交费按 `cost_model.resolve_fee_bps` **同一条缝**(qs-6b3)折进 realized(`fees` /
  `gross_realized_pnl` 分列),小资金不放宽成本。
- 测试:`tests/execution/test_positions.py`(均价折叠/反手/幂等重放/缺 mark/陈旧 mark/
  多币种与缺 FX/每类 break/clean+break 双写 ledger/阈值内不告警)+
  `tests/execution/test_positions_e2e.py`(paper broker → `LiveHeartbeat` → keeper →
  对账 → ledger + 告警,含"未经引擎直达 venue 的孤儿成交"破口)。

**变更**
- [13 · 实盘 & event-driven 引擎](architecture/live-and-event-driven.md) §2.5/§2.6 打分
  按本次落地更新(实时持仓、每 tick MtM、多币种、幂等重放)。

## 2026-07-26 · 实时行情 feed handler:L1 订阅 + 归一 + gap 检测 + 重连 (qs-lve.10, #532)

**新增**
- `quant.data.feed`:实时 L1 行情缝。`LiveFeed` ABC(与 `TickLobSource` **并列**的 typed
  family,非 SoT、不进 `_SOURCE_BUILDERS`)+ `FeedTransport`(唯一 vendor-specific 的一层)
  + `ReconnectingFeed`(纪律 + staleness + 有界退避重订阅)。详见
  [13 · 实盘 & event-driven §5.1](architecture/live-and-event-driven.md)。
- 归一事件族 `TradeTick`/`QuoteTick`:字段与 `quant.data.tick.base` 的 `TICK_COLS`/`LOB_COLS`
  **1:1**,`trades_to_frame`/`quotes_to_frame` 直出规范帧——**不另起第二套 schema**。
  venue 时间(`ts`)与本地接收时间(`recv_ts`)分开保存,`skew_sec` 可观测;录制回放没有本地
  时钟就写 `None`,不伪造。
- `FeedSequencer`:每 symbol 单调非降时间戳;乱序/重复 **丢弃且发 `DroppedEvent` 记录**
  (不重排——live 没有未来缓冲);`FeedGap(sequence|stale|disconnect|reconnect)` 是**流内
  一等记录**而非 log 行,`.14`/`.15` 可直接消费;**绝不跨 gap 插值**。
- `BackoffPolicy`:有界指数退避 + jitter(`rand`/`sleep` 可注入 → 确定性);重连后发**显式
  reconnect gap marker**(断线期间的消息就是丢了,**不声称连续性**);预算耗尽抛
  `FeedUnrecoverableError`,不假装还活着。
- `ReplayFeed` / `ReplayTransport`:确定性 `LiveFeed`,吃事件带或录制的 `TICK_COLS`/`LOB_COLS`
  帧,可脚本化断线。**一等交付物**——`qs-lve.13`/`.17` 无 creds 的 hermetic driver。
- `FeedMarks` + `pump_marks`:live marks 视图,`marks_fn()` 直接塞
  `LiveHeartbeat.run(marks_fn=…)`。**stale / gapped / skewed 一律拒服务**:`marks()` 省略
  (`LiveEngine` 记 `skipped` → 不动作),`marks_strict()` 抛 `StaleMarkError` 点名。
- 测试 `tests/data/feed/`(61 例,零网络):归一往返、乱序/重复、staleness gap、sequence gap、
  disconnect→退避→重订阅→gap marker、stale mark 拒服务,以及 e2e
  `ReplayFeed → FeedMarks → LiveHeartbeat.run_once → PaperBroker → TradeDB`。

**变更**
- `docs/architecture/live-and-event-driven.md` §2.1 打分表 + §1 现状据实更新(三行 feed 相关
  能力从 ❌/🟡 改为已落地**纪律层**),新增 §5.1;`docs/reference/capabilities.md` 新增
  `data.feed` 行。

**未验证(需 creds + 网络,归 `qs-lve.17`)**:仓内**没有** vendor transport——真实 venue 的
wire format / `seq` 语义 / heartbeat-ping 帧 / 真实网络分区下的重连行为一概未验。本 PR 只证明
**纪律层**正确,不证明**某家 venue 的适配**正确。

## 2026-07-26 · sell-vol paper-forward 环:真实链快照上的第一份执行记录 (qs-y1na, #542)

**新增**
- `quant.papertrack.sellvol_forward.replay_forward`:把累积的 Deribit 链快照**确定性重放**过
  `PaperOptionsBroker` —— 结算到期 → 灌真实 bid/ask 报价 → 空仓则选跨式下单 → 记账。
  **为什么是 paper-forward 而非回测**:可交易结构(卖 ATM 跨式+对冲)不是被闸过的方差 carry,
  而关掉那个 gap 需要**我们没有的链历史**(Deribit 只给当前链,cron 每日两次前向累积,~4 快照/天
  要几个月才够回测深度)。与其空等,不如**从第一天起就让真实结构跑过真实 broker**,让执行记录
  (真实价差下的成交、真实占用的保证金、真实的到期结算)现在就开始累积。
- **确定性重放,不是增量状态**:每次运行从全部快照重建,没有可变仓位文件会漂移或损坏——与 ledger
  同一个写模型/读模型划分(ADR-0004):快照是不可变事件日志,本 track 是派生投影,重跑必须逐位复现。
- **无法交易的日子记录原因而非跳过**——静默省略 no-trade 日会让记录读起来像持续参与。

**实测(fornax 真实 4 天快照,首份记录)**:07-23 开 66000 行权价 8 天跨式,权益 99,878
(**−122 = 真实半价差的即时代价**),4 天后 100,190,保证金占用 22.6%。**样本量 1、未平仓——
除了"管道是通的"什么都不能推断**;它的价值在于此后每天自动增长。

6 条 hermetic 测试(合成 store):开仓→持有、no-trade 留痕、**重放确定性**、缺币种不崩、
持久化 round-trip 幂等、首跑前读空。

**每日自动化**:`scripts/sellvol_forward_track.py` + fornax cron `0 9 * * *`(在 08:30 抓链之后)。
track 落 `$QUANT_PAPERTRACK`(默认 `~/.quant/papertrack`)——**仓外**,与主账 ledger 同一理由
(ADR-0009):CI checkout 的 `git clean` 删不掉;日志同样写仓外。**这份记录不是 ledger 行**:
ledger 记**闸的判决**,这里记 **paper book 实际做了什么**;混为一谈会让一条实盘记录冒充过闸——
而这个 pod 并没有过闸。流水线:07:50/08:30 抓链 → 09:00 重放记账。

## 2026-07-26 · sell-vol 成本校准 + 回测入口 & 期权栈贯穿 e2e(qs-cob4 / qs-cob0..3, #543)

**新增**
- `quant.alpha.deribit_variance`:Deribit 期权链 → 既有 variance-harvest 模拟器的**薄适配层**。
  **不是第二个模拟器**——`cn_option_variance.simulate_variance_harvest` 已在跑因果日频、带交易所
  保证金/换月/按价内外缩放价差/ruin 上报的 delta 对冲卖方 book;本模块只编码三个场馆事实:
  ①**权利金是币本位**(0.0038 BTC 的 put 是 $248 不是 $0.0038,搞错会让卖方看起来一分收不到);
  ②Deribit 保证金 `premium + max(15% − OTM/underlying, 10%) × underlying`,正好套现有 `MarginRule`
  形状(floor 按 spot、无现金担保上限);③合约乘数 1 币,**读场馆字段不假设**。
- `measure_spread_tier`:成本档**从真实 bid/ask 拟合**(ATM / max / 价内外斜率),不硬编码。只计
  双边报价——**缺 bid 是「没有报价」不是「零价差」**,把那些行算进去会压低估计,而那个方向恰好是
  **美化卖方**的方向。这补上了 #541 `strategy/sell_vol.py` 里 `max_half_spread_pct` 阈值的实测来源。
- `research/crypto_straddle_hedge_e2e.py`:在真实累积链上跑,深度不足时**报 DATA-BLOCKED 而非判决**。
- `tests/integration/test_crypto_options_chain_to_broker_e2e.py`:卖方栈各件分散在 #492/#477/#536/
  #537/#540 合入、各自都绿;v0.5 book-drill 的教训是**各自绿的闸合起来仍可能是死的**,所以本测试把
  **一张真实链快照**顺序走完五道缝:厂商 payload → 规范链 → 合约名语法 → Black-76 greeks →
  `crypto.option` MarketStructure → `PaperOptionsBroker` 下单 + 到期结算。fixture 是**从实盘场馆抓取
  的逐字 payload**(同 `tests/fixtures/polymarket` 惯例),CI 无网络无 fornax 也能跑。
- 钉住一条不显然的真实性质:**卖 ATM 跨式在建仓瞬间不是 delta 中性的**。挂牌行权价离散,最近的那个
  偏离 spot,临近到期时这点偏离把 delta 劈开(真实切片 call +0.27 / put −0.73,净 **−0.47**,而行权价
  只高于 spot 0.35%)。**不做对冲的卖方 book 跑的是方向性头寸,不是波动率头寸。**
- fornax 深度校验:全部累积快照 **12,346 个真实合约,合约名 100% 解析,greeks 全部合规**。

**当前判决(qs-cob4):DATA-BLOCKED,既非 PASS 也非 REJECT** —— 模拟器需 ≥60 个日期观测,前向档案
只有 4 天(07-23 起 cron 累积)。4 天平静样本不得包装成结论。

## 2026-07-26 · sell-vol 可交易结构:链快照 → 卖 ATM 跨式 + delta 对冲单 (qs-y1na, #541)

**新增**
- `quant.strategy.sell_vol`:把期权链快照变成**可下单的**空头跨式 + 对冲单。`select_straddle`
  选目标到期附近、**两腿都存在**的最接近 ATM 行权价;`straddle_orders` 发两条 SELL 期权单 +
  中和净 delta 的 perp 单(**对冲在策略侧,绝不进 broker**——设计 spec 明确)。
- **这刻意不是 `crypto_sellvol_gate_e2e` 闸的那个方差 carry**:真正的方差互换复制需要整条行权价
  strip,而实测短到期 5-15% 价外翼部半价差 **~36 vol 点**(ATM 仅 ~1.2)——翼部买不起,能卖的只有
  近 ATM 跨式,那是**路径依赖的另一种赌注**。本模块的存在就是把这个 gap **显式化而非糊过去**。
- **不实现 `Strategy` ABC**:那个契约是 `signals(bars) -> Signal`(bar 面板上的多空布尔),而期权
  book 选的是**合约**(哪个行权价/到期)并给**对冲**定量,套进 bar-panel 接口是穿戏服。难且值得测的
  部分(选约 + 对冲定量)在这里是链快照的**纯函数**,接 broker 是调用点的薄胶水。
- **返回 None 是真实结果不是失败**:空链、目标窗口内无到期、缺一腿、或报价宽于阈值时不交易——
  一个总能产出东西的选择器会**制造交易所根本不会给的成交**。dust 对冲单直接丢弃(付整个价差却
  推不动任何东西)。

7 条 hermetic 测试钉住上述语义;全套件 3644 passed,ruff/mypy(424)/lint-imports(6 契约)绿。

## 2026-07-26 · `crypto.option` 期权订单路径:paper-first 的保证金/到期/点差 broker(qs-cob3,#540)

**新增**
- `quant.broker.paper_options.PaperOptionsBroker`:`crypto.option.*` 的**执行路线**,
  完全 hermetic(无场馆、无网络、无 key)。这条线现在就落地的理由很实在——可交易的结构
  (卖 ATM straddle + delta 对冲)**不是**被回测的那个结构(variance carry),补上这个缺口
  需要我们还没有的期权链**历史**(目前只有约 4 天、正在向前累积)。所以先把执行路线建好、
  让链继续累积,pod 可以先在 paper 上跑,而不必等一个当下不可能存在的回测。
  它建模了现货 paper broker 结构上会搞错的三件事:
  (1) **空头占保证金**——`trading.short_margin_pct` × 标的名义 + 当前 mark 负债(对齐 Deribit
  schedule 里的 `+ mark_price` 项);卡住卖方 book 规模的是抵押品,不是现金,
  `margin_used()` / `free_collateral()` 把这个数摆到台面上;
  (2) **合约会死**——到期按标的指数现金结算(多头收 intrinsic、空头被指派付出),
  头寸不会静默留存,过期合约的新单与挂单一律拒绝/撤销;
  (3) **盘口是宽的**——买卖价双边报价是一等公民,taker 买吃 ask、卖砸 bid,挂单要等**真实
  对手价**穿过限价才成交(比 mid-touch 严格)。链上实测:卖方真正会碰的合约(<10d、ATM±5%)
  中位半价差 **1.20 vol points**、p75 ≈ 27(研究总账 2026-07-26)——比现货 12 bps 高一个量级。
  另加一条粗粒度的**强平 gap-through**:权益跌破维持保证金时把空头一次性买回,成交价穿过
  报价 `gap_through_pct`(默认 20%),现金/权益允许转负——爆掉的账户必须显示为爆掉。
- `BaseBroker.margin_used()`(默认 `0.0`):ABC 上的**同一个问句**,现金/现货场馆恒为 0,
  被保证金约束的场馆(写出的期权、期货空头)覆写。刻意加在四缝之一上,而不是另起一个平行的
  期权 broker 接口。
- 测试 `tests/broker/test_broker_options_paper.py`(26 条,镜像 `test_broker_paper.py` 的
  adapter-contract 写法):路由派发、币本位 premium ↔ 结算币换算、点差与手续费的往返损耗、
  保证金封顶 book 规模、0.1 张手数底线、到期指派/作废、强平穿价、限价单生命周期与 tick 对齐。

**变更**
- `quant.execution.broker_factory.resolve_brokers`:`paper` 模式下 `crypto.option` 返回
  `PaperOptionsBroker` 而不是现金 `PaperBroker`(后者会把写出的期权当成「永不到期的免费负敞口」);
  `sandbox` / `live` 仍然硬拒——Deribit 实盘 adapter 尚未存在,绝不静默回落到 paper。

**已知简化(一律取保守方向,只会多收不会少收)**:保证金用 ATM 档 15% 平摊、不做 Deribit 的
OTM 递减与 portfolio margin 抵扣(即我们允许卖的 premium **比 Deribit 更少**);手续费按标的
名义 3 bps、**不实现** 12.5% premium 上限(只会多收);结算价取最后一次已知指数,而非 Deribit
到期前 30 分钟均价;**delta 对冲腿的 funding 完全不在这里**——那是 `crypto.perp` 的单子,按 spec
对冲是 `Strategy` 而非 broker 特判,只看这个 broker 的 P&L 等于在看一个没对冲的 book。
设计见 spec `docs/superpowers/specs/2026-07-22-crypto-options-book-design.md` Phase 3。

---

## 2026-07-26 · `crypto.option` 市场注册 + `MarketStructure` 期权模式(qs-cob0,#536)

## 2026-07-26 · 期权定价核对账 Deribit 自家 mark_iv (qs-y1na.3 / qs-cob2, #537)

**新增**
- `quant.data.options.reconcile`:把 `black_scholes` 定价核与 **Deribit 自己公布的 `mark_iv`**
  对账——从 `mark_price` 用 Black-76(forward 作 spot、`r=0`、ACT/365)反解 IV,与厂商值逐 strike
  比较,报 median / p95 / max|Δ|(vol 点)+ greeks 恒等式(delta ∈ [-1,1]、vega ≥ 0)。
  这是 book 建在定价核上**之前**的可信性闸:`reconcile_chain_iv(chain)` 一帧进、一个
  `ChainReconcileReport`(`Severity` + message + 分布 + 结构化 `IvDivergence` findings)出。
- **诚实口径写进模块**:Deribit 报价落在 `tick_size` 网格上,远翼/临到期合约**一个 tick 就值几十个
  vol 点**——所以报告同时给「无条件分布」与「可分辨子集」(一 tick < 0.5 vol 点)的分布,判决取后者
  并把前者原样列出(归因,不是隐藏);穿越无套利边界(mark 低于内在值)的合约标 **不可反解**、剔除
  而非拿 clip 值硬比。
- **真数据实测**(fornax `raw/deribit_options`,2026-07-23…26 共 16 个快照;链是前向累积,**没有历史**):
  BTC 6918 行 / 6512 可反解 / 4058 可分辨 → median **0.0042** vol 点、p95 **0.114**、max **1.81**;
  ETH 5428 / 5169 / 3130 → median **0.0040**、p95 **0.117**、max **1.32**;两边 greeks 恒等式
  **零违反**,verdict **OK**。无条件 p95 3.01(BTC)/ 1.88(ETH)、max 251/259 全部来自到期前几分钟与
  远翼的报价量化,非模型偏差(中位有符号差 +0.0005 / +0.0002,无系统性偏移)。
- 测试 `tests/data/test_options_reconcile.py`(14 例,**全 hermetic**:合成链、错 `mark_iv` → 结构化
  finding、系统性偏移 → FAIL、量化远翼 → 报告但不判、穿越内在值 → 剔除、空链 → WARN 不抛)。

**修复**
- `quant.data.options.black_scholes.implied_vol`:零 vega 步长改用 `np.divide(..., where=)`,
  原 `np.where` 仍会先算 0 除并在每个远翼合约上刷 RuntimeWarning。

## 2026-07-26 · `crypto.option` 市场注册 + `MarketStructure` 期权模式(qs-cob0,#536)

**新增**
- `config/markets/crypto_option.yaml`:期权 book 终于能和其它市场走**同一套闸门**——
  `market_config("crypto.option")` / `instrument_spec` / `FeeSpec` / `cost_profile` /
  `run_experiment(market=...)` 的 365 天年化全部直接可用,不需要任何特判分支。
  结构约束照 Deribit 实盘写死且**不因小资金放宽**:1 张合约 = 1 个标的币(币本位计价)、
  最小下单 0.1 张、最小变动价位 0.0005 BTC、卖方初始保证金 15%(标的名义)。
  数据源先指 `raw`(off-fornax 抛 `RawUnavailableError`,同 `crypto.spot`,绝不静默回落);
  真正的链数据走 #492 的 `raw/deribit_options/`。
- `quant.core.market_structure.InstrumentKind`:市场结构层的**第二根轴**——`TradeMode` 说
  「往哪个方向做」,`InstrumentKind` 说「做的是什么东西」。`linear`(现货/永续/股票/外汇)
  是隐式默认,行为一字未变;`option` 记录期权与线性品种**结构上**的三点不同:
  (1) 卖出无需融券——期权空头是**写出**一张合约,没有 locate 没有借券费,所以
  `short_requires_borrow` 对期权是 False、对 `us.stock` 是 True(A 股压根不能空);
  (2) 按张计量(`contract_size`);(3) 空头占保证金(`short_margin_pct`)。
  由此 `trade_mode_gate` 对一个纯卖权 book 判 **OK**,而同样的权重在 `cn.stock` 依旧 FAIL——
  卖 premium 是期权 book 的基本盘,不该被当成 A 股式的不可实现空头毙掉。
- `MarketStructure.short_margin(weights)`:空头腿锁定的初始保证金(占 NAV 比例)。市场没在
  yaml 里声明 `short_margin_pct` 就**抛错而不是返回 0.0**——静默的 0 会被读成「保证金免费」,
  而这恰恰是裸卖波动率诊断(研究总账 2026-07-22,~2.6 naked Sharpe)最不能忽略的约束:
  真正卡住小资金卖方 book 规模的是保证金,不是手续费。
- `enforce_contract_life(weights, expiry, listed=...)`:按合约名把**到期后**和**挂牌前**的
  权重归零(与 `enforce_t_plus_1_intraday` 同一种「面板级结构规则」写法)。这堵住期权面板
  两种常规闸门抓不到的作弊:持有已到期合约(列不再变动 = 白送仓位),以及持有当时还没挂牌的
  行权价(PIT 前视)。到期日当天仍可交易(Deribit 当日 08:00 UTC 结算)。
- 测试 `tests/core/test_market_structure.py` 新增九条 tests-as-spec(yaml 载入、期权 vs
  A 股/美股的融券三态、卖权 book 过 `trade_mode_gate`、保证金随空头 gross 缩放、无 schedule
  必须抛错、线性市场默认值不变、到期/挂牌门);`tests/core/test_config.py` 的
  resolved↔accessor 交叉核对同步覆盖三个新字段,防止 yaml 与代码默认值悄悄漂移。

**变更**
- `quant.config_markets.TradingConfig` 增 `instrument_kind` / `contract_size` /
  `short_margin_pct` 三个字段(schema 仍 `extra="forbid"`),`config/markets/resolved/*.yaml`
  全量重生成——已有六个市场解析出 `linear` / `1.0` / `null`,行为等价。

设计见 spec `docs/superpowers/specs/2026-07-22-crypto-options-book-design.md` Phase 0。期权
book 距离「可交易」仍差 broker 期权订单路径(qs-cob3)与双闸,本条**只记基础设施**。

---

## 2026-07-26 · sell-vol 摩擦闸:VRP 扣掉真实卖方成本后是刀刃 (qs-y1na.5, #538)

**新增**
- `quant.macro.indicators.net_variance_carry`:给裸卖变异 carry charge **卖方真实摩擦**。期权买卖
  价差按 **vol 点**报价,所以成本落在实际卖出的**隐含水平**上(`(iv - haircut)²`),而非事后从 PnL
  里减——权利金是波动率的**二次**函数,这个区别咬得很深。另有独立的 `hedge_drag_bps`(对冲滑点/
  保证金,刻意与价差分开,不许藏在一起);haircut 超过报价时 clamp 到零(不能卖负方差)。
- `research/crypto_sellvol_gate_e2e.py`:sell-vol pod 的研究闸。**不走 `run_experiment`**——变异
  carry 不是横截面权重 book,硬塞进权重 harness 是给它穿戏服;序列级的 `honesty_report`
  (Lo-Sharpe/PSR/MinTRL/Harvey-Liu)+ 强制基准相对的 `strategy_tearsheet` 才是对的闸,
  n_trials = 扫描规模(扫描本身就是搜索)。

**研究结论(详见 research-log)**:BTC+DVOL 1952 天扫描——裸上界 2.63 → 现实点(6 vol 点)
**0.76 且勉强显著** → 7.5 点即**不显著**。决定性成本不是买卖价差而是**期限结构错配**:DVOL 是
30 天指数却给 1 天方差定价,实测链快照 ~1-3d IV 比 ~30d **低 4.5 个 vol 点**(比典型价差还大)。
两条诚实边界写进脚本与总账:**beta≈0 不是正交性**(carry 是基准的二次函数,线性 beta 对短 gamma
结构性失明);报的 MaxDD 依赖所述波动目标。**定性:knife-edge lead,非 confirmed pod。**

## 2026-07-26 · 主账 ledger 移出 worktree,git 只留派生快照 (qs-ldg, ADR-0009, #535)

**变更**
- **`quant.experiment.ledger.LedgerRoot`**:把「写哪本账」变成类型。`canonical()`(`$QUANT_LEDGER`,
  默认 `~/.quant/ledger`,**仓外**、同机所有 worktree/session 共享、`git clean` 清不掉)vs
  `scratch(path)`(一次性沙盒);裸 `Path` 一律按沙盒处理(保守方向),每行盖 `ledger_scope`。
  **写模型一字不改**(ADR-0004:不可变 parquet-per-run + 原子 rename = 无锁并行写)。
- **never-lenient 跨账读(正确性修复)**:`family_history` 在沙盒 root 上**同时读主账**——换个
  ledger root 永远买不到更便宜的 DSR 罚。此前 `ledger_root` 是自由 `Path`(219 个调用点),run
  可静默落在主账外,而累计计费**派生自**主账历史 → **DSR 静默少记**(qs-ctdi 那类灾难从存储拓扑
  钻进来)。反向(沙盒搜索计入未来)必须显式 `promote_scratch`(幂等,不重复计)。
- **git 里只留派生单文件快照** `research/ledger_snapshot.parquet`(374 行 → 45 KB,替代 374 个
  提交的 parquet),供**云端只读消费者**(web scoreboard/factor-catalog、docs 构建——那里没有 `~/`)
  读;`readable_ledger()` 一处 seam 解析「主账 → 快照 → legacy」。与 beads 的
  `tickets.jsonl` 镜像**同构**(dolt=SoT,git 镜像给云端)。
- 脚本:`scripts/migrate_ledger.py`(**可回滚**:只复制 + `git rm --cached`,不删盘)、
  `scripts/refresh_ledger_mirror.py`(发布前刷新)。

**修复**
- `tests/conftest.py` autouse fixture 把 `$QUANT_LEDGER` 指向 tmp——never-lenient 跨账读会让测试
  读到**开发者真实主账**(本地/CI 结论不一致)。能读家目录的测试套件本身就是 bug,顺手修掉。

实测:374 行迁入主账 + 快照生成 + legacy 出 git 索引(文件留盘);全套件 **3583 passed**;
ruff/mypy(421 文件)/docsgov 绿。设计见
`docs/superpowers/specs/2026-07-26-ledger-canonical-location-design.md` 与 ADR-0009。

## 2026-07-26 · 标准报告落 ledger:ts_* 列让报告可查询可排序 (#529)

**变更**
- `quant.experiment.harness.run_experiment`(qs-kuuy):把标准 Tearsheet 的数值字段**展平进 ledger 行**
  (`ts_beta` / `ts_alpha_ann` / `ts_information_ratio` / `ts_alpha_sharpe` / `ts_var_95` / `ts_cvar_95` /
  `ts_beta_dominated` …),镜像 `risk_*` / `trade_*` 惯例(schema-tolerant,老行读 NULL)。**报告标准化的
  最后一块**:此前 tearsheet 只活在 `res.detail`(内存),跨 run 不可查询/排序——scoreboard 因此只能按
  **绝对 Sharpe** 排名,而那可能大半是 beta。现在可直接按 **alpha**(`ts_alpha_sharpe` / `ts_alpha_ann`)
  排名与筛选。测试钉 ledger 行必带 ts_* 关键字段。

## 2026-07-26 · tick→bar 聚合(时间/tick/volume bar) (qs-lve.11, #528)

**新增**
- `quant.data.tick.aggregate`:`time_bars`(任意 pandas 频率,分/秒)/ `tick_bars`(每 N 笔)/
  `volume_bars`(累计成交量阈值,López de Prado 式信息等量抽样)。输出即**规范 bars 契约**
  (`[ts, open, high, low, close, volume]`,UTC,升序),左标签(`ts`=桶起点),与历史 bars 同 schema
  ——频率阶梯(日→分→秒→tick)因此不分裂成两套数据形状。
- **两条诚实规则(均有测试锁定)**:①`drop_partial=True`(默认)**不把未完成的桶当完整 bar 发出**
  ——时间桶未走完 / tick 或成交量阈值未达即扣住,这在 live 侧等价于防前视;②**不造合成 bar**
  ——无成交的区间不产生行,需要规整网格的下游自己 reindex(从而显式声明该假设)。
- 测试 `tests/data/test_tick_aggregate.py`(11 例:schema 契约、OHLCV 数值、秒级、跳空区间、
  partial 扣留、乱序输入、tick/volume 分桶与尾桶处理)。挂在既有 `data.tick` 非-SoT 缝上,
  不进默认 ingest。

## 2026-07-26 · Strategy ABC 事件回调 on_bar(event-native 实盘路径) (qs-lve.9, #528)

**新增**
- `Strategy.on_bar(bar) -> Signal | None`(默认 None,opt-in)+ `supports_events()`:event-driven
  实盘路径(Nautilus `signal_source='incremental'`;将来 `TradingNode` qs-lve.17)逐根调 `on_bar`,
  让**有状态**策略反应单根新 bar 而不重算全史;批 `signals()` 仍是研究/闸门路径,不受影响。实现两路的
  策略须保持一致——该一致性即 qs-lve.7 证的 backtest-live parity。
- `NautilusEngine` incremental 源:策略若 `supports_events()` 则优先走 `on_bar`,否则回退
  `signals(bars[:k+1])`(默认行为不变)。
- 测试:`tests/strategy/test_event_callbacks.py`(on_bar 逐根 == signals 批,hermetic)+
  `tests/backtest/test_nautilus_engine.py`(event-native 策略经引擎与其 signals 孪生逐笔+净值一致)。

## 2026-07-25 · manifest → run_batch 双闸批入口 (qs-pdt5, #523)

**新增**
- `quant.experiment.manifest_batch`:`recipes_to_book_candidates` + `run_manifest_batch`——
  声明式 `FactorRecipe` 池 → 分位 L/S `BookCandidate` → `run_batch`(诚实 `charge_batch`,
  方向搜索 x2)。无第二闸 API;无 DryRunReady。
- `research/run_dual_batch.py`:读 `research.strategies.REGISTRY` 跑双闸批(对称于单闸
  `run_manifest.py`)。US smoke:`QUANT_DATA_CACHE=… uv run python research/run_dual_batch.py
  --market us.stock --limit 5`。

## 2026-07-25 · overnight_etf 真成本双闸重裁:REJECT / 撤销 confirmed (qs-z2m8, #522)

**变更**
- `overnight_etf` 不再以 confirmed/promoted 自称:`papertrack.books` /
  `research/paper_track_overnight_etf.py` 注释改为 demoted 标本。
- 研究闸续记 family `overnight_anom_ts_etf`:`w40_aggressive` / `w40_central` 均
  REJECT(DSR, n_eff 146/148);执行闸 live Sharpe +0.40、mean_drift −2.09%/yr。
  脚本与收据:`research/overnight_etf_truecost_e2e.py` + ledger +
  `truecost_adjudication.txt`。详见 [研究总账](research-log.md)。

## 2026-07-25 · Confirmed → papertrack → incubation feed (qs-av1, #520)

**新增**
- `quant.papertrack.incubation_feed`:`register_confirmed` + `feed_incubation_from_papertrack`
  + `incubation_returns_for_confirmed`——双闸 `confirmed` 挂上 papertrack 后,按决策日切片
  equity 收益喂给 `incubation_gate` / `promote(incubation_returns=)`;`deployable` =
  confirmed AND incubation.passed。**不**发明 DryRunReady 第四密封(kuuy「dry-run-ready」=
  confirmed 已挂 papertrack 的运维态)。
- 调用方用 `incubation_returns_for_confirmed(out_root=…)` 拼进 `promote(incubation_returns=…)`(import-linter: experiment 不 import papertrack);scoreboard / ReportCard 露出 `deployable`;`book_decay_inputs_from_papertrack` 供 DecayMonitor 日巡接线。

## 2026-07-25 · screen_pool survivors → run_batch adapter (qs-7mm6, #519)

**新增**
- `quant.experiment.batch_adapt.survivors_to_candidates`：把 `screen_pool` 的 PASS 行映射为
  dual-gate `Candidate` / `BookCandidate`（`stack=book`）；`candidate_content_id` 保证同
  family/name/stack 幂等。
- `screen_then_batch`：薄消费者 = adapt → `run_batch`（诚实 batch DSR；无第二套闸、无
  `DryRunReady` seal）。`confirmed` ≠ `deployable`。Hermetic 测试
  `tests/experiment/test_survivors_to_candidates.py` /
  `test_run_batch_from_screen.py`。


## 2026-07-25 · import-linter 保护 battery mint seal (qs-kuuy.2, #518)

**新增**
- `quant.experiment._battery_seal` 承载 `_Seal` / `_SEAL`;`.importlinter` 契约
  `protect-battery-seal` 只允许 `quant.experiment.battery` 导入该模块。
- AST 守卫 + 反例测试证明非 battery importer 会破契约(符号级
  `from battery import _SEAL` 也拦)。`uv run lint-imports` 现为 6 契约全绿。

## 2026-07-25 · zoo battery ↔ run_queue(n_jobs=) + Prefect flow(qs-1xb)

**新增**

- `zoo_alphas` 源:Alpha101+GTJA191 `FactorSpec` → `AlphaDef(extra["library"])` ,经同一
  `run_queue` 过闸(不另起 API);`research/alpha_queue_run.py --sources zoo [--prefect]`。
- `quant.scheduler.flows.alpha_queue.alpha_queue_flow`:Prefect 包 `run_queue`(重试/可观测)。
- `compute_library(..., n_jobs=)` + `alpha_zoo_cn_full_e2e.py --n-jobs`(ensemble 特征并行)。

**变更**

- `run_queue` 并行 worker 用 `run_id` 命名空间 bundle 缓存,避免 loky 进程复用串台。

**验收**:hermetic 并行≡串行(verdict/Sharpe + feature panels);
`tests/alpha/test_zoo_queue.py` / `tests/scheduler/test_alpha_queue_flow.py`。
fornax 墙钟 ≈/N 待有 `~/workspace/zc/data_lake` 的主机实测。

(qs-1xb) #517


## 2026-07-25 · macro catalog 增 ETH 现货 + crypto VRP BTC/ETH 诊断 (qs-y1na.7, #513)

**新增**
- `quant.data.macro.catalog` 注册 `ETH` 现货价(`ETH-USD.CC` / Yahoo `ETH-USD`),与已有
  `DVOL_ETH` 配对;`scripts/seed_macro_data` 默认核把 `BTC`/`ETH` 纳入可 seed 集;committed
  baseline `market_data/macro/ETH.csv`(2017-11→今)。
- `research/crypto_vrp_e2e.py` / `crypto_vrp_harvest_e2e.py` 扩到 BTC+ETH:研究闸
  `family=crypto_vrp` 全 REJECT;报 BTC↔ETH 现货/策略/裸 carry 相关(分散价值弱)。详见
  [研究总账](research-log.md) 同日条目。

## 2026-07-25 · raw_news:EODHD 全文新闻读时视图 (qs-7xa3.1, #512)

**新增**
- `quant.data.raw.raw_news(code, …)`:schema-on-read `raw/eodhd/news/US/{code}.json`
  (`config/data_contracts/us_news.yaml`)→ 规范列 `ts/title/content/link/symbols/tags` +
  扁平 `polarity/neg/neu/pos`;缺失返 typed 空帧;link 去重(修订覆盖);share-class
  dot→dash 与 `raw_sentiments` 同缝。父票 qs-7xa3 fornax 落盘未完成时仍可合(fixture)。
- Hermetic 回归 `tests/data/test_raw_news.py`(mirror `test_raw_events` sentiments 契约)。

## 2026-07-24 · panel_phantom_move 宽 universe 感知:散点真事件不再误判 (qs-kuuy.5, #509)

**修复**
- `quant.data.quality.audit_panels` 的 `panel_phantom_move` 闸原对 **any 未 corroborate 的
  >50% 日移动 = FAIL**——该前提只对**大盘 basket**成立,对宽 survivorship-free universe
  系统性误判:`BroadUSUniverse`(1737 名)实测 179 个未 corroborate 的 >50% 移动**散在 156 个
  交易日**,全是真事件(CHWY/CRWD IPO 首日无 trailing 基线、2020-03 COVID 崩盘 trailing 量已抬高
  不到 3× median、DGAZ 3× 杠杆 ETN),无一是漏复权拆股。
- 现在 broad-universe-aware:(1)**IPO/短史豁免**——prior 交易日 < `_IPO_HISTORY_MIN`(5)的名字
  首移动无基线可核,豁免为 `panel_phantom_ipo_exempt` info,不再进 artifact 桶;(2)**散点 vs 聚集**
  ——`>= _BROAD_UNIVERSE_MIN`(50)名的宽 universe 仅在未 corroborate 移动**单日聚集**(≥ `max(5, 5%×N)`
  名同一日 = 系统性漏复权签名)或**占比过半**时才 FAIL,否则降级 `panel_phantom_scattered` WARN(真
  波动,保留)。小 basket(<50 名)保持 conservative any-move FAIL。真实漏复权检测**未削弱**:连续两个
  已成交日在**一只票**上的拆股跳变仍 FAIL(`test_phantom_split_move_is_flagged` 等回归照旧红)。
- 影响:宽篮子(#506 BroadUSUniverse)可走完整 `ohlcv_panels` 正门而不被误挡。回归见
  `tests/data/test_audit_panels.py`(散点/IPO 首日/聚集漏复权/连续拆股四组)。

## 2026-07-24 · tearsheet 接进 run_experiment:每个过闸策略强制产出标准报告 (#508)

**变更**
- `quant.experiment.harness.run_experiment`(qs-kuuy.6):把 `strategy_tearsheet`(#507)接成
  **pipeline 强制闸**——每个过闸实验现在必带标准化基准相对报告 `res.detail["tearsheet"]`
  (`Tearsheet.summary()` 全字段:收益/风险/绝对风险调整/**基准相对 beta·alpha·IR·alpha_sharpe**/
  诚实 `n_trials·n_obs`),再没有「只报绝对 Sharpe、含 beta 幻觉」的路径。基准复用
  `realized_beta_gate` 用的**同一 EW-市场 proxy**(`close.pct_change().mean(axis=1)`,横截面篮子
  等权;单标的 timing book 该均值即自身 buy-hold 回退),`n_trials` 取累计 DSR 计费的 `effective_trials`。
- `report_gate(ts)` 加进 gate 列表——**WARN-only**(`Severity.WARN/OK`,只 `Severity.FAIL` 阻断
  verdict),既有 PASS/REJECT 语义字节不变。tearsheet 计算包在防御性 `try/except`(基准算不出的 book
  形态优雅跳过、绝不 crash 实验,mirror 风险步的 passenger 约定)。细节见 `docs/changelog.md` #507 条。

## 2026-07-24 · 标准化策略报告(tearsheet):基准相对 by construction (#507)

**新增**
- `quant.experiment.tearsheet.Tearsheet` + `strategy_tearsheet(returns, *, benchmark, ...)`
  (qs-kuuy):**唯一标准化的策略报告**,对标 hedge-fund 惯例(GIPS 每策略必带基准;~89% 机构用多个
  风险调整指标专门区分真 alpha vs beta)。标准指标集(稳定):收益 `cagr`;风险 `ann_vol/max_drawdown/
  var_95/cvar_95`(尾部);绝对风险调整 `sharpe/sortino/calmar`;**基准相对(强制)** `beta/alpha_ann/
  information_ratio/alpha_sharpe/correlation`;诚实 `n_trials/n_obs`。**`benchmark` 是必填参数**——
  没有 alpha/beta 分离就没有报告,结构上杜绝「绝对 Sharpe 含 beta 幻觉」(本仓刚踩:long-only A股 book
  报 0.40 Sharpe,超额/残差 alpha 完全不同)。
- `alpha_sharpe` = **appraisal ratio**(alpha_ann / 特质残差波动),不是残差 Sharpe——后者尺度不变,
  会被 1.5x 杠杆指数骗(残差 ∝ 基准、Sharpe 不变);appraisal 对纯 beta ≈0。`beta_dominated` 据此判别。
- `report_gate(tearsheet)`:beta 主导(残差 alpha < 半个绝对 Sharpe)→ WARN,把「这个 Sharpe 大半是
  beta」摊到记录上(不 FAIL,beta-tilt pod 合法)。复用 `compute_metrics`;quantstats(已在 deps)留给
  人看的 HTML tearsheet,不进确定性闸路。

**待接(qs-kuuy 后续)**:把 tearsheet 接进 screen_pool/promote/run_batch,让每个策略强制产出标准报告
(现在是可强制的原语);US-broad 路径成熟化(phantom-audit broad 模式 qs-kuuy.5 + ragged 面板 book)。

## 2026-07-24 · BroadUSUniverse:宽 US universe(含小盘)走默认关口 (#506)

**新增**
- `quant.data.universe.BroadUSUniverse` + `build_broad_us_universe`(qs-kuuy):流动性筛选的**宽 US
  universe**(含小盘、survivorship-free),复用 `SP500Universe` 的 `(ticker,start_date,end_date)`
  成分机制,membership = 每只票的**交易期**(EODHD lake first→last bar)。关键:让宽篮子走 **canonical
  `us_ohlcv_panels` 正门**(RawSource adjusted + `clean_panel` + audit),**而非裸读 raw parquet**。
- 动机:SP500(500)/ committed 基线(823)都是大盘,illiquidity/size 溢价活的小盘根本不在里面——
  价量因子在大盘上读成墓地。宽 universe(2400 名)上 dollar-volume/amihud 亮到 Sharpe ~2、DSR 显著
  (SP500 上不可见)。`build_broad_us_universe` 扫 lake 产出 membership CSV(fornax lake-derived,不提交)。
- `research/run_manifest.py`:加 `--us-universe {baseline,broad}` + `--broad-universe-path`,broad 走
  `ohlcv_panels("us.stock", universe=BroadUSUniverse(...))`。membership-by-交易期有轻微 ever-liquid
  选择偏差,PIT trailing-liquidity 掩码是记录在案的后续精修。

## 2026-07-24 · 修 audit_panels 假跳:PIT 调仓重入 ≠ 未复权拆股(解锁 A股面板) (#502)

**修复**
- `quant.data.quality.audit_panels`:`panel_phantom_move` 检测改用 `close.pct_change(fill_method=None)`
  (原 pandas padding 默认)(qs-kuuy.4)。PIT 成分掩码把一只票**不在指数期间**的收盘 NaN 掉;pandas
  默认 pct_change **向前填充**这些 NaN,于是票**重入指数**(CSI 半年度调仓)时算出「重入日/退出前收盘-1」
  的跨期巨幅收益,被误判成未复权拆股。cn hs300+zz500 **每年 7/12 月调仓必挂**(+1000% 级假跳,而原始
  jqdata 里这些票连续正常交易)。**非复权 bug**——CNStockSource 的 pre_close 累积复权是对的,是审计自己的
  pct_change 造的假。`fill_method=None` 让跨掩码 gap 的收益留 NaN(跨不可交易期的「收益」不是收益),与
  全仓因子算收益的方式一致。真实检测不削弱:未复权拆股是**相邻两个交易日**的跳变,padding 从不触及
  (回归测试双钉:重入不假跳 + 拆股仍抓)。fornax 验证:`ohlcv_panels("cn.stock")` 现在过审计
  (hs300+zz500 1408 名 x 2189 天)。

**变更**
- `research/strategies/factor_zoo.py`:因子谱系与市场解耦(`_SPECS` market-agnostic + 跨 `_MARKETS`
  展开),REGISTRY 从 27(us)扩到 **54**(us.stock + **cn.stock**)。A股是散户驱动 = 这些价量因子的
  原生战场;审计解锁后 `run_manifest --market cn.stock` 即可在 fornax 异步跑 A股批。

## 2026-07-23 · 策略清单 producer/consumer:定义与执行分离,增量跑批 (#501)

**新增**
- `research/strategies/`(**producer**,声明层)+ `research/run_manifest.py`(**consumer**,执行层):
  策略定义与执行分离的 producer/consumer 结构。`factor_zoo.REGISTRY` = 声明式横截面因子清单
  (`FactorDef(id/market/family/compute: panels→宽因子/fwd/holding)`,首批 27 条:动量/反转/低波/
  流动性/彩票/趋势 多族多 horizon);`run_manifest.py` 读 REGISTRY → 按 market 分组 → 每 market
  加载面板一次 → 按闸 horizon 分组过 `screen_pool` → ledger。
- **增量协议**:ledger exp_id(`mf_<market>_<id>`)幂等 = producer append 新策略后 consumer 重跑
  只做新的;方向搜索 x2,honest DSR 用 `external_search` 钉住整个 market campaign(不因分组/`--limit`
  减免)。fornax 可异步跑批(tmux),本地只读 ledger + 更新。
- `tests/experiment/test_factor_zoo.py`:注册表完整性(唯一 id / 已知 market / 每个 compute 在合成
  面板产出同形有效宽因子)——坏定义本地就红,不浪费 fornax 跑批。

本地验证:US committed 基线(823 名)6 因子过 screen_pool(全 REJECT——大盘动量墓地,符合 alpha 地图)、
exp_id `mf_us_*`、campaign 计费、重跑幂等。**cn.stock(A股战场)DATA-BLOCKED**:`ohlcv_panels("cn.stock")`
在 `panel_phantom_move` 审计失败(未复权拆股/spinoff 漏进复权面板),另立票修数据面。

## 2026-07-23 · screen_pool:research-gate 因子筛选漏斗深模块 + 迁 library_battery (#500)

**新增**
- `quant.experiment.screen.screen_pool(recipes, panels, *, market, ledger_root, exp_id_prefix,
  ic_threshold=, search_direction=, external_search=, ...) -> ScreenReport`(qs-kuuy.3):
  batter 的 **peer 深模块**。7 个手写 `research/*` 脚本(library/seeds/alpha_factory/p3_gate_cn/
  alpha_jungle_mine_e2e/crossmodal_jungle_smoke/qlib_vault_showcase)各自重复的**同一漏斗**——
  因子 recipe 池 →[IC 预筛]→ 方向选 → `vault.save_factor` → `gate_vault_factor`(**research 单闸**
  over 横截面因子面板)→ ledger 幂等——收敛成一条。`FactorRecipe`(id/name/family/`compute:
  panels→宽因子`/fixed_direction)是唯一变化点。诚实边界见 docstring:screen_pool=便宜的上界读
  (无 nautilus,不 confirm 任何东西),`run_batch`=survivors 的双闸晋级;两者共享 research 核
  (底层都是 run_experiment)与**同一 honest DSR 品牌**(`charge_batch`)。
- `charge_batch` 加 `external_search`:上游蒸馏/smoke 限流的**诚实过量计费地板**(`max(derived,
  external_search)`,只能抬高不能压低——反少记保证不破)。library_battery `--limit 5` 仍记
  n_trials=2×77=154(全池),不因 smoke 减免。
- `tests/experiment/test_screen.py`:4 条 hermetic 测试(合成横截面面板过真实 research 闸):honest
  池 DSR、compute 错误记录不静默丢、IC 预筛、ledger 幂等。

**变更**
- `research/library_battery.py` 迁到 screen_pool(收敛的首个 battery):只剩池构建(load_ta →
  FactorRecipe)+ 面板加载 + 每 spec 墙钟预算,漏斗逻辑全下沉。**真实基线行为等价已验**:committed
  US 基线(823 名)`--limit 5` 跑出 exp_id `tabat_us_ta_momentum_kama`、n_trials=154(全池)、
  IC 预筛跳 4、gate REJECT、重跑幂等不重复计数——与老脚本 exp_id/n_trials/gate 参数逐项一致。

## 2026-07-23 · run_batch 编排器:一批候选 → 双闸 → 不可伪造的 confirmed 集 (#499)

**新增**
- `quant.experiment.battery.run_batch(candidates, *, family, ledger_root, direction_search=,
  **promote_kwargs) -> BatchReport`(qs-pdt5):batch harness 的**深入口**,把 N 个手写
  `research/*_battery.py` 脚本各自的池→循环→计费→scoreboard 收敛成一条组合链。组合
  `charge_batch`(整批 honest DSR,无 `n_trials` 旋钮)→ `promote`(双闸)→ `measure_realized_beta`
  (消费 #498 透传的因果 beta gate)→ `certify_confirmed`。正确性全由类型承载:整批只记一个
  `HonestTrials`(派生自 `len(candidates)`,方向双搜 x2);每个横截面 survivor 带密封
  `RealizedBetaReport`;`confirmed` 是密封 token 一个不多。

**变更**
- `TimingResult` / `CrossSectionalResult` 的证据字段 `research: ExperimentResult` → `promotion:
  PromotionResult`——scoreboard 行本就该记**双闸**证据(research AND execution),而非单闸的
  ExperimentResult(接线 run_batch 时发现的占位错配)。脊柱测试同步更新;`verdict` 由 `confirmed`
  派生(双闸通过才 PASS,certify_confirmed 只收确认的)。

**明确推迟(qs-pdt5 剩余 / 立子票)**:声明式 manifest→Candidate 解析层(上层薄糖,用 catalog/
providers 把声明解析成带 bundle 的 Candidate);迁一个现有 battery(library/seeds)证行为等价;
DataSnapshot/PIT 冻结原语;import-linter 禁 `_SEAL`(qs-kuuy.2)。

## 2026-07-23 · promote 透传 realized_beta gate + 对齐 battery 键(解阻 run_batch) (#498)

**变更**
- `quant.experiment.promotion.promote`:把 run_experiment 产出的因果 `realized_beta` gate 透传进
  `PromotionResult.research.detail["realized_beta_gate"]`(qs-kuuy.1)。原先 promote 把 `res` 塌缩成
  `GateOutcome(passed, sharpe, {"verdict": ...})`,丢掉了 `res.gates`——qs-pdt5 的 batch harness 因此
  拿不到每个横截面 book 的实现 beta。现在在塌缩点(reject/honesty 早退**之前**)挑出 `res.gates` 里的
  `realized_beta` gate 挂上,镜像已有的 `research.detail["honesty"]` 做法;单标的 timing book 也带
  (eligible=False + NaN),被拒的 book 也保留 beta 供 scoreboard。这是 `run_batch` 编排器给横截面 book
  铸 sealed `RealizedBetaReport` 的前置缝。

**修复**
- `quant.experiment.battery.measure_realized_beta`:改读真实 gate 的 detail 键 `window`/`eligible`
  (原脊柱错写成 `beta_window`/`beta_eligible`——测试 fixture 是编的假键,接真 gate 会静默读成
  window=0/eligible=False)。现在 promote 透传的 gate 无需任何键重映射即可被 battery 直接消费;battery
  测试 fixture 同步改成真实键,成为对 `realized_beta_gate` 的忠实契约测试。
- 新增 seam 测试:`promote` 产出的 gate → `measure_realized_beta` 铸出 sealed report,证明接线闭合
  (`tests/experiment/test_promotion.py`);`_Res` 桩补 `gates` 字段忠实于 `ExperimentResult` 契约。

## 2026-07-23 · Alpha-Fleet 第二轮:六个 fornax pod + 一个会造假 alpha 的复权 bug (#495)

**修复**
- `quant.data.sources.eodhd_eod_src`:`EODHDEODSource(adjusted=True)` 过去返回**复权 `close` +
  未复权 `open`/`high`/`low`**,同一根 bar 骑在两套价格基准上;而 `quant.data.provision` 正是用
  这个开关建 bars baseline 缓存,所以 `.baseline_cache/` 里每根 bar 都带着它。混用两者(隔夜/日内
  分解就是典型)会凭空造出收益:fornax EODHD 实测 SPY 隔夜日均 **3.37bps → 2114.85bps**、四 ETF
  等权篮子 Sharpe **0.813 → 20.657**。现按 `quant.data.raw`(`basis="adjusted"`)已确立的约定用
  `adjusted_close/close` 同因子缩放 open/high/low,并加测试钉死"一根 bar 一套基准"。

**新增**
- `quant.alpha.cn_lockup_supply` / `cn_call_auction` / `cn_option_variance` / `cn_futures_member` /
  `earnings_preannouncement_tail` / `overnight_execution`:六个 pod 的可复用信号层,各配 hermetic
  单测(零网络)。判决与收据见[研究总账](research-log.md)与各 `research/pods/pod*/results_*.json`。
- 五篇思路讲解页([限售解禁](ideas/cn-lockup-expiry.md) / [隔夜异象](ideas/overnight-anomaly.md) /
  [集合竞价](ideas/cn-call-auction.md) / [期权卖方波动率收割](ideas/cn-option-variance-harvest.md) /
  [期货席位流](ideas/cn-futures-member-flow.md)),接进 nav + `ideas/index.md` + `docsgov.ideas.pages`
  + inventory;并偿还 `overnight_anom_ts_etf` 的 grandfather `null` 债务。

**变更**
- `research/pods/podO_overnight_recheck/eval.py` 不再自持 raw 根路径常量 —— 由
  `quant.data.raw.raw_root` 统一解析 `QUANT_RAW_ROOT`,恢复分层边界(`tests/data/test_layer_discipline.py`
  的 allowlist 只减不增,故修调用方而非豁免 pod)。
## 2026-07-23 · Deribit 期权链 raw zone:crypto 期权 book 的数据基座(qs-cob1,#492)

**新增**
- `quant.data.options.deribit_chain`:Deribit 期权链快照的 raw 采集与读取。两个免密公开
  调用(`get_book_summary_by_currency` + `get_instruments`)合成一张快照——前者给报价/
  `mark_price`/`mark_iv`/OI/成交与标的价,后者给 summary 缺的合约元数据(行权价/到期/
  call-put/合约与最小变动单位),按 `instrument_name` 内连接;只在两个 payload 都出现的
  合约才落盘(不知道行权价的报价无用,没报价的挂牌合约无可记)。落盘路径
  `<raw_root>/raw/deribit_options/<ccy>/<YYYY-MM-DD>/<HHMMSS>.parquet`,**只物化 raw**
  (ADR-0002),单位保持厂商原样(`mark_iv` 是百分数 54.13=54.13%,价格以币本位计)。
- **greeks 不采集、按需派生**:用 #477 的 `black_scholes` 模块从存下来的 `mark_iv`/标的价/
  行权价/到期 schema-on-read 算(Black-76:forward 当 spot、r=0),省掉每合约一次 ticker
  调用。实测 842 个 BTC 合约一次算完,delta∈[-1,+1]、vega≥0。
- `DeribitOptionChainStore`:`.available()`/`days()`/`read_day()`/`coverage()`,off-fornax
  厂商目录不存在时返回空帧而非 raise(镜像 `OptionVolProvider` 的降级契约)。
- `scripts/deribit_chain_archive.py`:前向累积 archiver(`--dry-run`/`--coverage`),
  单币种失败不拖垮整轮。实测 Deribit **从 fornax 可达**,BTC 842/ETH 662 合约、各 11 个到期日。
- 测试 `tests/data/test_options_deribit_chain.py`:payload 连接、null bid 必须是 NaN 不是 0、
  `mark_iv` 厂商原样、空 payload 给空规范帧、写读 round-trip、off-host 降级;并有一条把
  #477 的 `parse_option_code` 与厂商元数据对账的 tests-as-spec(合约名与 strike/expiry/right
  必须一致,交易所改命名会红而不是静默给错行权价)。

**已知边界(DATA-BLOCKED,不得掩盖)**:Deribit 公开 API 只给**当前**链、无历史,所以本模块
从首次运行起**前向累积**。可回测深度需付费 vendor(Tardis/Amberdata/Laevitas)回填——那一半
仍是 DATA-BLOCKED,**不得拿几个月自采快照冒充回测**。

## 2026-07-23 · batch harness 正确性脊柱:三桩历史事故变成「构造不出的状态」 (#494)

**新增**
- `src/quant/experiment/battery.py`(qs-pdt5):大批量策略 harness 的**正确性脊柱**——把本仓已经
  踩过的三桩事故从「reviewer 要抓的 lint 规则」升级成「类型上根本构造不出的状态」(correctness by
  construction)。三道防线:(1) DSR 少记(qs-ctdi)——试验数是 branded `HonestTrials`,**只能**由
  `charge_batch(n_candidates, direction_search=)` 从批量大小派生(方向双搜 x2),调用方拿不到
  `n_trials` 参数,40 候选无法被洗成 `n_trials=1`;(2) 空报的 short-beta(qs-jms / 美元中性≠beta
  中性)——横截面 L/S 结果是 `CrossSectionalResult`,其 `realized_beta` 是**必填字段**(无默认、无
  `None`),而 `RealizedBetaReport` 只能由 `measure_realized_beta()`(裹严格因果的 `realized_beta_gate`)
  铸造,伪造即 `TypeError`;单标的 `TimingResult` 结构上**没有** beta 槽,"漏报 beta"根本无从说起;
  (3) 伪造的 PASS——`Confirmed` 是密封 token,只能由 `certify_confirmed()`(要求 PASS verdict)在闸链
  内铸,调用方 `Confirmed(confirmed=True)` 造不出来。
- 密封机制诚实标注 Python 的边界:`_Seal` 是模块私有 capability(非语言级密封构造器),牙齿 =
  `_seal is _SEAL` 运行时检查 + 待接的 import-linter 契约(CI 强度,非编译器强度);`HonestTrials`/
  `PITVerified` 是 `NewType`(mypy-only,运行时擦除,靠 seal 检查兜底)。senior 取舍:只 brand「错值会
  静默产出貌似合理结果」的标量(DSR 计数 / realized beta / confirmed token),其余 branding 是仪式。
- `tests/experiment/test_battery.py`:14 条「你无法伪造一个 PASS」的运行时证明,tests-as-spec。

**待办(立独立票,epic qs-kuuy)**:`run_batch` 编排器(组合 `run_queue`→`promote`→
`measure_realized_beta`→`certify_confirmed`)需先让 `promote` 把 `realized_beta` gate 透传进
`research.detail`(现塌缩成 `{"verdict": ...}` 丢了 gates)——那是 `promote` 契约改动 + 其测试,独立于本脊柱。

## 2026-07-22 · live/dry-run 贯穿测试计划:P0 闸门组合闭环 e2e (#490)

**新增**
- `tests/execution/test_live_dry_run_e2e.py`(qs-lve.16):把 v0.6 五件 P0 correctness 闸门**组合**成
  一条 dry-run 闭环——config→broker_factory→开机对账→LiveEngine tick→下单→成交→TradeDB 生命周期→
  再对账,跑在 hermetic **paper venue**(零网络)。守 v0.5 book-drill 的教训:各自绿的闸合起来仍可能
  失败,只有真闭环能暴露。含 kill-switch halt 闭环 + **sandbox e2e 脚手架**(有 testnet creds 才跑,
  CI 无 creds 自动跳过——无网络硬依赖,AC④)。
- `tests/README.md` 新增「Live/dry-run engine 测试计划」布局表(AC⑤):逐闸测试文件 + parity 测试
  (`test_incremental_matches_precompute` 已随 qs-lve.7 落地,AC③)+ 本组合 e2e 的映射。sandbox socket
  实测是 follow-up qs-lve.17。

## 2026-07-22 · TradeDB 订单状态机单调化:乱序/重复 venue 消息不能倒退状态 (#489)

**变更**
- `TradeDB.record_submit`(qs-lve.5):从盲目覆盖升级为**单调状态机**。持久化 status 只前进、
  `filled_qty` 只增长——延迟到达的 `OPEN`(在 `FILLED` 之后)不会把订单退回未成交,重投的 `PARTIAL`
  不会缩小成交量。终态(FILLED/CANCELED/REJECTED)冻结:先落地的终态胜(FILLED 不会被后到的 CANCELED
  改写)。这是实盘订单全生命周期 durable 落盘的 correctness 前提(client_id 幂等键,乱序/重复消息安全)。
- 新 `_STATE_RANK`(PENDING<SUBMITTED<OPEN<PARTIAL<终态)+ `status_of(client_id)` 读取助手。

**新增**
- 9 hermetic 测试(qs-lve.5 AC②③④):完整生命周期推进、OPEN-after-FILLED 不倒退、filled_qty 单调、
  首个终态胜、REJECTED/CANCELED 终态、open_orders 只列 in-flight、**幂等重放不重复记录**、
  崩溃重启恢复 in-flight 状态。与幂等 TradeDB(qs-1yp.3)、开机对账(qs-lve.3)配套:重启后
  open_orders() 列在途单去和 venue 对账,is_recorded() 去重不重复下单。

## 2026-07-23 · 决策闸收口:event-driven 引擎路线定案 = Nautilus `TradingNode`(qs-lve.8, #488)

**变更**
- `docs/adr/0008-live-event-driven-nautilus-not-lean.md` 追加「0.6 engine-route 定案(qs-lve.8,
  2026-07-23)」小节:正式确认路线 **B(采用 Nautilus `TradingNode`)**,不追加评估路线 A(自扩
  `LiveHeartbeat` 为完整 feed 事件环)。依据 `qs-lve.7` spike(`research/nautilus_live_spike.md`)
  的 hermetic 证明——过 `truncation_invariance` 研究闸的因果策略,`incremental` signal source
  (live 的 `bars[:k+1]` 截断语义)与 `precompute` 全量回放逐笔成交、逐点净值恒等,parity 对被闸门
  接受的策略是「免费」的,不需要额外证明。
- 显式记录两个诚实的未证/未消解项:①`TradingNode` 单进程单例(并行 = 多进程,非 node 内多路复用);
  ②sandbox 真实 socket 闭环(`TradingNode` → OKX testnet / Alpaca paper 的 data→signal→order→fill)
  尚未在 hermetic 环境外实测——`qs-lve.7` 只证明了 `BacktestEngine` 内两条 signal source 的 parity,
  没有实例化过 `TradingNode`。
- 划清双引擎边界(不双开两套 live 引擎):`LiveHeartbeat`/`LiveEngine` reconcile-tick **永久保留**
  为日频路径;`TradingNode` 承载全部 intraday/event-driven(分钟/秒/tick)路径,按 cadence 分流,
  不是过渡期并存以后二选一。

**新增**
- 新 beads 票 `qs-lve.17`(parent `qs-lve`,依赖 `qs-lve.4`/`.9`/`.10`,阻塞 `qs-lve.13`):把
  Strategy 组装进真正的 `TradingNode`(接 live `DataClient` + 一个包 `broker_factory` 的 live
  `ExecutionClient`),补上 gating checklist 第①条「sandbox socket 实测」——`qs-lve.9`(事件回调)/
  `.10`(live feed)/`.11`(bar 聚合)/`.13`(首个日内策略到 paper)/`.14`(实时 PnL)逐一核对过
  `bd show`,范围不重叠,不需拆分或合并,只有「三件接成一个可跑 node 并过 sandbox 实测」此前无票,
  故新开。
## 2026-07-22 · 实时 RiskEngine 收口:可选平仓 + 每闸测试 + 与 ProtectionManager 分层文档 (#487)

**新增**
- `RiskManager.flatten_orders(account)`(qs-lve.4 AC①):kill-switch 的**可选平仓**——生成关闭每个
  持仓的 reduce-only MARKET 单。RiskManager 保持纯生成器(不自己下单)。工作流:`set_reducing()`
  停所有新/开仓单,再提交这些平仓单(reduce-only 过闸);硬 `halt()`(HALTED)是总冻结、连平仓也
  不放(停并持有)。

**变更**
- `execution.risk` 模块 docstring 明确 **RiskManager(逐单 pre-trade 闸)vs ProtectionManager(book 级
  guard)的分层关系**(qs-lve.4 AC⑤,非双实现):前者每单过 `check()`(LiveEngine 接线),后者经
  `protected_tick` 在 book 层管 entry/exit 锁。两个回撤概念在不同层——`max_intraday_drawdown_pct`
  是逐单闸熔断,`MaxDrawdownStop` 是 book peak-to-current 锁。
- 补齐每道闸的 hermetic 测试(qs-lve.4 AC⑥):限速器(突发拦截+窗口恢复+拒单不占额)、价带、单标的
  仓位上限(reduce 豁免)、黑名单、flatten 生成+工作流。RiskManager 的其余闸(halt/reduce-only/回撤
  熔断/fat-finger)v0.5 已建并接进 engine.py。

## 2026-07-22 · 开机对账:live boot 前 venue vs 本地状态 diff,漂移则 halt (#486)

**新增**
- `quant.execution.boot_reconcile`(qs-lve.3):机构级崩溃恢复 correctness 闸。live 引擎重启后
  发第一单前,`require_aligned_boot(broker, trade_db)` 拉 venue 真实**持仓 + 挂单**,与本地 TradeDB
  diff 三类漂移:孤儿挂单(venue 有 local 不知)、缺失挂单(local 以为在途 venue 已无——外部成交/撤单)、
  持仓不符(同标的数量差超容差)。**fail-closed**:任一漂移默认 `BootReconcileHaltError` 拒绝首个 tick,
  需操作者显式 `allow_drift=True` 才继续,绝不静默。纯查询+diff,不下单;修复(撤孤儿单/adopt 持仓)
  是操作者对上报漂移的动作,非本闸自动做。
- `BaseBroker.open_orders()` 缝(默认返回 `[]`;真 venue 适配器 override 拉 live 挂单)。
- 10 hermetic 测试覆盖每类漂移分支 + halt/override 语义 + 崩溃重启恢复(pairs with 幂等 TradeDB qs-1yp.3
  + live-arming qs-lve.6)。

## 2026-07-22 · live-arming 护栏:venue_mode=live 之外的独立 arming + sandbox 冒烟前置 (#485)

**新增**
- `quant.execution.live_arming`(qs-lve.6):实盘真钱路径的 **fail-closed 护栏**——`venue_mode="live"`
  单独**不足以**下真单。`resolve_brokers` 在构造真 broker 前强制两道独立前置:①`Settings.live_armed=True`
  显式 arming(默认 False);②该 venue 有一次已记录的 sandbox 冒烟(`record_sandbox_smoke`)。任一缺失
  硬拒(`LiveArmingError`,`LiveBrokerConfigError` 子类),绝不静默降级到 paper。sandbox(testnet 无真钱)
  仍只 key-gated、不需 arming。`Settings` 加 `live_armed`/`live_arming_dir`;attestation 目录进 gitignore。
- 每道护栏分支有 hermetic 测试(`tests/execution/test_live_arming.py`);既有 broker_factory 的 key/url
  门测试在新契约下改为 patch 掉 arming(arming 由专测覆盖),保持各自聚焦。

## 2026-07-22 · v0.5 收尾:promoted book 全量过硬化实盘执行环重跑,揪出四层组合级 bug (#483)

**修复**
- **组合级 bug(重跑 promoted book 揪出)**:`quant.papertrack.track._replay` 给
  `ProtectionContext(now=...)` 喂的是 RiskManager 专用、强制 UTC 化的 `now`,但 `eq`(喂给
  `MaxDrawdownStop` 的权益序列)自己的索引用的是面板原始 `asof`(CN book 显式 `tz_localize(None)`
  之后就是 naive)——两者 tz convention 不一致。`qs-jl1` 把 `default_live_protections()` 强制接进
  5 个 `research/paper_track*.py` 脚本后,**任何 tz-naive 面板的 book 一进入回撤 lookback 非空的
  第二个 tick 就必定 `TypeError: Cannot compare tz-naive and tz-aware datetime-like objects` 崩溃**——
  `cn_pead_neutral`(`cn_papertrack_extend.py`)、`zz1000_microcap` 都命中。旧 `reconcile.txt`
  (as_of 2026-06-26~07-15)全部产自 `manager=None`(qs-jl1 之前),从未真正跑过这条路径。
  修复:`ctx.now` 改用 `asof`(与 `eq` 自身 convention 一致),RiskManager 的 `now`/`tick_now`
  不受影响。回归测试 `test_manager_survives_a_tz_naive_panel_index` 钉死。
- **更严重的第二个组合级 bug(修完上面那个才暴露出来)**:`quant.portfolio.sizing.target_shares`
  的 `raw = nav * weight / price` 在 `nav`(账户当前权益)转负之后**翻符号**——一个空头
  (`weight < 0`)在负权益下算出一个大额**正**目标,即"账户已爆仓"被读成"该加仓"、方向还错,
  真实券商的强平只会砍仓,绝不会反手加杠杆。`cn_pead_neutral`(裸对冲、无 vol_target 降杠杆的
  多头篮子 + 空头合成指数腿)重跑硬化路径时权益多次转负(2015 年 + 2026 年各一次),
  `LiveEngine.tick` 每天都用**当日**权益对同一批 `weight` 重新计算 target_qty(不只在月度再平衡
  时),权益一转负就开始按错误符号反复调仓,把已经很差的回撤炸成 MaxDD **-151.79%**、
  reconcile correlation 从 0.98 崩到 **0.086**(执行机制本身脱轨,不再是策略层面的坏 regime)。
  修复:`target_shares` 增加 `nav <= 0` 直接返回 0.0(旗下每个 symbol 目标归零,下一 tick 提交的
  是清仓单,不会是方向错误的新开仓)——`BookNautilusEngine`(回测)与 `LiveEngine`(实盘/纸面)
  共享这一个函数,两条路径同时补上。回归测试
  `TestTargetShares::test_negative_nav_flattens_instead_of_flipping_sign` /
  `test_zero_nav_is_flat_even_without_lot_rounding` 钉死。
- **第三个组合级 bug(上面的修复本身被这个挡住了)**:补完 `target_shares` 之后重跑,
  `cn_pead_neutral` 的 MaxDD/correlation **完全没变**——因为 `RiskManager.check` 对
  `account.equity <= 0` 是**无条件拒绝**,连"清仓"单也一起拒了。于是权益一转负,
  `target_shares` 算出的"归零"目标产生的平仓单在这里就被打回,持仓**卡死在转负那一刻的
  仓位上**,接下来好几周只能被动跟着行情继续标记浮盈浮亏(正是实测看到的:权益连续
  十几天在 -20 万量级缓慢演化,而不是转负后立刻拉平)。修复:`equity <= 0` 时只挡
  **新开/加仓**订单,复用已有的 `_is_reducing` 判断放行**减仓/平仓**订单——真实券商的
  强平是"清算你的仓位",不是"额外把你焊死在仓位里"。回归测试
  `test_non_positive_equity_still_allows_closing_a_held_position` /
  `test_non_positive_equity_blocks_a_fresh_entry_with_no_position` 钉死。
- **第四个、也是真正的根因(前三个修复合起来 MaxDD/correlation 仍然一动不动,加了带
  monkeypatch 的诊断探针逐单打印才挖到)**:`RiskManager.check` 的单笔名义仓位上限
  (`max_position_pct`)只判 `order.side == BUY`,**没有 `max_symbol_position_pct` 早就有的
  "减仓单永远放行"豁免**,而且 `notional / account.equity` 在 `account.equity` 转负后**符号
  也翻了**。空头腿在权益健康时按 `weight=-1.0` 建仓(名义值 ≈ 当时的满仓权益),后续回撤把
  权益缩水到几千块之后,**平掉这条腿所需的补回单名义值天然接近建仓时的原始规模**——正是这
  个上限本该防的"单笔太大",于是补仓单被这同一道闸拒绝,仓位被焊死在原地继续按市值浮亏,
  直到权益转负、除法符号翻转,该闸才形同虚设地放行。也就是说:**在权益还是小额正数的那几
  周,平仓单一直被挡;权益真的转负之后,闸门反而失效"误放行"**——前面两个修复(target_shares
  归零 + RiskManager 放行减仓)在这个更早的闸门面前根本轮不到起作用。修复:仿照
  `max_symbol_position_pct` 的写法,给这道 BUY 侧名义/gross 检查也加上减仓豁免(`_is_reducing`)。
  回归测试 `test_covering_a_short_bypasses_the_single_trade_notional_cap` 钉死。
- 详见 [研究总账](research-log.md) 的重跑记录:六件 v0.5 硬化(qs-6b3 手数/成本、qs-jl1 保护接线、
  qs-1kr/qs-84th 是 daily book 路径专属、不影响 papertrack、qs-d847、qs-yjt6)对四个 promoted book
  reconcile 的实测影响,含 `cn_pead_neutral` 回撤保护结果 + 上述四个层层揭出的组合级 bug。

---

## 2026-07-22 · CI/协作卫生:交接文件 gitignore + 预期检查告警 + 分支保护落档(qs-cdk7, #482)

**新增**

- `quant.review.check_guard`(`evaluate_dispatch` / `wait_for_dispatch`):2026-07-21 一天
  攒够三种 CI 不可见故障——`[skip ci]` 泄漏静默压 CI(已修,qs-4dk)、路径过滤命中却零
  Actions 调度、全仓派发停摆 8 分钟——共性危险是**"CI 从没被调度"在界面上和"CI 还没
  开始"长得一模一样**。本模块给定 PR 号,轮询预期 check-suite(默认 `lint · type · test`)
  是否出现,超时未出现则告警(非零退出),并用 `mergeable_state` 把 `CONFLICTING`
  (dirty/blocked,rebase 先)与真正的 `NEVER_DISPATCHED`(退出 1,真告警)区分开,
  介于两者之间的 `PENDING`/`DISPATCHED` 退出 0。复用 `quant.review.gh` 既有的
  `Fetcher` 注入缝(零网络可测),同包解耦纪律不变(stdlib-only 顶层、只 import
  `quant.review.*`)。CLI:`uv run quant review-check-guard --pr N` /
  `python -m quant.review check-guard --pr N`。测试:
  `tests/review/test_review_check_guard.py`(假 clock/sleep,状态机四态 + 轮询循环)、
  `tests/review/test_review_check_guard_cli.py`(退出码 0/1/2)。
- `.gitignore`:根 `READY.md` / `NO_CI.md` / `HANDOFF.md` / `SCRATCH.md` ——v0.4 评审浪潮
  里舰队反复往仓库根提交这类交接文件,每条守门链都要顺手删(见
  `docs/milestones/2026-07-21-v0.4-gate-stack-and-review-wave.md` §8.3)。`AGENTS.md`
  新增「Agent handoff / scratch files」一节说明该放哪(会话 scratch 目录 / PR 描述,
  不是仓库根)。
- `docs/guides/cloud-review-loop.md`:新增「分支保护(main)」一节,落档推荐配置
  (必需检查 `lint · type · test`、`strict: false`、`enforce_admins: false`、禁
  force-push/删除)+ 可直接执行的 `gh api PUT .../branches/main/protection` 命令——
  仓库设置改动需要 repo-admin 权限,Claude Code 调用该 API 被权限分类器拦下,故只
  落档、不代执行。开启后 `gh pr merge --auto` 才可用,消除
  `rebase→等 CI→main 已动→白等` 的竞态。

## 2026-07-22 · TCA→cost_profile 校准巡逻:测漂移、只报告不改档(qs-2cm8)

**新增**

- `quant.execution.cost_drift`:把 `#412`(qs-lop)留下的手工回流补成常态化巡逻——
  `evaluate_cost_drift` 从新鲜 `FillTCA` 记录按 `(market, scenario)` 重新估计单边
  成本(复用 `#412` 的 `aggregate_fills_to_profiles`,fee 沿用 committed 值不测),
  与 `market_data/reference/cost_profiles.csv` 的 committed 档位比对;`run_cost_drift_patrol`
  是周期任务入口(仿 `#436` DecayMonitor 日巡的调用形状),把每个 `CostDriftReport`
  经 `#431` 的可选 notify 缝(`NotificationManager`/`emit_notify`,默认 `None` 静默)
  发出去。
- 漂移阈值按比例(`DEFAULT_RELATIVE_THRESHOLD=0.25`,即 committed 总成本的 25%),
  并设绝对地板(`DEFAULT_ABSOLUTE_FLOOR_BPS=1.0bps`)防止 committed 值接近 0(如
  crypto aggressive impact=0)时比例带塌缩到 0 而对任何测量都报警——us.stock
  central(~2.8bps)与 cn.stock central(~21.1bps)量级差一个数量级,固定绝对阈值
  没法同时服务两者。
- **只报告不自动改档**:本模块任何函数都不调用 `write_cost_profiles`——改档位会
  改变所有历史裁决的可比性,必须人工过目后手动回流。结构性地在
  `tests/execution/test_cost_drift.py::TestReportOnly` 断言(含 csv 字节级不变、
  `cost_profile()` 读回值 patrol 前后一致)。
- 复用 `#412` 作者的提醒:`impact_bps` 桶存的是 timing delay 的**校准近似**,不是
  因果冲击估计——本模块只把它当"已实现成本"用于拟合档位,不当因果量使用。
- 测试:`tests/execution/test_cost_drift.py`(合成 fill round-trip 复现已知档位、
  人为注入漂移触发 WARN 告警、比例/绝对阈值边界、report-only 结构性断言)。

(#480 qs-2cm8)

---

## 2026-07-22 · PaperBroker 排队位/post-only 拒单模型:给 maker 节省上账(qs-yjt6)

**新增**

- `PaperBroker` 拒单即穿透(reject-on-cross):`post_only` 单在提交时若已穿透当前
  mark(严格 through,不含"恰好贴 touch"——PaperBroker 无 bid/ask,贴 touch 视为
  合法被动挂单)会被直接 `REJECTED`,不再进 in-flight/OPEN,更不会被静默成交。
- `queue_ahead_multiple`(默认 0.0,legacy 行为不变)+ `set_mark(..., volume=)`:
  同价位排队近似——新挂单假设排在它前面的量 = `qty * queue_ahead_multiple`,
  由后续 tick 传入的 `volume` 消耗;贴价不再意味着立即成交,直到排队耗尽(或
  `limit_expire_marks` 到期后按 `chase_on_expire` 转市价)。显式非目标:不做
  partial 成交、不做逆向选择/毒性建模、不是 L3 book 模拟器——一个诚实标注的
  排队量近似。
- **qs-k0v 8bps 主张判决**:用同一 `ExecutionPolicy`/`ExecutionModel` 公式,把
  排队模型跑出的**实测** maker fill_prob(确定性场景,6/10 单在到期前排空、
  4/10 到期转市价 = 0.6)喂回去 → 测得 savings ≈ 4.8bps,而非声称的 8bps
  (taker 10bps − 乐观 maker 2bps)。**方向对、量级乐观**:post-only 仍净省钱,
  但约 3.2bps 属于此前未建模的排队风险,已在 qs-k0v 条目补记。
- 测试:`tests/broker/test_broker_paper.py`(拒单穿透/贴 touch 边界/排队消耗/
  无 volume 数据的悲观默认),`tests/execution/test_maker_taker_queue_measured.py`
  (可复现的 maker vs taker 量级对比 + 判决)。

(#479 qs-yjt6)

## 2026-07-22 · realized-beta 闸:横截面 L/S 因果滚动实现 beta + 市场中性告警 (#478)

**新增**
- `quant.experiment.gates.realized_beta_gate`:把 v0.4 头条教训(美元中性 ≠ beta 中性——
  qs-jms 三个候选带着 -0.27~-0.49 的未对冲空头 beta,负 Sharpe 100% 来自这段 bleed,判决
  撤回重审见 qs-5cu)从写死的约定变成机制。`run_experiment` 现在对每个实验都算这个
  advisory 闸:对**横截面多空**账本(`weights` 超过一个标的 且 `weights_mode==LONG_SHORT`)
  用**因果滚动** beta(`quant.portfolio.factor_risk.rolling_beta`,`shift(1)`,绝非全样本
  OLS)对 EW 市场(traded 全 universe 等权收益)算实现 beta;只在策略**声明** market-neutral
  (`declared_mode=TradeMode.LONG_SHORT` 或非空 `hedge_cols`,PR #245 期指对冲腿模式)且
  `|beta| > beta_threshold`(默认 `0.15`,依据见下)时才 WARN——**只 WARN 不进 blocking 闸**
  (`plateau_ratio`/`crowding_warn` 同一先例),纯增字段,不改变任何既有判决。
- `run_experiment(beta_window=126, beta_threshold=0.15)`:阈值默认 0.15——qs-jms 实测违规
  在 -0.27~-0.49,一个真正因果对冲的账本(qs-5cu 的 Frazzini-Pedersen 式滚动对冲构造)残留
  噪音通常 < 0.15(见 `tests/experiment/test_realized_beta_gate.py`),卡在噪音地板之上、
  最小已知违规幅度之下。窗口默认 126 个交易日(约半年):比研究脚本
  `scout_gate_beta_neutral.py` 的 `BETA_WINDOW=252`(配 15 年样本)短,适配较短的
  purged-CV OOS 窗口,同时足够稳定。
- ledger 新增 schema 宽容列 `realized_beta` / `realized_beta_eligible`,历史 book 可回溯体检。
- 细节见 [实验框架 · realized_beta_gate](reference/experiment-framework.md) 与
  [多重检验 · realized_beta_gate 不是多重检验机制](concepts/multiple-testing.md)。
## 2026-07-22 · crypto 期权定价核 + Deribit 合约名解析(qs-cob2/qs-cob0,延续 #474)

**新增**
- `quant.data.options.black_scholes`:全 Black-Scholes 定价 + greeks(delta/gamma/vega/theta)
  + 带真实 spot 的隐含波动率 Newton 反演——纯向量化、hermitic 单测(put-call parity、ATM delta、
  vega/gamma 符号、跨行权价 IV round-trip)。是 `provider.bs_implied_vol` 的 ATM `spot≈strike`
  捷径的全曲面推广(provider 那个不动,仍服务 CN ATM-IV panel);crypto 走 Black-76 惯例=传 forward
  作 spot、`r=0`。期权 book(spec `2026-07-22-crypto-options-book-design.md` Phase qs-cob2)的复用数学核。
- `quant.data.options.instrument`:`OptionContract` + `parse_option_code`/`parse_option_symbol`——
  Deribit 期权名 `BTC-28MAR25-100000-C` ↔ 结构化合约无损 round-trip,畸形输入严格 raise(镜像
  `Symbol.parse`)。`crypto.option` Symbol 的 code 语法(Phase qs-cob0 纯半);市场 yaml 注册 +
  链适配器仍是 fornax 门控的独立 phase(qs-cob1)。
- 均不触碰市场注册/数据源,纯函数 + tests-as-spec,不需要 fornax。

## 2026-07-22 · crypto VRP 卖波动 carry 诊断 + 期权 book 设计 spec (#474)

**新增**
- `quant.macro.indicators.short_variance_carry`:裸 1 日卖方差("保险卖方")的每日 PnL 诊断——
  卖昨日隐含方差、付今日已实现平方收益,剥掉 spot delta 的纯 VRP 收割。`implied_vol.shift(1)`
  严格因果。**明确是 diagnostic 不是可交易回测**:真实收割需期权链 + delta 对冲,崩盘是真实
  short-gamma 损失。是既有 `variance_risk_premium` 的同源扩展。
- `research/crypto_vrp_harvest_e2e.py`:crypto VRP 卖波动收割诊断脚本。
- `docs/superpowers/specs/2026-07-22-crypto-options-book-design.md`:期权 book 设计 spec(scoping)。

## 2026-07-22 · book-drill 发现:回撤保护跨调用失效,补权益曲线持久化 (#472)

**修复**
- **组合级 bug(qs-84th book-drill 揪出)**:qs-jl1 把 `ProtectionManager` 接进了 book 路径、
  qs-1kr 用 `TradeDB` 跨 `daily_flow(book=)` 调用持久化了现金/持仓——但**权益曲线没被持久化**,
  于是每次新调用只给 `rebalance_book` 一个单点权益序列,`MaxDrawdownStop` 永远看不到跨日回撤:
  保护**在链上却对回撤完全失效**。三个 lane-A 票各自单测都绿,合起来这个安全件是死的。
- 修复:`TradeDB` 增 `equity_curve` 表 + `save_equity_point`/`load_equity_curve`(幂等,ISO 时间戳键);
  `_run_book_path` 在 tick 前载入因果权益历史喂给 `place_book_orders(equity_curve=)`。
  hermetic 回归测试 `test_daily_flow_book_path_persists_equity_curve_for_protections` 钉死:
  跨日 >5% 回撤现在能 halt 新一天的加仓。

**新增**
- `research/qs_84th_book_drill.py`:book 部署 e2e 演练脚本(cn_pead_neutral,验持久化 + 三约束 + 执行漂移)。

---

## 2026-07-21 · truncation_invariance_gate 按再平衡周期扫描,修复月频组合检测盲区(qs-owbg) (#473)

**修复**
- 对抗式审计发现 `truncation_invariance_gate`(`src/quant/experiment/gates.py`)固定截断
  **20 bar**,对月初再平衡+ffill 的组合**近乎失明**:非再平衡日只是原样复制上一次决策,
  前视只有在"截断边界恰好落在最近一次再平衡的泄漏窗内"才可见——单一固定边界能否命中纯靠
  日历相位运气。审计复现(30 标的合成面板,月初美元中性组合,故意 `shift(-k)` 前视):
  5 bar 前视仅 **5/21**(约 24%)面板结束日被抓到,~76% 蒙混过关;对照日频再平衡 +
  1 bar 前视则每次都正确 FAIL(该闸对日频组合原本就工作正常,bug 只在周期性再平衡)。
- 先验证了票据建议的直接修法 `max(20, holding+1)`(单纯把截断深度加大到再平衡周期),
  **实测证伪**:`truncate=20` 与 `truncate=22` 在同一组 21 个面板结束日上抓到**完全相同**的
  5/21、10/21 子集——把边界平移一个常数不改变它与再平衡日历的相位关系,那才是真正决定
  能否命中的变量。
- 真正的修法:`truncation_invariance_gate` 新增可选 `holding=1`(默认,字节级不变),
  当 `holding>1` 时把截断边界改为在 `[truncate, truncate+holding)` 区间内**扫描**,任一
  边界命中即 FAIL——与相位无关,实测每种前视深度都做到 **21/21** 全部抓到。
  `run_experiment` 早已要求调用方声明 `holding=`(供 embargo 定界用),现在同一个值也
  驱动这个扫描,调用方无需新增参数;`src/quant/experiment/harness.py` 只是把已有的
  `holding` 透传进闸门调用。
- 回归见 `tests/experiment/test_truncation_gate_rebalance_blindness.py`:复现审计的确切
  repro 形状(30 标的合成面板、月初美元中性组合、故意 `shift(-k)` 前视)——钉死
  `holding=1`(未声明周期)保留旧行为(含其盲区,非回归);声明 `holding=21` 后同一泄漏
  被抓到;21 个面板相位全扫、多个前视深度参数化,均 21/21;`run_experiment(...,
  holding=21, ...)` 端到端经 `gate_truncation_invariance` REJECT;日频对照组不受影响。
  全量 `tests/experiment`(290)与全仓库 `pytest`(3162)通过,无既存 PASS/REJECT 断言
  翻转、无既存生产调用因新增扫描而变慢到不可接受(全仓库测试耗时 77s,增量可忽略)。

---

## 2026-07-21 · 补 DSR 多重检验闸两条绕过路径(qs-ctdi) (#471)

**修复**
- 对抗式审计发现 `run_experiment` 强制收口点上的多重检验闸有两个洞:
  1. PR #416 的 `n_trials >= grid_size` 硬闸只在 `reestimate != 'none'`(walk-forward)路径
     触发;**冻结信号路径完全无闸**——signal_fn 若从外部(harness 之外)探索的网格里挑出,
     调用方可随意声明 `n_trials`(哪怕是 1)。
  2. `stack == 'overlay'` 且 `benchmark is not None` 时,`overlay_net_gain_gate` 整个替代
     `deflated_sharpe_gate` 且不接 `n_trials`——`dsr_prob` 写 NaN,overlay 家族挂个 benchmark
     就能完全逃过多重检验,不论实际试了多少个变体。
- `src/quant/experiment/harness.py`:`n_trials >= grid_size` 地板检查解耦出
  `reestimate != 'none'` 分支——只要调用方声明了 `param_grid`(无论是否 `reestimate`)就触发,
  堵住冻结路径可核实的那一半绕过(未声明网格的部分结构上无法核实,代码注释明确记为残留
  限制,不是被悄悄忽略)。
- `src/quant/experiment/gates.py`:`overlay_net_gain_gate` 新增可选 `n_trials`/`trials_sr_std`,
  对 excess-over-benchmark(strat − bench)收益流套用与 `deflated_sharpe_gate` **完全相同**的
  `expected_max_sharpe`/`probabilistic_sharpe_ratio` 折扣(共享新提取的 `_dsr_prob_detail`);
  `n_trials=None` 时字节级不变(既有 `overlay_net_gain_gate` 单测不受影响)。`run_experiment`
  现在始终把 alpha 栈会付的同一套累计 `n_trials`/`trials_sr_std` 传给它,`dsr_prob` 改从实际
  跑的那个闸取值(不再对 overlay+benchmark 行写死 NaN)。
- 回归见 `tests/experiment/test_dsr_gate_integrity.py`:两条路径均红队复现——冻结信号声明网格
  但少报 `n_trials` 现在 `ValueError`;overlay+benchmark 实验在 ΔSharpe 完全相同、仍强正的情况
  下,充分计入试验数后正确从 PASS 翻转为 REJECT,两侧 `dsr_prob` 均不再是 NaN。既有
  `tests/experiment` 全量 274 通过,无既存 PASS/REJECT 断言翻转(被堵住的两个绕过场景均为
  新测试构造,不是既有用例)。

---

## 2026-07-21 · 精简:删除三处零调用死代码 (#470)

**变更**
- 代码精简审计(bias-to-delete,逐个 `git grep` 证零调用):删除三处全仓库零引用的死函数——
  `_default_exp_id`(`src/quant/experiment/qlib_gate_loop.py`,私有,无调用方)、
  `_drop_all_nan`(`src/quant/alpha/margin_flow.py`,私有 reshape helper,无调用方)、
  `run_scout_triage`(`src/quant/scheduler/flows/triage.py`,孤立 `@task`——`triage_flow` 直调
  `run_triage_agent`,该 task 从不 submit,亦无测试;顺带移除失效的 `prefect.task` import)。
  纯删除,无行为变化;全闸(pytest/ruff/mypy/lint-imports/docsgov)绿。

---

## 2026-07-22 · 实时 RiskEngine 闸 + 订单状态机幂等恢复 + 引擎路线定案 (qs-lve.4/.5/.8) (#469)

**新增**
- **qs-lve.4** `RiskManager` 实时控制(SEC 15c3-5 式 correctness 闸):`TradingState`
  (`ACTIVE`/`REDUCING`/`HALTED`)+ `halt()`/`set_reducing()`/`resume()` kill-switch;
  `max_intraday_drawdown_pct` 日内回撤**熔断**(跨 tick 跟峰值,越限**latch** 到 HALTED 直到显式
  resume);`max_order_notional` 绝对 fat-finger 名义上限。既有 price_band/仓位/gross/per-symbol/
  限速不变;默认(不传新参)行为字节级不变。测试 `tests/execution/test_risk_trading_state.py`。
- **qs-lve.5** `TradeDB` 订单生命周期幂等恢复:新增 `order_lifecycle` 表(**client_id 为幂等键**,
  additive——不动既有 orders/fills/account 表与 `record`)。`record_submit`(提交即落,先于 venue ack)
  / `is_recorded`(崩溃重放去重,不重复下单)/ `open_orders`(非终态在飞单,供重启对账)。venue id
  一旦知晓不被后续空更新覆盖(COALESCE)。测试 `tests/execution/test_trade_db.py`。

**变更**
- **qs-lve.8** ADR-0008 加 addendum:基于 qs-lve.7 parity 证明,**定案引擎路线 B(采用 Nautilus
  `TradingNode`)**,非自扩 LiveHeartbeat;附前置门 checklist(sandbox socket 实测需 creds + 依赖
  qs-lve.10/.3/.4;重衍生品转向则重开 LEAN 对比)。

---

## 2026-07-22 · NautilusEngine incremental(live-shaped)signal source + parity 证明 (qs-lve.7) (#469)

**新增**
- `NautilusEngine` 加 `signal_source`(`precompute` 默认 / `incremental`):`incremental` 在第 k 根
  bar 上策略只看 `bars[:k+1]`——live `TradingNode` 的截断语义;下单逻辑与 precompute 完全相同,只
  换决策来源。这是 qs-lve.7 Nautilus TradingNode spike 的 hermetic 载体。
- **backtest-live parity 证明**(`tests/backtest/test_nautilus_engine.py`):对因果策略,incremental
  源与 precompute 源产出逐笔相同成交(`assert_frame_equal`)+ 逐点相同净值(`assert_series_equal`)。
  关键:`signals(bars[:k+1]).iloc[-1] == signals(full)[k]` 对因果策略恒成立,正是 `run_experiment`
  的 truncation_invariance 闸已强制的性质——过研究闸的策略天然拿到 parity,前视策略 diverge 且本就被
  拒。同一 Strategy 已能在 Nautilus 里 event-driven 跑且与回测一致。
- spike 报告 `research/nautilus_live_spike.md`:可行性 verdict(可行,推荐引擎路线 B=TradingNode)+
  剩余(sandbox socket 需 creds,依赖 qs-lve.10/.3/.4)+ 坑(单进程单例 / 无 SPAN / 期权无 L2 队列)
  → 输入给 `qs-lve.8` 引擎路线定案 + ADR-0008 addendum。

---

## 2026-07-22 · broker 工厂 + venue_mode paper/sandbox/live 开关 (qs-lve.2) (#469)

**新增**
- `quant.execution.broker_factory`:`venue_mode`(`paper`/`sandbox`/`live`)→ `list[BaseBroker]`
  注入 `BrokerRouter`——dry-run↔live 的唯一开关(「router 后面挂哪个 broker」,ADR-0008)。此前
  `src/` 生产路径硬编码 `PaperBroker`,真券商 `CCXTBroker`/`AlpacaBroker` 只在 tests 里实例化,
  没有 config 开关注入真 venue。这是 0.6 实盘落地的全局阻塞项。
- `sandbox`/`live` **key-gated 硬拒**(`LiveBrokerConfigError`):缺 key、mode 与 endpoint 矛盾
  (如 `live` 但 `ALPACA_BASE_URL` 指向 paper)、或该 market 无 live 适配器 → 拒绝,绝不静默连真实
  券商。crypto 默认 venue = okx(CLAUDE.md),us.stock → Alpaca。
- `Settings.venue_mode`(默认 `paper`);新术语登记进 `CONTEXT.md`「市场与执行」,与既有
  `trade_mode`(多空模式闸)明确区分。

**变更**
- `scheduler/flows/daily.py::book_engine` 与 `papertrack/track.py::_replay` 改走 broker 工厂
  (不再硬编码 `PaperBroker`);二者是注入式 marks 的 paper *模拟*驱动,故要求 `venue_mode=paper`,
  真实 venue 需 live 行情 feed 路径(`qs-lve.10`,未落地)。**默认 paper 路径行为不变。**
- 决策与 rollout 见 [ADR-0008](adr/0008-live-event-driven-nautilus-not-lean.md) /
  [13 · 实盘 & event-driven 引擎](architecture/live-and-event-driven.md);epic `qs-lve`。
- 工作流:新增 `.githooks/pre-push`,push 前按 CI 口径跑 `docsgov all` + `resolve_market_configs
  --check`——pre-commit 是逐 commit 的 ruff/mypy/mkdocs,漏了 docsgov 的「整分支 vs main」累积闸
  (changelog-missing / inventory-missing),故本地绿 CI 红;pre-push 补齐。逃生门 `git push --no-verify`。

---

## 2026-07-21 · constrained_mean_variance 缩放闸(qs-5qi 纠偏) (#467)

**修复**
- qs-5qi 原诊断("Clarabel 数值脆弱,350 名标的 10-27% 硬失败")经对抗审计(2026-07-21)确认为
  **误诊**:真实病因是调用方缩放——`research/scout_gate_beta_neutral.py` 以
  `risk_aversion=1.0` 把 O(1) 的横截面 z-score alpha 喂给**日频** Sigma(对角线 ~4e-4),
  目标函数中风险项比 alpha 项小约 1e4 倍,QP 退化成 gross-budget L1 球上的 LP,最优解是顶点
  (350 名里只留 2 名)——求解器如实报告,不是它的锅。
- `constrained_mean_variance`(`src/quant/risk/optimize.py`)新增缩放条件数闸门
  `_corner_solution_kappa`:预测到顶点解时 `UserWarning`(不是静默返回一本 2 名的书);
  `auto_scale_risk_aversion=True`(默认关)可选自动把 `risk_aversion` 缩放到 gross 约束刚好
  不起作用的边界(kappa=1)。350 名合成复现:γ=1→2 名持仓,γ=1e4→13 名,γ=1e5→78 名,
  γ=1e6→350 名全部持仓,与诊断吻合。
- 新增 Clarabel→OSQP→SCS 求解器回退链(`_solve_with_fallback`)作为**从属**防御层——干净的
  `INFEASIBLE` 判定立即信任、不重试(弱求解器不可能把真不可行的 QP 变可行)。
- docstring 补齐 `factor_neutral=False` 默认值的显著警示(qs-jms 的 beta 回流陷阱)——
  **默认值未改**,新增回归测试锁定。
- `research/scout_gate_beta_neutral.py` / `scout_gate_stack_e2e.py` 调用点补充注释:纠正后的
  诊断 + `w_prev.reindex(...).fillna(0.0)` 求解失败兜底路径静默丢弃出局标的的说明。
- 详见 `tests/risk/test_constrained_mv.py` 新增的缩放闸/回退链/beta 默认值测试段。

---

## 2026-07-21 · daily_flow(book=) 持久化 broker/ledger (qs-1kr) (#465)

**修复**
- `_run_book_path` 此前每次调用都新建内存 `PaperBroker`——跨 Prefect 调用无持仓/现金延续,
  `daily_flow(book=...)` 无法真正日复日运行(每次都从 `cash=` 重新开始,昨天的持仓消失)。
  新增 `daily_flow(..., trade_db_path=)`/`_run_book_path(..., trade_db_path=)`:提供路径时,
  经 `TradeDB.load_account()` 恢复上次的 `(cash, positions)` 快照(首次调用或未提供路径 ->
  回落到既有的全新 broker 行为,零测试破坏),tick 结束后 `TradeDB.save_account(...)` 落盘
  + 逐笔 `TradeDB.record(order)` 记账(与 `LiveHeartbeat` 同一账本约定)。
- `TradeDB` 新增 `account_state` 单行表(`save_account`/`load_account`):持久化的是**当前真实
  post-tick 状态整体覆盖**,不是逐笔重放历史 fills 重建——天然幂等,也不需要在 qs-6b3 成本模型
  变化时重新推导每笔历史手续费。
- `PaperBroker` 新增 `positions=` 构造参数(从快照恢复持仓 + 用 `market_price` 预置
  `_marks`,恢复会话首次 `account()`/`equity` 就正确,不必等第一次 `set_mark`)。
- 红队测试:同一 `trade_db_path` 连续两次 `daily_flow(book=...)` 调用,day2 价格翻倍后目标
  权重不变——若 broker 真被持久化,应缩仓卖出;若像修前那样每次重来,会反而在新一天买入更
  多。观测到卖出(而非买入)即证明跨调用状态延续。

---

## 2026-07-21 · 统一 ProtectionManager 接线:book 路径 + papertrack (qs-jl1) (#463)

**修复**
- `rebalance_book`(daily.py 生产 book 路径)与 `run_track`/`_replay`(papertrack)此前都是裸
  `LiveEngine.tick`,不过 `ProtectionManager`——而正在退役的 SMA demo 路径(`place_paper_orders`,
  #444)反而接了保护,net 效果是新生产路径比被淘汰的演示路径更不安全。两条路径现在都改走
  `protected_tick`(与 demo 同一协议:`manager.update` → `locked_symbols` →
  `tick(..., locked=)`),`manager=None` 默认关闭(与 demo 相同的 opt-in 惯例,零测试破坏);
  `_run_book_path` 现在无条件注入 `flow_protection_manager()`(与 demo 完全同源,不是"某处存在
  保护"而是同一份生产默认)。
- `run_track` 是 papertrack 自己的生产入口(没有 `daily_flow` 那层 flow 包装),所以
  `research/paper_track*.py`(5 个脚本,含 `us_diversified`/`overnight_etf`/`zz1000`/
  `cn_pead_neutral`/`cn_papertrack_extend`)显式传入 `manager=default_live_protections()`。
- `_replay` 内部用**本次 replay 累积的真实 equity 曲线**喂 `ProtectionContext`(不是
  `place_paper_orders` 那种单点 equity fallback),所以 `MaxDrawdownStop` 在**一次** `run_track`
  调用内就有真实多 tick 回撤历史——新增红队测试:合成 -30% 崩盘后,同月加仓被 lock 挡下、
  下月清仓依然放行。
- `protected_tick` 新增 `scenario=`/`fee_bps=` 透传给 `LiveEngine.tick`(qs-6b3 的成本闸不能被
  保护层悄悄丢弃)。

---

## 2026-07-21 · 实盘路径补齐 A股手数取整 + cost_profile 佣金/印花税 (qs-6b3) (#462)

**修复**
- `LiveEngine.tick` 新增 `scenario=`/`fee_bps=` 强制成本闸:每次 reconcile 的 `target_qty`
  经 `quant.portfolio.sizing.target_shares`(与 `book_engine.py` 共享同一函数,不再各写一份)
  按 `instrument_spec(market).lot_size` 取整(cn.stock=100/us.stock=1/crypto·fx=0 分数仓);
  每笔成交经 `quant.core.cost_model.resolve_fee_bps` 按市场 `cost_profile` 扣佣金(含印花税
  摊销、min_fee 地板),经 `PaperBroker.charge_fee`(仿 `set_mark` 的可选 duck-typed 钩子)记账。
  之前只有 `backtest/book_engine.py` 与 `portfolio/sizing.py` 强制此约束,`papertrack` /
  `LiveEngine` / `PaperBroker` 实盘路径完全无成本无手数——任何走这条路径的 book 实盘对账不可信。
- 默认强制(`fee_bps=None` 解出真实成本),唯一旁路是显式 `fee_bps=`(如 0.0)——仅用于隔离
  机制的摩擦测试,不是生产开关。`papertrack.BookSpec.expected_fee_bps` 现在同时驱动 live 与
  vectorized-expected 两条流(此前只喂 expected 流,导致 reconcile 系统性低估 live 成本)。
- 代价:`us.stock`(lot=1)整股取整让"frictionless"回放测试不再是浮点精度级的严格相等——
  松了三处回放测试的容差(`atol`/`abs` 从 1e-10/1e-12 提到 1e-5/1e-6),这是真实的小额资金颗粒度
  缺口(该 ticket 存在的意义),不是回归。

---

## 2026-07-21 · CI 硬闸:changelog 前言完整性检查 + skip-ci 泄漏检查(qs-4dk / qs-cdk7 项 1) (#461)

**新增**
- `quant.docsgov.preamble`:三条新硬闸,进 `docsgov all` + 独立 `docsgov preamble` 子命令。
  (1) `docs/changelog.md` 必须以 `# 更新日志 (Changelog)` 开头且只出现一次(防复制标题),
  标题与第一条日志之间的**维护约定**段落必须还在(读文件当前状态而非 diff——被吞掉的前言
  在 diff 里是"删除行",纯 diff 检查会漏掉);(2) `docs/**` 下任意文件不得含未解决的 git
  冲突标记(反引号内三个尖括号连写的开头标记 / 整行恰为七个等号 / 三个尖括号连写的结尾
  标记);(3) 当前分支(`origin/main..HEAD`)每条提交消息不得含 GitHub 承认的 skip-ci 指令
  (方括号包住 `skip ci` / `ci skip` / `skip actions` / `actions skip` / `no ci`,大小写
  不敏感)——squash 合并若不手动覆盖 `--subject`/`--body`,GitHub 默认拼接的 body 会把指令
  带进 main 那次合并提交,**静默压掉 main 推送本该跑的 CI**。
- 起因:v0.4 评审浪潮里,Cursor 舰队重建 review 分支的 cherry-pick 工具反复吞掉 changelog
  前言或复制标题(一条评审链 6 张 PR 里 4 张中招),还有一次冲突标记直接躺进 `main` 未被
  `mkdocs --strict` 发现;同一评审浪潮里另一批(至少 7 次)合并把中间提交标题上的 skip-ci
  指令原样带进了 main 的 squash 提交消息——三者都是结构性缺陷,`docsgov.changelog`(逐条
  PR link/bullet 校验)管不到,收编进同一个 `preamble` 模块(第 3 条本立在独立票 `qs-cdk7`
  项 1,因机制同源、成本更低而并入此票)。
- `tests/docsgov/test_docsgov_preamble.py`:23 个 hermetic 用例,镜像
  `test_docsgov_changelog.py` / `test_docsgov_refs.py` 写法。红队实测:对真实
  `docs/changelog.md` 临时吞前言/复制标题、对真实 `docs/for-agents.md` 注入三种冲突标记、
  对本分支临时加一条带 skip-ci 指令的空提交,均正确 FAIL 且报文可操作;复原后
  `docsgov preamble` 回到 clean(skip-ci 检查甚至在开发过程中抓到了本 PR 自己一条提交
  消息里以说明文字形式出现的指令文本,红队即是实测)。
- **已知局限**(记入模块 docstring):若触发这次 CI 的 push 本身的 HEAD 提交就带 skip-ci
  指令,GitHub 直接不会为该 push 排它的工作流,这条新闸也就跟着被压——这是 skip-ci
  机制本身的自指盲区,不是任何 CI 内检查能覆盖的;常见场景(只有中间提交带指令、最终
  推送不带)仍然能抓到。同一现象的另一面在本 PR 开发过程中也实测撞见过:一次只改了
  `docs/changelog.md` 的 push 完全没有触发新的 workflow run(`docs.yml` 的路径过滤器
  明明包含 `docs/**`)——**"CI 没被排"和"CI 还没跑完"从外观上完全一样**,比"CI 跑了但
  FAIL"更危险;把多条提交合成一条并强制推送后才重新触发,原因待查(疑似 GitHub 事件
  处理的偶发问题,不是本仓库配置问题)。

---

## 2026-07-21 · 拆 portfolio↔backtest 环:trades_from_weights 归位 quant.portfolio.core (qs-2ql) (#458)

**变更**
- `trades_from_weights`(权重面板→逐笔交易清单,纯变换)从 `quant.backtest.trades` 下沉到
  `quant.portfolio.core`——`portfolio.construction`(Edge sizing)原来要导入 `backtest.trades`
  才能用它,叠加既有的 `backtest.regime -> portfolio.risk_metrics` 边,闭合成
  `portfolio↔backtest` 环。`quant.backtest.trades` 用 `as`-form 显式再导出(镜像 qs-5aq/qs-8sq
  的写法),`experiment.harness` 等既有调用方无需改动。
- `.importlinter` 去掉这条环对应的两条 shrink-only `ignore_imports`;`uv run lint-imports`
  **5/5 契约保持通过**(`quant top-level subpackages are acyclic` 不再需要豁免)。
- 新增 `tests/portfolio/test_import_discipline.py`:AST 扫描钉 `portfolio ↛ backtest` + 再导出
  身份(`backtest.trades.trades_from_weights is portfolio.core.trades_from_weights`)。
- epic `qs-9i7`(模块解耦 + 架构图可机读)的最后一个未关子票,随此 PR 落地清零。

## 2026-07-21 · 修复 EDGAR bulk 股本概念被 uom=USD 硬过滤丢弃 (#460)

**修复**
- `quant.data.fundamentals.bulk.parse_quarter`(Financial Statement Data Sets 市场级批量解析
  路径)对每条数值事实一律要求 `uom.startswith("USD")`,股本事实(uom == "shares")被静默丢弃
  ——`CONCEPT_TAGS` 此前只有 5 个 USD 概念(EPS/NetIncome/Revenues/StockholdersEquity/Assets),
  完全没有股本。
- 新增 4 个股本概念(`CommonStockSharesOutstanding` /
  `WeightedAverageNumberOfDiluted(Basic)SharesOutstanding` / `CommonStockSharesIssued`),each 作为
  独立单标签概念(不合并成一个桶——`quant.alpha.net_share_issuance.SHARE_CONCEPTS` 按字面标签名读
  bulk 记录,与 live per-CIK companyfacts 路径未规范化的 concept 列对齐),uom 过滤按概念分流。
- 解锁 `qs-y7y`(NSI 净增发因子小盘全域复验)——批量市场级路径是覆盖数千小盘名股本的唯一现实
  路径;逐 CIK companyfacts 路径 733 只 S&P 名字约 15 分钟,数千小盘名不现实。详见
  `research/rejected/nsi_dilution.md`。

---

## 2026-07-21 · 发布后审计更正:撤回阶段 (d) 数字与「Clarabel 脆弱」误诊 (#460)

**变更**
- 对抗式审计(v0.4 发布当天)判定 qs-5cu 阶段 (d) 的 QP 因 `risk_aversion=1.0` 配日频协方差而
  退化成**角点解**(τ=0.1 只持 8/350 名、τ=1.0 只持 2 名),所列 τ 净 Sharpe / 实现 beta
  **全部撤回**;同时撤回把求解失败归因于「Clarabel 数值脆弱」的侧结论——真因是调用方缩放
  (票 `qs-6d25`)。更正横幅已加到 [研究总账](research-log.md)、
  [v0.4 里程碑](milestones/2026-07-21-v0.4-gate-stack-and-review-wave.md) 与 `research/scout_gate_report.md`。
- **三个 REJECT 与那次撤回不受影响**:阶段 (d) 是全样本、不作为裁决输入;审计量化了余量——
  过闸需 OOS Sharpe ≥ 1.40,已发布最好值 0.302。

**新增**
- 审计同时立了三张框架票:`qs-ctdi`(P1,DSR 闸两条绕过路径)、`qs-owbg`(P1,前视闸对月频
  组合 76% 失明)、`qs-pbbj`(PBO 死列 / 折入场换手免费 / 预算箱去均值 / plateau_ratio 全 NaN)。

## 2026-07-21 · 修复 quant.portfolio 公开 API 断裂 + 全仓 __all__ 契约测试 (#455)

**修复**
- `quant.portfolio.__all__` 宣称 `LotAllocation` 却从未 import(#442 的 lot-aware sizing 只加了
  `__all__` 条目),包级访问抛 `AttributeError`;`lot_allocate` 更是完全未导出。补上
  `from quant.portfolio.sizing import LotAllocation, lot_allocate` 并把 `lot_allocate` 加进 `__all__`。

**新增**
- `tests/architecture/test_public_api_contract.py`:遍历 `quant` 及其所有子包,断言 `__all__` 里
  每个名字都能解析、且无重复条目。这是**并行合并大量 PR 时才会出现的缺陷类**——调用方和测试都从
  子模块导入(`quant.portfolio.sizing`),从不走包门面,所以 pytest/mypy/ruff 全都抓不到。
  红队验证过:撤掉修复,测试精确报出 `['LotAllocation', 'lot_allocate']`。

## 2026-07-21 · 数据真相:NVDA 复权分歧根因判定,EODHD 无罪(qs-thq) (#459)

**新增**
- `quant.data.reconcile.check_split_boundary`:独立于任何供应商的 ground-truth 检验——给一个
  已知拆股的公开事实(日期+比例),验证一条已复权序列在该边界是否连续(无「漏拆股/重复拆股」
  的幽灵跳变)。`DomainReconcileReport.canonical_suspects_severe()`:多数决只在 corroborator
  的分歧同时**相关系数够低或单日振幅够大**(MO Kraft/PMI 分拆级)时才计入,过滤掉 NVDA 这类
  量级噪音(corr>0.999、maxΔ<1%)误报。
- `research/diagnose_nvda_adj.py`:NVDA 三源(EODHD/Yahoo/FMP)诊断 harness,`--live` 模式在
  fornax 实测复现;fornax e2e 缺失时诚实报 `FORNAX_E2E=BLOCKED`,不假绿。

**判决(qs-thq)**:NVDA 被 EODHD↔Yahoo/FMP 多数决标成 `canonical_suspects`,但拿 NVDA 两次真实
拆股(2021-07-20 4:1、2024-06-10 10:1)做独立验证,三源在两个边界**全部干净**——EODHD 复权无
罪。真正的分歧是 FMP 自己 2016-05→2020-03 的小幅(≤0.9%)复权惯例漂移(会自愈,同类噪音也出现
在 AAPL/MSFT/JPM 等 vs fmp)+ Yahoo 两天孤立小噪音的巧合叠加。详见
[研究总账](research-log.md#nvda-adj-divergence)。

## 2026-07-21 · v0.4 里程碑:闸门补全 · 构建缺陷自曝 · 评审浪潮 (#454)

**新增**
- [v0.4 里程碑页](milestones/2026-07-21-v0.4-gate-stack-and-review-wave.md):三天 50 PR / 46 票的完整
  复盘——六件闸门工具(#368–#373)落地即实战,抓出**我们自己的构建缺陷**;36 个 Cursor PR 逐个守门
  评审的发现;架构约束机器化;以及**实盘执行层成本/风控缺口**的诚实清单(P1:`qs-6b3` / `qs-jl1`)。
- 页内含四类分节供未来 agent 检索:**核心概念**(三种死法)/ **理论知识**(Roll·RU·CPCV·GP·BAB 等
  出处与验收)/ **术语**(构建死 / 实现 beta / 预算箱 / seam-only / weak-lead)/ **架构升级**(含
  tier 契约与更正流程的 mermaid 图)。

## 2026-07-21 · daily Prefect flow 切 BookSpec/LiveEngine 对账路径(qs-1yp.14)

**新增**

- `daily_flow(book=BookSpec(...))`:生产 rebalance 走与 `papertrack.run_track` 同一条缝
  (`BookSpec` → 解析权重 → `LiveEngine.tick`);可注入 `marks`/`target_weights`/`panel`/`asof`
  做 hermetic 跑,缺省从 DuckDB 取。新增 `book_engine` / `resolve_book_targets` /
  `rebalance_book` / `place_book_orders` / `_run_book_path`。
- 测试:`tests/scheduler/test_daily_book_live.py` 锁 `daily_flow(book=...)` 与 papertrack
  引擎装配同权重下持仓一致(hermetic twin)。

**变更**

- 旧 SMA crossover → paper orders 路径**真退役为 NON-PROD**:必须显式
  `sma_demo=True` 才可走(`__main__` 已改);仅传 `symbols=` 不再静默 fallback 到 demo——
  改为响亮 `ValueError`,堵住"忘记传 book= 时线上悄悄跑 demo 单"的误配置风险
  (`test_symbols_without_book_or_sma_demo_is_retired_not_silently_reachable`)。

**诚实边界**(review 时确认,均非本 PR 引入,均未收窄——留作后续票据)

- `daily_flow(book=...)` 每次调用都现建一个内存 `PaperBroker`(`initial_cash=cash`、
  空仓)——Prefect 调用之间**不持久化仓位/现金**。当前只验证了"权重解析 → 单次 tick"
  这条机制与 papertrack 装配一致;要真正当作可重复调度的每日 production 任务跑,还需要
  接一个跨调用持久化的 broker/账本(候选:qs-1yp.3 的 `TradeDB`),否则每天都会从零
  现金重新买入目标权重。
- 新 BookSpec 路径(`rebalance_book`/`place_book_orders`)是裸 `LiveEngine.tick`,**不**
  像同文件里的 SMA 路径那样接 `ProtectionManager`/`protected_tick`(qs-1yp.16)——因为
  AC 要求与 `papertrack.run_track` 装配严格一致,而 papertrack 本身也未接 protections。
  结果是:即将退役的 demo 路径反而比新 production 路径多一层回撤/锁定保护。跟进票据
  应让 book 路径与 papertrack 一起补上 protections,而不是各走各的。

(#448 qs-1yp.14)

## 2026-07-21 · predicted↔realized 风险校准日巡(qs-1yp.8)

**新增**

- `quant.risk.calibration_patrol`:把既有 `quant.risk.calibration.predicted_vs_realized`
  (causal 滚动窗口,`[:t]` 训练预测 `(t, t+window]` 已实现波动,零新数学)包成
  `DefaultCalibrationMonitor`+`CalibrationReport`(ok/warn/fail);`file_calibration_sink`
  写 `calibration_alerts.jsonl`。
- daily flow `evaluate_risk_calibration`/`run_risk_calibration` + 可选 `calibration_inputs`:
  任一 book `fail` 让 `risk-calibration` routine 不 ok,汇入统一 alert 流。
- desk `GET /desk/calibration` + `desk/health` 聚合 calibration JSONL(只读投影,复用
  `DeskProjection`/`FileDeskProjection`,不在请求路径重跑 monitor)。

(#441 qs-1yp.8)

## 2026-07-21 · Wallets 资本政策接入 run_track (qs-1yp.15)

**新增**

- `BookSpec.wallets` / `WalletsConfig`:`run_track` 在每次 `LiveEngine.tick` 前 compose
  `Wallets.size_targets`(与 `research/wallets_dryrun.py` 同缝);yaml 经
  `WalletsConfig.from_mapping` + `config/books/wallets_example.yaml` 可配。
- 定仓只收缩 gross、永不杠杆放大;落盘/对账权重为 *sized* 书,对账仍量执行缝而非资本政策。
  只调整同一 `LiveEngine.tick` 入参的**权重**(fractional),不改 `tick`→`BrokerRouter`→
  broker 这条既有提单路径本身。**已知缺口(此 PR 未新增、未收窄,review 时确认)**:该
  papertrack/`LiveEngine` 路径目前没有手数取整(A股 100)也没有 `cost_profile` 佣金/
  印花税——两者只在 `backtest/book_engine.py`(向量回测引擎)与 `portfolio/sizing.py` 里有;
  paper 路径目前只有 `PaperBroker.slippage_bps`。

(#449 qs-1yp.15)

## 2026-07-21 · Almgren-Chriss 轨迹接入 LiveEngine 分批下单(qs-1yp.20)

**新增**

- `quant.execution.engine.AcBatchConfig`(可选,默认 `None`):`|delta|` notional 超过
  `large_notional` 时,把孤儿 API `optimal_execution_trajectory` 接进 `LiveEngine.tick`,
  切成多拍子单;切片和精确等于父 delta(浮点误差压在末片);`risk_aversion=0` ≈ TWAP,
  目标反向翻转时丢弃在制品排程按当前残差重排;`n_periods<=1` 退化为单笔市价单。
  不引入第二套 OMS——仍是 router → broker 一条提单路径。
- `quant.execution` 导出补 `AcBatchConfig` / `LiveEngine` / `TickResult`,
  `tests/integration/test_public_api.py` 锁定该表面。
- 测试:`tests/execution/test_ac_live_batch.py`(阈值旁路 / 多拍求和 / risk-averse
  前载 / 卖出清仓 / paper e2e)。
- 修复:rebalance band(`min_trade_notional`)只在**启动新交易**时门残差,排程一旦
  在制品(in-flight)就不再逐拍重新过 band——否则残差随拍数递减到只剩末片大小,或单个
  切片本身,都可能被 band 静默拦下、永久丢单,破坏"切片和 = delta"这条契约。回归测试见
  `test_min_trade_notional_bands_the_residual_not_each_ac_slice`。

(#450 qs-1yp.20)

## 2026-07-20 · US providers 自加载路径(EDGAR/FINRA/macro)(qs-7ob)

**变更**

- `FundamentalProvider`(US)/`ShortInterestProvider`/`MacroProvider` 补 lazy `_load()`:
  未注入 records/events/series 时分别回退 `EdgarFundamentalSource` /
  `finra.load_short_interest` / `macro_panel`——对齐 CN peer 的「加进队列零改动」。
- `resolve_bundle` 优先解析 `ohlcv`,从 `close` 推导 `dates`/`codes` 下传给后续
  provider(显式 kwargs 仍优先)。
- 测试:`tests/alpha/test_fundamental_provider_us.py`、
  `tests/alpha/test_short_macro_providers.py`(autoload + axis 下传)。

(#423)

## 2026-07-21 · LiveEngine 心跳环 + Trade DB(G1.5 / qs-1yp.3)

**新增**

- `quant.execution.heartbeat.LiveHeartbeat`:外环 while/cron 心跳,每拍调用既有
  `LiveEngine.tick`(不另起第二套 OMS),再把 submitted 订单记入 Trade DB。
- `quant.execution.trade_db.TradeDB`:sqlite 持久化 orders/fills(freqtrade
  `persistence` 对应物);主键 `order.id`,重放幂等。与 experiment ledger 分职
  (成交账本 ≠ 研究 verdict)。
- 测试:`tests/execution/test_trade_db.py` + `test_live_heartbeat.py`(paper 券商
  端到端一笔成交 + while `max_ticks` 环)。

(#437 qs-1yp.3)

## 2026-07-21 · 借券/HTB 数据轴(securities lending 缝)

**新增**

- `quant.data.lending`:`pit_lending_panel`(vendor 事件 → PIT 宽 panel,复用
  `shortdata.panels.pit_align` 同一无前视契约:`asof_date` 起可见后 ffill)+
  `borrow_cost_bps`(panel 缺失/空 → `None`,策略据此跳过)。
- `alpha.providers.LendingProvider`(`provides=("lending",)`):`borrow_fee_bps`
  (+ 可选 `utilization`)panels,进 `resolve_bundle`。**诚实声明:尚无接线的
  lending vendor**(IHS Markit / DataLend 皆付费),当前仅注入事件可用——见
  [docs/data/htb-lending-axis.md](data/htb-lending-axis.md)。区别于策略级
  `borrow_bps_per_year` 常量与 `ShortInterestProvider`(拥挤度)。G5.6 / `qs-1yp.12`。

(qs-1yp.12;#443)

## 2026-07-20 · Jungle autoloop cron(propose→queue→mutate)

**新增**

- `quant.experiment.jungle_autoloop.run_autoloop`:无人值守一轮
  proposer → `run_queue` → ledger → REJECT 变异再提;campaign `n_trials` 诚实;
  `dry_run` 只规划不落账;搜索分永不冒充判决。
- `run_alpha` 识别 `source="jungle"` / `extra.dialect=jungle`,走 jungle DSL
  `evaluate` 再进同一 `panel_signal` 闸门(不另起第二套队列)。
- Cron / Prefect 入口:`quant.scheduler.flows.jungle_autoloop` + CLI
  `quant jungle-autoloop --dry-run`。

Related: `qs-1xb`(zoo Prefect 并行)、`qs-g6c`(RD-Agent)不在本切片。
详 [Alpha-Jungle](ideas/alpha-jungle-llm-mcts.md) · [HF×AI gap G2.2](architecture/hf-ai-gap-plan.md)。

(#438)

## 2026-07-21 · ProtectionManager 接入生产调度(qs-1yp.16)

**新增**

- `quant.execution.protections.protected_tick` + `default_live_protections`:生产 tick
  协议 `manager.update → locked_symbols → LiveEngine.tick(..., locked=)`(freqtrade
  Worker 式外环);锁定期禁开仓/加仓、**仍允许减仓与退出**,e2e 覆盖 `MaxDrawdownStop`。
- daily flow `place_paper_orders` 重写为 LiveEngine 对账路径并默认注入
  `flow_protection_manager()`;RiskManager 每单照跑(无旁路)。**诚实边界**:Trade DB
  (qs-1yp.3)落地前无持久 equity 曲线,回撤锁在生产里暂不可触发,协议先行。

(#444 qs-1yp.16)

## 2026-07-21 · Tick/LOB 可选微结构缝(非 SoT)

**新增**

- `quant.data.tick`:`TickLobSource` ABC(`fetch_ticks` → `[ts,price,size,side]`,
  `fetch_lob` → `[ts,bid_px,bid_sz,ask_px,ask_sz]`,UTC 升序;`is_sot=False` 恒定)+
  纸面/录制回放适配器 `RecordedTickLobSource`(内存 dict 或
  `<root>/<symbol>/{ticks,lob}.parquet`)。**不进** `ingest._SOURCE_BUILDERS` / 市场 yaml,
  默认 `raw→bars→panel` 路径不变(契约测试锁死)。缝地图见
  [seams](architecture/seams.md);G5.5 / `qs-1yp.11`。

(qs-1yp.11;#430)

## 2026-07-20 · promote 诚实前置闸默认开(require_honesty=True)

**变更**

- `promote(..., require_honesty=True)` 现为默认(G1.3 / qs-1yp.1):研究幸存者先过
  `honesty_report`(Lo 校正 Sharpe / PSR / MinTRL / Harvey-Liu haircut)才掏钱跑执行闸;
  显式 `require_honesty=False` 可关(legacy 逃生舱)。双闸 AND 语义不变。
  见 `experiment/promotion.py` + `tests/experiment/test_promotion_honesty.py`。

(#435)

## 2026-07-20 · CCXTBroker 精度/最小名义对齐(qs-1yp.17)

**新增**

- `CCXTBroker.market_info` + `submit` 路径:`amount_to_precision` /
  `price_to_precision` 按交易所 market 元数据 round qty/限价;低于
  `limits.amount.min` / `limits.cost.min` 本地 `ValueError` 拒单,不打 venue
  ——沙盒不再因精度/最小名义 400(freqtrade §6 B4 / Wave2.4)。异于订单状态机
  (`qs-8ps`)与 maker/taker post-only(`qs-k0v`)。
- 测试:`tests/broker/test_broker_adapters.py` hermetic mock markets(无网络)。

(#445 qs-1yp.17)

## 2026-07-20 · 研究 OS Web 漏斗投影(triage / jungle·queue / promote)

**新增**

- `GET /api/reports/research-os`:只读投影 triage 队列深度(`raw − verdicts`)、
  `research/aj_*.json` jungle + ledger `aq_*` 最近跑、`family=promotion` 漏斗计数
  (candidates / research PASS·REJECT / `*_confirmed`)。空态 200;不调用
  `promote` / `triage-apply` / `run_queue`(禁止第二写路径)。
- 前端 `/reports/research-os`「研究 OS 漏斗」页(对齐 desk/insights Card 模式)。
  desk 仍只管 decay;insights 仍拒建票。见 [capabilities](reference/capabilities.md) ·
  [vs-mainstream](architecture/vs-mainstream.md)。票 `qs-1yp.21`。

(#452)

## 2026-07-20 · crypto maker/taker 执行政策缝(post-only)

**新增**

- `quant.execution.policy.ExecutionPolicy`(+ `OrderIntent`):Strategy↔Broker 一等公民
  单型政策(taker / maker / post_only)。`plan_order` 产出 MARKET vs LIMIT+`post_only`;
  `to_execution_model` / `savings_bps` 接到既有 `ExecutionModel`(crypto.perp post-only vs
  taker = 8 bps/边);`LiveEngine(policy=...)` 可选接入,缺省仍是纯 MARKET tick。
  `requires_fill_simulation()` 显式闸住诚实排队风险评估——PaperBroker 无排队位置/无
  post-only 拒单模型,回测 maker 节省是乐观上界;前置票 `qs-m7l` 完整成交路径落地前
  **不做伪 e2e**。
- `Order.post_only`;`CCXTBroker.submit` 在 flag 时传 ccxt `params={"postOnly": True}`。

**2026-07-22 更新(qs-yjt6,见下方条目)**:上述 8bps 是 `maker_fill_prob=1.0`
假设下的乐观上界——`PaperBroker` 补齐排队位/拒单模型后,同一公式喂入**实测**
fill_prob 测出约 4.8bps(诚实排队场景下)。**判决:方向对、量级乐观**——post-only
仍净省钱,但不到声称的 8-10bps。

(#417 qs-k0v)

## 2026-07-20 · 定时 triage agent(rubric→verdict→bd)(qs-1yp.5)

**新增**

- `quant.scout.rubric`:**可测**判决核(bd 去重 / scoreboard 饱和 / formula 存档 /
  tooling 拒绝 / 小容量 tier-1 accept),上下文注入、零网络。
- `quant.scout.agent.run_triage_agent`:消费 `triage_queue` → rubric → `apply_verdict`;
  reject **留痕**;`reviewer` → bd actor `scout-triage:<name>`(`BEADS_ACTOR` 可覆盖)。
- Prefect/cron:`quant.scheduler.flows.triage`(`scout-triage` flow)+ CLI
  `quant triage-run`。

(#447)

## 2026-07-20 · 订单状态机显式化(in-flight 确认屏障)

**新增**

- `quant.broker.order_state`:把「已提交、未 ack」建模为 `OrderStatus.SUBMITTED`,对
  in-flight 订单的 `cancel`/`modify` 抛 `InFlightBarrierError`(状态机拒绝),不再依赖
  venue 报错兜底;venue-acked 挂单用 `OrderStatus.OPEN`。
- Paper 切片:limit 进 `SUBMITTED`,`acknowledge` → `OPEN` 后才可改/撤;resting OPEN
  单 touch-fill / expire / chase 与 qs-m7l 词汇对齐;`BrokerRouter` 补
  `cancel`/`modify`/`acknowledge` 路由。同步 live 适配器(CCXT/Alpaca)在拿到 venue
  响应后落到 `OPEN`/`PARTIAL`/`FILLED`,不把本地账本留在 in-flight。

(#414)

## 2026-07-21 · promote 支持 book_e2e 双形状(qs-1yp.18)

**新增**

- `BookCandidate` + `promote(..., book_warn_gap_bps=)`:XS book 幸存者走
  `book_e2e_check`/`BookNautilusEngine`;`PromotionResult.cagr_gap_bps` 记录 CAGR 差;
  单标的 `Candidate` 路径不变。

(#446 qs-1yp.18)

## 2026-07-21 · 研究状态机 checkpoint/HITL(包现有 CLI)

**新增**

- `quant.experiment.research_loop`:durable 漏斗
  `harvest→triage→propose→gate→promote→patrol`,JSON checkpoint、HITL
  `approve`、`replay()`;相位只调现有 CLI(`scout-harvest` / `triage-queue` /
  `experiment`),**不**产生 PASS/REJECT(ADR-0007,票 `qs-1yp.6` / G2.4)。
- CLI:`quant research-loop {status,tick,approve,replay}`(默认 checkpoint
  `research/ops/research_loop.json`)。

(#439 qs-1yp.6)

## 2026-07-21 · qlib_lab P3 无人值守闸门环

**新增**

- `quant.experiment.qlib_gate_loop`:vault 挖矿幸存者 → `gate_vault_factor`(``n_trials``=
  mine ``n_candidates``)→ ledger;支持 ``--dry-run``;无绕闸出口。
- `scripts/qlib_gate_loop.py` cron 入口 + hermetic ``--synthetic``(无 fornax)。
- `qlib_lab/configs/synthetic_gate_hermetic.yaml` 合成 recipe 形状。

异于 jungle autoloop(`qs-1yp.4`)/zoo queue(`qs-1xb`)/RD-Agent(`qs-g6c`)。
全量 fornax CN panel e2e 仍需宿主机 data_lake——见票 note。

(#451 qs-1yp.22)

## 2026-07-21 · DecayMonitor 日巡 → notify 告警通道(qs-1yp.2)

**新增**

- `alert_decay_sink` / `FilteringDecaySink` / `FanoutDecaySink`:日巡出口把全部
  `DecayReport` 写入 `decay_alerts.jsonl`(desk 24h 健康条),仅 ``warn``/``fail``
  超阈值扇出到 notify(console + 可选 webhook)。不写 reconcile→ledger(留给
  `qs-av1`)。见
  [DecayMonitor 设计](superpowers/specs/2026-07-18-decay-monitor-tracking-supervisor-design.md)。

**变更**

- `daily_flow` patrol **始终**跑 `promoted-decay`(空输入 → `ZERO — promoted-decay`
  心跳进 `routine_alerts`);`webhook_url` 同时喂 routine 与 decay 告警通道。
  Prefect:`prefect deployment run daily-signal`。

(#436 qs-1yp.2)

## 2026-07-20 · Alpha League:vault 信号共享 + 低相关组合入口(G2.5)

**新增**

- `quant.experiment.alpha_league`:内部信号目录(`signal_catalog` 读 vault meta)、
  策略/因子收益流相关矩阵、`select_low_corr`、一键 `feed_ensemble` /
  `feed_gate_book`(复用既有 ensemble + gate_book,不另起平行 API)。
- 文档:`docs/reference/alpha-league.md`;capabilities / signal-ensembling / gap-plan G2.5
  标落地。测试:`tests/experiment/test_alpha_league.py`。

(#440 qs-1yp.7)

## 2026-07-20 · 容量感知 CIO 资本分配(F4 上界进 allocate)

**新增**

- `quant.portfolio.allocation.apply_capacity_bounds`:按 F4 `capacity_usd / firm_nav` 封顶
  pod 权重,溢出资本按 headroom 瀑布重分——**上界缩放,不是杀闸**(propshop 纪律)。
- `allocate(..., capacity_usd=, firm_nav=)` / `gate_book(..., capacity_usd=, firm_nav=)`:可选
  接线;缺省行为与旧路径兼容。书级 hermetic 测试见
  `tests/portfolio/test_allocation_capacity.py`。细节:[Pod book](architecture/citadel-pod-book.md)。

(#442 qs-1yp.9)

## 2026-07-20 · GeckoTerminal Solana 链上 DEX OHLCV 评估适配器(qs-dhj)

**新增**

- `quant.data.sources.gecko_src.GeckoTerminalSource` — Solana DEX pool OHLCV 的**评估级**
  `DataSource` 薄适配器(hermetic 测试注入 `httpx.MockTransport`,不依赖 live API):
  UTC 排序去重、显式 `[start, end]` 截窗、未知 timeframe/缺 `pool_address` 响亮报错。
  **非 SoT、不进 `_SOURCE_BUILDERS` 默认分派**;主池选择偏差/生存偏差/raw 归档路径未解决前
  不得用于研究结论,kill/caution 清单见
  [GeckoTerminal Solana 评估](data/geckoterminal-solana-eval.md)。PR #404。

## 2026-07-20 · OpenBB yfinance 5m 日内路径(qs-oie)

**新增**

- `OpenBBSource` 的 `_interval` 映射补 `"5m"`,`timeframe="5m"` 经 yfinance 零 key 取 5 分钟
  bars(实测 SPY 3042 行);归档路径 `raw/openbb/yfinance/equity_5m/`(`OPENBB_YF_5M_DATASET`)
  + 契约 `openbb.equity_5m`。深度上限 ~60 日历日(`YFINANCE_INTRADAY_MAX_LOOKBACK_DAYS`),
  只能前向归档不可回填;仍为 opt-in,不改任何 `markets/*.yaml` 默认源,不替代 fornax EODHD 5m。
  解锁 expiry-day 等短窗日内研究(qs-16q)。细节见 [OpenBB 接入 §5.1](deep/openbb-integration.md)。
  PR #381。

## 2026-07-20 · 数据源 registry 收敛为单轨(qs-dzl)

**修复**

- 删除 `OpenBBSource` 的 import-time 自注册旁路，并用契约测试锁定
  `config/markets/*.yaml → _SOURCE_BUILDERS → registry → default_source_for` 的唯一生产路由；
  OpenBB 继续作为显式构造的 opt-in adapter，不会静默替代 fornax raw SOT。PR #405。

---

## 2026-07-20 · 顶部检测 overlay 层 + 首个逐股净增发因子

**新增**

- `quant.strategy.top_overlay.TopOverlay`(新模块 `src/quant/strategy/top_overlay.py`):把任意
  `(dates,)` 的 [0,1] 顶部风险态变成因果的 `construct=` 钩子,镜像 `MacroRegimeOverlay` 的形状。
  状态**当天发出**,一根 bar 的滞后由 overlay 自己施加——当天喊顶最早次日才动仓位,不依赖调用方
  自觉;NaN/暖机读作 risk-on,绝不在数据缺口上减仓。测试断言零态逐位复现裸 book、末日状态无法
  回溯影响任何权重。
- `quant.alpha.top_states`(新包):三个诚实的市场级顶部态——发行供给(EDGAR 申报强度 z)、
  新闻弹性(横截面情绪→次日收益弹性塌陷)、资金费饱和(永续杠杆拥挤),各自继承其数据轴的 PIT 死线。
- `quant.alpha.net_share_issuance`(新模块):本仓**首个逐股净增发/稀释因子**——
  `−Δlog(PIT 在外股本)`,股本在四个 companyfacts 概念间按优先级兜底,PIT 死线 = 每条事实的
  `filed_date`,暖机期返回 NaN 而非 0.0(给 0 会让未测名字冒充"确实未增发"混进排序中位)。
  此前仓内只有 Ken French 的聚合十分位**收益序列**,从无逐股构造。
- 评测台 `research/top_overlay_e2e.py`:一次调用把任意顶部态对着预声明的笨三件套
  (MA200 / 回撤保护 / 波动率目标)过 `run_experiment(stack="overlay")` 的净增益闸;
  台子本身用前视 oracle 阶跃态验过(ΔSharpe +0.31),证明它**看得见**真实的顶部择时边际。
- 失败取证台 `research/top_state_diagnosis.py`:lift(触发日与最痛十分位的重合度)/ 峰后
  lead-lag / 条件前向收益——把"为什么 REJECT"从叙事变成可测量。

**变更**

- `docs/ideas/` 新增两页讲解([逃顶](ideas/bull-top-detection.md) /
  [净增发](ideas/net-share-issuance.md)),六个新 ledger family 在 `config/docsgov.json`
  的 `ideas.pages` 登记(五个市场变体共用逃顶页)。

研究结论(四市场 REJECT、评分窗口只覆盖后半段导致 2008 从未被评分、供给轴是尾部预测器而非
收益预测器)不进本页——见 [研究总账](research-log.md)、`research/top_detection_milestone.md`
与 `research/rejected/`。PR #399。

---

## 2026-07-20 · phantom 闸加成交量交叉验证:分清真崩盘与复权 artifact(qs-1i0)

**问题**:`panel_phantom_move` 对一切 |日收益|>50% 一律 FAIL——生存者无偏面板必然含真实崩盘/逼空
(SIVB/FRC/OXY/APA 等),闸区分不了「真事件」与「未复权拆股/spinoff 台阶」(NBL/DHR/ARNC/RRD)。

**修复**

- 有 `volume` 面板时按票内指纹「放量=真,无量台阶=artifact」佐证:同日量 ≥3×(可配)60 日中位数
  → 降为信息性 `panel_real_jump` WARN 留在面板;量平常/当日 NaN/无 volume 面板 → 维持保守 FAIL。
  live 地面真相:SIVB 2023-03-09 真崩 47.2× 中位量 vs AAPL 拆股日 raw 打印 1.5×——3× 阈值稳居两类之间。#402
- 阈值 `>` 改 `>=`:整数价 2:1 未复权拆股恰好 −50%(票内 NBL 案例 34.50→17.25),严格不等号会漏放。#402

方向 (1)(fornax raw 归档侧修复/黑名单 8 名)仍留在票上。11 个新 hermetic 测试;tests/data 全套 569 绿。
---

## 2026-07-20 · Desk 只读投影 adapter(DecayReport / 健康条)

**变更**

- `quant.experiment.desk_projection`:收拢 decay/routine JSONL + ledger →
  `DeskHealthSnapshot` / `DecayEvidence` / `ReportCard` 的只读缝
  (`DeskProjection` Protocol + `FileDeskProjection`);path/JSONL 细节不再散落在
  web 路由。
- `quant.web.routers.desk` 只依赖窄投影接口(缺文件仍空 200);测试经
  `_projection` 注入 tmp paths。票 `qs-9hj`(epic `qs-9i7`)。#409

## 2026-07-20 · 模块依赖图构建时自动生成(import AST → mermaid)

**新增**

- `quant.docsgov.module_graph`:AST 扫描 `src/quant` 顶层包 import 边 → 确定性
  mermaid;`mkdocs_hooks/module_graph.py` 在 `mkdocs build` 注入
  `docs/architecture/module-graph.md` 的 AUTOGEN 区。**生成边是 SoT**;DeepWiki /
  LLM 图仅叙事。漂移闸:`tests/docsgov/test_module_graph.py`。与 `qs-gkh`
  (import-linter 契约)概念协同、实现独立。#408

## 2026-07-20 · Nautilus/Paper limit 不成交路径(FillModel / resting LIMIT)

**新增**

- `NautilusEngine`：`prob_fill_on_limit` + `order_type="limit"` replay（GTC LIMIT，
  `limit_offset_bps` 被动挂价）+ `_make_fill_model()` 显式接线 Nautilus
  `FillModel`。resting-on-price 时 `prob_fill_on_limit=0` **不会**静默全成
  （qs-m7l；解锁 qs-k0v maker 排队风险诚实评估）。
- `PaperBroker`：LIMIT 挂单 resting（`OPEN`），`set_mark` 触价成交；可选
  `limit_expire_marks` / `chase_on_expire`（超时撤单或转市价）。缺 `limit_price`
  仍 REJECT；提交时不再假设立刻全成。

**测试**

- `tests/broker/test_broker_paper.py`（rest / touch / expire / chase）
- `tests/backtest/test_nautilus_fill_model.py`（FillModel mock + optional nautilus
  integration）

 (qs-m7l) #411

## 2026-07-20 · 审计类型下沉:`GateResult`+`Severity` → `core.audit`

**变更**

- 新增 `quant.core.audit`:承载跨包审计词汇 `Severity` 与 `GateResult`,拆掉
  `data.fundamentals.quality → experiment.gates` 造成的 data↔experiment 环。
- `data.quality` / `experiment.gates` / `experiment.capacity` 改为消费该模块;旧路径
  (`from quant.data.quality import Severity`、`from quant.experiment.gates import GateResult`)
  仍 re-export,行为不变。
- 更新 [模块依赖图](architecture/module-graph.md):去掉 `data -.-> experiment`。
  契约测试:`tests/core/test_audit_contracts.py`。
  **协调 qs-gkh:** 合入后必须删除 `.importlinter` 里三处
  `quant.data.fundamentals.quality -> quant.experiment.gates` ignore(只减不增)。

(qs-5aq) #410

## 2026-07-20 · OSAP zoo loader 确认暂不做(qs-aec)

**变更**

- [公开 alpha 库](reference/public-alpha-libraries.md):明确 **Chen-Zimmermann OSAP 无一等公民
  `load_osap`/`FactorSpec`**,票 `qs-aec` **确认暂不做**(缺 PIT 字段覆盖 +
  `compute_library` 仅 OHLCV 缝);jungle `seeds_crossmodal` 仅命名先验 ≠ zoo。
- [因子目录](deep/factor-catalog.md):九源表注明 OSAP 不在 catalog origins。#406

## 2026-07-20 · 实测 TCA 闭环(三价 fill → cost_profiles)

**新增**

- `quant.execution.tca.FillTCA`:每笔 fill 记 decision / arrival / fill 三价,派生
  delay / trading / implementation-shortfall(bps,侧向符号)。
- `aggregate_fills_to_profiles` + `write_cost_profiles`:按 `market × scenario` 聚合
  回填 `cost_profiles.csv`(fee 保留费率表;spread←median trading;impact←median delay)。
- `LiveEngine.tick(..., scenario=)` 与 `PaperBroker` 在成交路径上戳三价;
  `TrackResult.fills` 暴露 PaperTrack 回放的 TCA 轨迹。

详见 [交易成本与价格](deep/costs-and-prices.md)#9。beads `qs-lop`。#412

## 2026-07-20 · import-linter 包级 tier 契约(qs-gkh)

**新增**

- `dev` extra 接入 **import-linter**(grimp);根目录 `.importlinter` 把
  [`module-graph.md`](architecture/module-graph.md) 的 tiers 写成
  layers / forbidden / independence / acyclic CI 契约(`uv run lint-imports`,
  CI `quality` job 同跑)。**不装 tach**。
- 禁止边至少 `data↛experiment`、`alpha↛web`;`data→experiment` **零 ignore**
  (qs-5aq GateResult 下沉已先合,#410;其余环 ignore 只减不增)。
- 保留 `tests/data/test_layer_discipline.py`(raw 路径 AST);契约存在性 /
  已知环 ignore 由 `tests/architecture/test_import_linter_contract.py` 钉死。

(qs-gkh) #413

## 2026-07-20 · 研究记分板动态渲染(ledger → mkdocs)

**新增**

- `quant.experiment.report.scoreboard_markdown`:把 committed ledger 经既有
  `scoreboard()` 投影成 stack 分段 Markdown(中文导读 + 相关页面/深入阅读页脚),
  与 CLI `quant scoreboard` / web `/reports/scoreboard` **同口径**——不另起第二套
  记分板 API。
- `mkdocs_hooks/live_research.py` 新增构建时虚拟页 `live/scoreboard.md`(研究实况
  nav);agent **禁止手抄/手改表体**,只写 `research/ledger/*.parquet`。研究总账 /
  for-agents 已改指针。

(#395)

## 2026-07-20

- **docs(audit):** 给量化研究 / 思路库 / 日记·里程碑 / 参考 / Agent 轨收尾——导航编号、假声明降级(FX value 非 lead、OSAP 未接入)、相关页面+深入阅读、研究实况/报告生成器中文导读页脚、emoji 清洗、`work-in-flight` 刷新。

(#376)

## 2026-07-20 · factor budget 入 QP:`constrained_mean_variance`(qs-rgq,PR #419,supersedes #378)

**新增**

- `constrained_mean_variance(..., factor_budget=...)`:把 `|Bᵀw| ≤ c` 作为凸盒约束接进
  换手约束 MV QP(票 `qs-rgq`;qs-2xm 投影路径的 QP 孪生,spec §3 path b)。标量广播 /
  `{factor: cap}` mapping(缺省=不设限);`factor_budget=0` 与 `factor_neutral=True` 重合
  ≤1e-6;`factor_neutral` 与 `factor_budget` 互斥。仍走已有 `[opt]`/cvxpy,无新依赖。
- Hermetic 测试扩 `tests/risk/test_constrained_mv.py`:盒约束满足、budget=0 归约、紧约束
  绑定+效用代价、per-factor mapping、与换手联合、未知/负预算/互斥报错(无 cvxpy 也可跑)。

## 2026-07-20 · 研究契约下沉:`SignalFn` + `purged_embargo_split` → `core.research`

**变更**

- 新增 `quant.core.research`:承载跨包研究契约 `SignalFn` 与 `purged_embargo_split`,拆掉
  `strategy⇄backtest`(类型别名)与 `backtest↔experiment`(懒导入 splitter)双环。
- `strategy.adapter` / `backtest.engine` / `experiment.splits` 改为消费该模块;旧路径
  (`from quant.backtest.engine import SignalFn`、`from quant.experiment.splits import
  purged_embargo_split`)仍 re-export,行为不变。
- 更新 [模块依赖图](architecture/module-graph.md):去掉 `strategy → backtest`;保留
  `backtest → strategy`(`ExitPolicy`)。契约测试:`tests/core/test_research_contracts.py`;
  `.importlinter` 相应 shrink(qs-8sq 两条 acyclic ignore 移除)。

(qs-8sq, #421)

## 2026-07-20 · Michaud 重采样前沿(long-only QP / cvxpy)

**新增**

- `quant.risk.resampled_frontier` + `long_only_min_variance`(`src/quant/risk/robust.py`):
  Michaud (1998) 重采样有效前沿——按 `sample_size` 参数化抽样 `(μ,Σ)`(MVN + Wishart),
  每抽一次解 long-only 均值-方差前沿(GMVP → 最大收益),按 rank 平均权重;随机性强制
  `seed`(同 seed → 逐位可复现)。判别性验收:病态 Σ 上重采样 GMVP 比 plug-in long-only
  GMVP 更分散(更小 L∞、更多非零)。
- **依赖决策**:long-only min-var 是凸 QP,走已有可选 extra **`[opt]` / cvxpy**(Clarabel);
  mean-CVaR 仍保持 scipy-only LP。缺 cvxpy 时 `RuntimeError` 指向 `uv sync --extra opt`,
  CI 不装 `[opt]`、相关测试 `requires_cvxpy` SKIP(镜像 `constrained_mean_variance`)。
- 测试 `tests/risk/test_michaud.py`:Michaud 性质 + 逐位确定性 + 预算/long-only + 缺依赖
  报错 + 入参校验。

(票 `qs-4m3`;qs-s9g 延后路径补齐。PR #425)

## 2026-07-19 · CROSSMODAL_SEEDS → proposer few-shot 先验(qs-qg3)

**变更**

- `seeds_crossmodal.FIELD_REQUIREMENTS` + `CrossModalSeed.requirements`:panel 键
  (`net_income`) 映射到 `resolve_bundle` 轴(`fundamental`),种子可驱动 bundle 解析。
- `mine()` 把适用种子公式注入 `RefineRequest.zoo_examples`(种子优先于 zoo.top),
  跨模态搜索从 iteration 0 起就有文献先验;OHLCV-only 不变。
- 测试:`tests/test_jungle_crossmodal_seeds_wiring.py` + proposer 侧 requirements 契约。

(#422)

## 2026-07-20 · OpenBB FMP 基本面 live 源(探索轴)

**新增**

- `OpenBBFundamentalSource` 默认 `fetch_fn=None` 时走 live
  `obb.equity.fundamental.ratios` / `metrics`(provider=fmp):ROA/EV/margin 等质量·价值
  探索可免 EODHD All-In-One $99 升档;无可靠 `filed_date` → 仍禁 `pit:true`,生产 PIT
  继续 EDGAR。详见 [OpenBB 集成](deep/openbb-integration.md)。
- `to_fundamentals` 识别 FMP 的 `period_ending` 列;测试全部 mock、零网络。

(#424)

## 2026-07-19 · F1 非参 size-decile 暴露(横截面残差清洁器)

**新增**

- `style_exposures(size_decile=True, n_size_deciles=10)`(`risk/exposures.py`):按日
  `ln(市值)` 等计数分桶,产出 `size_decile_0`…`size_decile_{n-1}` 一热面板(0=最小市值)。
  默认关、需 `size=True`;与行业哑变量同位置(标准化之后、不 z-score)。A 股 size–收益极度
  非线性时,线性 size + Barra NLS 仍会把尾部溢价误记成 specific——decile 列把*横截面*
  attribution 尺子收紧。判 skill 仍用时序 `spanning_regression`(已给诚实答案);本能力是
  可选工程清洁器(票 `qs-e2j`)。
- `market_exposures(..., size_decile=, n_size_deciles=)`:kwarg 覆盖或读 yaml
  `risk.size_decile` / `risk.n_size_deciles`(缺省 False/10);白名单不误杀 `size_decile_*`。
- 测试:8 个暴露契约 + 1 个 hermetic e2e(阶跃 size 溢价 → decile 设计 |specific| ≪ 线性+NLS)
  + 2 个 market 接线。

(票 `qs-e2j`。PR #426)

## 2026-07-19 · 危机成本压力档(cost × macro_risk_state)

**新增**

- `quant.risk.crisis_cost`(票 `qs-g7i`):对 promoted book 用因果
  `macro_risk_off_score` 驱动点差乘数 **平静 1× / 警戒 3× / 危机 10×**(事前定死不调参),
  只放大 `spread_bps`,fee/impact 不动;出口 `crisis_cost_stress_report` 一页对照
  base / state_linked / static_alert / static_crisis(`sharpe` / `total_return` /
  `max_drawdown` / `mean_spread_mult` + `tier_days` + 信息性 `survives_crisis`)。
- **报表非闸门**:`CrisisCostStressReport.is_kill_gate=False` 恒成立,不接入 `promote`
  ——与 capacity(F4)"只报上界"同精神(scout execution-layer gap 3)。
- 测试 `tests/risk/test_crisis_cost.py`;能力表见
  [capabilities](reference/capabilities.md)。

(票 `qs-g7i`。PR #427)
## 2026-07-20 · 滚动重估 walk-forward(参数漂移曲线)

**新增**

- `run_experiment(..., reestimate="once"|"rolling", signal_factory=..., param_grid=...)`
  (票 `qs-rp0`):在每个 purged 训练窗内重估网格参数、只交易随后 OOS 折并拼接——Davey
  walk-forward 的 purge/embargo 版。`detail["param_drift"]` 给出逐折所选参数 + IS/OOS
  Sharpe;`decay` 闸(WARN)与 `detail["sharpe_decay"]` 回答「重估流程能否持续产出」。
- 新模块 `quant.experiment.walk_forward`(`reestimate_oos_returns` / `select_params` /
  `grid_size`);默认 `reestimate="none"` 路径字节级不变。
- 验收:`tests/experiment/test_walk_forward.py`——合成参数漂移数据上 once-fit PASS,
  rolling 暴露衰减且 `param_drift.window` 跨折变化。见
  [实验框架参考](reference/experiment-framework.md)。

(票 `qs-rp0`。PR #416,supersedes #397)

## 2026-07-20 · gate_book 候选 family 边际贡献报告(qs-r0c,PR #418,supersedes #391)

**新增**

- **`gate_book(..., candidates=, test_weights=)` 报告层接线**(接 #306 的
  `marginal_contribution` 分解):可选 `candidates` 对已分配 `firm_return` 跑
  `candidate_marginal_contributions`,把收益驱动 vs 分散化驱动 + 固定测试权重 ΔSharpe
  写入 `BookResult.detail["marginal_contributions"]` / `marginal_contribution_report`。
  **不改 verdict、不参与杀闸**——增量持仓决策的审计报告。
- 辅助:`candidate_marginal_contributions` / `marginal_contribution_summary`(JSON 友好)。
  见 [citadel-pod-book](architecture/citadel-pod-book.md)。

## 2026-07-20 · OpenBB FRED 宏观第二源对账入 catalog

**新增**

- `fred_backed_ids()` + `quant.data.macro.reconcile` 水平对账(corr / scale_ratio /
  divergent share),专为收益率会误杀的 yield/index 序列。
- `quant.data.openbb.macro_recon.reconcile_catalog_openbb`:以 catalog `fred=` 宇宙,
  将 canonical `MacroSource` 与 `OpenBBMacroSource` 对账;**`pit: false`**(修正值仍走
  ALFRED `vintage=`)。驱动脚本 `research/xsource_openbb_macro_reconcile.py`。
- 细节:[OpenBB 接入](deep/openbb-integration.md) §5 / 契约 `openbb.macro_fred`。

(qs-c3s;#429)

## 2026-07-20 · 市场结构比率入 macro store（衍生品/现货成交比）

**新增**

- `quant.data.macro.structure`：CBOE `totalpc.csv` / daily options JSON、CME volume CSV、
  OKX monthly candles 的 hermetic 解析 + `monthly_sum` / `structure_ratio` /
  `extreme_structure_drift`（因果 trailing-z，极端漂移触发 `structure_window` 调研）。
- MacroSources：`CBOEVolumeSource`（`PCR_TOTAL` / `CBOE_OPT_VOL`）、`CMEVolumeSource`
  （`CME_ES_VOL`，live 失败 degrade）、`OKXStructureSource`
  （`CRYPTO_PERP_SPOT_VOL_RATIO`）、`USStructureRatioSource`
  （`US_DERIV_SPOT_VOL_RATIO` = 月频 (CBOE+CME)/SPY volume）；已接入
  `default_macro_source` 链首。
- 设计：`docs/superpowers/specs/2026-07-20-macro-structure-ratios-design.md`；票 `qs-hcm`。

(qs-hcm;#428)

## 2026-07-19 · promote/run_experiment 可选 notify 判决出口

**新增**

- `run_experiment(..., notify=)` / `promote(..., notify=)`:可选
  `NotificationManager`(默认 `None` = CI 安静)。判决后经
  `experiment_verdict` / `promotion_verdict` 扇出;与 daily/decay 巡警通道分离(票
  `qs-1yp.23`,异于 `qs-1yp.2`)。
- `build_notify_manager(console=..., path=..., webhook_url=...)`:默认 off;`path` →
  FileSink JSONL(`research/ops/experiment_alerts.jsonl` 惯例路径常量)。
- 单测 `tests/notify/test_experiment_notify.py`:映射 + 默认安静 + harness/promote 接线。

(#431)

## 2026-07-19 · CostModel Protocol 缝(提拔 isinstance 分叉)

**新增**

- `quant.backtest.costs.CostModel` Protocol + `FlatCost` / `PanelCost` / `RealisticCost` /
  `ProfileCost` / `ExecutionStyleCost`:`cost(weight_change, bars) -> Series`;
  `run_experiment(..., cost_model=)` 一等公民入口;默认 `fee_bps` 路径经 `as_cost_model`
  提拔,字节级不变。`VectorEngine` 不再对 fee 做 `isinstance` 分叉——分叉进适配器。
  HTB/borrow 轴预留(Protocol docstring / qs-1yp.12)。见
  [高级架构 · 候选 3](architecture/advanced.md) · [扩展缝](architecture/seams.md)。

(#415 qs-1yp.19 — supersedes #394)

## 2026-07-20 · US extended-hours session 开关(qs-3dx)

**新增**

- `clock.session_mask` / `is_session` 增加 opt-in `extended=`(及可选
  `extended_open` / `extended_close` / `timezone`):XNYS 默认 04:00-20:00 ET 盘前盘后;
  **默认 `extended=False` 仍走 `is_open_on_minute` RTH 路径,与历史结果 byte-level 一致**。
- `config/markets/us_stock.yaml`(+ resolved)声明 `extended_open` / `extended_close`;
  `SessionConfig` 接纳这两字段。

**实测**

- 本机无 fornax `~/workspace/zc/data_lake` replica,EODHD intraday 是否含盘前盘后条
  **未在本 PR 用真数据复测**(票注 DEFER 项);hermetic 日历掩码测试钉死 RTH 字节锁 +
  extended 含 pre/post、周末仍剔除。

(#420 qs-3dx；supersedes #393)

---

## 2026-07-20 · qs-igq 关票对齐:Monte Carlo 报告层已在 main

**变更**

- 票 `qs-igq`(交易序列 Monte Carlo 报告层)代码早在 [#306](https://github.com/ChiChasesCheese/Quant-Stroller/pull/306)
  落地(`monte_carlo_trade_paths` + `monte_carlo_section`,报告层非闸门);beads SoT 此前未关,
  后续 mirror 刷新又把 `tickets.jsonl` 刷回 open。本条目记录关票 + mirror 同步 +
  `docs/reference/capabilities.md` 补一行入口。

(#377 qs-igq)

## 2026-07-19 · 稳健组合构建:mean-CVaR LP(Rockafellar–Uryasev)

**新增**

- `quant.risk.mean_cvar_portfolio`(新模块 `src/quant/risk/robust.py`):在情景收益矩阵上
  最小化组合损失的经验 CVaR_α,按 Rockafellar & Uryasev (2000) 精确化为线性规划求解;支持
  满仓/美元中性预算、目标收益约束 `μᵀw ≥ r*`、单资产 box;不可行约束**直接 raise**,不吐
  垃圾解。最优 ζ(= 经验 VaR_α)与目标值(= 经验 CVaR_α)随 `Series.attrs` 返回,下游闸门
  可直接断言 CVaR 恒等式。
- **依赖决策**:mean-CVaR 用 `scipy.optimize.linprog`(HiGHS)实现为 LP——**零新依赖,
  刻意不为此路径引入 cvxpy**。Michaud 重采样前沿是票内另一路径,因 long-only QP 超出
  scipy LP 能力而延后(见票 `qs-s9g` 关票说明)。
- 测试 `tests/risk/test_robust.py`:手算 2 资产/4 情景教科书算例(推导写在注释里,
  w\* = (17/32, 15/32)、CVaR\* = 0.0828125,≤1e-6 复现)+ 暴力网格最优性 + VaR/CVaR
  恒等式 + 逐位确定性 + 约束 1e-8 精度 + 前沿单调性 + 不可行报错。

(#369)

## 2026-07-19 · Gârleanu-Pedersen 多资产矩阵解(Riccati A_xx)

**新增**

- `quant.portfolio.dynamic_trading` 补齐**多资产矩阵** GP 解(票 `qs-tnc`,标量版已交付):
  `gp_trade_matrix`(DARE 稳定解 `A_xx` → 交易速率矩阵 `M = Λ⁻¹A_xx`,scipy
  `solve_discrete_are`,零新依赖)、`gp_aim_matrix`(未来 Markowitz 组合的几何矩阵和,
  慢衰减方向加权,带谱半径发散守卫)、`gp_position_path_matrix`(`x_t = (I−M)x_{t−1} +
  M·aim_t`);经 `quant.portfolio` 顶层导出。
- 验收锚(`tests/portfolio/test_gp_matrix.py`,9 个 hermetic 测试):标量退化 ≤1e-9;
  NBER w15205 Prop.2 式(13)-(15) 闭式矩阵复现 ≤1e-9(论文未刊印 15 商品 Σ,数值算例
  不可转录,以闭式复现 + Bellman 最优性扰动检验替代);Riccati 有效性(对称 PSD、残差
  ≤1e-8、`ρ(I−M)<1`);无摩擦/无穷成本极限。
- 约定注记:矩阵 aim 取论文/Bellman 精确形(含 `(1−ρ)` 衰减因子),标量退化映射为
  `gp_aim_scale((1−ρ)φ, …)`,ρ=0 时与已交付标量版逐点一致——差异已写进模块 docstring。

(#371)
## 2026-07-19 · 因子暴露预算 cap:|B'w| ≤ c 而非完全中和 (#372)

**新增**

- `quant.portfolio.factor_risk.factor_budget_cap`:把书投影到凸盒 `{w : |B'w| ≤ c}`——
  Dykstra 交替投影逐因子 slab,精确最小 L2 调整(纯 numpy 无新依赖);`budget=0` 退化为
  `factor_neutralize`,标量预算广播、mapping 按因子设上限(缺省=不设限,未知因子名报错)。
  保留有界的**有意暴露**而非归零(Grinold-Kahn / Barra 主动风险预算;票 `qs-2xm`,
  [#372](https://github.com/ChiChasesCheese/Quant-Stroller/pull/372))。
- `factor_budget(loadings, budget) → ConstructFn`:逐日 `construct=` 钩子形态,因果约定同
  `quant.risk.neutralize.factor_neutralize`(严格单日内作用,loadings 须 ≤ t−1 估计);
  无 loadings 的持仓名原样保留。
- Hermetic 测试 `tests/portfolio/test_factor_budget.py`(16 项):预算逐元素满足、`budget=0`
  ≤1e-9 复现完全中和、与精确 KKT 主动集枚举 ≤1e-6 吻合(最小失真)、盒内书原样返回、
  钩子在面板上逐日暴露入带。

**变更**

- `optimize_portfolio` / QP 接线刻意不在本 PR(投影路径先行);QP 盒约束见票 `qs-rgq`
  (`constrained_mean_variance(..., factor_budget=...)`)。

## 2026-07-19 · 跨 config CPCV-PBO(组合式 purged CV → PBO)

**新增**(PR [#370](https://github.com/ChiChasesCheese/Quant-Stroller/pull/370),票 `qs-2al`)

- `quant.experiment.cpcv_pbo`:把 CSCV 的 rank→logit PBO 估计器跑在**组合式 purged CV
  分割矩阵**上(AFML ch.12)——C(N,k) 个测试组组合,每个 config 在 purge+embargo 后的补集上算
  IS 分、在 k 个测试组上算 OOS 分,IS 最优者的 OOS 相对名次走与 CSCV 完全相同的 logit 核
  (抽出共享 `_logit_rank`);比 CSCV 对折更强,因为 IS/OOS 边界抗跨界标签/特征泄漏。
- 报告同时携带每 config 的 C(N-1,k-1) 条重建路径 Sharpe 分布(`path_sharpe`,复用
  `reconstruct_cpcv_paths`,无平行实现)、每条路径的组→split 装配(`path_splits`,长度恒为
  `n_groups`)与逐 split IS/OOS 分数帧;经 `quant.experiment` 前门导出。
- Hermetic 测试钉死:路径数恒等式 φ=C(N,k)·k/N((6,2)/(8,2)/(10,3));与 CSCV 在共享合成矩阵上
  结论一致(全噪声→双双判 overfit、注入真实 edge→双双放行);purge 红队——前视重叠标签在不
  purge 时被美化,embargo 后表观技能消失(种子平均 ~4σ)。见 `tests/experiment/test_cpcv_pbo.py`、
  [多重检验概念页](concepts/multiple-testing.md)。
## 2026-07-19 · 换手约束 MV(QP):constrained_mean_variance (#373)

**新增**

- `quant.risk.optimize.constrained_mean_variance`:单日期换手约束均值-方差 QP——目标
  `½·γ·w'Σw − α'w`,联合施加美元/因子中性、gross 预算、单名 box 与换手预算
  `Σ|w_i − w_prev_i| ≤ τ`(标准凸重构,cvxpy norm1 买卖腿拆分);`max_turnover=None` 时在
  匹配 `risk_aversion` 下与 `optimize_portfolio`(POCS)解重合 ≤1e-6——归约即正确性锚,
  也是 POCS 表达不了的一般换手约束的补位(票 `qs-l5z`,
  [#373](https://github.com/ChiChasesCheese/Quant-Stroller/pull/373))。
- Hermetic 测试 `tests/risk/test_constrained_mv.py`:POCS/解析归约、紧约束恰好绑定
  (`Σ|w−w_prev| = τ ±1e-6`)、τ 扫描效用单调收敛到无约束最优、全约束联合可行 ≤1e-8、
  `w_prev` 缺名对齐、不可行组合明确报错;无 cvxpy 时干净 SKIP(镜像 `[nautilus]` 闸法)。

**变更**

- **依赖决策**:新增可选 extra **`[opt]`**(`cvxpy>=1.5`,Clarabel 后端)。理由:一般
  换手约束需要真正的凸 QP 求解器,scipy SLSQP 手搓因鲁棒性被否;cvxpy 在函数内惰性导入
  (缺失时 RuntimeError 指向 `uv sync --extra opt`),核心安装保持无求解器依赖,CI 不装
  `[opt]`、相关测试自动 SKIP。

## 2026-07-19 · 微结构指标:Roll (1984) 有效价差 (#368)

**新增**

- `quant.data.liquidity.roll_spread`:Roll (1984) 有效价差估计器——价格变动负序列协方差
  `2*sqrt(-Cov(dp_t, dp_{t-1}))`,滚动 trailing 无前视,协方差非负时按约定为 0.0;与
  `amihud_illiquidity` 同模块、同 PIT 约定,是 Corwin-Schultz 之外的第二价差估计器
  (票 `qs-lcp`,[#368](https://github.com/ChiChasesCheese/Quant-Stroller/pull/368))。
- Hermetic 测试 `tests/data/test_microstructure.py`:已知价差恢复(种子化 bounce,MC 容差)、
  正自相关 → 0.0 分支、截断不变性(无前视)、窗口未满 → NaN。

**变更**

- 能力页 `data.liquidity` 行登记 `roll_spread`;VPIN / Kyle lambda 需带符号/分笔委托流,
  留在日内数据档后作为 data-gated 延期(不实现,见票关闭理由)。

## 2026-07-19 · HF×AI 架构差距总计划 + agent 建票身份

**新增**

- 架构差距总计划:[HF×AI 架构差距总计划](architecture/hf-ai-gap-plan.md)(epic `qs-1yp`,分组
  live-honesty / ai-evolution / risk-ops / data-plane);beads `--spec-id` 指向
  `docs/superpowers/specs/2026-07-19-hf-ai-architecture-gap-plan.md`。
- `quant.core.bd_cli`:统一 `BEADS_ACTOR` / `--actor` 注入,scout harvest 默认
  `scout-harvest`;triage accept 默认 `scout-triage:<reviewer>` 且补 `origin:scout`。
- `quant.review.bd_cli` + `file_findings` 默认 actor `review-coord`(review 包保持与
  其余 `quant.*` 解耦)。

**变更**

- `docs/agents/issue-tracker.md` 增加 Agent identity 约定(`created_by` 不可回溯改写)。
- 票据卫生:开放孤儿补 label;`qs-9i7` 子票标题半角化;`qs-r8d`/`qs-vfx` defer 出 ready。

(#365)

## 2026-07-19 · 逃顶顶部检测:3 条另类数据管道接通(issuance / trends / sentiment)

把小红书「牛市见顶信号」5 条落成研究 spec + 票据后,把当天**能连的 3 个源**落成生产管道
(reader + `DataProvider` + data-contract + archiver + hermetic 测试),各自云端 live 验证。
诚实立场:这些信号按 **de-risk overlay** 评估(镜像 `macro_regime_overlay`/`drawdown_guard`),
naive 择时与单名情绪均已 REJECT;REJECT 是交付物。详见
`docs/superpowers/specs/2026-07-19-bull-top-detection-overlay-design.md`。

**新增**

- `quant.data.issuance`(信号#4 超级 IPO 吸血):EDGAR 季度 `form.idx`(S-1/S-1A/424B4),
  `filing_date` PIT 死线(`filing_date < t`),`IssuanceProvider` 市场级 intensity z 广播;
  live 拉取 2024Q1 715 条。契约 `config/data_contracts/us_issuance.yaml`,归档
  `scripts/issuance_archive.py`。#364
- `quant.data.trends`(信号#3 搜索热度):Google Trends **as-of 快照库**——每次拉取重归一,
  `read_as_of` 只返回 `as_of <= t`,今日归一序列无法读到历史;`SearchTrendProvider`;live 182 行。
  契约 `config/data_contracts/us_search_trends.yaml`,`pytrends` 作可选 `[trends]` extra。#364
- 补数据票 `qs-ds1..ds3`(百度/微信指数、X/Reddit、小红书/抖音;需凭证/付费/无 API,仅前向 scout,
  绝不回填)。#364

**变更**

- `quant.alpha.providers` 扩三个 provider(`IssuanceProvider`/`SearchTrendProvider`;信号#5 复用
  既有 `SentimentProvider`,验证 EODHD `/api/sentiments` 用当前 key 端到端连通)。#364

## 2026-07-19 · 票据看板改为构建时直读 bd(不再是手刷镜像)

**问题**:文档站看板渲染的是 **committed 镜像** `research/backlog/tickets.jsonl`,靠「收工时随手
`bd export`」刷新。没人刷,页面就冻在 2026-07-18,把 `qs-n02`/`qs-ccn` 一直显示成「进行中(claimed)」
——而它们当天就已关闭。**bd 从未失步,失步的是镜像。**

**变更**

- `mkdocs_hooks/live_research.py` 构建时**直接 `bd export` 读实时状态**;页面明确标注
  「数据源:**bd 实时**(构建于 …)」。有 bd 的主机(任何开发机、任何从仓库触发的部署)天然实时。
- **回落**:主机没有 bd(云端构建)或 bd 不可用(无 DB / dolt 离线)时,退回镜像并**如实标注为镜像 +
  提交日**——绝不把镜像冒充成实时,也**绝不让构建失败**。
- `scripts/refresh_ticket_mirror.sh [--deploy]`:发布前把回落镜像与 bd 同步(顺带盖部署戳),
  让云端构建拿到的镜像也是 trigger 当时的状态。
- 页名 快照 → **票据看板(bd 实时)**。

**测试**:4 条——优先实时、无 bd 时回落且不冒充、bd 坏了不炸构建、镜像 schema 与实时渲染器兼容。
(#362)

## 2026-07-19 · Release v0.3.0 — 数据仓库 + 交叉验证层

本周收尾:169 commits / 143 PRs(#201→#358)/ 102 张票关闭。周度总结见
[v0.3 周度总结](milestones/2026-07-19-v0.3-week-review.md)——含框架/数据/策略三线复盘、
与顶级基金框架的差距分析、下周方向、以及面试材料大纲。

**新增**

- 版本升到 **0.3.0**。本版主线 = **数据平台化 + 跨源交叉验证**:
  EODHD 全档位归档(65 交易所)、40 个数据契约、可达性 31/40、
  四域对账(us_eod / macro / fundamentals / funding)、两条完整性硬保障。
- 周度总结页 `docs/milestones/2026-07-19-v0.3-week-review.md`。

**修复**

- `xsource_us_eod_reconcile.py` 此前把域报告硬编码写到 `/tmp`,没有 `--out`,
  导致**最大的对账域一直没进监控页**;现在与 macro/fundamentals/funding 三个同侪一致。
- 注册日内 raw reader(`expiry_day_intraday_e2e.py`)——main 上这条 layer 闸此前是红的。

**本版关键发现**

- 交叉验证第一天抓到的是**我们自己**的解析 bug(EDGAR segments 分部行冒充总营收,
  NVDA 4.265B vs 真实 57.0B);修复后 6/6 flagged → 0/6。
- **NVDA 被 Yahoo 和 FMP 同时否定 → EODHD 在该标的上可疑**(qs-thq 待查)。
- **funding 不是数据质量域**——跨场资金费差是交易信号不是厂商错误,已排除出质量节。
- 策略侧 **ACCEPT = 0**,8 个 pod 全 REJECT;最近的一次是 smallcap SUE-PEAD,DSR 0.848 vs 阈值 0.95。(#359)

## 2026-07-19 · fundamentals 交叉验证 (EDGAR vs FMP) 抓出我们自己的解析 bug

**发现:EDGAR bulk 解析把分部明细当成了总收入。** 用独立的 FMP 对账 EDGAR FSDS,
NVDA 2025-10 总营收读成 **4.265B**(真实 57.0B)、AAPL Q1-26 读成 24.5B(真实 143.8B)。
根因:现代 `num.txt` 里 **~66% 的行带 `segments` 维度**(产品线/地区拆分),与合并总额
**共用同一个 us-gaap tag**;`parse_quarter` 只过滤了 `coreg` 没过滤 `segments`,
去重留哪一行纯看行序。`NetIncome` 不受影响(极少拆分)——**所以这个 bug 藏了很久**:
基于营收的 SUE/PEAD 历史此前是错的。

修复后同一批标的 **6/6 flagged → 0/6**,两源分文不差。

**新增**

- `reconcile_fundamentals`:基本面对账**双轴**——数值 **和披露时间戳**。后者是重点:
  数字对但 filing date 错 = 白送前视,价格域的任何检查都抓不到,故 **PIT 单独不一致也判 FAIL**。
  实测 EDGAR↔FMP filing date 完全一致(max_lag=0d),该轴目前干净。
- `research/xsource_fundamentals_reconcile.py` 驱动:厂商形状归一化留在 driver 侧
  (EDGAR `ddate` 对齐月末 vs FMP 真实财季末;EDGAR 重述取**最早**一次披露才是 PIT)。

**修复**

- `parse_quarter` 过滤非空 `segments`(与 `coreg` 同等待遇);`_NUM_COLS` 补上该列——
  此前 `usecols` 先一步把列丢了,过滤器根本没看到它。2025 前的 zip 无此列仍能解析。
- FMP 免费档 `limit` 上限 5(超过 402),对账覆盖最近 5 个季度。(#358)
## 2026-07-19 · 五票合入后 docs/ledger 收口

**变更**

- 恢复 `us_commodity_carry` 的 ideas/nav/docsgov 登记(合入 #351 时被冲掉);[研究总账](research-log.md)
  增补 2026-07-19 五票表;股东户数 / expiry / carry 思路页与 index 行对齐 ledger 数字。

## 2026-07-19 · expiry-day 日内结构 e2e(qs-16q)([#351](https://github.com/ChiChasesCheese/Quant-Stroller/pull/351))

**新增**

- `quant.alpha.expiry_calendar` + `research/expiry_day_intraday_e2e.py`（EODHD 5m SPY，成本墙 2× half-spread）。
  ledger family `expiry_day_intraday`：**REJECT**。思路页 [expiry-day 日内结构](ideas/expiry-day-intraday.md)。


## 2026-07-19 · US/全球商品 carry data-gated(qs-9o3)([#349](https://github.com/ChiChasesCheese/Quant-Stroller/pull/349))

**新增**

- 诚实阻塞：`research/us_commodity_carry_data_gate.json` + `docs/ideas/us-commodity-carry.md`。CN 腿已由 `cnfutcarry*` 覆盖；US/全球缺期限结构，禁止用现货伪造 roll yield。


## 2026-07-19 · CN industry_pit 中性化 + is_st 过滤(qs-pkp)([#348](https://github.com/ChiChasesCheese/Quant-Stroller/pull/348))

**新增**

- **`quant.data.cn_ashare`**:`cn_sw_l1_panel` / `sw_l1_sector_exposures` / `cn_is_st_mask` /
  `apply_st_filter` — PIT 申万一级行业暴露(日期可变 one-hot)+ ST/*ST universe 卫生。对照脚本
  `research/cn_industry_st_e2e.py`(fornax)。测试 `tests/data/test_cn_industry_st.py`。


## 2026-07-19 · overlay benchmark 闸(qs-oqi)([#347](https://github.com/ChiChasesCheese/Quant-Stroller/pull/347))

**新增**

- **`run_experiment(..., benchmark=, min_delta_sharpe=)`** + **`overlay_net_gain_gate`**:当
  `stack="overlay"` 且传入裸 benchmark(`SignalFn` 或 OOS `Series`)时,verdict 按 ΔSharpe(相对
  基准)判,并记录 ΔMaxDD;不再用 vs 零的 DSR 冒充 overlay edge。不传 `benchmark=` 时存量 DSR
  路径字节不变。复现 52wh-vs-MA200 手工原型为自动闸。见 `tests/experiment/test_overlay_benchmark_gate.py`、
  [多重检验](concepts/multiple-testing.md)、[实验框架](reference/experiment-framework.md)。


## 2026-07-19 · 两条数据完整性硬保障:默认读取审计闸 + 非美退市 feed

用默认值取数时的两个已知边界,现在变成机器强制。

**新增**

- **`quality.audit_panels` + `ohlcv_panels(audit=True)` 默认闸**:直接审计宽面板,头号检查
  **`panel_phantom_move`**——「本该复权的面板里出现 |日收益|>50%」= 未复权拆股/spinoff 漏进来
  (WMT 3:1 / MO 类),**FAIL 即抛**,不让它流进回测;另查非正价(FAIL)、全 NaN 列 / 小 universe(WARN)。
  **空面板仍优雅**(缺数据≠坏数据,只 WARN)。`audit=False` 可退出。
- **非美 eodx 消生存者偏差**:`listsx` 现在同时抓每所的**退市 feed**(`<EX>_delisted.json`),
  `eodx` 对退市码用**冻结 key**(无日期,只抓一次)——与 US 一致。此前非美只有在市名单,横截面会偏乐观。
## 2026-07-19 · docs-audit:deep/catalog/ideas 收尾 + warehouse 导读([#355](https://github.com/ChiChasesCheese/Quant-Stroller/pull/355))

- **变更:** `warehouse_report` 生成页加「怎么读」+「相关页面/深入阅读」(表体仍自动覆盖);`openbb-integration` 对齐 `qs-p45` 已合现状(纠「将来」伪宣称、`archive_frame` 真名);deep/catalog/ideas 导航页统一页脚;`advanced`「Top recommendation」改历史对照。

## 2026-07-19 · docs-audit:EN→ZH + 特性对账 + 关联导航([#355](https://github.com/ChiChasesCheese/Quant-Stroller/pull/355))

续审:`README` / `citadel-framework-prd` / `citadel-pod-book` / 日内双引擎报告 高密度中文;PRD 缺口表改为历史→现状对照;修正 `seams`/`freqtrade` 过时宣称(`registry`/`LiveEngine`/`protections` 已落地);入职页补 Top HF 心智;engineer/architecture/for-agents/capabilities 等统一「相关页面」+「深入阅读」;关键断言旁链 `src/quant/...`。

## 2026-07-19 · docs-audit:工程师入职重写 + backlog TODO 退役

语义审计一轮(机器闸先绿):重建「给工程师」为编号入职路径(0–13,按域);删
`architecture/citadel-framework-todo.md` 勾选坟(开放项迁 beads:`qs-tnc`/`qs-l5z`/`qs-2al`/`qs-2xm`/`qs-s9g`/`qs-lcp`,衰减闭环验收并入 `qs-av1`);刷新架构 mermaid(双闸/raw→bars→panel/DecayMonitor/跨源对账);修正基线叙事(远端 `.baseline_cache` 非 git bars);capabilities/module-graph 对齐 2026-07-18/19 能力。(#355)

## 2026-07-19 · macro 跨源对账:EODHD vs FRED(qs-m74.3)

`research/xsource_macro_reconcile.py`(fornax):EODHD .GBOND 主权利率 / .INDX 指数 对独立 FRED 对账。
level-based(利率是 level,收益率对小幅变动过噪;按 level corr + scale ratio 抓 ^TNX x10 类)。结果:
US10Y/US2Y/US30Y/VIX level-corr **0.9998+**、scale ~1.0(EODHD macro 与 FRED 强一致=已验证)。接进状态页第 5 节。

## 2026-07-19 · 数据仓库状态页加「交叉验证」节(qs-m74.6)

`warehouse_report` 新增第 5 节:同域独立源对账结果(`quant.data.reconcile` 的 domain 报告)——各域
canonical↔corroborator 一致率、flagged 标的、多数决 canonical suspects。`build_report/generate/
CLI --cross-validation` 接一份对账 JSON(fornax cron/driver dump),背离在页上可见。

## 2026-07-19 · 跨源对账引擎(系统化交叉验证 layer)([#PR](https://github.com/ChiChasesCheese/Quant-Stroller/pull/0))

把一次性 US-EOD 对账做成域无关引擎(epic qs-m74)。

**新增**

- **`quant.data.reconcile`**(`reconcile_domain` + `SourceRef`/`DomainReconcileReport`):给定域的
  canonical + N 独立 corroborator + universe,复用 `cross_source_reconcile` 两两对账并聚合;≥2
  corroborator 时按**多数决归因**(canonical 与多数不一致→canonical 可疑;只与一个不一致→那个源可疑)。
  fetch 可注入 → hermetic 测试。收编 `research/xsource_us_eod_reconcile.py`(EODHD↔Yahoo,MO spinoff
  污染仍被 flag)。设计见 `docs/superpowers/specs/2026-07-19-cross-source-reconciliation-design.md`。
## 2026-07-19 · 跨源交叉验证:US EOD EODHD↔Yahoo 对账

同域多源交叉验证(最佳实践):复用 `quant.data.health.cross_source_reconcile`(收益率对齐,复权差异
在除息/拆股/spinoff 日暴露),把 EODHD(canonical,spinoff-correct) 对独立第二源 Yahoo 做价格对账。

**新增**

- `research/xsource_us_eod_reconcile.py`:12 名样本(含 MO/WMT 两个已知污染案例)。结果:10/12 corr
  1.00000 完全一致;**MO FAIL corr 0.99248/13 背离日**——正是 Kraft/PMI spinoff 污染(EODHD 正确、
  Yahoo 幻影)被当场逮到;NVDA 轻微背离。独立性纪律:yfinance/yahoo_chart 同源不算独立,EODHD 才是
  能抓 Yahoo 污染的独立源;FMP(OpenBB 隔离 venv)是第三仲裁源(follow-up)。

## 2026-07-19 · 数据仓库可达性修复:多根库存扫描器

warehouse 状态页的「可达性」此前只扫 `raw/eodhd` 一个根 → CN(jqdata)/cross-asset/edgar 等
在别的根落盘的契约全被误报 ❌(materialized 4/40)。

**新增**

- `scripts/warehouse_inventory.py`:按 `source`→root 把**每个契约**解析到真实落盘位置(eodhd→data_lake、
  jqdata→`~/dataset/cn_stock`、crossasset→`~/dataset`、edgar/finra/cftc→data_lake/raw)并扫描,出
  contract-id 键的 rich 库存 → `warehouse_report` 精确 id 匹配。materialized 4→**28**/40(CN/期货/期权/
  商品/global equity 全正确);仍 ❌ 的(cftc/finra/funding/openbb)是真没落盘。重生成 `docs/deep/data-warehouse.md`。

## 2026-07-19 · 动态 data-warehouse 状态页 + 监控([#337](https://github.com/ChiChasesCheese/Quant-Stroller/pull/337))

从活数据源(契约 + fornax 库存快照)动态生成的数据仓库状态页,不手写。

**新增**

- **`quant.data.warehouse_report`**(`generate`/`build_report`/`render_markdown`):join `config/data_contracts/*`
  与 fornax `--inventory` 快照,产出契约表、可达性(已落盘 vs 仅声明)、库存×市场 rollup、新鲜度监控
  (vs `freshness_sla_days`)+ failures。off-fornax 降级为仅声明视图。
- **CLI** `quant warehouse-report` / `quant data-contracts`;**web** 只读 `GET /api/reports/warehouse`;
  生成页 `docs/deep/data-warehouse.md`(重跑即刷新)。是 data warehouse epic(qs-0yn)的 doc/web 监控层。

## 2026-07-19 · EODHD 归档健康监控 + 廉价管线修复([#338](https://github.com/ChiChasesCheese/Quant-Stroller/pull/338))

data warehouse 的 cron 半边:定时审计归档器 `_state`(manifest/done/failures)对齐契约,并做幂等修复。

**新增**

- **`quant.data.archive_health`**(`run_health_check`):按 `source: eodhd` 契约驱动,逐轴查新鲜度
  (vs `freshness_sla_days`)、完整性(缺失/零字节/损坏 parquet,`--deep` 抽样读)、覆盖漂移;全库查
  failures.jsonl + done↔manifest 分歧。修复(`--apply-repairs`):删空/坏 parquet + 清 done key 令重抓、
  失败 key 写 repair_worklist,绝不批量删。off-fornax 降级。
- **CLI** `quant eodhd-health`(CRITICAL 退 1)+ 独立 cron 脚本 `scripts/eodhd_health.py`。是 warehouse 治理的
  cron 层(摄取归 orchestrator 长跑),见 data warehouse epic(qs-0yn)。
## 2026-07-19 · EODHD 分红/拆股/情绪轴:reader + provider + e2e([#335](https://github.com/ChiChasesCheese/Quant-Stroller/pull/335))

把归档器 t2/t3 落的 div/splits/sentiment 端点接成可消费的研究轴(ADR-0006)。

**新增**

- **`raw.py` 三读时视图**:`raw_dividends`(除息日 PIT)、`raw_splits`(审计用,adjusted_close 已烘复权)、
  `raw_sentiments`(日度情绪);沿用 `raw_bars` 的 share-class dot→dash fallback、缺失返空、修订覆盖 dedup。
- **两 DataProvider**(过 `resolve_bundle`):`SentimentProvider`(`sentiment` 轴,次日可见 PIT,喂 crossmodal)、
  `DividendProvider`(`dividend` 轴,`div_ttm` 原值不作比率,yield=`div_ttm/close` 走跨模态)。
- **契约** `us_news_sentiment`;**e2e** `research/crossmodal_sentiment_e2e.py` 4 alpha 过 VectorEngine 闸全 REJECT
  (诚实,证明轴端到端可消费)。详见 `docs/superpowers/specs/2026-07-18-eodhd-archive-continuation-design.md`。
## 2026-07-18 · alpha-fleet:6 个价外 alt-data 因子 + 隔离部署 fornax runner + OpenBB 探测器([#331](https://github.com/ChiChasesCheese/Quant-Stroller/pull/331))

一次全功率 fan-out 研究运行(8 次 pod-run,7/7 REJECT,F 业绩预告漂移是 near-miss),沉淀可复用基建。研究结论进 [研究总账](research-log.md),本页只记能力演进。

- **新增** `quant.data.options`(`OptionVolProvider`/`bs_implied_vol`:A股期权 IV/VRP/偏度面板)、`quant.alpha` 五个价外因子(`index_reconstitution` 指数纳剔事件流、`margin_flow` 融资融券流、`billboard_flow` 龙虎榜、`earnings_preannouncement`(+`_v2` beta 中性化)、`shareholder_count`)、`quant.strategy.relief_gated_rotation`(门控相对轮动 + 无门控 baseline 对照)。
- **新增** `scripts/pod_fleet.sh`:幂等**隔离部署** fornax pod runner(推私有 ref→detached worktree,不碰争用的共享 `main`;deploy/run/status/wait/collect)。
- **新增** `research/openbb_probe.py`:OpenBB 数据源可复现探测器(FRED/yfinance/FMP 实测可用,对账 corr 1.0);详见 [OpenBB 探测 note](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/research/openbb_datasource_probe_2026-07-18.md)。

## 2026-07-18 · 审计遗留:paper 退出语义 + web 建票下线([#313](https://github.com/ChiChasesCheese/Quant-Stroller/pull/313))

#304 审计里两项留给人拍板的项,现按决策落地。

**修复**

- **paper 退出信号只平多、不裸空(#278)**:`daily.place_paper_orders` 的 `action == -1` 来自
  `long_exits`(`SmaCrossover` 无做空腿),现只减持已有多头(卖出上限 = 持仓量),空仓则跳过——
  不再在空账户上凭空开 $10k 裸空头。Grok 把错行为写死的测试改为断言"空仓 no-op / 平多归零不留空头"。

**变更**

- **web 洞见建票下线,建票只走 agent/CLI(#296)**:移除 `POST /api/reports/insights/ticket`
  端点、`InsightTicketRequest`/`Response` schema 与前端「建票」按钮/mutation——建票的唯一入口回到
  ADR-0005 triage 漏斗(`triage._file_bd_ticket`,带 external-ref + write-once verdict)。web 洞见页
  改为只读:展示 curated `next_action` 与 agent/CLI 已建的 `ticket_id`。重生成 OpenAPI TS 契约。

## 2026-07-18 · OpenBB × data warehouse 集成(设计+实现骨架)([#330](https://github.com/ChiChasesCheese/Quant-Stroller/pull/330))

**新增**

- 设计 spec:`docs/superpowers/specs/2026-07-18-openbb-warehouse-integration-design.md`
  (Hybrid facade:MCP 侦察 + 可选 `[openbb]` extra + `raw/openbb/<provider>/` 晋升物化;
  存量 EODHD/jqdata/ccxt/EDGAR 不迁移)。
- 中文深度页:`docs/deep/openbb-integration.md`(模态×市场、接口、pipeline、API key URL)。
- 数据契约骨架:`openbb.facade` / `openbb.equity_hist` / `openbb.macro_fred`。
- `quant.data.openbb`:`OpenBBSource` / macro·fundamental 桥 / archive / `quant openbb probe`;
  beads epic `qs-p45`。

## 2026-07-18 · docs: research 报告全量进站 + 研究台中栏可见

**变更**

- `mkdocs_hooks/research_reports.py`:纳入 `research/*.md` 全部分析页(denylist 仅元文件 +
  近重复 scoreboard dump),文档站「研究报告」section 重新可见以往调研笔记。
- `getting-started` / `capabilities` 登记 `/reports/desk`(DecayReport + 24h 健康条 + ReportCard)。

## 2026-07-18 · 研究台中栏 DecayReport + ReportCard(qs-pc6 / qs-uxg)([#328](https://github.com/ChiChasesCheese/Quant-Stroller/pull/328))

**新增**

- `GET /api/reports/desk/{health,decay,report-card}`:投影 `decay_alerts.jsonl` /
  `routine_alerts.jsonl` 与 ledger→`ReportCard`(字段与 DecayReport 对齐:
  mechanism/who_loses/n_trials/blocked_by/next_action)。前端 `/reports/desk` 中栏渲染三字段
  + 24h 健康条。`FileSink` 写 JSONL 时打 `ts` 供时间窗过滤。禁在 router 重跑 DecayMonitor。

## 2026-07-18 · MacroProvider 周末去重/tz 崩溃修复 + 命名空间键([#325](https://github.com/ChiChasesCheese/Quant-Stroller/pull/325))

**修复**

- 双 reviewer 审出、#323 并行加固漏掉的唯一真 correctness 缺陷(main 上确认仍复现):
  MacroProvider 在周末/节假日观测经 BDay 撞到同一工作日时 reindex 崩溃、tz-naive 序列对
  tz-aware 网格静默全 NaN。修复下沉到数据层新函数 `quant.data.macro.macro_pit_panel`
  (去重保留最后 + tz 归一),provider 只广播。面板键命名空间化 `macro_<sid>` 防撞 close/roe。
- `_parse_check` 改为对 `DATA_FIELDS ∪ fields` 校验,LLM emit `Ma(amount,20)` 不再被自拒;
  `_card_for` 剥 `macro_` 前缀保持语义卡。补 #323(它已修 mine_from_requirements coverage /
  CONTEXT 术语 / short_interest 卡)。

## 2026-07-18 · crossmodal smoke: ledger family=`crossmodal_jungle`([#326](https://github.com/ChiChasesCheese/Quant-Stroller/pull/326))

**变更**

- `gate_vault_factor(family=...)` 可覆盖默认 `vault_<meta.family>`，让 fornax 冒烟
  (`research/crossmodal_jungle_smoke.py`) 把判决记入 canonical family `crossmodal_jungle`
  (CONTEXT.md)，而不是 `vault_xmjungle`。

## 2026-07-18 · session hardening:跨模态 vocab / DecayMonitor / 命名注册([#323](https://github.com/ChiChasesCheese/Quant-Stroller/pull/323))

**修复**

- `mine_from_requirements` 拓宽 Mutation/**Claude**/**OpenAI** proposer 的 `_fields`(及 LLM
  system prompt),避免跨模态 bundle 解析后仍静默搜 OHLCV。
- US 空头面板键规范为 **`short_interest`**(≠ CN `short_ratio`);`resolve_bundle` 同名 key 冲突
  抛 `ValueError`;DSL AST catch-all;DecayMonitor thin live/paper overlap → `warn`;未知
  `tracking_backend` warn 后退回 Null。
- `CONTEXT.md` 注册 cross-modal / `short_interest` / stair-step / DecayMonitor / TrackingSink /
  family `crossmodal_jungle`。

## 2026-07-18 · jungle 跨模态 provider:做空 & 宏观(PIT)([#322](https://github.com/ChiChasesCheese/Quant-Stroller/pull/322))

**新增**

- `quant.alpha.providers.ShortInterestProvider`(provides=`short`):US FINRA 空头存量经
  `shortdata.pit_align`,仅 `publication_date` 起可见、ffill(拥挤做空/逼空轴,键
  **`short_interest`**;≠ CN MarginProvider 的 `short_ratio`)。
- `quant.alpha.providers.MacroProvider`(provides=`macro`):宏观序列**广播**到全 ticker(regime
  信号,横截面平、在 `Pct(close,20)*fed_funds` 这类交互里有意义);每个观测按 `lag_days` 业务日
  推到发布日再 ffill(**lag-shifted latest series**,非完整 vintage PIT)。`events`/`series`/
  `dates`/`codes` 可注入,⚑PIT 契约测试锁定无前视(`qs-sr4`,spec
  [#311](https://github.com/ChiChasesCheese/Quant-Stroller/pull/311))。

## 2026-07-18 · jungle 阶梯面板算子 DaysSince/OnUpdate([#321](https://github.com/ChiChasesCheese/Quant-Stroller/pull/321))

**新增**

- `quant.alpha.operators.days_since_change`(距上次变化的 bar 数=陈旧度)+ `on_update`(仅变化
  bar 非 NaN,把 ffill 阶梯还原成事件),两者严格因果,注册进 jungle `OPERATORS` 为
  `DaysSince`/`OnUpdate`。让慢变面板(季更基本面 ffill 到日频)在时序算子里可用——避免
  `Std(pe,6)` 在常数上算噪声(`qs-sr6`,spec
  [#311](https://github.com/ChiChasesCheese/Quant-Stroller/pull/311))。

## 2026-07-18 · US EDGAR FundamentalProvider(PIT)([#319](https://github.com/ChiChasesCheese/Quant-Stroller/pull/319))

**新增**

- `quant.alpha.providers.FundamentalProvider` 补齐 US 分支(docstring 里标记的 follow-up):
  `market=="us.stock"` 时从 EDGAR company-facts 经 `pit.as_of_panel` 产出原始财务面板
  (`net_income`/`equity`/`revenue`/`assets`)+ 派生 `roe`,严格 PIT——值仅在 filed_date 起可见、
  用首次披露(`first_announced` 去重述)。价格相关比率**不**在此供给(EDGAR 无价),由跨模态公式
  与 ohlcv `close` 组合形成(如 `net_income / close`),正是跨模态 miner 的用意(`qs-sr3`,spec
  [#311](https://github.com/ChiChasesCheese/Quant-Stroller/pull/311))。`records`/`dates` 可注入,
  ⚑ PIT 契约测试锁定无前视。
## 2026-07-18 · jungle 跨模态 proposer 词表 + 语义卡 + 种子目录([#320](https://github.com/ChiChasesCheese/Quant-Stroller/pull/320))

**新增**

- **proposer 字段词表参数化**:`fields=` 贯穿三个 proposer(Mutation/Claude/OpenAICompat)与
  `_parse_check → _validate`——默认仍 OHLCV(既有行为逐字不变),跨模态搜索传 bundle 字段集后
  `Rank(roe)` 才被 emit 且过 proposer 自己的语法检查。
- **语义卡**:`FIELD_CARDS` + `_render_system` 给每个额外字段追加一行卡片(单位/频率/符号/经济
  含义);OHLCV-only 逐字复现基础 prompt(cache 前缀不变),额外字段才加 EXTRA FIELDS 段。
- **`seeds_crossmodal.py`**:公开的 value/quality/growth + value×momentum 种子(E/P、B/P、S/P、
  ROA、ROE、营收增长、value×momentum;Fama-French/Basu/Novy-Marx/Chen-Zimmermann **仅定义**,
  头注 attribution)作搜索先验,仍是候选、由闸门裁决(`qs-sr5`,spec
  [#311](https://github.com/ChiChasesCheese/Quant-Stroller/pull/311))。

## 2026-07-18 · DecayMonitor / TrackingSink / supervisor 架构定稿 + Claude Protocol 配置([#310](https://github.com/ChiChasesCheese/Quant-Stroller/pull/310))

**新增**

- **架构定稿**:`docs/superpowers/specs/2026-07-18-decay-monitor-tracking-supervisor-design.md`
  —— `DecayMonitor.evaluate→DecayReport`(alpha decay / live-vs-paper 深模块)、
  `TrackingSink`(MLflow/W&B sidecar,ADR-0004 不换 SoT)、supervisor–worker 默认 /
  peer swarm OFF。实现见下条 [#314]。
- **Claude Protocol 最小配置**:`.claude/settings.json` + `hooks/block-main-checkout-write.sh`
  + `agents/worker.md`(`isolation: worktree`)+ `.worktreeinclude`;纪律同步进
  `CLAUDE.md` 与 `docs/guides/agent-ticket-workflow.md`。

## 2026-07-18 · DecayMonitor + TrackingSink sidecar + daily decay patrol([#314](https://github.com/ChiChasesCheese/Quant-Stroller/pull/314))

**新增**

- **DecayMonitor 深模块**:`quant.experiment.decay_monitor.DecayMonitor.evaluate → DecayReport`
  ——把散落的 alpha-decay / live-vs-paper 证据(`capacity.sharpe_decay` / `reconcile` /
  `incubation_gate`)收成一个 book-健康出口(**零新数学**),promote / patrol / notify 共享
  同一 `ok/warn/fail` 判决。alert sink 复用 `quant.notify` 缝(`FileDecaySink` =
  `NotifyDecaySink(NotificationManager([FileSink]))`),`decay_alerts.jsonl` 与
  `routine_alerts.jsonl` 同形。设计见
  `docs/superpowers/specs/2026-07-18-decay-monitor-tracking-supervisor-design.md`。
- **TrackingSink sidecar(ADR-0004)**:`quant.experiment.tracking` 提供 `TrackingSink`
  Protocol + `NullTrackingSink`(默认)+ 懒导入 MLflow/W&B 薄适配;`Settings.tracking_backend
  ∈ {null,mlflow,wandb}`。在 `ledger.record` 成功后 fire-once,失败吞掉并 log —— ledger
  parquet 仍是 SoT,dead sidecar 绝不阻断研究闸。
- **daily patrol 增 `promoted-decay` 任务**:`quant.scheduler.flows.daily.evaluate_promoted_decay`
  (注入式 `BookDecayInput` provider),每本 book 的 `DecayReport` 落 `decay_alerts.jsonl`。

**修复**

- **CI 账单**:`ci.yml` 里 `docs` / `web-frontend` / `qlib-lab` 三个 job 是 qs-11b 拆分时
  漏删的副本,导致**每个 `src`/`tests` PR 都白跑一遍 mkdocs + npm build + qlib 装环境**
  (Actions 花费主因)。现已删除,这三面只由 `docs.yml` / `frontend.yml` / `qlib.yml` 按
  路径触发,`ci.yml` 只留 `quality`(lint·type·test)+ `advisory`。
## 2026-07-18 · jungle DSL 动态字段 allowlist:公式挖矿越过纯量价([#317](https://github.com/ChiChasesCheese/Quant-Stroller/pull/317))

**变更**

- `quant.alpha.jungle.dsl` 的字段闸从硬编码 `DATA_FIELDS` 改为参数化:`_validate(tree,
  allowed_fields=…)` 默认仍是历史 OHLCV 词表(proposer 语法检查逐字不变),`evaluate` 按
  **实际 bundle 键**校验并构建命名空间 → 公式可引用 provider 供给的非量价面板(基本面/做空/
  宏观),而 OHLCV-only bundle 行为完全不变。跨模态挖矿 spec
  [#311](https://github.com/ChiChasesCheese/Quant-Stroller/pull/311) 的 keystone(`qs-sr1`);
  设计见 `docs/superpowers/specs/2026-07-18-cross-modal-jungle-mining-design.md`。
## 2026-07-18 · jungle 声明式挖矿入口 mine_from_requirements([#318](https://github.com/ChiChasesCheese/Quant-Stroller/pull/318))

**新增**

- `quant.alpha.jungle.mine_from_requirements(requirements, market, providers, fwd, …)`:调
  `resolve_bundle` 把声明的数据轴(如 `("ohlcv", "fundamental")`)解析成 bundle 再跑 `mine`,
  未覆盖的轴 fail-loud(`LookupError`)绝不静默退化成纯量价搜索。搜索机制不变,只换 bundle
  来源。配合 [#317](https://github.com/ChiChasesCheese/Quant-Stroller/pull/317) 的 bundle-keyed
  allowlist,这是 miner 搜索"价×基本面/做空/宏观"公式的入口(`qs-sr2`,spec
  [#311](https://github.com/ChiChasesCheese/Quant-Stroller/pull/311))。

## 2026-07-18 · backlog md 退役:开放票只认 beads + 自动票据看板([#312](https://github.com/ChiChasesCheese/Quant-Stroller/pull/312))

**变更**

- **删除并 gitignore** `research/BACKLOG.md` / `BACKLOG_OF_BACKLOG.md` /
  `research/backlog/*.md`(保留 `tickets.jsonl` 审计镜像);文档站不再渲染跨轮记忆原文,
  只保留「票据看板快照(自动)」。
- **Scout 落账去 md 兜底**:`file_ticket` / triage accept 在 bd 缺席时抛
  `BeadsUnavailableError`(HTTP 503);补迁 4 张遗留 scout 票
  (`qs-i2c` / `qs-9hf` / `qs-bc9` / `qs-qst`)。
## 2026-07-18 · Grok PR 批次审计修复([#304](https://github.com/ChiChasesCheese/Quant-Stroller/pull/304))

对 #265–#301 弱模型批次做系统审计后修掉可落地的缺陷(机器闸全绿但静态审计抓到的问题)。

**修复**

- **累计 DSR 计费别名合并低估(研究诚实闸)**:`ledger._cumulative_trials` 取代旧的
  `max(n_trials_effective)`——别名合并的 family 若两条 lineage 各自独立累积计费,取 max
  会永久放过较小 lineage 的多重检验计费(且 `fillna` 下一条现代行会丢弃另一条 legacy 和)。
  新逻辑对未并集 lineage 求和,仅对写入时已吞并别名并集的行(新列 `n_trials_effective_scope
  == "family-union"`,由 `harness` 标记)取 max;`family_history` + `scoreboard.cum_trials` 共用。
- **scout 漏斗鲁棒性**:`harvest_video_ideas` 逐频道先经 `record_fn` 落 raw 再 upsert 推进
  catalog 去重(崩溃窗口不丢视频线索,CLI 接线 `record_fn`);`triage._write_once_json` 走原子
  写 + 损坏 sidecar 自愈(不再永久卡死 `triage-reconcile`);`backlog` BD_BIN 配错回退 md 兜底;
  `insights` 去掉无 TTL `.lock`(SIGKILL 孤儿锁会静默吞洞见);web 建票 md 兜底存为
  `md-fallback:<path>`,幂等守卫视其非真票以便后续升级为 bd 票。
- **回放风控时钟**:`papertrack._replay` 传 `now=asof`(UTC 归一),风控速率窗跑模拟时间而非墙钟。
- **xref 空存储不再静默全绿**:`check_xref` 对空 ledger/vault 根发 `empty-ledger`/`empty-vault`
  finding;`search._plateau_gate` 全 NaN Sharpe 网格跳过而非 `idxmax()` 崩 sweep。
## 2026-07-18 · daily flow 巡检 + 统一 routine 告警([#305](https://github.com/ChiChasesCheese/Quant-Stroller/pull/305), qs-f99)

**新增**

- **`quant.scheduler.flows.daily` patrol**:daily flow 增加 `data-health` 与 Yahoo↔EODHD
  reconcile 巡检任务;失败/零产出经 `NotificationManager`(console +
  `research/ops/routine_alerts.jsonl` + 可选 webhook)统一出口,一个日周期内可见。

## 2026-07-18 · 报告层两件:交易序列 Monte Carlo + 增量持仓边际贡献

**新增**

- **交易序列 Monte Carlo 报告层(qs-igq,[#306](https://github.com/ChiChasesCheese/Quant-Stroller/pull/306))**:`quant.backtest.trades.monte_carlo_trade_paths`
  对 `trades_from_weights` 的逐笔 P&L 流做 circular block-bootstrap(block 保留连胜/连亏,block=1 退化
  为 i.i.d.),输出最大回撤分位数 + 破产概率 + 中位终值,seed 固定逐位可复现;`quant.experiment.report.monte_carlo_section`
  渲染 Markdown 小节。**报告层,不参与判决**——回答"实测回撤是运气还是结构"。
- **增量持仓边际贡献报告(qs-r0c,[#306](https://github.com/ChiChasesCheese/Quant-Stroller/pull/306))**:`quant.portfolio.marginal_contribution`
  把候选 pod/family 的边际 Sharpe(w→0 斜率)拆成**收益驱动** `(mu_c-mu_b)/sig_b` 与**分散化驱动**
  `S_b·(1-rho·sig_c/sig_b)` 两来源,并附固定测试权重扫描的精确 ΔSharpe;`marginal_contribution_report`
  渲染报告。纯因果函数,非 allocate 闸门。

## 2026-07-18 · docs 站 textbook 降噪([#302](https://github.com/ChiChasesCheese/Quant-Stroller/pull/302), qs-azq)

**变更**

- **删低熵重复 idea 页 + 过时结论对齐**:移除 `fx-value-sweep`(并入 fx-value);
  playbook / strategy-families / fx-value 与 research-log 一致(FX value/carry 已证伪或
  REJECT,lead 是多资产 book);live 因子目录只展示研究面,原料库条数降为脚注;
  自动研究报告 denylist 去掉近重复 scoreboard dump;稳定锚点修链。

## 2026-07-18 · scoreboard family 别名收敛([#299](https://github.com/ChiChasesCheese/Quant-Stroller/pull/299), qs-dgj)

**变更**

- **`canonical_family` + scoreboard 聚合**:新增 `quant.experiment.family_aliases`
  (与 xref 共用 `config/family_aliases.json`);`scoreboard` 按 canonical 合并别名行并暴露
  `aliases` 列;`family_history` 跨别名累计 trials,不改写历史 ledger parquet。

## 2026-07-18 · 架构闸接入 CI(resolved drift + committed xref)([#298](https://github.com/ChiChasesCheese/Quant-Stroller/pull/298), qs-4ly)

**新增**

- **CI market resolved `--check` + committed xref smoke**:quality job 在 docsgov 前跑
  `scripts.resolve_market_configs --check`;pytest 对 `research/ledger`+`research/vault`
  断言 `check_xref` findings 为空,防 alias/栈/悬空引用回归。顺带去掉 LiveEngine 与
  market yaml changelog 段之间多余的 `---`。

## 2026-07-18 · curated Scout 洞见一键建票([#296](https://github.com/ChiChasesCheese/Quant-Stroller/pull/296), qs-frb)

**新增**

- **curated insight → `file_ticket`**:`Insight` 增加 `next_action`/`module`/`ticket_id`;
  `POST /api/reports/insights/ticket` 对 curated+next_action 调用 `file_ticket` 并
  `attach_ticket`;前端 Scout 洞见卡片展示「下一步」和「建票」按钮,重复点击按已附着 `ticket_id` 幂等。

## 2026-07-18 · sweep plateau_ratio WARN 诊断

**新增**

- **`quant.experiment.search` plateau_ratio([#294](https://github.com/ChiChasesCheese/Quant-Stroller/pull/294),票 qs-3o3)**:
  在参数网格最优邻域(Chebyshev-1)计算
  `plateau_ratio = neighbor_mean_sharpe / best_sharpe`,并以 WARN-only 的 `gate_plateau`
  标注尖峰(低比值)/高原(高比值);永不改变 PASS/REJECT、`n_trials` 或 PBO 数学。

## 2026-07-18 · LiveEngine 风控时钟透传

**修复**

- **LiveEngine replay throttle([#295](https://github.com/ChiChasesCheese/Quant-Stroller/pull/295),票 qs-aac)**:
  `LiveEngine.tick(now=...)` 现在透传到 `RiskManager.check(now=...)`,固定时钟 replay 下
  `max_orders_per_window` 判定可复现;`now=None` 保持原墙钟默认行为。

## 2026-07-17 · market yaml schema gate + resolved config dumps

**新增**

- **Market config validation + resolved dumps([#291](https://github.com/ChiChasesCheese/Quant-Stroller/pull/291),票 qs-vte)**:`market_config()` 现在经 pydantic
  `extra=forbid` 校验 `config/markets/*.yaml`(非法 key/类型/未知 `data.source` 加载即失败);
  `uv run python -m scripts.resolve_market_configs [--check]` 生成/校验
  `config/markets/resolved/*.yaml`,让 PR diff 直接展示 instruments/fees/MarketStructure/risk/cost
  accessor 默认值的生效变化。

## 2026-07-17 · ledger/vault xref 完整性闸

**新增**

- **`quant.experiment.xref`([#290](https://github.com/ChiChasesCheese/Quant-Stroller/pull/290),票 qs-p5y)**:新增 ledger/vault/config 交叉引用检查,覆盖 vault
  strategy→ledger exp、strategy→factor、book→strategy 悬空引用,已知 family alias 未登记,以及非法
  `stack` 取值;新增 `config/family_aliases.json` 种子供后续 qs-dgj 收敛使用。

## 2026-07-17 · scout triage bd fallback reconcile

**修复**

- **`quant.scout.triage` md fallback 回灌([#292](https://github.com/ChiChasesCheese/Quant-Stroller/pull/292),票 qs-2x3)**:`bd` 发现顺序补上 `BD_BIN` 与
  `~/.local/bin/bd`,云 session 装在用户目录时 accept 不再误走 md 兜底;新增
  `quant triage-reconcile` 扫描 `ticket_id` 以 `.md` 结尾的 accept verdict,按
  `idea:<id>` external-ref 回灌 beads 并写 `research/ideas/reconcile/<idea_id>.json`
  sidecar,保持 verdict write-once。

## 2026-07-17 · scout-harvest 视频源进 triage 漏斗

**新增**

- **`quant scout-harvest --include-video`([#287](https://github.com/ChiChasesCheese/Quant-Stroller/pull/287))**:视频
  discovery(catalog 频道 + upsert 新增 only)经 `RawIdea.from_video` 落入 ADR-0005 raw idea
  事件日志,与 arXiv/repo 同过 `triage-queue`。`--video-limit` 默认 20;不改旧六档
  `video-insights`/`save_insights` 路径。票 qs-ozq。

## 2026-07-17 · insights 按 item 不可变追加(消日文件写竞争)

**修复**

- **`save_insights` 反模式 C([#288](https://github.com/ChiChasesCheese/Quant-Stroller/pull/288),票 qs-6go)**:按日
  `YYYY-MM-DD.json` read-modify-write 整文件回写在并发下会 lost-update。现改为
  `research/insights/items/<insight_id>.json` write-once(`tmp`+`os.replace`);`load_insights`
  union legacy 日文件 + items(幂等去重)。mkdocs Scout 洞见流改走同一 loader。CLI/web 读路径不破。

## 2026-07-17 · SIT 签名 Transformer 复现(端到端 CVaR 配置)

**新增**

- **`quant.sit` 模块([#269](https://github.com/ChiChasesCheese/Quant-Stroller/pull/269))**:Hwang & Zohren
  (arXiv:2510.03129)官方代码的忠实 port——二阶路径签名/交叉签名窗口特征(向量化 einsum,与官方逐
  样本循环逐位等价,tests/sit 钉死)、官方 `Dataset_Sig` 语义(PIT 断言)、因子化注意力 SIT 模型、
  decision-focused CVaR 损失、官方训练循环与评估协议;`prices_from_panels` 接 `ohlcv_panels` 数据面。
  复现编排 `research/sit_reproduction/`(官方数据集 + fornax GPU runbook + `--gate-weights` 离线过闸)。
  结论:方法论复现成功,alpha 三池全 REJECT——读 [SIT 思路页](ideas/sit-signature-transformer.md)。

## 2026-07-16 · 全天候因子择时工具 + CN 个股因子库 + 维度阶梯实验

**新增**

- **全天候工具 `quant.factortiming.allweather` + CLI `quant allweather`([#254](https://github.com/ChiChasesCheese/Quant-Stroller/pull/254))**:#252 引擎之上的
  部署层——`load_factor_library(markets, exclude=)` 从**一个**标准化 `FactorReturnStore` 装载跨市场
  因子池(exclude 在完整行过滤**之前**,短史因子不截断池);`run_allweather` 产出 OOS 证据(毛/净
  Sharpe vs 静态/等权/λ=0,轮动换手按**每因子所属市场**单边成本计费)、**λ 风控仪表盘**
  `diagnose_lambda`(stable/unstable/**pinned_max**=引擎自认无择时信号,事前红绿灯)与**可部署目标书**
  (部署时 λ* 用全部已完成验证块重选、全样本 KNS 权重经当期预测变量坍缩、gross=1)。
  `FactorReturnStore.list_factors()` 枚举。TDD 12 测试(合成 store,零网络)。
- **CN 个股因子库(fornax jqdata,`research/factor_timing_nagel/cn_stock_factors.py`)**:hs300+zz500+zz1000
  PIT 宇宙(3556 只,2005→2026),月频十分位 L/S,formation 日**停牌/一字板双重可交易过滤**、每腿≥30 只;
  量价族(动量/反转/波动/beta/Amihud/52周高/隔夜)+ jqdata 估值族(size/BP/EP/SP/换手),16 因子标准化
  落 `market_data/factors/CN_*`。派生库统一留存:`FX_*`/`CRYPTO_*`/`CNIDX_*`(指数价差对照臂,独立
  `cn.index` 池)经 `refresh_derived_factors.py` 同 store 沉淀,store 现 51 因子跨 5 池。
- **维度阶梯实验(`dimension_ladder.py`,回答「是不是只因维度不够」)**:同市场同窗对照——US K=5→20
  (KJ 60→540,43 年 OOS,n=516)择时溢价 **+0.11→+0.44(±0.19)**(λ 均 stable)——维度是真燃料;
  CN 6 指数价差→15 个股因子(KJ 78→330,同窗同月网格 2021-26,n=60)溢价 **−0.29±0.48,相邻协议
  翻成 +0.10、λ 诊断横跳**(维度非充分条件:信号不可识别,事前即可判「别开」)。结论:维度必要
  不充分;λ 仪表盘 + 跨协议敏感性 = 部署前红绿灯。独立六维审查两轮:1 blocker+5 major 修复后
  round-2 判决通过。报告 `research/factor_timing_nagel/dimension_ladder_report_zh.md`。

---

## 2026-07-16 · 测试按模块分包 + agent hygiene

**变更**

- **`tests/` 按 `src/quant` 分包([#260](https://github.com/ChiChasesCheese/Quant-Stroller/pull/260))**:扁平
  `tests/test_*.py` 迁入 `tests/<module>/`（含 `review/`），`tests/README.md` + `tests/LAYOUT.tsv`
  供查找与 handoff；修正嵌套后的 repo-root / fixtures 路径；CI baseline 指向
  `tests/cli/test_cli.py`。
- **Cursor / Claude 弱模型协作([#260](https://github.com/ChiChasesCheese/Quant-Stroller/pull/260))**:`.cursor/rules/*`、
  project skills（`weak-model-maintenance` / `mirror-adapter-test` / `coverage-gap`）、`AGENTS.md`
  模型路由表。顺带更新 docs 内旧 `tests/test_*.py` 引用路径。

---

## 2026-07-17 · Bugbot 永不挡合并(`review-merge-gate`)

**变更**

- **`quant.review.merge` + `quant review-merge-gate`([#258](https://github.com/ChiChasesCheese/Quant-Stroller/pull/258))**:合并闸只看本仓 GitHub Actions;
  `Cursor Bugbot` check(含 NEUTRAL/failure/缺席)与「usage limit reached」类 infra 评论一律忽略。
  `review-sync` 默认 exit 0(可用 `--strict`);resolve-ticket / `/consume-review` 明确:额度用尽时其他 agent 照常 squash-merge。
  见 [Cloud Review 闭环](guides/cloud-review-loop.md)。

---

## 2026-07-16 · Cloud Review Loop(`quant.review`)——Bugbot 评审回流任意 Agent

**新增**

- **评审回流模块 `quant.review`([#256](https://github.com/ChiChasesCheese/Quant-Stroller/pull/256))**:把 Cursor Bugbot / 人类评审 / CI 失败从 GitHub PR
  拉进结构化 inbox(`.review_inbox/pr-N.jsonl`)+ ActionPlan,供 Cursor Cloud、Claude Code、
  fornax 等任意 coding agent 同令牌继续修。入口:`quant review-sync` /
  `python -m quant.review sync|inbox|plan|rubric`。注入式 `Fetcher`/`Runner`,测试零网络。
  设计见 `docs/superpowers/specs/2026-07-16-cloud-review-loop-design.md`;操作指南
  [Cloud Review 闭环](guides/cloud-review-loop.md);skill `/consume-review`。
- **新模块结构闸 `quant.review.rubric`([#256](https://github.com/ChiChasesCheese/Quant-Stroller/pull/256))**:新增 `src/quant/<pkg>/` 必须同时有 design spec、
  `tests/test_<pkg>*`、docs 页、同 PR changelog、且顶层不耦合其他 `quant.*`(低耦合高内聚)。
  与 `.cursor/BUGBOT.md` 对 Cloud Reviewer 的要求对齐;changelog 闸同时覆盖 Web 控制台
  「更新日志」(原样读 `docs/changelog.md`)。
- **Bugbot 项目规则 + resolve-ticket 闭环([#256](https://github.com/ChiChasesCheese/Quant-Stroller/pull/256))**:提交 `.cursor/BUGBOT.md`;resolve-ticket Step 8
  的占位符 `subscribe_pr_activity` 换成真实命令 `quant review-sync`。
- **Prop-shop 入站过滤([#256](https://github.com/ChiChasesCheese/Quant-Stroller/pull/256))**:丢弃 outdated inline、本仓 CI advisory 标记、LGTM fluff;body 截断 4k;
  ActionPlan 默认最多 25 条并记 `overflow_count`——agent 上下文有限、评审预算有限。

---

## 2026-07-16 · 高维因子择时复现 + 可重用因子收益数据源

**新增**

- **因子收益数据源 `quant.data.factors`([#252](https://github.com/ChiChasesCheese/Quant-Stroller/pull/252))**:
  `quant.data.macro` 的「收益序列」孪生层——源无关的 `(factor_id, date) -> ret`(十进制、零成本因子组合
  收益)。`FactorReturnSource` 抽象基类 + `KenFrenchSource`(Ken French 库,免费无 key,解析月度块、
  月末 UTC 打戳)+ git 友好 cache-first `FactorReturnStore` + `load_factors`/`factor_panel`。catalog 可
  无痛扩到 JKP 131 因子(加字段 + adapter,引擎不动)。已提交 FF5+MOM 1963→2022 缓存。
- **因子择时引擎 `quant.factortiming`([#252](https://github.com/ChiChasesCheese/Quant-Stroller/pull/252))**:
  复现 Lehnherr, Mehta & Nagel (2025)《Optimal Factor Timing in a High-Dimensional Setting》(FAJ 81(2))。
  managed 组合(`G=X·F`,常数预测变量把原始因子留在池内)+ 三层收缩(Ledoit-Wolf 缩放单位阵协方差 →
  KNS(2020)权重向静态组合收缩 → 因子轮动 gross=1 重标)+ 扩展窗口 OOS(λ 按累积验证块夏普选)。
  真数据复现:择时打败静态(OOS Sharpe 0.84 vs 0.66,FF × 115 择时组合)、也打败等权(0.79);
  KJ≈T 时未收缩 λ=0 组合崩到 0.63(跌破静态)——复现「高维下收缩不可或缺」。细节见
  `research/factor_timing_nagel/`。
- **高维因子库 + JKP 数据源([#252](https://github.com/ChiChasesCheese/Quant-Stroller/pull/252))**:
  ① `catalog` 加 15 个深历史 Ken French Hi-Lo 十分位价差因子(`FactorSeries.ken_french_spread`,
  `KenFrenchSource` 算 `hi-lo`),FF5+MOM 合计 ~20 个真实异象因子(`HIGH_DIM_FACTORS`),× 宽预测变量库
  → **KJ=1600 择时组合**(落在论文 1572–18209 区间),真高维下 timed 0.94 vs 静态 0.67 vs 未收缩
  λ=0 **0.40**(随维度升高持续崩塌)。② `JKPFactorSource`(Jensen-Kelly-Pedersen 131 因子库):S3
  bucket 列举公开(`list_characteristics` 实时发现 166 个特征),但美股收益文件受 WRDS 授权门控(403),
  离线 `fetch` 抛 `JKPUnavailableError`——paved-but-dormant(同 `EODHDIndicatorSource`),在 fornax/WRDS
  上直接接引擎、零改动。③ `build_default_predictors(macro=...)` 广播宏观预测变量(深历史 FRED 沙箱不可达,
  fornax 供给)。Ledoit-Wolf `b2bar` 向量化(去掉 T 个 nxn 外积,KJ≈1500 可跑)。
- **跨市场检验 + 隐含权重暴露([#252](https://github.com/ChiChasesCheese/Quant-Stroller/pull/252))**:
  ① `TimingResult.implied_weights` 暴露 OOS 逐期实际持有的因子书(layer-3 gross=1 后),部署/换手/
  成本核算的入口。② 同一引擎、同一配方跑 US/FX(Yahoo 8 对)/CN(EODHD 6 指数)/crypto(OKX 周线
  8 币)+ US+FX+CN global 合并池(KJ=1110):US 高维 timed 1.23(净 1.16)vs 静态 0.75;单一小市场
  (K=4~6,低维)择时无增量、且 crypto 里 λ 全程钉在最大收缩(引擎自动退回静态 = 风控属性实证);
  global 合并回高维后增量恢复为正(0.23 vs 0.09)。**择时溢价是高维现象**——跨市场复现论文机制。
  中文报告 `research/factor_timing_nagel/cross_market_report_zh.md` + `cross_market_oos.png`;
  价格缓存不进 git(bars 政策),衍生 OOS 序列/JSON 提交。

---
## 2026-07-17 · Alpha-Jungle 组合闸:对论文主张的正面检验(REJECT,闭环)

**新增**

- `research/alpha_jungle_ensemble_e2e.py` — 单条全灭后的 apples-to-apples 检验:39 条 zoo 喂进因果
  walk-forward `rolling_ridge`(alpha_zoo_e2e 超参原封,embargo=holding-1),对**组合信号**过闸。
  结果:组合 rank-IC +0.044(=论文量级)但 IC-IR 0.31 vs 论文 1.2+,Sharpe +0.20、DSR 0.021 → REJECT —
  且 zoo 按全样本 IC 选入的向上泄漏对它有利,REJECT 因此保守安全。根因与单条相同:同轴特征组合不出
  breadth。ledger `ajens_zoo_cn`;特征经 vault seam 落库(`ajens_zoo_*`,n_candidates=150)。

## 2026-07-15 · Alpha-Jungle 收尾:t-stat 地板 / 消融曲线 / vault seam / 可视化报告

**变更**

- `quant.alpha.jungle.score`:admission 地板从裸 \|IC\| 改为 **IC t 统计量(AR(1)/Kish 有效样本量修正)**,
  `DEFAULT_IC_TSTAT_FLOOR=3`。为什么重要:裸 \|IC\|≥0.01 在 3307 名面板上是 ~40σ、在 12 名测试面板上是纯运气 —
  同一个数在两个 regime 意义相反;且 21 日重叠收益令朴素 t 夸大 ~4.6×。TDD 抓到两个真统计 bug
  (零方差短路把完美预测器判成"无证据";重叠自相关让 4/20 噪声过 t≥3)。CN 实测:150 条过闸 100 → 39。
- `mine()` 返回 `MineResult`(zoo + **admission 曲线** + evaluated/failed)— 论文 Figure 5 的观测量。
  修正后 FSA 消融**可判读**:变异 proposer 下两臂曲线几乎重合(39 vs 40)= FSA 无增益的诚实零结果。
- `jungle/persist.py`(**vault seam**,架构评审候选 01):`save_zoo()` 把矿产存为 vault 因子,
  `extra["n_candidates"]` 随身携带整场搜索的多重检验账单;e2e 改走 `gate_vault_factor`
  (从产物读 n_trials、`sign(rank_ic)` 定方向)。DSR 诚实性从命令行参数变成结构性质。
- `operators.py` 补齐 `pct/skew/kurt/ts_zscore`(候选 02)— jungle DSL 的 OPERATORS 现在是纯词表映射。
- `OpenAICompatProposer` 加 429/5xx 指数退避(免费档上游节流严重;坏公式不重试 — 浪费配额)。

**新增**

- `research/alpha_jungle_report.html` — 三图可视化报告(种子跨市场 IC / 挖矿产出 IC-Sharpe 散点 /
  FSA 消融曲线),亮暗双模式,悬停全数字,附方法与收据表。两张 bd 票(qs-6o9/qs-5m4)已关。

## 2026-07-15 · Alpha-Jungle 完整 LLM+MCTS 挖矿框架 + 三 provider seam

**新增**

- `quant.alpha.jungle` 包(由原 `alpha_jungle.py` 扩成)——AAAI2026 论文框架的完整实现:
  `zoo.py`(F_zoo 效果库)/ `score.py`(论文五维打分)/ `fsa.py`(Frequent Subtree Avoidance,eq.11-12)/
  `proposer.py`(**LLM seam**)/ `mcts.py`(UCT 选择→按最弱维度扩展→评估→回传)。102 测试,零网络。
  为什么重要:`Proposer` 是 Protocol,整个 MCTS 循环能离线确定性跑完,**不需要 API key、零成本**。
  细节见[思路页](ideas/alpha-jungle-llm-mcts.md)、PR #251。
- `OpenAICompatProposer` + `[llm]` extra —— OpenRouter(免费档)/ DeepSeek / Moonshot(Kimi)/ 本地 Ollama。
  依据是论文自己的 Figure 6:Gemini-2.0-flash-lite 的 IR **最高**(1.27)而成本只要 \$7.5,
  GPT-4.1 是 1.23 / \$74.4 —— **贵的模型没换来更好的结果**。它与 `ClaudeProposer` 是**兄弟而非套壳**:
  各说各家 SDK(Opus 4.8 移除了 temperature、发了就 400;OpenAI 兼容端点吃它且正是多样性旋钮),
  共享的是系统提示、prompt 构造和 DSL 白名单。两个真 vendor 才让这个 seam 从假想变成真的。

**变更**

- `score.py` 性能:候选只 rank 一次并复用(IC/turnover/diversity),新增 `rank_for_diversity()` 让调用方
  缓存 zoo 成员的 rank;`mine()` 每场只 rank 一次 fwd。改前 CN 真面板(3307×5138=17M 格)一场 150 次
  搜索要 **~28 小时**,是 fornax 上跑才暴露的(测试面板太小看不见)。测试用数 `rank()` 调用次数锁住契约。

**结论(研究,仅索引;数字见[研究总账](research-log.md))**

- 三段全 REJECT,但信息量递增:①论文六条种子在美股 \|rankIC\|≈0.003 不迁移;②回 A 股跳到 0.012–0.046
  (≈论文量级)但**四条 IC 为负**(论文 IC 表是喂进 ML 模型之后的,模型学符号);③自建挖矿器真跑 CN,
  top 条 \|rankIC\| 0.043–0.049 = 论文量级,但按 `n_trials=150` 整场搜索付 DSR 后**全 REJECT**,
  且挖出的是 **size/流动性代理换皮**(`Ma(volume,10)*Max(close,20)` = 成交额/市值,rankIC −0.048),
  独立佐证了既有的「zz1000 微盘 sleeve = 纯 size 赌注」判决。
  脚本 `research/alpha_jungle_mine_e2e.py`,ledger `ajmine_*`。

## 2026-07-15 · Alpha-Jungle 算子 DSL:LLM 公式因子评估器（AAAI2026）

**新增**

- `quant.alpha.alpha_jungle`——AAAI2026 论文 *Navigating the Alpha Jungle*（[arXiv:2505.11122](https://arxiv.org/abs/2505.11122)）的**评估器**半边：`evaluate(formula, panels)` 把 LLM 吐的公式字符串经 AST 安全闸（白名单算子 + 声明字段 + `+-*/`,禁属性/下标/语句,前视不可表达）算成因子面板,复用 `quant.alpha.operators` 算子基座。附论文六条 "Effective Alpha Repository" 种子公式 `ALPHA_JUNGLE_SEEDS` 与 `with_vwap` 典型价代理。为什么重要:任意 LLM/人产出的公式字符串现在能安全、因果地进 `panel_signal → run_experiment` 门禁。细节见[思路页](ideas/alpha-jungle-llm-mcts.md)、PR #251。

**结论(研究,仅索引;数字见[研究总账](research-log.md))**

- 六条种子在 74 只美股大盘上全 REJECT、|rankIC|≈0(论文在 CSI1000 报 ~0.05)——CN 中小盘挖的 alpha 不迁移到美股大盘(off-fornax 读不到 A 股面板)。脚本 `research/alpha_jungle_e2e.py`,ledger `aj_*`。

## 2026-07-14 · 事件日志/派生投影原则 + scout 想法漏斗 + changelog 治理硬闸

**新增**

- **scout 想法漏斗 `quant.scout.triage`([#246](https://github.com/ChiChasesCheese/Quant-Stroller/pull/246),ADR-0005)**:
  把 scout 的「蒸馏+落地」从 agent 手动变成「确定性轨道 + agent 判断」。**raw idea 事件日志**
  (`RawIdea`,`idea_id=content-hash(源+自然键)` 幂等 harvest,一 idea 一不可变文件
  `research/ideas/raw/`)→ **agent 复审**(rubric 接 scoreboard 饱和度/bd 去重/小容量论点)→
  `accept` 建 bd 票(**优先级由 agent 判,非硬编码**;`idea_id` 作 `--external-ref`)/ `reject` 归档留痕。
  三 CLI:`quant scout-harvest` / `triage-queue` / `triage-apply`(Python 给动词,agent 给判断)。
  GitHub 靠交互式 MCP `search_repositories` 桥接(cron 空,详见页内表)。见
  [Scout 洞见管线](concepts/video-scout-pipeline.md)。
- **changelog 治理硬闸 `quant.docsgov.changelog`([#250](https://github.com/ChiChasesCheese/Quant-Stroller/pull/250))**:改 `src/quant/**/*.py` 的 PR 必须在同 PR
  更新本页、且新增条目须带 PR link + bullet,否则 `docsgov all` FAIL。把原 `narrative` 的 changelog
  软 advisory **升级成硬闸**(research-log 仍软 advisory)。新 `docsgov changelog` 子命令 + 接进 `all`。

**变更**

- **实验 ledger 定性为「不可变事件日志」、刻意不迁 RDBMS([#244](https://github.com/ChiChasesCheese/Quant-Stroller/pull/244),ADR-0004)**:
  ledger = append-only 事件日志(写模型,一 run 一不可变 parquet、无锁并行写);scoreboard/family_history
  = 派生投影(读模型,重了按 ADR-0003 用 dbt 物化)。感知的「难维护」是别名/引用/schema 语义问题非
  存储问题——不上 DB。CONTEXT.md 补 ledger/派生投影/想法漏斗术语。

---

## 2026-07-13 · crypto 永续 funding-rate 数据线(puller → 契约 → warehouse)

**新增**

- **`quant.data.funding`(票 qs-m2w)**:Binance Vision 公共静态 S3 的 funding-rate 原始层——
  `scripts/funding_archive.py` 幂等归档月度 fundingRate zip(2020-01→,30 个头部 USDT 永续,
  18.8 万笔结算)+ 永续/现货 1d klines(基差用,**不走 ccxt**,其仍是执行面 opt-in)+ 日度
  metrics(OI/多空比,`--metrics` opt-in)。loaders 读时归一(schema-on-read),
  `annualized_funding` 按每笔自己的 `interval_hours` 年化(**8h/4h/2h 混制式,严禁 3×365**——
  实测 SOLUSDT 在 FTX 崩盘窗 8h→4h→2h 连切、费率顶 −2% clamp)。对账源 Deribit
  (`quant.data.funding.deribit`,日累计差 1-6bps);OKX 历史接口实测返回空,执行-历史场地
  基差记为契约风险。契约 `config/data_contracts/crypto_funding.yaml`(grain
  symbol×funding_time,pit=true,真数据 validate OK)。
- **warehouse funding 切片**:`stg_crypto_funding` → `funding_daily`(日频面板:实收累计 +
  正确年化),独立 `crypto_funding.yml`(不动共享 sources/schema),singular 测试
  |rate|>2%(阈值取实测 clamp,1% 会误杀真实的 FTX 危机打印);fixtures 合成样本 + 真数据
  dbt build 双绿。策略判决(双 REJECT)见[研究总账](research-log.md)与
  [思路页](ideas/crypto-funding-carry.md)。

## 2026-07-13 · 社媒 scout:小红书图文笔记 + X 推文免登录抓取

**新增**

- **`quant.scout.social` + CLI `quant scout-post <url>`**:小红书笔记(xhslink 短链/完整 URL)
  与 X 推文的统一 `SocialPost` 抓取。小红书走**移动端 UA 的 SSR 路线**(桌面 UA 撞登录墙,
  移动 UA 下服务端把完整笔记渲染进 `__INITIAL_STATE__`,标题/正文/全部图片/评论免登录可得,
  短链的 `xsec_token` 必须原样保留);X 走 fxtwitter 公开 JSON(`api.fxtwitter.com`,需浏览器
  UA;局限:`x.com/i/article/` 长文只能拿到链接与元数据)。`--images-dir` 把笔记图片落盘——
  图文笔记关键信息常只在图里,**读图蒸馏是 agent 的视觉活**(与 video scout「转写归模块、
  蒸馏归 agent」同一分工),不引 OCR 依赖。

---

## 2026-07-13 · CI 按路径瘦身 + 本地 pre-commit 闸(Actions 分钟预算化)

**变更**

- **CI 拆分**(票 `qs-11b`;动因=私有仓 Actions 免费额度撞墙):单 workflow 8 job → 6 个
  按路径触发的 workflow(core `ci.yml` / `docs` / `frontend` / `qlib` / `warehouse` /
  `baseline`)。docs-only PR 从 8 job 降到 1-2 job;qlib/warehouse/frontend 只在对应目录
  变更时跑;baseline-remote 改每周二 cron + 篮子/供给代码变更时 + 手动;两个 advisory
  提醒合并为一个 job(每 job 最低计费 1 分钟);docsgov 双挂(src 变→quality 查,
  docs 变→docs 查,两方向都不漏)。
- **本地 pre-commit 闸**:`.githooks/pre-commit`(启用:`git config core.hooksPath
  .githooks`,已入 One-time setup)——按暂存路径条件化跑 ruff check/format、mypy src、
  mkdocs strict;fail-loud 不自动改文件;逃生门 `--no-verify`。定位:本地是第一道闸,
  CI 是中立复核(agent 自治合并的地基),不是首次发现。
## 2026-07-13 · 修复:video-insights 全量重拉膨胀(qs-gg8)

**修复**

- **`quant video-insights` 洞见文件无界膨胀根治**(#224,票 qs-gg8):缺省 `--limit=None`
  每次全量拉频道历史,而 `save_insights` 只在同日文件内按标题幂等——每个新日期的洞见文件
  都被整段历史回灌(2026-07-12 实测 4126 条历史把 271 行文件灌到 37000+ 行)。现在
  `VideoCatalog.upsert_videos` 返回**新增 VideoItem 集合**(原为计数,顺带补批内 video_id
  去重),`run_video_insights` 只把新增行送 `video_digest`——去重以目录为准,历史绝不再落
  当日文件;首采完整历史(入库一次)仍保留。回归测试
  `test_rerun_on_new_date_does_not_refill_history` 钉住事故形态。

## 2026-07-13 · 契约 timezone 两端强制 —— 声明字段从描述性升级为读写双端闸

**新增**

- **读端**:`validate_contract` 新增 `timezone` check(票 qs-eeg,spec
  `docs/superpowers/specs/2026-07-13-contract-tz-enforcement-design.md`)——样本日期轴的 tz
  与契约声明对账:tz-aware 轴撞 naive 声明或撞错时区 → **FAIL**;具名 tz 声明配 naive 日历日
  在日频粒度 OK(cn 全家现实形态)、分钟级无 epoch 载体列 → **WARN**(`us.intraday` 的
  int `timestamp` 列被识别为 UTC 载体)。fornax 现实对账扫描(`scripts/data_contract_scan.py`)
  自动覆盖;顺手修复 tz-aware 样本会让 coverage/freshness 比较直接 TypeError 崩掉的潜在 bug。
- **写端 fail-loud**:`MacroStore.write` / `IntradayStore.write_bars` 对 naive 日期抛带指导的
  `TypeError`(此前 `utc=True` 静默本地化);`scripts/eodhd_archive.py` 落盘前 assert——EOD
  `date` 列带 tz offset(vendor 漂移)→ `ValueError`,intraday 无整型 `timestamp` 列 →
  `ValueError`(删除 `df.columns[0]` 静默回退)。
- **入参分频段**:`quant.core.clock.require_tz_aware`(`to_utc` 的分钟级对偶)——
  `load_bars`/`ingest`/`EODHDIntradaySource.fetch_bars`/`IntradayStore` 读窗对 intraday
  timeframe 的 naive `start`/`end` 抛带说明的 `TypeError`;日频维持 `to_utc` 边界归一不变。

---

## 2026-07-13 · Backlog 票据化(beads/bd)—— 开放票唯一事实来源 + 文档站自动看板

**新增**

- **beads(bd)票据系统**(#219,spec `docs/superpowers/specs/2026-07-13-beads-backlog-orchestration-design.md`):
  P0-P2 全部 52 张开放票迁入 bd(prefix `qs-`),`bd ready --json` 取代人肉通读 backlog 文件;
  claim 带 lease、依赖图阻塞语义;跨机同步走 git remote 专用 ref `refs/dolt/data`,committed
  审计镜像 `research/backlog/tickets.jsonl`。三库边界:bd 管开放状态,ledger 管判决数字,
  backlog md 只存叙事(CLAUDE.md「Backlog 票据系统」五条纪律 + `CONTEXT.md` ticket/claim/ready)。
- **scout 落点票据化**:`quant.scout.backlog.file_ticket`(按标题幂等,`bd` 缺席自动回落
  legacy markdown 通道不丢线索)。
- **文档站「票据看板快照(自动)」页**:构建 hook 从 tickets.jsonl 渲染 in-progress/ready/
  blocked/最近关闭四组表——镜像随 session 收工纪律刷新,文档站随每次构建自动更新,
  **backlog 状态从此零手工维护**。本地实时看板:`npx beads-ui start`(社区 UI 选型判决 qs-8ux)。

**变更**

- `research/backlog/PRIORITIES.md` 退役为 2026-07-13 迁移基线快照(含票号对照);9 个模块 md
  顶部加横幅、存量已迁条目标记 `[→bd]`,此后禁增 `- [ ]` 任务票。

## 2026-07-12 · **Release 0.2** —— 数据平台化里程碑 + 真数据体检轮 + 期货新策略轮

`pyproject` 版本 0.1.0 → **0.2.0**(tag `v0.2.0`)。0.2 的主线是**数据平台化**:raw→bars→panel
更名与 fornax 唯一源(#208)、跨资产 panel loaders(#209)、声明式数据契约治理层(#210)、
dbt-duckdb warehouse 切片(#213,ADR-0003)。本 release PR 收尾三件事:

**修复(真数据体检轮抓到的,全部 TDD 钉住)**

- **tz 归一 bug 家族(3 处收敛为 `quant.core.clock.to_utc`)**:`load_macro`/`macro_panel` 对 committed store 传字符串日期直接 TypeError(合成测试全绿、真数据一调就挂);`raw_bars` 字符串窗口 AttributeError;`CNStockSource.fetch_bars` naive datetime TypeError。所有 source 的窗口过滤共享一个归一 seam。
- **`ohlcv_panels("fx.spot"/"crypto.spot")` 不传 codes 改为 fail-loud ValueError**——此前 `codes or []` 静默返回空面板(fornax 实测 (0,0) 无任何告警),静默空比炸更危险。
- **`cn_futures_panel` 报价改制断点清洗**(`_truncate_at_discontinuity`):FB 纤维板 2019-12-03 大商所改交易单位,连续序列 96.5→1412.58(+1364%)——data_quality 闸真抓到的;带单位断点的"连续"序列只保留当前计价制度段。carry 注释同步修正(公式正值=contango,非 backwardation)。
- **契约 validator 补钉**:freshness 对全不可解析日期改 WARN(此前 NaT lag 静默 OK);多文件采样跳过 coverage_start / 非日期 start 容错 / DatetimeIndex 识别三处实跑修复补回归测试。
- **#208 遗留文档误导**:`ingest.py` docstring 的 builder key `lake`→`raw`;`polymarket_archive.py` 的 `QUANT_LAKE_ROOT`→`QUANT_RAW_ROOT`。

**变更**

- changelog 自修复:恢复被 rebase 吞掉的 F3 spanning 条目标题;补上 #210(数据契约)与 #213(warehouse)两条漏登条目。
- 真数据体检轮结果:契约现实对账 **17 OK / 1 WARN / 0 FAIL**(18/23 抽样);crossasset 6 loader、macro 12 序列、bars/panel 各入口、warehouse dbt(真 jqdata 3 股 + 15 个真实除息日,`tr_index` 与 pandas 复算差 2.2e-16)全部真数据过。
- 期货新策略轮(cn_fut_carry / cn_fut_xsmom / cn_fut_carrymom,均严格闸 REJECT,carry 为边缘 lead)判决入 [研究总账](research-log.md),二轮立项见 `research/backlog/strategy-research.md`。

## 2026-07-12 · 嵌入式数据平台切片:dbt-duckdb warehouse(ADR-0003)

**新增**

- **`warehouse/` 独立 uv 项目**(自带 `pyproject.toml`+`uv.lock`+`.python-version`,dbt-duckdb **不入主 env**——dbt-core 会连带 bump mypy/protobuf 等共享工具链,放主 extra 曾静默升级根锁文件、打挂无关的 strict mypy):`raw parquet → stg_cn_price(清洗:去停牌 + pre_close 真收益)→ bars_cn(total-return 指数)` 声明式 SQL 物化进 DuckDB,**生产=测试同一引擎**(测试的"DB 依赖"就是临时 `.duckdb` 文件,零外部服务)。CI 隔离 job(`working-directory: warehouse` + 固定 3.11)端到端跑 dbt build + schema 测试。决策记录 [ADR-0003](adr/0003-embedded-data-platform-duckdb-dbt-sealed-snapshots.md)(DuckDB 仓库/一次性编排不常驻/封印快照);后续阶段 = 封印快照 `seal/current/rollback` + `quant pipeline run` 单入口。

## 2026-07-12 · 声明式数据契约 + catalog + 现实对账体检(数据治理层)

**新增**

- **`quant.data.contract`** + `config/data_contracts/*.yaml`(23 份契约:jqdata 12/crossasset 6/eodhd 4/akshare 1 + `_TEMPLATE`):每个数据集一处声明 schema/grain/覆盖/新鲜度 SLA/复权/PIT/典型翻车方式,agent 一读即知数据前提;`load_catalog` 去模板+查重,`validate_contract` 用现实抽样对账声明(复用 `quality.py` 的 Check/Severity 词汇)。详见[数据治理深度页](deep/data-governance.md)。
- **`quant data-contracts`** CLI(目录 / `--json` / `--id` 详情,全离线)+ `scripts/data_contract_scan.py`(fornax 现实对账 → `research/data_status.md`;首扫 18/23 抽样,17 OK / 1 WARN / 0 FAIL,并当场抓修 5 处契约与采样错误)。

## 2026-07-12 · 数据段更名 raw → bars → panel（"lake"/L0-L2 退场）+ fornax 唯一源 + vendor 分派

这是下面跨资产 loaders / 数据治理层的地基改动(它们已按新命名建)。

**变更**

- **数据管线术语与 API 全面更名**([ADR-0002](adr/0002-data-stages-raw-bars-panel-not-lake-layers.md)、[数据管线深度页](deep/data-pipeline.md)、根 `CONTEXT.md`):三段改用**名词**——**raw**(vendor 原样归档,唯一物化实体 `<root>/raw/<vendor>/…`)→ **bars**(单标的规范复权序列,读时现算)→ **panel**(对齐横截面 + PIT + 清洗,读时现算)。**"lake" 与 L0/L1/L2 "layer" 全仓退场**("lake" 名不副实=EODHD 单源归档、"layer" 与策略 stack 争词)。符号:`quant.data.lake→quant.data.raw`、`lake_*→raw_*`、`LakeSource→RawSource`、`QUANT_LAKE_ROOT→QUANT_RAW_ROOT`、polymarket 同步;物理目录 `data_lake` 暂留(fornax ops 步骤)。旧→新对照表见数据管线深度页。
- **默认源 fornax-raw-only + fail-loud**:registry 默认 `RawSource` 只读 fornax raw store,off-host 抛 `RawUnavailableError`(不静默降级 vendor);EODHD/CCXT 降为**显式 opt-in**(CI `ensure_remote_baseline`、archiver、`--exchange` 逃生口、执行券商)。**源映射 file-driven**:`config/markets/<m>.yaml` 的 `data.source` + `_SOURCE_BUILDERS` = 声明式 vendor 分派(加 vendor = 一个 builder + 一行 yaml)。

**修复**

- `test_timing_luck` 的 `== 0.0` 脆断言改 `pytest.approx`(平台浮点 epsilon,此前 macOS 本地假失败)。

## 2026-07-12 · fornax 跨资产 panel loaders + 数据审计——把 raw-only 的资产接进框架

（术语按 [ADR-0002](adr/0002-data-stages-raw-bars-panel-not-lake-layers.md):raw → bars → panel,不再用 lake / L0-L2。）

**新增**

- **`quant.data.crossasset`**(新模块,fornax-gated,数据层可读 raw):把 fornax `~/dataset` 里此前**只有 raw
  归档、没接框架**的资产类接成 canonical (dates x names) panel——`cn_futures_panel`(55 品种,close/volume/OI/
  **期限 carry** = 主力8888 vs 指数9999 基差)· `cn_options_iv_panel`(ATM IV,向量化 Newton 从收盘价反推 BS,
  弃逐合约 brentq)· `commodities_panel` · `global_equity_panel(country)`(**美股 51,687 ticker x 16,778 天,
  1962 起**)· `fx_panel`(938 pairs)· `crypto_panel`(top-N 按成交额,去数据故障)。`_npz_panel` 方向自适应 +
  正价过滤。只读 `$FORNAX_DATASET`,不写。6 loader 全在 fornax 真数据自检通过;4 个可本地测(`_npz_panel` 逻辑
  + 契约)。跑法 `scripts/fornax 'uv run python -m quant.data.crossasset'`。
- **数据审计(2026-07-12)**:确认 fornax 上 **EODHD + jqdata 都在**——EODHD raw 归档(`data_lake/raw/eodhd`,
  EOD 65k symbols 含退市 + intraday + div,tmux `eodhd_archive` 预算感知 loop 自动补,82,411 symbols/0 失败)、
  jqdata `~/dataset/cn_stock`(3.5G)。美股+A股 raw→bars→panel 完整;期货/期权/商品/全球本 PR 补上 panel loader。
  **北向资金**:装 akshare 拉到市场级北向净流史(2706 天,2014-11→2026-07,落 raw 后端 `data_lake/raw/northbound`);
  个股持股 panel 待修 akshare 版本函数 + 长 scrape。**缺口**(见 backlog data):美股基本面(EODHD 需升档)、
  分析师预期、期权 IV 曲面深度、EODHD news/sentiment(t3 排预算后未跑)、DeFi 链上。

## 2026-07-12 · F3 时序 spanning 回归(Fama-French 镜头)——横截面归因的诚实补充

**新增**

- **`quant.risk.spanning_regression(book_returns, factor_returns)`**(新模块 `risk/spanning.py`):
  时序因子 spanning 回归——把一个 book 的已实现收益回归在因子*收益*序列上,报**年化 α + t 值 +
  各因子 β + R²**,`is_spanned`(|t(α)|<2 ⇒ 被因子解释、无显著残差)。`cost_per_period=` 可把交易
  成本从 α 里扣掉。6 测试(纯因子组合 α≈0/R²=1、常数漂移→显著 α、纯噪声不被 span、成本净出、对齐去
  NaN、span 判定)。
- **为什么需要它(动因,真跑发现)**:横截面 `attribute_pnl`(Barra)对**集中在某特征极端的策略**会
  系统性自欺——真实 zz1000 微盘 sleeve(fornax jqdata)横截面报 "specific ≈+350%",且加 decile size /
  申万行业 / 财务 / 微结构等**任何横截面因子都吸不掉**(始终单调于 size,decile sweep corr≈−0.97):
  OLS 横截面因子收益用全体名字等权拟合,**结构上吸不掉极端 size 尾部**,小盘共同溢价漏进了最小名字
  的残差。换时序镜头:sleeve 时序 **R²≈95%**,是 **MKT(β0.89)+SMB(β0.52)+ 深微盘尾部
  (bottom10−bottom30,β0.58)** 的杠杆组合;**扣 30bps 成本后 α +3.2%/t 1.93 ⇒ SPANNED**(残差不
  显著)。**判决:微盘 sleeve 是 size 因子及其尾部凸性的杠杆赌注,零选股 skill**——残差 α 每加一层更
  极端 size 切片就缩(size all the way down/自相似)。**方法学**:大 specific 首先是"镜头选错/因子集
  不全"的信号,不是 skill 证据;判"是否被因子解释"必须用时序 spanning。收据 `research/spanning_zz1000.py`
  (须 fornax),完整判决见 `docs/research-log.md`。

## 2026-07-12 · F1 增 Barra「非线性 size」因子(CNE6 Mid-Cap)——size 曲率上尺

**新增**

- **`style_exposures(nonlinear_size=True)`**(`risk/exposures.py`,默认关、逐字节向后兼容;需 `size=True`):
  Barra USE4 "Non-linear Size" / CNE6 "Mid Capitalization" 标准因子——把 size 的**曲率**(线性 ln 市值
  抓不住的非单调小盘/中盘效应)显式上尺。构造:value 标准化 `ln(市值)` + winsorize ±3σ → 立方 →
  **最后对模型的实际 `size` 因子正交**(残差,零残留线性 size 倾斜)→ value 标准化。**关键:立方必须走
  value z-score 不能走 rank**(`rank(s³)==rank(s)`,rank 立方会塌回 size)——为此加了 `_cs_value_z`。严格
  逐日横截面 ⇒ 因果。7 个测试(正交于 size/公式钉死/曲率非水平/因果截断/向后兼容)。`market_exposures`
  里 size 一开它就随之上尺(Barra 标配),`factor-report` 自动多一因子。
- **动因 = 真实 zz1000 归因体检**:在 fornax jqdata(幸存者无偏 PIT)上给微盘 sleeve 跑 F3 归因,发现
  +358% "specific" 是**残差 size**(size-decile sweep:specific 与 size 因子跨分位 corr≈−0.99 完美镜像)——
  结论「微盘 sleeve = 纯 size 赌注,非 skill/非壳价值」。非线性 size 是把这个洞收紧的第一件标准工具;
  完整判决与证据图见 `docs/research-log.md`。设计动机与 Barra CNE5 对标见 research-log。

**变更**

- **`quant factor-report` / 风险实验室现在用增强版 F1 模型**(此前 `cli.py` 仍裸调
  `style_exposures(close, volume=volume)` 5 风格,#202 建的 size/行业能力躺在库里没接进产品):
  CLI 改走 `market_exposures("us.stock", ...)` + 新的 `size` + 11 行业哑变量 + 市场截距。**尺子从
  5 风格 → 动量/反转/波动/beta/流动性 + size + 市场截距 + 各行业**;报告顶部打印因子数与 size/行业
  开关,下游 PnL 归因、因子中性化、predicted-vs-realized 校准全部对更全的模型跑(尺子越全,book 的
  "零因子暴露"声明越可信)。纯加法、逐字节向后兼容。
- **新 `quant.data.reference.us_static_reference(tickers)`**:从 committed 静态表
  `market_data/reference/us_static_shares_gics.csv` 取真实 `(shares, sector_map)` 喂 F1;退市/缺数据的
  名字丢弃不猜(size 记 NaN、行业哑变量记 0)。
- **`market_exposures` 增 `shares_outstanding=` / `sector_map=` 两个可选参数**(数据在则开 size/行业,
  market 的 `style_factors` 白名单只过滤价量 spread、不误杀 size/market/sector_*);无参数时逐字节向后
  兼容。新增 9 个测试(reference 4 + market size/sector/白名单/向后兼容 5)。设计:见
  `research/backlog/risk.md` F1 条。

**新增**

- **`style_exposures` 增 `size` + `sector` 两轴**(`risk/exposures.py`,默认关、逐字节向后兼容):
  `size=True, shares_outstanding=`(静态非 PIT 股数)= z-scored `ln(流通市值)`——微盘主力 book 此前
  未度量的主暴露;`sector=True, sector_map=`(GICS/申万)= 接 `sector_dummies` 的一热行业列(与
  market 截距同为 level 列,不 z-score)。缺股数的名字 size 记 NaN 不猜;`sector_dummies` 参数
  放宽 `Mapping`。市场截距子项已在 main(R² 已过 15% 门槛),本轮补齐 size+行业。25 个测试
  (含因果截断反例)。收据 `research/f1_size_industry_e2e.py`(`--real` 真实变体 + 默认合成变体)。
  - **真实全 US PIT universe 实测**(`--real`,2010-01-01→2024-12-31):真实 S&P 500 point-in-time
    universe **801 名**(幸存者无偏 + PIT 遮罩,12 名缺 bars),bars 走 **EODHD 全复权**,590 名有
    真实每股股数 + **11 个 GICS-aligned 行业**,3499 个交易日。逐日横截面 R² 中位数
    **base 11.02% → +size+行业 24.19%(+13.17pp)**,整条 R² 分布右移(不止中位数)。退市名缺
    shares/sector 时 base/full 每日钉在同一 valid-name 子集回归(`_daily_r2_pair`),抬升纯由加列贡献。
  - **合成 size/行业驱动 universe**(默认变体,种子固定零网络):R² 中位数 **20% → 53%(+33pp)**,
    机制成立(收益结构已知,故抬升更大)。
- **US 静态 shares/GICS 参考表**(`market_data/reference/us_static_shares_gics.csv`,committed 慢变层):
  `scripts/seed_us_static_reference.py` 从 Yahoo `quoteSummary`(`sharesOutstanding` + `sector`)拉
  SP500 PIT universe(1203 名)真实静态股数 + 行业,**713 名解析**(退市/被 Yahoo 清除的老票留 NaN
  不猜)。走 **requests + crumb 流**(yfinance 的 curl_cffi 传输不走沙箱 `HTTPS_PROXY`、TLS 被重置,
  自实现 crumb 流走代理);EODHD `/api/fundamentals` 本档 403,故 shares/GICS 与 bars 的 EODHD 源
  分离。幂等可续跑、每 25 名 checkpoint。设计:`docs/superpowers/specs/2026-07-11-f1-size-industry-design.md`。

---

## 2026-07-11 · GitHub scout 云端:MCP 桥接是唯一出路(实测定论)

**修复 / 新增(附一条被实测证伪的假设)**

- **根因**:云会话里 GitHub 源恒空**不是 API key 问题**。Claude Code on the web 里 GitHub
  访问走一个**独立的 GitHub 集成代理**,它**拦截容器发往 `api.github.com` 的所有请求**、按
  会话「已授权仓库」重新鉴权,**完全无视你带的 bearer token**。实测(2026-07-11,带一个真实
  `ghp_…` PAT):全局 `/search/repositories` → **403**;`repos/{本仓}` 裸 curl → 403;
  `repos/torvalds/linux` → `"GitHub access to this repository is not enabled for this session.
  Use add_repo"`。**换真实 PAT 或调 access level 都不解**——这一层独立于网络 allowlist/access
  level(官方文档亦称 "GitHub operations use a separate proxy independent of this setting")。
  ~~曾假设真实 `GH_TOKEN` PAT 能绕过~~——**证伪**,记此为戒。
- **云端唯一出路 = MCP `search_repositories`**:MCP 连接器流量走 **Anthropic 服务器、不经容器
  代理**,所以能全站搜索(本会话实测 69 命中)。**但仅交互式会话可用**——GitHub MCP 未接入
  无头/cron 会话(cron 会话只连 Google/CCR 连接器)。故 `github_repos_from_payload` +
  `quant insights --github-json <file>`:交互会话用 MCP 全站搜 → 落盘 → 桥接进同一
  `daily_digest`。吃 REST/MCP 返回(均 `{"items":[...]}`)或裸 list,`pushed_at` 缺省回退
  `updated_at`;arXiv 仍 live。
- **含义(自动化)**:**云端 cron 无法做全站 GitHub 发现**(代理挡死 + MCP 不在 cron)。要么
  GitHub 线走**本地**(无此代理,直连 `api.github.com`,真实 token/匿名限流均可),要么在
  **交互云会话**里用 MCP 桥接。日更 `daily-scout-insights` routine 的 GitHub 那路在云 cron 里
  就是拿不到——arXiv 不受影响照常归档。
- `quant.scout.sources._github_token` 仍**优先 `GH_TOKEN` 再 `GITHUB_TOKEN`、忽略 `proxy-`
  占位符**(不发注定 403 的占位 bearer;本地用真实 token 抬限流)——这是对的清理,只是**不能
  解云端封锁**。安全注意:目前**无专用 secrets store**,env 变量对能编辑环境者可见,PAT 用最小
  权限(只读/public);且**别把 PAT 贴进对话/提交进 git**——泄露即应吊销轮换。

---

## 2026-07-11 · `quant video-insights` — 视频源的 cron 友好自动入口

**新增**

- **`quant.scout.video_pipeline.run_video_insights` + CLI `quant video-insights`**:补齐
  scout 第三条源(视频)缺失的自动单入口。`quant insights` 早已把 arXiv/GitHub 的
  「live scout → 六档分类 → 按日归档 `research/insights/`」合成一个幂等命令,视频那条的
  **自动步骤①②**(刷新频道目录 + 元数据粗筛分档)此前散在 `scout-video --sync` 与手动
  digest 里、从没进每日 routine。新入口一次调用:刷新 catalog 里所有已知频道 → upsert 新
  视频 → 元数据过 `video_digest` 落同一按日洞见存储(`origin=auto:video`,web「Scout 洞见」
  页同页展示)。**幂等**(按标题去重)、**优雅降级**(单频道被 YouTube 限流记进 `blocked`
  并跳过,不拖垮整批)、**频道清单默认从 catalog 自身按 `channel_id` 派生**(扩频道 =
  `--sync` 收录一次即自动带上,无需另开配置)。读转录全文的蒸馏③与落地路由④仍是 agent 的
  活,不自动化。配套一个每日定时 Routine 只调这一个命令保持视频源与 arXiv/GitHub 同步。
  流程见 `research/video_scout/README.md`。

---

## 2026-07-11 · Rebalance timing luck 定量 + tranche 化(月频再平衡日运气)

**新增**

- **`quant.portfolio.timing_luck`**(纯函数,严格因果,零新数据/不占 n_trials):
  `timing_luck_bandwidth(daily_target, returns, offsets=)` 量化"同一月频信号在月内不同
  交易日再平衡"的年化 Sharpe 带宽(`bandwidth = max-min`)——Corey Hoffstein 的 rebalance
  timing luck;`tranche_weights(daily_target, offsets=)` 把 K 个错开 tranche 的持仓面板取
  均值成一本 timing-luck-reduced book(`offsets=[o]` 退化为单点、向后兼容)。支撑原语
  `rebalance_on_offset`(按月内第 offset 个交易日采样 + ffill 持有,inception warmup 从首次
  再平衡回填)。合成 12-1 动量 sleeve 实测 bandwidth **0.31 Sharpe**(单信号,仅再平衡日不同,
  Sharpe 在 0.14–0.45 间跳)→ >0.2 即建议 tranche 化。收据:`research/timing_luck_e2e.py`。
  设计:`docs/superpowers/specs/2026-07-11-rebalance-timing-luck-design.md`。

---

## 2026-07-11 · 每单最低费用 min_fee 进成本模型(微盘换仓成本诚实化)

**新增**

- **`CostScenario.min_fee` + `effective_fee_bps`/`effective_total_bps(notional)`**(`core/cost_model.py`):
  每单最低佣金(broker floor,quote currency)按**单笔 notional** 折算成 bps 取 max——A股 5 元/单在
  千元级微盘单票 = ~50bps/边(central 档 21bps → 66bps),大额单退回比例费。`min_fee` 走
  `config/markets/*.yaml` 的 `fees.min_fee`(A股 5 / US IB 1;crypto/FX 无 floor),经 `market_min_fee`
  读取、`cost_profile` 自动 stamp 到三档。`resolve_fee_bps(..., notional=)` 与 `lot_allocate(min_fee=)`
  (回填 `LotAllocation.fee_floor_bps`)让微盘 sleeve 的小单成本显式可见。**默认 `min_fee=0`/`notional=None`
  时逐字节向后兼容**(既有成本计算不变)。系统性低估微盘换仓成本这一项就此关闭。收据:
  `research/min_fee_cost_e2e.py`。设计:`docs/superpowers/specs/2026-07-11-min-fee-cost-model-design.md`。

---

## 2026-07-11 · 迁移收官:git-committed bars 退役,EODHD 缓存成为唯一 bars 基线

**变更(用户裁定:默认 remote、market_data bars 删除)**

- **`market_data/us/` 整体删除**(~90 名日线 CSV 出 git):bars 基线唯一住所改为 gitignored
  `.baseline_cache/`(`QUANT_DATA_CACHE`),由 `quant.data.provision.ensure_remote_baseline`
  按 `config/baseline_universe.yaml` 从 EODHD 增量供给(`adjusted_close` total-return——比旧
  基线**多复权了分红**,且 spinoff 正确,MO/RTX 类污染就此绝根)。`market_data/` 仍保留非 bars
  慢变层:`macro/`、`reference/`、`sentiment/`(见改写后的 `market_data/README.md`)。
- **`QUANT_DATA_MODE` 开关删除**(migration seam 完成使命):`resolve_baseline_root()` 恒返回
  缓存根;**`CsvBarStore()` 默认 root 改为该缓存**——CLI/web/dashboard/研究脚本全部自动迁移,
  research 取数的增量写入也落缓存而非 git(顺带修掉 for-agents 记录的 worktree 数据泄漏)。
  读缓存不需要 key;供给才需要(`ensure_remote_baseline` 缺 key 报错点名 `EODHD_API_KEY`)。
- **测试语义**:`baseline_data` 标记测试由 key 门控(有 key 自动供给后运行,无 key 明确 skip);
  web 数据目录测试改为种子化 tmp store(封闭,不再暗依赖仓库里有数据)。
- **退役脚本**:`seed_market_data.py`(committed 刷新)、`fix_spinoff_baseline.py`(污染修补——
  远端源头正确,无需再修)、`reconcile_eodhd_yahoo.py` / `reconcile_remote_baseline.py`(跨源/
  迁移对账,历史数字冻结在本页与 deep 页)。RTX 污染问题随 committed bars 删除一并消失。

---

## 2026-07-11 · 远端基线激活:EODHD key 首跑供给 + 对账闸(remote 可作唯一源)

**新增**

- **`scripts/reconcile_remote_baseline.py`(激活清单步骤②的对账闸)**:remote 缓存 vs committed
  基线逐名 close-to-close 收益对账。首跑 83/90 raw FAIL 全部呈季度间隔——系**复权约定差**:
  committed 当年 `auto_adjust=False`(只复权拆股),remote 是 EODHD `adjusted_close`
  (拆股+分红 total-return,即 CLAUDE.md 声明的研究契约)。`--explain-div` 用 EODHD 除息日历
  自动重判:分歧日全落除息日 = `PASS_DIV_CONVENTION`(69/90),残余分歧全篮子仅零星坏 tick
  (感恩节半日/桑迪复市,≤1.3%)。
- **remote 模式端到端首跑通过**:`QUANT_DATA_MODE=remote uv run pytest -m baseline_data` 用真
  key 填充 `.baseline_cache/`(90 名,32MB)后全绿——provision seam 即插即用兑现。

**变更**

- **CLAUDE.md 权责边界收紧**:CLAUDE.md 只记已落地能力,不承载 TODO/deferred——intraday
  Phase 3 字样删除(选题本就在 `research/backlog/strategy-research.md`),过时的
  "Deferred: market-structure layer"句更正(A 股部分 6-29 已落地,US 盘前盘后残余迁
  `research/backlog/experiment.md` 新票)。`AGENTS.md` 纳入 docsgov refs 闸扫描范围
  (指针式两文件的漂移风险交给机器闸;跨工具现状:Claude Code 原生只读 CLAUDE.md)。

**修复(发现,未修)**

- **committed 基线 RTX 有 MO 同类分拆污染**:2020-04-03(UTC/Raytheon 合并 + Carrier/Otis 分拆日)
  Yahoo 记 −7.76%,EODHD(分拆正确复权)记 −1.58%——**约 6.2% 幻影亏损在 committed 侧**。
  是否修复(套用 `scripts/fix_spinoff_baseline.py` 方法)取决于 committed 基线去留的用户决策。

---

## 2026-07-11 · docsgov:文档治理机器闸(把"自觉"变机制)

**新增**

- **`quant.docsgov` 模块**(高内聚零耦合,自测强制:不 import 其他 `quant.*`、顶层 stdlib-only):
  ① `refs` 硬闸——docs 行内反引号引用(文件路径/模块路径含符号 ast 验证/CLI 子命令)必须存在,
  首跑即抓 6 个人工审计漏网的真问题;② `ideas` 硬闸——新 ledger family 必须有
  `docs/ideas/` 讲解页三件套登记(存量 67 family 显式 grandfather,债务可见);③ `freshness`
  ——现状页 `last_reviewed` 时限注册表(超窗 WARN/超 2 倍窗 FAIL,与 #190 的 git last-updated
  互补);④ `narrative`——原 `check_docs_sync` 软提醒吸收入模块(脚本留 shim,advisory 语义
  刻意保留)。CI quality job 新增 `uv run python -m quant.docsgov all` 硬闸步。
- **AI 层单独成命令**:`.claude/commands/docs-audit.md` 固化三路语义审计(数字对账/现状页/
  根文档),freshness-warn 即触发信号——确定性脚本管日常,LLM 只做语义深清,不进合并闸。
- **`AGENTS.md`**(跨工具 agent 标准):五条铁律 + 指向 CLAUDE.md,非 Claude agent 也能拿到
  同一套纪律。`docs/for-agents.md` 的"硬性交付"改为指向机器闸("CI 会红"替代"你应该")。
  设计:`docs/superpowers/specs/2026-07-11-docsgov-design.md`。

---

## 2026-07-11 · 前置风控网关三查:fat-finger 价格带 / 下单速率 throttle / 出门持仓限额

**新增**

- **`RiskManager` 三个默认关闭的硬杀开关**(`execution/risk.py`,TDD 17 例):①LIMIT 价
  偏离 mark 超带宽即拒(fat-finger,MARKET 单参考价即 mark 不适用);②滚动窗口内通过单数
  超限即拒(失控下单循环的断路器;只计通过单,时钟可注入 `check(now=)` 保回放确定);
  ③fill 后单票持仓超限即拒、**减仓单永远豁免**、SELL 翻空超限同拒——堵掉原"卖单零检查"
  旁路。非正 mark 现在直接拒单(原来 mark=0 会让所有名义金额检查静默失效)。paper/live
  同路径(`LiveEngine` 零改动自动获益);daily flow 经 `flow_risk_manager()` 开启保守默认。
  设计:`docs/superpowers/specs/2026-07-11-pretrade-risk-gateway-design.md`;follow-up
  (时钟透传/跨进程速率)见 `research/backlog/risk.md`。

---

## 2026-07-11 · ledger 交易质量列(A7)+ NautilusEngine 真实成交同款 trade_stats + Edge 式期望值定仓

**新增**

- **ledger 新增 `trade_*` 列**(`experiment/harness.py`):每次 `run_experiment` 早就算好的
  `trade_stats`(win_rate / profit_factor / expectancy / n_trades / avg_bars / best / worst)
  现在写进 ledger row,跨运行记忆(scoreboard / `family_history`)可以按交易质量维度回看历史
  实验了。schema-tolerant(`union_by_name`),历史行不受影响。详见
  [freqtrade 全架构对照 §17 A7](architecture/freqtrade-full-comparison.md)。
- **`NautilusEngine` 挂上同款交易质量指标**(`backtest/nautilus_engine.py`):`run()` 现在从
  真实成交(fills)配对出逐笔清单(`_trades_from_fills`),挂在 `BacktestResult.trades` 上——
  和向量化引擎共用同一个 `trade_stats()`,但读到的是真实成交价/真实手续费,而不是权重段的会
  计近似。e2e 执行真实性闸门第一次也能出 freqtrade 式的胜率/盈亏比读数。
- **`portfolio.construction.expectancy_weight`**(freqtrade `edge` 式仓位缩放):按每只标的
  自己因果计算的滚动 win_rate/risk_reward 边际缩放原始信号权重的**幅度**(不碰方向);收盘交
  易数不够的标的缩到 `floor`。作为 `run_experiment(construct=...)` 的可选适配器。详见
  [freqtrade 全架构对照 §12](architecture/freqtrade-full-comparison.md)。

这三条关掉了 freqtrade 全架构对照页"档 A"清单的最后一项(A7)和 B5 剩余的 Edge 适配器——档 A
至此全部落地,剩下的都是走向实盘才需要的档 B 细节。

---

## 2026-07-11 · 文档站:每页最后更新时间 + GitHub 编辑/历史入口 + 最近文档更新页(grid cards)

**新增**

- **每页"最后更新于"**(`mkdocs-git-revision-date-localized-plugin`,`type: timeago`):读
  该页对应 `docs/` 源文件的 `git log`,浅克隆/无 git 历史时 `fallback_to_build_date` 退化
  成构建时间而不报错。
- **跳转 GitHub 编辑/查看源码**(`repo_url` + `edit_uri` + `content.action.edit`/
  `content.action.view`):每页顶部出现"编辑此页"/"查看源码"入口,直链到 GitHub 对应文件
  (`edit/main/docs/...`)——比自建 diff 界面更省事,复用 GitHub 原生历史/blame。
- **"最近文档更新"页**(`mkdocs_hooks/recent_doc_updates.py`):构建时读一次 `git log
  --name-only -- docs`,按提交从新到旧遍历、每个文件只取第一次出现(=最近一次改动),取最
  近改过的 15 个**页面**,渲染成 Material 原生的 grid cards——每张卡片直接链到那个页面本身
  (不是链到 GitHub PR/commit)。标题取自页面的 `# ` 一级标题。零第三方依赖——只用了
  `attr_list` + 新增的 `md_in_html` 两个 markdown 扩展,跟 `research_reports.py`/
  `live_research.py` 同款 `File.generated` 虚拟页模式,单一真相源、不用手动维护列表。
- **`mkdocs_hooks/ensure_full_git_history.py`**(排在 `hooks:` 第一位):修复"每页最后更新
  时间全都一样"——根因是 Cloudflare Workers Build 的实际部署走的是浅克隆(CI 那边虽然设了
  `fetch-depth: 0`,但那只管 CI 自己的 `docs build (strict)` job,管不到 CF 后台独立的 git
  checkout,而 CF 的 Build 设置又不在这个仓库里、代码改不到),浅克隆下每个页面都拿不到真实
  历史,`git-revision-date-localized` 的 `fallback_to_build_date` 对所有页面退化成同一个构建
  时间。这个 hook 是纯**模块级代码**(不是某个 `on_xxx` 事件),在 mkdocs 加载 `hooks:` 列表
  时就立即执行、判断是浅克隆就 `git fetch --unshallow`——保证抢在其它插件/hook 读 git 历史
  之前把仓库补全,不用碰 CF 后台设置就能修好。
- CI 的 `docs build (strict)` job 加 `fetch-depth: 0`——即便有上面这个 hook 兜底,CI 自己的
  构建也不该依赖它去补全历史。

**未做**:`mkdocs-rss-plugin`(全站 RSS/JSON feed——评估后觉得没必要,"最近文档更新"页已经
覆盖核心诉求)、`mkdocs-git-committers-plugin-2`(贡献者列表,需要更贵的 CI 权限/API 调用)、
`mike`(多版本切换,本站是单一持续发布模型、没有版本化 release 概念)——按截图里的对比,这三个
对当前单版本文档站收益不成比例,先不做;真要再单独评估。

## 2026-07-11 · 远端基线供给 seam(等 key 激活)+ 全库 deprecated 清扫

**新增(前置,行为默认不变)**

- **`quant.data.provision`**:`QUANT_DATA_MODE=committed|remote` 单开关——`committed`(默认)
  读 git 基线、逐字节不变;`remote` 读 gitignored `.baseline_cache/`,由
  `ensure_remote_baseline`(`EODHDEODSource(adjusted=True)`,cache-first 增量)按
  `config/baseline_universe.yaml`(90 名篮子定义**首次与数据文件解耦**)供给。
  `load_us_stock_panels` 默认根经此解析 → CLI/web/dashboard/标记测试一个 env 全栈迁移。
  pytest marker `baseline_data` + conftest(remote 无 key → skip 不误红);CI `baseline-remote`
  job(secret 存在才实跑)。激活清单:`docs/superpowers/specs/2026-07-11-remote-baseline-provisioning-design.md`。

**移除(全库 deprecated 扫描,防未来 agent 误导)**

- **孤立旧 `doc/`(单数)文档树整树删除**(~25 文件):初版脚手架遗留,不在 mkdocs 发布范围、
  零引用,却通篇把 vectorbt/backtrader/VBTEngine/BTEngine 写成现役技术栈,甚至教人
  "别升 numpy 2"(与现状直接冲突)——与 `docs/`(复数)一字母之差,是 agent 最易误入的陷阱。
- **8 个 broken 脚本删除**:`scripts/{topk_momentum,strategies,dual_momentum,dual_momentum_v2,
  momentum_tilt,universality,topk_crypto_wf,grid}_bt.py`——全部 import 引擎收敛中已删除的
  `PortfolioEngine`/`GridEngine`,一运行即 ImportError;职责已由 VectorEngine/`run_experiment`
  与 NautilusEngine 取代。
- **死代码 `quant.data.sources.alpaca_src.AlpacaDataSource` 删除**:全库零引用、未注册进
  source 分发(注意 `broker/alpaca.py` 的 AlpacaBroker 是在用的,未动)。
- **README.md 现代化**:VectorBT/Backtrader 层、`--engine vbt` 参数(命令早已无此选项)、
  "20 tests ~4s"、"未来升级 Nautilus"(已是现役)等陈述全部改为现状。
- **历史 spec 标注**:`2026-06-28-intraday-backtest-slippage-design.md` 头部加"已被引擎收敛
  取代"注记(IntradaySessionEngine→VectorEngine(session_aware) / BTEngine→已删)。

## 2026-07-11 · 视频情报管线生产化:抗限流海量转录 + catalog 表化 + 抖音源 + incubation 第三闸

**新增**

- **转录双通道抗限流**:`video_transcript` 链式回退(youtube-transcript-api → yt-dlp json3
  直拉;云 IP 被限流时后者实测仍通),`QUANT_YT_COOKIES`/`QUANT_YT_PROXY` 环境直通。
- **VideoCatalog 表化归档 + 断点续采**(`quant.scout.video_store`):`catalog.csv` 主表
  (video_id 点查/按频道过滤/进度盘)+ `transcripts/` 全文归档;`harvest_transcripts`
  逐条 checkpoint,被限流停批下轮自动续。CLI `scout-video --sync/--harvest/--status`。
  实跑:**15 频道 4139 条元数据 + 221 条转录(640 万字符)已 committed**,顶尖机构频道
  分级 TODO 见 `research/video_scout/channel-todolist.md`。
- **抖音源**(`quant.scout.douyin`):Evil0ctal-style API client(`QUANT_DOUYIN_API` 可插拔,
  签名/cookie 由 API 层负责)+ `fetch_audio`/`transcribe` 双 seam(默认 FunASR lazy);
  公共实例实测真实视频元数据解析 OK;媒体只作 ASR 中转不归档。
- **Incubation 第三闸**(`quant.experiment.incubation`,Davey Strategy Factory 蒸馏):
  promote 决策后的 paper track 须真实跑满 `min_days` 日历日且实现 Sharpe 达标;
  `promote(incubation_returns=)`,`confirmed`(两闸)语义不变,新增
  `deployable = confirmed AND incubation.passed` —— 回测确认只是入场券。
- **五层蒸馏文档**(`research/video_scout/layers/`):数据/回测/执行/算法/架构五个视角
  对 4139 条视频 + 转录的系统化情报提炼,25 条建议已幂等落各模块 backlog;
  通宵轮总结:`research/video_scout/MORNING-REPORT-2026-07-11.md`。
- **Backlog 票据级 Scout 来源标注**:`append_backlog_entry` 每条追加正文嵌入
  `Scout 自动挖掘` 标注(小节名同步从「视频线索」泛化为「洞见线索」,对全部
  Scout 子源通用),同一份 backlog 里人工/session 加的票不带此标注——不依赖
  先读小节标题,票据本身可辨来源;既有 5 个 backlog 文件的 32 条历史条目已
  迁移。概念页:`docs/concepts/video-scout-pipeline.md`。

## 2026-07-10 · 整书事件引擎:组合级 e2e 闸「彻底解」落地

**新增**

- **`quant.backtest.book_engine.BookNautilusEngine`**:整个 (date × code) 权重面板一次过
  NautilusTrader 撮合——全部名字注册 instrument、共享一本 MARGIN 账户(默认 propshop $0.5M)、
  按整书实时 NAV 定仓、`lot_size` 整手取整、涨跌停日订单封锁、显式 `rebalance_on` 调仓日程;
  产出整书 NAV + 审计三件套(`fills` / `skipped`(lot·price_limit·unpriced) / `constraints`)。
  纯函数层(`rebalance_dates` / `target_shares` / `reconstruct_book_equity`)无 nautilus 依赖可独测。
- **`quant.experiment.book_e2e.book_e2e_check`**:整书执行闸——向量书 vs 整书事件回测的年化
  CAGR gap 一个数 + verdict。backlog「组合级事件引擎(整书一次过闸)」两处 TODO 就此闭环。
- **配置全局统一**:费率(`fees.taker_bps`)/手数(`trading.lot_size`)/结构约束(`MarketStructure`,
  与研究闸同一实现)/年化(`calendar`)全部单源市场 yaml,引擎零硬编码;US↔CN 切换 = 换 market 字符串。

**实测(`research/book_e2e_framework_compare.py`,committed baseline 离线,24 名 2016→2026)**

- 三个现有策略(等权/低波动/动量 12-1,均月频)整书 gap **−32 ~ −15 bps/yr,全部 verdict ok**;
  旧抽样闸在动量上的 gross 加权口径曾报 **−711bps**(恒定股数 vs 恒定权重单腿伪影)——整书真实数
  **−32bps**,误报消除。cn.stock what-if:lot=100/禁做空/±10% 在事件层真实生效并留审计
  (等权书在 ¥50 万下出现整仓不可部署名字——小资金粒度约束首次可测)。
- 24 名 × 10.4 年(6.3 万根日线)单次整书回测 1.7–3.1s;数据归档
  `research/book_e2e_framework_compare.json`。

**移除(同轮,防未来 agent 误用)**

- **抽样代理闸整线删除**:`quant.experiment.sampled_e2e` + `quant.strategy.replay.
  WeightReplayStrategy` + 两个测试文件 + `research/{sampled_e2e_vol120,zz1000_sampled_e2e}.py`。
  退役原因:每腿固定 $1M **不复利**单独重放,把「恒定股数 vs 恒定权重」的记账约定差与真实执行摩擦
  混在同一个 gap 里(动量书 gross 加权口径 −711bps,其中 NVDA 单腿 −1509bps 几乎全是约定差;整书
  真实 gap −32bps)——一个会把 +27.7%/yr 的策略误报成"执行亏 7 个点"的闸,比没有闸更危险。
  对比数字**冻结**在 `research/book_e2e_framework_compare.json` 的 `old_sampled` 字段与本条目,
  作为删除依据的永久存档;单标的策略的执行闸照旧走 `promote()`/`NautilusEngine`(未动)。

## 2026-07-10 · Polymarket 事件市场:第五个市场品类 + 事件评估轨

**新增**

- **`polymarket.binary.<slug>` 市场前缀 + `quant.data.polymarket/` 数据族**(api/source/fees/
  lake/panel,镜像 macro 族结构):close = YES 概率 ∈ [0,1],`quant ingest` 直接可用;L0 归档器
  `scripts/polymarket_archive.py`(fornax lake,resolved 冻结/active 前向累积)+ L2 事件面板
  `event_close_panel`(存活窗 members,死亡不 ffill——与 SP500Universe 同一 PIT 纪律)。设计
  PRD:`docs/superpowers/specs/2026-07-09-polymarket-event-market-design.md`。
- **事件评估轨 `quant.experiment.events`**(calibration/Brier/event_pnl/Kelly):终端结算策略
  的"博彩数学"评估原语——横截面单位是**事件**不是资产;概率路径类策略照走 `run_experiment`
  (`market="polymarket.binary"`,24x7 日历 → 365 年化)。
- **费率即数据**:`config/markets/polymarket_binary.yaml` 的 `category_taker_bps` 表
  (2026-03 V2,vendor feeType id → 单边 bps;geopolitics 全免=尾部保险腿在免费档),
  `quant.data.polymarket.fees.taker_fee_bps` 查表。费率年内已两改,改表不改码。
- **PMData 对账第二源**:`scripts/pmdata_archive.py`(试用限额本地月度记账 + 幂等跳过;
  `PMDATA_API_KEY` 走 .env)——tick 级 fills/L2 的备选 L0 feed,用于 Q2 精选市场深度验证。

**变更/契约(一手实测,全部钉进测试)**

- Polymarket 官方读端点无鉴权;`/prices-history` **永远 `interval=max`**(显式时间窗有跨度
  限制),细 fidelity 只回最近 ~30 天 → **细粒度历史不可回填,只能前向归档**;Gamma 每页上限
  100、offset 上限 ≈2000(422)→ `fetch_markets_by_volume` 用 volume 游标降档分页;api 层
  统一 5xx/429 指数退避。研究判决(Q1 longshot/Q2 路径/Q3 保险腿)见
  `research/backlog/strategy-research.md`「预测市场」小节与 `research/polymarket_phase0.py`。

## 2026-07-10 · F1 按市场动态配置 + 风险归因接入实验流水线(opt-in)

**新增**

- **按市场配置的 F1 暴露**:四个 `config/markets/*.yaml` 新增 `risk:` 块(`style_factors` /
  按真实交易日历的窗口:crypto 365/30、cn.stock 243/20、us·fx 252/21 / `market_intercept: true` /
  `min_names: 20`);`quant.risk.market.market_exposures(market, close)` 读块建暴露,缺块时逐位
  回退 `style_exposures` 默认。F1 从此不再隐含"US 90 名 + 252 日历"假设。
- **风险归因随流水线**:`run_experiment(risk_report=True)`(默认关闭,逐字节向后兼容)复用引擎
  已算出的 OOS 持仓,fit F1 + F3 归因,产出 `detail["risk"]`(factor_share / top_factor /
  年化 exante_vol 等)与 ledger 列 `risk_factor_share` / `risk_top_factor`——每个过闸实验可顺带
  回答"这个 edge 是不是因子仓位换皮"。截面过窄(< min_names)/缺 close 时优雅 SKIP。冒烟
  (US 基线 12-1 动量,`research/risk_pipeline_smoke_e2e.py`):factor_share **1.011**(动量书
  PnL 全是因子——教科书结果)。范围:仅 F1+F3 随流水线;F4/F5 仍在 factor-report。
- **F1–F5 全量市场采集脚本**:`research/f1f5_full_market_report.py` 在数据所在地跑
  (CN jqdata 在 fornax),一次产出风险层解剖报告的全部数字(因子相关 / R² 阶梯:5 风格 →
  +市场截距 → +size / raw vs 中性化归因 / F4 / F5 / P7),JSON 落 `research/f1f5_report/`
  (research 数据区,可直推 main)。CN 侧带真 size 暴露(jqdata `market_cap`,PIT)与换手率
  liquidity 替代;书按市场结构分(US L/S,CN long-only)。US 基线冒烟与 web 报告逐位一致;
  **闭环发现**:含市场截距的模型上 F5 瞬态探测 OOS 解释力 45.7% → **4.55%**(抓漏→修复→复检收口)。
## 2026-07-10 · Scout 第三源:视频内容管线(YouTube)+ ledger 市场分段

**新增**

- **视频内容 scout**:`quant.scout.video`(optional `[video]` extra:yt-dlp 元数据 flat 抽取
  + youtube-transcript-api 字幕全文,绝不下载媒体)——`channel_videos` / `search_videos` /
  `video_transcript`,CLI `quant scout-video`;`insights.video_digest` 把标题+简介按既有六档
  tier 分档(origin=`auto:video`),与 arXiv/GitHub 洞见同库同页。采集→分档→蒸馏→落地的
  完整管线与分工见 `research/video_scout/README.md`。种子五频道(QuantPy/QuantInsti/
  Patrick Boyle/Algovibes/Kevin Davey,共 1702 条视频)全量元数据归档于
  `research/video_scout/data/`,每频道中文调研文档(类别盘点/精选深读/可用点路由)同目录。
- **Scout→backlog 自动落账**:`quant.scout.backlog.append_backlog_entry` —— 蒸馏出「缺数据/
  缺特性」时幂等追加到 `research/backlog/<module>.md` 的「Scout 视频线索」小节(按标题去重),
  首批 7 条真实线索已落账(期权链数据轴/Polymarket/micro 期货/incubation 第三闸等)。
- **抖音源可行性调研**:`research/video_scout/douyin-feasibility.md` —— 判决:可行,
  Evil0ctal API + FunASR/Paraformer(中文 CER ~10%,CPU 25x 实时)双层架构,2–4 人日,
  反爬层(a_bogus+cookie)是唯一脆弱点,设计成 graceful-degrade 不阻塞主流程。

**变更**

- **ledger/scoreboard 市场分段**:market 升为记分板一等维度——`scoreboard()` 恒出 `market` 列,
  排序 (stack, market, sharpe),同层内按市场分块阅读;legacy 空行按**无歧义前缀**回填
  (`infer_market`:fx_/crypto_/dc_fx/dc_crypto),其余留空不瞎猜(错标比空白毒)。判决
  不跨市场外推;「先测哪个市场」的依据(数据可得性 x 容量庇护)注释在
  `src/quant/experiment/ledger.py`。

## 2026-07-09 · 风险层扩充:市场截距暴露(F1)+ 预测/实现波动校准(P7)+ 差分 look-ahead 审计工具

**新增**

- **F1 市场截距暴露**:`style_exposures(market_intercept=True)`(`src/quant/risk/exposures.py`,
  默认关闭、向后兼容)在 z-score 之后追加一列全 1 的 `market` 暴露。US 90 名基线实测
  (`research/f1_market_intercept_e2e.py`,2010–2026):逐日横截面 R² 中位数 **3.98% → 22.81%**,
  普涨普跌日(|横截面均值收益| 最高十分位)R² 由 −139.64% 转正至 +41.71%,超过 ticket 验收线
  (≥15%)。size / 行业哑变量两个子项仍卡在 US 流通市值表 / GICS 映射数据缺口,如实标注 open。
- **P7 predicted-vs-realized 风险校准**:`quant.risk.calibration`(`predicted_vs_realized` /
  `calibration_summary`)每个滚动步用截到 `[:t]` 的数据现场 expanding-window 重新 `fit`
  `FactorModel`(避免全样本协方差泄漏进"预测"侧),把 ex-ante 风险与滚动 21 日已实现波动对比,
  接入 `factor-report` CLI 尾段打印。US 基线实测(256 个滚动窗口):ratio 中位数 **0.68**,
  57.4% 落在 [0.7, 1.3] 带外——五风格风险模型**系统性高估**已实现波动约 32%。
- **差分 look-ahead 审计工具 `causal_audit`**:`quant.experiment.causal_audit.audit_causality
  (fn, bundle, probe_dates)` 在截断日重跑同一信号函数、与全量结果按日期 diff,严格 causal 的
  函数应逐位一致。与已接入闸链的 `gates.truncation_invariance_gate`(单截断点)互补,支持多探针
  日期 + 富诊断报告;当前是独立可选工具,**未接入 `run_experiment` 强制闸链**。

## 2026-07-09 · web(factor-lab):热图默认相关系数 + 归因中性化 on/off 对照

`factor_lab()`(`src/quant/reports.py`)新增 `factor_corr`(协方差矩阵派生的相关系数,对角恰为
1.0)与未中性化归因(`attribution_cum_raw` / `by_factor_raw`,用原始 momentum book 跑同一套
F3 归因分解)。前端热图默认展示相关系数(可切回原始协方差),归因 tab 新增"中性化 on/off"
toggle——教学向地展示中性化前后 factor 线的真实差异。

## 2026-07-09 · BACKLOG 按模块重构 + ledger 完整性 CI 硬闸

- `research/BACKLOG.md`(423 行 / 104KB,混工程模块技术债 / scout 选题 / 历史流水账三种性质)
  拆到 `research/backlog/`(9 个模块文件 + 只读历史,原路径保留、仓库内 30 处引用零改动),
  9 个并行 agent 逐模块核查过期项(修正一处矛盾记录,移入 `archive.md`)。
- **`tests/experiment/test_ledger_integrity.py`**:零新增 job 的硬闸,跑在既有 pytest CI 里,校验 committed
  ledger 的 schema / 取值完整性(可加载、必需列齐全、verdict 合法、sharpe 有限、`exp_id`/`family`
  非空唯一)。"策略 PR 必须同 PR 带 ledger 行"暂不做硬闸(代码与实跑常分属不同 PR / 不同主机如
  fornax,硬拦会把正常分工判违规);软提醒脚本(`scripts/check_strategy_ledger.py`)已备好,
  待补上 CI 凭证的 `workflow` OAuth scope 后再接线。


## 2026-07-08 · React + FastAPI web 控制台成为主研究界面

**新增**

- **Web 控制台**(`src/quant/web/` + `frontend/`,PR #128/#135/#136/#137/#138):FastAPI 后端
  (`/api/reports/*` + `/api/data/*` + Scalar `/api/docs`)+ React 前端,七个报表页(行情回测与
  数据健康/因子风险实验室/信号集成优化器/研究记分板/宏观层/研究结论/更新日志,全部 Streamlit tab
  已迁移)+ 数据工作台(Perspective 切片)+ K 线页(lightweight-charts v5)+ 架构/API 文档页。
  Backend/frontend 契约由 Pydantic → OpenAPI → 生成 TS 类型保持同步。跑法见
  [快速开始](getting-started.md)。
- 报表模块 `quant.app.views` → `quant.reports`(UI 无关,Streamlit/CLI/web 三方共用),见
  [API reference](reference/api.md)。

**变更**

- **Streamlit 仪表盘降级为 legacy/离线备用**——研究工作流的主界面从此是 Web 控制台;
  `quant.app.dashboard` 仍可跑,内容与 Web 控制台的报表页一致。

## 2026-07-07 · 领域模型显性化:策略栈(stack)维度 + 规范语汇

**新增**

- **策略栈维度**:ledger 每行新增 `stack ∈ {alpha, overlay, book}`(`run_experiment(stack=)`,
  不传按 family 名回填);`quant scoreboard` 按层分段呈现——**overlay 的 beta+风控 Sharpe
  从此不和横截面 alpha 同榜**(2026-07-07 混层事故驱动)。设计权衡见
  `docs/adr/0001-strategy-stack-not-layer.md`(单一 ledger 加维度而非拆库;命名避开已被
  数据分层占用的 "layer")。
- **规范语汇**:仓库根新增 `CONTEXT.md`(canonical 术语表,每词带 _Avoid_);新概念页
  [领域模型(两条分层轴)](concepts/domain-model.md) 讲清数据分层 L0/L1/L2 与策略栈
  alpha/overlay/book 的正交关系、三层各自"该问的问题"、family 命名卫生。

## 2026-07-07 · 解耦 alpha 设计与测试队列 + 生成器全量扩充

**新增**

- **解耦架构(业界规范)**:`quant.alpha.spec.AlphaDef`(声明式 alpha 工件:formula +
  `data_requirements`,`content_id` 市场特异+内容哈希)+ `quant.alpha.providers`
  (`DataProvider` 协议 / `OHLCVProvider` / **`FundamentalProvider`** / `resolve_bundle`)
  + `quant.experiment.alpha_queue`(`run_alpha` 数据无关 runner、`run_queue` 批量+诚实
  累计 n_trials+bundle 缓存,内容哈希幂等)。alpha 只声明"要什么数据+纯变换",队列解析
  数据并过统一门禁——**加数据源=加一个 provider,队列零改动**。
- **统一 alpha 来源** `quant.alpha.sources`:generator / 网络 scouted / **基本面库**
  三条路径统一产 `AlphaDef`。基本面库 = value(1/PE·1/PB·1/PS)/quality(ROE)/growth
  /size/低换手 + **基本面×价量复合**(value+momentum、quality+lowvol),声明
  `(ohlcv, fundamental)`,CN long-only。
- **生成器全量扩充**:14 → **43 机制族**(+效率比/纯动量/距低点/上行波/半波比/Parkinson/
  波动的波动/特异波/量能趋势/规模/VWAP 偏离/K线形态/MIN/尾频/RSI/CCI/布林 z 等),单窗口
  215、含复合 1118,全部经生成器测试逐个编译+求值。`--no-pairwise` 支持穷举机制扫描。

**变更**

- `compile_formula(names=)` 支持非价量面板变量(pe/roe…),AST 安全闸不变——基本面公式的钥匙。

设计与迁移细节见 [数据层分层与 alpha 自动化流水线](deep/data-layer-and-automation.md) 与
`research/BACKLOG.md`(剩 factory/pipeline 迁移薄壳、US EDGAR fundamental provider 为 follow-up)。

---

## 2026-07-06 · 数据层分层 + Alpha 自动化流水线

把数据侧提升到"对账得清、拉得全、分得清层、能自动发现 alpha"的水准。详见
[数据层分层与 alpha 自动化流水线](deep/data-layer-and-automation.md)。

**新增**

- **L0/L1/L2 数据分层契约**,并由 CI 强制(`tests/data/test_layer_discipline.py` AST 扫描,越层即红)。
  L0 原样留底 → L1 规范化 bars → L2 去幸存者/清洗/PIT 面板;研究/挖矿/部署只读 L2。
- **EODHD L0 数据湖归档器**(`scripts/eodhd_archive.py`):全球全史 EOD(含退市)+ 日内 + 事件表 +
  情绪,**原生增量**(重跑即刷新、退市冻结、除权基准校验)、**并发拉取**(实测延迟受限 → 12 线程 +
  令牌桶限速,US 全史从 ~5 天压到 <1 天)、预算感知(账户级配额校准)。
- **统一 L2 入口 `quant.data.panel.ohlcv_panels(market)`**:一个分发器跨 US/CN/FX/crypto,
  挖矿=门禁=部署共享同一去幸存者 universe。US 侧新增 `us_ohlcv_panels`(lake L1 + SP500 PIT 掩码 + clean)。
- **Alpha 自动生成器**(`quant.alpha.generator`)+ **诚实工厂漏斗**(`research/alpha_factory.py`):
  14 文献机制族 × 窗口排列组合 + 两两复合(161)∪ 65 个网络搜集的 2026 新因子 → IC 预筛 → vault →
  双闸门。**反 p-hacking 核心**:Deflated Sharpe 的 `n_trials` 记整池数,为整个搜索付费而非只为幸存者。
  详见 [qlib 挖矿实验室](deep/qlib-alpha-lab.md) 与 [多重检验](concepts/multiple-testing.md)。
- **公式编译闸**(`quant.alpha.formulaic`):AST 允许列表 + 负 shift(前视)拒绝 + 安全内建,
  安全执行网络来源的因子公式。
- **端到端编排器**(`scripts/alpha_pipeline.py`):archive→stage→mine→sweep→factory→report 全幂等、
  自适应循环(数据落地时快轮询、追平后指数退避),fornax 常驻 routine。
- **分阶段报告生成器**(`quant.experiment.report.staged_alpha_report`):账本 → 中文分阶段报告
  (覆盖/记分板含 cum_trials+dsr_prob/可部署 lead),纯函数、确定性。
- **策略级 golden e2e + 数据误用不变量 + 跨源换源等价**测试族:钉住"改数据/清洗/换源报表不许悄悄变",
  分层路标定位到第一个移动的层。
- **EODHD vs Yahoo 跨源对账**(`scripts/reconcile_eodhd_yahoo.py`):独立第二源,首扫 71 ok/10 warn/9 fail。

**变更**

- 委托基线 `load_us_stock_panels(clean=True)` 与 dashboard/研究路径统一走同一 L2 clean 处理。
- 记分板/账本持久化 `market` 列,报告可按市场分组。

**修复**

- **MO spinoff 污染**(2007 Kraft / 2008 PMI 幻影 −22%/−70%):从 EODHD adjusted 基准推导修正因子重刻
  基线(幂等),对账 corr 0.9999。此前 `clean_panel`/`data_quality_gate` 均放行。
- **factory 跨市场 factor_id 碰撞**:同公式跨市场共用 id + `overwrite=True` 使 crypto 覆盖 CN/US 的
  vault 面板;改为市场特异 `af_<市场>_<族>_<hash>`。
- **`_markets` 混合账本误分类**:`str(NaN)="nan"` 当有效值;改 nullable string 回退 exp_id 解析。
- **股份类别 ticker 漏**:成分表点号(`BRK.B`)vs EODHD 破折号(`BRK-B`),伯克希尔曾掉出 universe;
  加点号→破折号回退。
- **DuckDB / CsvBarStore 一致性**:read_bars 归一 UTC/ns;volume 统一 float64(换 store 后端报表不变)。

**关键研究结论**(细节见 [research/BACKLOG.md]):US 因子低相关(0.07)但弱、CN 强但高度冗余(0.91)、
crypto 强+低相关但 universe 太薄 —— **组合过闸需"够强 × 低相关 × 真 breadth"三要素,三市场各缺一样**,
均未过 DSR。低相关组合不是免费午餐。

---

## 2026-07-04 · qlib 挖矿实验室 + 统一工件库

微软 qlib 作为隔离的广度引擎装进 `qlib_lab/`(独立 uv 项目,pyqlib 重依赖永不入主环境),
survivors 经 `quant.vault`(factor/strategy/book 三层)回主漏斗过门禁。详见
[qlib 挖矿实验室与首轮诚实结果](deep/qlib-alpha-lab.md)。首轮:vol 家族全窗口存活,但 74 只宽度上
P(real)≤0.74 诚实 REJECT —— 立项 P3 千名面板。

## 2026-06-29 · A股数据层 + 远程 fornax 架构

`CNStockSource` 读 fornax jqdata(后复权/去 paused/PIT 指数成分)+ `MarketStructure`
(T+1 / 涨跌停 / 无做空)construct 钩子。解锁此前全部 data-gated 的横截面/基本面题。详见
[A股接入与市场结构](concepts/architecture-and-data-flow.md) 与 `research/BACKLOG.md`。

## 2026-06-28 · 宏观数据层 + 日内(1min)能力

- 宏观:源无关 `quant.data.macro`(收益率曲线/VIX/DXY/信用),用于仓位 sizing 而非牛熊择时。见
  [宏观状态与仓位管理](concepts/macro-regime-and-sizing.md)。
- 日内:`EODHDIntradaySource` + `IntradayStore` + 会话感知回测 + bar 级滑点。两道墙=样本饥饿 + 成本墙。

## 更早 · 双闸门与风险层地基

- **双回测闸门**:`VectorEngine`(purged-CV/DSR/PBO 统计闸)AND `NautilusEngine`(执行真实性),
  `quant.experiment.promote` 编码"confirmed = research AND execution"。见
  [为什么回测会撒谎](concepts/why-backtests-lie.md)、[两道闸门](architecture/vs-mainstream.md)。
- **Citadel 风险层 F1–F5**:风险模型 + 归因 + 容量/衰减 + 中性化。见
  [Citadel 风险层接缝](architecture/risk-layer.md)。

[research/BACKLOG.md]: https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/research/BACKLOG.md
