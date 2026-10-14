## 2026-10-13 · 执行闸整本书引擎不再在单根 bar 上拒掉第 100 笔之后的订单(qs-m7rp,#745)

- **修复(qs-m7rp)**:`BookNautilusEngine`(`book_e2e` 执行闸)此前用 Nautilus 默认
  `RiskEngine`,`max_order_submit_rate=100/00:00:01`;一本书一次再平衡的全部订单都在同一根 bar
  上提交,于是第 101 笔起一律 `Exceeded MAX_ORDER_SUBMIT_RATE` 被拒(只在 `skipped` 记
  `reason="denied"`)。现在只把下单速率上限抬到 `book_engine.BOOK_ORDER_SUBMIT_RATE`
  (`1000000/00:00:01`),事前检查(不 `bypass`)与名义金额上限(仍不设)不变。**影响**:
  所有宽于 100 名的 `book_e2e` 数字此前测的是一本表达不了自己目标的书 —— podAA(#745)
  cheap500 B0 被拒 28,389 单、zz1000 sleeve B0 被拒 3,756 单;podI2(#729)、podS(#732)
  的 e2e 数字同样受影响,需复核。探针 `tests/probes/test_qs_m7rp.py` XPASS → 摘掉 xfail,
  转为回归守卫(300 名单 bar 建仓全成交、0 拒单;阳性对照 50 名保留)。
