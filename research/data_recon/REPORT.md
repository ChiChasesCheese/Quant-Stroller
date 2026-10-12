# 数据源侦察 — 2026-08-30

隔离云容器实测。**fornax 不可达**(无 `ssh` 二进制、无 `fornax` DNS 记录、无 raw store),
所以凡是关于 fornax 盘上有什么的陈述一律标 **unverified-from-here**。

- 活性证据:[`probe_results.md`](probe_results.md) / [`probe_results.json`](probe_results.json)
  (74 条探针,`generated=2026-08-30T11:41:27Z`),脚本 [`probe_sources.py`](probe_sources.py),
  可复跑:`uv run python research/data_recon/probe_sources.py`。
- 术语按 `CONTEXT.md`:**raw · bars · panel**。本文不出现 lake / L0-L2。

## 0. 一句话

**能到的很多,能用的很少。** 33 条源活着,但美股 EOD/基本面/期权那一整条主干(EODHD 23 条路由)
对本机全 401,fornax 上的 raw/jqdata/npz 全部离机不可达,而**唯一不需要凭据也不需要 fornax 的
美股与宏观通路**里,又有两条今天是坏的:CBOE 的 put/call 镜像冻在 2019,FRED/ALFRED 两个无 key
CSV 主机对本机整机 stall。剩下真正能立刻做研究的,是 EDGAR / FINRA / CFTC / Ken French / Deribit /
OKX / Polymarket 这一组免费轴 —— 它们够做基本面与事件研究,**不够**支撑本仓当前所有卡住的方向。

---

## 1. 静态清单 × 活性(逐源)

`cred` = 需要的凭据;`fornax?` = 是否只在 fornax 上有;`PIT` 取自 `config/data_contracts/*.yaml`
的 `pit` 字段(无契约的写 n/a)。`verdict` 来自本次实测。

### 1.1 bars 主通路(`DataSource` 具体实现,`src/quant/data/base.py` 缝)

| 实现 | 文件 | 覆盖轴 | cred | fornax? | PIT | verdict |
|---|---|---|---|---|---|---|
| `RawSource` | `sources/raw_src.py` | **us.stock / fx.spot / crypto.spot 的注册表默认** | — | **是** | `us.eod` yes | UNREACHABLE(抛 `RawUnavailableError`,**契约在生效**) |
| `CNStockSource` | `sources/cn_stock_src.py` | cn.stock 默认(jqdata parquet) | — | **是** | `cn.price` yes | UNREACHABLE |
| `SplicedCnSource` | `sources/spliced_cn_src.py` | cn.stock 唯一对外缝(jqdata+AkShare) | — | 是(骨架) | yes | UNREACHABLE + AkShare 腿 MISSING-DEP |
| `AksharedCNSource` | `sources/akshare_cn_src.py` | cn.stock 免费增量(解冻 2026-06-26 之后) | — | 否 | `cn_akshare_increment` yes | **MISSING-DEP**(`import akshare` 失败) |
| `CCXTSource` | `sources/ccxt_src.py` | **crypto.perp 唯一数据面** / crypto.spot opt-in | —(公开行情) | 否 | `crypto.funding` yes | **DEAD**(见 §3 缺陷 C:ccxt 不读 `HTTPS_PROXY`) |
| `EODHDEODSource` | `sources/eodhd_eod_src.py` | us.stock / fx.spot / crypto.spot(opt-in) | `EODHD_API_KEY` | 否 | `us.eod` yes | **AUTH-REJECTED 401** |
| `EODHDIntradaySource` | `sources/eodhd_intraday_src.py` | us 日内 1m/5m/1h | `EODHD_API_KEY` | 否 | `us.intraday` yes | **AUTH-REJECTED 401** |
| `YahooChartSource` | `sources/yahoo_chart_src.py` | us.stock / FX(opt-in `--source yahoo`) | — | 否 | n/a | ALIVE 200(**但 FX 侧不可用于收益研究,qs-sbws**) |
| `StockAnalysisSource` | `sources/stockanalysis_src.py` | us.stock **含退市** | — | 否 | n/a | ALIVE 200 |
| `NpzMatrixSource` | `sources/npz_matrix_src.py` | 全球股票 / FX / crypto 矩阵 | — | **是** | **`pit: false`**(三份契约) | UNREACHABLE |
| `PolymarketSource` | `polymarket/source.py` | polymarket.binary 默认 | — | 否 | n/a | ALIVE 200 |
| `IBSource` | `sources/ib_source.py` | us 股/期货/FX(网关) | TWS 会话 | 否(需本机网关) | n/a | UNREACHABLE(4001/7497 connection refused) |
| `OpenBBSource` | `openbb/source.py` | us 股 + 基本面 + 宏观 | provider keys | 否 | `openbb.*` **false** | **MISSING-DEP**(`openbb` 未装) |
| `GeckoTerminalSource` | `sources/gecko_src.py` | Solana DEX 池(stub,**未注册**) | — | 否 | n/a | ALIVE 200 |

