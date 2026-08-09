## 2026-08-09 · BootClearance:开机对账从「有人记得调」变成「不调就构造不出引擎」(qs-e1nu.1,[#649](https://github.com/ChiChasesCheese/Quant-Stroller/pull/649))

- **修复**:`require_aligned_boot`(重启后发第一单前拉 venue 真实持仓/挂单与本地 `TradeDB`
  对账、漂移即 HALT 的那道闸)**生产调用者为 0**,而 `LiveEngine.tick` 没有任何 boot gate ——
  一道正确、被 19 条测试钉着、但从来没有跑在生产路径上的守卫。修法是**类型,不是规矩**:
  `require_aligned_boot()` 现在铸造一枚 `BootClearance`,`LiveEngine` 把它设成**无默认值的
  kw-only 必填字段**,「没对过账的引擎」从此不是一个能构造出来的状态。探针
  `tests/probes/test_qs_e1nu_1.py` 记录了这条主张(立票时红),现已转绿并留作常绿回归守卫。
- **变更**:闸的签名从单个 `BaseBroker` 收成 `BrokerRouter`(引擎是通过 router 交易的,只清一个
  broker 等于清错了东西)。聚合按 **union** 而非逐 broker:本地账本跨所有 venue,一次只 diff
  一个 venue 会把其它 venue 的在途单误判成 `missing_venue_orders` —— 在一本完全对齐的账上
  凭空造出漂移并 fail-closed。单 broker 时新旧路径逐位一致,由
  `tests/execution/test_boot_reconcile.py` 重放 `tests/broker` 既有录制的 Alpaca/ccxt 载荷钉住。
  `reconcile_boot`(单 venue 原语)保留;新增 `reconcile_boot_router`。
- **新增**:`BootClearance.for_simulated_venue(reason)` —— 唯一的合法旁路,给「venue 是自己三行前
  new 出来的进程内 `PaperBroker`」那些驱动(`papertrack.track._replay` / `daily.book_engine`,
  两者都对非 paper broker 硬拒)。刻意**不是** `Optional[BootClearance]`:可选字段会让「未对账」
  重新变成安静的默认值,而具名构造器强迫每次豁免写下理由、且全部可 grep。
- **新增**:铸造能力落在 import-linter `protected` 模块 `quant.execution._boot_seal`
  (契约 `protect-boot-seal`,照抄 `_battery_seal` 的纪律),符号级 `from boot_reconcile import _SEAL`
  由 `tests/architecture/test_import_linter_contract.py` 的 AST 闸挡住 —— 该闸同时被参数化,
  新增一枚封印只是往 `SEALS` 加一行,不会被漏掉。**已知限制**(评审发现,写进模块 docstring
  并由 `test_replace_can_upgrade_an_exemption_to_a_forged_clearance_known_limit` 钉住):
  `dataclasses.replace` 会把真封印原样带过,因此能把一枚豁免改写成 `reconciled is True`
  的伪币,且全程不 import 封印、两道闸都看不见。今天无活体利用(src 里没人读
  `.reconciled`/`.venue_snapshot`),但 qs-e1nu.8 接真 venue 后自然会写的
  `assert clearance.reconciled` 会让它变成真旁路 —— 彻底修法(per-mint nonce,读时校验)
  随那张票落地。
- **接线**:`scheduler/flows/daily._run_book_path` 在有 `trade_db_path`(唯一有持久化本地状态的
  生产路径)时走**真闸**,clearance 经 `place_book_orders` → `rebalance_book` 下传;
  papertrack replay / `book_engine` / `place_paper_orders` 用具名豁免。术语进 `CONTEXT.md`。
