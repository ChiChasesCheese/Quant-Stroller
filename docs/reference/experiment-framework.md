# 参考:实验框架 API

> `quant.experiment` 包的接口速查。语义/动机见 [为什么回测会撒谎](../concepts/why-backtests-lie.md),用法见 [跑一个实验](../guides/run-an-experiment.md)。

![two-gate-funnel](../diagrams/two-gate-funnel.drawio)

## `quant.experiment.harness`

```python
run_experiment(
    signal_fn,           # Callable[[dict[str, DataFrame]], DataFrame]:数据 bundle → 权重面板(严格因果)
                         # reestimate!="none" 时可传 None(改用 signal_factory)
    bundle,              # dict[str, DataFrame]:键控面板,至少含 "close"(日期 × 标的);signal_fn 收到的是这个 dict
    *, family: str,      # 家族标签(查重/拥挤)
    lookback: int,       # 回看窗口(决定 embargo 大小)
    holding: int,        # 持有期(决定 embargo 大小;qs-owbg 起也驱动 truncation_invariance_gate 的扫描宽度)
    n_trials: int,       # 扫了几组参数(Deflated Sharpe 用作多重检验分母)
    ledger_root: Path,       # 接受 LedgerRoot | Path:裸 Path 视为 scratch;正典库用 LedgerRoot.canonical()
                             # ($QUANT_LEDGER,默认 ~/.quant/ledger,ADR-0009)
    periods_per_year=None,   # None → 由 market= 的交易日历推断(否则回落 252)
    fee_bps=None,            # None -> resolve_fee_bps(market/cost_scenario);学术回退 5.0
    cost_scenario=None,      # 命名成本档(cost_profiles.csv 的实测三档)
    cost_model=None,         # 可选 CostModel(qs-1yp.19);显式给出时优先于 fee_bps/cost_scenario
    n_folds=5, exp_id=None,
    construct=None,          # 可选:权重后处理钩子,或一叠钩子(Sequence,左到右施加)。
                             # 它**不是** market 的槽位:market= 非空时市场自身的强制永远
                             # 追加在它之后(qs-e1nu.2),传 construct 不会关掉 A 股规则
    engine=VectorEngine(),   # BacktestEngine(默认向量化研究引擎)
    market=None, declared_mode=None, hedge_cols=(),  # 市场结构感知(trade_mode 闸门 + 自动年化)
    beta_window=126, beta_threshold=0.15,  # realized_beta_gate 的因果滚动窗口 / 中性阈值(qs-d847)
    use_ledger_trials=True,  # 累计 DSR 计费(family_history);False 关闭
    stack=None,              # "alpha" | "overlay" | "book"(ledger 分段;影响闸门路由);None → ledger.infer_stack(family)
    arm="strategy",          # "strategy" | "control"(qs-armc);overlay 栈非 control 臂必须传 benchmark=,否则 ValueError
    financing_rate=None,     # 净敞口融资利率;None → 时变 UST3M(qs-be5w),0.0 = 显式且入账的豁免
    carry=None,              # CarryConvention:逐腿 carry(qs-kuuy.9,见下)
    risk_report=False,       # True → F1 拟合 + F3 归因挂 detail(需 market=)
    benchmark=None,          # overlay 专用:裸基准 SignalFn 或已对齐的 OOS 收益 Series
    min_delta_sharpe=0.0,    # overlay+benchmark 时 ΔSharpe 门槛(默认只要不输基准即可)
    overlay_claim="sharpe",  # "sharpe" | "tail":tail → 用 tail_gain_gate 判尾部而非 ΔSharpe(qs-32gd)
    reestimate="none",       # "none" | "once" | "rolling" — 滚动重估 walk-forward(qs-rp0)
    signal_factory=None,     # reestimate 时必填:(**params) -> SignalFn
    param_grid=None,         # reestimate 时必填;冻结路径(reestimate="none")选填 ——
                             # 一旦给出,n_trials 必须 >= 网格大小(qs-ctdi,见下)
    notify=None,             # 可选 NotificationManager;默认 None = CI 安静(qs-1yp.23)
    target_events=None,      # 危机/顶部类研究声明打的是哪个事件(qs-qqk):DEFAULT_REGIMES 里的
                             # 名字(["gfc_2008"]),或 {name: (start, end)} 显式窗口。
                             # 落在训练半区 = FAIL;不声明则只记录评分区间,不 block
    factor_ids=(),           # qs-h5vb:这次实验由哪些 catalog 因子 id 构成,原样落 ledger 行
                             # (list 列;老行读 NULL)。这是 catalog 与 ledger 的共同主键——
                             # 实测两边命名体系(aj_pv_mom_norm vs accel+cci)136×6454 只交 9 个,
                             # join_ledger_status 先按它匹配,再回落到 family/id 拼写。
                             # gate_vault_factor / run_queue 自动填;策略级 run 留空即诚实。
) -> ExperimentResult
```

**两段结构,单跑行为不变(2026-07-28, qs-u201):**`run_experiment` 内部就是
`finish_experiment(precompute_experiment(...))` —— 段 A `precompute_experiment`(OOS 收益 +
全部不读 ledger 的闸:data_quality / truncation_invariance / trade_mode / decay,
embarrassingly parallel,占 ~99% CPU)+ 段 B `finish_experiment`(`family_history` 累计计费、
DSR/net-gain 闸、`crowding_warn`、tearsheet、落 ledger,串行、廉价)。单跑签名/行为逐字节不变
——这只是内部结构,不是新 API。价值在批跑:`quant.experiment.alpha_queue.run_queue(n_jobs>1)`
把段 A 丢进 worker 池(任意完成序),段 B 永远在主进程按**队列序**(不是完成序)逐个串行跑
——同 family 批次并行时 `n_trials_effective` / `dsr_prob` / `verdict` 与 `n_jobs=1` 逐字段
相同(此前并行会读到空/旧 ledger,少计 `n_trials`、且不可复现——PR #558 的
`SameFamilyParallelError` 止血护栏因此不再需要触发,类保留但不再被构造)。