### 1.2 注册表:`config/markets/*.yaml` `data.source` → `ingest._SOURCE_BUILDERS`

`_SOURCE_BUILDERS` 只有 6 个键:`raw` / `eodhd` / `yahoo` / `ccxt` / `jqdata` / `polymarket`。

| market | yaml `data.source` | 今天能不能取到 bars |
|---|---|---|
| `us.stock` | `raw` | **否**(离机 raise) |
| `fx.spot` | `raw` | **否** |
| `crypto.spot` | `raw` | **否** |
| `crypto.option` | `raw` | **否** |
| `crypto.perp` | `ccxt`(okx) | **否**(缺陷 C) |
| `cn.stock` | `jqdata` | **否**(fornax) |
| `polymarket.binary` | `polymarket` | **是** |

**六个 market 里五个的默认 bars 通路在本容器上取不到一根 bar,而这正是设计**:`raw` 明确
「fornax 是唯一 SoT,离机 fail loud、绝不静默回落 vendor」。**EODHD / CCXT / Yahoo 是 opt-in,
不是默认**(`register_default_sources` 的 docstring 写死了这条)。

### 1.3 宏观(`data/macro/sources/*`,14 个 `MacroSource`)

| 源 | 服务的 canonical id | cred | verdict |
|---|---|---|---|
| `FredCsvMacroSource` | UST 曲线 / SOFR / EFFR / WALCL / M1_US / M2_US / **SR_×15(G10 3M 同业)** … | — | **DEAD**(`fred.stlouisfed.org` 整机 read-timeout) |
| `AlfredVintageSource` | `macro.vintage` —— **仓内唯一 PIT 宏观通路** | — | **DEAD**(`alfred.stlouisfed.org` 同样 stall) |
| (对照臂)`api.stlouisfed.org` | — | `FRED_API_KEY`(未配) | **ALIVE 400**(缺 key)⇒ 是这两个 CSV 主机拒本机出口,不是 FRED 整体挂了 |
| `CBOEIndexSource` | VIX9D / VIX3M / VIX6M / VVIX | — | ALIVE 200 |
| `CBOEVolumeSource` | PCR_TOTAL / CBOE_OPT_VOL | — | **ALIVE-BUT-STALE**(200,3253 行,末行 **2019-10-04**,2522 天)⇒ §3 缺陷 A,**本轮已修** |
| `CMEVolumeSource` | CME_ES_VOL | — | **NOT-ENTITLED 403** |
| `USStructureRatioSource` | US_DERIV_SPOT_VOL_RATIO | — | **结构上不可能有 2019 后观测**(分子冻结 + CME 403) |
| `OKXStructureSource` / `OKXContractStatSource` | CRYPTO_PERP_SPOT_VOL_RATIO / OI / vol | — | ALIVE 200 |
| `DeribitVolSource` | DVOL_BTC / DVOL_ETH | — | ALIVE 200 |
| `DefiLlamaStablecoinSource` | 稳定币总量 | — | ALIVE 200 |
| `DBnomicsSource` | M1_EA / M2_EA / M*_CN 回落 / M2_JP | — | ALIVE 200 |
| `EastmoneyMacroSource` | M0/M1/M2_CN 主源 | — | ALIVE 200 |
| `PolymarketFedSource` | fed_cut_next | — | ALIVE 200 |
| `YahooMacroSource` | VIX / DXY / ETF 价格(链尾回落) | — | ALIVE 200 |
| `EODHDMacroSource` / `EODHDIndicatorSource` | 收益率曲线主源 / 宏观指标 | `EODHD_API_KEY` | **AUTH-REJECTED 401** |

