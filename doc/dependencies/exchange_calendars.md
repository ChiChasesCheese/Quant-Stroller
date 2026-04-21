# exchange-calendars

**官网**: https://github.com/gerrymanoim/exchange_calendars
**角色**: 全球主流交易所的日历 / 交易时段库。

## 为什么选

- 覆盖 NYSE (XNYS)、NASDAQ (XNAS)、LSE、TSE、XSHG/XSHE 等 60+ 交易所
- Zipline / Quantlib 同源,权威可靠
- 自动处理节假日、半天盘、临时休市

## 用在哪

**`src/quant/core/clock.py`**:
- `Clock(market)` 根据 `market_config(market)["calendar"]` 字段创建日历
- `is_session(ts)` 判断某时刻是否交易中
- `sessions_in_range(start, end)` 返回区间内所有交易日
- `"24x7"` 被特殊处理(加密 7×24 小时都是交易日)

## 关键点

- **日历名**在 yaml 里配:
  - 美股:`calendar: "XNYS"`
  - A 股:`calendar: "XSHG"`
  - 加密:`calendar: "24x7"`(自家实现,非 exchange-calendars 内置)
- **用法**:`import exchange_calendars as xcals; cal = xcals.get_calendar("XNYS")`
- **时区**:返回的 sessions 都是各自交易所本地时区,需要 `.tz_convert("UTC")` 后再和我们的 bar 数据对齐
