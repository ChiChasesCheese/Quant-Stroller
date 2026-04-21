# yfinance

**官网**: https://github.com/ranaroussi/yfinance
**角色**: 非官方 Yahoo Finance 抓数据库,免费拉美股 / ETF / 部分加密日线。

## 为什么选

- **免费**,无需 key,最快起步的数据源
- 覆盖美股、ETF、ADR、部分港股 / 加密
- 数据质量对"研究 + 低频回测"够用;不适合 tick 级或实盘信号

## 用在哪

**`src/quant/data/sources/yfinance_src.py`**:
- `YFinanceSource.fetch_bars(symbol, start, end, timeframe)` 包装 `yf.download`
- 把多级列头(ticker × field)压平,列名小写
- 加 UTC 时区,返回固定列顺序

仅支持 `market="us"` 且 `kind in ("stock", "etf")`。其他市场抛 `ValueError`。

## 关键点

- **timeframe 映射**:`1d`、`1h`、`5m`、`1m` 等,yfinance 的字符串对齐,不支持的抛 `ValueError`
- **免费有限流**:短时间拉太多 ticker 会被封,实盘建议升级到 polygon / alpaca 数据
- **`auto_adjust=True`**:默认用复权价,研究因子用这个;想看真实成交价可关闭
- **测试里打桩**:`patch("yfinance.download", return_value=...)`
