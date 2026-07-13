# 开源/免费/冷门量化数据源全量调研(2026-07-13)

> **方法**:所有关键 API 结论均于 2026-07-13 在本机(网络全开)用 curl 实测,或引一手官方页面
> (标注来源);实测片段以「probe #N」编号附在各节,完整探针清单见文末附录。禁止凭记忆的部分
> 已显式标注「未实测」。
>
> **排序标准**(propshop lens,AUM <$0.5M):`alpha 潜力(正交于价格!)× PIT 正确性 × 接入成本`。
> 背景事实:本仓库 199 实验/70 family 已证明**日频 OHLCV 公开因子过不了 deflated-Sharpe 闸**
> (`research/multistrat5_book.md` 结论:要的是"新证据源",不是第 71 个价格因子)。因此本 survey
> 把「事件/持仓/披露类正交证据」排在任何价格 feed 之前;容量小的角落(微盘、事件驱动、月频)
> 加分;无 vintage 会 restate 的源直接降级。
>
> **PIT 评级**:**优**=不可变事件时间戳(公告接收时刻可得);**良**=已发布快照不回改,或修订可
> 忽略;**中**=有修订、vintage 部分可恢复;**差**=回溯重述且无 vintage(lookahead 地雷)。

---

## Top 5「build now」

| # | 源 / 数据 | 解锁什么 | PIT | 认证 | 接入工作量 | 对齐票 |
|---|---|---|---|---|---|---|
| 1 | **SEC EDGAR XBRL 基本面**(companyfacts/frames API + Financial Statement Data Sets) | US PEAD(时序 SUE)/quality/value——替代被否决的 EODHD $99 升档,P1 缺口直接填上 | **优**(逐 filing `filed`/`acceptanceDateTime`) | 无 key,只要 UA header | 4–6 人日 | backlog data.md「美股基本面 P1」 |
| 2 | **SEC EDGAR Form 4 内部人交易**(季度 structured zip + submissions 增量) | 内部人净买入事件因子,微盘上最强=容量恰配 | **优**(接收时间戳到秒) | 无 key | 3–4 人日 | qs-6kv 相邻(同一 EDGAR 管道) |
| 3 | **FINRA 空头双轨**:月中/月末 short interest API + Reg SHO 日度短量文件 | 做空拥挤度横截面(days-to-cover、SI 变化)+ 日度短量比 | **良**(披露即快照,不回改;须用披露日不是结算日) | 无 key(实测) | 2–3 人日 | 全新轴 |
| 4 | **Crypto 永续 funding + OI/基差**(Binance Vision 静态 dumps 2020→ + OKX/Deribit 前向) | qs-m2w 的数据腿一次解锁:funding carry + 现货-永续基差 + OI/多空比 | **优**(已结算费率,不可变) | 无 key | 2 人日 | **qs-m2w** |
| 5 | **CFTC COT 持仓报告**(Socrata API,1986→,legacy/disagg/TFF 三口径) | 跨资产持仓/对冲压力信号,配 TSMOM/商品 carry 线 | **良**(周报快照;须建模 3 天发布滞后) | 无 key(Socrata 匿名限流,免费 app token 提额) | 2 人日 | cn 商品 carry 线的 US 对照 |
| ★ | **ALFRED 宏观 vintage**(bonus:框架级 PIT 升级,1 人日) | macro 层去 lookahead:用"当时看到的值"重放 overlay | **优**(vintage=学界标准) | 免费 key(API);`alfredgraph.csv` 无 key | 1 人日 | macro 层卫生 |

**不建议现在做**(详见全量表):Google Trends(官方 API 尚在 alpha 邀请制+重整化=PIT 差)、
DefiLlama TVL(回溯重算无 vintage=PIT 差)、GDELT(处理成本高、信噪比低)、JKP 因子面板
(CC BY-NC 4.0,商用受限,只当 benchmark)、北向个股持股(2024-08-19 起降为季频,见 CN 节
——qs-d9h 需要按此改写)。

---

## Top 候选实施规格

### 1. SEC EDGAR XBRL 基本面(US PEAD / quality / value 燃料)

