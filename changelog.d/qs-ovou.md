## 2026-10-18 · Alpaca SIP 1 分钟线事件驱动归档(qs-ovou,#772)

- **新增**:`quant.data.alpaca_bars` + `scripts/alpaca_archive.py` + contract
  `us.intraday_1m_alpaca`——全市场(含小盘、含退市)美股 SIP 1 分钟线 2016→(#772),按研究需要的
  (交易日, 代码) 对拉取(`asof=<当日>` 解决改名/复用代码,`adjustment=raw`),落
  `raw/alpaca/bars_1m/US/<yyyy>/<date>.parquet` + `.requested.json` 清单,幂等可续。此前分钟线只有
  EODHD 自有湖 ~545 只大盘(1m 仅 ~4 个月)。
