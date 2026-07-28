## 2026-07-28 · 聚合子步骤双实现 + parity 测试:time_bars 推广 + Nautilus BarType INTERNAL 候选(qs-l8e2,#585)

- **变更**:`quant.data.tick.aggregate.time_bars` 的 `freq` 参数推广为
  `BarFreq = str | pd.Timedelta | datetime.timedelta`——不再局限于字面量字符串
  (`"1min"`/`"1s"`),任意 `pd.Timedelta`/`datetime.timedelta` 都可以直接传入,不需要先
  转成 pandas offset-alias 字符串(`pd.Timedelta(freq)`/`.dt.floor(delta)` 本来就原生支持
  这三种形状,这是类型放宽而非行为变更——所有既有 `str` 调用方不受影响)。这是未来
  `PeriodicMoment(every: timedelta)`(ADR-0011/qs-r03j,尚未落地代码)将直接传入的形状。
- **新增**:`quant.data.tick.nautilus_bars.nautilus_time_bars`——细→粗聚合子步骤的候选
  实现 N(cadence 不变性设计 §1.2,`docs/superpowers/specs/2026-07-28-cadence-invariant-
  panel-contract.md`):一个薄驱动层,直接复用 NautilusTrader 自己的
  `TimeBarAggregator`(`BarType` 聚合来源 `INTERNAL`,已核实
  `nautilus-trader==1.221.0` 的 `is_internally_aggregated()==True`)——"照单采用,不重
  实现"(qs-jcra notes)。用 `TestClock` + `advance_time()`/`handle()` 手动驱动(没有
  batch DataFrame 入口,这是 hermetic 驱动 Nautilus 自带聚合器最小的路径)。全部
  `nautilus_trader` import 在模块顶层(qs-jao4/#575 之后 `nautilus_trader` 已是硬依赖,
  `[nautilus]` extra 只剩空壳,函数体内惰性 import 正是 jao4 系统性消灭的形态——评审
  发现后修正,不能在新代码回潮)。**顺带记录(只记不改,不扩本票 diff)**:
  `src/quant/backtest/nautilus_engine.py` 里还残留 7 处函数体内 `nautilus_trader`
  import(:92,137-144,404),是 jao4 清单遗漏,留给后续票清理。
- **验证(canary parity)**:扩展 `tests/data/test_bar_timestamp_convention.py`(新增
  `tick_aggregator` case,不重复 `test_tick_aggregate.py` 已有的完整 pin)与
  `tests/backtest/test_bar_timestamp_convention.py`(新增 R vs N 五维度逐项比对 +
  任意 freq parity)。**结果:五个维度(bar 时间戳/区间开闭/未完成桶/无成交区间/OHLC
  计算)全部一致,零需要归一的差异**——`TimeBarAggregator` 的默认参数
  (`interval_type="left-open"`, `timestamp_on_close=True`)恰好就是 qs-6gv8/qs-uupk
  钉死的收盘时刻 `(start,end]` 约定,`build_with_no_updates=False` 复现"无成交区间不产生
  合成 bar"的纪律;未完成桶的处理通过"只推进 clock 到已见 tick 的时刻"自然对齐 R 的
  `drop_partial` 语义,不需要额外分支。`uv run pytest tests/data tests/backtest -q`
  (991 passed / 9 skipped,均为既有 `--extra options` 跳过项)+ ruff + mypy src + 
  lint-imports 全绿。