`default_macro_source()` 的链是 `structure → EODHD → CBOE → Deribit → Yahoo → flow`。
**主源(EODHD)今天全 401,所以每一条价格/利率 id 实际都在走 Yahoo 尾巴**,
而 FRED 那一段(macroflow 主干 + G10 短端)在本机整段取不到。

### 1.4 其它数据族(store / 契约 / 轴)

| 轴 | 入口 | cred | fornax? | PIT | verdict |
|---|---|---|---|---|---|
| US PIT 基本面 | `EdgarFundamentalSource` + `fundamentals/bulk.py` | —(UA) | 否 | `us.edgar_fundamentals` **yes** | **ALIVE**(company_tickers / companyfacts / DERA FSDS 全 200) |
| US 增发 | `SecIssuanceSource`(EDGAR form.idx) | — | 否 | yes | ALIVE 200 |
| US 内部人 | `SecForm4Source`(structureddata zip) | — | 否 | yes | ALIVE 200 |
| US 做空量 | `finra.regsho` | — | 否 | yes | ALIVE 200 |
| US 空头兴趣 | `api.finra.org` partitions | — | 否 | yes | ALIVE 200 |
| 期货持仓 | `quant.data.cot`(CFTC Socrata) | — | 否 | yes | ALIVE 200 |
| 因子收益 | `KenFrenchSource` / `JKPFactorSource` | —/entitlement | 否 | n/a | ALIVE 200 / ALIVE 200 |
| crypto 资金费 | `binance_vision` / `funding/deribit` | — | 否 | yes | ALIVE 200 / ALIVE 200 |
| crypto 期权链 | `options/deribit_chain.py` | — | 否 | n/a | ALIVE 200(**但归档只有 7 天**,qs-knh4) |
| US IPO | `StockAnalysisIPOSource` | — | 否 | **partial** | ALIVE 200 |
| 搜索趋势 | `PytrendsSource` | — | 否 | yes | **MISSING-DEP** |
| 情绪 | `AlternativeMeCryptoFngSource` | — | 否 | n/a | ALIVE 200 |
| FX tick/quote | `HistDataQuoteSource` | — | 否 | n/a | ALIVE 200 |
| 期权 IV 反解 | `options/black_scholes.implied_vol` | — | 否 | n/a | **MISSING-DEP**(`vollib`,`[options]` extra 未装) |

契约目录 `config/data_contracts/` 共 **45** 份(不含 `_TEMPLATE`),按 `source` 分:
`jqdata` 11 · `eodhd` 9 · `crossasset` 6 · `openbb` 4 · `sec` 2 · `finra` 2 · `akshare` 2 ·
`edgar`/`alfred`/`macro_catalog`/`stockanalysis`/`binance_vision`/`cftc_socrata`/`pytrends` 各 1。
**其中 27 份的 `source` 是 fornax-only 的(jqdata / crossasset / eodhd 归档),即 60% 的契约描述的是
本容器上不存在的数据。**

---

## 2. 今天真正能用的东西

按「不需要凭据、不需要 fornax、实测活着」筛:

1. **US PIT 基本面全套**(EDGAR companyfacts + DERA FSDS + form.idx + Form 4)—— 唯一一条
   `pit: true` 且完全免费的美股基本面轴,`quant.alpha.fundamental_us` 的 71 因子就吃它。
2. **US 做空 / 空头兴趣**(FINRA)、**期货持仓**(CFTC COT)。
3. **因子收益基准**(Ken French 1926→,JKP)。
4. **crypto 全线**:Deribit(DVOL / funding / 期权链)、OKX 公开行情与合约统计、
   Binance Vision 资金费归档、DefiLlama —— **但 `CCXTSource` 这个缝本身在代理环境下是坏的**(缺陷 C),
   直接打 REST 可以。
5. **宏观里不经 FRED 的部分**:CBOE 波动率期限结构(VIX9D/3M/6M/VVIX)、DBnomics(ECB/NBS/IMF)、
   Eastmoney(CN 货币供应)、Polymarket、Yahoo 的 VIX/DXY/ETF。
