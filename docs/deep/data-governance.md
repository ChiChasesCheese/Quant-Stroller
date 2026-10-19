# 数据治理:契约、目录与健康状态

> 一句话:**读 `config/data_contracts/` 就知道每个数据集是什么、能假设什么;跑
> `scripts/data_contract_scan.py` 就知道它现在还符不符合声明。** 前者是声明,后者是体检。

一个策略号称的 alpha,很多其实是数据假象——除息缺口被当成暴跌、拆分日的幻影亏损、
幸存者偏差、把发布前的财报泄漏进回测。标准对冲基金 / 金融数据管线用**数据契约
(data contract)** 把这类问题挡在源头:每个数据集有一份声明,写清它的 schema、
覆盖区间、更新频率、复权/时区约定、PIT 正确性、以及"什么算合法"。这一页讲我们怎么
落地这套东西。

## 数据目录(先查这里,别 ssh 现探)

> **「X 有什么数据?」先读本节 + `config/data_contracts/`,不要 ssh 到 fornax 现场 `ls`。**
> 下表是 2026-10-18 一次全量盘点(qs-bx2k)的结果:fornax `~/workspace/zc/data_lake`、
> `~/dataset/*`(含 xch 维护的 EODHD 镜像)、`~/workspace/zc/quant/data`,以及 Mac 本地的
> 仓库 checkout 都扫过一遍。每行的细节(schema、坑、来源、实测日期)在对应 YAML 里;本节是
> 索引。机器读法:`uv run quant data-contracts --json`。发现表里没有的数据集 → 按下面
> 「加一个新数据集」补一份契约,而不是只在某个研究脚本里记一笔。

**新鲜度总览(2026-10-18 实测)——绝大多数轴已停更:**

| 根 | 停在哪 | 原因 |
|---|---|---|
| 自有 EODHD lake `data_lake/raw/eodhd` | 数据到 2026-07-02~10,最后写入 2026-07-19 | 旧 EODHD key 失效后无人续 |
| xch 的 EODHD 镜像 `~/dataset/eodhd` | eod 到 2026-09-22;多数轴最后写入 2026-08-17 ~ 09-24 | xch 的每日 US bulk 任务自 2026-09 下旬起每天 HTTP 401(key 失效) |
| CN jqdata `~/dataset/cn_stock`、`cn_futures`、`cn_options` | 数据到 2026-07-31,最后写入 2026-08-17 | jqdata 拉取停止 |
| `~/dataset/{crypto_data,fx_data,stock_data,commodities}` npz/parquet | 2026-04 ~ 06 | 一次性导出,无写入者 |
| **仍在更新** | `deribit_options`(每日 2 次快照)、`~/dataset/swing/ashare/daily`(xch 工作日 cron,到 2026-10-15)、`raw/{fred,french,shiller}`(2026-10-12 拉取) | — |

**根目录 → 契约 `source`**(契约 `path` 相对于该根;权威映射在 `scripts/data_contract_scan.py`
的 `ROOTS` 与 `scripts/warehouse_inventory.py` 的 `SOURCE_ROOTS`):

| 根(fornax 除非注明) | `source` |
|---|---|
| `~/workspace/zc/data_lake/raw/eodhd` | `eodhd` |
| `~/workspace/zc/data_lake`(路径以 `raw/<vendor>/` 或 `derived/` 开头) | `edgar` `finra` `cftc_socrata` `histdata` `ibkr` `deribit` `fred` `ken_french` `shiller` |
| `~/workspace/zc/data_lake/raw` | `akshare`(northbound) |
| `~/dataset/eodhd`(xch 镜像,只读) | `eodhd_shared` |
| `~/dataset/cn_stock` | `jqdata` |
| `~/dataset`(cn_futures / cn_options / commodities / npz / swing / cn_stock_images) | `crossasset` |
| 仓库根(`market_data/` 已提交;`data/`、`.baseline_cache/` gitignored) | `repo` `macro_catalog` `alfred` `sec` `baseline` |

