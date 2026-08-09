## 2026-08-09 · 记分板投影诚实性:未申报的 arm 不再冒名榜首(qs-e1nu.23,[#662](https://github.com/ChiChasesCheese/Quant-Stroller/pull/662))

qs-hbo7(#650)的诚实重判在**投影侧**留了三条尾巴。共同点是**日志是对的,读法是宽松的**——
所以修的全是读模型,`src/quant/experiment/ledger.py` 之外一行 src 未动。按 ADR-0012 探针先行:
先提交红版(4 条 strict xfail 全红 + 5 条阳性对照绿),再修,主张转绿后摘除 xfail 成为回归守卫。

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
  `deployable`)按未申报呈现:`verdict` 读作 `UNDECLARED`,`sharpe` 空。新增 `arm` 列,读者一眼看得见
  榜首那一行到底是不是申报过的候选。`n_pass` 计数(`cli.py` / `web/routers/scoreboard.py` /
  `report.py`)读的都是这个投影,所以自动跟着诚实,无需改动。
- **`load_ledger` 的并发读容错。** ADR-0004 买的是无锁并行写,代价付在读侧:三个脚本同时追加主账时
  duckdb 抛过 `TProtocolException`(事后串行重读干净、无文件损坏)。现在整目录读**重试**三次(竞态会
  自己消解),仍失败才降级为逐文件读——一个读不动的文件不许把整段历史读瞎——每个被丢掉的文件在
  `LedgerReadDegraded` 警告里**点名**。**跳过可以,静默不行**:少读一行 = 少收一次 trial 费,而少收是
  唯一不许悄悄发生的方向(`family_history` 的契约)。如实说明:`record()` 的临时文件是
  `.{exp_id}.{pid}.tmp`,不匹配 `*.parquet`,所以生产那个异常不是读到半写 parquet,而是 duckdb 对
  churn 中目录做 listing 的竞态;测试用截断文件覆盖的是**同一条容错路径**,不声称复现了那个异常。

**动投影不动日志(ADR-0004)**:append-only 日志一行未改,`UNDECLARED` 永不写回 parquet,
`family_history` / `_cumulative_trials` 一个字未动 —— 被降级的行照旧全额计费,搜索真的发生过,
免它的费才是宽松方向。主账里那两行 oracle 的**物理**去留(retire vs 留档标注)是 owner 对日志的决策,
不在本票;投影只负责不呈现。

**验证**(同一份数据,origin/main 投影 vs 本票投影):canonical 主账 478 行 / 143 族,
**PASS 7 → 4**(消失的三行:`top_overlay_rig` 1.010 oracle、`top_cn_issuance` 0.494 对照臂、
`macro_vol_target` 0.785),family 数 143 → 143 一族不少;**`sum(cum_trials)` 13758 → 13758、
`sum(n_runs)` 478 → 478 逐位不变**。榜首位移仅 1 例且判决不变(`xs_momentum` 0.531 → 0.287,
两端都是 REJECT)。overlay 段新的第一名是申报过的 `vrp_multihorizon_realvol` 0.987 REJECT。
git 镜像 `research/ledger_snapshot.parquet` 上 PASS 7 → 3(它比主账旧,三个 `top_*` 姊妹族的 arm
申报还没同步进镜像)。全量 `uv run pytest` 绿,`mypy src` 无 issue。
