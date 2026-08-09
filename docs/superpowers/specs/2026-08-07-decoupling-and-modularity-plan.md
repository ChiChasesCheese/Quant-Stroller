# 解耦与模块化审计 — 分阶段计划

> 2026-08-07 · 9 域并行审计(data / alpha / experiment / 建模 tier / 执行 tier / 呈现 tier /
> 测试套件 / 内核 / research 脚本层)。可视化报告见 artifact
> `https://claude.ai/code/artifact/46b5945b-97e8-42ae-aaaf-88dbb1b42dbc`。
>
> 词汇遵循 `CONTEXT.md`(领域)与 codebase-design(架构:module / interface / depth /
> seam / adapter / leverage / locality)。**P0 结论已用独立 grep + pytest 复核**,非 agent 转述。

## 读这份文件之前:三条既有裁决约束着它

审计的 9 个 agent 读的是分支检出(只有 ADR-0001…0009);**`main` 上已有 ADR-0010 / 0011 / 0012**。
三条 P0 已在 `main` 上重新 grep 复核(仍全部成立,且 `record()` 调用点还多出了第三处
`execution/router.py:205`),但下列建议必须服从既有裁决,不得重新开庭:

### ADR-0012 决定了这份文件本身的形态

> **一条没有可执行探针的工程主张是假设,不是发现。**

它正是因为 2026-08-01 那轮**同样形状**的并行 agent 架构评审而立的:8 条主张里 **3 条被证伪、
2 条严重度需修正 —— 62% 需要改**。被证伪的那三条中,有一条是
「`core` 传递依赖 `data`」,判为**高估**(延迟导入在函数体内,无启动期耦合)。

对本审计的直接后果:

- 本文的 P0-1 / P0-2 我做了 grep 复核,P0-5 做了 pytest 复核 —— 但 **grep 复核不是探针**。
  每条主张在立票前必须先有 `tests/probes/test_<ticket>.py`,**现在红、修好后绿,并带阳性对照**。
- 阶段 0 的第一件事因此不是"写契约测试",而是**给每条 P0 写探针**。写不出让它变红的探针
  ⇒ 该主张尚未被证明,不许立票。
- P0-3 / P0-4(fold 几何、`abs(max_dd)`)是 agent 报告的,**我没有独立复核**。按 ADR-0012
  它们目前是**假设**,探针必须先于任何修复动作。
- 本文里所有"扇出/循环依赖"类主张,应当先按那条被证伪的先例自查:**延迟导入与 `TYPE_CHECKING`
  导入不构成启动期耦合。** 本审计已据此把报告的 8 个包级环收敛到 2 个,但阶段 5 动手前仍需探针。

### ADR-0010 —— 平行抽象已逐个审过,`VectorEngine` 判"留"

判据是「删掉它,Nautilus 能否原生做到,代价是什么」。`VectorEngine` 留下的理由是实测
**74x** 速度差(5.6ms vs 417ms):"研究闸必须便宜到能诚实跑几千次,否则 `n_trials` 开始撒谎"。
`BaseBroker`、`Symbol`、`BookSpec`、`order_state` 状态机、`LiveEngine`(收窄不退役)均判留。

因此本文阶段 3 关于 `engine_for` 的建议**收窄为**:删掉那个零调用者、返回 `-> object` 的
**工厂**;**不要**合并两个引擎。双闸的 parity 问题仍然真实,解法是让*候选*(`Trial`)成为共享单元,
而不是让引擎共享接口 —— 这与 ADR-0010 相容。

> ADR-0010 同时**加强**了本文 P0-1:它把「**fail-closed boot reconcile**」列为 Nautilus 原生真空、
> 作为保留 `LiveEngine` 的**承重理由之一**。而那个 guard 生产调用者为 0。
> 也就是说:一条抽象的存续理由,建立在一个从未接线的守卫上。

### ADR-0011 —— `periods_per_year` 已在别处被处理,不要另起

`Cadence` 降为 `DecisionMoment` 的构造器,`CadencePlan` 的四项推导(含 **`periods_per_year`**)
被推广成 moments 类型组合 + 市场日历的函数。本文阶段 6 的 `periods_per_year(market)` 因此
**不应作为独立提案推进**,应并入 ADR-0011 的落地;其中「A 股 252→243 会改数字、必须拆两个
commit 并公示差异表」这一条仍然成立,作为该落地的验收要求转交。

## 结论:耦合不在依赖图里

包依赖图是本仓**最健康**的部分:`.importlinter` 声明了全部四类契约、四条 ignore 全部写明
shrink-only、并有测试断言三条已退休的 ignore 不许回来。报告的 8 个"包级循环"里只有 **2 个**
是真实运行时环,其余是 `TYPE_CHECKING` 或函数内惰性导入。

所以「把仓库拆成更多包」是错误处方——已经有 22 个。真正的耦合在三条轴上:

| 轴 | 表现 | 证据 |
| --- | --- | --- |
| **神接口** | 没人错误地 import,而是所有人都必须完整知道 | `run_experiment` 29 参 + 18 条不在签名里的不变量;`cli.py` 1726 行 / 38 命令 / 扇出 44 / 近 400 commit 内改 37 次;`harness.py` 改 24 次,最近 12 次提交 9 次是纯 `+N/-0` 增生 |
| **缺失的缝把复制粘贴挤出 src** | `research/` 44k 行、零测试,却算着决定 PASS/REJECT 的数字 | harness 不暴露 fold 几何 → 11 个 pod 各自反推,**5 个 embargo 错**;无公开 CN 取数口 → 16 文件重定义数据根,**7 个 pod 拆字符串骗过 CI** |
| **安全机制造好、测好、从未接线** | 解耦到断连:一条没有调用者的缝不是缝 | `require_aligned_boot` / `record_submit` / `engine_for` 生产调用者均为 **0** |

