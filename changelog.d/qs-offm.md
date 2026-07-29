## 2026-07-29 · 订单归属可追溯:TradeDB 加 `book` 列(qs-offm,closing qs-p8js Q4,#598)

- **新增**:`TradeDB`（`src/quant/execution/trade_db.py`）的 `orders` / `order_lifecycle`
  两张表各加一列可空 `book TEXT`——之前"哪个 book 下的单"纯粹是 `trade_db_path`
  指向哪个 sqlite 文件这个**外部约定**，库里没有任何字段能查询/约束它，两个 book
  不小心传了同一个路径也发现不了（qs-p8js 取证）。`record()` / `record_submit()`
  新增可选 `book=` 参数落列；已存在的 DB 文件在 `TradeDB.__init__` 走一次性
  `ALTER TABLE ... ADD COLUMN`（`_ensure_book_column`，PRAGMA table_info 探测后按需
  执行）迁移——sqlite 加一列无默认值的可空列是纯元数据操作、不重写表，比在每个读
  路径加兼容分支更简单；迁移前的旧行 `book` 落地为 `NULL`，是诚实的"归属未知"而非
  编造默认值。同一 `order_id`/`client_id` 重复 `record`（幂等重放）用 `COALESCE`
  保留先记录的 book，后一次不带 `book=` 的调用不会把已知归属清空。新增
  `TradeDB.book_of(order_id)` 只读访问器。
- **变更**:`scheduler/flows/daily.py::_run_book_path` 在 `db.record(order)` 调用点
  穿透 `book=book.name`（`BookSpec.name`）——`place_book_orders`/`rebalance_book`
  产生的每笔单落库时即带 book 归属。`BrokerRouter.flatten_all()`
  （`src/quant/execution/router.py`，qs-nl2f/#597）新增可选 `trade_db=` 参数，传入时
  把每笔真正提交成功（非 REJECTED）的平仓单以 `book="kill"` 显式标注写入——kill 出场
  产生的单能在同一份审计轨迹里被认出"这是 kill 触发的"，而不是与正常 book 的单混在
  一起靠猜。`quant kill` CLI 新增可选 `--trade-db-path`（仅在 `--flatten` 时生效，
  cancel-only 不产新单，无需落库）打通到 `flatten_all(trade_db=...)`。
- **权衡（票据要求核实/说明）**:`client_id` 保持不变（仍是 `f"live-{key}"`），book
  走独立列而非拼进 `client_id`——`client_id` 是 broker 侧幂等标识，对账
  （`BrokerRouter._order_broker` / `TradeDB.record_submit` 的 client_id 主键）已经在
  用它做 key，改动它的格式有牵连既有对账路径的风险；独立列是纯新增，不动任何既有
  字段语义。同标的跨天 `client_id` 撞名（票据里提到的次要问题）本票不处理。
- **不做（stretch，见代码内 TODO）**:与 `qs-x8s7` `DecisionSequence` 的关联——那是
  研究侧对历史 panel 的纯函数重放/比对工具，不是执行侧持久化状态，强行耦合会让
  `TradeDB` 依赖研究重放的确定性；需要时另开票。
- **测试**:`tests/execution/test_trade_db.py`（新库直建 + 旧库迁移两条路径、
  COALESCE 幂等重放、`book_of` 未知 order_id）、`tests/execution/test_broker_router_kill.py`
  （`flatten_all(trade_db=...)` 落库 `book="kill"`、REJECTED 不落库、无 `trade_db=`
  不写入）、`tests/cli/test_kill_cli.py`（`--trade-db-path` 端到端、cancel-only 忽略该
  选项）、`tests/scheduler/test_daily_book_live.py` 扩展既有的
  `test_daily_flow_book_path_persists_broker_across_calls` 断言两天落库的每笔单
  `book == spec.name`。全 hermetic。见 `bd show qs-offm`。
