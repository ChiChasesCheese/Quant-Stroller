# 数据仓库状态(自动生成)

> 本页由 `quant warehouse-report` 从活数据源生成 —— **不要手改**。源:`config/data_contracts/*.yaml`(契约)+ fornax 库存快照(JSON)。重跑即刷新。

- 生成时间(UTC):`2026-07-19T02:30:16+00:00` · as-of `2026-07-19`
- 库存快照:**unavailable off-host** —— 只展示声明的契约,可达性/库存/监控列降级为 `—`。在 fornax 上用 `scripts/eodhd_archive.py --inventory` dump JSON、拉回本地后 `quant warehouse-report --inventory <path>` 重跑即可填充。

契约 **34** · 已落盘 **0** · 仅声明 **34** | 新鲜 **0** · 陈旧 **0** · 未知 **0** | 抓取失败 **0**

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
| crypto.prices | Crypto | crossasset | raw | coin x date | 2019-01-01 → rolling | daily | yes | 14 | 2 | xa-data |
| fx.rates | FX | crossasset | raw | pair x date | 2001-01-01 → rolling | daily | yes | 30 | 2 | xa-data |
| global.equity | Global | crossasset | raw | ticker x date (per country) | 2004-01-01 → rolling | daily | yes | 30 | 2 | xa-data |
| macro.vintage | Macro | alfred | raw | series_id x date x vintage | 1948-01-01 → rolling | daily | yes | — | 2 | macro-data |
| openbb.equity_hist | OpenBB | openbb | raw | symbol x date | 1980-01-01 → rolling | daily | no | — | 6 | data-platform |
| openbb.facade | OpenBB | openbb | raw | provider x dataset x symbol x date | 1970-01-01 → rolling | mixed | no | — | 2 | data-platform |
| openbb.macro_fred | OpenBB | openbb | raw | series_id x date | 1919-01-01 → rolling | daily | no | — | 3 | macro-data |
| us.dividends | US | eodhd | raw | code x ex_date | 1999-01-01 → rolling | event | yes | 30 | 2 | us-data |
| us.edgar_fundamentals | US | edgar | raw | cik x tag x period_end x filed | 2010-01-01 → rolling | event | yes | 240 | 9 | us-data |
| us.eod | US | eodhd | raw | code x date | 1999-11-18 → rolling | daily | yes | 14 | 7 | us-data |
| us.insider_form4 | US | sec | raw | accession x reporting owner x transaction row | 2006-01-01 → rolling | event | yes | 150 | 12 | us-data |
| us.intraday | US | eodhd | raw | code x datetime | rolling ~120d → rolling | minute | yes | 14 | 7 | us-data |
| us.short_interest | US | finra | raw | symbol x settlement_date | 2017-12-29 → rolling | event | yes | 30 | 11 | us-data |
| us.short_volume | US | finra | raw | symbol x date | 2018-09-04 → rolling | daily | yes | 5 | 6 | us-data |
| us.symbol_lists | US | eodhd | raw | exchange x code | 2004-01-01 → rolling | static | no | 90 | 3 | us-data |
| xa.cn_futures | XA (跨资产) | crossasset | raw | contract x date | 2016-01-01 → rolling | daily | yes | 45 | 8 | xa-data |
| xa.cn_options | XA (跨资产) | crossasset | raw | option_code x date | 2015-01-01 → rolling | daily | yes | 45 | 7 | xa-data |
| xa.commodities | XA (跨资产) | crossasset | raw | product x date (date is the DatetimeIndex) | 2000-01-01 → rolling | daily | yes | 60 | 1 | xa-data |

## 2. 数据可达性(Reachability)

契约声明了,fornax 上是否真的落了盘。`match_key` 是命中的库存轴。

