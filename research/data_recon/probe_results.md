# Data-source live probe

Generated `2026-08-30T11:41:27.840894+00:00` by `research/data_recon/probe_sources.py` from an isolated
cloud container (fornax not reachable). Read-only, one tiny request per source.

## Verdict counts

| verdict | n |
| --- | ---: |
| `ALIVE` | 33 |
| `AUTH-REJECTED` | 21 |
| `UNREACHABLE-FROM-CLOUD` | 7 |
| `MISSING-DEP` | 5 |
| `DEAD` | 4 |
| `NOT-ENTITLED` | 2 |
| `NOT-FOUND` | 1 |
| `ALIVE-BUT-STALE` | 1 |

## Per-source

| source | axis | endpoint | cred | status | ms | verdict | note |
| --- | --- | --- | --- | ---: | ---: | --- | --- |
| EODHD | us.stock / fx.spot / crypto.spot / options / macro | `https://eodhd.com/api/eod/AAPL.US` | EODHD_API_KEY | 401 | 767 | **AUTH-REJECTED** | control arm — the baseline cache builder |
| EODHD | us.stock / fx.spot / crypto.spot / options / macro | `https://eodhd.com/api/eod/LEH.US` | EODHD_API_KEY | 401 | 477 | **AUTH-REJECTED** | survivorship-free universe |
| EODHD | us.stock / fx.spot / crypto.spot / options / macro | `https://eodhd.com/api/intraday/AAPL.US` | EODHD_API_KEY | 401 | 574 | **AUTH-REJECTED** | us.intraday contract |
| EODHD | us.stock / fx.spot / crypto.spot / options / macro | `https://eodhd.com/api/div/AAPL.US` | EODHD_API_KEY | 401 | 490 | **AUTH-REJECTED** | us_dividends contract |
| EODHD | us.stock / fx.spot / crypto.spot / options / macro | `https://eodhd.com/api/splits/AAPL.US` | EODHD_API_KEY | 401 | 512 | **AUTH-REJECTED** | corporate actions |
| EODHD | us.stock / fx.spot / crypto.spot / options / macro | `https://eodhd.com/api/fundamentals/AAPL.US` | EODHD_API_KEY | 401 | 514 | **AUTH-REJECTED** | value/quality axis |
| EODHD | us.stock / fx.spot / crypto.spot / options / macro | `https://eodhd.com/api/bulk-fundamentals/US` | EODHD_API_KEY | 401 | 555 | **AUTH-REJECTED** | cross-section fundamentals |
| EODHD | us.stock / fx.spot / crypto.spot / options / macro | `https://eodhd.com/api/exchanges-list/` | EODHD_API_KEY | 401 | 485 | **AUTH-REJECTED** | what this key unlocks |
| EODHD | us.stock / fx.spot / crypto.spot / options / macro | `https://eodhd.com/api/exchange-symbol-list/US` | EODHD_API_KEY | 401 | 475 | **AUTH-REJECTED** | us_symbol_lists contract |
| EODHD | us.stock / fx.spot / crypto.spot / options / macro | `https://eodhd.com/api/exchange-symbol-list/US` | EODHD_API_KEY | 401 | 477 | **AUTH-REJECTED** | the dead names |
| EODHD | us.stock / fx.spot / crypto.spot / options / macro | `https://eodhd.com/api/eod-bulk-last-day/US` | EODHD_API_KEY | 401 | 472 | **AUTH-REJECTED** | eodhd_bulk_eod contract |
| EODHD | us.stock / fx.spot / crypto.spot / options / macro | `https://eodhd.com/api/calendar/earnings` | EODHD_API_KEY | 401 | 769 | **AUTH-REJECTED** | true SUE / PEAD |
| EODHD | us.stock / fx.spot / crypto.spot / options / macro | `https://eodhd.com/api/calendar/ipos` | EODHD_API_KEY | 401 | 582 | **AUTH-REJECTED** | issuance axis |
| EODHD | us.stock / fx.spot / crypto.spot / options / macro | `https://eodhd.com/api/calendar/splits` | EODHD_API_KEY | 401 | 509 | **AUTH-REJECTED** | corporate-action audit |
| EODHD | us.stock / fx.spot / crypto.spot / options / macro | `https://eodhd.com/api/news` | EODHD_API_KEY | 401 | 475 | **AUTH-REJECTED** | us_news contract |
| EODHD | us.stock / fx.spot / crypto.spot / options / macro | `https://eodhd.com/api/sentiments` | EODHD_API_KEY | 401 | 450 | **AUTH-REJECTED** | us_news_sentiment contract |
| EODHD | us.stock / fx.spot / crypto.spot / options / macro | `https://eodhd.com/api/insider-transactions` | EODHD_API_KEY | 401 | 478 | **AUTH-REJECTED** | Form 4 |
| EODHD | us.stock / fx.spot / crypto.spot / options / macro | `https://eodhd.com/api/short-interest/AAPL.US` | EODHD_API_KEY | 404 | 551 | **NOT-FOUND** | short axis (else FINRA-only) |
| EODHD | us.stock / fx.spot / crypto.spot / options / macro | `https://eodhd.com/api/screener` | EODHD_API_KEY | 401 | 470 | **AUTH-REJECTED** | universe construction |
| EODHD | us.stock / fx.spot / crypto.spot / options / macro | `https://eodhd.com/api/technical/AAPL.US` | EODHD_API_KEY | 401 | 477 | **AUTH-REJECTED** | vendor indicators |
| EODHD | us.stock / fx.spot / crypto.spot / options / macro | `https://eodhd.com/api/macro-indicator/USA` | EODHD_API_KEY | 401 | 509 | **AUTH-REJECTED** | macro axis |
| EODHD | us.stock / fx.spot / crypto.spot / options / macro | `https://eodhd.com/api/options/AAPL.US` | EODHD_API_KEY | 401 | 375 | **AUTH-REJECTED** | OPTIONS — the blocked vol-selling axis |
| EODHD | us.stock / fx.spot / crypto.spot / options / macro | `https://eodhd.com/api/mp/unicornbay/options/eod` | EODHD_API_KEY | 403 | 482 | **NOT-ENTITLED** | OPTIONS — current marketplace route |
| YahooChartSource | us.stock (opt-in, --source yahoo) | `https://query1.finance.yahoo.com/v8/finance/chart/AAPL` | none | 200 | 399 | **ALIVE** | the only keyless US equity bars path off fornax |
| YahooChartSource | fx.spot (11 research scripts, qs-sbws) | `https://query1.finance.yahoo.com/v8/finance/chart/EURUSD=X` | none | 200 | 355 | **ALIVE** | reachable, but qs-sbws rules it unusable for FX return research |
| YahooMacroSource | macro (VIX/DXY/^TNX fallback) | `https://query1.finance.yahoo.com/v8/finance/chart/^VIX` | none | 200 | 376 | **ALIVE** | last leg of the default macro composite chain |
| CCXTSource (as the repo constructs it) | crypto.perp (sole data plane) / crypto.spot opt-in | `ccxt.okx public REST` | none | — | — | **DEAD** | NetworkError: okx GET https://www.okx.com/api/v5/public/instruments?instType=SPOT |
| ccxt.okx with session.trust_env=True (control arm) | crypto.perp / crypto.spot | `ccxt.okx public REST` | none | 200 | 2745 | **ALIVE** | trust_env=True: fetch_ohlcv('BTC/USDT','1d') -> 3 rows, last bar opens 2026-08-30 |
| StockAnalysisSource | us.stock incl. delisted | `https://stockanalysis.com/api/symbol/s/AAPL/history` | none | 200 | 482 | **ALIVE** | the keyless delisted-inclusive US bars path (post-IPO cohorts) |
| StockAnalysisIPOSource | us.ipo (us_ipo contract) | `https://stockanalysis.com/ipos/2024/__data.json` | none | 200 | 500 | **ALIVE** | IPO calendar, pit=partial |
| GeckoTerminalSource | crypto DEX pools (stub, unregistered) | `https://api.geckoterminal.com/api/v2/networks` | none | 200 | 434 | **ALIVE** | qs-dhj evaluation stub, not SoT |
| HistDataQuoteSource | fx.spot tick/quote (qs-m8ez second source) | `https://www.histdata.com/download-free-forex-data/` | none | 200 | 905 | **ALIVE** | the FX second source qs-sbws routes new work to |
| FredCsvMacroSource | macro rates (UST curve, SOFR/EFFR, WALCL...) | `https://fred.stlouisfed.org/graph/fredgraph.csv` | none | — | 25327 | **DEAD** | ReadTimeout: HTTPSConnectionPool(host='fred.stlouisfed.org', port=443): Read timed out. (read timeout=25.0) |
| FredCsvMacroSource | macro rates (SR_* G10 short end, qs-jmcq) | `https://fred.stlouisfed.org/graph/fredgraph.csv` | none | — | 25371 | **DEAD** | ReadTimeout: HTTPSConnectionPool(host='fred.stlouisfed.org', port=443): Read timed out. (read timeout=25.0) |
| (control arm) api.stlouisfed.org | macro — separates 'FRED blocks this host' from 'that path is broken' | `https://api.stlouisfed.org/fred/series` | none | 400 | 301 | **ALIVE** | host answered HTTP 400 — 400 (missing api_key) proves the org answers us; the keyless CSV hosts stall |
| AlfredVintageSource | macro PIT vintages (macro_vintage contract) | `https://alfred.stlouisfed.org/graph/alfredgraph.csv` | none | — | 25473 | **DEAD** | ReadTimeout: HTTPSConnectionPool(host='alfred.stlouisfed.org', port=443): Read timed out. (read timeout=25.0) |
| CBOEIndexSource | macro vol term structure (VIX9D/3M/6M/VVIX) | `https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX3M_History.csv` | none | 200 | 500 | **ALIVE** | free deep vol term structure |
| CBOEVolumeSource | macro structure (PCR_TOTAL, CBOE_OPT_VOL, US_DERIV_SPOT_VOL_RATIO) | `https://cdn.cboe.com/resources/options/volume_and_call_put_ratios/totalpc.csv` | none | 200 | 410 | **ALIVE-BUT-STALE** | 3253 rows, last observation 2019-10-04 (2522d old) |
| (unwired) CBOE daily market_statistics | macro structure — the live replacement for totalpc.csv | `https://cdn.cboe.com/data/us/options/market_statistics/daily/<YYYY-MM-DD>_daily_options` | none | 200 | 542 | **ALIVE** | parse_cboe_daily_options exists but no source calls it — answered for 2026-08-28 |
| CMEVolumeSource | macro structure (CME_ES_VOL) | `https://www.cmegroup.com/market-data/volume-open-interest/equity-volume.csv` | none | 403 | 404 | **NOT-ENTITLED** | the CME leg of US_DERIV_SPOT_VOL_RATIO |
| DeribitVolSource | macro crypto vol (DVOL_BTC / DVOL_ETH) | `https://www.deribit.com/api/v2/public/get_volatility_index_data` | none | 200 | 323 | **ALIVE** | the crypto VIX |
| quant.data.funding.deribit | crypto.perp funding | `https://www.deribit.com/api/v2/public/get_funding_rate_history` | none | 200 | 458 | **ALIVE** | funding panel leg |
| quant.data.options.deribit_chain | crypto.option (the only options chain we can reach) | `https://www.deribit.com/api/v2/public/get_instruments` | none | 200 | 467 | **ALIVE** | qs-knh4: live chain, but the archive is a 7-day snapshot |
| DefiLlamaStablecoinSource | macro crypto liquidity | `https://stablecoins.llama.fi/stablecoincharts/all` | none | 200 | 572 | **ALIVE** | stablecoin aggregate |
| DBnomicsSource | macro money (M1_EA / M2_EA / *_CN / M2_JP) | `https://api.db.nomics.world/v22/series/ECB/BSI/M.U2.Y.V.M10.X.1.U2.2300.Z01.E` | none | 200 | 5376 | **ALIVE** | ECB / NBS / IMF mirror |
| EastmoneyMacroSource | macro money CN (M0/M1/M2_CN) | `https://datacenter-web.eastmoney.com/api/data/v1/get` | none | 200 | 1421 | **ALIVE** | CN money supply primary |
| OKXContractStatSource | macro crypto structure (okx_stat) | `https://www.okx.com/api/v5/rubik/stat/contracts/open-interest-volume` | none | 200 | 592 | **ALIVE** | OI/volume regime feature |
| OKXStructureSource | macro crypto structure (CRYPTO_PERP_SPOT_VOL_RATIO) | `https://www.okx.com/api/v5/market/candles` | none | 200 | 527 | **ALIVE** | perp/spot quote-volume ratio |
| PolymarketSource / PolymarketFedSource | polymarket.binary + macro prediction | `https://gamma-api.polymarket.com/events` | none | 200 | 504 | **ALIVE** | event-market probability bars |
| quant.data.polymarket.api | polymarket.binary price history | `https://clob.polymarket.com/markets` | none | 200 | 574 | **ALIVE** | price-history leg |
| AlternativeMeCryptoFngSource | sentiment (crypto fear & greed) | `https://api.alternative.me/fng/` | none | 200 | 424 | **ALIVE** | the only wired SentimentSource |
| EdgarFundamentalSource | us fundamentals PIT (us_edgar_fundamentals) | `https://www.sec.gov/files/company_tickers.json` | none | 200 | 491 | **ALIVE** | the PIT fundamentals backbone (qs-y58 says PIT production stays here) |
| EdgarFundamentalSource | us fundamentals PIT | `https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json` | none | 200 | 359 | **ALIVE** | XBRL companyfacts (AAPL) |
| SecIssuanceSource | us issuance (us_issuance) | `https://www.sec.gov/Archives/edgar/full-index/2024/QTR1/form.idx` | none | 200 | 555 | **ALIVE** | issuance axis |
| SecForm4Source | us insider (us_insider_form4) | `https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets/2024q1_form345.zip` | none | 200 | 516 | **ALIVE** | Form 4 quarterly TSVs |
| quant.data.fundamentals.bulk | us fundamentals bulk | `https://www.sec.gov/files/dera/data/financial-statement-data-sets/2024q1.zip` | none | 200 | 396 | **ALIVE** | DERA financial statement data sets |
| quant.data.shortdata.finra | us short volume (us_short_volume) | `https://cdn.finra.org/equity/regsho/daily/CNMSshvol20240102.txt` | none | 200 | 593 | **ALIVE** | daily short volume |
| quant.data.shortdata.finra | us short interest (us_short_interest) | `https://api.finra.org/partitions/group/otcMarket/name/consolidatedShortInterest` | none | 200 | 948 | **ALIVE** | bi-monthly consolidated short interest |
| quant.data.cot | futures positioning (cftc_cot) | `https://publicreporting.cftc.gov/resource/6dca-aqww.json` | none | 200 | 548 | **ALIVE** | COT positioning |
| KenFrenchSource | factor returns (FactorReturnStore) | `https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Research_Data_Factors_CSV.zip` | none | 200 | 562 | **ALIVE** | the free factor-return benchmark, 1926-> |
| JKPFactorSource | factor returns (global) | `https://jkpfactors.s3.amazonaws.com/` | none | 200 | 530 | **ALIVE** | JKP global factor data — entitlement-gated |
| quant.data.funding.binance_vision | crypto funding (crypto_funding) | `https://data.binance.vision/data/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-fundingRate-2024-01.zip` | none | 200 | 779 | **ALIVE** | funding-rate archive |
| RawSource (registry default: us.stock / fx.spot / crypto.spot) | us.stock / fx.spot / crypto.spot — the declared SoT | `fornax raw store (quant.data.raw.raw_root())` | none | — | — | **UNREACHABLE-FROM-CLOUD** | RawUnavailableError (correct off-fornax): fornax raw not reachable for us.stock.AAPL (exchange 'US') on this host — run via scripts/fornax where the raw lives, or pass an explicit source (e.g. EODHDEODSource) to opt into |
| quant.data.raw | raw zone root | `quant.data.raw.raw_root()` | none | — | — | **UNREACHABLE-FROM-CLOUD** | /root/workspace/zc/data_lake absent on this host (by design) — raw/<vendor>/ adapters read from here |
| CNStockSource (registry default: cn.stock) | cn.stock | `quant.data.cn_ashare.cn_root()` | none | — | — | **UNREACHABLE-FROM-CLOUD** | /root/dataset/cn_stock absent on this host (by design) — licensed jqdata parquet, frozen at 2026-06-26 per SplicedCnSource |
| NpzMatrixSource | global equity / fx / crypto npz panels (crossasset contracts) | `cn_archive_root()/stock_data (+ fx_data / crypto_data)` | none | — | — | **UNREACHABLE-FROM-CLOUD** | /root/dataset/stock_data absent on this host (by design) — qs-22e7: survivorship-heavy, 64 years zero delistings |
| xch shared EODHD mirror (PR #710, read-only) | us options / fundamentals / earnings / bonds / global eod | `cn_archive_root()/eodhd` | none | — | — | **UNREACHABLE-FROM-CLOUD** | /root/dataset/eodhd absent on this host (by design) — PR #710's 13 contracts live here; unverified-from-here |
| IBSource | us equity / futures / fx bars via IB | `tcp://127.0.0.1:4001 (IB Gateway)` | none | — | 0 | **UNREACHABLE-FROM-CLOUD** | ConnectionRefusedError on 127.0.0.1:4001 — no gateway in this container; qs-3mad archive is 2.85y; qs-knh4 blocker is the OPRA subscription |
| IBSource | us equity / futures / fx bars via IB | `tcp://127.0.0.1:7497 (TWS paper)` | none | — | 0 | **UNREACHABLE-FROM-CLOUD** | ConnectionRefusedError on 127.0.0.1:7497 — no gateway in this container; same gateway, paper port |
| OpenBBSource / OpenBBFundamentalSource / OpenBBMacroSource | us equity + fundamentals + macro (openbb_* contracts) | `python package `openbb` (isolated venv per docs)` | none | — | — | **MISSING-DEP** | `import openbb` fails in this venv — qs-y58's proposed cheaper path to fundamentals |
| AksharedCNSource / SplicedCnSource tail | cn.stock fresh tail (cn_akshare_increment) | `python package `akshare`` | none | — | — | **MISSING-DEP** | `import akshare` fails in this venv — the only thing that thaws the frozen jqdata skeleton |
| PytrendsSource | us search trends (us_search_trends) | `python package `pytrends`` | none | — | — | **MISSING-DEP** | `import pytrends` fails in this venv — search-trends axis |
| jqdata live SDK | cn.stock live | `python package `jqdatasdk`` | none | — | — | **MISSING-DEP** | `import jqdatasdk` fails in this venv — only the on-disk parquet is used; the SDK is not installed |
| quant.data.options.black_scholes (qs-o5l1 Jaeckel inversion) | options implied vol | `python package `py_vollib`` | none | — | — | **MISSING-DEP** | `import py_vollib` fails in this venv — qs-d8im / qs-t0mh both reason about the vollib inversion |
