# 4b · 模块地图

!!! note "AST 生成(表体 = 事实来源) + docsgov 新鲜度闸(qs-6yyk.27)"
    下表由 `quant.docsgov.module_map` 扫描 `src/quant/**/*.py` 生成,回答 [4 · 模块依赖图](module-graph.md)
    没回答的问题:**每个模块具体是干什么的、现在还有谁在调用它**。委托生成但**不是**构建时动态注入
    ——`--write` 把结果**提交**进本页,不带 `--write` 时只检查是否与 AST 现状一致,漂了就 pre-push/CI 红。

2026-08 收缩战役(epic `qs-6yyk`)删过判定"0 静态 importer"的模块,删错了——agent 常常**临场
`import` 一个工具模块跑一次拿结果,从不留下 import 记录**。「0 importer」量的是长期依赖,量不出
"这是不是一个有用的能力"。**读角色标签的规则:**

| role | 含义 |
|---|---|
| `entry` | CLI(`quant.cli` 注册)/ web router(`web/app.py` include_router)/ githook·CI workflow 的 `python -m` 入口 |
| `kernel` | 住在 `quant.core` / `config` / `config_markets` / `probes` —— 基础设施,不看 importer 数 |
| `wired` | ≥1 个 `src/quant` 下**跨包**的 importer —— 常规意义上的"活跃依赖" |
| `tool` | **0 个跨包 src importer,但有专属测试文件或真实模块级 docstring** —— 「可临场调用」,不是死代码 |
| `test-only` | 只有 `tests/` 直接 import 它 |
| `research-support` | 只有 `research/` 直接 import 它 |
| `private` | 文件名以 `_` 开头(`__init__`/`__main__` 除外) |

**铁律:`tool` = 零静态 importer 的能力型模块,不是死代码;删除/迁移前先来这页查它的 role,
`tool`/`kernel`/`entry` 一律不因"没人 import"当作候选。** 精确判定算法见
`src/quant/docsgov/module_map.py::classify_role` 的 docstring(优先级表)。

相关:[3 · 扩展缝(ABC)](seams.md)(四个 ABC 住各包 `base.py`——部分走工厂函数/re-export 间接拿
实例,role 未必是 `wired`,这正是本页存在的理由) · [2 · 数据面与流](data-flow.md) ·
[4 · 模块依赖图](module-graph.md)(包级边;本页是逐模块明细)。

重新生成:`uv run python -m quant.docsgov module-map --write`(写回)/ 不带 `--write`(只检查)/
`uv run python -m quant.docsgov all`(挂进 pre-push·CI 的硬闸集合)。

<!-- AUTOGEN:MODULE_MAP:BEGIN -->
**汇总**:entry 25 · kernel 16 · wired 113 · tool 280 · test-only 3 · private 4(共 441 个模块)。

### 基础 tier

