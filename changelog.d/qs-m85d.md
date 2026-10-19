## 2026-10-19 · 财报日历读取器 + SP500Universe NA 代码修复(qs-m85d,#780)

- **新增**:`quant.data.shared_calendar.shared_earnings_calendar`——xch 共享镜像的
  `us.calendar_earnings`(2015→,EPS 实际/预期/超预期%、盘前盘后)此前只有 contract 没有读取器;
  拆 EODHD 代码与交易所后缀(保留 `_old` 实体)、跨窗口去重取最新、无预期则无 surprise。
- **修复**:`SP500Universe`(及 `BroadUSUniverse`)读成分 CSV 时 pandas 把真实代码 `NA` / `NAN` /
  `NULL` 当成缺失值,导致 `tickers_in_range` 排序崩溃;改为 `keep_default_na=False`。
  首个消费者:「利好高开追入」事件研究 `research/good_news_gaps_e2e.py`(#780)。
