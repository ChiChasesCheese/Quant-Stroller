## 2026-08-08 · 订单状态单调化:迟到的 OPEN 不再把 FILLED 退回未成交(qs-p6sx,#635)

- **修复**:`TradeDB.record()` 的 `orders` 表接上单调守卫。此前它的
  `ON CONFLICT(order_id) DO UPDATE SET status=excluded.status` **无条件覆盖**,而
  `daily.py:1044`(book 换仓)、`heartbeat.py:51`(心跳循环)、`router.py:205`(kill sweep)
  三个生产写入点走的全是它 —— 一条乱序/重发的 `open` 消息可以把一张已成交的单退回未成交。
- **后果不止记账难看**:`open_orders` 用 status 判在途集,被退回 OPEN 的已成交单会被
  boot-reconcile 当成还挂在场上的活单。这正是 `CONTEXT.md`「order lifecycle」那条 _Avoid_。
- **守卫存在,只是装错了地方**:`record_submit()`(`order_lifecycle` 表,`client_id` 键)
  有 rank 守卫、19 条测试钉着,**生产调用者 0 个**。rank 逻辑抽成共享的
  `_monotonic_status()`,两个入口同一个函数,两本账不可能对同一条乱序消息给出两个答案。
- **为什么放在账本里而不是三个调用点**:改调用点走 `record_submit` 会写到另一张表,
  `orders`/`fills`(TCA 与 kill sweep 的审计线)直接断供;而「乱序 venue 消息不能倒退持久化
  状态」本就是这本账的不变量,不是每个写入者要记得的礼节 —— 挂在调用点上等于把同一个错误
  形状复制三份,下一个新调用者照样漏。
- **变更**:同一条 UPDATE 的 `avg_fill_price` / `created_at` 改 `COALESCE` —— 迟到的纯状态
  消息不带这两个字段,原样覆盖会留下一行「FILLED 但没有成交价」。
- **新增**:`quant.broker.order_state.advance()`,`alpaca.py:89` / `ccxt_broker.py:118` 的
  venue 状态映射改经它(两文件此前零 `transition()` 调用)。映射表保留(回答"venue 这个
  字符串什么意思"),`advance` 回答"生命周期能不能从当前状态走到那儿":合法单跳直接过;
  venue 把 `submitted→open→filled` 压成一条同步应答时按**可达性**放行(订单进 `submit()`
  时是 `PENDING`,而 `PENDING→OPEN` 在表里非法);既非法又不可达的是倒退或陈旧重放,
  **吞掉返回原状态而不抛** —— 乱序 venue 消息是常态,不该在下单中途把进程带走。
- **探针**:`tests/probes/test_qs_p6sx.py`(ADR-0012)。主张走生产写入路径 `record()`
  重放「FILLED 后迟到 OPEN」;三条阳性对照分别证明该序列确是倒退、正向推进仍照常落库
  (防止"修复"退化成不再更新 status)、以及 `LiveHeartbeat.run_once` 落的正是这张表。
  红 → `XPASS(strict)` → 摘 xfail 转常绿回归守卫。
- **未修(诚实边界)**:被忽略的乱序消息若携带**非空但陈旧**的 `avg_fill_price`,`COALESCE`
  仍会采纳它。`record_submit` 本就有同一个洞,这次保持一致而非单边改一半 —— 那是 status
  之外的另一条主张,该单独立票带自己的探针。