### 美股

| 数据 | 契约 id | 粒度 | 深度 | 最新 | 宽度 | reader |
|---|---|---|---|---|---|---|
| EOD 日线(自有 lake,含退市) | `us.eod` / `us.fund_nav` | 日 | 1980 起(AAPL) | 2026-07-02(停) | 87,142 文件 | `quant.data.raw.raw_bars` · `quant.data.panel.ohlcv_panels` |
| EOD 日线(xch 镜像,在市名单) | `global.eod_all_exchanges`(`eod/US`) | 日 | 1980 起 | 2026-09-22(冻结) | US 51,745 | 无 |
| EOD 退市名单日线(镜像) | `us.eod_delisted_shared` | 日 | 1997 起 | 2026-09-15 | 35,726 | 无 |
| **清洗版 US 普通股面板(镜像)** | `us.eod_clean_shared` | 日 | 1962-01-02 | 2026-09-15(冻结快照) | 22,903 ticker / 4,960 万行 | 无 |
| 研究/CI 基线篮子 | `us.baseline_bars` | 日 | 2004 起 | 按需 | 90 名(fornax 共享副本 44) | `quant.data.provision.baseline_close_panel` |
| 分钟/小时(自有 lake) | `us.intraday` | 1m / 5m / 1h | 1m 2026-03-10;5m 2024-11-18;1h 2020-10-12 | 2026-07-10(停) | 523 只大盘 + 12 币 + 10 FX | 无 |
| 小时线(镜像,全市场) | `us.intraday_1h_shared` | 1h | 2020-10-12 | 2026-08-21 | 23,555 | 无 |
| 分红/拆股(lake / 镜像) | `us.dividends` / `us.corporate_actions` | 事件 | 1987 起 | 2026-07 / 2026-09-24 | 24,249 / 195,670 文件 | `quant.data.raw.raw_dividends` / 无 |
| 新闻、情绪(lake) | `us.news` / `us.news_sentiment` | 事件 / 日 | 2015 | 2026-07(停) | 501 只 | `quant.data.raw.raw_news` · `quant.data.raw.raw_sentiments` |
| 情绪(镜像) | `us.news_sentiment_shared` | 日 | 2026-08-03 | 2026-09-14(停) | 7,099 | 无 |
| 期权 EOD(镜像) | `us.options_eod` | 合约×日 | 2023-11 | 2026-09-01 | 85 个标的 | 无 |
| 财报 SEC FSDS / 解析缓存 | `us.edgar_fundamentals` / `us.edgar_records_derived` | 申报事件 | 2010q1 | 2026q1 | 全 SEC | `quant.data.fundamentals.bulk.load_bulk_records` / 仅 research 脚本 |
| 内部人 Form 4 / 镜像 | `us.insider_form4` / `us.insider_transactions_shared` | 交易行 | 2006 / 2012 | 2026-03-31 / 2026-09-17 | 810 万行 / 4,088 | `quant.data.insider.store.InsiderStore` / 无 |
| 盈利日历、经济日历(镜像) | `us.calendar_earnings` · `us.economic_events` · `xa.economic_events_consolidated` | 事件 | 2014 / 2019 | 2026-08-17 写入(含未来排期) | — | 无 |
| 基本面快照、流动性排名、改名表(镜像) | `us.fundamentals_snapshot` · `us.liquidity_rank_shared` · `us.symbol_change_history` | 快照 | — | 2026-08~09 | 17,995 / 14,746 / 1,205 | 无 |
| S&P 500 PIT 成分、股本+GICS(已提交) | `us.sp500_constituents_pit` / `us.static_shares_gics` | 区间 / 快照 | 1996 / 2026-07-11 | 手动 | 1,255 / 1,203 | `quant.data.universe.SP500Universe` / `quant.data.reference.us_static_reference` |
| 代码表(lake) | `us.symbol_lists` · `eodhd.exchanges` | 交易所×代码 | — | 2026-07-19 | 70 交易所 | `quant.data.raw.raw_universe` |
| **未落盘**(只有契约) | `us.short_interest` `us.short_volume` `us.ipo` `us.issuance` `us.search_trends` `cftc.cot` | — | — | — | — | 见 YAML(按需抓取) |

