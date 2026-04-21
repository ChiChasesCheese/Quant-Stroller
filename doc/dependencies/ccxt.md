# ccxt

**官网**: https://docs.ccxt.com/
**角色**: 加密交易所 Python / JS 统一 SDK,覆盖 150+ 交易所。

## 为什么选

- 事实标准,再小众的加密交易所几乎都有
- 统一的 `fetch_ohlcv / create_order / fetch_balance` 接口,换交易所只改一个字符串
- 同时支持现货、合约、杠杆;付费版 `ccxt.pro` 加 WebSocket 实时

## 用在哪

- **数据**:`src/quant/data/sources/ccxt_src.py`
  - `CCXTSource(exchange="okx")` 构造时验证交易所存在
  - `fetch_bars()` 分页调 `exchange.fetch_ohlcv`(单次上限 1000 根左右),带游标推进 + 去重
- **下单**:`src/quant/broker/ccxt_broker.py`
  - `create_order(symbol, type, side, amount, price?)`

## 关键点

- **默认交易所用 OKX**:`ingest.DEFAULT_CRYPTO_EXCHANGE = "okx"`
  - Binance 从美国 IP 访问会 451(地域封锁)
  - Kraken 的符号格式非标(`XXBTZUSD` 而非 `BTC/USDT`)
  - OKX 兼容标准符号,数据深度够
- **符号格式**:`BTC/USDT`(带斜杠),自动从我们的 `Symbol.code` 转
- **Rate limit**:ccxt 内置 `enableRateLimit = True`,别自己加 sleep
- **私有接口需要 key**:仅抓公开 OHLCV 不需要
- **测试打桩**:`patch("ccxt.binance")`(或其他交易所)
