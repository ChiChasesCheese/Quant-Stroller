# 数据仓库状态(自动生成)

> 本页由 `quant warehouse-report` 从活数据源生成 —— **不要手改**。源:`config/data_contracts/*.yaml`(契约)+ fornax 库存快照(JSON)。重跑即刷新。

- 生成时间(UTC):`2026-07-19T08:12:08+00:00` · as-of `2026-07-19`
- 库存快照:**可用**(host `fornax`,as-of `2026-07-19T08:09:08+00:00`)

契约 **40** · 已落盘 **31** · 仅声明 **9** | 新鲜 **26** · 陈旧 **2** · 未知 **0** | 抓取失败 **0**

## 怎么读本页

四(或五)块快照叠在一起:**契约声明** → **fornax 是否真落盘** → **按市场汇总** →
**新鲜度 vs SLA** →(有对账 JSON 时)**跨源交叉验证**。
表头列名保持英文标识符(`id` / `match_key` / `lag(d)` …)——与
`config/data_contracts/*.yaml` 字段同构,重跑生成器会覆盖表体,**勿手改单元格**。
读结论时优先看摘要行与「陈旧告警」;细节轴再下钻 YAML / `quant data-contracts`。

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
| eodhd.bulk_eod | eodhd | eodhd | raw | exchange x date (all tickers) | rolling → rolling | daily | no | 3 | 9 | us-data |
| eodhd.exchanges | eodhd | eodhd | raw | exchange | rolling → rolling | monthly | no | 45 | 4 | us-data |
| eodhd.global_eod | eodhd | eodhd | raw | exchange x code x date | rolling → rolling | daily | no | 4 | 7 | us-data |
| fx.rates | FX | crossasset | raw | pair x date | 2001-01-01 → rolling | daily | yes | 30 | 2 | xa-data |
| global.equity | Global | crossasset | raw | ticker x date (per country) | 2004-01-01 → rolling | daily | yes | 30 | 2 | xa-data |
| macro.vintage | Macro | alfred | raw | series_id x date x vintage | 1948-01-01 → rolling | daily | yes | — | 2 | macro-data |
| openbb.equity_hist | OpenBB | openbb | raw | symbol x date | 1980-01-01 → rolling | daily | no | — | 6 | data-platform |
| openbb.facade | OpenBB | openbb | raw | provider x dataset x symbol x date | 1970-01-01 → rolling | mixed | no | — | 2 | data-platform |
| openbb.macro_fred | OpenBB | openbb | raw | series_id x date | 1919-01-01 → rolling | daily | no | — | 3 | macro-data |
| us.dividends | US | eodhd | raw | code x ex_date | 1999-01-01 → rolling | event | yes | 30 | 2 | us-data |
| us.edgar_fundamentals | US | edgar | raw | cik x tag x period_end x filed | 2010-01-01 → rolling | event | yes | 240 | 9 | us-data |
| us.eod | US | eodhd | raw | code x date | 1999-11-18 → rolling | daily | yes | 14 | 7 | us-data |
| us.fund_nav | US | eodhd | raw | code x date | rolling → rolling | daily | no | 4 | 7 | us-data |
| us.insider_form4 | US | sec | raw | accession x reporting owner x transaction row | 2006-01-01 → rolling | event | yes | 150 | 12 | us-data |
| us.intraday | US | eodhd | raw | code x datetime | rolling ~120d → rolling | minute | yes | 14 | 7 | us-data |
| us.news | US | eodhd | raw | code x article | 2015-01-01 → rolling | event | yes | 14 | 7 | us-data |
| us.news_sentiment | US | eodhd | raw | code x date | 2015-01-01 → rolling | event | yes | 35 | 3 | us-data |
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
| cn.akshare.increment | ✅ | cn.akshare.increment | 6418 | 3674.9 | — | — |
| cn.billboard | ✅ | cn.billboard | 22 | 112.0 | — | — |
| cn.call_auction | ✅ | cn.call_auction | 11 | 529.8 | — | — |
| cn.concepts | ✅ | cn.concepts | 2 | 0.1 | — | — |
| cn.finance_extra | ✅ | cn.finance_extra | 5 | 164.0 | — | — |
| cn.financials | ✅ | cn.financials | 4 | 242.5 | — | — |
| cn.fund_nav | ✅ | cn.fund_nav | 22 | 19.1 | — | — |
| cn.index_components | ✅ | cn.index_components | 4 | 0.2 | — | — |
| cn.index_daily | ✅ | cn.index_daily | 729 | 135.6 | — | — |
| cn.industry_pit | ✅ | cn.industry_pit | 1 | 5.8 | — | — |
| cn.mtss | ✅ | cn.mtss | 17 | 234.1 | — | — |
| cn.northbound_hold | ✅ | cn.northbound_hold | 1740 | 101.6 | — | — |
| cn.price | ✅ | cn.price | 5511 | 971.4 | — | — |
| cn.valuation | ✅ | cn.valuation | 22 | 1208.5 | — | — |
| crypto.funding | ❌ | — | — | — | — | — |
| crypto.prices | ✅ | crypto.prices | 10 | 63.1 | — | — |
| eodhd.bulk_eod | ❌ | — | — | — | — | — |
| eodhd.exchanges | ✅ | eodhd.exchanges | 71 | 29.7 | — | — |
| eodhd.global_eod | ✅ | eodhd.global_eod | 91842 | 5878.7 | — | — |
| fx.rates | ✅ | fx.rates | 9 | 290.3 | — | — |
| global.equity | ✅ | global.equity | 2916 | 2342.0 | — | — |
| macro.vintage | ✅ | macro.vintage | 38 | 3.2 | — | — |
| openbb.equity_hist | ❌ | — | — | — | — | — |
| openbb.facade | ❌ | — | — | — | — | — |
| openbb.macro_fred | ❌ | — | — | — | — | — |
| us.dividends | ✅ | us.dividends | 24249 | 213.6 | — | — |
| us.edgar_fundamentals | ✅ | us.edgar_fundamentals | 65 | 5576.2 | — | — |
| us.eod | ✅ | us.eod | 91842 | 5878.7 | — | — |
| us.fund_nav | ✅ | us.fund_nav | 87142 | 5171.2 | — | — |
| us.insider_form4 | ✅ | us.insider_form4 | 82 | 1060.1 | — | — |
| us.intraday | ✅ | us.intraday | 1633 | 1642.2 | — | — |
| us.news | ❌ | — | — | — | — | — |
| us.news_sentiment | ✅ | us.news_sentiment | 501 | 28.0 | — | — |
| us.short_interest | ❌ | — | — | — | — | — |
| us.short_volume | ❌ | — | — | — | — | — |
| us.symbol_lists | ✅ | us.symbol_lists | 71 | 29.7 | — | — |
| xa.cn_futures | ✅ | xa.cn_futures | 190 | 36.9 | — | — |
| xa.cn_options | ✅ | xa.cn_options | 12 | 769.9 | — | — |
| xa.commodities | ✅ | xa.commodities | 25 | 0.5 | — | — |