---

## P0 — 已复核的正确性风险

### P0-1 开机对账在生产路径上不存在(核心成立;一条子主张已过时)

- `require_aligned_boot` / `reconcile_boot` 仅被自身模块与 `tests/` 引用(分支 + main 两次 grep 复核)。
- `LiveEngine.tick` 无 boot gate、无首 tick 标志 → **重启后第一单在从未询问券商真实持仓的情况下发出**。
- ~~即便接上也几乎失效:Alpaca/CCXT 没覆写 `open_orders()`~~ —— **max effort 复核推翻**:
  main 上四个适配器都已实现(`alpaca.py:127` / `ccxt_broker.py:124` / `paper.py:173` /
  `paper_options.py:372`),审计 agent 读的是分支旧检出。venue 盲的顾虑已消,
  **接线(BootClearance)是剩下的全部工作**。→ 票 `qs-e1nu.1`
- `require_aligned_boot(broker: BaseBroker, ...)` 收单 broker 不收 router(:144-150 已核)——多 venue 无路径,仍需修。

### P0-2 单调订单账写好了,生产写的是另一张表

- `trade_db.record_submit()`(带 rank 守卫的单调状态机,19 个测试)生产调用者为 0。
- 生产走 `record()` → `trade_db.py:163` `ON CONFLICT(order_id) DO UPDATE SET status=excluded.status`
  **无条件覆盖**。调用点:`scheduler/flows/daily.py:927`、`execution/heartbeat.py:51`。
  这正是 `CONTEXT.md` 明令禁止的「让迟到的 OPEN 把 FILLED 退回未成交」。
- 并行第二洞:`alpaca.py:82` / `ccxt_broker.py:105-112` 直接给 `order.status` 赋值,绕过
  `order_state.transition()` —— 两个碰真钱的适配器恰好是跳过状态机的那两个。

### P0-3 fold 几何错位 —— 已逐 pod 独立复核,5/11 坐实;podJ 是上轮 agent 误报

`harness.py:306`(main,qs-u201 拆分后行号)固定 `embargo = max(lookback, holding)`,然后只交出
拼接好的 OOS 序列、丢掉 fold 边界(`engine.oos_returns` 返回三元组无 spans——FoldStats 前提已核)。
11 个重切 pod 逐个代入常量后:

| pod | 申报给 harness | harness embargo | pod 本地重切 | 判定 |
| --- | --- | --- | --- | --- |
| podF:168 / podF2:381 / podL:634 | lookback=1, holding=20 | 20 | max(1,20,90//3)=**30** | 错位 |
| podD:296 | lookback=**5**, holding=20 | 20 | max(60,20)=**60** | 错位,且**少报回看**:信号残差化用 `RET_WINDOWS=(20,60)` 的 60 日窗 |
| podE:182 | lookback=**5**, holding=5 | 5 | max(5,20)=**20** | 错位,同样少报 |
| podJ:656 | lookback=21, holding=hold∈{1,5,10,20} | max(21,hold)=**21** | max(21,20)=**21** | **一致 —— 上轮 agent 报「每个非最长臂都错」是看公式形状没代数值,已证伪** |
| podA:194 / podG:188 / podH:365 / podI:485 / podK:625 | — | — | 同公式 | 一致 |

**第三轮更正(2026-08-08,#638 复审实测,证伪了我上一轮的两层后果):**
`purged_embargo_split` 的 embargo **只动 `train_end`**,test 折 spans 只由 n_folds + index 长度决定;
而冻结信号路径的 `VectorEngine.oos_returns` **完全不消费 train**(11 个 pod 全走冻结路径,零
`reestimate`/`signal_factory` 命中)。实测:embargo 5/20/60/90 下 OOS 逐字节相同;lookback 5/20/60
下 Sharpe 完全相同。所以:(a)「worst_fold 量的是 OOS 从未按其生成的窗口」**不成立**——窗口完全
相同,五个 pod 的 per-fold 数字与 FoldStats 数值相等;(b) 我上一轮加的「podD/E 少报回看 ⇒ ledger
OOS 欠 purge」**同样不成立**——冻结路径没有任何东西在 train 上拟合。**站得住的主张**:五个 pod
记录的 embargo 标签与 harness 不一致 + 11 处对同一量的重复推导——漂移隐患,FoldStats 恰好消掉它;
podD/E 的修正只是两行申报元数据,不动任何已发布数字(qs-e1nu.16 已按此重定范围)。
第四层限定(W3 修复轮补出的 F1e,回归测试已钉):embargo 在一般情形确有一条因果通道——**丢折**
(embargo 大到 n//2 量级时 `purged_embargo_split` 折数变少,幸存折 spans 不变;120 根实测
5→5 折、60→4、90→2)。在这五个 pod 的实际数据长度上未触发(podD 月频 n≈137,n//2=68>60),
所以「已发布数字不动」仍成立——但这句限定必须随主张一起携带。
教训入档:我验了常量、没验机制(没读 splitter)——ADR-0012 的失败模式在复核者自己身上二阶复发。
→ 票 `qs-shaj`(探针+FoldStats)、`qs-e1nu.6`(pod 迁移)、`qs-e1nu.16`(元数据修正)。

### P0-4 回撤条款在 4 个 pod 里是空操作(已独立复核坐实)

`compute_metrics` 把 `max_dd` 存成负数(**已核:`backtest/metrics.py:93` `max_dd = float(dd.min())`**,
经 harness.py:764 原样入 `detail["max_dd"]`)。逐行读过:`podA:291` / `podD:475` / `podE:331` /
`podG:312` 裸比较 **没有 `abs()`** → 永真,gate (I) 回撤条款从未生效。`podF:320` 有修正**并带注释**
"max_drawdown is stored negative"(修过一次未回灌);`podF2:514` / `podI:734` / `podJ:824` /
`podC:420` 用 `abs()` 正确。→ 票 `qs-jdrb`(探针 + 四处修复 + 对已提交 JSON 重宣判)。

同族问题:12 份 `_self_judge` 实现;5 种 corr 分母对同一个 0.4 阈值;4 种参数稳定性规则;
**podA/E/F/G 判原始 Sharpe(带 beta),podF2/I/J 判超额(净 beta),用同一阈值**。

### P0-5 真实数据闸是坏的(阻塞一切)

`uv run pytest tests/cli/test_cli.py -k baseline` → **2 ERROR**,非 skip:

```
requests.exceptions.HTTPError: 401 Client Error: Unauthorized for url:
https://eodhd.com/api/eod/AAPL.US?api_token=<...>
```

`.env` 里失效的 EODHD key 仍存在 → `conftest.py` 的「未设 key 则 skip」守卫不触发 →
`ensure_remote_baseline()` 直接 401。**附带:token 被原样打进错误消息。**

关键反直觉之处:**根本不需要那个 vendor**。`.baseline_cache/` 已有 1676 文件 / 194MB 真实 bar,
且**没有任何断言读它**。把金样指向缓存而非厂商,真实数据闸就地复活且不再依赖任何 key。

---

## 安全网现状 —— 计划的约束条件

能证明「重构没改变数值行为」的东西今天是**一个文件、3 个标的、8 个摘要**
(`tests/integration/test_strategy_golden_e2e.py`)。

### 四个 ABC 的契约测试

| ABC | 适配器数 | 共享契约测试 |
| --- | --- | --- |
| `Strategy` | 4 | ✅ 参数化 + 因果性(截断不变)。但注册表手维护,`OvernightAnomaly` 漏了 |
| `DataSource` | **13** | ❌ 缺失 —— 契约被复制粘贴到约 14 个文件,无一整体断言列序/tz/排序/分页去重 |
| `Factor` | 7+ | ❌ 缺失 |
| `BaseBroker` | 4 | ❌ 缺失 —— 正因如此 P0-1 的 `open_orders` 缺口才没被发现 |

四个里只有一个有共享契约测试,而缺失的三个**恰好就是激进解耦要移动的三条缝**。这不是巧合:
没有共享契约测试的缝,不会被当成缝来维护。

### 必须保持绿、断言文字一字不改的十条

1. `test_strategy_golden_e2e.py:117` 输入指纹 SHA-256,atol=0 —— 先证明输入没动
2. `:125` 清洗层摘要 · 3. `:136` 因子层摘要 · 4. `:165` 单标的 `strategy_signal_fn` 缝
5. `:146` **全仓最吃重** —— VectorEngine OOS 摘要 + 两个定标数(purged-CV / embargo / 费用算术)
6. `:194` `run_experiment` 判决 + Sharpe + **有序**闸 severity 列表
7. `:227` 存储后端矩阵(已抓到过 DuckDB 本地时区与 volume dtype 两个 bug)
8. `test_data_misuse_invariants.py:45,54` 截断不变 —— 因果守卫
9. `test_source_swap_equivalence.py:71` 唯一用日期钉住真实厂商缺陷的测试(Kraft/PMI 分拆)
10. `test_import_linter_contract.py:138` 整条分层脊柱

**重上金样的铁律**:解耦重构期间不应有任何一条金样需要更新。金样变红 = 你改了行为不是结构。
每一次"重上金样"的请求按 bug 报告处理。

### 内圈(实测 63 秒 / 394 条)

```bash
uv run pytest tests/integration tests/architecture tests/core \
  tests/data/test_layer_discipline.py tests/data/test_registry.py \
  tests/strategy/test_strategy_contract.py \
  tests/strategy/test_portfolio_strategy_contract.py \
  tests/experiment/test_ledger_integrity.py -q
```

每 commit 跑这个;每次 push 跑全量。

> **更正**:审计 agent 给的估计是"约 15 秒",实测 **63.08 秒 / 393 passed + 1 failed**。
> 63 秒对每 commit 的内圈偏慢 —— 若要真正做到每 commit 跑,需要先加 `pytest-xdist`
> (当前不是依赖)或把 `tests/integration` 拆成"金样子集"。全量套件的实测数见下。

> **实测发现的既存红灯(与本审计无关,`main` 上就红)**:
> `tests/architecture/test_every_bug_claim_has_a_probe.py::test_no_new_bug_ticket_escapes_the_gate`
> 失败 —— `qs-5kkj` 缺陷票没有探针。这是 ADR-0012 的闸在正常工作,但它意味着**内圈现在
> 不是绿的**,阶段 0 的第 0 步是把这盏灯弄绿(补 `tests/probes/test_qs_5kkj.py` 或撤票),
> 否则"金样变红 = 你改了行为"这条判据不可用。

---

## 分阶段计划

顺序有信息量:**阶段 0 是闸**,它绿之前动任何一行结构代码都是没有仪表地飞行。
之后按「赌注从高到低、爆炸半径从小到大」排,内核放最后。

### 阶段 0 — 建网(阻塞后续全部阶段;此阶段不改任何生产逻辑)

**0.0 先让内圈变绿**:`qs-5kkj` 缺探针导致 ADR-0012 的闸红着。补探针或撤票。
判据不绿之前,后面每一步都读不出信号。

**0.1 给每条 P0 写探针(ADR-0012 前置条件,先于立票)**——写不出让它变红的探针,
就说明该主张尚未被证明:

- [ ] `tests/probes/test_boot_reconcile_unwired.py` —— 断言"生产构造 `LiveEngine` 的路径上
      存在一次 `require_aligned_boot`"。**现在必红**。阳性对照:一个确实调用了它的装配必须让
      探针变绿(否则探针可能在量别的东西)
- [ ] `tests/probes/test_order_status_cannot_regress.py` —— 用**生产写入路径**(`record()`)
      重放「FILLED 之后到达 OPEN」,断言持久化状态不倒退。**现在必红**。
      阳性对照:同一序列走 `record_submit()` 必须绿
- [x] ~~`test_venue_open_orders_declared.py`~~ —— **复核后撤销**:main 上四适配器已全部实现
      `open_orders()`,该探针无缺陷可钉;覆盖面归共享契约测试(`qs-e1nu.3`)
- [ ] `tests/probes/test_fold_geometry_matches_harness.py` —— **P0-3 我未独立复核,探针即复核**:
      断言 pod 本地重切用的 embargo == harness 实际使用的 embargo。跑完才知道是 5/11 还是别的数
- [ ] `tests/probes/test_drawdown_clause_binds.py` —— **P0-4 同上**:构造一个 `max_dd = -0.5`
      的臂,断言 gate (I) 拒绝它。在 4 个缺 `abs()` 的 pod 上必红
- [ ] `tests/probes/test_construct_does_not_disable_market_enforce.py` ——
      `run_experiment(market="cn.stock", construct=identity)` 必须仍把空头权重削到 0

**0.2 修真实数据闸**

- [ ] 修真实数据闸:`conftest.py` 把 401 当 skip;CI 在 `baseline_data` 收集到 0 条时响亮失败;
      把失效 EODHD key 移出 `.env`(仍在往错误消息泄 token)
- [ ] 金样重新指向 `.baseline_cache/`:新增 `tests/integration/test_baseline_golden.py`,
      固定 30 标的 / 固定窗口跑 `run_experiment`,钉住判决 + Sharpe(round 6)+ 有序闸列表
- [ ] `tests/data/test_datasource_contract.py` —— 13 适配器一个契约(列序 / UTC tz / 严格升序 /
      分页去重 / 空区间返回带列的空 frame / `supports()` 与 `supported_markets` 一致)。
      给分页厂商各补一份跨页边界录制载荷
- [ ] `tests/broker/test_broker_contract.py` —— 4 适配器一个契约。**预期立即在 Alpaca/CCXT 的
      `open_orders` 上变红,那是测试找到的真 bug,不是测试写错**
- [ ] `tests/alpha/test_factor_contract.py` —— 每个 `Factor` 的 compute 对齐 bars 索引 + 因果性
- [ ] 要切的每条缝先立金样:`alpha→portfolio→book`、`strategy→execution→broker`、`data→macro`
      (macro 今天连一份冻结 fixture 都没有,这正是那条边没有数值守卫的原因)
- [ ] 给 `quant.data` 立正门:139 文件的包今天 `__all__` 长度为 1,没有能保持不动的接口
- [ ] TYPE_CHECKING 耦合守卫:importlinter 设了 `exclude_type_checking_imports = True`,
      重构可以把真耦合藏进 `if TYPE_CHECKING` 还保持绿

### 阶段 1 — 执行层正确性(这些是 bug,不是架构)

- [ ] `BootClearance`:令牌只能由 `require_aligned_boot()` 铸造,`LiveEngine` 设为**无默认值的必填字段**。
      签名收 `BrokerRouter` 而非单个 broker(今天多 venue 根本没有路径)

      ```python
      @dataclass(frozen=True)
      class BootClearance:              # 只有 require_aligned_boot() 能构造
          venue_snapshot: BootReconcileResult
          cleared_at: datetime

      def require_aligned_boot(router: BrokerRouter, db: TradeDB, *,
                               allow_drift: bool = False) -> BootClearance: ...
      ```
- [x] ~~在 Alpaca / CCXT 上实现 `open_orders()`~~ —— **复核后撤销:main 已实现**(四适配器全有)
- [ ] 生产订单写入改走 `record_submit()`;Alpaca / CCXT 改经 `order_state.transition()`
      (调用点在 main 上是 `daily.py:1044` / `heartbeat.py:51` / **`router.py:205`**——比审计多一处)→ 票 `qs-p6sx`
- [x] ~~`dry_run` 写 4 读 0~~ —— **复核后撤销:qs-v7m0 已删**(`engine.py:185` 明写 deliberately no dry_run knob)
- [ ] `heartbeat.py:47` 绕过 `protected_tick`;`router.account()` 跨币种求和(main `router.py:97-108` 已核);
      daily 残余直构(`:1009/:1013` qs-1kr 快照恢复、`:1174` NON-PROD demo——**降级**:book 主路径
      `:484` 已走 `resolve_brokers`,这是一致性清理不是生产漏洞)→ 票 `qs-e1nu.8`
- [ ] 装配收敛(`build_execution_stack` / `MarksSource`)→ 并入 `qs-e1nu.1` 与 `qs-e1nu.8` 的范围裁决

**验证**:重放 `test_broker_adapters.py` 已有的录制 Alpaca/OKX 载荷,新旧路径 `ReconcileDrift` 一致;
`tests/scheduler/test_daily_book_live.py:97` 已有的 papertrack↔daily 同权重比对,要求新旧装配
`TickResult` 与最终 `TradeDB` 账户快照**逐位一致**。

### 阶段 2 — 研究判决层(科学赌注最高;会改变一些历史数字,每处变化必须公示归因)

- [ ] `FoldStats` 挂到 `ExperimentResult.detail["folds"]`。harness 本来就算了,只是扔掉了

      ```python
      @dataclass(frozen=True)
      class FoldStats:
          spans: list[tuple[pd.Timestamp, pd.Timestamp]]
          sharpes: list[float]        # <3 个有限观测或零方差 → nan
          worst_idx: int              # 无有限 fold 则 -1
          n_folds: int
          embargo: int
      ```
- [ ] `quant.experiment.pod_verdict` —— `ArmEvidence` + `judge()`。一条写下来的规则收敛 12 份实现;
      `abs(max_drawdown)` 让回撤条款在四个 pod 里重新生效
- [ ] `sharpe_basis: Literal["headline", "excess_over_benchmark"]` 必须显式进类型
- [ ] 公开 CN 取数口(`cn_root` / `cn_pit_universe` / `cn_adjusted_close` / `cn_axis`),
      删掉 7 处 `_CN_ENV` 规避,收缩 `LEGACY_RAW_READERS` 白名单(它是本提案的客观计分板)

**验证**:
- 6 份已提交的真实数据 pod JSON 喂回 `judge()` → `verdict` 字符串 **6/6 一致**,
  `best_sharpe` **atol=0**(纯重判不重算)
- 四个 `abs()` 缺陷 pod 允许 `I1` 从 True 翻 False —— 那是修复,须逐 pod 记录;
  **任何 REJECT→PASS 是硬停**
- podA/podG(embargo 本就一致)对 `results_synthetic.json` 的 `per_fold_oos_sharpe` /
  `worst_fold_sharpe` **atol=1e-12**;podD/E/F/F2/J 的 fold 数字**会**变,那是被修的 bug,
  old-vs-new 必须发到 research log

### 阶段 3 — 拆神接口:harness(纯结构,金样 `:194` / `:146` 应一字不动地保持绿)

- [ ] `Gate` Protocol + `GateContext` + `gates_for(stack)`。29 参 → 约 8 参。
      `benchmark` / `min_delta_sharpe` / `beta_window` / `beta_threshold` / `declared_mode` /
      `hedge_cols` / `risk_report` 下沉为闸自身配置。仓库已有三条同形真缝作先例:
      `book_e2e._BookEngine`、`DeskProjection`、`CostModel`
- [ ] `TrialCharge` 值对象:`battery.py` 的 `HonestTrials` 已在批处理路径用类型证明了这个修法。
      诚实 N 今天散在 `n_trials` + `use_ledger_trials` + `param_grid` + ledger 作用域 +
      `promote_scratch` 五处,**每一处都已造成过真实少计费(qs-ctdi / qs-dgj / qs-ldg)**
- [ ] `CostBasis`:3 参 → 1 参,修掉「`reestimate != "none"` 时 `cost_model` 被静默忽略」
      (`harness.py:202-209` 注释已承认)
- [ ] `compose_constructs(*fns)` + market 非空时**永远**追加 MarketStructure。
      今天 `harness.py:281` 是 `if market is not None and construct is None` ——
      **传任何自定义 construct 都会静默关掉 A 股 T+1 / 涨跌停 / 禁做空强制**;
      已有两处在手工补课(`earnings_preannouncement_tail.py:229`、`cn_lockup_supply.py:461`)
- [ ] 删除 `engine_for` **工厂**(返回 `-> object`,两个 `type: ignore`,零生产调用者)。
      **按 ADR-0010 不合并两个引擎** —— `VectorEngine` 已判"留"(74x 速度差是研究闸诚实性的
      前提)。双闸 parity 的解法是让**候选**成为共享单元(`Trial`:一个 `weights: SignalFn` +
      bundle + market),让 `promotion.Candidate` 不再要求调用者手工提供两种形态 ——
      「双闸测的是不是同一个东西」这条今天由 docstring 承载的不变量才第一次可测
- [ ] ledger 加重放列(`n_folds` / cost basis / engine repr / 闸组指纹)。`union_by_name` 容忍,
      对旧行零成本,是「能否重跑历史」将来能被肯定回答的前提

**缺失的回归测试**:`run_experiment(market="cn.stock", construct=identity)` 必须仍把空头权重削到 0。

### 阶段 4 — 拆神接口:cli 与呈现层(先立全命令 `--help` 快照金样再动手)

- [ ] `register_commands` 缝:每包出 `commands.py::register(group)`,`cli.py` 1726 → 约 40 行 + 加载器。
      `web/app.py` 的 12 行 `include_router` 已是正确形状
- [ ] 删掉 cli 里第二套 factor lab(`cli.py:944-1008` 用 `market_exposures`,
      `reports.factor_lab` 用 `style_exposures` —— **同一份数据两个因子集**);
      返回值从 `dict[str, object]` 改 dataclass,消掉 web 路由 20 次 `cast`
- [ ] 统一账本根:全仓 `readable_ledger()`,`cli.py:192` 默认值改 `None`。今天
      `quant scoreboard` 与 `/api/reports/scoreboard` **在同一台机器上读两本账**
- [ ] `ResearchOsProjection` 照 `DeskProjection` 立起来(`research_os.py:62-98` 在呈现层做
      JSONL / glob / mtime I/O)
- [ ] 删 5 条纯透传的 `review-*` 命令(131 行);降启动开销(`quant --help` 今天 2.00 秒 /
      1079 模块,拉进 pandas + duckdb + 全部 macro 源)

### 阶段 5 — 数据面收敛

- [ ] `RawZone` 按 `Symbol` 寻址(eodhd / jqdata **两适配器已存在 = 真缝**)。终结
      「market → vendor exchange → 磁盘路径 → 股份类别拼写」四元组在 3 个 tier 6 处各知一份
      —— web 层今天必须学会 EODHD 的交易所词汇才能列符号(`web/datasets.py:31`)
- [ ] 四个报告装配器收敛成 `DataVerdict`(scope ∈ series/dataset/domain/archive/warehouse),
      合并 `Check` 与 `GateResult`(纯改名)。证据:`warehouse_report` 已在用**预序列化 JSON 列表**
      接收 reconcile 输出,因为缺共同报告类型
- [ ] `AxisStore` 收编 7 个非价量族(`write()` 逐字复制 4 遍);其中 4 个 ABC 各只有一个适配器 =
      假缝,折成 `fetch` 可调用 + 一个 `Axis` 声明
- [ ] 断两个真环:删 `config_markets.data_source_names()`(顺带删重复的 `_FALLBACK_DATA_SOURCES`);
      把 `VrpRegimeOverlay` 从 `data/options/signals.py` 移到 `macro/overlay.py`
      —— 按 `CONTEXT.md` 语汇它本来就是 overlay 不是 data

### 阶段 6 — 内核(扇入 119,爆炸半径最大,放最后)

- [ ] 加深 `Symbol`(`coerce` / `market_short` / `venue_suffix` / `with_code`)吸收 src 里 13 处手工解析。
      必须**增量**:不要一次性改掉 42 个 `symbol: str` 签名
- [ ] ~~`periods_per_year(market)` 统一年化~~ —— **不作为独立提案,并入 ADR-0011**
      (`CadencePlan` 的四项推导正被推广成 moments + 市场日历的函数)。转交给该落地的验收要求:
      **这一条会改数字**(A 股 252→243,Sharpe +1.9%),按 `CONTEXT.md` 对成本改档的同一条逻辑
      **拆两个 commit** —— 先落机制(非 A 股必须 <1e-12 不动),再落 A 股修正并公示 old-vs-new
      差异表。本审计的增量证据:年化规则今天有 **3 个独立定义**,其中
      `cli.py:160` 与 `app/dashboard.py:136` 的 `365 if market == "crypto" else 252` 两份拷贝
      把 A 股算错(243≠252),另有 65 处 `periods_per_year: int = 252` 字面量默认值
- [ ] 一个费率读取口 + `BAKED_IN` 哨兵。今天 `instrument_spec` 与 `FeeSpec.from_market` 各自实现同一条
      `taker_bps → commission_bps → 0.0` 回退链(后者 docstring 自认"镜像"),外加裸 `5.0`
      (`cost_model.py:256`)和 `slippage_bps=2.0` 默认值。`BAKED_IN` 让 research 里约 8 处**合法的**
      `fee_bps=0.0` 与"忘了写成本"在 grep 下终于可区分

---

## 领域模型增补(domain-modeling)

`CONTEXT.md` 已异常成熟。下面是审计暴露的**语汇缺口** —— 都是已在代码或口语中存在、
却没有规范名字的概念。**缺名字正是它们各自长出 N 份实现的原因。**

| 拟增术语 | 为什么现在需要 | _Avoid_ |
| --- | --- | --- |
| **arm(臂)** | 14 个 pod 都在用,CONTEXT.md 没有。一个 pod 内一条可独立宣判的构造变体 | variant、方案、配置 |
| **sharpe_basis** | **最要紧**。headline(含 beta)vs excess_over_benchmark(净 beta),今天在对同一阈值宣判 | 裸称"Sharpe"而不说基准 |
| **fold geometry / worst fold** | `worst_fold ≥ 0` 是 `routine.md` 的 PASS 硬条款却不在规范语汇里 —— 这正是 11 份实现能各自漂移的原因 | 把 harness 的 embargo 与本地重切的 embargo 混称 |
| **Gate / GateContext / GateSet** | CONTEXT.md 有"gate/verdict"这个*概念*,没有把它作为*缝*的语汇 | 把闸说成 harness 的参数 |
| **BootClearance** | 给 boot-reconcile 一个类型名,让"未对账即不可构造"可表达 | 把它说成一个 flag |
| **DataVerdict** | 统一 quality / health / contract / reconcile / archive 五个报告装配器的出口 | 再造第六种 `to_dict()` 形状 |
| **RawZone** | vendor 归档区的寻址单元,按 Symbol 而非交易所字符串 | 把 exchange code 当路由键 |
| **TrialCharge** | 把"诚实 N"从五个分散参数变成只能由工厂铸造的值对象 | 裸传 `n_trials` |

### 建议立 ADR 的三处(难以回退 + 无背景会困惑 + 存在真实取舍)

1. **Gate 作为适配器 + 按 stack 的闸组。** 取舍真实:闸的签名*本来就*互不兼容,这正是缝一直没
   长出来的原因;`GateContext` 要为此付一次性物化代价。未来的架构审查不该反复重提而不知代价在哪。
2. **pod eval 外壳迁入 src。** 14 个 pod 要重写,难以回退。须写清什么留在 `research/`
   (臂菜单、synthetic 生成器、可部署标记、额外否决)、什么进 `src/`(证据装配与宣判)。
3. **把 `.baseline_cache/` 定为真实数据金样的锚。** 意外性高、取舍真实:194MB、会陈旧,
   但换来可复现且不依赖任何厂商 key 的数值守卫。当前把厂商放在测试路径上的做法已把闸从
   skip 退化成 error。

---

## 首推

**阶段 0 + 阶段 1 打包成第一张票,其余暂不排期。** 理由是排序不是范围。

这次审计最有价值的发现不是任何一处架构瑕疵,而是:**本仓的安全机制质量远高于它的接线质量。**
开机对账、单调订单账、诚实 N 的类型封印、AST 分层纪律、shrink-only 棘轮 —— 都是好东西,
而且都是这个团队自己写的。缺的是把它们放到必经之路上。

所以第一刀应落在「让已有的守卫无法被绕过」,而不是「把包切得更细」。阶段 1 的 `BootClearance`
是全篇性价比最高的一处:它把最贵的一个漏检,从一句没人调用的 if,变成一个没人能省略的构造参数。

阶段 0 必须先绿,因为现在**没有仪表**:唯一的真实数据闸在报 ERROR,四个 ABC 里三个没有共享
契约测试,而那三个恰好就是要动的三条缝。

**若只能选一条**:阶段 2 的 `FoldStats` —— diff 最小、杠杆最高。harness 本来就算好了只是扔掉了;
暴露出来不增加任何调用者要学的概念,却同时删掉 11 份拷贝、修掉 5 处 embargo 错位、
并让一条 PASS 硬条款重新变得可信。**但按 ADR-0012,先写 `test_fold_geometry_matches_harness.py`
让它红** —— 那个探针跑出来的数字才是"5 处"的证据,现在它只是 agent 的报告。

---

## 这份审计自身的可信度(2026-08-08 Fable 5 max effort 全量复核后)

第二轮复核把所有将变成票的主张逐条对 main 验完。**修正清单(上轮 agent 审计的误判/过时,共 8 处):**

| # | 原主张 | 复核结论 |
| --- | --- | --- |
| 1 | Alpaca/CCXT 缺 `open_orders`,boot-reconcile 接上也是瞎的 | **推翻**:main 四适配器全已实现(alpaca:127/ccxt:124/paper:173/paper_options:372);agent 读的是分支旧检出 |
| 2 | `dry_run` 写 4 读 0 | **过时**:qs-v7m0 已删,`engine.py:185` 明写无此旋钮 |
| 3 | podJ fold 每个非最长臂错位 | **证伪**:LOOKBACK=21>max(HOLD_GRID)=20,两公式数值恒等——看公式形状没代数值 |
| 4 | `_CN_ENV` 规避 7 处 | **纠数**:9 个 pod / 10 处(含 podB/podD 与 podI 的 lot_feasibility;podF 反而没有) |
| 5 | cli momentum 与 reports "逐行重复" | **表述失准**:是**两套不同算术**的动量书并存(cli 三 sleeve 内联 vs reports 12-1 多空)——某种意义更糟,但不是复制 |
| 6 | `readable_ledger` 在 cli 出现 0 次 | **过时**:cli.py:222/235 已在用;但 `scoreboard --ledger` 默认值(:266)仍是 `research/ledger` **且该目录已不存在**——比原主张更糟 |
| 7 | `_run_book_path` 生产路径无视 `venue_mode` | **降级**:book 主路径 daily.py:484 已走 `resolve_brokers`;残余三处直构是 paper-by-design(qs-1kr)与 NON-PROD demo,属一致性清理 |
| 8 | `run_experiment` 29 参 | **纠数**:main 上 33 参(qs-u201 后又增 arm/financing_rate/overlay_claim/target_events)——方向对,神接口仍在增生 |

**独立复核完成、探针在途(wave-1)的主张:**

| 主张 | 证据等级 | 票 |
| --- | --- | --- |
| P0-1 开机对账零生产调用者(收窄后) | 分支+main 两次 grep | `qs-e1nu.1` |
| P0-2 `record()` 无条件覆盖(main 三个调用点)+ alpaca:89/ccxt:118 绕过 transition | grep + 读 SQL + 读适配器 | `qs-p6sx` |
| P0-3 fold 几何 5/11 **标签错位**(数值影响被 #638 复审证伪:冻结路径 embargo 不动 OOS;真实价值=消漂移隐患) | 常量已核;**机制被第三方实测更正** | `qs-shaj` |
| P0-4 `abs(max_dd)` 四处失效 | **逐行读 + metrics.py:93 符号复核**(升级自"假设") | `qs-jdrb` |
| P0-5 baseline 闸 401→ERROR + token 泄漏 | pytest 实测 | `qs-wm55` |
| npz 面板假 survivorship-free 规格 | 既有票(2026-08-03 实测) | `qs-5kkj` |
| `engine_for` 零生产调用者 / 内圈 63s 非 15s | grep / 实测 | `qs-e1nu.10` |

上一轮(2026-08-01)同形评审证伪率 62%;本轮复核自己也**推翻/修正了 8 条**——这再次证明
ADR-0012 的先验是对的。仍未逐条复核的只剩不进票的描述性计数(浅模块/重复实现清单),
它们只影响叙述不影响行动。

---

## PRD:工单分解与执行协议(2026-08-08)

工作单元 = beads 票。开放状态唯一事实来源在 bd;本表是发布时快照,以 `bd show <id>` 为准。
父 epic:**`qs-e1nu`**。

### Wave-1(缺陷票,探针先行,已 fanout 5 个 opus worker)

| 票 | 型 | 内容 | 探针 |
| --- | --- | --- | --- |
| `qs-5kkj` | bug P0 | npz 面板假 survivorship-free 规格(既有票,修 main 红闸) | `test_qs_5kkj.py` |
| `qs-p6sx` | bug P0 | `record()` 无条件覆盖可回退 + alpaca/ccxt 绕过 `transition()` | `test_qs_p6sx.py` |
| `qs-shaj` | bug P0 | fold 几何 5/11 错位 + podD/E 少报回看;修复=FoldStats(不动 pods) | `test_qs_shaj.py`(pods 迁移前保持红) |
| `qs-jdrb` | bug P0 | 回撤条款空操作 A/D/E/G;修复=abs×4 + JSON 重宣判 | `test_qs_jdrb.py` |
| `qs-wm55` | bug P1 | baseline 闸 401→ERROR 非 skip + api_token 泄漏 | `test_qs_wm55.py` |

### Wave-2+(task/feature 型挂 epic;拿起时先按 ADR-0012 写探针)

| 票 | 阶段 | 内容 |
| --- | --- | --- |
| `qs-e1nu.1` | 1 | BootClearance 接线(P0;签名收 router) |
| `qs-e1nu.3` / `.4` / `.5` | 0 | BaseBroker(4)/ DataSource(13)/ Factor 共享契约测试 |
| `qs-e1nu.14` | 0 | baseline 金样指向 `.baseline_cache`(deps `qs-wm55`) |
| `qs-e1nu.8` | 1 | 执行硬化包(heartbeat/protected_tick、account() 跨币种、直构清理) |
| `qs-e1nu.6` | 2 | pod_verdict + sharpe_basis 显式 + pod 迁移 + 重宣判(deps `qs-shaj`,`qs-jdrb`) |
| `qs-e1nu.7` | 2 | CN 公开取数口 + 删 9 pod/10 处 `_CN_ENV` + 收缩 allowlist |
| `qs-e1nu.2` | 3 | compose_constructs(enforce 永不静默关闭) |
| `qs-e1nu.10` | 3 | Gate Protocol + GateContext + TrialCharge + CostBasis + 删 engine_for 工厂 |
| `qs-e1nu.9` | 4 | ledger root 统一(scoreboard 默认死路径) |
| `qs-e1nu.11` | 4 | register_commands 拆 cli + factor_lab 单一所有者 |
| `qs-e1nu.12` | 5 | RawZone + DataVerdict + AxisStore + 断两环 |
| `qs-e1nu.13` | 6 | Symbol 加深 + 费率单读口 + BAKED_IN(periods_per_year 并入 ADR-0011) |

### 执行协议(supervisor–worker)

- **一票一 worker 一隔离 worktree 一 PR**;并行仅限文件域不相交;WIP ≤ 5。
- worker:`bd update <id> --claim` → 探针(strict xfail + 阳性对照,模板 `tests/probes/test_qs_zzrq.py`)
  → 修复(探针转绿摘 xfail)→ scoped `pytest` + `ruff`(+ 改 src 则 `mypy`)→ push → `gh pr create`
  → `bd note <id>` 记 PR 号。**worker 不 merge、不关票、不改 `docs/research-log.md`、不刷
  `tickets.jsonl` 镜像**(镜像刷新等探针 PR 合并后统一做,避免闸在存量红窗口误伤 CI)。
- supervisor(主 agent):立票/派工/每个 DONE 出 diff 包 → 独立 reviewer 复审 → 修复轮 →
  合并权归人;bd 状态与 `bd dolt push` 由 supervisor 维护。
- 缺陷票纪律:**探针写不红 = 主张不成立 = 撤票**;修复 PR 里探针必须转绿并摘 xfail;
  任何 REJECT→PASS 的重宣判翻转 = 硬停上报。