### 盘中(intraday)速查 —— 「我要分钟/小时数据」

| 需求 | 用这个 | 注意 |
|---|---|---|
| 美股 1 分钟 | `us.intraday`(`raw/eodhd/intraday/1m/<CODE>.US.parquet`) | 只有 ~4 个月(2026-03-10 → 07-10),523 只大盘,已停更 |
| 美股 5 分钟 | `us.intraday`(`5m/`) | 2024-11-18 → 2026-07-10,同一批 523 只 |
| 美股 1 小时,窄而稍旧 | `us.intraday`(`1h/`) | 2020-10-12 → 2026-07-10 |
| 美股 1 小时,全市场 | `us.intraday_1h_shared` | 23,555 只,2020-10-12 → 2026-08-21,**未复权**、含大量无量尾部 |
| 非美股票 / 指数 / 加密 1 小时 | `global.intraday_1h_shared` | 22 个交易所组;CC 组 = 1,831 个加密对(BTC/ETH 从 2020-10-23) |
| FX tick(带 bid/ask) | `fx.histdata_tick` | 14 对,主要货币 2007-01 → 2026-06;35 GB |
| FX 1 分钟 | `fx.histdata_m1`(BID,按年,到 2025)/ `fx.histdata_m1q`(中间价 + 实测点差,按月,到 2026-06) | `volume` 恒 0 |
| FX 1 小时 | `fx.ib_forex`(IB,BID/ASK/MID,2005 起,112 对)· `fx.ibkr_intraday`(113 对,2020-10 起)· `fx.eodhd_1h_shared`(961 码,多为合成交叉) | IB 数据到 2026-08-18 |
| 加密分钟 | `us.intraday` 里的 `*.CC` 文件(1m 10 个、5m/1h 12 个) | 仅 BTC/ETH/SOL 等主流币,同样停在 2026-07 |
| A 股分钟 | **没有**(jqdata 只导了日线;`cn.call_auction` 只是 09:25 集合竞价快照) | — |
| 期权盘中链 | `crypto.deribit_options_chain`(BTC/ETH,每日 2 次全链快照,2026-07-23 起) | 美股/A 股期权只有日频 |

### FX / 加密 / 跨资产 / 宏观

