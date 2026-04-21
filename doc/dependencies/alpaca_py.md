# alpaca-py

**官网**: https://alpaca.markets/docs/python-sdk/
**角色**: Alpaca 官方 Python SDK —— 美股 + 加密免佣券商。

## 为什么选

- **免佣**、**paper trading 一等公民**(paper 环境和实盘 API 完全一致)
- 一个账号同时覆盖美股 + 加密
- 新一代 `alpaca-py`(代替旧的 `alpaca-trade-api`),分模块清晰
- 免费历史数据质量够用,比 yfinance 更干净

## 用在哪

- **Broker**:`src/quant/broker/alpaca.py`
  - 包 `alpaca.trading.client.TradingClient`
  - 映射我们的 `Order` / `OrderSide` / `OrderType` 到 Alpaca 的枚举
  - 实现 `submit / cancel / positions / account`
- **数据**(可选):`src/quant/data/sources/alpaca_src.py` 用 `StockHistoricalDataClient` 拉更干净的美股 bar

## 关键点

- **Base URL 切换**:
  - Paper:`https://paper-api.alpaca.markets`(默认)
  - Live: `https://api.alpaca.markets`
  - 配在 `.env` 的 `ALPACA_BASE_URL`
- **市场小时**:默认只在常规盘下单;可通过 `extended_hours=True` 开盘前 / 盘后
- **加密 7×24**
- **API key 凭证**:`ALPACA_API_KEY` / `ALPACA_API_SECRET`,填 `.env`
- **所有订单异步**:`submit_order` 返回立即,成交回调通过轮询 `get_order(id)` 或 websocket
