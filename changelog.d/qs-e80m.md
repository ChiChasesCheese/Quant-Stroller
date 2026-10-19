## 2026-10-19 · CN 指数 OHLC / 期货品种读取器 + 隔夜按视频重测(qs-e80m,#781)

- **新增**:`quant.data.cn_ashare.cn_index_ohlc`(jqdata 指数 open/high/low/close,`cn_index_close` 的
  OHLC 兄弟,用于隔夜/日内分解)与 `quant.data.sources.cn_futures_src.cn_futures_variety_daily`(某品种全部
  **到期合约**长表,排除厂商拼接连续合约,不返回 `pre_close`——那是前结算价不是前收),用于自选主力合约的
  同合约隔夜收益。消费者:`research/overnight_global_e2e.py` / `research/cn_futures_overnight_e2e.py`(#781)。