6. **美股日线的两条 keyless 后备**:Yahoo v8 chart(**仅美股;FX 侧证据力为零**)与
   stockanalysis.com(**含退市**,这是它存在的唯一理由)。
7. **本地已有的 `.baseline_cache`**:90 只 × 2004→2026-07-27(qs-08h7 记载,本 worktree 的
   `.baseline_cache` 为空,需 `QUANT_DATA_CACHE` 指向主 checkout)。

---

## 3. 缺陷(本轮实测新证)

### A. CBOE put/call 镜像冻结七年 —— **已确认,本轮已修**

`https://cdn.cboe.com/.../totalpc.csv` 答 **HTTP 200**、3253 行、格式完好,末行 **2019-10-04**。
**200 不是活性证明**:帧 schema 合法、单调、无 NaN,结构性审计全过,调用方要 2015→今天拿到
2015→2019,没有任何一处会响。这也解释了为什么它能安静七年。

修法(本 worktree 已提交):`quant.data.macro.base.StaleFeedError` + `require_fresh_feed`,
只在**会被静默截断**的情形下抛(请求越过最后一次观测且陈旧超阈值);整段落在冻结跨度内的
历史窗口照常作答。`USStructureRatioSource` 的 CBOE 分子腿走同一道闸。
探针 `tests/probes/test_cboe_frozen_feed.py`(4 条主张 + 阳性对照,零网络)。

爆炸半径实测为零:`PCR_TOTAL` / `CBOE_OPT_VOL` / `CME_ES_VOL` / `US_DERIV_SPOT_VOL_RATIO`
**都不在 committed 的 `market_data/macro/` 里,也没有任何研究脚本或 ledger 行消费**
—— 即整条 structure-ratio 轴(qs-hcm,spec 2026-07-20)**声明了,但从未产出过一条观测**。

活的替代路线已确认存在却**没有任何 source 调它**:CBOE 日度 JSON
`.../market_statistics/daily/<YYYY-MM-DD>_daily_options`(实测 200,含 `TOTAL PUT/CALL RATIO`),
`quant.data.macro.structure.parse_cboe_daily_options` 早就写好了。接上去是约 1700 天的逐日回填。

### B. EODHD 401:云端/CI 的 secret 从未跟着 fornax 换 key —— **确认,且原因收窄了**

23 条路由 21 条 **401**(另 1 条 403 = options marketplace,1 条 404 = `/short-interest/` 路由本身
不存在)。**控制臂 `/eod/AAPL.US` 也是 401** ⇒ 不是套餐不覆盖,是 key 被拒。

关键的新信息来自 **PR #710**(open):2026-08-20 fornax 上换了 **All-In-One + US Stock Options 新 key**,
五个此前 403/404 的端点解锁,期权链 1.4 GB、基本面 431 MB 已归档进 `~/dataset/eodhd`。
同一份 PR 写明「我们自己的 `raw/eodhd` 因**旧** key 失效停在 2026-07-19」。

⇒ 本容器 env 里那把 23 字符的 key 是**旧的那把**。这不是「订阅没了」,是
**换 key 时只换了 fornax,云端/CI 的 secret 没跟着轮换**。区分这两者很要紧:前者要花钱,后者
只要把 fornax 上那把 key 同步到 CI secret(以及本容器的 `.env`)。
`~/dataset/eodhd` 里到底有什么 —— **unverified-from-here**(目录不存在于本机)。

### C. `CCXTSource` 在任何代理环境下都取不到数据 —— **新缺陷,不在我的域内,只报不修**

`ccxt.base.exchange.Exchange.trust_env = False`(ccxt 4.5.49,`exchange.py:183`),而
`CCXTSource` 从不覆盖它 ⇒ ccxt 自建的 `requests.Session` **忽略 `HTTPS_PROXY` 与
`REQUESTS_CA_BUNDLE`**,每次调用都以一句 `NetworkError: okx GET ...` 结束,读起来像交易所挂了。

对照臂钉死了归因(两条都在 artifact 里):

