## 2026-08-08 · 订单状态单调化:迟到的 OPEN 不再把 FILLED 退回未成交(qs-p6sx,#635)

- **修复**:`TradeDB.record()` 的 `orders` 表接上单调守卫。此前它的
  `ON CONFLICT(order_id) DO UPDATE SET status=excluded.status` **无条件覆盖**,而
  `daily.py:1044`(book 换仓)、`heartbeat.py:51`(心跳循环)、`router.py:205`(kill sweep)
  三个生产写入点走的全是它。
- **范围要说准:这是潜伏缺陷,不是正在发生的生产回归。** 今天没有生产路径会对同一个
  `order_id` 调两次 `record()`(每个 tick 记的是当 tick 新建的单)。要打响它,需要的正是这本账
  **存在的理由**那几条路径:崩溃重放、boot-reconcile 对账、将来回写 venue 状态的轮询循环。
  判据因此是「账本不可被倒退」,不是「已经被倒退过」—— 这本账被写下来就是为了在崩溃之后
  被信任。后果也不止记账难看:`open_orders` 用 status 判在途集,被退回 OPEN 的已成交单会被
  boot-reconcile 当成还挂在场上的活单。这正是 `CONTEXT.md`「order lifecycle」那条 _Avoid_。
- **守卫存在,只是装错了地方**:`record_submit()`(`order_lifecycle` 表,`client_id` 键)
  有 rank 守卫、19 条测试钉着,**生产调用者 0 个**。合并逻辑抽成共享的
  `_monotonic_merge()`,两个入口同一个函数,两本账不可能对同一条乱序消息给出两个答案。
- **为什么放在账本里而不是三个调用点**:改调用点走 `record_submit` 会写到另一张表,
  `orders`/`fills`(TCA 与 kill sweep 的审计线)直接断供;而「乱序 venue 消息不能倒退持久化
  状态」本就是这本账的不变量,不是每个写入者要记得的礼节 —— 挂在调用点上等于把同一个错误
  形状复制三份,下一个新调用者照样漏。
- **变更**:被守卫判负的消息**不再贡献它自己的 `avg_fill_price`**,终态之后任何消息都不再改价。
  只冻 status 会造出比原缺陷更坏的东西:`FILLED 10@100` 后迟到 `PARTIAL 5@99` 会留下一行
  内部自洽(仍 filled、仍 10)但成交价是陈旧的 99 —— 自洽的行读起来像一笔真实执行,原来那行
  至少还自己嚷嚷。冻价与「先到的终态胜出」「终态后 `updated_at` 不再跳」是同一个判断:终态之后
  这行就完了;venue 重报价是**更正**,而静默覆盖已执行价格正是账本不能做的事。
- **变更**:`fills` 行跟随**合并后**的 status,不是消息自己的。CANCELED 之后迟到的 FILLED
  不是这张单的结局,照写会让 `fills` 与 `orders` 互相打脸 —— 而
  `PositionKeeper.sync_from_trade_db` 崩溃恢复时从 `fills()` 重建整本账,会为一张本账判定
  已撤销的单复活一个持仓。`created_at` 改 `COALESCE`(迟到的纯状态消息不带它,不该抹掉创建时间)。
- **新增**:`quant.broker.order_state.advance()`,`alpaca.py` / `ccxt_broker.py` 的 venue 状态
  映射改经它(两文件此前零 `transition()` 调用)。映射表保留(回答"venue 这个字符串什么意思"),
  `advance` 回答"生命周期能不能从当前状态走到那儿":合法单跳直接过;venue 把
  `submitted→open→filled` 压成一条同步应答时按**可达性**放行;既非法又不可达的吞掉返回原状态
  而不抛 —— 乱序 venue 消息是常态,不该在下单中途把进程带走。
  **诚实标注:这两处是 defense-in-depth,今天不是活着的闸** —— 订单进 `submit()` 恒为 `PENDING`,
  两张映射表的整个值域都从 `PENDING` 可达,所以生产上 `advance` 恒等。接线的理由是真正的防线在
  账本里,而将来订单携带前序状态到达时(reconcile/轮询循环重发已恢复的单)这处已经是对的。
- **新增**:`advance` 的安全性依赖 `_ALLOWED` 的可达闭包对 `_STATE_RANK`(在另一个模块)单调 ——
  一个没人强制的跨模块巧合。补了覆盖全部 8×8 状态对的 property 测试:秩不许下降、终态不许移动。
  实测它认得复审者假设的退化路径(给 `_ALLOWED[PARTIAL]` 加 `OPEN` ⇒
  `advance(partial, open) = open lowered the rank`)。
- **探针**:`tests/probes/test_qs_p6sx.py`(ADR-0012)。主张走生产写入路径 `record()`
  重放「FILLED 后迟到 OPEN」;阳性对照分别证明该序列确是倒退、正向推进仍照常落库
  (防止"修复"退化成不再更新 status)、以及 `LiveHeartbeat.run_once` 落的正是这张表。
  红 → `XPASS(strict)` → 摘 xfail 转常绿回归守卫。