| 数据 | 契约 id | 粒度 | 深度 | 最新 | 宽度 | reader |
|---|---|---|---|---|---|---|
| FX 日线(EODHD 镜像 / IB 映射) | `fx.eodhd_daily` / `fx.ibkr_daily` | 日 | 2001 / 1971(名义) | 2026-08-21 / 08-17 | 994 / 113 | 无 |
| FX IB 自有拉取 | `fx.ib_forex` | 1d / 1h × MID/BID/ASK | 2005-03-09 | 2026-08-18 | 112 对 | `quant.data.raw_ib.ib_forex_bars` |
| FX HistData | `fx.histdata_tick` · `fx.histdata_m1` · `fx.histdata_m1q` | tick / 1m | 2007-01 | 2026-06 | 14 对 | `quant.data.tick.histdata.HistDataQuoteSource`(m1q 无) |
| FX npz 面板 | `fx.rates` | 日 | 1999 | 2026-04-17 | 938 | `quant.data.crossasset.fx_panel` |
| 加密 npz 面板 | `crypto.prices` | 日 | 2008-12(多数 2019 起) | 2026-05-10 | 2,006 | `quant.data.crossasset.crypto_panel` |
| Deribit 期权链 | `crypto.deribit_options_chain` | 快照×合约 | 2026-07-23 | **实时** | BTC/ETH | `quant.data.options.deribit_chain.DeribitOptionChainStore` |
| 加密恐惧贪婪(已提交) | `crypto.fear_greed` | 日 | 2018-02 | 2026-07-02 | 1 | `quant.data.sentiment.store.SentimentStore` |
| 资金费率 | `crypto.funding` | 事件 | — | **未落盘** | — | `quant.data.funding.binance_vision.load_funding` |
| 全球日线(镜像,70 交易所) | `global.eod_all_exchanges` | 日 | 1980s | 2026-09-22 | 196,441 文件 | 无 |
| 全球股票 npz | `global.equity` | 日 | 1962~1995 起 | 2026-05~06 | 12 国 | `quant.data.crossasset.global_equity_panel` |
| 指数 / 国债收益率(镜像) | `xa.indices` / `xa.bonds` | 日 | 1927 / 1980 | 2026-08-14 / 08-17 | 1,667 / 240 | 无 |
| 指数成分快照、全市场代码主表(镜像) | `xa.index_components_snapshot` / `xa.symbol_master_shared` | 快照 | — | 2026-09-03 | 1,662 / 195,959 | 无 |
| 大宗商品 | `xa.commodities` | 日(仅近 1,000 天)/ 月(1992 起) | 1992 | 2026-06 | 23 | `quant.data.crossasset.commodities_panel` |
| 中国期货 连续 / 单合约 / 会员排名 | `xa.cn_futures` / `xa.cn_futures_contracts` / `xa.cn_futures_member_rank` | 日 | 2005 | 2026-07-31 | 190 / 10,579 / top-20 | `quant.data.crossasset.cn_futures_panel` · `quant.data.crossasset.cn_futures_contracts` · `quant.data.crossasset.cn_futures_member_positions` |
| 中国期权 | `xa.cn_options` | 合约×日(+greeks) | 2015-02 | 2026-07-31 | 全部上市期权 | `quant.data.crossasset.cn_options_iv_panel` |
| 宏观序列(已提交) | `macro.flow` | 日 | 1999 | 2026-08-21 | 67 序列 | `quant.data.macro.store.MacroStore` |
| FRED DTB3/DGS10、Ken French 国家收益、Shiller | `macro.fred_lake` / `xa.french_country_returns` / `macro.shiller` | 日 / 月 / 月 | 1954 / 1975 / 1871 | 2026-10(拉取) | 2 / 国家 / 1 | `quant.data.raw_carry.fred_daily` · `quant.data.raw_carry.french_country_dividend_return` · `quant.data.raw_carry.shiller_dividend_yield` |
| 因子收益(已提交) | `xa.factor_returns` | 月 | 1963 | 2026-06 | 51 序列 | `quant.data.factors.ingest.load_factors` |
| 国别宏观指标(镜像)/ ALFRED 版本 | `macro.indicators_shared` / `macro.vintage` | 年/季 | 1960 | 2025 / **未落盘** | 25 国 | 无 / `quant.data.macro.store.MacroStore` |

### A 股(jqdata,`~/dataset/cn_stock`)

数据统一到 **2026-07-31**(2026-08-17 最后写入),5,522 只(含 294 只退市)。