| 臂 | 结果 |
|---|---|
| `ccxt.okx` 按仓内构造方式 | **DEAD** — `NetworkError` |
| 同一个 client,`session.trust_env = True` | **ALIVE 200**,3 根日线,末根 2026-08-30 |
| `requests.get` 直打同一个 URL | **200**,1.49 MB |

影响面:`crypto.perp` 的 yaml 写明 ccxt 是**唯一**数据面(「perps 没有 EODHD/raw 现货计价序列」),
所以在任何代理化 session(本容器、以及若 CI 也代理化则含 CI)里,**perp 轴整条取不到 bar**。
fornax 直连出网,不受影响 —— 这解释了为什么它至今没被发现。
修法是一行(构造 client 后 `session.trust_env = True`,或传 `requests_trust_env=True`),
但 `src/quant/data/sources/ccxt_src.py` 不在本轮的文件域内。

### D. FRED / ALFRED 两个无 key CSV 主机对本机整机 stall —— **环境事实,不是仓内缺陷**

`fred.stlouisfed.org` 与 `alfred.stlouisfed.org` 的**任何**路径(含首页)都读超时;
`curl --http1.1` 得到 `Empty reply from server`,代理 `recentRelayFailures` 为空。
对照臂 `api.stlouisfed.org` **秒答 400**(缺 `api_key`)⇒ 是这两台主机拒本机出口,不是 FRED 挂了。

后果被两处行为放大,都在 `src/quant/data/macro/`(我的域,但**不是**本轮该修的东西——
「取不到就退空」是这两个 adapter 刻意的合约,改它需要先决定退空还是 fail loud):
`FredCsvMacroSource` 与 `AlfredVintageSource` 都把网络失败 **log 一句 warning 后退成空**。
于是在本机 `load_macro` 会安静地少掉 macroflow 主干 + 全部 `SR_*` G10 短端 + 唯一的 PIT 宏观通路,
调用方拿到的是一张**列更少但看起来完全正常**的面板。这与缺陷 A 是同一种病(静默降级),
只是这次触发条件是出口 IP 而不是上游冻结。**是否该给这两个源同样的 fail-loud 待遇,是一个决策,
不是一次重构** —— 留给票。

### E. EODHD header-auth(qs-e1nu.29)**在本容器上不可判定**

实测三臂,全部 401:`Authorization: Bearer <假串>` / `X-Api-Token: <假串>` / **完全不带认证**。
key 已死时,「header 不被支持」与「header 被支持但这把 key 被拒」产生**同一个** 401 ——
这个实验对本容器**不可识别**。⇒ qs-e1nu.29 的验收标准(「有证据」)被 qs-08h7 阻塞,
必须拿一把**活的** key 重跑(即在 fornax 上,或 secret 轮换之后),不是投入更多精力的问题。

---

## 4. 票据逐条:确认 / 证否 / 已过时

