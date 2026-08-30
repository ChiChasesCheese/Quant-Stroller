# 解耦与模块化审计 — 分阶段计划

> 2026-08-07 · 9 域并行审计(data / alpha / experiment / 建模 tier / 执行 tier / 呈现 tier /
> 测试套件 / 内核 / research 脚本层)。可视化报告见 artifact
> `https://claude.ai/code/artifact/46b5945b-97e8-42ae-aaaf-88dbb1b42dbc`。
>
> 词汇遵循 `CONTEXT.md`(领域)与 codebase-design(架构:module / interface / depth /
> seam / adapter / leverage / locality)。**P0 结论已用独立 grep + pytest 复核**,非 agent 转述。
> **行号锚点纪律(xhigh F12 整改)**:本文行号 as-of 各轮复核当日的 origin/main,会随演进漂移
> ——载重定位一律以**符号名/注释文本**为准,行号仅作辅助;发现锚点失效按 bug 报告处理。

## 读这份文件之前:三条既有裁决约束着它

审计的 9 个 agent 读的是分支检出(只有 ADR-0001…0009);**`main` 上已有 ADR-0010 / 0011 / 0012**。
三条 P0 已在 `main` 上重新 grep 复核(仍全部成立,且 `record()` 调用点还多出了第三处
`execution/router.py:205`),但下列建议必须服从既有裁决,不得重新开庭:

### ADR-0012 决定了这份文件本身的形态

> **一条没有可执行探针的工程主张是假设,不是发现。**

它正是因为 2026-08-01 那轮**同样形状**的并行 agent 架构评审而立的:8 条主张里 **3 条被证伪、
2 条严重度需修正 —— 62% 需要改**。三条被**证伪**的是:A股宇宙幸存者偏差(量到的是填充策略)、
`is_st` 前视(消费方已裁剪)、`oi_slope` 应排除(会洗试验数);「`core` 传递依赖 `data`」属于
**修正**类——判为高估(延迟导入在函数体内,无启动期耦合)。另按其状态行如实标注:ADR-0012
是**提案**(2026-08-01),本文自愿采用其纪律;ADR-0010/0011 为已裁决。

对本审计的直接后果:

- 本文的 P0-1 / P0-2 我做了 grep 复核,P0-5 做了 pytest 复核 —— 但 **grep 复核不是探针**。
  每条主张在立票前必须先有 `tests/probes/test_<ticket>.py`,**现在红、修好后绿,并带阳性对照**。
- 阶段 0 的第一件事因此不是"写契约测试",而是**给每条 P0 写探针**。写不出让它变红的探针
  ⇒ 该主张尚未被证明,不许立票。