| id | materialized | match_key | files | MB | min_date | max_date |
| --- | --- | --- | --- | --- | --- | --- |
| cftc.cot | ❌ | — | — | — | — | — |
| cn.akshare.increment | ❌ | — | — | — | — | — |
| cn.billboard | ❌ | — | — | — | — | — |
| cn.call_auction | ❌ | — | — | — | — | — |
| cn.concepts | ❌ | — | — | — | — | — |
| cn.finance_extra | ❌ | — | — | — | — | — |
| cn.financials | ❌ | — | — | — | — | — |
| cn.fund_nav | ❌ | — | — | — | — | — |
| cn.index_components | ❌ | — | — | — | — | — |
| cn.index_daily | ❌ | — | — | — | — | — |
| cn.industry_pit | ❌ | — | — | — | — | — |
| cn.mtss | ❌ | — | — | — | — | — |
| cn.northbound_hold | ❌ | — | — | — | — | — |
| cn.price | ❌ | — | — | — | — | — |
| cn.valuation | ❌ | — | — | — | — | — |
| crypto.funding | ❌ | — | — | — | — | — |
| crypto.prices | ❌ | — | — | — | — | — |
| fx.rates | ❌ | — | — | — | — | — |
| global.equity | ❌ | — | — | — | — | — |
| macro.vintage | ❌ | — | — | — | — | — |
| openbb.equity_hist | ❌ | — | — | — | — | — |
| openbb.facade | ❌ | — | — | — | — | — |
| openbb.macro_fred | ❌ | — | — | — | — | — |
| us.dividends | ❌ | — | — | — | — | — |
| us.edgar_fundamentals | ❌ | — | — | — | — | — |
| us.eod | ❌ | — | — | — | — | — |
| us.insider_form4 | ❌ | — | — | — | — | — |
| us.intraday | ❌ | — | — | — | — | — |
| us.short_interest | ❌ | — | — | — | — | — |
| us.short_volume | ❌ | — | — | — | — | — |
| us.symbol_lists | ❌ | — | — | — | — | — |
| xa.cn_futures | ❌ | — | — | — | — | — |
| xa.cn_options | ❌ | — | — | — | — | — |
| xa.commodities | ❌ | — | — | — | — | — |

## 3. 归档库存 x 市场(Inventory x Market)

| market | #contracts | #materialized | files | MB | min_date | max_date |
| --- | --- | --- | --- | --- | --- | --- |
| CN (A股) | 14 | 0 | 0 | 0.0 | — | — |
| Crypto | 2 | 0 | 0 | 0.0 | — | — |
| FX | 1 | 0 | 0 | 0.0 | — | — |
| Global | 1 | 0 | 0 | 0.0 | — | — |
| Macro | 1 | 0 | 0 | 0.0 | — | — |
| OpenBB | 3 | 0 | 0 | 0.0 | — | — |
| US | 8 | 0 | 0 | 0.0 | — | — |
| US (CFTC) | 1 | 0 | 0 | 0.0 | — | — |
| XA (跨资产) | 3 | 0 | 0 | 0.0 | — | — |

## 4. 数据监控(Monitoring / Freshness)

每个 rolling 契约的新鲜度:最后一条观测 vs `freshness_sla_days`。

| id | freshness | lag(d) | max_date |
| --- | --- | --- | --- |
| cftc.cot | ⚪ declared-only | — | — |
| cn.akshare.increment | ⚪ declared-only | — | — |
| cn.billboard | ⚪ declared-only | — | — |
| cn.call_auction | ⚪ declared-only | — | — |
| cn.concepts | ⚪ declared-only | — | — |
| cn.finance_extra | ⚪ declared-only | — | — |
| cn.financials | ⚪ declared-only | — | — |
| cn.fund_nav | ⚪ declared-only | — | — |
| cn.index_components | ⚪ declared-only | — | — |
| cn.index_daily | ⚪ declared-only | — | — |
| cn.industry_pit | ⚪ declared-only | — | — |
| cn.mtss | ⚪ declared-only | — | — |
| cn.northbound_hold | ⚪ declared-only | — | — |
| cn.price | ⚪ declared-only | — | — |
| cn.valuation | ⚪ declared-only | — | — |
| crypto.funding | ⚪ declared-only | — | — |
| crypto.prices | ⚪ declared-only | — | — |
| fx.rates | ⚪ declared-only | — | — |
| global.equity | ⚪ declared-only | — | — |
| macro.vintage | ⚪ declared-only | — | — |
| openbb.equity_hist | ⚪ declared-only | — | — |
| openbb.facade | ⚪ declared-only | — | — |
| openbb.macro_fred | ⚪ declared-only | — | — |
| us.dividends | ⚪ declared-only | — | — |
| us.edgar_fundamentals | ⚪ declared-only | — | — |
| us.eod | ⚪ declared-only | — | — |
| us.insider_form4 | ⚪ declared-only | — | — |
| us.intraday | ⚪ declared-only | — | — |
| us.short_interest | ⚪ declared-only | — | — |
| us.short_volume | ⚪ declared-only | — | — |
| us.symbol_lists | ⚪ declared-only | — | — |
| xa.cn_futures | ⚪ declared-only | — | — |
| xa.cn_options | ⚪ declared-only | — | — |
| xa.commodities | ⚪ declared-only | — | — |

---

重新生成:`uv run quant warehouse-report --inventory research/warehouse_inventory.json`(离 fornax 省略 `--inventory` 即得声明视图)。
