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