- P0-3 / P0-4 在初稿时是 agent 报告的假设;**后续状态见「可信度」节**——二轮已独立复核、
  探针已随 wave-1 落地(#634/#638 已合并),此段仅保留为方法论记录。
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

包依赖图是本仓**最健康**的部分:`.importlinter` 声明了五条契约(四类)、四条 ignore 全部写明
shrink-only、并有测试断言三条已退休的 ignore 不许回来。报告的 8 个"包级循环"里只有 **3 个**
是真实运行时环——config↔data、data→macro→portfolio、以及 **alpha↔risk**(margin_flow↔exposures,
importlinter 自己列为 FAS 边;因 `exclude_type_checking_imports=True`,每条 ignore 边按构造都是
运行时边)——其余是 `TYPE_CHECKING` 或函数内惰性导入。

所以「把仓库拆成更多包」是错误处方——已经有 22 个。真正的耦合在三条轴上:

| 轴 | 表现 | 证据 |
| --- | --- | --- |
| **神接口** | 没人错误地 import,而是所有人都必须完整知道 | `run_experiment` 33 参 + 18 条不在签名里的不变量;`cli.py` 约 2.1k 行 / 36 命令,近 400 commit 内改 23 次;`harness.py` 改 36 次,增生为主(计数 as-of 2026-08-08 main,细节数字随 main 演进,趋势不变) |
| **缺失的缝把复制粘贴挤出 src** | `research/` 约 50k 行、几乎无测试(仅 4 个测试文件、2 个直接 import),却算着决定 PASS/REJECT 的数字 | harness 不暴露 fold 几何 → 至少 14 个 pod 各自反推,**6 个 embargo 标签错位**(含 podB 的 80 vs 20 最大者);无公开 CN 取数口 → 20+ 文件重定义数据根,**12 个 pod 13 处拆 `_CN_ENV` 骗过 CI**(另有 2 处 `_FX_ENV` 同型) |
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
- 生产走 `record()` 的 `ON CONFLICT(order_id) DO UPDATE SET status=excluded.status` **无条件覆盖**
  (`trade_db.py`,merge 前 main 约 :220;行号锚点随 main 演进,以符号为准)。调用点:
  `scheduler/flows/daily.py:1044`、`execution/heartbeat.py:51`、`execution/router.py:205`。
  这正是 `CONTEXT.md` 明令禁止的「让迟到的 OPEN 把 FILLED 退回未成交」。
- 并行第二洞:`alpaca.py:89` / `ccxt_broker.py:118` 直接给 `order.status` 赋值,绕过
  `order_state.transition()` —— 两个碰真钱的适配器恰好是跳过状态机的那两个。
- **已修**:PR #635(qs-p6sx)守卫下沉进 `record()`、终态冻结价格、venue 映射过 `advance()`。

### P0-3 fold 几何错位 —— 四轮后定格:**6/14 标签错位**(xhigh 复审补出 podB 为最大者)

`harness.py:306`(merge 前 main;行号随演进,以 `embargo = max(int(lookback), int(holding))` 为准)
固定 embargo,只交出拼接 OOS、丢掉 fold 边界。我的 11-pod 普查**漏了 podB**——它在
`podB_index_recon/eval.py:315-316` 向 `run_experiment` 申报 lookback=holding=20,本地却用
`max(HOLD, REVERSAL_LAG+REVERSAL_HOLD)=max(20,80)=80` 重切(:284,常量 :65-67)——**全仓最大错位
(4x),且在 qs-shaj 探针当时的 11-pod 范围之外**(已转 `qs-e1nu.16`)。#638 合并后 podB 已进探针,
`_SPECS` 现覆盖 **12 个 pod**(A/B/D/E/F/F2/G/H/I/J/K/L)。修正后普查:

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

`compute_metrics` 把 `max_dd` 存成负数(**已核:`backtest/metrics.py:93` `max_dd = float(dd.min())`**)。
逐行读过:`podA:291` / `podD:475` / `podE:331` / `podG:312` 裸比较 **没有 `abs()`** → 永真,
gate (I) 回撤条款从未生效。`podF:320` 有修正**并带注释**(修过一次未回灌);podF2/I/J/C 正确。
**已修**:PR #634(qs-jdrb)。xhigh 复审补的两条限定:(a) 四个缺陷 pod **只有 synthetic JSON**,
全部真实数据结果 JSON(8 份,H/I/J/K/L/O)都属于 abs 本来就正确的 pod——重宣判无法在真实数据上
行使该修复,「无已发布真实判决受影响」由单调性论证补位(`abs(x)≤0.30 ⟹ x≤0.30`,新 PASS 集⊆旧);
(b) **同型未签名比较还有两处**:`podC:497` 与 `podK:736` 的 corr 裸比较、以及 podA/podD 根本没有
参数稳定性条款——已并入 `qs-e1nu.6` 的收敛范围。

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

关键之处:**根本不需要那个 vendor**——把闸指向缓存而非厂商即可复活。
**xhigh 复审更正**:此前「没有任何断言读缓存」是错的——`test_replay_decisions_golden.py:30-77`
已经用 `weight_atol=0.0` 把 BOOK_REGISTRY 每本 book 对着提交的金样重放(`resolve_baseline_root()`
= `.baseline_cache`),`test_dryrun_book_suite.py:87` 也在断言它。安全网被低估而非缺席;
仍缺的是**逐实验的 verdict/Sharpe/闸 severity 级 pinning**(`qs-e1nu.14` 已按此重定范围)。

---

## 安全网现状 —— 计划的约束条件

能证明「重构没改变数值行为」的东西今天是**一个文件、3 个标的、8 个摘要**
(`tests/integration/test_strategy_golden_e2e.py`)。

### 契约测试覆盖(xhigh 复审修正:唯一的 ✅ 原先挂错了缝)

| 缝 | 适配器数 | 共享契约测试 |
| --- | --- | --- |
| `PortfolioStrategy` | 9 | ✅ 参数化 + 因果性(截断不变)。注册表手维护,缺 `ReliefGatedRotation`(relief_gated_rotation.py:59) |
| `Strategy`(bar 级 ABC) | 6 | ❌ **缺失** —— `OvernightAnomaly` 属于这个 ABC(overnight_anomaly.py:59),此前把它记成"Strategy ✅ 的漏项"是张冠李戴 |
| `DataSource` | 13+ | ❌ 缺失 —— 契约被复制粘贴到约 14 个文件,无一整体断言列序/tz/排序/分页去重 |
| `Factor` | 7+ | ❌ 缺失 |
| `BaseBroker` | 4 | ❌ 缺失 —— 正因如此 P0-1 的 `open_orders` 缺口才没被发现 |

五条缝里只有一条有共享契约测试,而缺失的四条**恰好就是激进解耦要移动的缝**。这不是巧合:
没有共享契约测试的缝,不会被当成缝来维护。

### 必须保持绿、断言文字一字不改的十条(按测试名引用——行号锚会随 main 漂移,已漂 34-36 行)

1. `test_strategy_golden_e2e.py::test_fixture_frozen` 输入指纹 SHA-256,atol=0 —— 先证明输入没动
2. 同文件清洗层摘要 · 3. 因子层摘要 · 4. 单标的 `strategy_signal_fn` 缝
5. `::test_cross_section_engine_golden` **全仓最吃重** —— VectorEngine OOS 摘要 + 两个定标数
6. `::test_gate_report_golden` `run_experiment` 判决 + Sharpe + **有序**闸 severity 列表
7. `::test_store_backend_must_not_change_the_report` 存储后端矩阵
8. `test_data_misuse_invariants.py` 截断不变 —— 因果守卫
9. `test_source_swap_equivalence.py::test_reconcile_catches_known_spinoff_pollution`(Kraft/PMI)
10. `test_import_linter_contract.py::test_lint_imports_passes` 整条分层脊柱

**重上金样的铁律**:解耦重构期间不应有任何一条金样需要更新。金样变红 = 你改了行为不是结构。
每一次"重上金样"的请求按 bug 报告处理。

### 内圈(补入第 9 条金样前实测 63 秒 / 394 条;现命令略增)

```bash
uv run pytest tests/integration tests/architecture tests/core \
  tests/data/test_layer_discipline.py tests/data/test_registry.py \
  tests/data/test_source_swap_equivalence.py \
  tests/strategy/test_strategy_contract.py \
  tests/strategy/test_portfolio_strategy_contract.py \
  tests/experiment/test_ledger_integrity.py -q
```

> xhigh 复审修正:原命令**漏收了十条金样之一**(`test_source_swap_equivalence.py` 在
> `tests/data/`,不被原来的两个文件选中)——每 commit 安全环此前静默不跑自己的第 9 条。已补。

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

> **本节体例(xhigh 复审 F15 整改)**:开放工作只活在 bd,本节不再用 checkbox——每项要么已
> 完成(标 PR),要么携带票号。CLAUDE.md 禁令:「Deferred work lives in beads; never as
> TODOs in markdown checklists」。

### 阶段 0 — 建网(阻塞后续全部阶段;此阶段不改任何生产逻辑)

**0.0/0.1 已完成(wave-1,全部 merged)**:`qs-5kkj` 探针+假规格修复(#636);
`qs-p6sx` 订单账探针+修复(#635);`qs-shaj` fold 几何探针+FoldStats(#638);
`qs-jdrb` 回撤条款探针+修复(#634);`qs-wm55` baseline 闸+脱敏(#637)。
历史注:立 wave-1 票时闸曾对 `qs-5kkj` 红;认领(in_progress)后闸即绿——闸只数
`status=open` 的 bug,这个状态语义要知道,否则会白找一个已不存在的红。
`construct` 互斥探针归 `qs-e1nu.2`(拿起时先写红)。

**0.2 剩余(全部有票)**:契约测试三件套 `qs-e1nu.3`(BaseBroker;open_orders 已在 main
实现,测试是防回归非找 bug)/ `.4`(DataSource 13+ 适配器)/ `.5`(Factor);
逐实验级 baseline pinning `qs-e1nu.14`(replay 金样已存在,见 P0-5 更正);
CI 金丝雀 strict 开关 `qs-e1nu.15`;quant.data 正门 + TYPE_CHECKING 守卫 + 三条缝金样
`qs-e1nu.20`;EODHD 凭据链残余 `qs-e1nu.18`;replay golden 401 fallback `qs-e1nu.19`。

### 阶段 1 — 执行层正确性(这些是 bug,不是架构)

- **`BootClearance`** → `qs-e1nu.1`:令牌只能由 `require_aligned_boot()` 铸造,`LiveEngine`
  设为**无默认值的必填字段**;签名收 `BrokerRouter` 而非单个 broker。撤销注:「Alpaca/CCXT 补
  `open_orders`」与「dry_run 写4读0」两项在二轮复核撤销(main 已实现 / qs-v7m0 已删)。

      ```python
      @dataclass(frozen=True)
      class BootClearance:              # 只有 require_aligned_boot() 能构造
          venue_snapshot: BootReconcileResult
          cleared_at: datetime

      def require_aligned_boot(router: BrokerRouter, db: TradeDB, *,
                               allow_drift: bool = False) -> BootClearance: ...
      ```
- **订单账单调化 —— 已完成**(qs-p6sx,#635 merged):守卫下沉 `record()`、终态冻价、
  venue 映射过 `advance()`;两条停放 minor 记在票 note。
- **venue_mode 接进生产 book 路径** → `qs-e1nu.8`。**四轮更正(xhigh F5,推翻我的「降级」)**:
  `_run_book_path`(daily.py:929)直构 PaperBroker(:1009/:1013)下传;`place_book_orders`
  对非 paper broker 硬拒 `TypeError`(:663-664);`resolve_brokers` 唯一触达点 book_engine(:484)
  仅一个调用者且 gated on `broker is None`(:572-575)——**venue_mode 开关在生产 book 例程上
  不可达,原审计主张成立**。同票:`heartbeat.py:47` 绕过 `protected_tick`、`router.account()`
  跨币种求和。
- 装配收敛(`build_execution_stack` / `MarksSource`)→ 并入 `qs-e1nu.1` 与 `.8` 的范围裁决。

**验证**:重放 `test_broker_adapters.py` 已有的录制 Alpaca/OKX 载荷,新旧路径 `ReconcileDrift` 一致;
`tests/scheduler/test_daily_book_live.py:97` 已有的 papertrack↔daily 同权重比对,要求新旧装配
`TickResult` 与最终 `TradeDB` 账户快照**逐位一致**。

### 阶段 2 — 研究判决层

- **`FoldStats` —— 已完成**(qs-shaj,#638 merged):挂 `detail["folds"]`,纯增量,金样零改动;
  探针 **3** 条 strict xfail(F/F2/L)留作 pod 迁移的强制收尾。**原文写 5 条(含 D/E)是错的**:
  D/E 那两条建立在「podD/E 少报 lookback ⇒ ledger OOS 欠 purge」之上,而该主张被 #638 复审
  实测推翻——`purged_embargo_split` 的 embargo **只动 `train_end`**,冻结信号路径不消费 train,
  OOS 对 embargo 5/20/60/90 逐字节不变。D/E 的真实价值只剩 embargo 标签漂移 + 11 处重复推导,
  已转 `qs-e1nu.16` 作元数据修正。教训:**验了常量、没验机制**(当时没读 splitter)。
- **`abs()` 四处修复 —— 已完成**(qs-jdrb,#634 merged):synthetic 重宣判 4/4 无翻转。
- **pod_verdict 收敛** → `qs-e1nu.6`:`ArmEvidence` + `judge()` 收敛 12 份实现,`sharpe_basis:
  Literal["headline","excess_over_benchmark"]` 显式进类型;同票收 podC:497/podK:736 未签名 corr
  与 podA/D 缺稳定性条款。
- **CN 取数口 + 删规避** → `qs-e1nu.7`(实数 12 pod/13 处 `_CN_ENV` + 2 处 `_FX_ENV`,共 16 处)。
- **lookback 申报元数据修正** → `qs-e1nu.16`(podB 80vs20 / podD / podE)。

**验证协议(xhigh 复审 F2 整改——原文与三轮更正矛盾,以此为准)**:
- 重宣判喂已提交 JSON:`verdict` 一致、`best_sharpe` atol=0(纯重判);任何 REJECT→PASS 硬停。
  **注意覆盖面**:abs 缺陷四 pod 只有 synthetic,真实数据行使由单调性论证补位(见 P0-4)。
- pod 迁移到读 `detail["folds"]` 后:**冻结路径下逐折数字预期不变**(spans 与 embargo 无关,
  实测逐字节同)——若有任何变化都是异常,必须解释而非当作"被修的 bug"接受;唯一的合法变化
  是折数(embargo 大到 n//2 时丢折,F1e),预期在这些 pod 的数据长度上不触发,**要验不要假设**。

### 阶段 3 — 拆神接口:harness(纯结构;金样 `test_gate_report_golden` / `test_cross_section_engine_golden` 一字不动保持绿)

全部归 `qs-e1nu.10`(Gate Protocol + GateContext + gates_for(stack)、`TrialCharge`、`CostBasis`、
删 `engine_for` 工厂、ledger 重放列)与 `qs-e1nu.2`(compose_constructs)。要点与更正:

- 33 参 → 约 10 参;`benchmark`/`min_delta_sharpe`/`beta_window`/`beta_threshold`/`declared_mode`/
  `hedge_cols`/`risk_report` 下沉为闸配置。先例:`book_e2e._BookEngine`、`DeskProjection`、`CostModel`。
- `TrialCharge`:诚实 N 散在五处,均有过真实少计费(qs-ctdi / qs-dgj / qs-ldg——**历史票号,
  出自 harness/conftest 代码注释,已压缩不在 bd 现存**)。
- `CostBasis`:修掉 reestimate 路径 `cost_model` 静默忽略(harness 注释自认,merge 前 main 约
  :307-314,以注释文本定位)。
- `compose_constructs`(`qs-e1nu.2`):**enforce-仅当-construct-is-None 有两处**——reestimate 分支
  (约 :336)与冻结分支(约 :387)——修复必须两处同落,单点修会让另一路径静默关掉 A 股约束
  (xhigh F12 点名的载重锚)。回归测试:`run_experiment(market="cn.stock", construct=identity)`
  仍须把空头权重削到 0。
- `engine_for` 删除按 ADR-0010 不合并引擎;`Trial` 作双闸共享单元。

### 阶段 4 — 拆神接口:cli 与呈现层(先立全命令 `--help` 快照金样再动手)

归 `qs-e1nu.11`(register_commands + factor_lab)与 `qs-e1nu.9`(ledger root)。要点与更正:

- `register_commands` 缝:每包出 `commands.py::register(group)`;`web/app.py` 的 `include_router`
  是正确形状。
- **factor lab(xhigh F8 更正方向)**:`market_exposures` **不是对立因子集,是 superset 包装**——
  它调 `style_exposures` 再加 size/nonlinear_size/sector 与 market-yaml 窗口(risk/market.py:91-104);
  照原文「删掉 cli 第二套」会**丢掉三把尺子**。正确修法反向:把 enrichment 折进
  `reports.factor_lab`(如 `ExposureSpec`),CLI 与 web 都消费它;返回值 dict→dataclass 消 20 次 cast。
- 账本根:`scoreboard --ledger` 默认值(cli.py:266,另 :226 相关)指向已不存在的 `research/ledger`
  → `readable_ledger()`;`ResearchOsProjection` 照 `DeskProjection` 立(research_os 在呈现层做
  glob/mtime/整文件 JSON 读)。
- 删 5 条纯透传 `review-*`;降启动开销(冷启动实测约 0.55s——早前 2.00s 之说不复现,收益主要在
  依赖面而非延迟)。

### 阶段 5 — 数据面收敛(归 `qs-e1nu.12`,契约假规格另有 `qs-e1nu.17`)

- `RawZone` 按 `Symbol` 寻址(eodhd/jqdata 两适配器已存在=真缝),终结 vendor 词汇跨 3 tier 泄漏
  (`web/datasets.py:31`)。
- **五个**报告装配器(quality/health/contract/reconcile/archive_health,连同 warehouse_report 的
  渲染层)收敛成 `DataVerdict`;合并 `Check` 与 `GateResult`。证据:warehouse 的 cross_validation
  以预序列化 JSON 传参,因为缺共同报告类型。(xhigh F14:此前"四个/五个"两处说法不一,以五为准。)
- `AxisStore` 收编 7 个非价量族;4 个单适配器 ABC = 假缝折掉。
- **断三个真环**(xhigh F10:原文漏了第三个):config↔data(删 `data_source_names()` 惰性导入)、
  data→macro→portfolio(`VrpRegimeOverlay` 移回 macro/overlay)、**alpha↔risk**
  (margin_flow↔exposures,最小解=`cs_zscore` 或 `neutralize_panel` 下沉 core,归 `.12`)。

### 阶段 6 — 内核(扇入最高,爆炸半径最大,放最后;归 `qs-e1nu.13`)

- 加深 `Symbol`(coerce/market_short/venue_suffix/with_code)吸收 src 里的手工解析;增量推进,
  不一次改全部 `symbol: str` 签名。
- `periods_per_year` 统一**并入 ADR-0011 落地**不另起;验收要求原样转交(A 股 252→243 会改数字,
  拆两 commit + 差异表)。证据:`cli.py:160` 与 `dashboard.py:136` 两份 `365 if crypto else 252`
  把 A 股算错,另有约 49 处 `= 252` 字面量默认(xhigh 纠数,原文 65)。
- 费率单读口 + `BAKED_IN` 哨兵(`instrument_spec` 与 `FeeSpec.from_market` 双实现同一回退链,
  裸 `5.0` 在 cost_model 兜底分支——以「academic 5.0 default」注释文本定位,行号随 main 漂)。

---

## 领域模型增补(domain-modeling)

`CONTEXT.md` 已异常成熟。下面是审计暴露的**语汇缺口** —— 都是已在代码或口语中存在、
却没有规范名字的概念。**缺名字正是它们各自长出 N 份实现的原因。**

| 拟增术语 | 为什么现在需要 | _Avoid_ |
| --- | --- | --- |
| **arm(臂)** | 12/14 个 pod 在用(xhigh 纠数),CONTEXT.md 没有。一个 pod 内一条可独立宣判的构造变体 | variant、方案、配置 |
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

## 首推(wave-1 已落地后的下一步)

这次审计最有价值的发现不是任何一处架构瑕疵,而是:**本仓的安全机制质量远高于它的接线质量。**
开机对账、单调订单账、诚实 N 的类型封印、AST 分层纪律、shrink-only 棘轮 —— 都是好东西,
而且都是这个团队自己写的。缺的是把它们放到必经之路上。wave-1(五张缺陷票,#634–#638)已按
这个逻辑落地并合并。

**下一刀仍是「让已有的守卫无法被绕过」**:`qs-e1nu.1`(BootClearance)——把最贵的一个漏检,
从一句没人调用的 if,变成一个没人能省略的构造参数;以及 `qs-e1nu.8`(venue_mode 接进生产
book 路径,xhigh 复审已把它升回原判)。之后契约测试三件套(`.3/.4/.5`)把要动的缝钉住,
再进阶段 2/3 的收敛票。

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
| 7 | `_run_book_path` 生产路径无视 `venue_mode` | ~~降级~~ → **四轮再反转(xhigh F5):原主张成立**——resolve_brokers 唯一触达点被 `broker is None` gate 住,place_book_orders 对非 paper 硬拒 TypeError,生产 book 例程上开关不可达;我的"降级"判断错了 |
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

**第四轮(2026-08-08 深夜,/code-review xhigh,10 个 finder 角度 + 独立验证投票):16 条 CONFIRMED,
其中数条推翻的是我此前的"修正"本身。**要点已回灌正文,清单:podB 才是最大 fold 错位(6/14,
我普查漏了它)/venue_mode "降级"判断反转/`.baseline_cache` "零断言"前提错误(replay 金样早已存在)
/唯一的契约测试 ✅ 挂错缝(是 PortfolioStrategy 不是 Strategy)/`_CN_ENV` 计数三改仍错
(**根因:我的 grep 被 `head -10` 截断——修正自己也要过证伪**)/factor_lab "删掉第二套"方向反了
(market_exposures 是 superset)/39 个 markdown checkbox 违反 CLAUDE.md 禁令/ADR-0012 引用错类
/十条金样之一不在内圈命令里/"描述性计数不影响行动"这句本身也被证伪(计数确实驱动了票面范围)。

四轮合计:上轮 agent 8 条 + 我的 2 条机制级主张(欠 purge/CI 前置)+ xhigh 16 条 —— 62% 先验
在**每一层复核者自己身上**重复应验。这份文档因此把「主张必须携带可执行证伪」从引用变成了亲历。

---

## PRD:工单分解与执行协议(2026-08-08)

工作单元 = beads 票。开放状态唯一事实来源在 bd;本表是发布时快照,以 `bd show <id>` 为准。
父 epic:**`qs-e1nu`**。

### Wave-1 —— **已全部合并**(2026-08-08;每 PR 一独立复审 + 修复轮 + scoped re-review)

| 票(已关) | PR | 内容 |
| --- | --- | --- |
| `qs-jdrb` | #634 | 回撤条款 abs×4 + 行为化探针 + synthetic 重宣判(首轮 APPROVE) |
| `qs-p6sx` | #635 | 订单账单调化:守卫下沉 `record()` + `advance()` + 终态冻价 |
| `qs-5kkj` | #636 | npz 假规格清除(复审揪出第五份拷贝)+ 双向守卫探针 |
| `qs-wm55` | #637 | baseline 闸 401→skip + 脱敏扩传输类 + strict 金丝雀开关 |
| `qs-shaj` | #638 | FoldStats 纯增量 + 12-pod 错位探针(3 strict-xfail 设计红:F/F2/L,迁移时强制收尾) |

### Wave-2+(开放票全部在 bd,`bd show <id>` 为准;拿起时先按 ADR-0012 写探针)

| 票 | 阶段 | 内容 |
| --- | --- | --- |
| `qs-e1nu.1` | 1 | BootClearance 接线(P0;签名收 router) |
| `qs-e1nu.3` / `.4` / `.5` | 0 | BaseBroker(4)/ DataSource(13+)/ Factor 共享契约测试 |
| `qs-e1nu.14` | 0 | baseline 逐实验级 pinning(replay 金样已存在,前提已修) |
| `qs-e1nu.15` | 0 | CI 金丝雀 strict 开关(baseline.yml 一行 + strict 探针) |
| `qs-e1nu.18` / `.19` / `.20` | 0 | 凭据链残余 / replay-golden 401 fallback / 正门+TYPE_CHECKING+缝金样 |
| `qs-e1nu.8` | 1 | venue_mode 接进生产 book 路径(升回原判)+ heartbeat/account |
| `qs-e1nu.6` | 2 | pod_verdict 收敛 + sharpe_basis 显式 + podC/K corr 与 podA/D 稳定性缺口 |
| `qs-e1nu.7` | 2 | CN 取数口 + 删 12 pod/13 处 `_CN_ENV`(+2 `_FX_ENV`) |
| `qs-e1nu.16` | 2 | podB/D/E lookback 申报元数据修正(podB 80vs20 最大)+ 探针扩 podB |
| `qs-e1nu.2` | 3 | compose_constructs(两处 enforce 分支同修) |
| `qs-e1nu.10` | 3 | Gate Protocol + TrialCharge + CostBasis + 删 engine_for + ledger 重放列 |
| `qs-e1nu.9` / `.11` | 4 | ledger root 统一 / register_commands + factor_lab enrichment 折入 |
| `qs-e1nu.12` / `.17` | 5 | RawZone + DataVerdict + AxisStore + 断三环 / 数据契约假规格 |
| `qs-e1nu.13` | 6 | Symbol 加深 + 费率单读口 + BAKED_IN |
| `qs-22e7` | — | npz 消费方影响清查 + 依赖它的 ledger 行复核(discovered-from qs-5kkj) |

### 执行协议(supervisor–worker)

- **一票一 worker 一隔离 worktree 一 PR**;并行仅限文件域不相交;WIP ≤ 5。
- worker:`bd update <id> --claim` → 探针(strict xfail + 阳性对照,模板 `tests/probes/test_qs_zzrq.py`)
  → 修复(探针转绿摘 xfail)→ scoped `pytest` + `ruff`(+ 改 src 则 `mypy`)→ push → `gh pr create`
  → `bd note <id>` 记 PR 号。**worker 不 merge、不关票、不改 `docs/research-log.md`、不刷
  `tickets.jsonl` 镜像**(镜像由 supervisor 在探针 PR 合并、缺陷票关闭后统一刷——wave-1 收口时
  已执行;实践更正:闸只数 `status=open` 的 bug,认领态票不触发,担心过的"存量红窗口"并不存在)。
- supervisor(主 agent):立票/派工/每个 DONE 出 diff 包 → 独立 reviewer 复审 → 修复轮 →
  合并权归人;bd 状态与 `bd dolt push` 由 supervisor 维护。
- 缺陷票纪律:**探针写不红 = 主张不成立 = 撤票**;修复 PR 里探针必须转绿并摘 xfail;
  任何 REJECT→PASS 的重宣判翻转 = 硬停上报。
