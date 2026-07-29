## 2026-07-29 · 逐 vendor 核实 bar 时间戳语义:ib_source/ccxt(okx)/eodhd_intraday 归一,yahoo/gecko 禁入(qs-3jxz,#599)

- **修复**:`ib_source.py` 改读 `ts_init`(收盘,Nautilus 自己的 IB 集成语义)而非
  `ts_event`(开盘)——对照已安装的 `nautilus_trader` 包里
  `_ib_bar_to_ts_event`/`_ib_bar_to_ts_init` 实证,IB 原始 bar 戳的是**起始**,此前
  `fetch_bars`/`bars_to_close_panel`/`bars_to_panels` 全部读错了字段,每根 IB bar 早了
  一个 bar 宽度。无 golden 需要重生成(没有已注册 book 的 golden 决策读 IB 数据)。
- **修复**:`ccxt_src.py` 给 `okx`(crypto.perp 的唯一数据面,非 opt-in)加 +1 bar
  宽度归一——实测(`research/logs/qs-3jxz_okx_ts_probe.*`)okx 的 1m/1d 蜡烛戳的是**开
  盘**(抓到仍在成型的当前 bucket 用起始时刻当 ts)。其余 ccxt 交易所维持原样、标记
  unverified;`audit_bars` 层的白名单拒绝是后续票,本票未实现。
- **修复**:`eodhd_intraday_src.py` 同样 +1 bar 宽度归一——用"开盘量能尖峰落在哪根
  bar"实测(`research/logs/qs-3jxz_eodhd_intraday_probe.*`)确认 vendor `timestamp`
  戳开盘,不影响 `.baseline_cache`(那是 `EODHDEODSource`/日线专用)。
- **决策**:`yahoo_chart_src.py`(日线+分钟线均已违约)/`gecko_src.py` 显式禁入承重
  路径——两者都确认从未被任何 `config/markets/*.yaml` 设为 `data.source`,禁入零代价。
- **结论**:`eodhd_eod`/`raw_src`(核对 `scripts/eodhd_archive.py` 的 tz-naive 断言)/
  `cn_stock`(jqdata)/`akshare_cn`/`yfinance` 的 date-only 字段落在 UTC 午夜是全链路
  一致的既定编码,不是收盘时刻约定的违反(没有时:分:秒可供选边)。
- **测试**:`tests/data/test_bar_timestamp_convention.py`(qs-6gv8 固化门)逐 vendor
  更新为可核查结论;`uv run pytest`(全量 831+ 用例)+ ruff + mypy src + lint-imports
  全绿。