## 3. 归档库存 x 市场(Inventory x Market)

| market | #contracts | #materialized | files | MB | min_date | max_date |
| --- | --- | --- | --- | --- | --- | --- |
| CN (A股) | 14 | 14 | 14508 | 7399.6 | — | — |
| Crypto | 2 | 1 | 10 | 63.1 | — | — |
| FX | 1 | 1 | 9 | 290.3 | — | — |
| Global | 1 | 1 | 2916 | 2342.0 | — | — |
| Macro | 1 | 1 | 38 | 3.2 | — | — |
| OpenBB | 3 | 0 | 0 | 0.0 | — | — |
| US | 11 | 8 | 205585 | 19599.7 | — | — |
| US (CFTC) | 1 | 0 | 0 | 0.0 | — | — |
| XA (跨资产) | 3 | 3 | 227 | 807.3 | — | — |
| eodhd | 3 | 2 | 91913 | 5908.4 | — | — |

## 4. 数据监控(Monitoring / Freshness)

每个 rolling 契约的新鲜度:最后一条观测 vs `freshness_sla_days`。

| id | freshness | lag(d) | max_date |
| --- | --- | --- | --- |
| cftc.cot | ⚪ declared-only | — | — |
| cn.akshare.increment | 🔴 stale | 12 | — |
| cn.billboard | 🟢 fresh | 13 | — |
| cn.call_auction | 🟢 fresh | 12 | — |
| cn.concepts | 🔵 frozen | — | — |
| cn.finance_extra | 🟢 fresh | 13 | — |
| cn.financials | 🟢 fresh | 21 | — |
| cn.fund_nav | 🟢 fresh | 13 | — |
| cn.index_components | 🟢 fresh | 21 | — |
| cn.index_daily | 🟢 fresh | 13 | — |
| cn.industry_pit | 🟢 fresh | 13 | — |
| cn.mtss | 🟢 fresh | 13 | — |
| cn.northbound_hold | 🔵 frozen | — | — |
| cn.price | 🟢 fresh | 21 | — |
| cn.valuation | 🟢 fresh | 21 | — |
| crypto.funding | ⚪ declared-only | — | — |
| crypto.prices | 🔴 stale | 20 | — |
| eodhd.bulk_eod | ⚪ declared-only | — | — |
| eodhd.exchanges | 🟢 fresh | 0 | — |
| eodhd.global_eod | 🟢 fresh | 0 | — |
| fx.rates | 🟢 fresh | 20 | — |
| global.equity | 🟢 fresh | 20 | — |
| macro.vintage | 🔵 frozen | — | — |
| openbb.equity_hist | ⚪ declared-only | — | — |
| openbb.facade | ⚪ declared-only | — | — |
| openbb.macro_fred | ⚪ declared-only | — | — |
| us.dividends | 🟢 fresh | 0 | — |
| us.edgar_fundamentals | 🟢 fresh | 5 | — |
| us.eod | 🟢 fresh | 0 | — |
| us.fund_nav | 🟢 fresh | 0 | — |
| us.insider_form4 | 🟢 fresh | 5 | — |
| us.intraday | 🟢 fresh | 6 | — |
| us.news | ⚪ declared-only | — | — |
| us.news_sentiment | 🟢 fresh | 0 | — |
| us.short_interest | ⚪ declared-only | — | — |
| us.short_volume | ⚪ declared-only | — | — |
| us.symbol_lists | 🟢 fresh | 0 | — |
| xa.cn_futures | 🟢 fresh | 13 | — |
| xa.cn_options | 🟢 fresh | 13 | — |
| xa.commodities | 🟢 fresh | 21 | — |

