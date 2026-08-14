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
