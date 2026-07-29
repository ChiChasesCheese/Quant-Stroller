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