### 陈旧告警(超 SLA)

| id | lag(d) | SLA(d) | max_date |
| --- | --- | --- | --- |
| cn.akshare.increment | 12 | 5 | — |
| crypto.prices | 20 | 14 | — |

## 5. 交叉验证(Cross-validation)

同域独立源对账(收益率/复权感知):canonical 与独立 corroborator 不一致 = 有一方 vendor 复权错(MO spinoff / WMT 拆股类)。多数不一致 → canonical 可疑。

### us_eod — canonical `eodhd` vs yahoo, fmp
22 pairs · 9 flagged · **canonical suspects**: NVDA
| symbol | vs | corr | maxΔret | n_div | first divergent |
| --- | --- | --- | --- | --- | --- |
| AAPL | fmp | 0.999312 | 0.007031 | 171 | 2006-08-16, 2006-08-17, 2006-08-18 |
| MSFT | fmp | 0.999837 | 0.012821 | 6 | 2007-08-09, 2007-08-10, 2010-11-26 |
| MO | yahoo | 0.600811 | 0.200516 | 1518 | 2005-03-11, 2005-06-13, 2005-09-13 |
| WMT | fmp | 0.999676 | 0.007682 | 4 | 2017-03-07, 2017-03-08, 2017-05-09 |
| JPM | fmp | 0.999967 | 0.005798 | 7 | 2007-07-18, 2007-07-19, 2010-11-26 |
| T | fmp | 0.999044 | 0.017083 | 4 | 2017-04-05, 2017-04-06, 2017-07-05 |
| VZ | fmp | 0.99917 | 0.0249 | 9 | 2006-11-20, 2008-04-01, 2010-07-02 |
| JNJ | fmp | 0.999921 | 0.005692 | 3 | 2010-11-29, 2026-04-27, 2026-05-04 |
| NVDA | yahoo | 0.999989 | 0.00346 | 4 | 2008-01-22, 2008-01-23, 2010-11-26 |
| NVDA | fmp | 0.999702 | 0.008856 | 156 | 2016-05-13, 2016-05-17, 2016-05-18 |

### macro — canonical `eodhd` vs fred
4 对 · 1 标红
| symbol | vs | corr | maxΔret | n_div | first divergent |
| --- | --- | --- | --- | --- | --- |
| US10Y | fred | 0.99977 | 0.4577 | 171 | 2007-11-26, 2007-12-11, 2007-12-12 |

### fundamentals — canonical `edgar` vs fmp
6 pairs · 0 flagged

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