| 票 | 结论 | 证据 |
|---|---|---|
| **qs-08h7** EODHD key 失效 | **确认,并收窄** | 23 路由 21×401 + 1×403 + 1×404,控制臂 `/eod` 也 401。**但** PR #710 证明 fornax 2026-08-20 已换新 key ⇒ 真正的缺口是**云端 secret 未轮换**,不是订阅没了(§3-B)。票面「续订与否是采购决策」需改写:**先试同步,再谈采购**。 |
| **qs-sbws** Yahoo FX 不可用于收益研究 | **确认,且比票面更重** | `research/fx_*.py` 11 个里 **10 个**用 `YahooChartSource`(唯一例外 `fx_negative_control.py`),另有 `dc_fx_e2e.py`。**票面「全是 REJECT 所以无错误 PASS」被 committed 的 ledger 镜像证否**:`research/ledger_snapshot.parquet` 里 `fx_value_full_nt2` = **PASS**,Sharpe 0.609,`n_trials=2`(同族 `_nt3` 在 n_trials=3 下转 REJECT)。⇒ 有**一条活的 PASS** 建立在日收益与两个可信源仅相关 0.10/0.18 的序列上。镜像里 fx* 共 **19** 行(票面说 30;主账在 `$QUANT_LEDGER`,本机不存在 ⇒ **unverified-from-here**)。 |
| **qs-e1nu.29** EODHD header-auth | **本容器不可判定**(非 stale,非确认) | 三臂全 401 含无认证对照臂(§3-E)。被 qs-08h7 阻塞。 |
| **qs-e1nu.32** fornax 共享 baseline 缓存漂移 | **unverified-from-here** | 需要 fornax 上 `~/workspace/zc/baseline_cache_shared` 的清单;本机无。可从这里确认的只有:`config/baseline_universe.yaml` 声明 **90** 名,且本 worktree 的 `.baseline_cache` 为空。 |
| **qs-3mad** IB 期货档案 2.85 年 | **确认(不可从此处复测)** | IB 网关 4001/7497 均 connection refused —— 本容器根本没有网关,票面的深度结论只能靠 fornax 复现。档案在 `.baseline_cache/ib/`(gitignored),本机无。 |
| **qs-jmcq** FX 融资口径 | **确认,且前置条件今天取不到** | 票面要「`data.macro.rates` 扩到 G10 短端」。catalog 里 `SR_×15`(USD/EUR/JPY/GBP/CHF/AUD/NZD/CAD/SEK/NOK/MXN/ZAR/PLN/HUF/CZK)**已经声明好了**,全部经 `FredCsvMacroSource` 供给 —— 而该源在本机 DEAD(§3-D)。⇒ 阻塞点不是「要不要扩」,是「FRED 这条通路在这个环境里取不到」。 |
| **qs-zn6a** scout 判决与 bd 无对账 | **确认,仍然红** | `tests/probes/test_qs_zn6a.py::test_every_accepted_idea_points_at_a_ticket_that_exists` 今天仍是 **XFAIL**(strict)⇒ 缺陷仍在。 |
| **qs-d8im** `bs_implied_vol` 是第三个手写反解器 | **票面假设成立 ⇒ 应 close 并写 docstring** | 实测,不是读代码:96 次 ATM 往返(S=K=3.0,r=2%,1d..180d,σ 5%..300%,call+put),**最大恢复误差 5.4e-15**,**0 个 cell 返回夹逼边界**。`k = s` 是硬赋值 ⇒ `log(s/k)≡0`,qs-o5l1 的病态(F=100/K=150/1d/σ=3.0,vega=0.0909 但 d₁=−2.50 使定点法原地不动)**按构造不可达**。唯一能把 vega 压到 1e-8 以下的是 σ 迭代值落到下夹逼 1e-3 且 T 长(σ=1e-3,T=1y ⇒ vega≈2.7e-88),而自洽定价的往返里从未发生。**证据性测试应由 options 域的 owner 写**(`src/quant/data/options/**` 不在本轮文件域)。 |
| **qs-m8ez** FX 数据面三件套 | **三件全部已落地 ⇒ 票面工作已完成** | `quant.data.fx`:`canonical_pair:207` / `tradeable_start:243` / `fx_tradeable_universe:294`;`quality._check_quote_bounce:353`(在 `audit` 主链 :169 被调用);`tick/histdata.py:HistDataQuoteSource:190` + `tick/quotes.py:quote_bars:66`。HistData 站点实测 ALIVE 200。票 status 仍 `in_progress`,应复核关闭。 |
| **qs-t0mh** σ 合理带排除真实 σ≥5.0 | **确认,原样未动** | `options/reconcile.py:51-52` `_SIGMA_FLOOR=1e-4` / `_SIGMA_CAP=5.0` 仍是全局常量,`:224` 的 `at_bound` 仍把它们从 `invertible` 里剔除。**附带**:`vollib` 在本 venv 未装 ⇒ 这条路径在这里根本跑不起来(`[options]` extra)。 |
| **qs-e1nu.30** 生成文档陈旧 | **确认,逐行坐实** | `docs/deep/data-warehouse.md` 的 `crypto.prices` / `fx.rates` / `global.equity` 三行 pit 列仍印 **yes**,而 `config/data_contracts/{crypto_prices,fx_rates,global_equity}.yaml` 三份都是 **`pit: false`**。该页是 `quant warehouse-report` 的生成物,**离机重生成会把可达性列清空,所以本轮刻意不手改**。 |
| **qs-22e7** npz 面板消费方清查 | **确认,且二选一已被环境替你选了** | 消费方:`src/quant/alpha/{alpha101,systematic}.py` + `research/{alpha_zoo_e2e,intl_cross_section_e2e,crossasset_factor_sleeve_e2e,fornax_data_prep,cn_fut_*}.py`。三份 npz 契约 `pit: false` 与 `NpzMatrixSource` 的 docstring(「宇宙是 vendor 当前在市快照」)一致。`library.load_alpha101` 走 `ta_cn`(`alphas` extra),**本 venv `import ta_cn` 失败** ⇒ 手抄 84 条的 `alpha101.py` 是**唯一**离线路径。 |
| **qs-y58** EODHD 升档 $99 | **仍 blocked,但决策面变了** | OpenBB(票面提的更便宜路线)在本 venv **未装**;EODHD 全 401。**关键**:PR #710 说 fornax 上的 All-In-One 新 key **已经**归档了 `us.calendar_earnings`(49 文件/31 MB,2014-10→,含 actual+estimate ⇒ **真 SUE**)与 `us.fundamentals_snapshot`。⇒ 「要不要买 $99」这个问题可能**已经被别人付过款了**;先确认 fornax 那把 key 的档位与归属,再谈采购。fornax 盘上内容 **unverified-from-here**。 |
| **qs-knh4** 卖方差没有可用数据 | **确认,但阻塞点已从「没有数据」变成「拿不到别人的数据」** | Deribit 期权链实测 ALIVE 200(链是活的,归档仍只有 7 天快照);EODHD `/options/AAPL.US` **401**、marketplace 路由 **403**;IB 网关不可达(qs-knh4 note 已判为 OPRA 订阅未开通)。**新增**:PR #710 称 `us.options_eod` 已在 fornax 落盘 **280 文件 / 1.4 GB / 2023-11→rolling**,含 bid/ask + vendor IV + 全套 greeks + OI,但**自陈 10 标的 × 2.8 年、过不了 DSR 闸,定位是执行/定价对账源而非独立回测宇宙**。⇒ 票面「补 15-20 年 SPX/SPY 链」的采购主张**不受影响**,但「完全没有美股期权」这句话已经过时。fornax 盘上内容 **unverified-from-here**。 |

