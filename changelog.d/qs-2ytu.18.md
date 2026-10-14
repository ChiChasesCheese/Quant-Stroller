## 2026-10-14 · 整本书引擎每次再平衡只用一个 NAV 定仓(qs-2ytu.18,#755)

- **修复(qs-2ytu.18)**:`BookNautilusEngine`(`book_e2e` 执行闸)的 `_BookReplay.on_bar` 此前
  **每根 bar** 重算 `nav = cash + Σ pos × last_close`;Nautilus 把同一时间戳的各标的 bar 逐个送达,
  于是尚未到 bar 的标的按**上一根**收盘价估值、先定仓标的的手续费也已计入 —— 同一次再平衡里每个
  名字用的是不同的 NAV,在低价多名的书上每一次整手取整翻转都变成一笔多余订单。现在每个再平衡时间戳
  只在其第一根 bar、任何订单之前**冻结一个 NAV**,用该时刻所有名字的收盘价(缺 bar 的向前填充)
  估值 —— 与收盘成交孪生 `share_ledger` 的逐行 NAV 一致,无前视。**影响**:podAA(#745)cheap500
  B0 的 Nautilus 订单数比孪生多 11.7%、min-fee drag 差 15.1 bps/yr(P3 失败)即来自此;复测见
  `research/pods/podAF_b0_order_count/`。所有低价宽书的 `book_e2e` 订单数 / 费用数字需按新引擎复核。
  探针 `tests/probes/test_qs_2ytu_18.py` 在 main 上红(订单数差 5.7%),修复后逐笔一致 → 摘掉
  xfail,转为回归守卫;`TestOrderRuleEngineAgreement` 的订单数容差由 ±1 收紧为相等。