| 数据 | 契约 id | reader |
|---|---|---|
| 日线 OHLCV + 涨跌停 + factor | `cn.price` | `quant.data.cn_ashare.cn_price_panels` · `quant.data.cn_ashare.cn_ohlcv_panels` |
| 估值(pe/pb/市值/换手) | `cn.valuation` | `quant.data.cn_ashare.cn_axis` |
| 财报四表 / 业绩预告 / 股东户数 / 十大股东 / 分红送转 / 股本变动 | `cn.financials` / `cn.finance_extra` | `quant.data.cn_ashare.cn_axis` · `quant.data.cn_ashare.cn_fin_forecast` |
| 指数日线 / PIT 成分 / 月度权重 | `cn.index_daily` / `cn.index_components` / `cn.index_weights` | `quant.data.cn_ashare.cn_index_close` · `quant.data.cn_ashare.cn_index_components` / 无 |
| PIT 申万行业 / 当前概念 | `cn.industry_pit` / `cn.concepts` | `quant.data.cn_ashare.cn_industry_pit_long` / 无 |
| ST 标记 / 解禁日程 / 两融标的 / 两融余额 | `cn.is_st` / `cn.locked_shares` / `cn.margin_universe` / `cn.mtss` | `quant.data.cn_ashare.cn_is_st_mask` · `quant.data.cn_ashare.cn_axis` · `quant.data.cn_ashare.cn_shortable_panel` · `quant.data.cn_ashare.cn_mtss` |
| 龙虎榜 / 集合竞价 | `cn.billboard` / `cn.call_auction` | `quant.data.cn_ashare.cn_billboard` · `quant.data.cn_ashare.cn_axis` |
| 基金净值 / 基金资产配置 | `cn.fund_nav` / `cn.fund_portfolio` | 无 |
| 证券主表(含上市/退市日)+ 交易日历 | `cn.security_master` | 无 |
| 宏观(CPI/M2/PMI/利率…) | `cn.macro` | 无 |
| 北向:聚合资金流 / 个股持仓明细 | `cn.northbound_flow` / `cn.northbound_hold` | 无(持仓仅 2024-05-16 → 09-30) |
| **最新日线(xch swing 项目,活的)** | `cn.swing_daily_shared` | 无(2024-09 → 2026-10-15,5,281 只,幸存者偏差) |
| AkShare 增量(在线拉取) | `cn.akshare.increment` | `quant.data.sources.akshare_cn_src.AksharedCNSource` |
| 价格图像(CNN 训练集) | `cn.price_images_hs300` | 无 |

### 刻意不登记的目录(不是研究数据)

| 位置 | 是什么 |
|---|---|
| `~/dataset/eodhd/{eod_prev,eod_quarantine,verify,meta/*}` | xch 管线内部:修订前备份、隔离文件、对账表、账本(`meta/universe*.parquet` / `us_liquidity_rank.parquet` 已登记) |
| `~/workspace/zc/_attic`(15 GB)、`pods-run-*`、`*_ledger*`、`~/.quant`、Mac `~/.quant` | 归档 scratch / 研究账本与 papertrack 输出,不是数据源 |
| `~/aliyunpan`(4 GB) | 上传阿里云盘的备份(`cn_stock_daily_panel/` 年度面板、`eodhd_us_clean_20260917.zip`) |
| `~/ib_fx20_build` + `ib_fx20.tar.gz` | `fx.ib_forex` 20 个美元直盘的导出副本(含审计 README) |
| `~/workspace/xch/{forex,swing,eodhd,phys_datasets}`、`~/project`(87 GB)、`~/dataset/revit` | xch 的代码 / 模型 / 非金融数据集(分子、CV) |
| Mac `~/srv/data` | 家用服务器应用数据(jellyfin / open-webui / …),与量化无关 |

### 有契约、没有 reader 的数据集

src 里没有任何函数打开这些路径——只能直接 `pd.read_parquet`。补 reader 的开放票见 `bd`
(搜 "reader gaps")。最痛的几个:`us.eod_clean_shared`(唯一的清洗版无幸存者偏差美股面板)、
`us.intraday` 与 `us.intraday_1h_shared`(盘中)、`us.eod_delisted_shared`、`us.options_eod`、
`global.eod_all_exchanges`、`cn.swing_daily_shared`(唯一新鲜的 A 股日线)。

## 标准做法:五件套

生产级金融数据栈围绕五件事组织,核心是**契约**(数据生产者与消费者之间的 API):

