## 2026-08-18 · data 缝收缩:折叠单适配器 ABC + 面板/诊断去重(qs-6yyk.22,#696)

- **变更**:`data/{insider,ipo,issuance,trends,sentiment}/base.py` 各自定义的
  `InsiderSource`/`IPOCalendarSource`/`IssuanceSource`/`TrendSource`/`SentimentSource`
  ABC 折叠进各自唯一的具体 `source.py`(sentiment 折进
  `sentiment/sources/alt_me_fng_src.py`)——每条只有一个同包具体子类,ABC 从未
  作为真正的缝存在过。列契约常量(`RECORD_COLS`/`empty_records`/`empty_series`/
  `is_spac`/`SentimentAccessError`)随具体类搬家;`quant.data.macro.base.MacroSource`
  (12 适配器的真实缝)不动。
- **变更**:`data/panel_view.py`(自称 "not-yet-wired-to-a-production-caller" 的
  cadence-generic 面板原语)删除——生产调用 0,只有自己的 5 个 test 文件(1,810 LOC)
  在跑。`_rescale_prices`(`_raw_basket_panels`/`us_ohlcv_panels` 真正在用)搬进
  `panel.py` 当私有 helper。设计记录留在
  `docs/superpowers/specs/2026-07-28-cadence-invariant-panel-contract.md`,原语可在有
  生产调用者时从那份设计复活。
- **变更**:`crypto_universe.crypto_panel`(与 `ohlcv_panels("crypto.spot", codes=…)`
  重复的面板构造器)、`panel.sp500_panel`(0 调用)、`Panel`/`UniversePanel` Protocol
  (0 nominal 实现)一并删除;`crypto_top_n` 保留。
