## 2026-12-15 · 下单 client_id 改为逐决策、可复现,并发给 venue(qs-rnyt,#887)

- **修复**:`LiveEngine` 原来给每张单的 `client_id` 都是 `live-{key}`,同一标的每个 tick 同一个
  id,而且 Alpaca/CCXT 下单时从不发送 —— 超时后无法向 venue 查证单子下没下(#887)。
  现在 id 由 `decision_client_id(scope, tick_seq, key)` 生成:`q` + 24 位十六进制,对 OKX
  `clOrdId`(1-32 位字母数字)和 Alpaca(≤128)都合法;同一决策重算得到同一个 id,其他决策各不相同。
- **变更**:`venue_client_id` 把合规的 id 作为 Alpaca `client_order_id` / CCXT `clientOrderId`
  发出;不合规的(外部调用方的旧格式)照旧不发。`rebalance_book` 钉住 `now` 时按
  (书, 时刻 `mark_field`, UTC 决策时间) 定 scope —— 一本书同一根 bar 的开盘与收盘两个决策不会撞号。
- **尚未做**:提交前落账(`record_submit`)接入生产路径是 qs-b8ma,审查发现它需要先有在途单解析器,
  否则开机对账会把书卡死,故暂缓。探针 `tests/probes/test_qs_rnyt.py`。