| 件 | 回答什么 | 我们在哪 |
|---|---|---|
| **Data Contract** | 这个数据集是什么、能假设什么(schema/覆盖/复权/PIT/合法判据) | `config/data_contracts/<id>.yaml` |
| **Catalog / 数据字典** | 一共有哪些数据集,一个地方查全 | `quant data-contracts`(读上面那批 YAML) |
| **Freshness & Quality 监控** | 现实还符不符合声明(新鲜/陈旧、PASS/WARN/FAIL) | `scripts/data_contract_scan.py` → `research/data_status.md` |
| **Lineage 血缘** | 数据从哪来、怎么变形到可研究 | raw→bars→panel([ADR-0002](../adr/0002-data-stages-raw-bars-panel-not-lake-layers.md)、[数据管线](data-pipeline.md)) |
| **PIT 正确性** | 有没有前视(用了当时还看不到的值) | 契约 `pit:` 字段 + `quant.data.health.pit_violations` |

我们早就有**检查原语**——`quant.data.quality.audit_bars`(单序列质量闸:schema/OHLC/
样本量/日历缺口/staleness/异常值/幸存者)和 `quant.data.health`(跨源复权对账、
`^TNX×10` 类缩放 bug、schema 漂移、PIT 前视、全 store 扫描)。缺的是把它们**绑定到每个
真实数据集的声明层**。数据契约就是那一层。

## 一份契约长什么样

`config/data_contracts/cn_price.yaml`(A 股日线,系统里最深整合的源之一):

```yaml
id: cn.price
source: jqdata
stage: raw                 # raw / bars / panel —— 见 data-pipeline.md
path: daily/price/{code}.parquet
grain: code x date         # 主键
schema:                    # 列 -> 粗粒度类型(float/int/object/datetime/bool)
  date: datetime
  close: float
  pre_close: float
  paused: float
  factor: float
coverage: {start: '2005-01-04', end: rolling}   # end=rolling 表示活数据集
cadence: daily
freshness_sla_days: 45     # 最后一条最多能落后 asof 多少天,超了 = FAIL
adjustment: pre_close total-return (factor=1.0 no-op; close/pre_close-1 是真收益)
timezone: Asia/Shanghai
pit: true                  # point-in-time 正确、无前视
legality: {min_rows: 200, min_years: 1}         # 合法判据阈值
provenance: jqdata export, 每个 .XSHE/.XSHG 一个 parquet(5511 只)
owner: cn-data
notes: A 股 bars 源(CNStockSource)。paused 日必须丢;raw close.pct_change() 会把除息
  缺口记成暴跌 —— 用 pre_close。
```

`notes` 和 `adjustment` 是"给未来的自己/agent 的话":**用错这个数据集的典型翻车方式**
写在这里,一读就避开。

## 两个入口

**声明(永远可用、离线):**

```bash
uv run quant data-contracts              # 全目录一览:id/source/stage/PIT/SLA/覆盖
uv run quant data-contracts --id cn.price   # 单个契约完整 JSON
uv run quant data-contracts --json          # 整个目录 JSON(agent 直接读)
```

**健康(需要数据,所以在 fornax 跑):**

```bash
CN_DATASET=~/dataset/cn_stock PYTHONPATH=src \
  ~/miniconda3/envs/zc/bin/python scripts/data_contract_scan.py
```

它对每个契约抽一个真实文件,用 `validate_contract` **拿现实对账它自己的声明**,产出
`research/data_status.md`(+ `.json`)。校验复用 `Check`/`Severity` 词汇,所以一份契约
verdict 读起来和质量报告一模一样。

## 校验做哪些检查

`quant.data.contract.validate_contract(contract, df, *, asof, check_coverage_start)`:

