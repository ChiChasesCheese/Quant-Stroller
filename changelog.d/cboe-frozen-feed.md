## 2026-08-30 · CBOE totalpc.csv 冻在 2019,读端不再静默递出截断的序列(未立票,#712;线索由 PR #633 顺手带出)

- **修复**:`quant.data.macro.sources.cboe_volume_src` 供的 `PCR_TOTAL` / `CBOE_OPT_VOL` 读的是
  CBOE 的 `totalpc.csv` 镜像,该镜像 **2019-10-04 就停止更新**,而 CDN 一直答 HTTP 200 + 3253 行
  格式完好的历史 —— **200 不是活性证明**,这正是它近七年没被任何一层发现的原因(schema 合法、
  单调、无 NaN,结构性审计全过)。新增 `quant.data.macro.base.StaleFeedError` 与
  `require_fresh_feed`:请求窗口**越过**该源最后一次观测且陈旧超过阈值时抛异常而不是静默截断;
  整段落在冻结跨度**之内**的历史窗口照常作答(否则这道闸会连同一份完好的 2006-2019 档案一起封死)。
  刻意用异常而非日志告警——夜跑 `macro-ingest` 的日志正是已经失效了七年的那条通道,
  与 `RawUnavailableError` 同一种 fail-loud 姿态。探针
  `tests/probes/test_cboe_frozen_feed.py`(含阳性对照:喂一份昨天还在更新的同形状 CSV,闸必须闭嘴)。
- **变更**:`quant.data.macro.sources.structure_ratio_src` 的 CBOE 分子腿走同一道闸。
  `US_DERIV_SPOT_VOL_RATIO` 今天**结构上不可能**有 2019 年之后的观测:分子冻结、分母(SPY 成交量)
  一路到今天,且 CME 腿对本机答 HTTP 403。注入式测试腿(零参可调用)与默认腿(需要请求窗口)
  的区分改为 `None` 哨兵,不再靠 `is` 比较绑定方法——属性访问每次都会新造一个绑定方法对象。
- **已知边界**:CBOE 的**日度** JSON(`.../market_statistics/daily/<YYYY-MM-DD>_daily_options`)
  是活的(2026-08-30 实测 200,含 `TOTAL PUT/CALL RATIO`),仓内 `parse_cboe_daily_options`
  也已经写好,但**没有任何 source 调它**。接上去是一次约 1700 天的逐日回填,与「拒绝供应死镜像」
  是两件事,未在本次改动内。证据:`research/data_recon/probe_results.json`。