**script↔判决的关联不再只靠字面量反查(qs-6yyk.25)**:`run_experiment` 现在把调用方脚本
自动写进 ledger 行的 `source_script`(`__main__.__file__`/`sys.argv[0]` 相对仓根解析,解不出
或不在仓内时为 `None`)——此前**没有任何一列**记录「这行是哪个脚本产出的」,反查只能靠
`exp_id`/`family` 字面量在 `research/**/*.py` 里 grep,一次清杂审计的 33 个脚本仅靠这条
脆弱链路才保住 attribution。段 B `finish_experiment` 新增可选形参 `source_script=`
(schema-tolerant,老行读 `NULL`);只有 `run_experiment` 自动填——直接调用 `finish_experiment`
的批跑路径(`alpha_queue.run_queue`)默认为 `None`,除非显式传入,因为「批跑的调用方脚本是
谁」不该由这个函数替调用方猜。一次性回填脚本见 `scripts/backfill_ledger_source_script.py`
(AST 匹配 `family`/`exp_id` 字面量,存量 449 行里 251 填上、36 歧义、162 未匹配)。

**评分区间恒入账(qs-qqk)**:`purged_embargo_split` 的测试折按设计只铺后半段,所以
**面板跨度 ≠ 评分跨度**(2004→2026 的面板,OOS 实为 2015→2026)。`run_experiment` 现在无条件
把 `oos_start` / `oos_end` / `oos_n_bars` 写进 ledger 行和 `detail["oos_coverage"]`;声明了
`target_events` 且切分没评到该事件时,`scoring_coverage_gate` FAIL → REJECT。做危机/顶部类
研究前的完整流程见 [验证方法论 §6.1](validation-methodology.md#61-qs-qqk)。

**折几何随结果携带(qs-shaj)**:`run_experiment` 现在把 `FoldStats` 挂在
`detail["folds"]` —— `spans`(每折 OOS 测试窗的首末日)/ `sharpes`(逐折年化 Sharpe)/
`worst_idx` / `n_folds`(**实际**切出的折数)/ `embargo`。此前结果里只有一条拼接好的
`oos_returns`,没有任何东西说得清一折从哪结束、下一折从哪开始,于是每个要出 per-fold /
worst-fold 报告的 pod 都**自己再切一遍折** —— 再切就得**再推一次 embargo**,而
`embargo = max(lookback, holding)` 是手写在各调用点上的。**十一处独立推导同一个量,五处推出了
不同的数**(podD 60 vs 20、podE 20 vs 5、podF/F2/L 30 vs 20)。

**这个分歧的准确含义(实测)**:`purged_embargo_split` 的 embargo 只作用于 train 一侧,test 折
位置只由 `n_folds` 与索引长度决定;而冻结路径(`reestimate="none"`,这十一个 pod 全在上面)的
`VectorEngine.oos_returns` **根本不消费 train**(信号算在 `bundle.loc[:test.max()]`)。800 根面板
实测:embargo 5/20/60/90 的 OOS 逐字节相同,lookback 5/20/60 的 Sharpe / 逐折 Sharpe / spans 全同。
所以错位是**标签错了,不是 purge 漏了**,今天两侧数字相等。它仍会咬人的两条通道:(1)**丢折**
—— embargo 变大掏空前几折 train,`purged_embargo_split` 直接丢弃(120 根索引实测:5 → 5 折、
60 → 4 折、90 → 2 折),按 60 重切而 harness 按 20 切的 pod,逐折清单与其收益的来源不再一一对应;
(2)**walk-forward 路径** —— `reestimate != "none"` 时 `reestimate_oos_returns` 确实在 train 上
`select_params` 拟合,那里的 embargo 是真 purge。缺陷因此是**漂移隐患本身**,而它喂的是
`worst_fold >= 0` 这条 PASS 硬条款。

折在段 A(`precompute_experiment`,embargo 被推导出来的那一处)用 `purged_embargo_split` 按引擎
拿到的同一组 `n_folds`/`embargo` 切,逐折 Sharpe 算在同一条**扣完融资费**的 OOS 序列上。**可比性
的边界**:`compute_metrics` 吃的是净值曲线,每折**首根**被差分吃掉,而那正是承担该折入场成本的
那根 —— 逐折 Sharpe 对入场成本比 headline 略宽松;保留此公式是因为它与各 pod 现有
`_per_fold_sharpe` 逐位相同,迁移不会静默改写已发表数字。两处刻意与 `compute_metrics` 不同:
观测不足 3 或零离散度报 `nan` 而不是 `0.0`(`0.0` 会被 worst-fold 闸读成「一个真实但平庸的折」,
排在真亏损折之前);无有限折时 `worst_idx = -1`,那是**带内哨兵不是下标**(Python 会当成最后一折)。
`reestimate != "none"` 时 `detail` 里还有 `param_drift.oos_sharpe`,那是**另一套口径**(费前、
不丢首根),两边 docstring 互指。**一处收紧**:`run_experiment` 现在对**非 `DatetimeIndex`** 的
`close` 索引硬拒(`TypeError`)——`pd.DatetimeIndex(RangeIndex(5))` 并不报错,它把 int 当纳秒纪元
造出五个 1970-01-01,而**读起来像数据的虚构比崩溃更坏**。错位主张的可执行形式在
`tests/probes/test_qs_shaj.py`(ADR-0012),pod 侧迁移与 podD/podE 失实申报的修正另票。

**年化换手恒入账(qs-igbe)**:`run_experiment` 把 `turnover_ann`(每根 bar 的 `sum|Δw|` 年化)写进
ledger 行。此前换手在 ledger / 报告 / tearsheet 里**全都没有被记录过**(只有 `trade_n_trades` 这类
成交统计),于是「**名义月频、实际日频**」的错位无处可查:一个声明 `holding=21` 的书,因为信号里的
逆波动权重每天重算,以 **23.9x** 年化换手运行、在 3bps 下付掉 **0.19 的 Sharpe**(毛 0.296 → 净
0.105)。**`holding=` 只告诉引擎多久「允许」换仓,它不会替你把权重钉住** —— 要真的钉住得在
`construct=` 里做。一个没有报出换手的 net Sharpe 是不可读的:读者分不清「信号弱」和「构造把边际
交易掉了」。同一个值也在 `res.detail["turnover_ann"]` —— 比较两种构造的调用方(如
`research/tradable_tsmom_true_monthly_e2e.py` 的 daily-drift vs true-monthly 两臂)必须能直接读到
各自实际交易了多少,而不是回头去查 ledger。**实测这个修复值多少**:可交易趋势书从换手 13.6x /
Sharpe +0.520 变成 3.2x / **+0.590**(Δ **+0.070**,两臂同数据,归因干净)。

**可选判决通知(2026-07-19, qs-1yp.23 / #431):**`run_experiment(..., notify=)` /
`promote(..., notify=)` 接受可选 `NotificationManager`(`build_notify_manager` 构造:
console / FileSink JSONL / webhook);判决后经 `experiment_verdict` / `promotion_verdict`
扇出,sink 失败只 WARN 不影响实验结果。默认 `None`,与 daily/decay 巡警通道分离。

**滚动重估 walk-forward(2026-07-20, qs-rp0):**`reestimate="rolling"` 时在每个 purged
训练窗内对 `param_grid` 重估、只交易随后 OOS 折并拼接;`once` 只在第一折训练窗拟合后冻结。
`detail["param_drift"]` 是逐折参数漂移曲线,并挂 WARN 级 `decay` 闸。默认
`reestimate="none"` 行为不变。

**`n_trials >= grid_size` 地板不再局限于 walk-forward(2026-07-21, qs-ctdi / #471):**PR #416
加的这条硬闸最初只在 `reestimate != "none"` 时触发——冻结信号路径(默认 `reestimate="none"`)
完全无闸,调用方可对一个从外部网格里挑出的 `signal_fn` 随意声明 `n_trials`。现在只要**声明了
`param_grid`**(无论 `reestimate` 是否为 `"none"`),该地板就生效:`n_trials` 必须不小于
`len(grid_combinations(param_grid))`,否则 `ValueError`。不声明 `param_grid` 的调用不受影响
(该场景结构上无法核实——harness 看不到调用方在别处试了多少次)。

**Overlay 净增益闸(2026-07-19, qs-oqi / #347;多重检验补丁 2026-07-21, qs-ctdi / #471):**当
`stack="overlay"` **且**传入 `benchmark=` 时,研究闸用 `overlay_net_gain_gate` 判
**ΔSharpe = Sharpe(策略) − Sharpe(裸基准)**(并记录 ΔMaxDD),**不再**用「相对零收益的 DSR」
冒充 overlay edge。不传 `benchmark=` 时存量 DSR 路径不变;`stack="alpha"` 时忽略
`benchmark=`。SignalFn 型基准走同一 engine/folds/fees,但**不**套 `MarketStructure.enforce`
(刻意保留裸基准)。ledger 可多写 `delta_sharpe` / `benchmark_sharpe` / `delta_max_dd`(schema
宽容)。**这不是「跳过多重检验」**:`overlay_net_gain_gate` 现在也接 `n_trials`/`trials_sr_std`
(`run_experiment` 总是把 alpha 栈会付的同一套累计值传进去),对 excess-over-benchmark
(策略 − 基准)收益流套用与 `deflated_sharpe_gate` 相同的 `expected_max_sharpe` /
`probabilistic_sharpe_ratio` 折扣;`dsr_prob` 因而从实际跑的那个闸(`deflated_sharpe` 或
`overlay_net_gain`)取值,不再对 overlay+benchmark 行写死 NaN。之前 overlay+benchmark 曾是完全
绕开多重检验的洞(见 [概念页](../concepts/multiple-testing.md) 与 qs-ctdi 修复说明)。

**Realized-beta 闸(2026-07-22, qs-d847):**v0.4 的头条教训——美元中性 ≠ beta 中性:qs-jms
三个候选都是等额多空(`declared_mode=TradeMode.LONG_SHORT`),但排序方式让空腿系统性偏高
beta,整本书带着 -0.27~-0.49 的实现 beta,负 Sharpe 100% 来自这段未对冲的做空 beta(判决
因此撤回重审,见 qs-5cu)。这条闸把「跑完实验手动查一遍实现 beta」的自觉约定变成机制:
`run_experiment` 现在对**每个**实验都算 `realized_beta_gate`——**因果滚动**(`rolling_beta`,
`shift(1)`,估计值只用到 t-1 为止的 `beta_window` 天窗口,绝不是全样本 OLS)对 EW 市场
(traded 全 universe 等权收益,与 `quant.experiment.market_neutral` / qs-jms/qs-5cu 诊断脚本
同一口径)的账本收益 beta。只在**横截面多空**(`weights` 超过一个标的 且
`weights_mode(weights) is TradeMode.LONG_SHORT`)时才有意义,否则报 `eligible=False` +
`NaN`(单标的择时没有"横截面市场"可言)。

**只 WARN,不进 blocking 闸**(与 `plateau_ratio`/`crowding_warn` 同一先例):当策略**声明**
market-neutral——`declared_mode=TradeMode.LONG_SHORT`(本仓约定:等额多空即隐含市场中性主张)
或非空 `hedge_cols`(PR #245 的期指对冲腿模式)——且 `|realized beta| > beta_threshold` 时
才 WARN。默认 `beta_threshold=0.15`:qs-jms 实测违规在 -0.27~-0.49,一个真正因果对冲的账本
(逐月按滚动 beta 估计值缩放多空腿,qs-5cu 的 Frazzini-Pedersen 式构造)残留噪音通常在 0.15
以内(见 `tests/experiment/test_realized_beta_gate.py`)——0.15 卡在"对冲噪音地板"之上、
"最小已知违规幅度(0.27)"之下,既不误报纯噪音也不放过真实未对冲暴露。`beta_window=126`
(约半年交易日):足够稳定的 beta 估计,又比研究脚本(`scout_gate_beta_neutral.py` 的
`BETA_WINDOW=252`,配 15 年样本)短,适配 `run_experiment` 较短的 purged-CV OOS 窗口。ledger
新增 schema 宽容列 `realized_beta` / `realized_beta_eligible`,历史 book 可回溯体检。纯增
字段 + WARN——不改变任何既有判决。

同理(qs-kuuy.6),`run_experiment` 现在对**每个**过闸实验强制产出标准化基准相对报告
`strategy_tearsheet`(见 [标准化策略报告](../changelog.md) #507):`res.detail["tearsheet"]`
带全字段(收益/风险/绝对风险调整/**基准相对 beta·alpha·IR·alpha_sharpe**/诚实 `n_trials·n_obs`),
基准复用 `realized_beta_gate` 用的**同一 EW-市场 proxy**(`close.pct_change().mean(axis=1)`;单标的
timing book 该均值即自身 buy-hold 回退),`n_trials` 取累计 DSR 计费的 `effective_trials`。同时把
`report_gate(ts)` 加进 `gates`——**WARN-only**(残差 alpha < 半个绝对 Sharpe 即 beta 主导 → WARN,
从不 FAIL),tearsheet 计算包在防御性 `try/except`,基准算不出的 book 形态优雅跳过、绝不 crash。纯增
字段 + WARN——不改变任何既有判决。

报告的数值字段还会**展平进 ledger 行**为 `ts_*` 列(`ts_beta` / `ts_alpha_ann` / `ts_information_ratio` /
`ts_alpha_sharpe` / `ts_var_95` / `ts_cvar_95` / `ts_beta_dominated` …,镜像 `risk_*`/`trade_*` 惯例,
schema-tolerant 老行读 NULL)。这是报告标准化的最后一块:**报告必须可查询、可排序**——否则 scoreboard
只能按绝对 Sharpe 排名,而那可能大半是市场 beta。按 **alpha** 排名从此是一次查询,不是手算。

**每个 Sharpe 都要说出自己的样本(qs-un46)**:这次展平的后果是一行里**并存两个 Sharpe**
——全样本的 `sharpe` 与只在基准重叠期上统计的 `ts_sharpe`——而此前**只有后者**带 `ts_n_obs`。
两个数看起来平级、实际口径不同,读一条 PASS 的人无从回答「这个 0.675 是哪个口径」。现在
`n_obs` 也随行落账。注意它是 `len(oos) - 1`:`compute_metrics` 走 equity 往返
(`(1+oos).cumprod()` 再 `pct_change().dropna()`)会掉第一根,而 DSR 闸拿的是原始 `oos`(N 根)。
这两个数**本就该被看见,而不是被抹平**——抹平要把四个模块的 Sharpe 实现(`metrics` 的
excess/raw-std、`gates`、`tearsheet` 内联后的第三个 N、`reconcile` 的 `ddof=0`)收敛成一个,
那是比加一列大得多的改动,仍然开着(探针 `tests/probes/test_qs_un46.py` 钉着它)。

**融资披露(qs-mrf2)**:标准报告还有两个**必填**字段 `net_exposure` / `financing_rate`
(→ ledger 列 `ts_net_exposure` / `ts_financing_rate` / `ts_financing_undisclosed`)。
`net_exposure` 由 `run_experiment` 从**实际 OOS 权重**量出(`quant.portfolio.allocation.net_exposure`
的均值),**不由调用方申报**;直接调 `strategy_tearsheet` 而不传则记 **NaN = 未披露**,同样报警——
**沉默不算「自融资」声明**。为什么要这一列:`compute_metrics` 的 `risk_free=0.0` 只对**自融资**
(净敞口≈0)账本成立,净敞口非零还按 0 计,等于白拿那部分资金的无风险利率;C7 FP-BAB 那条
weak-lead 就是拿 **+0.635 净多头**报 +4.88%/yr,而同信号美元+beta 双中性版本是 −0.06%/yr。
**融资现在是真费用,不再只是披露(2026-07-30, qs-be5w —— 这条推翻了上面那个决定,用户拍板)。**
原来的设计写着「harness 刻意不代收这笔融资费,收了会改动 DSR 闸所依据的 Sharpe 本身、静默移动全
账本历史判决」。那个顾虑是对的,但代价被量出来之后不成立了:`risk_parity` 以 **PASS / Sharpe
0.944** 躺在 ledger 里同时跑着 **+1.00 净敞口**,而它 94% 是市场 beta(`ts_beta` 0.939)、alpha 为负。
**实测收费后 0.944 → 0.69**(按 **2.35%/yr**,即它自己 2016–2026 计分窗内 UST3M 的真实均值,那十年
大半是零利率);它**仍然过闸**,`dsr_prob` 恰好 0.95,而 IR further 掉到 **−1.43**。**一条能吞掉
0.25 Sharpe 的检查不该是 WARN。**

> **一处更正**:本节最初写的是「按 4%/yr 扣完 0.507 < 门槛 0.678,**本该 REJECT**」。那是个基于
> **拍死 4%** 的预测,实测证否 —— 真实曲线在那个窗口只有 2.35%,它活下来了。**这正是利率必须时变
> 的理由:拍死的 4% 会错杀一个真实曲线不会杀的账本。**

所以 `run_experiment` 现在把融资扣进 OOS 收益,**在任何闸门打分之前**,于是每个闸读到的都是真正的
**超额 Sharpe**。「静默移动历史判决」那半顾虑用**显式重 gold** 处理:三处 golden/语义钉逐一更新并
各自写明理由,最能说明问题的是 golden e2e 的 **0.585771 → 0.357108** —— 一个没人觉得它加了杠杆的
long-only fixture,融资吃掉 **0.229 Sharpe**。那笔钱一直在花,只是从来没被记账。

* **利率**:`quant.data.macro.rates.short_rate_series` 读 `market_data/macro/UST3M.csv`(1990 起
  日度),**时变** —— 拍死 4% 在 2009 与 2023 各错约 400bp,而这笔费用大到那个误差本身就值好几个
  alpha。算术在 `quant.core.financing`(纯函数);拆成两半是因为 `core` import `data` 会让顶层包
  成环、`lint-imports` 拒绝,而它拒绝得对。
* **不需要豁免**:收费与净敞口成正比,美元中性账本按构造付近乎零。
* **逃生口仍在但会留痕**:`run_experiment(..., financing_rate=0.0)` —— **零不再是默认值,而是被写
  出来且被 ledger 记录的选择**(`financing_source="explicit"`)。旧的零是你不去想它就会得到的东西,
  这是全部区别。合法用途:受控对照(见 `tests/experiment/test_minute_cadence_gate_demo.py`)。
* **新 ledger 列**:`financing_rate` / `financing_drag_ann` / `financing_source`;
  `res.detail["financing"]` 同步带这四项。纯多头账本因此不再稳定 WARN —— 它现在**付钱**。
* **按腿记 carry(qs-kuuy.9)**:「单一利率 × 净敞口」把每条腿都当成按短端利率融资的**价格**序列,
  混合宇宙里必然错。`run_experiment(..., carry=CarryConvention(legs, credit, sources))` 让每条腿按
  自己的类别记:`equity_price`(付融资、收股息)/ `total_return`(付融资)/ `commodity_spot`
  (付融资、收 `TR − spot`)/ `excess_return`(都不记)/ `fx_spot`(不付融资、记利差)/ `price`
  (旧口径,未声明的腿默认如此)。按日历时间(ACT/365.25)计息;缺测的信用记零并报覆盖率,不插补。
  INDX 各腿的现成构造:`quant.data.index_carry.indx_carry_convention`。新 ledger 列
  `carry_convention`(`net_exposure` | `per_leg`)/ `carry_credit_ann` / `carry_legs`(每腿 JSON),
  `financing_drag_ann` 是**扣掉信用后的净值**。`carry=None` 与旧收费逐字节一致。

`ExperimentResult(exp_id, verdict, sharpe, gates, detail)`:`verdict` 是 `"PASS"`/`"REJECT"`(任何 blocking 闸门 FAIL → REJECT);`gates` 是 `list[GateResult]`。

内部流程(每个回测都必过这条关卡链):

![run-experiment-flow](../diagrams/run-experiment-flow.drawio)

命名 `market=` 时,上图「组装信号」这一步会因果地施加该市场的结构约束(A股 T+1 / ±涨跌停 / 无做空;US/crypto/FX 为 no-op),而 `trade_mode` 闸判的是**约束前**的意图方向:

![market-structure-enforce](../diagrams/market-structure-enforce.drawio)

> **约束会"压低表现"是 feature 不是 bug**(2026-07-03 澄清):`MarketStructure` 不是事后剔除非法成交的过滤器,而是因果地修正持仓路径——涨停日买不进就是买不进。所以加约束后数字下降,只说明**不加约束的数字本来就是假的**。设计期和评估期两层都要:设计期读 `MarketStructure.supports()` / 市场 yaml,不浪费搜索预算(`trade_mode` 闸的 "sense it up front" 就是这个思路——禁空市场的 L/S 开跑前就 FAIL),主动避开依赖涨停日建仓、当日回转的信号形式;评估期的 `construct=` 是兜底,保证漏想的约束不会漏算。

> **`construct=` 不是 market 的槽位**(qs-e1nu.2):强制曾经只在 `market is not None and construct is None` 时施加(冻结分支与 walk-forward 重估分支**各一份**),于是传任何自定义 construct——哪怕恒等——都会静默关掉 A 股禁做空/涨跌停,而 ledger 行照旧写着 `market=cn.stock`,`trade_mode` 闸读的又是强制前的 intended 簿,两边都不会报。现在 `quant.core.market_structure.compose_constructs` 把它变成一条链:调用者的钩子在前、市场物理**永远**在最后,申报的 `hedge_cols` 仍豁免(语义搬到 `MarketStructure.as_construct(hedge_cols=)`)。`construct=` 因此可以直接收一个 `Sequence[ConstructFn]`,不必手写嵌套。可执行形式在 `tests/probes/test_qs_e1nu_2.py`。

## `quant.experiment.gates`

```python
GateResult(name, severity, message, detail)              # 住在 quant.core.audit(qs-5aq);gates / data.quality re-export
truncation_invariance_gate(signal_fn, bundle, *, truncate=20, tol=1e-9, holding=1)
    # blocking:抓前瞻(对 dict bundle 截断重算)。qs-owbg(2026-07-21):holding>1 时按
    # [truncate, truncate+holding) 扫一整个再平衡周期的截断边界,任一边界命中即 FAIL——
    # 单一固定边界对月频再平衡+ffill 的组合按日历相位撞运气(审计复现仅 ~1/holding 命中率),
    # 扫描后与相位无关。holding=1(默认)字节级不变。
data_quality_gate(close, *, max_abs_return=1.0)          # blocking:单日 |return|>100%(价格翻倍)判残留腐坏
deflated_sharpe_gate(returns, n_trials, *, min_prob=0.95, periods_per_year=252,
                     trials_sr_std=None)                # blocking;trials_sr_std 来自 family_history
trade_mode_gate(weights, market, *, declared=None, hedge_cols=(), tol=1e-9)
    # blocking:约束前的意图方向是否合市场(禁空市场的 L/S 开跑前就 FAIL);market 是 MarketStructure
overlay_net_gain_gate(returns, benchmark_returns, *, min_delta_sharpe=0.0, periods_per_year=252,
                      n_trials=None, min_prob=0.95, trials_sr_std=None)   # overlay+benchmark 的研究闸
tail_gain_gate(strategy_returns, benchmark_returns, exposure, *, n_trials=1, min_prob=0.95,
               n_draws=1000, seed=0)   # overlay_claim="tail" 时代替 ΔSharpe 判尾部(qs-32gd)
crowding_warn(family_tag, *, root, threshold=5)          # advisory:家族拥挤
scoring_coverage_gate(oos_index, *, target_events, data_index=None, min_scored_bars=1)
    # 声明式 blocking(qs-qqk):危机/顶部类研究声明目标事件,守卫验证它确实落在 OOS 半区。
    # 未评到 → FAIL,并区分 "train half"(数据在、切分没测到 → 改切面板)与 "outside panel"
    # (数据不在)。不声明 target_events = 显式 OK,但 detail 里的 oos_start/oos_end 照记。
realized_beta_gate(oos_returns, market_returns, weights, *,
                    window=126, threshold=0.15, declared_mode=None, hedge_cols=())
    # advisory(qs-d847):横截面 L/S 因果滚动实现 beta——weights_mode(weights)!=LONG_SHORT
    # 或单标的时 eligible=False(报 NaN,不 WARN);declared_mode=LONG_SHORT 或非空
    # hedge_cols(声明市场中性)且 |beta|>threshold 才 WARN,从不 FAIL。见上文详述。
borrow_availability_gate(weights, shortable, *, min_covered_share=0.95)
    # blocking(qs-e0dc):空头腿在每根 bar 上真的借得到券吗。`MarketStructure` 早就能答
    # 「这个市场可不可以做空」,其 short_requires_borrow 甚至点明了机制(要从别人那里借入
    # 标的),但没有任何东西验证借入存在 —— book 可以在根本填不上的腿上被打分。
    # `shortable` = PIT(date × code)可借掩码;A 股用 quant.data.cn_ashare.cn_shortable_panel
    # (jqdata margin 轴 kind=='sec' 融券标的;kind=='cash' 是融资买入名单,是另一种权限)。
    # 覆盖率按**空头 gross 加权**而非按只数计:一个大的不可借头寸后面跟一串小的可借头寸,
    # 不该读成「基本没问题」。缺失/NaN 一律算不可借(未知的 locate 不是获批的 locate),
    # 数据拉取不全失败关闭。detail 里报 covered_share 与 covered_share_by_year ——
    # 只报均值会把「早期结构性不可能」读成「一直勉强」。无空头敞口的 book 平凡通过。
    # 依据:2026-08 复核外部 A 股多空模型,52.5% 空头持仓在持有当月不在名单内
    # (2018 覆盖 27% / 2025 65%),仅此一项即把 Sharpe 2.04 压到 1.12。
report_gate(tearsheet)                                   # advisory(qs-kuuy.6):strategy_tearsheet
    # 的 report_beta_dominated——残差 alpha < 半个绝对 Sharpe(beta 主导)→ WARN,从不 FAIL。
    # run_experiment 对每个实验强制算 tearsheet(基准=EW 市场),挂 detail["tearsheet"]。见上文。
financing_gate(tearsheet)                                # advisory(qs-mrf2):financing_disclosure
    # ——净敞口 |Σw|>0.05 却按 financing_rate=0 报比率(Sharpe 不是超额 Sharpe),或净敞口
    # 根本没披露(NaN)→ WARN,从不 FAIL。见下文。
```

## `quant.experiment.stats`

```python
# `periods_per_year` 必须是**调用方 bar 的日历**:统计量建立在每根 bar 的 Sharpe 上,年化与
# 反年化必须同一把尺。传错会把 z 重缩放 √(ppy_真/ppy_用),闸门不是变松变紧而是**失去校准**
# ——历史上这里硬编码 252,于是 1min(ppy≈98280)把真 P=0.56 报成 0.999(qs-jniu)。
probabilistic_sharpe_ratio(sr, n_obs, sr_benchmark=0.0, skew=0.0, kurt=3.0,
                           *, periods_per_year=252.0) -> float
expected_max_sharpe(n_trials, trials_sr_std) -> float
# Lo(2002)序列相关修正的年化(naive √q 假设 iid;正自相关→真年化 Sharpe 更低):
sharpe_annualization_factor(returns, q) -> float   # η(q)=q/√(q+2Σ(q-k)ρ_k);iid→√q
lo_annualized_sharpe(returns, q) -> float          # 周期 Sharpe × η(q)
# 反推门槛三条腿(固定两轴解第三轴):
breakeven_sharpe(n_trials, n_obs, *, min_prob=0.95, periods_per_year=252) -> float   # 解 Sharpe(不可达→inf)
max_trials(sr, n_obs, *, min_prob=0.95, periods_per_year=252, cap=100000) -> int     # 解 N
# 解 T:两个不同的答案,别混用 ——
minimum_gate_length(n_trials, sr, *, min_prob=0.95, periods_per_year=252,
                    skew=0.0, kurt=3.0, max_years=500.0) -> float   # 本仓闸门的精确反解(观测数)
minimum_backtest_length(n_trials, sr, *, periods_per_year=1.0) -> float   # 2014 论文经验闭式(年)
# minBTL 假定 trial 离散度=1 且从不计算 PSR,把本仓闸门的真实要求**低估 2.4×(386 trials)到
# 17×(1 trial)**;要问「我们这道闸会不会认」用 minimum_gate_length。后者解的是不动点而非公式:
# expected-max benchmark 由 √(ppy/n_obs) 构成,所以加长记录同时降门槛并锐化估计——加长样本买两次
# 证据。它给的是「最小够用整数根数」(这么多根过闸、少一根不过),整数二分求解。
# PSR 的样本长度反演(单策略对基准显著需多少观测,考虑 skew/kurt;≠ minBTL 的多重检验角度):
minimum_track_record_length(sr, sr_benchmark=0.0, *, prob=0.95, skew=0.0, kurt=3.0,
                            periods_per_year=252.0) -> float
# 一站式诚实总报告(把上面这些跑成一个判决):
honesty_report(returns, *, n_trials=1, periods_per_year=252, prob=0.95) -> HonestyReport
# HonestyReport(n_obs, observed_years, naive_sharpe, lo_sharpe, psr, required_years,
#               haircut_ratio, surviving_sharpe, significant)
# Harvey-Liu 逐检验 Bonferroni 折价(非线性):
haircut_sharpe(observed_sr, n_obs, n_tests, *, periods_per_year=252) -> HaircutResult
# HaircutResult(haircut_sharpe, haircut_ratio, adjusted_pvalue, adjusted_tstat)
```

## `quant.experiment.capacity`(容量 / 换手 / 衰减 — F4)

DSR/PBO 只答"edge 统计上真不真";一个资本配置者还会问三件事——**换手**(效率随换手下降而超线性上升)、**容量**(能装多少钱才被自身冲击吃掉边际,"$0.8@$5B 胜过 $1.5@$100M")、**衰减**(OOS 里 edge 在不在褪色,alpha-zoo 的"衰减检验是最后一闸")。高夏普但小容量、快衰减的信号,不该越级压过又稳又能装的。

```python
from quant.experiment import annual_turnover, capacity_usd, sharpe_decay, decay_gate

annual_turnover(weights, *, periods_per_year=252) -> float
#   年化单边换手 = 每期 0.5·Σ|Δw| 的均值 × ppy(恒定 book=0,每期全换≈1.0/期)。

capacity_usd(weights, adv, *, participation=0.10) -> float
#   最大 NAV,使每只票每期成交额 NAV·|Δw| ≤ participation×ADV;受"最细的那只票"约束。

sharpe_decay(returns, *, periods_per_year=252, min_ratio=0.5) -> dict
#   {first_half_sharpe, second_half_sharpe, decay_ratio, is_decaying};前半为正、后半不足其 min_ratio → is_decaying。

decay_gate(returns, *, min_ratio=0.5, blocking=False, periods_per_year=252) -> GateResult
#   OOS 衰减闸:默认 advisory(WARN),blocking=True 时 FAIL;和 DSR/PBO 并列在漏斗里。

deployability_metrics(weights, bundle, *, periods_per_year=252) -> dict
#   把上面几个打包:{annual_turnover, decay{...}} 恒有;bundle 带 volume 时加 capacity_usd。
#   已接进 promote():每个 PromotionResult 带一个 deployability 字段(见下)。
```

这几个指标让 promotion 排序从"只看夏普"升级为"**容量 × 净 edge × 不衰减**"。**已 rollout**:`promote()` 对每个候选调 `deployability_metrics`,把结果挂在 `PromotionResult.deployability` 上;也可从 CLI 一把跑 `quant factor-report`(见 [因子风险模型](factor-risk-model.md))。见 `tests/risk/test_capacity.py` / `tests/experiment/test_promotion.py`。

**CIO 资本层**(票 `qs-1yp.9`):F4 `capacity_usd` 也可作为 **上界** 进入
`allocate(..., capacity_usd=, firm_nav=)` / `gate_book(...)`——按 `capacity/firm_nav` 缩放
pod 权重并瀑布重分, **不作杀闸**(缺省不传则与旧路径兼容)。见
[Pod book](../architecture/citadel-pod-book.md) · `tests/portfolio/test_allocation_capacity.py`。

## `quant.experiment.splits`

```python
# purged_embargo_split 的 SoT 在 quant.core.research(研究契约);此处 re-export。
purged_embargo_split(index, *, n_folds=5, embargo) -> list[tuple[DatetimeIndex, DatetimeIndex]]
# 扩张窗口 + 每个测试段前留 embargo 禁运间隔(防特征跨界偷看)
combinatorial_purged_split(index, *, n_groups=6, n_test_groups=2, embargo) -> list[CombinatorialSplit]
# CPCV(AFML ch.12):C(N,k) 切分,把 OOS 变成 C(N-1,k-1) 条路径分布
# CombinatorialSplit(train, test, test_groups)
n_backtest_paths(n_groups, n_test_groups) -> int   # = C(N-1, k-1),CPCV 重建的路径数
reconstruct_cpcv_paths(index, splits, oos_by_split) -> list[pd.Series]
# 把每个切分的 OOS 片段拼回 C(N-1,k-1) 条全样本路径(每条覆盖全样本一次)→ 指标分布喂 PBO/DSR
```

## `quant.experiment.ledger`

```python
# root: LedgerRoot | Path | str —— LedgerRoot.canonical()($QUANT_LEDGER,默认 ~/.quant/ledger,ADR-0009)
# 或 LedgerRoot.scratch(path);裸 Path 一律按 scratch 处理。仓内只有派生镜像
# research/ledger_snapshot.parquet(scripts/refresh_ledger_mirror.py 刷新),research/ledger/ 已 gitignore。
record(row: dict, *, root) -> Path             # 写 root/<exp_id>.parquet(一条一文件)
load_ledger(root, *, tolerate_unreadable=False) -> DataFrame   # 目录或快照 parquet;默认读坏文件即抛

family_history(root, family, *, exclude_exp_id=None) -> (prior_trials, realized_sr_std)
#   累计 DSR 的输入端:该方向历史累计试验数 + 历史 Sharpe 的实测离散度(≥3 次才给,否则 None)。
#   计费(_cumulative_trials):写入时已吞并整个别名并集的行(n_trials_effective_scope==
#   "family-union")取 max;未并集的各别名 lineage 独立累积,必须逐 spelling 求和后相加
#   (lineage 内有 n_trials_effective 取 max,否则 sum 局部 n_trials)——跨 lineage 取 max
#   会永久放过较小 lineage 的多重检验计费(qs-dgj 审计修复)。结果 = max(并集计费, lineage 之和)。
#   run_experiment 默认调它:effective_n = 本次 + 历史;use_ledger_trials=False 关闭。
#   sweep() 开跑前取一次 prior,整格统一计 grid+prior(格内不逐点重复计费)。
#   scoreboard 新增 cum_trials + dsr_prob 列。见 docs/concepts/multiple-testing.md。
```

## `quant.experiment.tracking`

```python
TrackingSink(Protocol).record_run(row, *, artifacts=None) -> None   # 派生投影出口
NullTrackingSink                                # 默认:no-op(判决权威仍是 ledger)
MlflowTrackingSink / WandbTrackingSink          # 懒导入薄适配(optional extra,主 env 不装)
tracking_sink(backend=None) -> TrackingSink     # 按 Settings.tracking_backend∈{null,mlflow,wandb}
emit_tracking(row, *, artifacts=None, sink=None) -> None   # fire-once,失败吞掉并 log
#   ADR-0004 sidecar:ledger parquet = 写模型 SoT,MLflow/W&B 只是派生投影,verdict 权威不迁。
#   run_experiment 在 ledger.record 成功之后调 emit_tracking 一次;dead sidecar 绝不阻断研究闸。
```

## `quant.data.artifacts`

```python
clean_panel(close, *, hard_return=1.0, max_hard_per_ticker=2, max_abs_return=0.5, reversal_tol=0.5,
            volume=None, real_volume_spike=3.0, volume_window=60) -> (DataFrame, int, list[str])  # 清洗后的面板 + 修正单元格数 + 受影响标的
build_artifact(close, *, name, root, extra=None) -> dict   # 清洗 + 内容哈希 + 写 manifest
load_artifact(name, version, *, root) -> DataFrame
```

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [0 · 研究总览](../quant/index.md) · [能力速查](capabilities.md) |
| 下游 | [跑一个实验](../guides/run-an-experiment.md) · [API reference](api.md) |
| 同域 | [实验框架](experiment-framework.md) · [策略家族图谱](strategy-families.md) |
| concepts | [为什么回测会撒谎](../concepts/why-backtests-lie.md) · [多重检验](../concepts/multiple-testing.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [验证方法论](validation-methodology.md) · [公开 alpha 库](public-alpha-libraries.md)
- **源码:** [`experiment/harness.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/experiment/harness.py)
