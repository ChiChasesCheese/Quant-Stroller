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
