## 2026-07-29 · 跨 broker 聚合撤单/清仓入口 + 独立 `quant kill` CLI(qs-nl2f,#597)

- **新增**:`BrokerRouter.cancel_all()` / `flatten_all()`(`src/quant/execution/router.py`)
  ——qs-p8js 取证发现 `BrokerRouter` 只有单笔 `cancel(order_id)`,要求 order_id
  先在进程内 `_order_broker` 字典里(只有本进程 submit 过的订单才记得住,重启/新
  进程里的挂单发现不了)。`cancel_all()` 改为遍历**每个已配置 broker**,用
  `broker.open_orders()`(与 `boot_reconcile` 同一个 venue-truth 源)发现挂单再逐笔
  cancel;`flatten_all()` 先 `cancel_all()` 再对每个 broker 的持仓复用
  `RiskManager.flatten_orders()`(qs-lve.4 落地时是纯生成器、零调用点,这是它第一个
  生产调用点)生成 reduce-only 市价单,**直接对持仓所在的那个 broker 提交**(不走
  `for_symbol` 按 symbol 路由——两个 broker 可能都"支持"同一市场,按 symbol 路由可能
  把平仓单发给一个根本没有该仓位的 broker)。两个方法都是**尽力而为**:一个 broker
  抛错不影响其余 broker 继续处理,每笔订单的成功/失败都在 `BrokerActionResult`
  里逐条报出,不是原子跨 venue 事务。`flatten_all` 生成的平仓单**不经过**
  `RiskManager.check`/`LiveEngine`——kill 触发的出场必须不受它自己想绕开的敞口/频率
  /回撤闸阻拦(qs-cyre / #591:REDUCING 与 HALTED 都留着出场门敞开着)。
- **新增**:`BaseBroker.open_orders()` 补齐 `PaperBroker`(仅报告已 ack 的 `OPEN`
  挂单,`SUBMITTED` 在途单本就不可撤)与 `CCXTBroker`(`fetch_open_orders()`,状态
  映射与 `submit()` 共用 `_status_from_ccxt` 避免两条读路径解释不一致)——`AlpacaBroker`
  此前已实现。`execution/broker_factory.build_kill_router()` 把这些装进一个专给
  kill 用的 router:`paper` 模式只建**一个** `PaperBroker`(避免同市场建两个实例互相
  打架);`sandbox`/`live` 走与正常下单相同的 key 门(`resolve_brokers`),kill 不会拿
  到比正常下单更松的凭证校验。
- **新增**:独立 `quant kill` 子命令(`--cancel-only` 默认 / `--flatten` 需 `--yes` 二次
  确认 / `--json`)——不依赖 Prefect/`daily_flow`/`LiveEngine` 心跳,一个卡死的
  scheduler 进程杀不掉这条命令能不能跑。人类可读报告逐 broker 打印
  attempted/succeeded/failed,任何失败非零退出。CLI docstring 与报告输出都**总是**
  显式列出 Nautilus TradingNode/IBKR 壳(`execution/ib_node.py`)为"未覆盖 venue"——
  它是完全独立的进程/message-bus,`BrokerRouter` 够不到,绝不能假装已经撤了。明确
  不做:不建真带外网络通道/备用 API key——真实的网络分区/key 失效故障下,进程内任何
  "第二连接"都无效,唯一有效应急预案是交易所侧手动操作(runbook 问题,非代码问题,
  qs-p8js 已核对裁决)。`tests/execution/test_broker_router_kill.py` /
  `tests/execution/test_broker_factory.py` / `tests/broker/test_broker_paper.py` /
  `tests/broker/test_broker_adapters.py` / `tests/cli/test_kill_cli.py` 全 hermetic
  (mock broker,含部分失败场景)。见 `bd show qs-nl2f`。