**`quant.config`** —— pydantic-settings + config/*.yaml 读取

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.config` | 409 | kernel | ``Settings`` — the ``.env``-backed pydantic config. ``settings()`` is ``lru_cache``d; tests | src:39 · tests:32 · research:13 · scripts:9 | runtime caller: papertrack |

**`quant.core`** —— Symbol / 交易日历 / MarketStructure / audit(GateResult+Severity)

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.core` | 13 | kernel | — | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.core.audit` | 28 | kernel | Shared audit vocabulary for data quality and experiment gates. | src:6 · tests:9 · research:0 · scripts:0 | — |
| `quant.core.bd_cli` | 70 | kernel | Shared beads (``bd``) CLI helpers — actor attribution + binary resolve. | src:2 · tests:2 · research:0 · scripts:0 | — |
| `quant.core.cadence` | 300 | kernel | Cadence — the rebalance-frequency ladder as a first-class config axis (qs-lve.12). | src:4 · tests:5 · research:0 · scripts:0 | runtime caller: papertrack |
| `quant.core.clock` | 313 | kernel | Market calendar abstraction. Uses exchange_calendars for traditional markets, | src:19 · tests:3 · research:23 · scripts:0 | runtime caller: papertrack |
| `quant.core.cost_model` | 319 | kernel | cost_model — the single source of truth for *how much a trade actually costs*, per market. | src:10 · tests:13 · research:27 · scripts:1 | runtime caller: execution.engine, papertrack, scheduler |
| `quant.core.financing` | 314 | kernel | Financing on net exposure — the cost a non-self-financing book actually pays (qs-be5w). | src:4 · tests:4 · research:6 · scripts:0 | — |
| `quant.core.instruments` | 64 | kernel | instrument_spec — ``config/markets/*.yaml`` is the single source of truth for per-market | src:5 · tests:4 · research:2 · scripts:0 | runtime caller: execution.engine |
| `quant.core.io` | 97 | kernel | Atomic file writes and tolerant JSONL reads — the tmp+fsync+``os.replace`` dance, once. | src:3 · tests:2 · research:0 · scripts:0 | — |
| `quant.core.market_structure` | 322 | kernel | Market-structure layer — turn a *desired* weight panel into an *achievable* one. | src:8 · tests:8 · research:32 · scripts:0 | — |
| `quant.core.research` | 39 | kernel | Neutral research contracts shared by strategy / backtest / experiment. | src:3 · tests:2 · research:2 · scripts:0 | — |
| `quant.core.symbols` | 43 | kernel | Symbol — market-prefixed instrument identifier. | src:56 · tests:86 · research:90 · scripts:2 | runtime caller: execution.engine, papertrack, scheduler |
| `quant.core.types` | 115 | kernel | Core value types. All time-bearing types are timezone-aware UTC. | src:20 · tests:42 · research:2 · scripts:0 | runtime caller: execution.engine, scheduler |

### 数据 tier(raw/bars/panel 的唯一看门人)

**`quant.data`** —— DataSource ABC + 各 vendor 源 + BarStore 存储 + 质量体检 + PIT universe

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.data` | 66 | tool | Front door for the data plane (qs-e1nu.20). | src:0 · tests:3 · research:0 · scripts:0 | — |
| `quant.data.alpaca_bars` | 315 | tool | Alpaca SIP minute bars — raw archiver + reader (contract ``us.intraday_1m_alpaca``). | src:0 · tests:1 · research:1 · scripts:1 | — |
| `quant.data.archive_health` | 682 | tool | EODHD archive health monitor + cheap pipeline repair — the cron half of the lake. | src:0 · tests:1 · research:0 · scripts:1 | — |
| `quant.data.artifacts` | 273 | tool | Cleaned, content-hashed data artifacts. Cleaning happens once here, not per agent. | src:0 · tests:4 · research:7 · scripts:1 | — |
| `quant.data.base` | 146 | tool | DataSource abstract base class. | src:0 · tests:5 · research:0 · scripts:0 | — |
| `quant.data.baseline` | 77 | wired | Baseline panel loader — the shared "no network once provisioned" entry point. | src:1 · tests:2 · research:8 · scripts:0 | — |
| `quant.data.cn_ashare` | 791 | wired | quant.data.cn_ashare — the one place A-share cross-sectional research data is assembled. | src:3 · tests:6 · research:58 · scripts:1 | — |
| `quant.data.cn_splice` | 167 | tool | cn_splice — chain the frozen jqdata skeleton with the AkShare free increment, seam-clean. | src:0 · tests:4 · research:0 · scripts:0 | — |
| `quant.data.commands` | 425 | entry | ``quant.data``'s CLI surface — ingest / inspect / audit the data plane (qs-e1nu.11). | src:3 · tests:3 · research:0 · scripts:0 | CLI entry (`quant.cli.COMMAND_MODULES`); runtime caller: papertrack |
| `quant.data.contract` | 464 | wired | Declarative data contracts — the catalog layer over :mod:`quant.data.quality`. | src:1 · tests:12 · research:1 · scripts:1 | — |
| `quant.data.cot` | 194 | tool | CFTC Commitments of Traders (COT) — Socrata fetch, normalization, PIT features. | src:0 · tests:1 · research:1 · scripts:1 | — |
| `quant.data.crossasset` | 534 | tool | fornax cross-asset panel loaders (raw->panel): wire the raw-only asset classes under | src:0 · tests:4 · research:7 · scripts:0 | — |
| `quant.data.crypto_universe` | 140 | tool | ccxt crypto universe — liquidity-ranked top-N spot pairs. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.data.factors` | 49 | tool | Factor-return data family: source-agnostic acquisition of factor return series. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.factors.base` | 48 | tool | FactorReturnSource abstract base + the long-format record contract. | src:0 · tests:3 · research:1 · scripts:0 | — |
| `quant.data.factors.catalog` | 116 | tool | Canonical factor-return catalog: one id, mapped to each vendor's series. | src:0 · tests:1 · research:3 · scripts:0 | — |
| `quant.data.factors.ingest` | 89 | tool | Cache-first factor-return load — the factor twin of :func:`quant.data.macro.ingest.load_macro`. | src:0 · tests:1 · research:3 · scripts:0 | — |
| `quant.data.factors.sources` | 1 | tool | Factor-return vendor adapters: Ken French Data Library (free, keyless). | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.factors.sources.jkp_src` | 153 | tool | JKPFactorSource — the Jensen-Kelly-Pedersen (2023) 131-factor library. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.factors.sources.ken_french_src` | 137 | tool | KenFrenchSource — monthly factor returns from the Ken French Data Library. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.factors.store` | 144 | wired | Git-friendly factor-return store: one append-only CSV per factor. | src:2 · tests:3 · research:3 · scripts:0 | — |
| `quant.data.fundamentals` | 0 | tool | — | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.fundamentals.base` | 44 | wired | Fundamentals typed family: point-in-time financial data keyed by filing date. | src:1 · tests:4 · research:0 · scripts:0 | — |
| `quant.data.fundamentals.bulk` | 456 | tool | SEC EDGAR bulk fundamentals — the Financial Statement Data Sets ingest path. | src:0 · tests:4 · research:6 · scripts:1 | — |
| `quant.data.fundamentals.edgar` | 119 | wired | SEC EDGAR fundamentals via the free companyfacts JSON API (point-in-time). | src:1 · tests:1 · research:5 · scripts:0 | — |
| `quant.data.fundamentals.ingest` | 36 | tool | Incremental fundamentals ingest — cache-first. | src:0 · tests:1 · research:5 · scripts:0 | — |
| `quant.data.fundamentals.pit` | 53 | wired | Point-in-time alignment of long-format fundamentals onto a trading-date axis. | src:1 · tests:3 · research:8 · scripts:0 | — |
| `quant.data.fundamentals.quality` | 65 | tool | Quality gates for fundamentals. PIT integrity is the headline check: given the | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.data.fundamentals.store` | 66 | tool | Append-only long-format fundamentals store (one parquet file), deduped on the | src:0 · tests:2 · research:6 · scripts:0 | — |
| `quant.data.funding` | 46 | tool | Crypto perp funding-rate data line (backlog qs-m2w). | src:0 · tests:0 · research:5 · scripts:0 | — |
| `quant.data.funding.binance_vision` | 296 | tool | Binance Vision (public static S3) funding-rate / klines / metrics archive. | src:0 · tests:1 · research:0 · scripts:1 | — |
| `quant.data.funding.deribit` | 77 | tool | Deribit funding history — the reconciliation source for the Binance archive. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.data.funding.panel` | 45 | tool | Daily funding panels off the normalized long frame — interval-regime aware. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.fx` | 322 | tool | Tradeable FX universe — the primitive that keeps synthetic crosses out of research. | src:0 · tests:1 · research:6 · scripts:0 | — |
| `quant.data.health` | 455 | wired | Store-wide data health: the other half of :mod:`quant.data.quality`. | src:2 · tests:3 · research:1 · scripts:0 | runtime caller: scheduler |
| `quant.data.index_carry` | 308 | tool | Per-leg carry inputs for books built on raw ``INDX`` price indices (qs-kuuy.9). | src:0 · tests:2 · research:2 · scripts:0 | — |
| `quant.data.ingest` | 204 | wired | ETL: pick the right DataSource for a symbol, fetch bars, persist to DuckDB + Parquet. | src:2 · tests:10 · research:25 · scripts:1 | runtime caller: scheduler |
| `quant.data.insider` | 27 | tool | SEC Form 4 insider-transactions typed family (source / store / pit). | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.insider.pit` | 100 | tool | Point-in-time signal construction over Form 4 records. | src:0 · tests:1 · research:2 · scripts:0 | — |
| `quant.data.insider.source` | 146 | tool | SEC quarterly "Insider Transactions Data Sets" → normalized Form 4 records. | src:0 · tests:2 · research:0 · scripts:1 | — |
| `quant.data.insider.store` | 60 | tool | Append-only insider-transactions store (one parquet file), deduped on the | src:0 · tests:1 · research:2 · scripts:1 | — |
| `quant.data.ipo` | 41 | tool | US IPO calendar axis — listing events, PIT selectors, survivorship-complete by design. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.ipo.pit` | 144 | tool | Point-in-time primitives over the IPO calendar — event age, cohort masking, identity guard. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.data.ipo.source` | 228 | tool | stockanalysis.com IPO calendar → normalized listing records. | src:0 · tests:2 · research:0 · scripts:1 | — |
| `quant.data.ipo.store` | 59 | tool | Append-only IPO-calendar store (one parquet), deduped on (symbol, ipo_date). | src:0 · tests:1 · research:1 · scripts:1 | — |
| `quant.data.issuance` | 29 | tool | New-issuance / IPO-supply typed family (source / store / pit). | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.issuance.pit` | 71 | wired | Point-in-time issuance-supply intensity over EDGAR filings. | src:2 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.issuance.source` | 126 | tool | SEC EDGAR quarterly form index → normalized new-issuance records. | src:0 · tests:3 · research:1 · scripts:1 | — |
| `quant.data.issuance.store` | 52 | wired | Append-only new-issuance store (one parquet file), deduped on the accession | src:1 · tests:1 · research:2 · scripts:1 | — |
| `quant.data.lending` | 42 | wired | Securities lending / HTB (hard-to-borrow) PIT panels (qs-1yp.12 / G5.6). | src:1 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.liquidity` | 66 | wired | Liquidity filter — restrict a cross-sectional universe to tradeable names. | src:2 · tests:3 · research:5 · scripts:0 | — |
| `quant.data.macro` | 9 | tool | Macro data family: source-agnostic acquisition of macro time series. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.macro.base` | 100 | tool | MacroSource abstract base + the long-format record contract. | src:0 · tests:20 · research:1 · scripts:0 | — |
| `quant.data.macro.catalog` | 491 | wired | Canonical macro-series catalog: one id, mapped to each vendor's symbol. | src:3 · tests:6 · research:1 · scripts:1 | — |
| `quant.data.macro.ingest` | 224 | wired | Cache-first macro load — the macro twin of :func:`quant.data.ingest.load_bars`. | src:3 · tests:5 · research:19 · scripts:1 | — |
| `quant.data.macro.rates` | 134 | wired | Short-rate resolution for financing costs (qs-be5w). | src:1 · tests:3 · research:3 · scripts:0 | — |
| `quant.data.macro.reconcile` | 79 | tool | Level-based macro reconciliation (yields / indices). | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.macro.sources` | 1 | tool | Macro vendor adapters: EODHD (live), Yahoo (free fallback), composite. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.macro.sources.alfred_src` | 90 | tool | ALFRED vintage macro source — the series *as it was published* on a given date. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.macro.sources.cboe_src` | 80 | tool | CBOE macro source - free vol indices off the CBOE CDN. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.macro.sources.cboe_volume_src` | 103 | tool | CBOE options volume + put/call — free ``totalpc.csv`` into macro store. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.data.macro.sources.cme_volume_src` | 61 | tool | CME exchange volume adapter — fixture CSV primary; live fetch optional. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.macro.sources.composite` | 37 | tool | CompositeMacroSource — primary vendor first, fallback fills only the gaps. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.macro.sources.dbnomics_src` | 91 | tool | DBnomics — one keyless aggregator for ECB / NBS / IMF / BIS statistical series. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.macro.sources.defillama_src` | 82 | tool | DefiLlama stablecoin aggregate — on-chain dollar liquidity as a macro series. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.macro.sources.deribit_src` | 106 | tool | Deribit macro source - free, keyless crypto implied-vol indices (DVOL). | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.macro.sources.eastmoney_src` | 112 | tool | Eastmoney data-center — full-history China money supply (M0/M1/M2), keyless. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.macro.sources.eodhd_indicator_src` | 105 | tool | EODHD macro-*indicator* source — paved today, dormant until the plan is upgraded. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.data.macro.sources.eodhd_src` | 89 | tool | EODHD macro source — reads priced macro series off the EOD endpoint. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.macro.sources.fred_csv_src` | 101 | tool | FRED via the public CSV endpoint — no API key, no entitlement, no vendor account. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.data.macro.sources.okx_stat_src` | 88 | tool | OKX contract open-interest / volume stats — exchange-side crypto leverage as macro series. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.macro.sources.okx_structure_src` | 82 | tool | OKX crypto structure ratio — monthly perp quote vol / spot quote vol. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.macro.sources.polymarket_src` | 168 | tool | Polymarket FOMC markets stitched into one macro series: P(cut at the *next* meeting). | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.macro.sources.structure_ratio_src` | 145 | tool | US derivatives/spot monthly volume ratio — CBOE + CME over SPY share volume. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.data.macro.sources.yahoo_src` | 98 | tool | Yahoo macro source — free, keyless fallback via the v8 chart endpoint. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.macro.store` | 169 | wired | Git-friendly macro store: one append-only CSV per series under ``market_data/macro``. | src:3 · tests:6 · research:21 · scripts:1 | — |
| `quant.data.macro.structure` | 130 | tool | Market structure ratios — parsers + causal extreme-drift helper (qs-hcm). | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.data.openbb` | 39 | tool | OpenBB ODP facade — optional collection seam, never the warehouse SoT. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.openbb.archive` | 51 | tool | Idempotent materialization into ``raw/openbb/<provider>/<dataset>/``. | src:0 · tests:1 · research:0 · scripts:1 | — |
| `quant.data.openbb.client` | 38 | tool | Lazy OpenBB import boundary (optional ``[openbb]`` extra). | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.data.openbb.fundamental_src` | 172 | tool | OpenBB fundamentals — exploration only; never production PIT. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.openbb.macro_recon` | 70 | tool | Catalog ↔ OpenBB FRED second-source reconciliation (non-PIT). | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.data.openbb.macro_src` | 94 | tool | OpenBB → MacroSource bridge (FRED and peers). Not a PIT vintage source. | src:0 · tests:2 · research:1 · scripts:0 | — |
| `quant.data.openbb.map_symbol` | 26 | tool | Symbol ↔ OpenBB/provider ticker mapping. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.openbb.probe` | 38 | tool | Coverage / discovery probe — offline-friendly when a snapshot is injected. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.openbb.source` | 130 | tool | ``OpenBBSource`` — thin DataSource adapter over OpenBB equity/price routes. | src:0 · tests:4 · research:0 · scripts:0 | — |
| `quant.data.openbb.to_bars` | 49 | tool | Map OpenBB historical price frames to the DataSource bars contract. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.openbb.to_fundamentals` | 66 | tool | Map OpenBB fundamental frames to RECORD_COLS — explicit non-PIT by default. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.openbb.to_macro` | 33 | tool | Map OpenBB economy/FRED frames to ``MACRO_COLS``. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.options` | 53 | tool | CN exchange-traded options — implied-vol / VRP / put-call-skew provider and overlay. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.options.black_scholes` | 206 | wired | Black-Scholes price + greeks + implied-vol inversion — the pricing core for a | src:3 · tests:4 · research:2 · scripts:0 | — |
| `quant.data.options.deribit_chain` | 247 | wired | Deribit option-chain snapshots — the raw zone for a crypto options book (qs-cob1). | src:1 · tests:4 · research:2 · scripts:1 | runtime caller: papertrack |
| `quant.data.options.instrument` | 120 | wired | Crypto option instrument — lossless Deribit-name ↔ structured contract mapping. | src:1 · tests:3 · research:0 · scripts:0 | — |
| `quant.data.options.provider` | 262 | tool | OptionVolProvider — raw CN option archive -> ATM implied-vol / put-call-skew panels. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.data.options.reconcile` | 424 | tool | Reconcile OUR option pricing/greeks against Deribit's own published values (qs-cob2). | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.options.signals` | 118 | tool | VRP / skew regime signals — turn option-vol panels into a causal de-risking overlay. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.data.panel` | 321 | wired | ohlcv_panels/us_ohlcv_panels — the batch, market-specific, PIT-masked panel entry point. | src:2 · tests:7 · research:15 · scripts:0 | — |
| `quant.data.panel_view` | 363 | tool | panel_view — the cadence-generic field-panel primitive, plus its private helpers. | src:0 · tests:6 · research:0 · scripts:0 | — |
| `quant.data.polymarket` | 3 | tool | Polymarket event-market data family: Gamma/CLOB api, DataSource, fees, raw zone, event panel. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.polymarket.api` | 252 | tool | Gamma / CLOB HTTP client: the only module in this package that hits Polymarket endpoints | src:0 · tests:1 · research:0 · scripts:1 | — |
| `quant.data.polymarket.fees` | 17 | tool | feeType (vendor fee-schedule id, carried in the Gamma market payload) -> one-way taker bps. | src:0 · tests:1 · research:3 · scripts:0 | — |
| `quant.data.polymarket.panel` | 44 | tool | Event panel: (close, members) wide tables; the cross-sectional unit is an event, not an asset. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.polymarket.raw` | 33 | tool | The only reader of the Polymarket raw zone (layer discipline: raw paths are touched only in the | src:0 · tests:0 · research:4 · scripts:0 | — |
| `quant.data.polymarket.source` | 67 | tool | Polymarket daily bars source: close = YES token probability in [0,1]. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.data.provision` | 223 | tool | Bars-baseline provisioning — the remote vendor is the ONLY source of research bars. | src:0 · tests:9 · research:37 · scripts:0 | — |
| `quant.data.quality` | 1131 | wired | Data-quality / bias audit for OHLCV bars before they feed a backtest. | src:4 · tests:36 · research:44 · scripts:0 | runtime caller: scheduler |
| `quant.data.raw` | 492 | wired | EODHD raw-zone reader — the ``eodhd`` vendor backend of the raw → bars → panel pipeline. | src:2 · tests:10 · research:29 · scripts:3 | — |
| `quant.data.raw_carry` | 348 | tool | Long-history carry inputs from the raw zone — the ``fred`` / ``french`` / ``shiller`` backends. | src:0 · tests:1 · research:8 · scripts:0 | — |
| `quant.data.raw_ib` | 115 | tool | IBKR raw-zone reader — the ``ib`` vendor backend of the raw → bars → panel pipeline. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.reconcile` | 277 | tool | Systematic cross-source reconciliation — the multi-vendor agreement layer. | src:0 · tests:3 · research:4 · scripts:0 | — |
| `quant.data.reference` | 66 | wired | US static shares-outstanding + sector reference — the F1 ``size`` / industry data source. | src:1 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.registry` | 31 | tool | Backing lookup for market→source factories, keyed by ``(market_full, mode)``. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.data.sentiment` | 12 | tool | Sentiment data layer - the ``MacroSource`` twin for *market-sentiment* series. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.sentiment.catalog` | 60 | tool | Canonical sentiment-series catalog: one id, mapped to each vendor's symbol. | src:0 · tests:0 · research:0 · scripts:1 | — |
| `quant.data.sentiment.ingest` | 87 | tool | Cache-first sentiment load - the sentiment twin of | src:0 · tests:1 · research:1 · scripts:1 | — |
| `quant.data.sentiment.sources` | 1 | tool | Sentiment source adapters. Free-tier first: only Alternative.me is wired. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.sentiment.sources.alt_me_fng_src` | 88 | tool | Alternative.me crypto Fear & Greed source - free, keyless, daily. | src:0 · tests:5 · research:0 · scripts:0 | — |
| `quant.data.sentiment.store` | 139 | tool | Git-friendly sentiment store: one append-only CSV per series under | src:0 · tests:3 · research:1 · scripts:1 | — |
| `quant.data.shared_calendar` | 57 | tool | Reader for the shared EODHD earnings calendar — contract ``us.calendar_earnings``. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.data.shared_intraday` | 128 | tool | Reader for the shared EODHD hourly mirror — contract ``us.intraday_1h_shared``. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.data.shortdata` | 17 | tool | FINRA two-track short data line: semi-monthly short interest (stock) + daily Reg SHO short | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.shortdata.finra` | 390 | wired | FINRA two-track short data: URL / parsing / normalisation / idempotent archive plan / loading | src:1 · tests:1 · research:1 · scripts:1 | — |
| `quant.data.shortdata.panels` | 52 | wired | PIT alignment and research panels (track A: delta-SI / days-to-cover; track B: | src:1 · tests:1 · research:1 · scripts:0 | — |
| `quant.data.smallcap` | 217 | tool | US small-cap / micro-cap survivorship-free research universe. | src:0 · tests:2 · research:6 · scripts:0 | — |
| `quant.data.sources` | 0 | tool | — | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.sources.akshare_cn_src` | 281 | tool | AksharedCNSource — free East-money A-share increment to thaw the frozen jqdata skeleton. | src:0 · tests:4 · research:0 · scripts:0 | — |
| `quant.data.sources.ccxt_src` | 111 | tool | ccxt-based crypto data source (150+ exchanges, unified API). | src:0 · tests:7 · research:3 · scripts:0 | — |
| `quant.data.sources.cn_futures_src` | 141 | tool | CNFuturesSource — CFFEX/SHFE/... single-contract daily bars from the fornax jqdata archive. | src:0 · tests:2 · research:2 · scripts:0 | — |
| `quant.data.sources.cn_stock_src` | 140 | tool | CNStockSource — A-share daily bars from the fornax jqdata parquet (``~/dataset/cn_stock``). | src:0 · tests:5 · research:2 · scripts:0 | — |
| `quant.data.sources.eodhd_eod_src` | 131 | tool | EODHD daily EOD source — ``/api/eod``, including delisted tickers. | src:0 · tests:5 · research:5 · scripts:0 | — |
| `quant.data.sources.eodhd_intraday_src` | 161 | tool | EODHD intraday source — 1m/5m/1h bars off the ``/api/intraday`` endpoint. | src:0 · tests:4 · research:7 · scripts:0 | — |
| `quant.data.sources.gecko_src` | 91 | tool | GeckoTerminal OHLCV adapter stub — Solana DEX pools (qs-dhj). | src:0 · tests:3 · research:0 · scripts:0 | — |
| `quant.data.sources.ib_fx_source` | 59 | tool | ``fx.spot`` bars from the archived IBKR IDEALPRO history — the raw-zone twin of ``IBSource``. | src:0 · tests:3 · research:0 · scripts:0 | — |
| `quant.data.sources.ib_source` | 482 | tool | ib_source -- Interactive Brokers as a first-class :class:`~quant.data.base.DataSource`. | src:0 · tests:7 · research:0 · scripts:2 | — |
| `quant.data.sources.npz_matrix_src` | 263 | tool | NpzMatrixSource — global equities / FX / crypto bars from the fornax ``.npz`` matrices. | src:0 · tests:5 · research:3 · scripts:0 | — |
| `quant.data.sources.raw_src` | 76 | tool | RawSource — the raw-only default bar source (fornax is the single source of truth). | src:0 · tests:7 · research:1 · scripts:0 | — |
| `quant.data.sources.spliced_cn_src` | 90 | tool | SplicedCnSource — THE single A-share bars seam: frozen jqdata history + AkShare fresh tail. | src:0 · tests:3 · research:0 · scripts:0 | — |
| `quant.data.sources.stockanalysis_src` | 165 | tool | stockanalysis.com daily-history adapter — the delisted-inclusive US equity bars source. | src:0 · tests:2 · research:1 · scripts:1 | — |
| `quant.data.sources.yahoo_chart_src` | 180 | tool | Yahoo Finance v8 chart endpoint data source for US equities. | src:0 · tests:4 · research:26 · scripts:1 | — |
| `quant.data.storage` | 3 | test-only | — | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.storage.base` | 43 | wired | Structural interface shared by bar stores that back incremental ingest. | src:1 · tests:0 · research:0 · scripts:0 | runtime caller: papertrack |
| `quant.data.storage.csv_store` | 169 | wired | CSV bar archive: one append-only file per symbol+timeframe. | src:5 · tests:17 · research:56 · scripts:0 | runtime caller: papertrack |
| `quant.data.storage.duckdb_store` | 140 | wired | DuckDB-backed bar storage. One table: bars(symbol, timeframe, ts, ohlcv). | src:2 · tests:5 · research:0 · scripts:1 | runtime caller: scheduler |
| `quant.data.storage.intraday_store` | 127 | tool | Local intraday bar store: one partitioned parquet file per symbol+timeframe. | src:0 · tests:2 · research:4 · scripts:0 | — |
| `quant.data.storage.r2_artifacts` | 82 | tool | Cloudflare R2 (S3-compatible) artifact store. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.tick` | 24 | tool | Tick / LOB optional microstructure seam — **non-SoT**, not default ingest. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.tick.aggregate` | 155 | tool | tick → bar aggregation (qs-lve.11): time / tick / volume bars. | src:0 · tests:6 · research:0 · scripts:0 | — |
| `quant.data.tick.base` | 62 | tool | Optional tick / LOB microstructure seam — **not** the bars SoT. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.data.tick.histdata` | 344 | tool | HistData.com FX quote source — an independent, bid/ask-resolved second FX feed. | src:0 · tests:1 · research:5 · scripts:0 | — |
| `quant.data.tick.quotes` | 205 | tool | Quote-driven bars — build bars from a book, and *measure* the spread instead of assuming it. | src:0 · tests:1 · research:5 · scripts:0 | — |
| `quant.data.tick.recorded` | 83 | tool | Paper / recorded tick+LOB adapter — replay in-memory frames or on-disk parquet. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.trends` | 22 | tool | Search-attention typed family (source / store / pit). | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.trends.pit` | 61 | wired | Point-in-time search-attention saturation over Trends snapshots. | src:1 · tests:1 · research:1 · scripts:0 | — |
| `quant.data.trends.source` | 110 | tool | Google Trends interest-over-time → normalized as-of snapshot records. | src:0 · tests:2 · research:0 · scripts:1 | — |
| `quant.data.trends.store` | 85 | wired | As-of snapshot store for Google Trends interest. | src:1 · tests:1 · research:1 · scripts:1 | — |
| `quant.data.universe` | 191 | tool | Point-in-time S&P 500 membership — the antidote to survivorship bias. | src:0 · tests:5 · research:7 · scripts:2 | — |
| `quant.data.universe_pipeline` | 200 | tool | Composable point-in-time universe selection — a cross-sectional analog of | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.data.warehouse_report` | 805 | wired | quant.data.warehouse_report — data warehouse status page generated dynamically from live sources. | src:1 · tests:1 · research:0 · scripts:0 | — |

**`quant.vault`** —— 因子/策略/book 研究工件库(parquet+meta)

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.vault` | 256 | wired | Unified research-artifact vault: factors, strategies, books — one addressable store. | src:8 · tests:9 · research:5 · scripts:1 | — |

### 信号 tier

**`quant.alpha`** —— Factor ABC + 横截面因子 + 公式编译闸 + 生成器

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.alpha` | 35 | test-only | — | src:0 · tests:3 · research:0 · scripts:0 | — |
| `quant.alpha.alpha101` | 84 | tool | WorldQuant "101 Formulaic Alphas" (Kakushadze 2016, arXiv:1601.00991) as causal features. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.alpha.base` | 20 | tool | Factor ABC. A Factor maps a bars DataFrame into a numeric Series. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.alpha.breadth` | 85 | tool | The Fundamental Law of Active Management (Grinold-Kahn) and its estimators. | src:0 · tests:4 · research:1 · scripts:0 | — |
| `quant.alpha.catalog` | 664 | wired | Unified factor catalog — every factor source normalized into one tagged schema. | src:1 · tests:4 · research:1 · scripts:0 | — |
| `quant.alpha.cn_option_variance` | 886 | tool | CN ETF-option **variance harvesting** — the sell-side book pod A said it could not build. | src:0 · tests:2 · research:3 · scripts:0 | — |
| `quant.alpha.combo` | 149 | wired | Portfolio-combo primitives: blend several sleeve weight books into one book. | src:1 · tests:4 · research:2 · scripts:0 | — |
| `quant.alpha.cross_section` | 109 | wired | Market-agnostic cross-sectional factors. | src:2 · tests:6 · research:18 · scripts:0 | — |
| `quant.alpha.decay` | 94 | tool | Alpha decay estimation — how fast a signal loses its predictive edge. | src:0 · tests:3 · research:0 · scripts:0 | — |
| `quant.alpha.deribit_variance` | 186 | tool | Deribit crypto options -> the existing variance-harvest simulator (qs-cob4). | src:0 · tests:1 · research:2 · scripts:0 | — |
| `quant.alpha.features` | 106 | wired | Composable, strictly-causal cross-sectional feature transforms. | src:1 · tests:2 · research:8 · scripts:0 | — |
| `quant.alpha.field_catalog` | 151 | tool | One owner for every cross-modal panel field name and its LLM semantic card (qs-06b). | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.alpha.forecast` | 39 | tool | Turn a raw signal into an expected-return forecast — Grinold's refinement rule. | src:0 · tests:2 · research:1 · scripts:0 | — |
| `quant.alpha.formulaic` | 107 | wired | Compile formula strings into panel factors — the gate for internet-sourced alphas. | src:1 · tests:2 · research:6 · scripts:0 | — |
| `quant.alpha.fundamental_cn` | 342 | tool | A-share fundamental factor library — the first NON price-volume source in our catalog. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.alpha.fundamental_cn_specs` | 586 | tool | The A-share fundamental factor definitions — one expression each, all 13 JKP clusters. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.alpha.fundamental_us` | 282 | tool | US fundamental factor block from SEC EDGAR — the A-share block's counterpart (qs-co3z). | src:0 · tests:0 · research:1 · scripts:0 | — |
| `quant.alpha.fundamental_us_specs` | 538 | tool | US fundamental factor definitions — deliberately mirroring the A-share cluster layout. | src:0 · tests:0 · research:2 · scripts:0 | — |
| `quant.alpha.generator` | 335 | tool | Combinatorial formulaic-alpha generator — propose factors, the gates dispose. | src:0 · tests:1 · research:2 · scripts:0 | — |
| `quant.alpha.jungle` | 109 | tool | Alpha-Jungle — LLM proposes, MCTS searches, our gates dispose. | src:0 · tests:3 · research:4 · scripts:0 | — |
| `quant.alpha.jungle.dsl` | 233 | wired | Alpha-Jungle operator DSL — evaluate LLM-emitted formulaic alphas from the AAAI2026 paper. | src:1 · tests:6 · research:0 · scripts:0 | — |
| `quant.alpha.jungle.fsa` | 140 | tool | Frequent Subtree Avoidance — the paper's regularizer on generation (eq. 11-12). | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.alpha.jungle.mcts` | 339 | tool | The search — MCTS over formula space, guided by backtest feedback. | src:0 · tests:3 · research:0 · scripts:0 | — |
| `quant.alpha.jungle.persist` | 105 | tool | The miner -> vault seam: persist a mined zoo as research artifacts. | src:0 · tests:1 · research:3 · scripts:0 | — |
| `quant.alpha.jungle.proposer` | 475 | wired | The LLM seam — where a formula proposal comes from. | src:2 · tests:7 · research:0 · scripts:0 | runtime caller: scheduler |
| `quant.alpha.jungle.score` | 229 | tool | The five evaluation dimensions that steer the search. | src:0 · tests:3 · research:1 · scripts:0 | — |
| `quant.alpha.jungle.seeds_crossmodal` | 148 | tool | Cross-modal seed alphas — public formula definitions combining price with fundamentals. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.alpha.jungle.zoo` | 80 | tool | The effective alpha repository — the paper's ``F_zoo``. | src:0 · tests:4 · research:0 · scripts:0 | — |
| `quant.alpha.library` | 348 | wired | Unified factor library — the full public alpha zoos behind ONE spec/registry format. | src:1 · tests:6 · research:3 · scripts:0 | — |
| `quant.alpha.operators` | 166 | tool | Formulaic-alpha operator vocabulary (WorldQuant Alpha101 / GTJA Alpha191 primitives). | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.alpha.orthogonalize` | 69 | tool | Decorrelate a set of alpha signals before combining them. | src:0 · tests:2 · research:1 · scripts:0 | — |
| `quant.alpha.overnight` | 98 | tool | Overnight-return factors. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.alpha.price_vol` | 76 | tool | Classic price/volume factors. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.alpha.providers` | 1000 | wired | Data providers for the decoupled alpha queue — the requirement->panels registry. | src:2 · tests:12 · research:6 · scripts:0 | — |
| `quant.alpha.sources` | 281 | tool | Alpha sources — every authoring path emits ``AlphaDef``s into the one queue. | src:0 · tests:4 · research:1 · scripts:0 | — |
| `quant.alpha.spec` | 48 | wired | AlphaDef — the declarative alpha artifact (decoupled design <-> test queue). | src:2 · tests:4 · research:1 · scripts:0 | — |
| `quant.alpha.systematic` | 70 | tool | Systematic price-volume feature set (qlib Alpha158-style templates x windows) — the breadth engine. | src:0 · tests:1 · research:2 · scripts:0 | — |
| `quant.alpha.top_states` | 7 | tool | Top-detection states (top-escape): market-level [0,1] risk scalars for TopOverlay. | src:0 · tests:0 · research:5 · scripts:0 | — |
| `quant.alpha.top_states.funding_saturation` | 43 | tool | Funding leverage-saturation top-state — the crypto analog of top-escape signal #2. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.alpha.top_states.issuance_supply` | 37 | tool | Issuance/IPO-supply top-state (top-escape signal #4, qs-tp2). | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.alpha.top_states.news_elasticity` | 53 | tool | News-elasticity top-state (top-escape signal #5, qs-tp1). | src:0 · tests:1 · research:0 · scripts:0 | — |

**`quant.strategy`** —— Strategy ABC(引擎无关信号)+ 出场管理 ExitPolicy

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.strategy` | 4 | tool | — | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.strategy._tradable_seal` | 17 | private | Module-private capability for :mod:`quant.strategy.contract`. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.strategy.adapter` | 76 | tool | Bridge the single-asset strategy world to the cross-sectional gated chokepoint. | src:0 · tests:6 · research:1 · scripts:0 | — |
| `quant.strategy.base` | 50 | wired | Strategy ABC. Strategies emit discrete entries/exits (as a signed Series) | src:3 · tests:13 · research:4 · scripts:0 | — |
| `quant.strategy.book_strategy` | 348 | tool | book_strategy -- ONE Nautilus :class:`~nautilus_trader.trading.strategy.Strategy` that | src:0 · tests:2 · research:0 · scripts:1 | — |
| `quant.strategy.contract` | 416 | wired | contract -- the seam between a backtested book and the live strategy that runs it. | src:2 · tests:12 · research:0 · scripts:0 | runtime caller: papertrack |
| `quant.strategy.event_window` | 122 | tool | event_window — drive a batch strategy bar-by-bar, and PROVE the two paths agree (qs-lve.13). | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.strategy.exits` | 128 | tool | Declarative exit management — freqtrade's minimal_roi / stoploss / trailing / signal. | src:0 · tests:4 · research:4 · scripts:0 | — |
| `quant.strategy.sell_vol` | 209 | wired | sell_vol — turn an option-chain snapshot into a short-straddle order set (qs-y1na, cob4/5). | src:1 · tests:1 · research:0 · scripts:0 | runtime caller: papertrack |
| `quant.strategy.shadow_recorder` | 107 | wired | shadow_recorder -- ShadowRecorder: a :class:`~quant.strategy.book_strategy.BookStrategy` | src:1 · tests:1 · research:0 · scripts:0 | runtime caller: papertrack |
| `quant.strategy.sma_crossover` | 25 | wired | Classic SMA crossover: long when fast SMA > slow SMA. | src:1 · tests:6 · research:3 · scripts:0 | — |
| `quant.strategy.top_overlay` | 46 | tool | TopOverlay — turn a bull-top risk state into position scaling (top escape, qs-tp0). | src:0 · tests:1 · research:4 · scripts:0 | — |

**`quant.macro`** —— 宏观派生指标(term spread/VRP)+ regime overlay

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.macro` | 6 | tool | Macro domain: indicators derived from the macro data layer, plus a position | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.macro.indicators` | 305 | wired | Macro indicators — pure, strictly-causal functions on aligned pandas Series. | src:2 · tests:5 · research:15 · scripts:0 | — |
| `quant.macro.overlay` | 153 | wired | MacroRegimeOverlay — turn a macro risk-on/off state into position scaling. | src:1 · tests:3 · research:3 · scripts:0 | — |

### 验证 tier

**`quant.backtest`** —— VectorEngine(研究闸)+ NautilusEngine(执行闸)+ 成本模型

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.backtest` | 48 | tool | Backtest engines + the one obvious way to pick one. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.backtest.benchmark` | 102 | tool | Benchmark-relative performance stats (alpha / beta / IR / market change). | src:0 · tests:1 · research:2 · scripts:0 | — |
| `quant.backtest.book_engine` | 966 | wired | BookNautilusEngine — whole-book (multi-instrument) event-driven execution gate. | src:1 · tests:9 · research:6 · scripts:0 | — |
| `quant.backtest.commands` | 68 | entry | ``quant.backtest``'s CLI surface (qs-e1nu.11). Registered by ``quant.cli``. | src:0 · tests:0 · research:0 · scripts:0 | CLI entry (`quant.cli.COMMAND_MODULES`) |
| `quant.backtest.costs` | 201 | wired | Realistic, per-asset transaction-cost models — reusable across backtests. | src:1 · tests:5 · research:9 · scripts:0 | — |
| `quant.backtest.engine` | 140 | wired | The BacktestEngine seam: how a signal's weights become OOS returns. | src:6 · tests:12 · research:26 · scripts:0 | — |
| `quant.backtest.execution` | 139 | wired | execution — generalized maker/taker execution cost model. | src:1 · tests:6 · research:2 · scripts:0 | — |
| `quant.backtest.metrics` | 198 | wired | Common risk-adjusted metrics computed from an equity curve. | src:7 · tests:11 · research:70 · scripts:0 | runtime caller: papertrack |
| `quant.backtest.nautilus_engine` | 538 | wired | NautilusEngine — event-driven, execution-realistic backtest via NautilusTrader. | src:2 · tests:8 · research:2 · scripts:0 | runtime caller: papertrack |
| `quant.backtest.regime` | 181 | wired | Per-regime decomposition of a daily-return series. | src:1 · tests:3 · research:18 · scripts:0 | — |
| `quant.backtest.report` | 207 | wired | A freqtrade-style tabular summary of an ``ExperimentResult``. | src:1 · tests:1 · research:29 · scripts:0 | — |
| `quant.backtest.trades` | 150 | wired | Trade-list stats and Monte Carlo over per-trade P&L. | src:2 · tests:4 · research:0 · scripts:0 | — |
| `quant.backtest.turnover` | 37 | tool | Book turnover and its cost drag — the cost side of the capacity / decay tradeoff. | src:0 · tests:2 · research:0 · scripts:0 | — |

**`quant.experiment`** —— run_experiment + ledger + promote + DecayMonitor

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.experiment` | 197 | tool | Disciplined experiment toolkit — the project's anti-self-deception front door. | src:0 · tests:3 · research:1 · scripts:0 | — |
| `quant.experiment._battery_seal` | 34 | private | Private mint capability for battery sealed tokens (qs-kuuy.2). | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.experiment.alpha_league` | 298 | tool | Alpha League — internal vault signal sharing + low-corr combination entry (G2.5). | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.experiment.alpha_queue` | 340 | wired | Data-agnostic alpha test queue — consumes AlphaDefs, runs the standard gate. | src:1 · tests:7 · research:2 · scripts:0 | runtime caller: scheduler |
| `quant.experiment.batch_adapt` | 224 | tool | batch_adapt — screen_pool survivors → dual-gate Candidates for run_batch (qs-7mm6). | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.experiment.battery` | 430 | tool | battery — the batch strategy harness: a batch of candidates → dual gate → an | src:0 · tests:8 · research:4 · scripts:0 | — |
| `quant.experiment.book` | 201 | tool | Gate a multi-pod book — the statistical kill applied to the combined book. | src:0 · tests:5 · research:2 · scripts:0 | — |
| `quant.experiment.book_e2e` | 234 | tool | Whole-book e2e gate — the full fix for the portfolio-level e2e backlog ticket. | src:0 · tests:5 · research:13 · scripts:0 | — |
| `quant.experiment.capacity` | 145 | wired | Capacity / turnover / decay metrics for the promotion funnel (Citadel-PRD F4). | src:1 · tests:1 · research:2 · scripts:0 | — |
| `quant.experiment.commands` | 399 | entry | ``quant.experiment``'s CLI surface — ledger, gates, and the research loop (qs-e1nu.11). | src:0 · tests:2 · research:0 · scripts:0 | CLI entry (`quant.cli.COMMAND_MODULES`) |
| `quant.experiment.cpcv_learn` | 174 | wired | CPCV x learner: one call turns a supervised learner into a *distribution* of OOS paths. | src:1 · tests:2 · research:0 · scripts:0 | — |
| `quant.experiment.decay_monitor` | 366 | wired | DecayMonitor: gather the scattered alpha-decay / live-vs-paper evidence into one deep-module outlet. | src:2 · tests:3 · research:0 · scripts:0 | runtime caller: papertrack, scheduler |
| `quant.experiment.desk_projection` | 303 | wired | Desk read-only projection — JSONL alerts + ledger → desk views. | src:1 · tests:2 · research:0 · scripts:0 | — |
| `quant.experiment.family_aliases` | 111 | tool | Family alias registry — one research direction, one canonical name. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.experiment.gates` | 717 | tool | Robustness gates. Each returns a GateResult (OK/WARN/FAIL); the harness blocks on FAIL. | src:0 · tests:19 · research:24 · scripts:0 | — |
| `quant.experiment.harness` | 1174 | wired | run_experiment — the mandatory chokepoint every backtest goes through. | src:1 · tests:34 · research:138 · scripts:1 | — |
| `quant.experiment.idiosyncratic` | 233 | tool | Idiosyncratic-alpha study engine — strip beta with the F1 risk layer, gate what's left. | src:0 · tests:2 · research:4 · scripts:0 | — |
| `quant.experiment.incubation` | 79 | tool | Incubation, the third gate: the only gate that consumes real calendar time. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.experiment.jungle_autoloop` | 243 | wired | Jungle autoloop — unattended propose → run_queue → ledger → mutate. | src:1 · tests:2 · research:0 · scripts:0 | runtime caller: scheduler |
| `quant.experiment.ledger` | 1353 | wired | Append-only experiment ledger: one parquet file per run, DuckDB read-only query. | src:3 · tests:39 · research:108 · scripts:2 | — |
| `quant.experiment.ledger_sync` | 248 | tool | Replicate the canonical ledger between machines — conflict-DETECTING, never conflict-hiding. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.experiment.manifest_batch` | 135 | tool | manifest_batch — FactorRecipe list → BookCandidate → run_batch (qs-pdt5). | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.experiment.market_neutral` | 112 | tool | Market-neutral overlay helpers — is a long book's Sharpe stock-selection or net-long beta? | src:0 · tests:1 · research:2 · scripts:0 | — |
| `quant.experiment.overfitting` | 221 | tool | Probability of Backtest Overfitting (PBO): CSCV and CPCV estimators. | src:0 · tests:4 · research:7 · scripts:0 | — |
| `quant.experiment.promotion` | 282 | tool | Dual-gate promotion — the ``true AND true`` funnel made executable. | src:0 · tests:8 · research:0 · scripts:0 | — |
| `quant.experiment.reconcile` | 87 | wired | Sim-vs-live reconciliation — did the paper edge survive contact with reality. | src:1 · tests:3 · research:2 · scripts:0 | runtime caller: papertrack |
| `quant.experiment.replay_decisions` | 633 | wired | replay_decisions — decision-sequence replay + comparator (qs-x8s7). | src:4 · tests:6 · research:1 · scripts:0 | runtime caller: papertrack |
| `quant.experiment.report` | 381 | wired | Ledger → human Markdown projections (staged alpha report + docs scoreboard page). | src:1 · tests:3 · research:1 · scripts:0 | — |
| `quant.experiment.report_card` | 160 | tool | ReportCard — ledger → desk summary fields aligned with DecayReport narrative. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.experiment.research_loop` | 269 | tool | Research OS state machine — durable checkpoint / HITL / replay wrapping CLI. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.experiment.screen` | 240 | tool | screen — the research-gate factor-screening funnel (qs-kuuy.3). | src:0 · tests:4 · research:4 · scripts:0 | — |
| `quant.experiment.search` | 355 | tool | Parameter sweep with the multiple-testing haircut baked in. | src:0 · tests:3 · research:6 · scripts:0 | — |
| `quant.experiment.splits` | 114 | tool | Purged + embargoed cross-validation (López de Prado), keyed on a date index. | src:0 · tests:9 · research:18 · scripts:0 | — |
| `quant.experiment.stats` | 357 | tool | Probabilistic / Deflated Sharpe (Bailey & López de Prado). | src:0 · tests:13 · research:40 · scripts:0 | — |
| `quant.experiment.tearsheet` | 300 | tool | tearsheet — the ONE standardized strategy report, benchmark-relative by construction (qs-kuuy). | src:0 · tests:2 · research:1 · scripts:0 | — |
| `quant.experiment.tracking` | 132 | tool | TrackingSink: experiment-tracking sidecar (MLflow / W&B) -- ADR-0004, derived projection only. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.experiment.vault_gate` | 150 | tool | Vault -> gates: run a mined factor through the honest funnel. | src:0 · tests:2 · research:15 · scripts:1 | — |
| `quant.experiment.walk_forward` | 200 | tool | Rolling re-estimation walk-forward (Davey WF + purged/embargo splits). | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.experiment.xref` | 215 | tool | Cross-reference integrity checks for experiment ledger and vault artifacts. | src:0 · tests:1 · research:0 · scripts:0 | — |

**`quant.risk`** —— 因子风险模型 F1-F5

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.risk` | 55 | wired | Factor risk model, neutralization, attribution — the Citadel-PRD F1/F3 layers. | src:3 · tests:7 · research:3 · scripts:0 | — |
| `quant.risk.attribution` | 89 | tool | Realized-PnL attribution — factor vs. specific (Citadel-PRD F3). | src:0 · tests:2 · research:1 · scripts:0 | — |
| `quant.risk.calibration` | 163 | wired | Predicted-vs-realized risk-model calibration check (lightweight F5 trigger, backlog P7). | src:1 · tests:1 · research:1 · scripts:0 | — |
| `quant.risk.calibration_patrol` | 270 | wired | Predicted↔realized risk-calibration patrol (G3.5 / qs-1yp.8). | src:2 · tests:2 · research:0 · scripts:0 | runtime caller: scheduler |
| `quant.risk.crisis_cost` | 188 | tool | Crisis cost stress — cost x macro_risk_state spread multipliers (report, not a kill gate). | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.risk.exposures` | 252 | tool | Causal style / sector factor-exposure builders — the F1 design-matrix source. | src:0 · tests:2 · research:2 · scripts:0 | — |
| `quant.risk.factor_model` | 197 | tool | Cross-sectional (BARRA-style) factor risk model — the F1 keystone. | src:0 · tests:3 · research:3 · scripts:0 | — |
| `quant.risk.market` | 124 | wired | Market-configured F1 exposures — the yaml ``risk:`` block -> :func:`style_exposures` bridge. | src:2 · tests:1 · research:0 · scripts:0 | — |
| `quant.risk.neutralize` | 88 | tool | Multi-factor cross-sectional neutralization — the F1 ``construct=`` hook. | src:0 · tests:2 · research:2 · scripts:0 | — |
| `quant.risk.optimize` | 417 | tool | Risk-model-aware constrained portfolio optimizer — the F1 final slice. | src:0 · tests:2 · research:2 · scripts:0 | — |
| `quant.risk.robust` | 283 | tool | Robust portfolio construction under estimation uncertainty. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.risk.spanning` | 135 | tool | Time-series factor spanning regression — the Fama-French complement to cross-sectional F3. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.risk.transient` | 129 | tool | Transient-factor / regime-driver detector (Citadel-PRD F5, final feature). | src:0 · tests:1 · research:0 · scripts:0 | — |

**`quant.model`** —— 弱信号集成

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.model` | 35 | tool | Cross-sectional model layer: combine feature panels into one score panel. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.model.combine` | 232 | tool | Combine many feature panels into one cross-sectional score panel. | src:0 · tests:0 · research:9 · scripts:0 | — |
| `quant.model.ensemble` | 149 | wired | Weak-signal ensembling — blend many signal panels into one book (Citadel-PRD F2). | src:4 · tests:1 · research:2 · scripts:0 | — |
| `quant.model.learners` | 327 | wired | Supervised learners behind one seam: ``fit_predict(spec, xtr, ytr, xte, names)``. | src:3 · tests:2 · research:0 · scripts:0 | — |
| `quant.model.weights` | 48 | wired | Sample weights for overlapping labels — de Prado's average uniqueness (AFML ch.4). | src:1 · tests:1 · research:0 · scripts:0 | — |

**`quant.papertrack`** —— 前推纸面轨迹(BookSpec / run_track)

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.papertrack` | 45 | tool | PaperTrack — replay a promoted book through the real execution loop, forever. | src:0 · tests:16 · research:6 · scripts:1 | — |
| `quant.papertrack.books` | 191 | tool | The books on the paper track, as :class:`BookSpec` factories. | src:0 · tests:11 · research:4 · scripts:2 | — |
| `quant.papertrack.cn_pead` | 114 | tool | cn_pead — the deployable market-neutral guidance-PEAD book, as a paper-track BookSpec. | src:0 · tests:2 · research:2 · scripts:0 | — |
| `quant.papertrack.commands` | 169 | entry | ``quant.papertrack``'s CLI surface — decision replay + shadow diff (qs-e1nu.11). | src:0 · tests:0 · research:0 · scripts:0 | CLI entry (`quant.cli.COMMAND_MODULES`) |
| `quant.papertrack.golden_decisions` | 98 | tool | golden_decisions — the qs-x8s7 committed decision-sequence fixtures for ``BOOK_REGISTRY``. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.papertrack.incubation_feed` | 223 | tool | Confirmed → papertrack → incubation return feed (qs-av1). | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.papertrack.sellvol_forward` | 203 | tool | sellvol_forward — the crypto sell-vol pod's paper-forward loop (qs-y1na, cob5-adjacent). | src:0 · tests:1 · research:0 · scripts:1 | — |
| `quant.papertrack.shadow` | 99 | tool | shadow -- assembling a :class:`~quant.strategy.shadow_recorder.ShadowRecorder` for one | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.papertrack.spec` | 200 | wired | BookSpec + Schedule — the declarative half of the paper-track framework. | src:1 · tests:2 · research:1 · scripts:0 | runtime caller: scheduler |
| `quant.papertrack.track` | 474 | tool | run_track — deterministic paper-track replay of a :class:`BookSpec`. | src:0 · tests:3 · research:2 · scripts:0 | — |

### 组合/执行 tier

**`quant.portfolio`** —— 协方差/构造/pod allocate;纯变换 core.trades_from_weights

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.portfolio` | 159 | wired | Portfolio construction + market-risk models + the Citadel-style pod book. | src:1 · tests:1 · research:1 · scripts:0 | — |
| `quant.portfolio.allocation` | 400 | wired | Central two-tier risk + dynamic capital allocation — the "pod book". | src:3 · tests:11 · research:3 · scripts:0 | — |
| `quant.portfolio.attribution` | 191 | wired | Marginal contribution of a candidate pod/family to an existing book (qs-r0c). | src:1 · tests:1 · research:0 · scripts:0 | — |
| `quant.portfolio.black_litterman` | 104 | tool | Black-Litterman — blend a market-equilibrium prior with active views. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.portfolio.construction` | 529 | wired | Portfolio construction: map a signal / risk model into position weights. | src:1 · tests:16 · research:12 · scripts:0 | — |
| `quant.portfolio.core` | 72 | wired | Portfolio-owned pure transforms shared with the backtest stack. | src:1 · tests:1 · research:0 · scripts:0 | — |
| `quant.portfolio.covariance` | 144 | wired | Covariance / market-risk estimators for portfolio construction. | src:1 · tests:6 · research:0 · scripts:0 | — |
| `quant.portfolio.dynamic_trading` | 196 | tool | Garleanu-Pedersen dynamic trading with transaction costs (Journal of Finance, 2013). | src:0 · tests:3 · research:0 · scripts:0 | — |
| `quant.portfolio.factor_risk` | 338 | wired | Factor / beta neutralization — keep the idiosyncratic, hedge out the broad factor. | src:1 · tests:10 · research:5 · scripts:0 | — |
| `quant.portfolio.kelly` | 63 | tool | Growth-optimal (Kelly) sizing — the capital-allocation concern's leverage leg. | src:0 · tests:3 · research:0 · scripts:0 | — |
| `quant.portfolio.risk_metrics` | 58 | wired | Value-at-Risk and Expected Shortfall — the pod- and book-level loss metric. | src:2 · tests:1 · research:0 · scripts:0 | — |
| `quant.portfolio.risk_overlay` | 36 | tool | Drawdown guard — a circuit breaker that de-risks when a strategy is underwater. | src:0 · tests:1 · research:3 · scripts:0 | — |
| `quant.portfolio.sizing` | 252 | wired | Position-sizing / exposure constraints on a (dates x tickers) weight panel. | src:3 · tests:4 · research:4 · scripts:0 | runtime caller: execution.engine |
| `quant.portfolio.sleeves` | 115 | wired | Combine several uncorrelated strategy "sleeves" (return streams) into a portfolio. | src:2 · tests:1 · research:9 · scripts:0 | — |
| `quant.portfolio.timing_luck` | 127 | tool | Rebalance timing luck (Corey Hoffstein) — diagnostic + tranche construction. | src:0 · tests:1 · research:2 · scripts:0 | — |

**`quant.execution`** —— LiveEngine.tick

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.execution` | 53 | tool | — | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.execution._boot_seal` | 120 | private | Private mint capability for :class:`~quant.execution.boot_reconcile.BootClearance` (qs-e1nu.1). | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.execution.boot_reconcile` | 535 | wired | boot_reconcile — the institutional-grade startup check between local state and a venue. | src:2 · tests:16 · research:3 · scripts:0 | runtime caller: papertrack, scheduler |
| `quant.execution.broker_exec_client` | 364 | tool | broker_exec_client -- wrap any :class:`~quant.broker.base.BaseBroker` as a Nautilus | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.execution.broker_factory` | 241 | wired | broker_factory — resolve ``venue_mode`` into concrete ``BaseBroker`` instances. | src:2 · tests:8 · research:0 · scripts:0 | runtime caller: papertrack, scheduler |
| `quant.execution.commands` | 130 | entry | ``quant.execution``'s CLI surface — the kill switch (qs-e1nu.11). | src:0 · tests:0 · research:0 · scripts:0 | CLI entry (`quant.cli.COMMAND_MODULES`) |
| `quant.execution.cost_drift` | 217 | wired | TCA→cost_profile drift patrol — normalizes the calibration loop `#412` left manual. | src:1 · tests:1 · research:0 · scripts:0 | runtime caller: scheduler |
| `quant.execution.drift_attribution` | 257 | wired | drift_attribution -- why did the live book earn less than the paper it was promoted on | src:1 · tests:1 · research:0 · scripts:0 | runtime caller: papertrack |
| `quant.execution.engine` | 457 | wired | LiveEngine — a single reconcile *tick*, the cross-sectional analog of | src:2 · tests:19 · research:4 · scripts:0 | runtime caller: papertrack, scheduler |
| `quant.execution.fill_log` | 178 | wired | Durable append-only log of realized fills — the data source a cost patrol can actually eat. | src:1 · tests:3 · research:0 · scripts:0 | runtime caller: scheduler |
| `quant.execution.heartbeat` | 151 | tool | LiveHeartbeat — outer while/cron loop around ``LiveEngine.tick``. | src:0 · tests:4 · research:0 · scripts:0 | — |
| `quant.execution.ib_node` | 437 | tool | ib_node -- Interactive Brokers inside a Nautilus live TradingNode (qs-lve.19). | src:0 · tests:2 · research:2 · scripts:1 | — |
| `quant.execution.live_arming` | 183 | tool | live_arming — the fail-closed guardrail between a configured venue and real money. | src:0 · tests:3 · research:0 · scripts:0 | — |
| `quant.execution.optimal_execution` | 78 | tool | Optimal execution — the Almgren-Chriss liquidation schedule. | src:0 · tests:3 · research:0 · scripts:0 | — |
| `quant.execution.policy` | 156 | tool | ExecutionPolicy — Strategy↔Broker seam for when & what order type. | src:0 · tests:5 · research:0 · scripts:0 | — |
| `quant.execution.protections` | 216 | wired | Protections — auto-lock state machine, freqtrade's ``plugins/protections`` analog. | src:2 · tests:8 · research:8 · scripts:0 | runtime caller: papertrack, scheduler |
| `quant.execution.risk` | 392 | wired | Pre-trade risk checks — the per-ORDER real-time gate. Keep it boring and obvious. | src:2 · tests:24 · research:3 · scripts:0 | runtime caller: papertrack, scheduler |
| `quant.execution.router` | 255 | wired | Route orders to the appropriate broker based on symbol.market_full. | src:2 · tests:20 · research:3 · scripts:0 | runtime caller: papertrack, scheduler |
| `quant.execution.tca` | 213 | wired | Realized TCA — decision / arrival / fill three prices -> cost_profiles backfill. | src:1 · tests:6 · research:0 · scripts:0 | runtime caller: papertrack |
| `quant.execution.trade_db` | 582 | wired | TradeDB — sqlite journal for orders/fills (freqtrade ``persistence`` analog). | src:1 · tests:13 · research:1 · scripts:0 | runtime caller: scheduler |
| `quant.execution.trading_node` | 129 | wired | trading_node — assemble our Strategy inside a real Nautilus live TradingNode (qs-lve.17). | src:1 · tests:1 · research:0 · scripts:0 | runtime caller: papertrack |
| `quant.execution.wallets` | 87 | wired | Wallets — capital accounting + position sizing, freqtrade's ``wallets.py`` analog. | src:2 · tests:2 · research:1 · scripts:0 | runtime caller: papertrack |

**`quant.broker`** —— BaseBroker + Router + RiskManager

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.broker` | 10 | test-only | — | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.broker._position_math` | 62 | private | Shared average-price / flip math for the paper brokers (qs-6yyk.16). | src:0 · tests:3 · research:0 · scripts:0 | — |
| `quant.broker.alpaca` | 188 | wired | Alpaca broker adapter. Handles US equities + crypto via a single account. | src:1 · tests:5 · research:0 · scripts:0 | — |
| `quant.broker.base` | 123 | wired | BaseBroker — the extension point for supporting new markets/venues. | src:5 · tests:8 · research:0 · scripts:0 | runtime caller: scheduler |
| `quant.broker.ccxt_broker` | 202 | wired | CCXT-based crypto broker adapter. Supports 150+ exchanges via a single API. | src:1 · tests:6 · research:0 · scripts:0 | — |
| `quant.broker.order_state` | 115 | tool | Explicit order lifecycle + in-flight confirmation barrier. | src:0 · tests:4 · research:0 · scripts:0 | — |
| `quant.broker.paper` | 327 | wired | Minimal in-memory paper broker. | src:3 · tests:24 · research:3 · scripts:0 | runtime caller: papertrack, scheduler |
| `quant.broker.paper_options` | 641 | wired | In-memory paper broker for crypto **options** — the `crypto.option` order path. | src:3 · tests:6 · research:1 · scripts:0 | runtime caller: papertrack, scheduler |

### 呈现 tier(薄壳)

**`quant.reports`** —— UI 无关报表

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.reports` | 279 | wired | UI-agnostic reporting module — pure functions, testable without a browser. | src:4 · tests:3 · research:1 · scripts:0 | — |
| `quant.reports.commands` | 170 | entry | ``quant.reports``'s CLI surface — the F1-F5 risk-layer report (qs-e1nu.11). | src:0 · tests:0 · research:0 · scripts:0 | CLI entry (`quant.cli.COMMAND_MODULES`) |

**`quant.web`** —— FastAPI + React 研究台

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.web` | 0 | tool | — | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.web.app` | 82 | tool | FastAPI app: CORS for local dev, report routers, and SPA serving in prod. | src:0 · tests:18 · research:0 · scripts:0 | — |
| `quant.web.arrow` | 34 | tool | Serialize DataFrames to Arrow IPC for the data-lab endpoints. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.web.datasets` | 260 | tool | Dataset registry for the data lab — availability probes, symbol listing, bounds. | src:0 · tests:3 · research:0 · scripts:0 | — |
| `quant.web.deps` | 21 | tool | Data access for the web tier — cached, offline, the local baseline cache. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.web.routers` | 0 | tool | — | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.web.routers.data` | 63 | entry | Data-lab endpoints — bounded slices of the repo's datasets for the workbench. | src:0 · tests:0 · research:0 · scripts:0 | FastAPI router included in `web/app.py`(`/api/data`) |
| `quant.web.routers.desk` | 79 | entry | Research-desk routes — thin HTTP over :class:`~quant.experiment.desk_projection.FileDeskProjection`. | src:0 · tests:1 · research:0 · scripts:0 | FastAPI router included in `web/app.py`(`/api/reports`) |
| `quant.web.routers.ensemble` | 41 | entry | Ensemble+optimizer endpoint — F2 signal blend + the constrained neutral target book. | src:0 · tests:0 · research:0 · scripts:0 | FastAPI router included in `web/app.py`(`/api/reports`) |
| `quant.web.routers.factor_catalog` | 70 | entry | Factor-catalog endpoint — the unified factor library (quant.alpha.catalog), offline. | src:0 · tests:1 · research:0 · scripts:0 | FastAPI router included in `web/app.py`(`/api/reports`) |
| `quant.web.routers.insights` | 77 | entry | Scout insights endpoint -- tiered insights + the methodology encoded in the module, offline | src:0 · tests:1 · research:0 · scripts:0 | FastAPI router included in `web/app.py`(`/api/reports`) |
| `quant.web.routers.macro` | 46 | entry | Macro report endpoint — catalog choices + the selected-series panel + term spread. | src:0 · tests:0 · research:0 · scripts:0 | FastAPI router included in `web/app.py`(`/api/reports`) |
| `quant.web.routers.macroflow` | 119 | entry | macroflow endpoints — the global liquidity monitor panel + the published model snapshot. | src:0 · tests:1 · research:0 · scripts:0 | FastAPI router included in `web/app.py`(`/api/reports`) |
| `quant.web.routers.market` | 84 | entry | Market backtest and data-health endpoints — SMA-crossover backtest + store-wide health audit. | src:0 · tests:0 · research:0 · scripts:0 | FastAPI router included in `web/app.py`(`/api/reports`) |
| `quant.web.routers.pages` | 87 | entry | Research findings + changelog endpoints. | src:0 · tests:1 · research:0 · scripts:0 | FastAPI router included in `web/app.py`(`/api/reports`) |
| `quant.web.routers.reports` | 89 | entry | Report endpoints — call the reporting module, serialize, return the typed schema. | src:0 · tests:0 · research:0 · scripts:0 | FastAPI router included in `web/app.py`(`/api/reports`) |
| `quant.web.routers.research_os` | 173 | entry | Research-OS funnel projection -- triage depth / latest jungle·queue runs / promote counts. | src:0 · tests:1 · research:0 · scripts:0 | FastAPI router included in `web/app.py`(`/api/reports`) |
| `quant.web.routers.scoreboard` | 102 | entry | Scoreboard endpoint — stack-segmented ledger (alpha/overlay/book) + staged report + vault. | src:0 · tests:2 · research:0 · scripts:0 | FastAPI router included in `web/app.py`(`/api/reports`) |
| `quant.web.routers.warehouse` | 31 | entry | Data warehouse status endpoint -- contract x reachability x inventory x freshness, one | src:0 · tests:0 · research:0 · scripts:0 | FastAPI router included in `web/app.py`(`/api/reports`) |
| `quant.web.schemas` | 358 | tool | Typed wire contract for the web reports — source of the OpenAPI schema. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.web.serialize` | 65 | tool | Turn ``quant.reports`` DataFrame outputs into chart-ready JSON. | src:0 · tests:1 · research:0 · scripts:0 | — |

**`quant.scout`** —— 洞见采集 → triage → bd

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.scout` | 75 | tool | quant.scout — real-time strategy idea sourcing. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.scout.agent` | 141 | tool | Scheduled scout triage agent: triage-queue → rubric → apply_verdict. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.scout.backlog` | 101 | tool | Scout → beads ticket write-to-ledger channel. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.scout.commands` | 595 | entry | ``quant.scout``'s CLI surface — harvest / triage / insights / video (qs-e1nu.11). | src:0 · tests:0 · research:0 · scripts:0 | CLI entry (`quant.cli.COMMAND_MODULES`) |
| `quant.scout.douyin` | 178 | tool | Douyin content scout: Evil0ctal-style API harvesting + local ASR transcription. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.scout.insights` | 391 | wired | Scout insight layer — encodes the methodology of "where to find an edge" as buckets, generated daily, archived and inspectable. | src:1 · tests:4 · research:0 · scripts:0 | — |
| `quant.scout.models` | 129 | tool | Typed records returned by the scout sources. | src:0 · tests:8 · research:0 · scripts:0 | — |
| `quant.scout.rubric` | 207 | tool | Deterministic scout triage rubric — testable judgment core (ADR-0005 / G2.3). | src:0 · tests:3 · research:0 · scripts:0 | — |
| `quant.scout.social` | 247 | tool | Social-post scout: login-free scraping of Xiaohongshu notes + X (Twitter) tweets. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.scout.sources` | 301 | tool | Real-time idea-sourcing fetchers for the strategy scout. | src:0 · tests:5 · research:0 · scripts:0 | — |
| `quant.scout.triage` | 445 | wired | Scout idea funnel: raw idea event log → AI-agent review → prioritised ticket / reject archive. | src:1 · tests:5 · research:0 · scripts:0 | — |
| `quant.scout.video` | 289 | tool | YouTube video-content scout: channel listings, search, and transcripts. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.scout.video_pipeline` | 199 | tool | Cron-friendly automatic entry for the video scout (harvest ①→tier ②→archive, all in one call). | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.scout.video_store` | 205 | tool | Video metadata catalog + transcript archive + resumable harvesting. | src:0 · tests:2 · research:0 · scripts:0 | — |

**`quant.review`** —— Cloud Review 闭环

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.review` | 36 | tool | Cloud Review Loop -- entry point that feeds PR reviews back to any coding agent. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.review.__main__` | 220 | tool | CLI:``python -m quant.review <cmd>``. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.review.check_guard` | 213 | tool | Expected-check-appeared guard (qs-cdk7 item 4). | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.review.coord` | 82 | tool | File review findings as beads tickets for cross-platform agent pickup. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.review.gh` | 65 | tool | GitHub fetch seam — production uses ``gh api``; tests inject a Fetcher. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.review.inbox` | 52 | tool | Cross-agent review inbox — JSONL under a root directory (default ``.review_inbox/``). | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.review.ingest` | 188 | tool | Parse a GitHub PR activity payload into ReviewEvent rows. | src:0 · tests:3 · research:0 · scripts:0 | — |
| `quant.review.merge` | 35 | tool | Merge gate — repo CI only; Cursor Bugbot is never merge-blocking. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.review.models` | 98 | tool | Structured review types shared across ingest → plan → inbox → coord. | src:0 · tests:3 · research:0 · scripts:0 | — |
| `quant.review.normalize` | 95 | tool | ReviewEvent → ReviewFinding with severity / category / stable id. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.review.plan` | 64 | tool | Findings → prioritized ActionPlan for the implementer agent. | src:0 · tests:3 · research:0 · scripts:0 | — |
| `quant.review.rubric` | 244 | tool | Local structural rubric for new ``src/quant/<pkg>/`` packages. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.review.sync` | 30 | tool | End-to-end: fetch PR activity → normalize → inbox → plan. | src:0 · tests:2 · research:0 · scripts:0 | — |

**`quant.scheduler`** —— daily health/reconcile/decay patrol

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.scheduler` | 0 | tool | — | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.scheduler.commands` | 121 | entry | ``quant.scheduler``'s CLI surface — the jungle autoloop cron entry (qs-e1nu.11). | src:0 · tests:0 · research:0 · scripts:0 | CLI entry (`quant.cli.COMMAND_MODULES`) |
| `quant.scheduler.flows` | 0 | tool | — | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.scheduler.flows.daily` | 1323 | tool | Daily pipeline: BookSpec weights → LiveEngine.tick + health/reconcile/decay patrol. | src:0 · tests:10 · research:1 · scripts:0 | — |

### 旁路 / 专项轴

**`quant.cli`** —— quant 统一 CLI 入口(RegistryGroup 按需 import 各包 commands)

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.cli` | 93 | entry | quant — unified CLI entry point. | src:0 · tests:19 · research:0 · scripts:0 | CLI entry (`pyproject.toml [project.scripts]` / `quant.cli:main`) |

**`quant.config_markets`** —— market_config() —— config/markets/*.yaml 市场规则读取

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.config_markets` | 295 | kernel | Canonical ladder name for a config token, or raise. The one parser. | src:2 · tests:2 · research:0 · scripts:0 | — |

**`quant.docsgov`** —— 文档治理机器闸:refs/inventory/freshness/impact/changelog/preamble + 模块图/模块地图生成器

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.docsgov` | 30 | tool | docsgov — the machine gates for documentation governance, a 4-layer CI enforcement mechanism. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.docsgov.__main__` | 212 | entry | CLI:``python -m quant.docsgov <check>``. | src:0 · tests:0 · research:0 · scripts:0 | hook entry (`python -m quant.docsgov` in `.github/workflows/docs.yml`) |
| `quant.docsgov.changelog` | 196 | tool | changelog — hard gate from code change -> changelog fragment (qs-t2s2: a towncrier-style fragment directory). | src:0 · tests:1 · research:0 · scripts:1 | — |
| `quant.docsgov.freshness` | 195 | tool | freshness — the review-deadline gate for shipped-state pages (registry + inventory defaults). | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.docsgov.ideas` | 88 | tool | ideas — the hard gate "one explainer page per ledger family". | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.docsgov.impact` | 76 | tool | impact — the code-change -> doc-change impact gate. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.docsgov.inventory` | 105 | tool | inventory — the docs inventory and ownership-metadata gate. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.docsgov.module_graph` | 190 | tool | AST import graph → mermaid for ``docs/architecture/module-graph.md`` (qs-80r). | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.docsgov.module_map` | 623 | tool | AST module map — "what is each module for, who still calls it" (qs-6yyk.27). | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.docsgov.narrative` | 97 | tool | narrative — changelog / research-log narrative advisories (advisory, never a hard gate). | src:0 · tests:0 · research:0 · scripts:1 | — |
| `quant.docsgov.preamble` | 209 | tool | preamble — hard gate for changelog preamble integrity + docs conflict markers + skip-ci leakage (qs-4dk). | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.docsgov.refs` | 199 | tool | refs — the hard gate for existence of backticked references (the deterministic drift-detection core of docsgov). | src:0 · tests:1 · research:0 · scripts:0 | — |

**`quant.factortiming`** —— 高维因子择时(复现 Lehnherr, Mehta & Nagel 2025)

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.factortiming` | 66 | tool | High-dimensional factor timing — reproduction of Lehnherr, Mehta & Nagel (2025). | src:0 · tests:0 · research:1 · scripts:0 | — |
| `quant.factortiming.allweather` | 301 | tool | All-weather factor-timing tool: one standardized store → one pooled timed book. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.factortiming.commands` | 129 | entry | ``quant.factortiming``'s CLI surface — the all-weather timed book (qs-e1nu.11). | src:0 · tests:0 · research:0 · scripts:0 | CLI entry (`quant.cli.COMMAND_MODULES`) |
| `quant.factortiming.managed` | 108 | tool | Managed (factor-timing) portfolio construction — the paper's key reframing. | src:0 · tests:2 · research:3 · scripts:0 | — |
| `quant.factortiming.predictors` | 67 | tool | Causal predictor panels for factor timing. | src:0 · tests:1 · research:2 · scripts:0 | — |
| `quant.factortiming.shrinkage` | 116 | tool | The three-layer shrinkage of Lehnherr, Mehta & Nagel (2025). | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.factortiming.timing` | 207 | tool | Expanding-window out-of-sample harness for high-dimensional factor timing. | src:0 · tests:2 · research:3 · scripts:0 | — |

**`quant.macroflow`** —— (无 curated 简介 — 补 PACKAGE_BLURBS)

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.macroflow` | 28 | tool | macroflow — global liquidity / fund-flow feature panel + lightweight ML predictability check. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.macroflow.commands` | 139 | entry | ``quant macroflow`` — refresh the liquidity axis, train the rolling-OOS check, render the report. | src:0 · tests:0 · research:0 · scripts:0 | CLI entry (`quant.cli.COMMAND_MODULES`) |
| `quant.macroflow.features` | 217 | wired | Liquidity / flow feature panel — pure pandas, causal, PIT-aligned by catalog lags. | src:1 · tests:1 · research:0 · scripts:0 | — |
| `quant.macroflow.model` | 11 | tool | Back-compat shim — the learner seam now lives in :mod:`quant.model.learners`. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.macroflow.report` | 107 | tool | Markdown report from a macroflow run's ``metrics.json`` — the narrative twin of the artifacts. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.macroflow.signals` | 30 | tool | OOS predictions -> gate-ready position weights. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.macroflow.state` | 249 | wired | Descriptive flow state — where money **is**, not where it will go. | src:1 · tests:1 · research:0 · scripts:0 | — |
| `quant.macroflow.targets` | 49 | wired | Forward "where does money flow" targets — tradeable proxies, horizon h trading days. | src:1 · tests:1 · research:0 · scripts:0 | — |
| `quant.macroflow.train` | 329 | tool | Rolling-origin OOS evaluation + artifact writer. | src:0 · tests:1 · research:0 · scripts:0 | — |

**`quant.notify`** —— 通知 fan-out(freqtrade rpc/webhook 对标)

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.notify` | 215 | wired | Notifications — fan-out alerting, freqtrade's ``rpc`` / webhook subsystem analog. | src:6 · tests:6 · research:1 · scripts:0 | runtime caller: scheduler |

**`quant.probes`** —— 缺陷主张必须携带可执行探针(ADR-0012)机制层

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.probes` | 650 | kernel | A defect claim must carry an executable falsification probe -- a repo-level mechanism (ADR-0012). | src:0 · tests:3 · research:0 · scripts:0 | — |

**`quant`** —— 顶层包初始化 —— re-export 面,无实质职责

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant` | 3 | tool | quant — multi-market quant platform (US equities + crypto, extensible). | src:0 · tests:0 · research:0 · scripts:0 | — |
<!-- AUTOGEN:MODULE_MAP:END -->
