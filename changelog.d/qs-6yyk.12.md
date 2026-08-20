## 2026-08-18 · 17 个已 REJECT 的 pod 因子模块迁出 src/quant/alpha(qs-6yyk.12,#698)

- **变更**:`cn_lockup_supply`/`cn_futures_member`/`cn_call_auction`/
  `earnings_preannouncement{,_v2,_tail}`/`billboard_flow`/`margin_flow`/
  `shareholder_count`/`index_reconstitution`/`fundamental_events`/
  `overnight_execution`/`net_share_issuance`/`ipo_event`/`directional_change`/
  `intraday`/`expiry_calendar`(~3.7k LOC)从 `src/quant/alpha` 迁到
  `research/pods/<pod>/`(无单一 pod 归属的落 `research/pods/_shared/`)。审计
  A1(AST 入向普查)确认这 17 个模块在 `src` 里零消费者——唯一的消费方是各自
  pod 的 `eval.py` 和它们自己的 tests,且每一个都已在 ledger /
  `research/pods/BATCH_REPORT.md` 判过 REJECT。纯代码搬家,无因子逻辑/成本
  模型/闸门改动;未用旋钮 `cn_lockup_supply.LOCKED_COLS` 顺手删除;
  `.importlinter` 里 `quant.alpha.margin_flow -> quant.risk.neutralize` 的
  ignore 因边已不存在而移除(`lint-imports` 报 unused-ignore)。3.3k LOC 专属
  tests 按惯例删除(research 代码不测试),`tests/probes/test_qs_e1nu_7.py`
  改指向而非削弱。**`orthogonalize.py` 留在 `src/quant/alpha`**(用户
  2026-08-18 判据收窄:静态「零 importer」≠ 没用,收缩只准删
  RETIRED/OUTDATED/DUPLICATE,不是通用工具箱函数——`gram_schmidt_orthogonalize`/
  `symmetric_orthogonalize` 不是某个 REJECT 因子的私有实现,`alpha/__init__.py`
  的再导出保留不变);`research/pods/podF2_preannounce_neutral/
  earnings_preannouncement_v2.py` 照常 `from quant.alpha.orthogonalize import
  gram_schmidt_orthogonalize`。详见 PR #698。
