## 2026-10-19 · CN index OHLC / futures-variety reader + overnight re-test per the video (qs-e80m, #781)

- **New**: `quant.data.cn_ashare.cn_index_ohlc` (jqdata index open/high/low/close, the OHLC sibling
  of `cn_index_close`, for overnight/intraday decomposition) and
  `quant.data.sources.cn_futures_src.cn_futures_variety_daily` (a long table of all **expiring
  contracts** of a variety, excluding vendor-stitched continuous contracts, and not returning
  `pre_close`, which is the previous settlement and not the previous close), for same-contract
  overnight returns on a hand-picked main contract. Consumers: `research/overnight_global_e2e.py` /
  `research/cn_futures_overnight_e2e.py` (#781).
