## 2026-08-18 · data 缝收缩:折叠单适配器 ABC + 面板/诊断去重(qs-6yyk.22,#0)

- **变更**:`data/{insider,ipo,issuance,trends,sentiment}/base.py` 各自定义的
  `InsiderSource`/`IPOCalendarSource`/`IssuanceSource`/`TrendSource`/`SentimentSource`
  ABC 折叠进各自唯一的具体 `source.py`(sentiment 折进
  `sentiment/sources/alt_me_fng_src.py`)——每条只有一个同包具体子类,ABC 从未
  作为真正的缝存在过。列契约常量(`RECORD_COLS`/`empty_records`/`empty_series`/
  `is_spac`/`SentimentAccessError`)随具体类搬家;`quant.data.macro.base.MacroSource`
  (12 适配器的真实缝)不动。
