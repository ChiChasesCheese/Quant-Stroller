# 数据仓库状态(自动生成)

> 本页由 `quant warehouse-report` 从活数据源生成 —— **不要手改**。源:`config/data_contracts/*.yaml`(契约)+ fornax 库存快照(JSON)。重跑即刷新。

- 生成时间(UTC):`2026-09-14T03:39:27+00:00` · as-of `2026-09-14`
- 库存快照:**可用**(host `fornax`,as-of `2026-09-14T03:38:38+00:00`)

契约 **66** · 已落盘 **53** · 仅声明 **13** | 新鲜 **0** · 陈旧 **0** · SLA 未验证 **45** · 未知 **0** | 抓取失败 **0**

## 怎么读本页

四(或五)块快照叠在一起:**契约声明** → **fornax 是否真落盘** → **按市场汇总** → **新鲜度 vs SLA** →(有对账 JSON 时)**跨源交叉验证**。表头列名保持英文标识符(`id` / `match_key` / `lag(d)` …)——与 `config/data_contracts/*.yaml` 字段同构,重跑生成器会覆盖表体,**勿手改单元格**。读结论时优先看摘要行与「陈旧告警」;细节轴再下钻 YAML / `quant data-contracts`。

## 1. 数据契约(Data Contracts)

| id | market | source | stage | grain | coverage | cadence | PIT | SLA(d) | schema(#) | owner |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| cftc.cot | US (CFTC) | cftc_socrata | raw | contract_code x report_date | 1986-01-15 → rolling | event | yes | 21 | 9 | macro-data |
| cn.akshare.increment | CN (A股) | akshare | bars | code x date | 2026-06-27 → rolling | daily | yes | 5 | 6 | cn-data |
| cn.billboard | CN (A股) | jqdata | raw | code x day x seat | 2005-01-04 → rolling | event | yes | 60 | 7 | cn-data |
| cn.call_auction | CN (A股) | jqdata | raw | code x time | 2016-01-04 → rolling | daily | yes | 45 | 9 | cn-data |
| cn.concepts | CN (A股) | jqdata | raw | concept_code x code | 2005-01-01 → rolling | static | no | — | 2 | cn-data |
| cn.finance_extra | CN (A股) | jqdata | raw | code x change_date | 2005-01-01 → rolling | event | yes | 120 | 6 | cn-data |
| cn.financials | CN (A股) | jqdata | raw | code x statDate (pubDate-aligned) | 2005-01-01 → rolling | event | yes | 120 | 3 | cn-data |
| cn.fund_nav | CN (A股) | jqdata | raw | code x date | 2005-01-04 → rolling | daily | yes | 45 | 4 | cn-data |
| cn.index_components | CN (A股) | jqdata | raw | index x code x date | 2005-05-09 → rolling | daily | yes | 90 | 2 | cn-data |
| cn.index_daily | CN (A股) | jqdata | raw | code x date | 2005-01-04 → rolling | daily | no | 45 | 7 | cn-data |
| cn.industry_pit | CN (A股) | jqdata | raw | code x date | 2005-01-04 → rolling | daily | yes | 90 | 7 | cn-data |
| cn.mtss | CN (A股) | jqdata | raw | sec_code x date | 2010-03-31 → rolling | daily | yes | 45 | 6 | cn-data |
| cn.northbound_hold | CN (A股) | akshare | raw | code x date x institution | 2014-11-17 → 2024-08-16 | static | yes | — | 5 | cn-data |
| cn.price | CN (A股) | jqdata | raw | code x date | 2005-01-04 → rolling | daily | yes | 45 | 12 | cn-data |
| cn.valuation | CN (A股) | jqdata | raw | code x date | 2005-01-04 → rolling | daily | yes | 45 | 11 | cn-data |
| crypto.funding | Crypto | binance_vision | raw | symbol x funding_time | 2020-01-01 → rolling | event | yes | 45 | 5 | xa-data |
| crypto.prices | Crypto | crossasset | raw | coin x date | 2019-01-01 → rolling | daily | no | 14 | 2 | xa-data |
| eodhd.bulk_eod | eodhd | eodhd | raw | exchange x date (all tickers) | rolling → rolling | daily | no | 3 | 9 | us-data |
| eodhd.exchanges | eodhd | eodhd | raw | exchange | rolling → rolling | monthly | no | 45 | 4 | us-data |
| eodhd.global_eod | eodhd | eodhd | raw | exchange x code x date | rolling → rolling | daily | no | 4 | 7 | us-data |
| fx.eodhd_daily | FX | eodhd_shared | raw | code x date | 2001-01-02 → rolling | daily | yes | 14 | 7 | fx-data |
| fx.ibkr_daily | FX | eodhd_shared | raw | pair x date | 1971-01-04 → rolling | daily | yes | 14 | 7 | fx-data |
| fx.ibkr_intraday | FX | eodhd_shared | raw | pair x datetime | 2020-10-11 → rolling | hourly | yes | 14 | 6 | fx-data |
| fx.rates | FX | crossasset | raw | pair x date | 2001-01-01 → rolling | daily | no | 30 | 2 | xa-data |
| global.eod_all_exchanges | Global | eodhd_shared | raw | code x date | 2000-01-03 → rolling | daily | yes | 14 | 7 | global-data |
| global.equity | Global | crossasset | raw | ticker x date (per country) | 2004-01-01 → rolling | daily | no | 30 | 2 | xa-data |
| global.intraday_1h_shared | Global | eodhd_shared | raw | exchange x code x datetime | 2020-10-12 → rolling | hourly | yes | 7 | 6 | global-data |
| macro.flow | Macro | macro_catalog | raw | series_id x date | 1999-01-01 → rolling | daily | yes | 45 | 2 | macro-data |
| macro.indicators_shared | Macro | eodhd_shared | raw | country x indicator x date | 1960-12-31 → 2025-12-31 | event | no | 400 | 7 | macro-data |
| macro.vintage | Macro | alfred | raw | series_id x date x vintage | 1948-01-01 → rolling | daily | yes | — | 2 | macro-data |
| openbb.equity_5m | OpenBB | openbb | raw | symbol x datetime | rolling ~60d → rolling | minute | no | — | 6 | data-platform |
| openbb.equity_hist | OpenBB | openbb | raw | symbol x date | 1980-01-01 → rolling | daily | no | — | 6 | data-platform |
| openbb.facade | OpenBB | openbb | raw | provider x dataset x symbol x date | 1970-01-01 → rolling | mixed | no | — | 2 | data-platform |
| openbb.macro_fred | OpenBB | openbb | raw | series_id x date | 1919-01-01 → rolling | daily | no | — | 3 | macro-data |
| us.calendar_earnings | US | eodhd_shared | raw | code x report_date | 2014-10-31 → rolling | event | no | 14 | 9 | us-data |
| us.corporate_actions | US | eodhd_shared | raw | code x effective date | 2012-05-09 → rolling | event | yes | 45 | 2 | global-data |
| us.dividends | US | eodhd | raw | code x ex_date | 1999-01-01 → rolling | event | yes | 30 | 2 | us-data |
| us.economic_events | US | eodhd_shared | raw | country x type x date | 2019-05-23 → rolling | event | no | 30 | 10 | macro-data |
| us.edgar_fundamentals | US | edgar | raw | cik x tag x period_end x filed | 2010-01-01 → rolling | event | yes | 240 | 9 | us-data |
| us.eod | US | eodhd | raw | code x date | 1999-11-18 → rolling | daily | yes | 14 | 7 | us-data |
| us.fund_nav | US | eodhd | raw | code x date | rolling → rolling | daily | no | 4 | 7 | us-data |
| us.fundamentals_snapshot | US | eodhd_shared | raw | code (one nested JSON document per ticker) | snapshot (no history axis) → 2026-08-19 | static | no | 90 | 13 | us-data |
| us.insider_form4 | US | sec | raw | accession x reporting owner x transaction row | 2006-01-01 → rolling | event | yes | 150 | 12 | us-data |
| us.insider_transactions_shared | US | eodhd_shared | raw | code x transaction row | 2012-08-10 → rolling | event | yes | 30 | 15 | us-data |
| us.intraday | US | eodhd | raw | code x datetime | rolling ~120d → rolling | minute | yes | 14 | 7 | us-data |
| us.intraday_1h_shared | US | eodhd_shared | raw | code x datetime | 2020-10-12 → rolling | hourly | yes | 7 | 6 | us-data |
| us.ipo | US | stockanalysis | raw | one US listing event (symbol x ipo_date) | 2019-01-01 → rolling | event | yes | 3 | 6 | us-data |
| us.issuance | US | sec | raw | one EDGAR issuance filing (accession) | 1994-01-01 → rolling | event | yes | 2 | 6 | us-data |
| us.liquidity_rank_shared | US | eodhd_shared | raw | symbol (US, one row per code) | snapshot (no history axis) → 2026-09-03 | static | no | 90 | 4 | us-data |
| us.news | US | eodhd | raw | code x article | 2015-01-01 → rolling | event | yes | 14 | 7 | us-data |
| us.news_sentiment | US | eodhd | raw | code x date | 2015-01-01 → rolling | event | yes | 35 | 3 | us-data |
| us.news_sentiment_shared | US | eodhd_shared | raw | code x date | 2026-08-03 → rolling | daily | yes | 7 | 4 | us-data |
| us.options_eod | US | eodhd_shared | raw | contract x tradetime | 2023-11-01 → rolling | daily | yes | 14 | 19 | us-data |
| us.search_trends | US | pytrends | raw | keyword x observation date x pull as_of (snapshot) | rolling → rolling | snapshot | yes | 7 | 4 | us-data |
| us.short_interest | US | finra | raw | symbol x settlement_date | 2017-12-29 → rolling | event | yes | 30 | 11 | us-data |
| us.short_volume | US | finra | raw | symbol x date | 2018-09-04 → rolling | daily | yes | 5 | 6 | us-data |
| us.symbol_change_history | US | eodhd_shared | raw | old_symbol x effective | 2021-04-05 → rolling | event | yes | 30 | 5 | us-data |
| us.symbol_lists | US | eodhd | raw | exchange x code | 2004-01-01 → rolling | static | no | 90 | 3 | us-data |
| xa.bonds | XA (跨资产) | eodhd_shared | raw | code x date | 1987-01-05 → rolling | daily | yes | 14 | 7 | xa-data |
| xa.cn_futures | XA (跨资产) | crossasset | raw | contract x date | 2016-01-01 → rolling | daily | yes | 45 | 8 | xa-data |
| xa.cn_options | XA (跨资产) | crossasset | raw | option_code x date | 2015-01-01 → rolling | daily | yes | 45 | 7 | xa-data |
| xa.commodities | XA (跨资产) | crossasset | raw | product x date (date is the DatetimeIndex) | 2000-01-01 → rolling | daily | yes | 60 | 1 | xa-data |
| xa.economic_events_consolidated | XA (跨资产) | eodhd_shared | raw | country x type x date | 2019-01-01 → rolling | event | no | 14 | 10 | macro-data |
| xa.index_components_snapshot | XA (跨资产) | eodhd_shared | raw | index (one nested JSON document per index) | snapshot (no history axis) → 2026-09-03 | static | no | 90 | 2 | global-data |
| xa.indices | XA (跨资产) | eodhd_shared | raw | code x date | 1999-12-28 → rolling | daily | yes | 14 | 7 | xa-data |
| xa.symbol_master_shared | XA (跨资产) | eodhd_shared | raw | symbol (one row per exchange-listed code) | snapshot (no history axis) → 2026-09-03 | static | no | 90 | 9 | global-data |

## 2. 数据可达性(Reachability)

契约声明了,fornax 上是否真的落了盘。`match_key` 是命中的库存轴。

| id | materialized | match_key | files | MB | min_date | max_date |
| --- | --- | --- | --- | --- | --- | --- |
| cftc.cot | ❌ | — | — | — | — | — |
| cn.akshare.increment | ✅ | cn.akshare.increment | 6432 | 3704.6 | — | — |
| cn.billboard | ✅ | cn.billboard | 22 | 112.8 | — | — |
| cn.call_auction | ✅ | cn.call_auction | 11 | 536.2 | — | — |
| cn.concepts | ✅ | cn.concepts | 2 | 0.1 | — | — |
| cn.finance_extra | ✅ | cn.finance_extra | 5 | 164.6 | — | — |
| cn.financials | ✅ | cn.financials | 4 | 242.5 | — | — |
| cn.fund_nav | ✅ | cn.fund_nav | 22 | 19.4 | — | — |
| cn.index_components | ✅ | cn.index_components | 4 | 0.2 | — | — |
| cn.index_daily | ✅ | cn.index_daily | 732 | 137.1 | — | — |
| cn.industry_pit | ✅ | cn.industry_pit | 1 | 5.8 | — | — |
| cn.mtss | ✅ | cn.mtss | 17 | 236.4 | — | — |
| cn.northbound_hold | ✅ | cn.northbound_hold | 1740 | 101.6 | — | — |
| cn.price | ✅ | cn.price | 5522 | 979.1 | — | — |
| cn.valuation | ✅ | cn.valuation | 22 | 1219.0 | — | — |
| crypto.funding | ❌ | — | — | — | — | — |
| crypto.prices | ✅ | crypto.prices | 10 | 63.1 | — | — |
| eodhd.bulk_eod | ❌ | — | — | — | — | — |
| eodhd.exchanges | ✅ | eodhd.exchanges | 71 | 29.7 | — | — |
| eodhd.global_eod | ✅ | eodhd.global_eod | 91842 | 5878.7 | — | — |
| fx.eodhd_daily | ✅ | fx.eodhd_daily | 994 | 207.1 | — | — |
| fx.ibkr_daily | ✅ | fx.ibkr_daily | 113 | 35.7 | — | — |
| fx.ibkr_intraday | ✅ | fx.ibkr_intraday | 113 | 107.3 | — | — |
| fx.rates | ✅ | fx.rates | 9 | 290.3 | — | — |
| global.eod_all_exchanges | ✅ | global.eod_all_exchanges | 195956 | 19932.7 | — | — |
| global.equity | ✅ | global.equity | 2916 | 2342.0 | — | — |
| global.intraday_1h_shared | ✅ | global.intraday_1h_shared | 77729 | 11999.5 | — | — |
| macro.flow | ❌ | — | — | — | — | — |
| macro.indicators_shared | ✅ | macro.indicators_shared | 25 | 0.4 | — | — |
| macro.vintage | ✅ | macro.vintage | 70 | 3.6 | — | — |
| openbb.equity_5m | ❌ | — | — | — | — | — |
| openbb.equity_hist | ❌ | — | — | — | — | — |
| openbb.facade | ❌ | — | — | — | — | — |
| openbb.macro_fred | ❌ | — | — | — | — | — |
| us.calendar_earnings | ✅ | us.calendar_earnings | 49 | 31.1 | — | — |
| us.corporate_actions | ✅ | us.corporate_actions | 186422 | 513.0 | — | — |
| us.dividends | ✅ | us.dividends | 24249 | 213.6 | — | — |
| us.economic_events | ✅ | us.economic_events | 17 | 0.1 | — | — |
| us.edgar_fundamentals | ✅ | us.edgar_fundamentals | 65 | 5576.2 | — | — |
| us.eod | ✅ | us.eod | 91842 | 5878.7 | — | — |
| us.fund_nav | ✅ | us.fund_nav | 87142 | 5171.2 | — | — |
| us.fundamentals_snapshot | ✅ | us.fundamentals_snapshot | 17995 | 539.5 | — | — |
| us.insider_form4 | ✅ | us.insider_form4 | 82 | 1060.1 | — | — |
| us.insider_transactions_shared | ✅ | us.insider_transactions_shared | 3650 | 37.7 | — | — |
| us.intraday | ✅ | us.intraday | 1633 | 1642.2 | — | — |
| us.intraday_1h_shared | ✅ | us.intraday_1h_shared | 23555 | 2921.2 | — | — |
| us.ipo | ❌ | — | — | — | — | — |
| us.issuance | ❌ | — | — | — | — | — |
| us.liquidity_rank_shared | ✅ | us.liquidity_rank_shared | 87 | 14.3 | — | — |
| us.news | ✅ | us.news | 501 | 2848.0 | — | — |
| us.news_sentiment | ✅ | us.news_sentiment | 501 | 28.0 | — | — |
| us.news_sentiment_shared | ✅ | us.news_sentiment_shared | 7099 | 23.4 | — | — |
| us.options_eod | ✅ | us.options_eod | 2574 | 3831.1 | — | — |
| us.search_trends | ❌ | — | — | — | — | — |
| us.short_interest | ❌ | — | — | — | — | — |
| us.short_volume | ❌ | — | — | — | — | — |
| us.symbol_change_history | ✅ | us.symbol_change_history | 2 | 0.6 | — | — |
| us.symbol_lists | ✅ | us.symbol_lists | 71 | 29.7 | — | — |
| xa.bonds | ✅ | xa.bonds | 240 | 35.2 | — | — |
| xa.cn_futures | ✅ | xa.cn_futures | 190 | 37.1 | — | — |
| xa.cn_options | ✅ | xa.cn_options | 12 | 787.6 | — | — |
| xa.commodities | ✅ | xa.commodities | 25 | 0.5 | — | — |
| xa.economic_events_consolidated | ✅ | xa.economic_events_consolidated | 2 | 0.6 | — | — |
| xa.index_components_snapshot | ✅ | xa.index_components_snapshot | 1662 | 6.5 | — | — |
| xa.indices | ✅ | xa.indices | 1667 | 327.0 | — | — |
| xa.symbol_master_shared | ✅ | xa.symbol_master_shared | 87 | 14.3 | — | — |

## 3. 归档库存 x 市场(Inventory x Market)

| market | #contracts | #materialized | files | MB | min_date | max_date |
| --- | --- | --- | --- | --- | --- | --- |
| CN (A股) | 14 | 14 | 14536 | 7459.4 | — | — |
| Crypto | 2 | 1 | 10 | 63.1 | — | — |
| FX | 4 | 4 | 1229 | 640.4 | — | — |
| Global | 3 | 3 | 276601 | 34274.2 | — | — |
| Macro | 3 | 2 | 95 | 4.0 | — | — |
| OpenBB | 4 | 0 | 0 | 0.0 | — | — |
| US | 24 | 19 | 447536 | 30359.7 | — | — |
| US (CFTC) | 1 | 0 | 0 | 0.0 | — | — |
| XA (跨资产) | 8 | 8 | 3885 | 1208.8 | — | — |
| eodhd | 3 | 2 | 91913 | 5908.4 | — | — |

## 4. 数据监控(Monitoring / Freshness)

每个 rolling 契约的新鲜度:**轴上最后一条观测**(`max_date`)vs 契约声明的 `freshness_sla_days`。

**轴 ≠ 归档端点**:`last_fetched` 是 cron 最后一次拉端点的时间,**不作新鲜度证据** —— 端点天天照拉、轴上数据早已停更(vendor 停发 / schema 变了)是最危险的情形,看起来一切正常。拿不到 `max_date`(或匹配到的是被多个契约共用的归档目录,那是端点不是轴)一律记 🟠 **endpoint-only**:SLA **未被验证**,而未验证的 SLA 不算达标。⚪ **declared-only** = 契约声明了 SLA,但 fornax 上没有落盘,同样**没有**被验证过。

| id | freshness | lag(d) | SLA(d) | max_date(轴) | last_fetched(端点) |
| --- | --- | --- | --- | --- | --- |
| cftc.cot | ⚪ declared-only | — | 21 | — | — |
| cn.akshare.increment | 🟠 endpoint-only | — | 5 | — | 2026-08-17 |
| cn.billboard | 🟠 endpoint-only | — | 60 | — | 2026-08-17 |
| cn.call_auction | 🟠 endpoint-only | — | 45 | — | 2026-08-17 |
| cn.concepts | 🔵 frozen | — | — | — | 2026-07-06 |
| cn.finance_extra | 🟠 endpoint-only | — | 120 | — | 2026-08-17 |
| cn.financials | 🟠 endpoint-only | — | 120 | — | 2026-06-28 |
| cn.fund_nav | 🟠 endpoint-only | — | 45 | — | 2026-08-17 |
| cn.index_components | 🟠 endpoint-only | — | 90 | — | 2026-06-28 |
| cn.index_daily | 🟠 endpoint-only | — | 45 | — | 2026-08-17 |
| cn.industry_pit | 🟠 endpoint-only | — | 90 | — | 2026-07-06 |
| cn.mtss | 🟠 endpoint-only | — | 45 | — | 2026-08-17 |
| cn.northbound_hold | 🔵 frozen | — | — | — | 2026-07-12 |
| cn.price | 🟠 endpoint-only | — | 45 | — | 2026-08-17 |
| cn.valuation | 🟠 endpoint-only | — | 45 | — | 2026-08-17 |
| crypto.funding | ⚪ declared-only | — | 45 | — | — |
| crypto.prices | 🟠 endpoint-only | — | 14 | — | 2026-06-29 |
| eodhd.bulk_eod | ⚪ declared-only | — | 3 | — | — |
| eodhd.exchanges | 🟠 endpoint-only | — | 45 | — | 2026-07-19 |
| eodhd.global_eod | 🟠 endpoint-only | — | 4 | — | 2026-07-19 |
| fx.eodhd_daily | 🟠 endpoint-only | — | 14 | — | 2026-08-22 |
| fx.ibkr_daily | 🟠 endpoint-only | — | 14 | — | 2026-08-17 |
| fx.ibkr_intraday | 🟠 endpoint-only | — | 14 | — | 2026-08-17 |
| fx.rates | 🟠 endpoint-only | — | 30 | — | 2026-06-29 |
| global.eod_all_exchanges | 🟠 endpoint-only | — | 14 | — | 2026-09-02 |
| global.equity | 🟠 endpoint-only | — | 30 | — | 2026-06-29 |
| global.intraday_1h_shared | 🟠 endpoint-only | — | 7 | — | 2026-09-10 |
| macro.flow | ⚪ declared-only | — | 45 | — | — |
| macro.indicators_shared | 🔵 frozen | — | 400 | — | 2026-08-17 |
| macro.vintage | 🔵 frozen | — | — | — | 2026-08-02 |
| openbb.equity_5m | ⚪ declared-only | — | — | — | — |
| openbb.equity_hist | ⚪ declared-only | — | — | — | — |
| openbb.facade | ⚪ declared-only | — | — | — | — |
| openbb.macro_fred | ⚪ declared-only | — | — | — | — |
| us.calendar_earnings | 🟠 endpoint-only | — | 14 | — | 2026-08-17 |
| us.corporate_actions | 🟠 endpoint-only | — | 45 | — | 2026-08-20 |
| us.dividends | 🟠 endpoint-only | — | 30 | — | 2026-07-19 |
| us.economic_events | 🟠 endpoint-only | — | 30 | — | 2026-08-17 |
| us.edgar_fundamentals | 🟠 endpoint-only | — | 240 | — | 2026-07-14 |
| us.eod | 🟠 endpoint-only | — | 14 | — | 2026-07-19 |
| us.fund_nav | 🟠 endpoint-only | — | 4 | — | 2026-07-19 |
| us.fundamentals_snapshot | 🔵 frozen | — | 90 | — | 2026-08-24 |
| us.insider_form4 | 🟠 endpoint-only | — | 150 | — | 2026-07-14 |
| us.insider_transactions_shared | 🟠 endpoint-only | — | 30 | — | 2026-09-14 |
| us.intraday | 🟠 endpoint-only | — | 14 | — | 2026-07-13 |
| us.intraday_1h_shared | 🟠 endpoint-only | — | 7 | — | 2026-08-23 |
| us.ipo | ⚪ declared-only | — | 3 | — | — |
| us.issuance | ⚪ declared-only | — | 2 | — | — |
| us.liquidity_rank_shared | 🔵 frozen | — | 90 | — | 2026-09-03 |
| us.news | 🟠 endpoint-only | — | 14 | — | 2026-07-25 |
| us.news_sentiment | 🟠 endpoint-only | — | 35 | — | 2026-07-19 |
| us.news_sentiment_shared | 🟠 endpoint-only | — | 7 | — | 2026-09-14 |
| us.options_eod | 🟠 endpoint-only | — | 14 | — | 2026-09-03 |
| us.search_trends | ⚪ declared-only | — | 7 | — | — |
| us.short_interest | ⚪ declared-only | — | 30 | — | — |
| us.short_volume | ⚪ declared-only | — | 5 | — | — |
| us.symbol_change_history | 🟠 endpoint-only | — | 30 | — | 2026-09-14 |
| us.symbol_lists | 🟠 endpoint-only | — | 90 | — | 2026-07-19 |
| xa.bonds | 🟠 endpoint-only | — | 14 | — | 2026-08-17 |
| xa.cn_futures | 🟠 endpoint-only | — | 45 | — | 2026-08-17 |
| xa.cn_options | 🟠 endpoint-only | — | 45 | — | 2026-08-17 |
| xa.commodities | 🟠 endpoint-only | — | 60 | — | 2026-06-28 |
| xa.economic_events_consolidated | 🟠 endpoint-only | — | 14 | — | 2026-09-14 |
| xa.index_components_snapshot | 🔵 frozen | — | 90 | — | 2026-09-03 |
| xa.indices | 🟠 endpoint-only | — | 14 | — | 2026-08-17 |
| xa.symbol_master_shared | 🔵 frozen | — | 90 | — | 2026-09-03 |

### SLA 未验证(endpoint-only)

这些轴在 fornax 上有文件、端点也在跑,但**没有可归属于本轴的观测日期**,因此它们的 `freshness_sla_days` 从未被真正检验过。要么让归档扫描按**轴**(而非目录)上报 `max_date`,要么承认这条轴的新鲜度处于未知状态。

| id | match_key | SLA(d) | last_fetched(端点) |
| --- | --- | --- | --- |
| cn.akshare.increment | cn.akshare.increment | 5 | 2026-08-17 |
| cn.billboard | cn.billboard | 60 | 2026-08-17 |
| cn.call_auction | cn.call_auction | 45 | 2026-08-17 |
| cn.finance_extra | cn.finance_extra | 120 | 2026-08-17 |
| cn.financials | cn.financials | 120 | 2026-06-28 |
| cn.fund_nav | cn.fund_nav | 45 | 2026-08-17 |
| cn.index_components | cn.index_components | 90 | 2026-06-28 |
| cn.index_daily | cn.index_daily | 45 | 2026-08-17 |
| cn.industry_pit | cn.industry_pit | 90 | 2026-07-06 |
| cn.mtss | cn.mtss | 45 | 2026-08-17 |
| cn.price | cn.price | 45 | 2026-08-17 |
| cn.valuation | cn.valuation | 45 | 2026-08-17 |
| crypto.prices | crypto.prices | 14 | 2026-06-29 |
| eodhd.exchanges | eodhd.exchanges | 45 | 2026-07-19 |
| eodhd.global_eod | eodhd.global_eod | 4 | 2026-07-19 |
| fx.eodhd_daily | fx.eodhd_daily | 14 | 2026-08-22 |
| fx.ibkr_daily | fx.ibkr_daily | 14 | 2026-08-17 |
| fx.ibkr_intraday | fx.ibkr_intraday | 14 | 2026-08-17 |
| fx.rates | fx.rates | 30 | 2026-06-29 |
| global.eod_all_exchanges | global.eod_all_exchanges | 14 | 2026-09-02 |
| global.equity | global.equity | 30 | 2026-06-29 |
| global.intraday_1h_shared | global.intraday_1h_shared | 7 | 2026-09-10 |
| us.calendar_earnings | us.calendar_earnings | 14 | 2026-08-17 |
| us.corporate_actions | us.corporate_actions | 45 | 2026-08-20 |
| us.dividends | us.dividends | 30 | 2026-07-19 |
| us.economic_events | us.economic_events | 30 | 2026-08-17 |
| us.edgar_fundamentals | us.edgar_fundamentals | 240 | 2026-07-14 |
| us.eod | us.eod | 14 | 2026-07-19 |
| us.fund_nav | us.fund_nav | 4 | 2026-07-19 |
| us.insider_form4 | us.insider_form4 | 150 | 2026-07-14 |
| us.insider_transactions_shared | us.insider_transactions_shared | 30 | 2026-09-14 |
| us.intraday | us.intraday | 14 | 2026-07-13 |
| us.intraday_1h_shared | us.intraday_1h_shared | 7 | 2026-08-23 |
| us.news | us.news | 14 | 2026-07-25 |
| us.news_sentiment | us.news_sentiment | 35 | 2026-07-19 |
| us.news_sentiment_shared | us.news_sentiment_shared | 7 | 2026-09-14 |
| us.options_eod | us.options_eod | 14 | 2026-09-03 |
| us.symbol_change_history | us.symbol_change_history | 30 | 2026-09-14 |
| us.symbol_lists | us.symbol_lists | 90 | 2026-07-19 |
| xa.bonds | xa.bonds | 14 | 2026-08-17 |
| xa.cn_futures | xa.cn_futures | 45 | 2026-08-17 |
| xa.cn_options | xa.cn_options | 45 | 2026-08-17 |
| xa.commodities | xa.commodities | 60 | 2026-06-28 |
| xa.economic_events_consolidated | xa.economic_events_consolidated | 14 | 2026-09-14 |
| xa.indices | xa.indices | 14 | 2026-08-17 |

---

重新生成:`uv run quant warehouse-report --inventory research/warehouse_inventory.json`(离 fornax 省略 `--inventory` 即得声明视图)。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [数据管线 raw→bars→panel](data-pipeline.md) · [数据治理:契约](data-governance.md) |
| 下游 | [OpenBB 接入](openbb-integration.md) · [EODHD 仓库里程碑](../milestones/2026-07-19-eodhd-data-warehouse.md) |
| 同域 | [数据层与自动化](data-layer-and-automation.md) · [2 · 数据面](../architecture/data-flow.md) |
| ADR / concepts | [ADR-0002](../adr/0002-data-stages-raw-bars-panel-not-lake-layers.md) · [架构与数据流](../concepts/architecture-and-data-flow.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [能力速查](../reference/capabilities.md) · [入职 · 数据面](../engineer/index.md)
- **源码:** [`warehouse_report.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/data/warehouse_report.py) · [`reconcile/`](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/data/reconcile) · `config/data_contracts/` · CLI `quant warehouse-report` / `quant data-contracts`
- **运维:** fornax 库存 dump=`scripts/eodhd_archive.py --inventory`;跨源对账 epic=`qs-m74`(已合引擎;域报告 JSON 喂本页第 5 节)
