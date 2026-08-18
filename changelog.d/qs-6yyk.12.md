## 2026-08-18 · 18 个已 REJECT 的 pod 因子模块迁出 src/quant/alpha(qs-6yyk.12,#698)

- **变更**:`cn_lockup_supply`/`cn_futures_member`/`cn_call_auction`/
  `earnings_preannouncement{,_v2,_tail}`/`billboard_flow`/`margin_flow`/
  `shareholder_count`/`index_reconstitution`/`fundamental_events`/
  `overnight_execution`/`net_share_issuance`/`ipo_event`/`directional_change`/
  `intraday`/`expiry_calendar`/`orthogonalize`(~3.7k LOC)从 `src/quant/alpha`
  迁到 `research/pods/<pod>/`(无单一 pod 归属的落 `research/pods/_shared/`,
  `orthogonalize` 落 `research/`)。审计 A1(AST 入向普查)确认这 18 个模块在
  `src` 里零消费者——唯一的消费方是各自 pod 的 `eval.py` 和它们自己的
  tests,且每一个都已在 ledger / `research/pods/BATCH_REPORT.md` 判过
  REJECT。纯代码搬家,无因子逻辑/成本模型/闸门改动;`alpha/__init__.py`
  的 `orthogonalize` 再导出随之收回(`__all__` -2);未用旋钮
  `cn_lockup_supply.LOCKED_COLS` 顺手删除;`.importlinter` 里
  `quant.alpha.margin_flow -> quant.risk.neutralize` 的 ignore 因边已不
  存在而移除(`lint-imports` 报 unused-ignore)。3.3k LOC 专属 tests 按惯例
  删除(research 代码不测试),`tests/probes/test_qs_e1nu_7.py` 改指向而非
  削弱。详见 PR #698。
