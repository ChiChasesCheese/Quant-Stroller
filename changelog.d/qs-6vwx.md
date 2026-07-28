## 2026-07-28 · panel_view as-of 语义断言测试 — 已完成 bar,批量/增量同一判定(qs-6vwx,#586)

- **新增**:`tests/data/test_panel_view_asof_canary.py` —— 把 cadence 不变性设计
  (`docs/superpowers/specs/2026-07-28-cadence-invariant-panel-contract.md` §3)"已完成 bar,不用
  部分 bar" 的规则钉成参数化金丝雀测试(风格同 qs-6gv8):moment 恰落在 bar 收盘时刻(右闭边界
  可见)、moment 落在尚未收盘的 bucket 内(只能看到上一根已闭合的 bar)、moment 早于第一根 bar
  收盘(NaN,不是部分行)、moment 落在一根永远不会收盘的 bucket 内(即使远远过了它的起点,依旧
  只看到最后一根真正收盘的 bar)—— 每种情形都对三种 bars 来源(直接写死的粗节奏 bar、
  `time_bars` R 实现聚合、`nautilus_time_bars` N 实现聚合,qs-l8e2)各跑一遍,并用同一段断言
  代码同时套批量(全量历史一次调用)与增量(bars 截断到"moment 之前已收盘"的前缀)两条路径 ——
  不分叉判定逻辑。另加一条测试直接逐位比较三种 bars 来源的 `panel_view` 输出完全一致(§4 的
  cadence 不变性主张),以及一条测试用 `drop_partial=False` 强制吐出未收盘 bucket、验证
  `panel_view` 对"这行是否真收盘"没有第二套隐藏检查(只信任 `bars` 自身的 `ts`)。用
  `side="right"`→`side="left"` 的变异测试验证过这套断言确实会在右闭边界被破坏时报红,不是形式
  正确但测不出真 bug 的空转测试。核查 `panel.py` 现有的 `_asof_series`(`searchsorted(...,
  side="right") - 1`)本身语义正确,**没有发现 #584 的实现 bug**,本票零 `src/` 改动。
