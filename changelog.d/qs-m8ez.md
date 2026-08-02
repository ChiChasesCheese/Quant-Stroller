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

- `quant.data.fx.EODHD_FX_SNAPSHOT_HOUR_UTC` + `snapshot_hours()`:**实测**的逐对快照时刻。
  把我们自己的日线在 24 个 UTC 切点上逐一对齐档案,取相关最高的小时:`EURUSD`/`GBPUSD` 落在
  **22:00**(0.994/0.992),其余七对落在 **00:00**(0.87-0.98),`AUDUSD` **24 小时全平没有峰**
  (0.42-0.73)。对齐后 0.94-0.99,对错了掉到 0.12-0.30。也就是说档案数据本身是好的,但同一个
  目录、同一套 schema 下面 EUR/GBP 比其余七对早两小时快照,而那两小时正好夹着纽约收盘。
  横截面排序跨这两个时钟 = 部分在给时钟排序:21 日横截面反转在档案上读 **+0.60** Sharpe,
  在按单一时钟切的 bar 上是 **+0.30**。`AUDUSD` 记 `None` 是判决而非未知——没有一致快照时刻的
  序列不该在书里带权重。
- `quant.data.fx.usd_per_unit` / `usd_per_unit_panel`:报价惯例归一(`USDJPY` 是 JPY-per-USD,
  `EURUSD` 是 USD-per-EUR)。此前这条领域规则在 **11 个 `research/fx_*.py` 里各写了一遍**,
  即十一次独立出错的机会且无任何测试。不归一直接排序,九个主流对里有四个是反着进的。
- `quant.data.tick.quotes.resample_quote_bars`:把 quote bar 粗化到更宽的区间,点差按 `n_quotes`
  加权(平均数会把只有 3 个报价的清淡分钟和 800 个报价的活跃分钟同等对待)。

**修复**

- `parse_tick_csv` 按文件实测交叉率识别 **vendor 列序颠倒**:HistData 2007-2009 的 tick 文件把
  ask 写在 bid 前面(EURUSD 2007-01 的 156,836 行 **100%** ask<bid)。原先按"交叉报价=坏 tick,
  丢弃"处理,于是**整整三年的点差静默变成 NaN,而 OHLC 完好无损**——只毁掉你要*测量*的东西、
  不动你会*看*的东西,这种缺陷能活很多年。用实测阈值而非日期分界,因为后者是对 vendor 历史的
  猜测,前者是对手上字节的观察。已修 214 个存量月份(`fetch_histdata.py --repair`)。
- `quote_bars` 增加 `crossed_share` 列,让上面那种窟窿可数。

关联:qs-m8ez · 后续票 qs-jmcq(FX 融资口径)/ qs-sbws(Yahoo FX 源缺陷标注)· PR #630

## 2026-08-02(续)· qs-dny3:FX carry book 的完整生命周期

按上一条的诊断**正向重设计**了一次(`research/fx_carry_book/`,预注册 `DESIGN.md` 在跑数之前提交)。

**新增**

- `quant.data.macro.sources.fred_csv_src.FredCsvMacroSource`:FRED **公开 CSV 端点,无需 API key**。
  其余宏观适配器都要 key 或订阅(EODHD 的已于 2026-07-31 失效),这条让一条宏观序列**不必经过
  采购决策**就能进系统。明确的边界:它取的是**当前修订版**不是 vintage,revised 序列(GDP/非农)
  必须走 `alfred_src`;本次用它取的是**市场利率**——发生当天可观测、基本不修订,所以适用。
- catalog 增加 **15 条短端利率**(`SR_USD` … `SR_CZK`),FX carry 的利差就是其中两条相减。
  `SR_TRY` 刻意缺席:该序列 2008-04 即止,**因数据可得性排除一个货币必须发生在算任何收益之前**。
  15 条基线已缓存进 `market_data/macro`(仓内 committed,离线可复现)。

**修复**

- `quant.data.fx.canonical_pair`:**美元对所有非 G10 货币都是基础货币**(`MXNUSD` → `USDMXN`)。
  首版对表里没有的货币原样返回,于是面板加载器为 `MXNUSD` 找不到任何数据。
  一个对不认识的货币静默放行的惯例表,比一个会报错的更糟。**这是用起来才发现的,不是写的时候。**

关联:qs-dny3 · PR #630
