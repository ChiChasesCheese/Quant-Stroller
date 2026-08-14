## 2026-08-13 · PaperBroker 反手保留旧 avg_price,给新腿贴上 venue 从没报过的价(qs-7hjy,[#672](https://github.com/ChiChasesCheese/Quant-Stroller/pull/672))

- **修复**:`PaperBroker._upsert_position` 只按**符号**分支 —— `if existing.qty * qty_delta < 0:
  avg = existing.avg_price  # shrinking`。注释说的减仓确实**对**(幸存腿的成本基础不变),
  但同一个条件对**反手**也为真,而反手时旧腿已被平掉、新腿按成交价开出。实测(`slippage_bps=0`):
  开多 100 @10 → 卖 150 @20 得到 `qty=-50 avg_price=10.0`(应为 20.0);空 100 @10 → 买 250 @5
  得到 `avg_price=10.0`(应为 5.0)。判据改成**三格**,区分点是量级不是符号
  (`abs(qty_delta) > abs(existing.qty)`):同向加仓=加权平均(未动)/ 纯减仓=保留旧均价
  (原本就对,不许弄坏)/ 反手=`fill_price`。这正是本仓常驻 keeper 已在用的语义
  (`quant.execution.positions.PositionState.apply` 的 "flipped past flat"),所以 break 一直在
  PaperBroker 这侧,不在 keeper。
- **影响面 —— 已确认没有改过任何已记录的判决数字**,两条各自充分的独立理由:(1) 仓内**没有任何
  下单路径**能对单个标的做出多↔空翻转 —— 所有订单都经 `LiveEngine.tick` 一个瓶颈,
  `residual = target_qty - cur` 在 `weight >= 0 && cur > 0` 时最差只到 flat;七本 book 里唯一
  真正长短兼有的 `cn_pead_neutral` 是**符号稳定**的(`INDEX = -1.0` 恒为空,实测 19 次再平衡 0 次
  变号),七份已提交 `target_*.csv` 里负权重只有那一行。(2) 唯一会把 PaperBroker 的 `avg_price`
  写进收据的 sink(`LivePositionMonitor` → reconcile ledger,根目录 `research/ops/reconcile_ledger`)
  **只在测试里被实例化过**(7 处调用点全在 `tests/`),该目录在磁盘上不存在、`research/ops` 下 0 个
  在版本控制的文件。收据侧另做了一次独立枚举:485 个 JSON/JSONL **全部解析成功**、递归遍历每层
  每个 key,0 个含 `avg_price|avg_cost|unrealized_pnl|breaks_json` 等字段;15 个 CSV / 12 个 parquet /
  5 个 papertrack `.txt` 亦无(后者的数字源自 `account().equity`,而 equity 走 `market_value`,
  **不读** `avg_price`)。另:`Position.market_value = qty * market_price`,所以 equity 从一开始就
  没被污染 —— 脏的是 `unrealized_pnl` 和 reconcile 的 avg-cost 判据。
- **新增证据**:`tests/execution/test_positions_e2e.py::test_e2e_a_long_to_short_reversal_still_reconciles_clean`。
  qs-lve.14 的 e2e **刻意绕开了反手**(拆仓腿用 `{AAPL: 0.0}` 平到 flat,走 pop 分支够不着缺陷;
  break 腿是同向加仓 25 股),于是「反手后对账仍在容差内」此前**没有证据**。这条测试有牙:换回
  `origin/main` 的 `paper.py` 就红在 `assert 100.0 == 110.0`。同场景下 main 的对账实测
  `BREAK price: average cost drift 909.1 bps > 25.0 bps`,且那条刚按 mark 开出的腿账面浮亏 −1850;
  修复后 clean、浮亏 0。`BreakKind.PRICE` 此前结构性地看不见:全仓仅两处断言它,两处都用手工构造的
  `FakeBroker`,没有一处让真的 `PaperBroker` 参与过这场比较。
- **探针**(ADR-0012):`tests/probes/test_qs_7hjy.py`,红版先于修复单独提交(`620e1805`),修好后
  XPASS 逼回来摘标记,现为永久回归守卫。四条阳性对照里两条专治**假修复** —— 「反号就贴成交价」会让
  主张变绿而把减仓那格弄坏,「一律贴成交价」会把加仓那格从 15.15 变成 20.2。这不是纸上推理:
  跑了变异验证,**5 个非等价变异全部被抓**(假修复 / 一律 fill_price / 还原原缺陷 / 两分支对调 /
  阈值改 2x);2 个存活变异(`>=` 换 `>`、改用 keeper 的 `new_qty` 符号式)已证明与本实现**等价** ——
  前者要求 `abs(qty_delta) == abs(existing.qty)`,那意味着 `new_qty == 0.0`(IEEE754 下 `a + (-a)`
  恒为 0,2×10⁶ 随机双精度实测最大偏差 0.0),已被上面的 flat 分支 pop 掉,不可达。
- **票面外、已另立票**:`PaperOptionsBroker._upsert`(`src/quant/broker/paper_options.py:492-496`)带着
  **逐字同形**的缺陷,且后果更重 —— `_margin_of` 只对 `qty < 0` 的腿求和、`market_price` 缺失时回落到
  `avg_price`,而反手正是**制造空头腿**的动作,于是会**少留抵押品**并把强平线往外推。实测开多 10 @500 →
  卖 15 @900 得到 `avg=500.0`(应为 900.0)。已立 **qs-9f45**(P1,`discovered-from:qs-7hjy`),
  本 PR 刻意不碰 —— 那是 margined venue,行为改动需要独立评估。