### 两条未立票线索

| 线索 | 结论 |
|---|---|
| **PR #633:CBOE 冻结源** | **确认为真 bug,本轮已修 + 已配探针**(§3-A)。 |
| **PR #632:EODHD-401 测试守卫只处理「没 key」不处理「key 被吊销」** | **已过时 —— 早已修好**。qs-wm55(PR #637)给 `tests/conftest.py::pytest_runtest_setup` 加了 `BaselineAuthError` 分支(401/403 → skip 并指向 qs-08h7;`QUANT_BASELINE_STRICT` 下仍 raise,因为 CI baseline job 是本仓唯一的死 key 探测器),`tests/experiment/test_replay_decisions_golden.py` 同样处理。实测:带这把已失效的 key 跑 `tests/probes tests/macro tests/data`(1781 passed)**没有一个 EODHD 相关的 ERROR**。回归守卫是 `tests/probes/test_qs_wm55.py`。**无需修复。** |

---

## 5. 真正卡住研究的缺口(按可解性 × 影响排序)

**1. 云端/CI 的 `EODHD_API_KEY` 从未跟着 fornax 换 key(§3-B)。**
挡住:美股 EOD 刷新、扩 universe、退市全集、日内、真 SUE、`ensure_remote_baseline`,以及
`baseline_data` 全部标记测试(它们现在干净地 skip,所以这个缺口在 CI 上是**静音**的)。
代价:**接近零** —— 把 fornax 上那把 key 同步进 CI secret 与 `.env` 并复跑本探针。
**这是本清单上唯一一条「很可能不花钱」的**,应当先做,做完再重估 qs-y58 / qs-knh4 的采购面。

**2. `CCXTSource` 在代理环境下整条 perp 轴取不到 bar(§3-C)。**
挡住:`crypto.perp` 的一切(它没有第二条数据面)。
代价:**一行**(`session.trust_env = True`)+ 一条探针。不在本轮文件域,需 owner 动手。

