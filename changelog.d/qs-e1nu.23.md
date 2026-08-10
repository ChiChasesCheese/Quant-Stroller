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