1. **schema** —— 声明的列都在吗?dtype 类型对得上吗?缺列 = **FAIL**;类型漂移 = **WARN**。
2. **min_rows** —— 行数够 `legality.min_rows` 吗?不够 = **FAIL**。
3. **coverage_start** —— 抽样是否回溯到声明的 `start`(留一年余量)?晚太多 = **WARN**。
   多文件/多标的数据集抽单个分区时**跳过**这项(单个 code 的上市日说明不了全集覆盖)。
4. **freshness** —— 仅 `end: rolling` 且给了 `asof`:最后一条落后 `asof` 超过
   `freshness_sla_days` = **FAIL**(陈旧)。冻结数据集(`freshness_sla_days: null`)不查。

## 当前健康(2026-07-13 fornax 实扫)

29 个非模板契约,**全部抽样命中,大部分 OK**。建这套系统时它当场抓到 5 处真实错配并修掉(契约 path 指向了元数据表而非日频表、year-分区采样采到最早年份误报陈旧、commodities 的 date 是索引而非列)——这正是契约的价值:
**声明与现实的偏差会立刻现形**,而不是等某个策略悄悄吃了脏数据。

> (2026-10 注:上段是 07-13 首扫。最新快照 `research/data_status.md` asof **2026-10-18**
> (qs-bx2k 全量盘点后):**95 个契约,60/95 抽样**:17 OK · 4 WARN · 39 FAIL · 35 declared-only。
> FAIL 几乎全是 freshness 超 SLA——不是契约写错,而是上面「数据目录 · 新鲜度总览」里那几个根
> 都停更了;declared-only = npz/json/csv/zip/xls 不做行抽样,或契约标了 NOT MATERIALIZED。
> 以快照为准,不要引用上面的「大部分 OK」。)

完整快照见 [`research/data_status.md`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/research/data_status.md)。冻结/特例值得知道:

- `cn.northbound_hold` —— **冻结**:交易所 2024-08-16 停了陆股通每日实时披露,`end` 是定值不是 rolling。
- `fx.rates` / `crypto.prices` —— 价格面板完整,但 **carry(利率差)/ 链上(TVL/funding)缺失**——
  那是该资产类的头号 alpha 输入,开放项见 `bd ready`(勿写退役的 `research/backlog/*.md`),不是面板缺陷。
- `xa.cn_options` —— WARN:日频表 `date` 存成 object 字符串(该是 datetime),小 hygiene 提示。

## 加一个新数据集

1. 复制 `config/data_contracts/_TEMPLATE.yaml` → `<id>.yaml`,填真值(schema/coverage 从真实文件抽,
   别拍脑袋;`adjustment`/`pit`/`notes` 是策展知识)。
2. `uv run quant data-contracts` 确认它进了目录、字段无误。
   同时在上面「数据目录」对应的表里加一行(id / 粒度 / 深度 / 最新 / reader),否则下一个人还得 ssh 去找。
3. 在 fornax 跑 `scripts/data_contract_scan.py`,看它 PASS;不 PASS 说明**声明和现实对不上**——
   要么改契约(声明错了),要么这数据集真有问题(该修数据)。契约的作用就是逼这个二选一显式化。

契约放 git(声明是 canonical 共享知识);数据本身绝不进 git(见
[数据管线](data-pipeline.md) 的 raw→bars→panel 与 gitignore 约定)。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [数据管线](data-pipeline.md) · [ADR-0002](../adr/0002-data-stages-raw-bars-panel-not-lake-layers.md) |
| 下游 | [仓库状态](data-warehouse.md) · [OpenBB 接入](openbb-integration.md) |
| 同域 | [数据层与自动化](data-layer-and-automation.md) · [2 · 数据面](../architecture/data-flow.md) |
| ADR / concepts | [架构与数据流](../concepts/architecture-and-data-flow.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [能力速查](../reference/capabilities.md)
- **源码:** [`data/contract.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/data/contract.py) · [`data/quality.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/data/quality.py) · `config/data_contracts/` · CLI `quant data-contracts`
