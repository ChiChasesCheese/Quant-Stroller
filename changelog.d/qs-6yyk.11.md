## 2026-08-16 · research/ 清杂:删 10 零引用脚本 + 归档 20 + logs/ 收编 + import 可解析闸(qs-6yyk.11,#685)

- **删除**:`research/` 根下 10 个全仓 `rg -w` 零命中、无 sibling 产物、无 ledger family/exp_id
  字面量的脚本(pm_probe_{favorite,reversal,sweep}、zz1000_positions、dryrun_us_momentum、
  xsource_funding_reconcile、causal_audit_demo、risk_gateway_demo、xs_exit_overlay_probe、
  scoreboard_e2e,1,324 LOC)+ 5 个 alpha-jungle 中间产物 `aj_*.json` +
  `worktree_ledger_leftovers_20260704.tar.gz`(227 个 worktree ledger 里 10 条孤儿判决
  xs_momentum_sweep_0..5 / sizing_raw / sizing_capped / report_e2e / full_report_e2e 先经
  `promote_scratch` 进 canonical、并入 `research/ledger_snapshot.parquet`(449→459)再删)。
- **归档**:20 个已出判决、无活跃消费者的 e2e/probe/demo → `research/archive/`
  (`research/README.md` 登记纪律:只进不改,零引用且无判决的直接删)。
- **变更**:`research/logs/` 从「README 说不提交、git 跟踪 21 个」收编为 `.gitignore`
  整体忽略 + `logs/README.md` 白名单(7 份被 research-log / tests 点名的收据);8 个出处
  脚本(`adhoc_measure_*` = `cost_profiles.csv` 出处、qs-3jxz 时间戳探针、baseline 重建)上提
  到 `research/probes/`,`src/quant/core/cost_model.py` / `data/quality.py` /
  `data/sources/{ccxt_src,eodhd_intraday_src}.py` 与 4 个 tests 的 docstring 路径同步。
- **新增闸**:`tests/architecture/test_research_imports_resolve.py` 纯静态(ast)检查
  `research/**/*.py` 的每个 `quant.*` import 都能对上 `src/quant` 的模块与顶层名
  (267 脚本全过;阳性对照证明检测器会响)。探针 `tests/probes/test_qs_6yyk_11.py`
  钉住终态(先红 7/8 → 后绿 8/8)。