**为什么第一**:backlog 明文「美股基本面(ROE/成长/杠杆/SUE)EODHD $29.99 档 403,需升档——
PEAD/价值/质量从 A 股扩到美股的燃料,P1」,而升档已被用户否决。EDGAR 是免费且 PIT 更干净的
替代:每个数据点带**原始 filing 的接收时间戳**,比任何 vendor 的"报告期对齐"都诚实。CN 侧
guidance PEAD(dsr_prob 0.82,全 session 最强 lead,PR #187 in-flight)证明了「盈余惊喜×动量」
机制在本框架里活——US 侧用时序 SUE(不需要分析师预期)是同一机制的最大样本复制。

**端点(全部实测 2026-07-13)**:

- 单公司全量 facts:`https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json`
  (probe #1,200 OK;须带 `User-Agent: <email>` header,官方 fair-access 限速 10 req/s)
- 横截面单指标单期:`https://data.sec.gov/api/xbrl/frames/us-gaap/RevenueFromContractWithCustomerExcludingAssessedTax/USD/CY2025Q1.json`(probe #2,200 OK)
- 全库 bulk(每夜重建):`https://www.sec.gov/Archives/edgar/daily-index/xbrl/companyfacts.zip`
  (probe #55,200,**1.39 GB**——fornax 归档首选,增量走 API)
- 季度 Financial Statement Data Sets(num/sub/tag/pre 平表,DERA 出品):
  `https://www.sec.gov/files/dera/data/financial-statement-data-sets/2025q1.zip`(probe #56,200,128 MB)
- filing 目录+接收时刻:`https://data.sec.gov/submissions/CIK0000320193.json`(probe #3/#57):

```json
{"form": "4", "filingDate": "2026-06-17", "acceptanceDateTime": "2026-06-17T22:40:43.000Z"}
```

companyfacts 返回结构(probe #1 截断):

```json
{"cik":320193,"entityName":"Apple Inc.","facts":{"dei":{...},"us-gaap":{
  "RevenueFromContractWithCustomerExcludingAssessedTax":{"units":{"USD":[
    {"start":"2024-12-29","end":"2025-03-29","val":95359000000,
     "accn":"0000320193-25-000057","fy":2025,"fp":"Q2","form":"10-Q","filed":"2025-05-02"}
]}}}}
```

**PIT 评级:优**。每条 fact 带 `filed`(+ accn 可回查 acceptanceDateTime 到秒);重述会以**新
filing 的新 fact** 出现而不覆盖旧行——即天然自带 vintage,做 PIT 面板时按 `filed <= asof` 取
最新一条即可。这比 Compustat 的 unrestated 快照还干净。

**坑(写进 contract notes)**:① tag 漂移——同一经济量在不同公司/年份挂不同 us-gaap tag
(Revenues vs RevenueFromContractWithCustomer...),需要一张 tag 归一映射(先只做 EPS/NetIncome/
Revenues/StockholdersEquity/Assets 五个核心量,映射表 ~20 tag 起步);② fiscal 期对齐用
`start/end` 不用 `fy/fp`(后者是申报口径);③ 10 req/s 限速,首拉走 bulk zip,增量走
submissions;④ CIK↔ticker 映射用官方 `https://www.sec.gov/files/company_tickers.json`。

**契约草案** `config/data_contracts/us_edgar_fundamentals.yaml`:

```yaml
id: us.edgar_fundamentals
source: edgar
stage: raw
path: raw/edgar/companyfacts/{cik}.json   # fornax 归档 bulk zip 解包
grain: cik x tag x period_end x filed
schema:
  cik: int
  tag: object
  unit: object
  start: datetime
  end: datetime
  val: float
  form: object
  filed: datetime        # PIT 键
  accn: object
coverage: {start: '2009-06-30', end: rolling}   # XBRL 强制申报自 2009 分阶段
cadence: event
freshness_sla_days: 7
adjustment: none
timezone: UTC
pit: true
legality: {min_rows: 1000}
provenance: SEC EDGAR companyfacts bulk zip + /submissions incremental; UA header required, 10 req/s
owner: quant
notes: >-
  按 filed<=asof 取最新才是 PIT;直接用 end 期对齐=lookahead(财报晚 1-3 个月才可见)。
  tag 漂移需归一映射;fy/fp 是申报口径别当日历期。重述=新 fact 不覆盖旧行(自带 vintage)。
```

**warehouse dbt 建议**:`stg_edgar_facts`(解包+tag 归一+类型)→ `int_edgar_quarterly`
(单公司单季合并、去重述取 filed 最新)→ `fct_sue_panel`(时序 SUE:实际 EPS − 季节随机游走
预测,除以历史惊喜 std;grain = cik × announce_date)。

**待测策略假设**(文献锚 + 预注册):
1. **US PEAD(时序 SUE)**:Ball-Brown 1968 / Bernard-Thomas 1989;SUE 用 Foster-Olsen-Shevlin
   1984 的时序版(季节随机游走),不需要分析师预期。event-time 持有(公告后 1→60 交易日),
   S&P1500 或全 EDGAR universe 小盘 tilt(容量武器)。CN 侧教训直接迁移:SUE×动量复合 > 纯惊喜。
2. **质量(毛利润率)**:Novy-Marx 2013(gross profit / assets,backlog 已裁定用它别用 ROE)。
3. **应计异象**:Sloan 1996(经营应计高=空)。
- 验收:过 `run_experiment` 四闸(purged-CV/DSR/PBO + book_e2e 执行闸),OOS Sharpe ≥ 0.5 net
  @us cost_profile;n_trials 诚实计入三个假设 + 变体。
- **工作量:4–6 人日**(归档器 1 + tag 映射与 PIT 面板 2 + SUE/质量因子接 AlphaDef 1 + 闸门跑 1)。

### 2. SEC EDGAR Form 4 内部人交易

**机制**:内部人(officer/director/10% 股东)交易须在 **2 个工作日内**申报 Form 4(SOX 2002 后),
接收时刻精确到秒 → 事件因子零 lookahead。文献:Lakonishok-Lee 2001(内部人净买预测收益,小盘
最强);Cohen-Malloy-Pomorski 2012《Decoding Inside Information》(剔除 routine 交易后
opportunistic 买入 α 显著)。**小盘上最强 = 容量恰配 propshop**;月频/事件频=换手可控。

**端点(实测)**:
- 季度 structured 数据集(TSV 平表,回溯至 2006):
  `https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets/2025q1_form345.zip`
  (probe #32,200,12.8 MB/季;含 NONDERIV_TRANS 表:交易日、代码 P/S、股数、价格、持仓)
- 增量:`data.sec.gov/submissions/CIK*.json` 里 form=4 + acceptanceDateTime(probe #57,上文)
  或按日 full-index;全文搜索 `https://efts.sec.gov/LATEST/search-index?q=...&forms=4`(probe #4,200)。

**PIT 评级:优**(acceptanceDateTime;修正以 Form 4/A 新 filing 出现)。
**坑**:① 用 acceptanceDateTime 做信号可见时刻,不是 transactionDate(两者差 0–2 天,用错=
lookahead);② routine 交易(每年同月定期卖)按 Cohen et al 规则剔除;③ 10b5-1 计划交易标记
(footnote)信息弱,先不剔、当 robustness;④ Form 4/A 修正须覆盖原事件。

**契约草案** `us_insider_form4.yaml`:`grain: accession x transaction`;schema 取
NONDERIV_TRANS 核心列(`cik, trans_date, accepted_at, code(P/S), shares, price, shares_owned_after,
is_director, is_officer`);`pit: true`;notes 写「信号时刻=accepted_at,非 trans_date」。

**dbt**:`stg_form4_transactions` → `fct_insider_events`(按 cik×accepted_date 聚合净买入
$ 与人数)→ `fct_insider_panel`(月频横截面:6m 净买人数比率,NPR)。

**待测**:① 净买入比率(NPR)月频横截面 L/S(US small-cap tilt,long-only 版本对齐 cn 经验);
② opportunistic-only 事件驱动(公告后 1→90 天)。验收同上。**工作量:3–4 人日**。

### 3. FINRA 空头双轨(月度 short interest + Reg SHO 日度短量)

**端点(实测,均无 key)**:
- **short interest API**(2018→,每月两个结算日):
  `POST https://api.finra.org/data/group/otcMarket/name/equityShortInterest`(probe #6,200):

```csv
"issueSymbolIdentifier","settlementDate","issueName",...,"currentShortShareNumber",
"previousShortShareNumber","changePercent",...,"daysToCoverNumber"
"AAALF","2018-09-14","Aareal Bank AG AKT","u","Other OTC","131471","109497","20.07",...
```

- **Reg SHO 日度短量**(pipe 分隔文本,当日收盘后发布):
  `https://cdn.finra.org/equity/regsho/daily/CNMSshvol20260710.txt`(probe #5,200):

```text
Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market
20260710|A|737987.005699|629|981401.791053|B,Q,N
```

  实测保留窗口:2020-01-02 起 200,2018-01-02 已 403(probe #58/#60)——**日度短量约 6 年滚动
  可得,更深历史要靠尽早归档(前向累积,同 intraday/Polymarket 教训)**。api.finra.org 另有
  `regShoDaily` 数据集(probe #63,200 keyless,但 compareFilters 语义未验,实施时确认深度)。

**PIT 评级:良**。short interest:结算日 T,FINRA 约 T+7~9 个工作日才发布——**信号时刻必须用
发布日历**(FINRA 官网有 publication schedule),用 settlementDate 对齐=经典 lookahead。日度
短量:当日盘后发布,T+1 可用,快照不回改。

**文献锚**:Rapach-Ringgenberg-Zhou 2016(聚合 SI 是最强股权溢价预测量之一);
Boehmer-Jones-Zhang 2008(短卖者知情);Asquith-Pathak-Ritter 2005(高 SI × 低机构持仓=负 α);
days-to-cover:Hong-Li-Ni-Scheinkman-Yan 2016。**做空拥挤=借券成本代理,微盘上信息最浓**。

**契约草案**两份:`us_short_interest.yaml`(grain: symbol × settlement_date,**加发布日列**,
`pit: true` 仅当以发布日消费)与 `us_short_volume_daily.yaml`(grain: symbol × date,
notes 写「short volume ≠ short interest,是流量不是存量;分母用 TotalVolume 同源口径」)。

**dbt**:`stg_finra_si` + `stg_regsho_daily` → `fct_short_crowding_panel`(SI/float、ΔSI、
days-to-cover、日度短量比 21d 均值)。float/股本从 Top1 的 EDGAR facts 取(dei:
EntityCommonStockSharesOutstanding)——两条线共用一个 mart 的理由。

**待测**:① 高 ΔSI+高 DTC 做空/规避(long-only 版:低 SI 质量票);② 日度短量比尖峰后的
短期反转(事件频)。验收同上;成本档 us 三档照付。**工作量:2–3 人日**(归档器要今天就开始跑)。

### 4. Crypto 永续 funding-rate carry + 基差(qs-m2w 数据腿)

**端点(实测)**:
- **历史 bulk(主源)**:Binance Vision 静态 S3,无鉴权、US IP 可达(API 是 451 但静态桶不是,
  本机实测):月度 funding zip 自 **2020-01**(probe #47),
  `https://data.binance.vision/data/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-fundingRate-2026-06.zip`
  (probe #16/#34),内部 CSV:

```csv
calc_time,funding_interval_hours,last_funding_rate
1780272000001,8,0.00005703
```

- **日度 metrics zip 自 2020-09**(probe #47/#48)——**白送的 OI + 多空比**:

```csv
create_time,symbol,sum_open_interest,sum_open_interest_value,
count_toptrader_long_short_ratio,sum_toptrader_long_short_ratio,
count_long_short_ratio,sum_taker_long_short_vol_ratio
```

- **前向增量(执行所对齐)**:OKX `GET /api/v5/public/funding-rate-history?instId=BTC-USDT-SWAP`
  (probe #17,200)——但**实测只回近期,2021 老区间返回空**(probe #46)→ OKX 只能前向累积,
  历史靠 Binance dumps。Deribit `get_funding_rate_history` 实测回溯到 2019(probe #53),作
  第三对账源。现货-永续基差:现货腿用已有 raw 加密篮子,永续标记价在 Binance Vision
  `markPriceKlines`/`premiumIndexKlines` 目录(S3 同桶,未逐一实测,实施时列目录确认)。

**PIT 评级:优**(已结算 funding 是链上/所内事实,不重述)。**坑**:① funding 间隔有 8h/4h/1h
多制式,`funding_interval_hours` 列必须带上,年化时别硬编码 3×365;② Binance≠OKX 费率,回测
用 Binance 历史、执行在 OKX 的 basis risk 要在 e2e 闸标注;③ USDT 本位 vs 币本位分开。

**契约草案** `crypto_funding.yaml`:`grain: symbol x funding_time`,schema
`{funding_time: datetime, symbol: object, funding_rate: float, interval_hours: int, venue: object}`,
`pit: true`,coverage 2020-01→rolling。metrics 另一份 `crypto_perp_metrics.yaml`(OI/多空比)。

**dbt**:`stg_binance_funding` ∪ `stg_okx_funding`(venue 列)→ `fct_funding_carry_panel`
(滚动 30d 年化 funding、横截面 rank;+基差列)。

**待测**(qs-m2w 原票,做空溢价型限权卫星):① 横截面 funding carry(多低/负 funding、空高
funding,或 delta-neutral 现货+空永续收费率);② 基差 cash-and-carry。文献:Koijen-Moskowitz-
Pedersen-Vrugt 2018《Carry》;BIS《Crypto Carry》(Schmeling-Schrimpf-Todorov)。验收:
OOS Sharpe ≥ 0.5 net(taker 费+滑点),危机窗口(2021-05、2022-05/11 连环爆仓)实测,
crypto 365 年化。**工作量:2 人日**(dumps 下载器 0.5 + 契约/panel 1 + 策略脚本复用 carry 骨架 0.5)。

### 5. CFTC COT 期货持仓(Socrata API)

**端点(实测,无 key;匿名有软限流,免费 app token 提额)**:
- legacy futures-only(**1986→**,probe #61):
  `https://publicreporting.cftc.gov/resource/6dca-aqww.json?$limit=1&$order=report_date_as_yyyy_mm_dd DESC`
  (probe #7,200;字段含 `open_interest_all, noncomm_positions_long_all, comm_positions_long_all, ...`)
- disaggregated(2006→,producer/swap/managed money 四分):`72hh-3qpy`(probe #8,200)
- TFF 金融期货(dealer/asset manager/leveraged funds):`gpe5-46if`(probe #59,200)

**PIT 评级:良**。周二持仓、**周五 15:30 ET 发布**——3 天滞后必须建模(信号时刻=发布时刻);
历史修正罕见。**坑**:合约代码随交易所变动,`cftc_contract_market_code` 做主键;
positioning 要除以 OI 归一。

**文献锚**:hedging pressure:De Roon-Nijman-Veld 2000;Kang-Rouwenhorst-Tang 2020(JF,
《A Tale of Two Premiums》——commercial/non-commercial 仓位与风险溢价);managed-money 拥挤度
与趋势拥挤:Baltas-Kosowski 系列。

**用法(诚实)**:本仓库**没有 US 期货价格线**(backlog 已有「Micro 期货数据线」票挂起)——
COT 的近期用途是:① CN 商品 carry 二轮(cnfut 票)的 US 对照/拥挤度 overlay;② TSMOM sleeve
的 crowding 降权;③ 宏观层的 positioning regime 特征(macro store 一列)。作为独立 US 期货
alpha 要等期货价格线落地,别倒置依赖。

**契约草案** `us_cot.yaml`:`grain: contract_code x report_date`,加 `published_at` 列
(report_date + 官方发布日历),`pit: true`(以 published_at 消费)。
**dbt**:`stg_cot_legacy/_disagg/_tff` → `fct_cot_positioning`(净仓/OI z-score,per 合约)。
**待测**:managed-money 净仓 z-score 极端 → 商品 carry/趋势 sleeve 的仓位折减 overlay(降险
overlay 定位,和 macro 定律一致预期)。**工作量:2 人日**。

### ★ Bonus:ALFRED 宏观 vintage(1 人日,框架卫生)

- 实测:`https://alfred.stlouisfed.org/graph/alfredgraph.csv?id=UNRATE&vintage_date=2008-09-05`
  **无 key 直接返回该 vintage 的 CSV**(probe #11,列名 `UNRATE_20080905`);全 vintage 枚举走
  API(`realtime_start/realtime_end`,probe #9 确认需免费 key)。
- 用途:macro 层(UST 曲线/失业率/CPI 类)全部换成 vintage 口径重放 `MacroRegimeOverlay`,
  验证已 PASS 的 VRP/term-structure overlay 不是 revised-data artifact(市场价格类如 VIX 无
  revision 风险,受影响的是宏观统计量)。文献:Croushore-Stark 2001(real-time data 标准)。
- 契约:`macro_alfred.yaml`,grain `series_id x obs_date x vintage_date`,`pit: true`。
- MacroStore 侧加 `vintage=` 可选参数,默认最新 vintage=现状不变,PIT 模式显式 opt-in。

---

## 全量 Survey(按类别)

### A. 美股监管披露(SEC / FINRA / CFTC)

| 源 | 访问 | 认证/限速 | 历史深度 | 节奏 | PIT | License | alpha 假设(锚) | 容量匹配 | 工作量 |
|---|---|---|---|---|---|---|---|---|---|
| EDGAR XBRL companyfacts/frames | REST + 1.4GB bulk zip(probe #1/2/55) | UA header;10 req/s | 2009→(XBRL 强制起) | 事件 | **优** | 公有领域 | PEAD/质量/应计(Top1) | 小盘 tilt 可行 | 4–6d |
| EDGAR Form 4 | 季度 zip + submissions(probe #32/57) | 同上 | 2006→(structured) | 事件(T+2 申报) | **优** | 公有领域 | 内部人净买(Top2) | 微盘最强 | 3–4d |
| EDGAR 13F(机构持仓) | 季度 zip,pattern `01mar2026-31may2026_form13f.zip`(probe #44) | 同上 | 2013→structured | 季度,45 天滞后 | **优**(acceptanceDateTime) | 公有领域 | 13F 聚类=who-knows-what(qs-6kv,产出 curated insight 非 alpha family);拥挤度(Lou 2012) | 观察用 | 2–3d |
| EDGAR 8-K/S-1/财报日历 | submissions API 按 form 过滤 | 同上 | 1993→(全文 2001→) | 事件 | **优** | 公有领域 | 财报日历免费重建(8-K item 2.02 + 10-Q/K filed 日);事件研究基础设施 | — | 1–2d(附带) |
| FINRA short interest | POST api.finra.org(probe #6,keyless) | 无 key 实测可用;注册提额 | API 2018→ | 半月,发布滞后 ~T+8 | **良**(须用发布日) | FINRA ToS:内部研究 OK,禁再分发 | 做空拥挤(Top3) | 微盘信息浓 | 2–3d |
| FINRA Reg SHO 日度短量 | CDN 文本文件(probe #5) | 无 | **实测 2020→**(2018 已 403,probe #60) | 日,盘后 | **良** | 同上 | 短量比反转/情绪 | OK | (并入 Top3) |
| CFTC COT | Socrata JSON(probe #7/8/59/61) | 无 key;app token 免费提额 | **1986→** | 周(周五发布周二仓) | **良**(3 天滞后建模) | 公有领域 | hedging pressure/拥挤(Top5) | overlay 用 | 2d |
| CFTC 每周互换/其他 | 同 Socrata 域其他 dataset | 同上 | 各异 | 周 | 良 | 公有 | 边缘 | — | — |

### B. PIT 宏观 / 官方统计

| 源 | 访问 | 认证 | 历史 | 节奏 | PIT | alpha 假设 | 工作量 |
|---|---|---|---|---|---|---|---|
| **ALFRED**(FRED vintage) | REST;`alfredgraph.csv` 无 key(probe #11) | API 免费 key | vintage 大多 1990s→,部分 1960s→ | 随源序列 | **优**(vintage=金标准) | 不是新 alpha,是去 lookahead(Bonus★) | 1d |
| FRED(最新值) | REST/`fredgraph.csv` 无 key(probe #10) | 免费 key(API) | 深 | 日/月 | **中**(修订无警告——所以要 ALFRED) | 已有 macro 层部分覆盖 | 已有 |
| TreasuryDirect 拍卖 | `TA_WS/securities/auctioned?format=json`(probe #12,200) | 无 | 2008→(API) | 每次拍卖 | **优**(announcementDate/auctionDate 齐全) | 拍卖尾部/bid-to-cover→久期 regime;niche,等债券线 | 1d |
| Treasury FiscalData | REST(probe #13,200) | 无 | 各表异 | 日 | 优 | 国债发行量/TGA 流动性代理(冷门,宏观 overlay 特征) | 1d |
| EIA(能源) | REST v2 | **免费注册 key**(probe #14/20 无 key 空返回) | 深(周度库存 1982→) | 周三 10:30 发布 | **良**(周报快照;年度重述存在) | 库存惊喜→能源期货;等期货线 | 1–2d |
| USDA NASS/WASDE | REST | **免费注册 key**(probe #40) | 深 | 月(WASDE 日历固定) | **良** | 农产品基本面;等期货线 | 1–2d |

### C. 学术复制因子面板(免费、现成)

| 源 | 访问 | 覆盖 | 更新 | License | 用途定位 | 工作量 |
|---|---|---|---|---|---|---|
| **Ken French library** | 直链 zip(probe #15,200,last-modified 2026-07-01=月更) | US 因子/组合 1926→ | 月 | 免费,须引用 | 风险模型基准、因子对照;`fct_benchmark_factors` | 0.5d |
| **Open Source Asset Pricing**(Chen-Zimmermann) | Google Drive + `pip install openassetpricing`(官网核实) | 212 个已发表信号的 L/S 月收益 + 209 个 firm-level 特征(1.6GB) | 年更(2025-10 版到 2024-12) | 免费,引用;代码 GPL | **死亡地图先验**:测新想法前先查它在 CZ 面板的 post-publication 衰减;不作生产 feed(年更太慢) | 1d |
| **JKP Global Factor Data** | 官网直下(153 特征×93 国) | 深、跨国 | 年更 | **CC BY-NC 4.0——商用受限**(官网核实) | 只当学术 benchmark/交叉验证,**不进生产管道**(propshop 是商业实体,NC 条款是真实风险) | 0.5d |
| **q-factor(global-q.org)** | 直链 csv(probe #31,200) | `R_ME,R_IA,R_ROE,R_EG` 1967→ | 年更 | 免费,引用 | 风险模型第二口径 | 0.5d |

> 定位裁定:这四个是**对账/基准/先验**,不是可交易 feed(年更+发表滞后)。价值在:①我们的
> 因子实现 vs 学术口径逐位对账(类似 MO spinoff 的第二源思路);②新想法先查 CZ/JKP 的
> post-publication Sharpe,已死的别再付 n_trials。

### D. Crypto

| 源 | 访问 | 认证 | 历史 | PIT | alpha | 工作量 |
|---|---|---|---|---|---|---|
| **Binance Vision dumps** | 静态 S3(probe #16/34/47/48) | 无;US IP 可达(实测) | funding 2020-01→;metrics(OI/多空比)2020-09→;K线/trades 更深 | **优** | funding carry/基差/OI(Top4) | 2d |
| OKX 公共 API | REST(probe #17) | 无 | funding 仅近月(probe #46 空)→前向累积 | 优 | 执行所对齐腿 | 并入 Top4 |
| Deribit 公共 API | REST(probe #19/53) | 无 | 期权链现况 838 张(BTC);funding 2019→;DVOL 已 committed | 优(链快照**无历史**→前向归档) | crypto 期权轴第一步(backlog 已有 DeribitOptionChain 提级票):IV smile/put-call/偏度 | 3d(已有票) |
| DefiLlama | REST(probe #18) | 无 | TVL 2017→ | **差**(协议 adapter 改版会**回溯重算**全历史,无 vintage——著名坑) | TVL 动量/稳定币供给 regime;只当低权重特征 | 1d |
| mempool.space / blockchain.info | REST(probe #35) | 无 | 链上全史 | **优**(链上事实) | 链上活动/费率 regime(BTC 择时文献弱);低优先 | 1d |
| Etherscan | REST | **免费 key**(probe #39) | 全史 | 优 | gas/活动特征;低优先 | 1d |
| GeckoTerminal(Solana meme pool 级 5min) | REST | 无 | 池创建→ | 中(池选择偏差) | 已有 scout 票(2026-07-11),meme 微结构;高风险高维护 | 票内另计 |

### E. CN A 股(聚焦增量——jqdata 日线/财务/预告/两融/期权已有)

| 源/数据 | 访问 | 现状实测 | PIT | 增量判决 |
|---|---|---|---|---|
| **北向个股持股** | eastmoney datacenter / HKEX CCASS mutualmarket | **2024-08-19 起降为季频**(每季第 5 个交易日公布上季末持股;新闻多源确认 + CCASS 实测:请求 2026/06/30 返回 2026/03/31 快照,probe #49/50) | 季频快照,PIT 良 | **qs-d9h 必须改写**:日频面板已死;可做的是①季频 PIT 持股 panel(慢因子,类 13F);②2017→2024-08 的日频历史(唯一免费路径=第三方归档/akshare 历史缓存,官方接口已不回填)。alpha 预期下调:季频+45 天内滞后,拥挤慢信号 |
| 南向个股持股(港股通) | eastmoney `RPT_MUTUAL_HOLD_DET`(probe #51,200) | **日频仍在**(实测 HOLD_DATE=2026-07-13) | 良 | 冷门角落:南向流入 HK 小盘=可测新轴(但标的是 HK 股,需 HK 行情线) |
| 业绩预告 | eastmoney `RPT_PUBLIC_OP_NEWPREDICT`(probe #26,200,含 NOTICE_DATE/PREDICT_AMT 上下限/变动原因) | 可用 | **优**(NOTICE_DATE) | **已覆盖**——jqdata fin_forecast 同源信息,guidance PEAD in-flight(PR #187)。用途=freshness 第二源/对账,别开新轴 |
| 龙虎榜 | eastmoney | 可用 | 良 | **已判 REJECT**(2026-07-07 轴定案),别重做 |
| 融资融券 | jqdata mtss 已有 | — | — | **已判 REJECT** |
| **大宗交易** | eastmoney `RPT_DATA_BLOCKTRADE`(probe #28,200:成交价/折价率/买卖营业部) | 可用 | 良(T 日盘后) | **真增量**:折价大宗→供给压力/知情交易(文献:大宗折价与后续收益负相关);微盘信息浓,容量恰配。1–2 人日,P2 |
| **限售解禁** | eastmoney `RPT_LIFT_STAGE`(probe #29,200:FREE_DATE/解禁市值/比例) | 可用;fornax jqdata `locked_shares` 已有同类 | 优(解禁日历=事前已知) | fornax 已有 → 走既有 P2 票,eastmoney 作对账;**解禁前规避/做空受限=long-only 规避过滤**,便宜可测 |
| 巨潮/交易所直连 | cninfo webapi 需 key;交易所页面反爬 | 未深测 | — | eastmoney datacenter 已够,不另开 |

> akshare 备注(qs-d9h 的报错根因):akshare 只是 eastmoney/交易所页面的 scraper 集合,
> 函数签名随上游改版漂移——**直接打 datacenter-web.eastmoney.com 的 reportName 接口更稳**
> (本节全部实测通过,带 Referer 即可,无 key)。北向个股函数报错不是 bug 是数据没了(季频化)。

### F. 另类/行为数据

| 源 | 访问 | 认证 | 历史 | PIT | alpha(锚) | 判决 |
|---|---|---|---|---|---|---|
| **Wikipedia pageviews** | Wikimedia REST(probe #23,200) | 无(UA 即可);限速宽 | **API 2015-07→**;更早只有旧 pagecounts 原始日志 | **优**(日志不可变) | 注意力→微盘异常关注(Moat et al 2013);attention 因子文献毛 alpha 弱,但小盘+事件条件化可测 | P2,1–2d;ticker→条目名映射是主要工作 |
| Google Trends | 官方 API **alpha 邀请制**(2025-07 上线,10k points/日≈5 词/日,1800 天窗口;官方 blog 核实);pytrends=非官方易断 | 申请制 | 5 年窗 | **差**(指数按查询窗口重整化,无绝对量) | Da-Engelberg-Gao 2011(SVI→关注) | **不建议现在做**:等 API 出 alpha;做也只做低维 regime 特征 |
| GDELT | DOC API(5s/请求,probe #24)+ 15min 原始 zip(probe #42) | 无 | 2015→(v2) | **优**(文件不可变) | 新闻量/tone→风险 regime;信噪比低、工程重 | P3;若做只做 macro store 一两列 |
| Reddit | 官方 API OAuth 免费档(无历史搜索);**Arctic Shift dumps**(probe #54,repo 活跃,2026-07 仍更新) | dumps 无 key | 2005→ | 优(dumps 不可变) | WSB 情绪文献(Bradley et al 2021 复现难);历史 dumps 可做一次性死亡地图验证 | P3,不建生产管道 |
| StockTwits | 公共 REST(probe #25,200) | 无 key(浅) | 只有近 30 条/流,**无免费历史** | 差(无历史) | 情绪流需前向归档才有用 | P3 |
| App 排行/招聘 JD | 无稳定免费 API(App Annie/LinkUp 均付费);JD 可 scrape 各公司 careers(Greenhouse/Lever 公共 JSON) | — | 无历史 | 差(须自建归档) | qs-6kv 的 JD 关键词线:月度 diff 走 scrape+归档,产出 curated insight | 保持在 qs-6kv 内,不单列 |

### G. 期权免费档

| 源 | 访问 | 历史 | PIT | 判决 |
|---|---|---|---|---|
| **CBOE 延迟全链**(含 greeks/IV/OI) | `cdn.cboe.com/api/global/delayed_quotes/options/_SPX.json`(probe #21,200,15min 延迟) | **无历史——快照** | 优(快照归档后) | **今天就开归档 daemon**(同 Polymarket book 教训:唯一免费历史=自己早存);EOD 快照×核心票+指数,存 raw/cboe/ |
| **CBOE 日度 put/call** | `cdn.cboe.com/data/us/options/market_statistics/daily/2026-07-10_daily_options`(probe #43,200,JSON:总/指数/ETP/个股/VIX P/C 各一) | 按日 URL 可回溯(深度未逐日验证) | 良 | 便宜:macro store 加 `PCR_*` 列,1d;Pan-Poteshman 2006 |
| CBOE 指数史 csv | `VIX_History.csv` 1990→(probe #22) | 深 | 优 | 已有 VIX 族 committed,增量=其他指数按需 |
| Deribit 期权链 | probe #19(838 张 BTC) | 无历史→前向 | 优 | 已有提级票(backlog),crypto 期权轴第一步 |
| ORATS/OptionMetrics | 付费(ORATS 有试用/样本;OptionMetrics 学术) | — | — | 不列为候选(付费被否决方向);美股逐行权价 IV 历史维持 data-gated 判决 |

### H. 聚合器

| 源 | 判决 |
|---|---|
| **OpenBB** | 已有架构裁定(2026-07-09,data.md):新 vendor 第一选项=`OpenBBSource(provider=...)` 薄 adapter。本 survey 的 Top 源多为 OpenBB 没有或做不深的(EDGAR structured zips/FINRA 文件/Binance dumps),直连为主;OpenBB 用于快速试错第 50 个长尾源 |
| HuggingFace datasets / Kaggle | 一次性快照居多(**不可持续更新=只配当死亡地图/训练语料,不配当生产 feed**);用前必查 snapshot 日期与授权;qs-2lk 已把 HF 列为 scout 侦察源 |
| Nasdaq Data Link 免费档 | 多数经典免费表(WIKI 等)已停更,不列 |
| Semantic Scholar / OpenAlex | 是**文献侦察源**不是行情数据,已在 qs-2lk,不属本 survey 范围 |

---

## 与既有资产/在飞票据的对齐(防重复)

- **已有 24 份契约**(`config/data_contracts/`):cn 全家桶(price/财务/预告线经 jqdata)、us_eod/
  us_intraday/us_dividends、crypto/fx、xa 跨资产(cn_futures/cn_options/commodities)——本 survey
  全部避开这些已覆盖面,聚焦正交增量。
- **qs-m2w**(crypto funding carry):Top4 即其数据腿,票可直接升级为「数据 2 人日 + 策略 e2e」。
- **qs-d9h**(北向个股):**建议改写票面**——日频已死(2024-08-19 降季频,多源确认+CCASS 实测),
  改为「季频 PIT 持股 panel + 评估 2017–2024 日频历史归档源」;alpha 预期同步下调。
- **qs-6kv**(13F 聚类):structured zip URL pattern 已实测(`01mar2026-31may2026_form13f.zip`),
  与 Top1/Top2 共享 EDGAR 归档器——建议三票同一条 EDGAR 管道排期。
- **qs-v0j**(CN 期权轴):fornax cn_options 已有,不属免费源缺口,本 survey 不动。
- **qs-2lk**(侦察源):与本 survey 正交(那是找 idea 的源,这是喂数据的源)。
- **Deribit 期权链提级票、GeckoTerminal meme 票、Micro 期货票**:均已在 backlog,本 survey
  提供的新事实=Deribit 链快照无历史(前向归档要趁早)、CBOE 延迟链同理。

## 横切实施纪律(从本仓库既有教训继承)

1. **快照类源(CBOE 链/Deribit 链/StockTwits/OKX funding)唯一免费历史=自己早存**——归档
   daemon 优先级高于策略代码(intraday/Polymarket 两次教训)。
2. **信号时刻 ≠ 数据时刻**:FINRA SI 用发布日、COT 用周五 15:30、EDGAR 用 acceptanceDateTime、
   业绩预告用 NOTICE_DATE——每份契约必须显式声明「信号可见时刻」列,PIT 检查器按它对账。
3. **每个新源先过 `audit_bars`/数据体检 + 跨源对账**(EDGAR facts vs EODHD 基本面样本、
   Binance vs Deribit funding)再进因子。
4. **license 台账**:JKP CC BY-NC 不进生产;FINRA 禁再分发(内部用 OK);SEC/CFTC/Treasury
   公有领域;Binance Vision/DefiLlama/Wikimedia 免费但注明来源。
5. **n_trials 诚实计**:本 survey 列出的每个待测假设都要预注册进对应 family,DSR 为整个
   搜索付费——新数据源不是重开赌桌的借口。

---

## 附录:实测探针日志(2026-07-13,本机)

| # | 端点 | 结果 |
|---|---|---|
| 1 | data.sec.gov companyfacts CIK0000320193 | 200,facts JSON |
| 2 | data.sec.gov frames us-gaap CY2025Q1 | 200 |
| 3/57 | data.sec.gov submissions | 200,acceptanceDateTime 到秒 |
| 4 | efts.sec.gov full-text search forms=4 | 200 |
| 5 | cdn.finra.org CNMSshvol20260710.txt | 200,pipe 分隔 |
| 6 | api.finra.org equityShortInterest POST(无 key) | 200,CSV,2018 起 |
| 7/8/59/61 | publicreporting.cftc.gov 6dca-aqww / 72hh-3qpy / gpe5-46if | 200;legacy 最早 1986-01-15 |
| 9/10/11 | FRED API(无 key 400)/ fredgraph.csv(200)/ alfredgraph.csv vintage(200,无 key) | 如文 |
| 12/13 | TreasuryDirect TA_WS / FiscalData auctions_query | 200 |
| 14/20 | EIA v2 无 key | 空/拒——需免费 key |
| 15 | Ken French zip HEAD | 200,last-modified 2026-07-01 |
| 16/34/47/48 | data.binance.vision funding zip(2020-01→)+ metrics zip(2020-09→,OI/多空比 schema) | 200,无鉴权,US 可达 |
| 17/46 | OKX funding-rate-history 最新(200)/2021 老区间(空) | 历史不可回填 |
| 19/53 | Deribit get_instruments(838 张)/funding history 2019 | 200 |
| 18 | DefiLlama TVL + stablecoincharts | 200 |
| 21/22/43 | CBOE 延迟 SPX 链 / VIX_History.csv / 日度 put/call JSON | 200 |
| 23/37 | Wikimedia pageviews(2026-06 GameStop 日频 200;2015-07 Tesla 条目无数据=命名坑) | 如文 |
| 24/42 | GDELT DOC API(5s 限速提示)/ 15min 原始文件 lastupdate | 200 |
| 25 | StockTwits symbol stream | 200,无历史 |
| 26/27/28/29/41/51 | eastmoney datacenter:业绩预告/大宗/解禁 200;北向个股旧 reportName 报错;RPT_MUTUAL_HOLD_DET=南向日频 | 如文 |
| 30/36/45/49/50 | HKEX CCASS:curl UA 503→浏览器 UA 200;mutualmarket POST 2026/06/30 → 返回 2026/03/31 季末快照(2151 行) | 季频确认 |
| 31 | global-q.org q5_factors_monthly_2024.csv | 200 |
| 32/33/44/55/56 | SEC structured zips:form345 200(12.8MB);13F 旧 pattern 404→新 pattern `01mar2026-31may2026_form13f.zip`;companyfacts.zip 1.39GB;financial-statement-data-sets 2025q1 128MB | 如文 |
| 35/39/40 | mempool.space/blockchain.info 200;Etherscan/USDA 需免费 key | 如文 |
| 54 | github ArthurHeitmann/arctic_shift | 活跃(2026-07-13 更新) |
| 58/60 | FINRA regsho 历史文件:2020→200,2018 已 403 | 保留窗有限 |
| 63 | api.finra.org regShoDaily(无 key 200;filter 语义未验) | 实施时确认深度 |

外部来源(非 curl):北向披露季频化(上证报/新华网 2024-05 与 2024-08 调整报道);JKP license
=CC BY-NC 4.0(jkpfactors.com);OSAP 下载方式与 2025-10 版(openassetpricing.com);
Google Trends API alpha(developers.google.com 官方 blog 2025-07)。
