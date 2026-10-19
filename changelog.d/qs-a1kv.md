## 2026-10-18 · us.intraday_1h_shared 读取器(qs-a1kv,#775)

- **新增**:`quant.data.shared_intraday`(`shared_eodhd_root` / `shared_intraday_1h_bars` /
  `shared_intraday_1h_panels`)——xch 共享 EODHD 小时线镜像(23.5k 美股,2020-10→)此前只有
  contract 没有读取器。统一 UTC `ts` + 纽约 `session_date`、丢弃 16:00 收盘报价、`adjust=True`
  按交易日的日线 vendor scale(`raw_adjustment_scale`)还原拆股,无日线基准的 bar 丢弃不猜。
  首个消费者:Martin Luk 小时线盘中执行重测(`research/martin_luk_hourly_e2e.py`,#775)。
