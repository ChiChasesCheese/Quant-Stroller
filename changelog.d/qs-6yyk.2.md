## 2026-08-18 · 退役 quant.data.feed 整包(qs-6yyk.2,#695)

- **删除**:`src/quant/data/feed/`(7 文件,1,301 LOC)+ `tests/data/feed/`(978
  LOC)。审计(D1 + X12,PROBED):`FeedTransport` 唯一实现是测试替身
  `ReplayTransport`;`LiveFeed` 唯一实现是 `ReconnectingFeed`;零 src/research/scripts
  消费者(仅自己的 5 个测试文件);`execution/engine.py`(`LiveEngine`,ADR-0010
  KEEP)从不 import 它;ADR-0008 把 L1 feed handler 归为 Nautilus `DataClient`
  原生。`feed/marks.py::FeedMarks`「shaped for LiveHeartbeat.run」但
  `execution/heartbeat.py` 从不 import——随包一并删除(heartbeat 自身去留是另一票
  qs-6yyk.26,未动)。`quant.data.__init__.py`(前门)本就零 feed 导出(只有
  feed 子包自己的 `__init__.py` 内部重新导出 30 个名字),前门无需改动。
- **变更**:文档随之更新——
  `docs/architecture/live-and-event-driven.md`(§1/§2.1/§5.1 标注「已退役 →
  Nautilus DataClient(ADR-0008)」)、`docs/reference/capabilities.md`(`data.feed`
  行标注已退役)、`docs/adr/0008-live-event-driven-nautilus-not-lean.md`(`qs-lve.10`
  行加一句状态注)、`tests/README.md`(live/dry-run 表格行加删除线)。
- **新增**:`tests/probes/test_qs_6yyk_2.py` 作永久回归守卫——
  `find_spec("quant.data.feed")` 及其 6 个子模块 → `None`,`quant.data.__all__`
  与 9 个前 feed 导出名不相交,阳性对照钉住 `quant.data.base`/`quant.data.tick`/
  `quant.execution.engine.LiveEngine`/`quant.execution.heartbeat` 仍可 import。