**3. FRED/ALFRED 通路在本环境不可达,且失败是静默的(§3-D)。**
挡住:macroflow 主干(WALCL/TGA/RRP/M1/M2/SOFR/EFFR/…)、**qs-jmcq 要的 G10 短端 `SR_*` 全部 15 条**、
以及**仓内唯一的 PIT 宏观通路**(ALFRED vintage)。
代价:两条路——(a) 申请 `FRED_API_KEY` 走 `api.stlouisfed.org`(实测该主机可达),约需给
`FredCsvMacroSource` 加一条 keyed 分支;(b) 在 fornax 上跑 macro-ingest 后消费 committed
`market_data/macro/`。**另需一次决策**:这两个源该不该像 `RawSource` 那样 fail loud 而不是退空。

**4. 卖方差(VRP)的数据面(qs-knh4)。**
挡住:文献里**唯一**效应量稳定高于本仓门槛的低换手结构性溢价。
现状精化:Deribit 链活着但归档 7 天;fornax 上那份 `us.options_eod`(若 PR #710 属实)是
2.8 年 × 10 标的,**自陈过不了 DSR 闸**。
代价:仍是采购(15-20 年 SPX/SPY 链:CBOE DataShop / ORATS / EODHD options add-on)。
**零成本的那一半今天就能开始**:每日落盘 Deribit 快照 —— 现在不开始,几年后仍然没有可判的记录。

**5. 整条 structure-ratio 轴(qs-hcm)从未产出过一条观测(§3-A)。**
挡住:`US_DERIV_SPOT_VOL_RATIO` / `PCR_TOTAL` / `CBOE_OPT_VOL` / `CME_ES_VOL` 四个 catalog id。
代价:CBOE 侧 = 把已经写好的 `parse_cboe_daily_options` 接上日度 JSON + 约 1700 天逐日回填(**免费**);
CME 侧 = 403,需另找镜像或换指标。在此之前这四个 id 应视为**声明了但不存在**。

**6. FX 收益研究的地基(qs-sbws)。**
挡住:所有 FX 方向的证据力,并且**有一条活的 PASS**(`fx_value_full_nt2`)建立在这份数据上。
代价:小 —— HistData 实测 ALIVE,`HistDataQuoteSource` / `quote_bars` / `fx_tradeable_universe`
(qs-m8ez)**都已落地**。缺的只是:①给那 19 行 ledger fx* 判决(尤其那条 PASS)打上数据源缺陷标注;
②新 FX 研究改走 `raw/histdata`。

**7. 声明了但离机不可用的 27 份契约(60%)。**
不是缺陷,是拓扑:`raw`/jqdata/npz/`~/dataset/eodhd` 全在 fornax。
代价 = 「所有横截面研究只能在 fornax 上跑」这条既有约束;本条只是把它量化。

---

## 6. 本容器无法判定的事(不要当结论读)

- fornax 盘上到底有什么:`~/workspace/zc/data_lake`、`~/dataset/{cn_stock,stock_data,eodhd}`、
  `~/workspace/zc/baseline_cache_shared`、`.baseline_cache/ib/futures/`。全部 **unverified-from-here**。
  PR #710 的 13 份契约体量表、qs-e1nu.32 的 44-symbol 清单、qs-3mad 的 2.89 年面板 —— 同上。
- **EODHD 是否支持 header 认证**(qs-e1nu.29):key 已死使该实验不可识别(§3-E)。
- **fornax 上那把新 key 的档位与归属**(qs-y58 说 key 属 Tianqu He 账户;PR #710 说 2026-08-20 换了
  All-In-One + US Stock Options)—— 两者是不是同一把、谁在付钱,本机看不到。
- **主账 ledger** 在 `$QUANT_LEDGER`(默认 `~/.quant/ledger`),本机不存在;本文所有 ledger 数字
  来自 committed 镜像 `research/ledger_snapshot.parquet`(459 行),它可能落后于主账。
- **FRED 从 fornax 是否可达**:本机的 stall 是出口 IP 层面的现象,不能外推到别的主机。
- `lightgbm` / `statsmodels` / `hypothesis` / `torch` / `fastapi` / `openbb` / `akshare` / `pytrends` /
  `ta_cn` / `vollib` 在本 venv 均未装 ⇒ 依赖它们的路径本轮一律未执行。
