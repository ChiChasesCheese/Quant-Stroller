## 2026-08-01 · FX 数据面:可交易 universe、quote-bounce 闸、HistData 第二源

外汇 transformer replay 的地基。起因是一次数据真相普查:EODHD `FOREX` 档案的 994 条"货币对"
里,只有个位数是能下单的标的,而档案本身是**至少两个 vendor feed 的拼接**——同一标的两个方向
(`EURUSD` / `USDEUR`,6288 个重叠日)的日收益相关只有 **0.17**(`USDCHF`/`CHFUSD` 是 0.9988,
所以这不是倒数运算的问题,是序列本身的问题),且 `EURUSD` 有 **12.9% 的日线 `high == low`**。

**新增**

- `quant.data.fx`:FX 参考数据的单一落点。`fx_tradeable_universe(tier)` 给出去重、按市场惯例
  定向的可交易 universe;`canonical_pair` 把 `USDEUR` 归一到 `EURUSD`(档案两个方向都存,直接
  用会把同一笔敞口当成两个独立押注);`tradeable_start` 给出**双腿都存在且都自由浮动**的最早
  日期(EUR 1999-01-04、NZD 1985-03-04、其余 1973-03-19 史密森协定瓦解),挡住回填代理与钉住
  期——钉住期的序列近零波动加左尾,会系统性美化一切风险调整指标。
- `quant.data.tick.histdata.HistDataQuoteSource`:独立于 EODHD 的第二个 FX 源,按月 zip 的
  **真实 bid/ask 报价流**。时间戳是 US/Eastern 含夏令时且无 tz 标记(这个数据集最常见的坏法),
  显式 DST 处理后转 UTC。这是个 **quote** 源不是成交源:vendor 的 `vol` 恒为 0,`fetch_ticks`
  只是为满足 ABC 而合成 mid 打点,拿它做 volume bar 没有意义。
- `quant.data.tick.quotes`:`quote_bars` 从 L1 报价流切 bar,并把 `spread_bps_{mean,median,p95}`
  **和价格放在同一行**;`measured_spread_bps(by="hour")` 给出成本档的输入。成本假设放在三级目录
  外的 YAML 里会静默漂移,放在 close 隔壁的列里不会。与 qs-cob4 对 Deribit 做的是同一件事,这里
  是它与市场无关的形式(任何 L1 源都能用)。

**变更**

- `audit_bars` 增加 `quote_bounce` 检查:逐序列 lag-1 收益自相关 + 周末打点占比。
  `_check_staleness` 抓的是"价格不动",这条抓的是相反且更危险的一种——价格来回跳。当打点在
  买卖价之间交替(或一个"货币对"其实是两条陈旧腿的商),相邻收益机械负相关,均值回复模型就能
  在回测里赚到一笔**它要付的价差本身制造出来的**收益。我们所有统计闸都放行过这类序列
  (PSR 1.00、PBO 0.00),因为信号确实在数据里,只是不在市场里。严重度沿用
  `_check_ccxt_exchange_verified` 的先例:探索时 WARN,`weight_bearing=True` 时 FAIL。

关联:qs-m8ez · PR #TBD
