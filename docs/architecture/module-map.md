# 4b · 模块地图

!!! note "AST 生成(表体 = 事实来源) + docsgov 新鲜度闸(qs-6yyk.27)"
    下表由 `quant.docsgov.module_map` 扫描 `src/quant/**/*.py` 生成,回答 [4 · 模块依赖图](module-graph.md)
    没回答的问题:**每个模块具体是干什么的、现在还有谁在调用它**。委托生成,但**不是**构建时动态注入
    ——`uv run python -m quant.docsgov module-map --write` 后把结果**提交**进本页;
    `python -m quant.docsgov module-map`(或 `all`)检查提交内容是否与 AST 现状一致,漂了就在
    pre-push / CI 红。

## 为什么要有这一页

2026-08 的收缩战役(epic `qs-6yyk`)删过被判定"0 静态 importer"的模块,结果删错了——agent 常常
是**临场 `import` 一个工具模块跑一次拿结果,过程里从不留下 import 记录**(脚本跑完就丢,或者只在
一次性 research 脚本里引用)。「0 importer」量的是"现在有没有代码在长期依赖它",量不出"这是不是
一个有用的能力"。

**读角色标签的规则:**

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

## 相关页面

- [3 · 扩展缝(ABC)](seams.md) —— 四个 ABC 缝(`DataSource`/`Factor`/`Strategy`/`BaseBroker`)住在
  `data/base.py`·`alpha/base.py`·`strategy/base.py`·`broker/base.py`。有意思的一点:并非全部
  role 都是 `wired`——`strategy.base`/`broker.base` 有跨包 importer 直接 import 类名,但
  `data.base`/`alpha.base` 的调用方多半只经 `default_source_for` 等工厂函数或 `quant.data`
  re-export 间接拿到实例,从不直接 `from quant.data.base import DataSource`,AST 静态图看不到
  ——这正是本页存在的理由:**静态 importer 数量会漏掉真实在用的基础设施**,role 只是提示,不是判决。
- [2 · 数据面与流](data-flow.md) —— raw→bars→panel 数据面叙事。
- [4 · 模块依赖图](module-graph.md) —— 包级 import 边(本页是包内**逐模块**明细的补充)。

## 怎么重新生成

```bash
uv run python -m quant.docsgov module-map --write   # 重新生成并写回本页
uv run python -m quant.docsgov module-map           # 只检查:提交的表是否与 AST 现状一致
uv run python -m quant.docsgov all                  # docsgov 硬闸集合之一,pre-push / CI 跑这个
```

<!-- AUTOGEN:MODULE_MAP:BEGIN -->
**汇总**:entry 25 · kernel 14 · wired 112 · tool 324 · test-only 2 · private 3(共 480 个模块)。

### 基础 tier

**`quant.config`** —— pydantic-settings + config/*.yaml 读取

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.config` | 398 | kernel | Repo root for committed-data paths (``market_data/``, ``config/``, ledgers). | src:40 · tests:27 · research:13 · scripts:8 | runtime caller: papertrack, scheduler |

**`quant.core`** —— Symbol / 交易日历 / MarketStructure / audit(GateResult+Severity)

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.core` | 13 | kernel | — | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.core.audit` | 28 | kernel | Shared audit vocabulary for data quality and experiment gates. | src:6 · tests:9 · research:0 · scripts:0 | — |
| `quant.core.bd_cli` | 63 | kernel | Shared beads (``bd``) CLI helpers — actor attribution + binary resolve. | src:1 · tests:1 · research:0 · scripts:0 | — |
| `quant.core.cadence` | 300 | kernel | Cadence — the rebalance-frequency ladder as a first-class config axis (qs-lve.12). | src:4 · tests:5 · research:0 · scripts:0 | runtime caller: papertrack |
| `quant.core.clock` | 292 | kernel | Market calendar abstraction. Uses exchange_calendars for traditional markets, | src:17 · tests:3 · research:15 · scripts:0 | runtime caller: papertrack |
| `quant.core.cost_model` | 319 | kernel | cost_model — the single source of truth for *how much a trade actually costs*, per market. | src:10 · tests:11 · research:17 · scripts:1 | runtime caller: execution.engine, papertrack, scheduler |
| `quant.core.financing` | 130 | kernel | Financing on net exposure — the cost a non-self-financing book actually pays (qs-be5w). | src:2 · tests:1 · research:0 · scripts:0 | — |
| `quant.core.instruments` | 44 | kernel | instrument_spec — ``config/markets/*.yaml`` is the single source of truth for per-market | src:5 · tests:4 · research:0 · scripts:0 | runtime caller: execution.engine |
| `quant.core.market_structure` | 262 | kernel | Market-structure layer — turn a *desired* weight panel into an *achievable* one. | src:10 · tests:8 · research:27 · scripts:0 | — |
| `quant.core.research` | 39 | kernel | Neutral research contracts shared by strategy / backtest / experiment. | src:3 · tests:2 · research:0 · scripts:0 | — |
| `quant.core.symbols` | 43 | kernel | Symbol — market-prefixed instrument identifier. | src:65 · tests:92 · research:90 · scripts:2 | runtime caller: execution.engine, papertrack, scheduler |
| `quant.core.types` | 115 | kernel | Core value types. All time-bearing types are timezone-aware UTC. | src:21 · tests:43 · research:3 · scripts:0 | runtime caller: execution.engine, scheduler |

### 数据 tier(raw/bars/panel 的唯一看门人)

**`quant.data`** —— DataSource ABC + 各 vendor 源 + BarStore 存储 + 质量体检 + PIT universe

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.data` | 68 | tool | Front door for the data plane (qs-e1nu.20). | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.archive_health` | 683 | tool | EODHD archive health monitor + cheap pipeline repair — the cron half of the lake. | src:0 · tests:1 · research:0 · scripts:1 | — |
| `quant.data.artifacts` | 273 | tool | Cleaned, content-hashed data artifacts. Cleaning happens once here, not per agent. | src:0 · tests:4 · research:5 · scripts:1 | — |
| `quant.data.base` | 146 | tool | DataSource abstract base class. | src:0 · tests:8 · research:0 · scripts:0 | — |
| `quant.data.baseline` | 77 | wired | Baseline panel loader — the shared "no network once provisioned" entry point. | src:2 · tests:2 · research:8 · scripts:0 | — |
| `quant.data.cn_ashare` | 761 | wired | quant.data.cn_ashare — the one place A-share cross-sectional research data is assembled. | src:2 · tests:4 · research:47 · scripts:1 | — |
| `quant.data.cn_splice` | 167 | tool | cn_splice — chain the frozen jqdata skeleton with the AkShare free increment, seam-clean. | src:0 · tests:4 · research:0 · scripts:0 | — |
| `quant.data.commands` | 449 | entry | ``quant.data``'s CLI surface — ingest / inspect / audit the data plane (qs-e1nu.11). | src:3 · tests:2 · research:0 · scripts:0 | CLI entry (`quant.cli.COMMAND_MODULES`); runtime caller: papertrack |
| `quant.data.contract` | 464 | wired | Declarative data contracts — the catalog layer over :mod:`quant.data.quality`. | src:1 · tests:11 · research:1 · scripts:1 | — |
| `quant.data.cot` | 194 | tool | CFTC Commitments of Traders (COT) — Socrata fetch, normalization, PIT features. | src:0 · tests:1 · research:1 · scripts:1 | — |
| `quant.data.crossasset` | 349 | tool | fornax 跨资产 panel loaders(raw->panel) —— 把 ~/dataset 里raw-only 的资产类接成 | src:0 · tests:2 · research:5 · scripts:0 | — |
| `quant.data.crypto_universe` | 188 | tool | ccxt crypto universe — liquidity-ranked top-N spot pairs + a cross-sectional Panel. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.factors` | 49 | tool | Factor-return data family: source-agnostic acquisition of factor return series. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.factors.base` | 48 | tool | FactorReturnSource abstract base + the long-format record contract. | src:0 · tests:3 · research:1 · scripts:0 | — |
| `quant.data.factors.catalog` | 116 | tool | Canonical factor-return catalog: one id, mapped to each vendor's series. | src:0 · tests:1 · research:3 · scripts:0 | — |
| `quant.data.factors.ingest` | 89 | tool | Cache-first factor-return load — the factor twin of :func:`quant.data.macro.ingest.load_macro`. | src:0 · tests:1 · research:3 · scripts:0 | — |
| `quant.data.factors.sources` | 1 | tool | Factor-return vendor adapters: Ken French Data Library (free, keyless). | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.factors.sources.jkp_src` | 153 | tool | JKPFactorSource — the Jensen-Kelly-Pedersen (2023) 131-factor library. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.factors.sources.ken_french_src` | 137 | tool | KenFrenchSource — monthly factor returns from the Ken French Data Library. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.factors.store` | 110 | wired | Git-friendly factor-return store: one append-only CSV per factor. | src:2 · tests:2 · research:3 · scripts:0 | — |
| `quant.data.feed` | 82 | tool | Real-time L1 market-data feed handler (qs-lve.10) — **non-SoT**, never default ingest. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.feed.base` | 162 | tool | ``LiveFeed`` — vendor-agnostic real-time L1 seam (qs-lve.10). | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.feed.events` | 299 | tool | Normalized live L1 event family (qs-lve.10). | src:0 · tests:5 · research:0 · scripts:0 | — |
| `quant.data.feed.marks` | 239 | tool | ``FeedMarks`` — latest live marks, shaped for ``LiveHeartbeat.run(marks_fn=...)``. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.data.feed.reconnect` | 67 | tool | Reconnect policy for a live feed (qs-lve.10) — bounded exponential backoff + jitter. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.feed.replay` | 180 | tool | ``ReplayFeed`` — the deterministic :class:`LiveFeed` (qs-lve.10). | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.data.feed.sequencer` | 272 | tool | Timestamp discipline + gap detection for a live L1 feed (qs-lve.10). | src:0 · tests:3 · research:0 · scripts:0 | — |
| `quant.data.fundamentals` | 0 | tool | — | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.fundamentals.base` | 44 | wired | Fundamentals typed family: point-in-time financial data keyed by filing date. | src:1 · tests:6 · research:0 · scripts:0 | — |
| `quant.data.fundamentals.bulk` | 318 | tool | SEC EDGAR bulk fundamentals — the Financial Statement Data Sets ingest path. | src:0 · tests:3 · research:5 · scripts:1 | — |
| `quant.data.fundamentals.edgar` | 119 | wired | SEC EDGAR fundamentals via the free companyfacts JSON API (point-in-time). | src:1 · tests:1 · research:5 · scripts:0 | — |
| `quant.data.fundamentals.ingest` | 36 | tool | Incremental fundamentals ingest — cache-first. | src:0 · tests:1 · research:5 · scripts:0 | — |
| `quant.data.fundamentals.pit` | 53 | wired | Point-in-time alignment of long-format fundamentals onto a trading-date axis. | src:3 · tests:3 · research:6 · scripts:0 | — |
| `quant.data.fundamentals.quality` | 65 | tool | Quality gates for fundamentals. PIT integrity is the headline check: given the | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.data.fundamentals.store` | 66 | tool | Append-only long-format fundamentals store (one parquet file), deduped on the | src:0 · tests:2 · research:6 · scripts:0 | — |
| `quant.data.funding` | 46 | tool | Crypto perp funding-rate data line (backlog qs-m2w). | src:0 · tests:0 · research:5 · scripts:0 | — |
| `quant.data.funding.binance_vision` | 296 | tool | Binance Vision (public static S3) funding-rate / klines / metrics archive. | src:0 · tests:1 · research:1 · scripts:1 | — |
| `quant.data.funding.deribit` | 77 | tool | Deribit funding history — the reconciliation source for the Binance archive. | src:0 · tests:1 · research:2 · scripts:0 | — |
| `quant.data.funding.panel` | 45 | tool | Daily funding panels off the normalized long frame — interval-regime aware. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.fx` | 322 | tool | Tradeable FX universe — the primitive that keeps synthetic crosses out of research. | src:0 · tests:1 · research:6 · scripts:0 | — |
| `quant.data.health` | 455 | wired | Store-wide data health: the other half of :mod:`quant.data.quality`. | src:2 · tests:3 · research:0 · scripts:0 | runtime caller: scheduler |
| `quant.data.ingest` | 207 | wired | ETL: pick the right DataSource for a symbol, fetch bars, persist to DuckDB + Parquet. | src:2 · tests:9 · research:25 · scripts:1 | runtime caller: scheduler |
| `quant.data.insider` | 29 | tool | SEC Form 4 insider-transactions typed family (source / store / pit). | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.insider.base` | 42 | tool | Insider-transactions typed family: SEC Form 4 events keyed by filing date. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.insider.pit` | 100 | tool | Point-in-time signal construction over Form 4 records. | src:0 · tests:1 · research:2 · scripts:0 | — |
| `quant.data.insider.source` | 121 | tool | SEC quarterly "Insider Transactions Data Sets" → normalized Form 4 records. | src:0 · tests:1 · research:0 · scripts:1 | — |
| `quant.data.insider.store` | 60 | tool | Append-only insider-transactions store (one parquet file), deduped on the | src:0 · tests:1 · research:2 · scripts:1 | — |
| `quant.data.intraday_accumulate` | 71 | tool | Intraday forward-accumulation routine — grow local intraday depth over time. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.ipo` | 37 | tool | US IPO calendar axis — listing events, PIT selectors, survivorship-complete by design. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.ipo.base` | 100 | tool | US IPO calendar — the listing-event axis (ticker x first trading date x offer price). | src:0 · tests:1 · research:0 · scripts:1 | — |
| `quant.data.ipo.pit` | 144 | tool | Point-in-time primitives over the IPO calendar — event age, cohort masking, identity guard. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.data.ipo.source` | 155 | tool | stockanalysis.com IPO calendar → normalized listing records. | src:0 · tests:1 · research:0 · scripts:1 | — |
| `quant.data.ipo.store` | 59 | tool | Append-only IPO-calendar store (one parquet), deduped on (symbol, ipo_date). | src:0 · tests:1 · research:1 · scripts:1 | — |
| `quant.data.issuance` | 30 | tool | New-issuance / IPO-supply typed family (source / store / pit). | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.issuance.base` | 49 | tool | New-issuance / IPO-supply typed family: SEC registration & prospectus filings. | src:0 · tests:2 · research:1 · scripts:1 | — |
| `quant.data.issuance.pit` | 71 | wired | Point-in-time issuance-supply intensity over EDGAR filings. | src:2 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.issuance.source` | 94 | tool | SEC EDGAR quarterly form index → normalized new-issuance records. | src:0 · tests:1 · research:0 · scripts:1 | — |
| `quant.data.issuance.store` | 52 | wired | Append-only new-issuance store (one parquet file), deduped on the accession | src:1 · tests:1 · research:2 · scripts:1 | — |
| `quant.data.lending` | 42 | wired | Securities lending / HTB (hard-to-borrow) PIT panels (qs-1yp.12 / G5.6). | src:1 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.liquidity` | 66 | wired | Liquidity filter — restrict a cross-sectional universe to tradeable names. | src:3 · tests:3 · research:5 · scripts:0 | — |
| `quant.data.macro` | 9 | tool | Macro data family: source-agnostic acquisition of macro time series. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.macro.base` | 46 | tool | MacroSource abstract base + the long-format record contract. | src:0 · tests:17 · research:1 · scripts:0 | — |
| `quant.data.macro.catalog` | 192 | tool | Canonical macro-series catalog: one id, mapped to each vendor's symbol. | src:0 · tests:5 · research:1 · scripts:1 | — |
| `quant.data.macro.ingest` | 179 | wired | Cache-first macro load — the macro twin of :func:`quant.data.ingest.load_bars`. | src:1 · tests:4 · research:18 · scripts:1 | — |
| `quant.data.macro.rates` | 117 | wired | Short-rate resolution for financing costs (qs-be5w). | src:1 · tests:2 · research:1 · scripts:0 | — |
| `quant.data.macro.reconcile` | 79 | tool | Level-based macro reconciliation (yields / indices). | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.macro.sources` | 1 | tool | Macro vendor adapters: EODHD (live), Yahoo (free fallback), composite. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.macro.sources.alfred_src` | 90 | tool | ALFRED vintage macro source — the series *as it was published* on a given date. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.macro.sources.cboe_src` | 80 | tool | CBOE macro source - free vol indices off the CBOE CDN. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.macro.sources.cboe_volume_src` | 67 | tool | CBOE options volume + put/call — free ``totalpc.csv`` into macro store. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.macro.sources.cme_volume_src` | 61 | tool | CME exchange volume adapter — fixture CSV primary; live fetch optional. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.macro.sources.composite` | 37 | tool | CompositeMacroSource — primary vendor first, fallback fills only the gaps. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.macro.sources.deribit_src` | 106 | tool | Deribit macro source - free, keyless crypto implied-vol indices (DVOL). | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.macro.sources.eodhd_indicator_src` | 105 | tool | EODHD macro-*indicator* source — paved today, dormant until the plan is upgraded. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.data.macro.sources.eodhd_src` | 89 | tool | EODHD macro source — reads priced macro series off the EOD endpoint. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.macro.sources.fred_csv_src` | 101 | tool | FRED via the public CSV endpoint — no API key, no entitlement, no vendor account. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.data.macro.sources.okx_structure_src` | 82 | tool | OKX crypto structure ratio — monthly perp quote vol / spot quote vol. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.macro.sources.structure_ratio_src` | 119 | tool | US derivatives/spot monthly volume ratio — CBOE + CME over SPY share volume. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.macro.sources.yahoo_src` | 98 | tool | Yahoo macro source — free, keyless fallback via the v8 chart endpoint. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.macro.store` | 169 | wired | Git-friendly macro store: one append-only CSV per series under ``market_data/macro``. | src:3 · tests:5 · research:20 · scripts:1 | — |
| `quant.data.macro.structure` | 130 | tool | Market structure ratios — parsers + causal extreme-drift helper (qs-hcm). | src:0 · tests:1 · research:0 · scripts:0 | — |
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
| `quant.data.options.deribit_chain` | 247 | wired | Deribit option-chain snapshots — the raw zone for a crypto options book (qs-cob1). | src:1 · tests:4 · research:1 · scripts:1 | runtime caller: papertrack |
| `quant.data.options.instrument` | 120 | wired | Crypto option instrument — lossless Deribit-name ↔ structured contract mapping. | src:1 · tests:3 · research:0 · scripts:0 | — |
| `quant.data.options.provider` | 261 | tool | OptionVolProvider — raw CN option archive -> ATM implied-vol / put-call-skew panels. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.data.options.reconcile` | 424 | tool | Reconcile OUR option pricing/greeks against Deribit's own published values (qs-cob2). | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.options.signals` | 118 | tool | VRP / skew regime signals — turn option-vol panels into a causal de-risking overlay. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.data.panel` | 328 | wired | UniversePanel — the market-agnostic cross-sectional research contract. | src:2 · tests:6 · research:12 · scripts:0 | — |
| `quant.data.panel_view` | 363 | tool | panel_view — the cadence-generic field-panel primitive, plus its private helpers. | src:0 · tests:5 · research:0 · scripts:0 | — |
| `quant.data.polymarket` | 3 | tool | Polymarket 事件市场数据族 — Gamma/CLOB api、DataSource、fees、raw zone、事件面板。 | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.polymarket.api` | 240 | tool | Gamma / CLOB HTTP 客户端 — 本包唯一直接访问 Polymarket 端点的模块。 | src:0 · tests:1 · research:0 · scripts:1 | — |
| `quant.data.polymarket.fees` | 16 | tool | feeType(vendor 费率表 id,Gamma market payload 自带)→ 单边 taker bps。 | src:0 · tests:1 · research:3 · scripts:0 | — |
| `quant.data.polymarket.panel` | 42 | tool | L2 事件面板 — (close, members) 宽表,横截面单位是事件不是资产。 | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.polymarket.raw` | 32 | tool | Polymarket raw zone 的唯一 reader(层纪律:L0 路径只在 quant.data 层触碰)。 | src:0 · tests:0 · research:4 · scripts:0 | — |
| `quant.data.polymarket.source` | 64 | tool | Polymarket 日频 bars source — close = YES token 概率 ∈ [0,1]。 | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.data.provision` | 182 | tool | Bars-baseline provisioning — the remote vendor is the ONLY source of research bars. | src:0 · tests:8 · research:6 · scripts:0 | — |
| `quant.data.quality` | 954 | wired | Data-quality / bias audit for OHLCV bars before they feed a backtest. | src:4 · tests:35 · research:27 · scripts:0 | runtime caller: scheduler |
| `quant.data.raw` | 492 | wired | EODHD raw-zone reader — the ``eodhd`` vendor backend of the raw → bars → panel pipeline. | src:2 · tests:9 · research:15 · scripts:3 | — |
| `quant.data.reconcile` | 557 | tool | Systematic cross-source reconciliation — the multi-vendor agreement layer. | src:0 · tests:3 · research:4 · scripts:0 | — |
| `quant.data.reference` | 66 | wired | US static shares-outstanding + sector reference — the F1 ``size`` / industry data source. | src:1 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.registry` | 31 | tool | Backing lookup for market→source factories, keyed by ``(market_full, mode)``. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.data.sentiment` | 12 | tool | Sentiment data layer - the ``MacroSource`` twin for *market-sentiment* series. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.sentiment.base` | 48 | tool | SentimentSource abstract base + the long-format record contract. | src:0 · tests:3 · research:0 · scripts:0 | — |
| `quant.data.sentiment.catalog` | 60 | tool | Canonical sentiment-series catalog: one id, mapped to each vendor's symbol. | src:0 · tests:0 · research:0 · scripts:1 | — |
| `quant.data.sentiment.ingest` | 88 | tool | Cache-first sentiment load - the sentiment twin of | src:0 · tests:1 · research:1 · scripts:1 | — |
| `quant.data.sentiment.sources` | 1 | tool | Sentiment source adapters. Free-tier first: only Alternative.me is wired. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.sentiment.sources.alt_me_fng_src` | 69 | tool | Alternative.me crypto Fear & Greed source - free, keyless, daily. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.sentiment.store` | 105 | tool | Git-friendly sentiment store: one append-only CSV per series under | src:0 · tests:2 · research:1 · scripts:1 | — |
| `quant.data.shortdata` | 13 | tool | FINRA 空头双轨数据线 — 半月频 short interest(存量)+ 日度 Reg SHO short volume(流量)。 | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.shortdata.finra` | 365 | wired | FINRA 双轨空头数据:URL/解析/归一化/幂等归档计划/加载(schema-on-read)。 | src:1 · tests:1 · research:1 · scripts:1 | — |
| `quant.data.shortdata.panels` | 47 | wired | PIT 对齐与研究面板(轨 A ΔSI / days-to-cover,轨 B short-volume-ratio)。 | src:1 · tests:1 · research:1 · scripts:0 | — |
| `quant.data.smallcap` | 213 | tool | US small-cap / micro-cap survivorship-free research universe. | src:0 · tests:2 · research:6 · scripts:0 | — |
| `quant.data.sources` | 0 | tool | — | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.sources.akshare_cn_src` | 281 | tool | AksharedCNSource — free East-money A-share increment to thaw the frozen jqdata skeleton. | src:0 · tests:4 · research:0 · scripts:0 | — |
| `quant.data.sources.ccxt_src` | 102 | tool | ccxt-based crypto data source (150+ exchanges, unified API). | src:0 · tests:6 · research:3 · scripts:0 | — |
| `quant.data.sources.cn_stock_src` | 137 | tool | CNStockSource — A-share daily bars from the fornax jqdata parquet (``~/dataset/cn_stock``). | src:0 · tests:5 · research:2 · scripts:0 | — |
| `quant.data.sources.eodhd_eod_src` | 131 | tool | EODHD daily EOD source — ``/api/eod``, including delisted tickers. | src:0 · tests:5 · research:5 · scripts:0 | — |
| `quant.data.sources.eodhd_intraday_src` | 160 | tool | EODHD intraday source — 1m/5m/1h bars off the ``/api/intraday`` endpoint. | src:0 · tests:4 · research:7 · scripts:0 | — |
| `quant.data.sources.gecko_src` | 91 | tool | GeckoTerminal OHLCV adapter stub — Solana DEX pools (qs-dhj). | src:0 · tests:3 · research:0 · scripts:0 | — |
| `quant.data.sources.ib_source` | 482 | tool | ib_source -- Interactive Brokers as a first-class :class:`~quant.data.base.DataSource`. | src:0 · tests:7 · research:0 · scripts:2 | — |
| `quant.data.sources.npz_matrix_src` | 263 | tool | NpzMatrixSource — global equities / FX / crypto bars from the fornax ``.npz`` matrices. | src:0 · tests:5 · research:3 · scripts:0 | — |
| `quant.data.sources.raw_src` | 76 | tool | RawSource — the raw-only default bar source (fornax is the single source of truth). | src:0 · tests:7 · research:0 · scripts:0 | — |
| `quant.data.sources.spliced_cn_src` | 90 | tool | SplicedCnSource — THE single A-share bars seam: frozen jqdata history + AkShare fresh tail. | src:0 · tests:3 · research:0 · scripts:0 | — |
| `quant.data.sources.stockanalysis_src` | 165 | tool | stockanalysis.com daily-history adapter — the delisted-inclusive US equity bars source. | src:0 · tests:2 · research:1 · scripts:1 | — |
| `quant.data.sources.yahoo_chart_src` | 174 | tool | Yahoo Finance v8 chart endpoint data source for US equities. | src:0 · tests:4 · research:26 · scripts:1 | — |
| `quant.data.sources.yfinance_src` | 80 | tool | yfinance-based data source for US equities (free, rate-limited). | src:0 · tests:4 · research:0 · scripts:0 | — |
| `quant.data.storage` | 4 | tool | — | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.storage.base` | 43 | wired | Structural interface shared by bar stores that back incremental ingest. | src:1 · tests:0 · research:0 · scripts:0 | runtime caller: papertrack |
| `quant.data.storage.csv_store` | 141 | wired | CSV bar archive: one append-only file per symbol+timeframe. | src:6 · tests:17 · research:58 · scripts:0 | runtime caller: papertrack |
| `quant.data.storage.duckdb_store` | 140 | wired | DuckDB-backed bar storage. One table: bars(symbol, timeframe, ts, ohlcv). | src:3 · tests:5 · research:0 · scripts:1 | runtime caller: scheduler |
| `quant.data.storage.intraday_store` | 127 | tool | Local intraday bar store: one partitioned parquet file per symbol+timeframe. | src:0 · tests:3 · research:4 · scripts:0 | — |
| `quant.data.storage.parquet_store` | 42 | tool | Parquet-backed long-term archive. Partitioned by market/kind/symbol/timeframe. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.data.storage.r2_artifacts` | 82 | tool | Cloudflare R2 (S3-compatible) artifact store. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.tick` | 24 | tool | Tick / LOB optional microstructure seam — **non-SoT**, not default ingest. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.tick.aggregate` | 155 | tool | tick → bar aggregation (qs-lve.11): time / tick / volume bars. | src:0 · tests:5 · research:0 · scripts:0 | — |
| `quant.data.tick.base` | 62 | tool | Optional tick / LOB microstructure seam — **not** the bars SoT. | src:0 · tests:4 · research:0 · scripts:0 | — |
| `quant.data.tick.histdata` | 344 | tool | HistData.com FX quote source — an independent, bid/ask-resolved second FX feed. | src:0 · tests:1 · research:5 · scripts:0 | — |
| `quant.data.tick.nautilus_bars` | 162 | tool | Candidate implementation N (qs-l8e2): NautilusTrader's own INTERNAL bar aggregation. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.data.tick.quotes` | 205 | tool | Quote-driven bars — build bars from a book, and *measure* the spread instead of assuming it. | src:0 · tests:1 · research:5 · scripts:0 | — |
| `quant.data.tick.recorded` | 83 | tool | Paper / recorded tick+LOB adapter — replay in-memory frames or on-disk parquet. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.trends` | 24 | tool | Search-attention typed family (source / store / pit). | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.data.trends.base` | 41 | tool | Search-attention typed family: Google Trends concept-keyword interest, snapshotted as-of. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.data.trends.pit` | 61 | wired | Point-in-time search-attention saturation over Trends snapshots. | src:1 · tests:1 · research:1 · scripts:0 | — |
| `quant.data.trends.source` | 90 | tool | Google Trends interest-over-time → normalized as-of snapshot records. | src:0 · tests:1 · research:0 · scripts:1 | — |
| `quant.data.trends.store` | 85 | wired | As-of snapshot store for Google Trends interest. | src:1 · tests:1 · research:1 · scripts:1 | — |
| `quant.data.universe` | 187 | tool | Point-in-time S&P 500 membership — the antidote to survivorship bias. | src:0 · tests:6 · research:4 · scripts:2 | — |
| `quant.data.universe_pipeline` | 200 | tool | Composable point-in-time universe selection — a cross-sectional analog of | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.data.warehouse_report` | 799 | wired | quant.data.warehouse_report — 从活数据源动态生成的数据仓库状态页。 | src:1 · tests:1 · research:0 · scripts:0 | — |

**`quant.vault`** —— 因子/策略/book 研究工件库(parquet+meta)

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.vault` | 256 | wired | Unified research-artifact vault: factors, strategies, books — one addressable store. | src:9 · tests:8 · research:5 · scripts:0 | — |

### 信号 tier

**`quant.alpha`** —— Factor ABC + 横截面因子 + 公式编译闸 + 生成器

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.alpha` | 35 | test-only | — | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.alpha.alpha101` | 84 | tool | WorldQuant "101 Formulaic Alphas" (Kakushadze 2016, arXiv:1601.00991) as causal features. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.alpha.base` | 20 | tool | Factor ABC. A Factor maps a bars DataFrame into a numeric Series. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.alpha.billboard_flow` | 214 | tool | CN Dragon-Tiger billboard (龙虎榜) *informed-flow* event signals. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.alpha.breadth` | 85 | tool | The Fundamental Law of Active Management (Grinold-Kahn) and its estimators. | src:0 · tests:4 · research:1 · scripts:0 | — |
| `quant.alpha.catalog` | 575 | wired | Unified factor catalog — every factor source normalized into one tagged schema. | src:1 · tests:1 · research:1 · scripts:0 | — |
| `quant.alpha.cn_call_auction` | 394 | tool | A-share opening call-auction (09:25) order-book microstructure signals. | src:0 · tests:1 · research:2 · scripts:0 | — |
| `quant.alpha.cn_futures_member` | 502 | tool | CN commodity futures: exchange member-position flow + a roll-clean term structure (pod K). | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.alpha.cn_lockup_supply` | 569 | tool | CN lockup-expiry (限售股解禁) supply shock — a **negative screen**, not a short book. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.alpha.cn_option_variance` | 865 | tool | CN ETF-option **variance harvesting** — the sell-side book pod A said it could not build. | src:0 · tests:2 · research:2 · scripts:0 | — |
| `quant.alpha.combo` | 149 | wired | Portfolio-combo primitives: blend several sleeve weight books into one book. | src:1 · tests:4 · research:2 · scripts:0 | — |
| `quant.alpha.cross_section` | 108 | wired | Market-agnostic cross-sectional factors. | src:3 · tests:6 · research:17 · scripts:0 | — |
| `quant.alpha.decay` | 94 | tool | Alpha decay estimation — how fast a signal loses its predictive edge. | src:0 · tests:3 · research:0 · scripts:0 | — |
| `quant.alpha.deribit_variance` | 186 | tool | Deribit crypto options -> the existing variance-harvest simulator (qs-cob4). | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.alpha.directional_change` | 87 | tool | Directional Change (DC) — event-based, intrinsic-time price sampling. | src:0 · tests:1 · research:3 · scripts:0 | — |
| `quant.alpha.earnings_preannouncement` | 172 | tool | Earnings *pre-announcement* drift (业绩预告漂移) — a CN A-share event factor. | src:0 · tests:2 · research:1 · scripts:0 | — |
| `quant.alpha.earnings_preannouncement_tail` | 257 | tool | Tail-risk layers for the CN 业绩预告 (pre-announcement) drift book — the v3 "third pass". | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.alpha.earnings_preannouncement_v2` | 247 | tool | Beta-neutralized follow-up to the CN earnings pre-announcement drift factor (v2). | src:0 · tests:1 · research:2 · scripts:0 | — |
| `quant.alpha.expiry_calendar` | 24 | tool | US equity options expiry calendar helpers (monthly 3rd Friday). | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.alpha.features` | 106 | wired | Composable, strictly-causal cross-sectional feature transforms. | src:1 · tests:2 · research:8 · scripts:0 | — |
| `quant.alpha.field_catalog` | 151 | tool | One owner for every cross-modal panel field name and its LLM semantic card (qs-06b). | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.alpha.forecast` | 39 | tool | Turn a raw signal into an expected-return forecast — Grinold's refinement rule. | src:0 · tests:2 · research:1 · scripts:0 | — |
| `quant.alpha.formulaic` | 107 | wired | Compile formula strings into panel factors — the gate for internet-sourced alphas. | src:1 · tests:2 · research:6 · scripts:0 | — |
| `quant.alpha.fundamental_events` | 120 | tool | Fundamental *event* signals: seasonal SUE and its point-in-time daily panel. | src:0 · tests:1 · research:2 · scripts:0 | — |
| `quant.alpha.generator` | 333 | tool | Combinatorial formulaic-alpha generator — propose factors, the gates dispose. | src:0 · tests:1 · research:2 · scripts:0 | — |
| `quant.alpha.index_reconstitution` | 133 | tool | Index reconstitution *flow* events: add / delete streams from PIT membership snapshots. | src:0 · tests:2 · research:2 · scripts:0 | — |
| `quant.alpha.intraday` | 41 | tool | Intraday session-leg decomposition — building block for intraday momentum. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.alpha.ipo_event` | 93 | tool | Post-IPO event-time factors — the young-listings cross-section (family ``ipo_first_month``). | src:0 · tests:1 · research:2 · scripts:0 | — |
| `quant.alpha.jungle` | 109 | tool | Alpha-Jungle — LLM proposes, MCTS searches, our gates dispose. | src:0 · tests:3 · research:4 · scripts:0 | — |
| `quant.alpha.jungle.dsl` | 233 | wired | Alpha-Jungle operator DSL — evaluate LLM-emitted formulaic alphas from the AAAI2026 paper. | src:1 · tests:6 · research:0 · scripts:0 | — |
| `quant.alpha.jungle.fsa` | 140 | tool | Frequent Subtree Avoidance — the paper's regularizer on generation (eq. 11-12). | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.alpha.jungle.mcts` | 339 | tool | The search — MCTS over formula space, guided by backtest feedback. | src:0 · tests:3 · research:0 · scripts:0 | — |
| `quant.alpha.jungle.persist` | 105 | tool | The miner -> vault seam: persist a mined zoo as research artifacts. | src:0 · tests:1 · research:3 · scripts:0 | — |
| `quant.alpha.jungle.proposer` | 475 | wired | The LLM seam — where a formula proposal comes from. | src:2 · tests:7 · research:0 · scripts:0 | runtime caller: scheduler |
| `quant.alpha.jungle.score` | 229 | tool | The five evaluation dimensions that steer the search. | src:0 · tests:3 · research:1 · scripts:0 | — |
| `quant.alpha.jungle.seeds_crossmodal` | 148 | tool | Cross-modal seed alphas — public formula definitions combining price with fundamentals. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.alpha.jungle.zoo` | 80 | tool | The effective alpha repository — the paper's ``F_zoo``. | src:0 · tests:4 · research:0 · scripts:0 | — |
| `quant.alpha.library` | 348 | wired | Unified factor library — the full public alpha zoos behind ONE spec/registry format. | src:1 · tests:5 · research:3 · scripts:0 | — |
| `quant.alpha.margin_flow` | 158 | tool | CN margin-financing flow — a leveraged-sentiment cross-sectional alpha (Pod D). | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.alpha.net_share_issuance` | 105 | tool | Net-share-issuance (dilution) factor — the cross-sectional half of the supply axis. | src:0 · tests:1 · research:2 · scripts:0 | — |
| `quant.alpha.operators` | 166 | tool | Formulaic-alpha operator vocabulary (WorldQuant Alpha101 / GTJA Alpha191 primitives). | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.alpha.orthogonalize` | 69 | tool | Decorrelate a set of alpha signals before combining them. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.alpha.overnight` | 98 | tool | Overnight-return factors. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.alpha.overnight_execution` | 360 | tool | Overnight-anomaly **execution shapes** — the seam that decides whether the edge survives cost. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.alpha.price_vol` | 76 | tool | Classic price/volume factors. | src:0 · tests:3 · research:0 · scripts:0 | — |
| `quant.alpha.providers` | 994 | wired | Data providers for the decoupled alpha queue — the requirement->panels registry. | src:4 · tests:12 · research:6 · scripts:0 | runtime caller: scheduler |
| `quant.alpha.shareholder_count` | 146 | tool | Shareholder-count change factor: chip concentration from A-share holder headcount. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.alpha.sources` | 281 | tool | Alpha sources — every authoring path emits ``AlphaDef``s into the one queue. | src:0 · tests:3 · research:1 · scripts:0 | — |
| `quant.alpha.spec` | 48 | wired | AlphaDef — the declarative alpha artifact (decoupled design <-> test queue). | src:3 · tests:5 · research:1 · scripts:0 | runtime caller: scheduler |
| `quant.alpha.systematic` | 70 | tool | Systematic price-volume feature set (qlib Alpha158-style templates x windows) — the breadth engine. | src:0 · tests:1 · research:2 · scripts:0 | — |
| `quant.alpha.top_states` | 7 | tool | Top-detection states (逃顶): market-level [0,1] risk scalars for TopOverlay. | src:0 · tests:0 · research:5 · scripts:0 | — |
| `quant.alpha.top_states.funding_saturation` | 43 | tool | Funding leverage-saturation top-state — the crypto analog of 逃顶 signal #2. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.alpha.top_states.issuance_supply` | 37 | tool | Issuance/IPO-supply top-state (逃顶 signal #4, qs-tp2). | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.alpha.top_states.news_elasticity` | 53 | tool | News-elasticity top-state (逃顶 signal #5, qs-tp1). | src:0 · tests:1 · research:0 · scripts:0 | — |

**`quant.strategy`** —— Strategy ABC(引擎无关信号)+ 出场管理 ExitPolicy

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.strategy` | 4 | tool | — | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.strategy._tradable_seal` | 17 | private | Module-private capability for :mod:`quant.strategy.contract`. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.strategy.adapter` | 97 | tool | Bridge the strategy worlds to the cross-sectional gated chokepoint. | src:0 · tests:5 · research:1 · scripts:0 | — |
| `quant.strategy.base` | 50 | wired | Strategy ABC. Strategies emit discrete entries/exits (as a signed Series) | src:3 · tests:13 · research:1 · scripts:0 | — |
| `quant.strategy.bb_reversion` | 201 | tool | Bollinger-band mean reversion with a long-term trend filter. | src:0 · tests:2 · research:2 · scripts:0 | — |
| `quant.strategy.book_strategy` | 348 | tool | book_strategy -- ONE Nautilus :class:`~nautilus_trader.trading.strategy.Strategy` that | src:0 · tests:2 · research:0 · scripts:1 | — |
| `quant.strategy.contract` | 416 | wired | contract -- the seam between a backtested book and the live strategy that runs it. | src:2 · tests:12 · research:0 · scripts:0 | runtime caller: papertrack |
| `quant.strategy.cs_momentum` | 120 | tool | Cross-sectional momentum. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.strategy.dual_momentum` | 174 | tool | DualMomentumRotation — Antonacci 2014 全仓轮动. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.strategy.dual_momentum_v2` | 207 | tool | DualMomentumV2 — multi-lookback ensemble + vol target + controlled leverage. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.strategy.event_window` | 122 | tool | event_window — drive a batch strategy bar-by-bar, and PROVE the two paths agree (qs-lve.13). | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.strategy.exits` | 128 | wired | Declarative exit management — freqtrade's minimal_roi / stoploss / trailing / signal. | src:2 · tests:3 · research:2 · scripts:0 | — |
| `quant.strategy.grid` | 96 | tool | Modern geometric grid strategy. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.strategy.momentum_tilted_rp` | 181 | tool | MomentumTiltedRP — UniversalRP + cross-sectional momentum tilt. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.strategy.overnight_anomaly` | 114 | tool | Overnight-return time-series strategy on broad-market US ETFs. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.strategy.portfolio_base` | 36 | tool | Base class for multi-asset, target-weight strategies. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.strategy.regime` | 192 | tool | Regime filters and cross-asset hedge wrappers. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.strategy.relief_gated_rotation` | 208 | tool | Relief-gated relative rotation — condition a QQQ-vs-DIA tilt on the macro regime. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.strategy.research_adapter` | 120 | tool | research_adapter -- make a research signal conform to the book contract by default. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.strategy.risk_parity` | 111 | tool | Risk-parity basket: inverse-volatility weighted crypto majors. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.strategy.sell_vol` | 209 | wired | sell_vol — turn an option-chain snapshot into a short-straddle order set (qs-y1na, cob4/5). | src:1 · tests:1 · research:0 · scripts:0 | runtime caller: papertrack |
| `quant.strategy.shadow_recorder` | 107 | wired | shadow_recorder -- ShadowRecorder: a :class:`~quant.strategy.book_strategy.BookStrategy` | src:1 · tests:1 · research:0 · scripts:0 | runtime caller: papertrack |
| `quant.strategy.sma_crossover` | 25 | wired | Classic SMA crossover: long when fast SMA > slow SMA. | src:3 · tests:5 · research:3 · scripts:0 | runtime caller: scheduler |
| `quant.strategy.top_overlay` | 46 | tool | TopOverlay — turn a bull-top risk state into position scaling (逃顶 qs-tp0). | src:0 · tests:1 · research:4 · scripts:0 | — |
| `quant.strategy.topk_momentum_rp` | 182 | tool | TopKMomentumRP — select top-K momentum winners, inverse-vol weight inside. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.strategy.trend_following` | 123 | tool | Donchian-channel trend following for BTC / ETH (and similar majors). | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.strategy.universal_rp` | 147 | tool | UniversalRP — asset-class-agnostic version of the v2-RP stack. | src:0 · tests:1 · research:0 · scripts:0 | — |

**`quant.macro`** —— 宏观派生指标(term spread/VRP)+ regime overlay

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.macro` | 6 | tool | Macro domain: indicators derived from the macro data layer, plus a position | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.macro.indicators` | 211 | wired | Macro indicators — pure, strictly-causal functions on aligned pandas Series. | src:3 · tests:4 · research:13 · scripts:0 | — |
| `quant.macro.overlay` | 153 | wired | MacroRegimeOverlay — turn a macro risk-on/off state into position scaling. | src:1 · tests:3 · research:3 · scripts:0 | — |

### 验证 tier

**`quant.backtest`** —— VectorEngine(研究闸)+ NautilusEngine(执行闸)+ 成本模型

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.backtest` | 48 | tool | Backtest engines + the one obvious way to pick one. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.backtest.benchmark` | 102 | tool | Benchmark-relative performance stats (alpha / beta / IR / market change). | src:0 · tests:1 · research:2 · scripts:0 | — |
| `quant.backtest.book_engine` | 569 | wired | BookNautilusEngine — whole-book (multi-instrument) event-driven execution gate. | src:1 · tests:3 · research:0 · scripts:0 | — |
| `quant.backtest.commands` | 68 | entry | ``quant.backtest``'s CLI surface (qs-e1nu.11). Registered by ``quant.cli``. | src:0 · tests:0 · research:0 · scripts:0 | CLI entry (`quant.cli.COMMAND_MODULES`) |
| `quant.backtest.costs` | 239 | wired | Realistic, per-asset transaction-cost models — reusable across backtests. | src:1 · tests:4 · research:8 · scripts:0 | — |
| `quant.backtest.engine` | 140 | wired | The BacktestEngine seam: how a signal's weights become OOS returns. | src:7 · tests:12 · research:17 · scripts:0 | — |
| `quant.backtest.execution` | 139 | wired | execution — generalized maker/taker execution cost model. | src:1 · tests:5 · research:2 · scripts:0 | — |
| `quant.backtest.exit_backtest` | 130 | tool | Backtest an exit-managed strategy (entries + ExitPolicy) and a thin multi-symbol | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.backtest.metrics` | 198 | wired | Common risk-adjusted metrics computed from an equity curve. | src:7 · tests:11 · research:58 · scripts:0 | runtime caller: papertrack |
| `quant.backtest.nautilus_engine` | 528 | wired | NautilusEngine — event-driven, execution-realistic backtest via NautilusTrader. | src:3 · tests:9 · research:2 · scripts:0 | runtime caller: papertrack |
| `quant.backtest.regime` | 181 | wired | Per-regime decomposition of a daily-return series. | src:1 · tests:3 · research:18 · scripts:0 | — |
| `quant.backtest.report` | 207 | wired | A freqtrade-style tabular summary of an ``ExperimentResult``. | src:1 · tests:1 · research:29 · scripts:0 | — |
| `quant.backtest.slippage` | 45 | tool | Intraday slippage / transaction-cost panel. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.backtest.trades` | 150 | wired | Trade-list stats and Monte Carlo over per-trade P&L. | src:2 · tests:4 · research:0 · scripts:0 | — |
| `quant.backtest.turnover` | 49 | tool | Book turnover and its cost drag — the cost side of the capacity / decay tradeoff. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.backtest.xs_exits` | 157 | tool | Cross-sectional exit overlay — per-position stop-loss / take-profit / trailing. | src:0 · tests:1 · research:1 · scripts:0 | — |

**`quant.experiment`** —— run_experiment + ledger + promote + DecayMonitor

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.experiment` | 195 | tool | Disciplined experiment toolkit — the project's anti-self-deception front door. | src:0 · tests:2 · research:1 · scripts:0 | — |
| `quant.experiment._battery_seal` | 34 | private | Private mint capability for battery sealed tokens (qs-kuuy.2). | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.experiment.alpha_league` | 298 | tool | Alpha League — internal vault signal sharing + low-corr combination entry (G2.5). | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.experiment.alpha_queue` | 336 | wired | Data-agnostic alpha test queue — consumes AlphaDefs, runs the standard gate. | src:2 · tests:5 · research:2 · scripts:0 | runtime caller: scheduler |
| `quant.experiment.batch_adapt` | 224 | tool | batch_adapt — screen_pool survivors → dual-gate Candidates for run_batch (qs-7mm6). | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.experiment.battery` | 430 | tool | battery — the batch strategy harness: a batch of candidates → dual gate → an | src:0 · tests:8 · research:2 · scripts:0 | — |
| `quant.experiment.book` | 177 | tool | Gate a multi-pod book — the statistical kill applied to the combined book. | src:0 · tests:5 · research:2 · scripts:0 | — |
| `quant.experiment.book_e2e` | 154 | tool | Whole-book e2e gate — the 彻底解 of the portfolio-level e2e backlog ticket. | src:0 · tests:2 · research:3 · scripts:0 | — |
| `quant.experiment.capacity` | 145 | wired | Capacity / turnover / decay metrics for the promotion funnel (Citadel-PRD F4). | src:2 · tests:1 · research:2 · scripts:0 | — |
| `quant.experiment.causal_audit` | 151 | tool | Differential lookahead probe — a standalone, diagnostic causality checker. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.experiment.commands` | 378 | entry | ``quant.experiment``'s CLI surface — ledger, gates, and the research loop (qs-e1nu.11). | src:0 · tests:1 · research:0 · scripts:0 | CLI entry (`quant.cli.COMMAND_MODULES`) |
| `quant.experiment.decay_monitor` | 384 | wired | DecayMonitor:把散落的 alpha-decay / live-vs-paper 证据收成一个深模块出口。 | src:2 · tests:3 · research:0 · scripts:0 | runtime caller: papertrack, scheduler |
| `quant.experiment.desk_projection` | 315 | wired | Desk read-only projection — JSONL alerts + ledger → desk views. | src:1 · tests:2 · research:0 · scripts:0 | — |
| `quant.experiment.events` | 53 | tool | 事件(终端结算)策略的评估原语 — 博彩数学,不是资产定价数学。 | src:0 · tests:1 · research:3 · scripts:0 | — |
| `quant.experiment.family_aliases` | 111 | tool | Family alias registry — one research direction, one canonical name. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.experiment.gates` | 717 | tool | Robustness gates. Each returns a GateResult (OK/WARN/FAIL); the harness blocks on FAIL. | src:0 · tests:20 · research:14 · scripts:0 | — |
| `quant.experiment.harness` | 1078 | wired | run_experiment — the mandatory chokepoint every backtest goes through. | src:2 · tests:31 · research:120 · scripts:0 | runtime caller: scheduler |
| `quant.experiment.idiosyncratic` | 233 | tool | Idiosyncratic-alpha study engine — strip beta with the F1 risk layer, gate what's left. | src:0 · tests:2 · research:4 · scripts:0 | — |
| `quant.experiment.incubation` | 77 | tool | Incubation 第三闸:唯一消耗真实日历时间的闸门。 | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.experiment.jungle_autoloop` | 223 | wired | Jungle autoloop — unattended propose → run_queue → ledger → mutate. | src:1 · tests:1 · research:0 · scripts:0 | runtime caller: scheduler |
| `quant.experiment.ledger` | 1190 | wired | Append-only experiment ledger: one parquet file per run, DuckDB read-only query. | src:5 · tests:30 · research:101 · scripts:2 | — |
| `quant.experiment.ledger_sync` | 237 | tool | Replicate the canonical ledger between machines — conflict-DETECTING, never conflict-hiding. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.experiment.manifest_batch` | 135 | tool | manifest_batch — FactorRecipe list → BookCandidate → run_batch (qs-pdt5). | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.experiment.market_neutral` | 112 | tool | Market-neutral overlay helpers — is a long book's Sharpe stock-selection or net-long beta? | src:0 · tests:1 · research:2 · scripts:0 | — |
| `quant.experiment.overfitting` | 209 | tool | Probability of Backtest Overfitting (PBO): CSCV and CPCV estimators. | src:0 · tests:3 · research:7 · scripts:0 | — |
| `quant.experiment.promotion` | 281 | tool | Dual-gate promotion — the ``true AND true`` funnel made executable. | src:0 · tests:8 · research:0 · scripts:0 | — |
| `quant.experiment.qlib_gate_loop` | 219 | tool | qlib mine survivors → ``gate_vault_factor`` → ledger (unattended cron loop). | src:0 · tests:1 · research:0 · scripts:1 | — |
| `quant.experiment.reconcile` | 87 | wired | Sim-vs-live reconciliation — did the paper edge survive contact with reality. | src:1 · tests:3 · research:2 · scripts:0 | runtime caller: papertrack |
| `quant.experiment.replay_decisions` | 633 | wired | replay_decisions — decision-sequence replay + comparator (qs-x8s7). | src:4 · tests:6 · research:1 · scripts:0 | runtime caller: papertrack |
| `quant.experiment.report` | 377 | wired | Ledger → human Markdown projections (staged alpha report + docs scoreboard page). | src:2 · tests:3 · research:1 · scripts:0 | — |
| `quant.experiment.report_card` | 160 | tool | ReportCard — ledger → desk summary fields aligned with DecayReport narrative. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.experiment.research_loop` | 269 | tool | Research OS state machine — durable checkpoint / HITL / replay wrapping CLI. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.experiment.screen` | 240 | tool | screen — the research-gate factor-screening funnel (qs-kuuy.3). | src:0 · tests:4 · research:4 · scripts:0 | — |
| `quant.experiment.search` | 355 | tool | Parameter sweep with the multiple-testing haircut baked in. | src:0 · tests:3 · research:6 · scripts:0 | — |
| `quant.experiment.splits` | 114 | tool | Purged + embargoed cross-validation (López de Prado), keyed on a date index. | src:0 · tests:8 · research:15 · scripts:0 | — |
| `quant.experiment.stats` | 357 | tool | Probabilistic / Deflated Sharpe (Bailey & López de Prado). | src:0 · tests:13 · research:26 · scripts:0 | — |
| `quant.experiment.tearsheet` | 300 | tool | tearsheet — the ONE standardized strategy report, benchmark-relative by construction (qs-kuuy). | src:0 · tests:2 · research:1 · scripts:0 | — |
| `quant.experiment.tracking` | 131 | tool | TrackingSink:实验追踪 sidecar(MLflow / W&B)—— ADR-0004 只做派生投影。 | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.experiment.vault_gate` | 147 | tool | Vault -> gates: run a mined factor through the honest funnel. | src:0 · tests:1 · research:15 · scripts:0 | — |
| `quant.experiment.walk_forward` | 200 | tool | Rolling re-estimation walk-forward (Davey WF + purged/embargo splits). | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.experiment.xref` | 215 | tool | Cross-reference integrity checks for experiment ledger and vault artifacts. | src:0 · tests:1 · research:0 · scripts:0 | — |

**`quant.risk`** —— 因子风险模型 F1-F5

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.risk` | 55 | wired | Factor risk model, neutralization, attribution — the Citadel-PRD F1/F3 layers. | src:4 · tests:7 · research:3 · scripts:0 | — |
| `quant.risk.attribution` | 89 | tool | Realized-PnL attribution — factor vs. specific (Citadel-PRD F3). | src:0 · tests:2 · research:1 · scripts:0 | — |
| `quant.risk.calibration` | 163 | wired | Predicted-vs-realized risk-model calibration check (lightweight F5 trigger, backlog P7). | src:1 · tests:1 · research:1 · scripts:0 | — |
| `quant.risk.calibration_patrol` | 270 | wired | Predicted↔realized risk-calibration patrol (G3.5 / qs-1yp.8). | src:2 · tests:2 · research:0 · scripts:0 | runtime caller: scheduler |
| `quant.risk.crisis_cost` | 188 | tool | Crisis cost stress — cost x macro_risk_state spread multipliers (report, not a kill gate). | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.risk.exposures` | 252 | tool | Causal style / sector factor-exposure builders — the F1 design-matrix source. | src:0 · tests:2 · research:2 · scripts:0 | — |
| `quant.risk.factor_model` | 197 | tool | Cross-sectional (BARRA-style) factor risk model — the F1 keystone. | src:0 · tests:3 · research:3 · scripts:0 | — |
| `quant.risk.market` | 124 | wired | Market-configured F1 exposures — the yaml ``risk:`` block -> :func:`style_exposures` bridge. | src:2 · tests:1 · research:0 · scripts:0 | — |
| `quant.risk.neutralize` | 88 | wired | Multi-factor cross-sectional neutralization — the F1 ``construct=`` hook. | src:1 · tests:2 · research:1 · scripts:0 | — |
| `quant.risk.optimize` | 417 | tool | Risk-model-aware constrained portfolio optimizer — the F1 final slice. | src:0 · tests:2 · research:2 · scripts:0 | — |
| `quant.risk.robust` | 283 | tool | Robust portfolio construction under estimation uncertainty. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.risk.spanning` | 135 | tool | Time-series factor spanning regression — the Fama-French complement to cross-sectional F3. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.risk.transient` | 129 | tool | Transient-factor / regime-driver detector (Citadel-PRD F5, final feature). | src:0 · tests:1 · research:0 · scripts:0 | — |

**`quant.model`** —— 弱信号集成

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.model` | 28 | tool | Cross-sectional model layer: combine feature panels into one score panel. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.model.combine` | 232 | tool | Combine many feature panels into one cross-sectional score panel. | src:0 · tests:0 · research:9 · scripts:0 | — |
| `quant.model.ensemble` | 149 | wired | Weak-signal ensembling — blend many signal panels into one book (Citadel-PRD F2). | src:5 · tests:1 · research:2 · scripts:0 | — |

**`quant.papertrack`** —— 前推纸面轨迹(BookSpec / run_track)

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.papertrack` | 45 | tool | PaperTrack — replay a promoted book through the real execution loop, forever. | src:0 · tests:14 · research:7 · scripts:1 | — |
| `quant.papertrack.books` | 191 | tool | The books on the paper track, as :class:`BookSpec` factories. | src:0 · tests:11 · research:4 · scripts:2 | — |
| `quant.papertrack.cn_pead` | 114 | tool | cn_pead — the deployable market-neutral guidance-PEAD book, as a paper-track BookSpec. | src:0 · tests:2 · research:2 · scripts:0 | — |
| `quant.papertrack.commands` | 169 | entry | ``quant.papertrack``'s CLI surface — decision replay + shadow diff (qs-e1nu.11). | src:0 · tests:0 · research:0 · scripts:0 | CLI entry (`quant.cli.COMMAND_MODULES`) |
| `quant.papertrack.golden_decisions` | 98 | tool | golden_decisions — the qs-x8s7 committed decision-sequence fixtures for ``BOOK_REGISTRY``. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.papertrack.incubation_feed` | 223 | tool | Confirmed → papertrack → incubation return feed (qs-av1). | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.papertrack.sellvol_forward` | 203 | tool | sellvol_forward — the crypto sell-vol pod's paper-forward loop (qs-y1na, cob5-adjacent). | src:0 · tests:1 · research:0 · scripts:1 | — |
| `quant.papertrack.shadow` | 99 | tool | shadow -- assembling a :class:`~quant.strategy.shadow_recorder.ShadowRecorder` for one | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.papertrack.spec` | 200 | wired | BookSpec + Schedule — the declarative half of the paper-track framework. | src:1 · tests:2 · research:1 · scripts:0 | runtime caller: scheduler |
| `quant.papertrack.track` | 472 | tool | run_track — deterministic paper-track replay of a :class:`BookSpec`. | src:0 · tests:3 · research:2 · scripts:0 | — |

### 组合/执行 tier

**`quant.portfolio`** —— 协方差/构造/pod allocate;纯变换 core.trades_from_weights

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.portfolio` | 159 | wired | Portfolio construction + market-risk models + the Citadel-style pod book. | src:1 · tests:1 · research:1 · scripts:0 | — |
| `quant.portfolio.allocation` | 400 | wired | Central two-tier risk + dynamic capital allocation — the "pod book". | src:3 · tests:11 · research:3 · scripts:0 | — |
| `quant.portfolio.attribution` | 191 | wired | Marginal contribution of a candidate pod/family to an existing book (qs-r0c). | src:1 · tests:1 · research:0 · scripts:0 | — |
| `quant.portfolio.black_litterman` | 104 | tool | Black-Litterman — blend a market-equilibrium prior with active views. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.portfolio.construction` | 529 | wired | Portfolio construction: map a signal / risk model into position weights. | src:2 · tests:16 · research:11 · scripts:0 | — |
| `quant.portfolio.core` | 72 | wired | Portfolio-owned pure transforms shared with the backtest stack. | src:1 · tests:1 · research:0 · scripts:0 | — |
| `quant.portfolio.covariance` | 144 | wired | Covariance / market-risk estimators for portfolio construction. | src:1 · tests:6 · research:0 · scripts:0 | — |
| `quant.portfolio.dynamic_trading` | 196 | tool | Garleanu-Pedersen dynamic trading with transaction costs (Journal of Finance, 2013). | src:0 · tests:3 · research:0 · scripts:0 | — |
| `quant.portfolio.factor_risk` | 338 | wired | Factor / beta neutralization — keep the idiosyncratic, hedge out the broad factor. | src:1 · tests:10 · research:5 · scripts:0 | — |
| `quant.portfolio.kelly` | 63 | tool | Growth-optimal (Kelly) sizing — the capital-allocation concern's leverage leg. | src:0 · tests:3 · research:0 · scripts:0 | — |
| `quant.portfolio.risk_metrics` | 58 | wired | Value-at-Risk and Expected Shortfall — the pod- and book-level loss metric. | src:2 · tests:1 · research:0 · scripts:0 | — |
| `quant.portfolio.risk_overlay` | 36 | wired | Drawdown guard — a circuit breaker that de-risks when a strategy is underwater. | src:1 · tests:1 · research:2 · scripts:0 | — |
| `quant.portfolio.sizing` | 208 | wired | Position-sizing / exposure constraints on a (dates x tickers) weight panel. | src:3 · tests:2 · research:3 · scripts:0 | runtime caller: execution.engine |
| `quant.portfolio.sleeves` | 115 | wired | Combine several uncorrelated strategy "sleeves" (return streams) into a portfolio. | src:2 · tests:1 · research:9 · scripts:0 | — |
| `quant.portfolio.timing_luck` | 127 | tool | Rebalance timing luck (Corey Hoffstein) — diagnostic + tranche construction. | src:0 · tests:1 · research:2 · scripts:0 | — |

**`quant.execution`** —— LiveEngine.tick

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.execution` | 53 | tool | — | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.execution._boot_seal` | 120 | private | Private mint capability for :class:`~quant.execution.boot_reconcile.BootClearance` (qs-e1nu.1). | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.execution.boot_reconcile` | 537 | wired | boot_reconcile — the institutional-grade startup check between local state and a venue. | src:2 · tests:17 · research:3 · scripts:0 | runtime caller: papertrack, scheduler |
| `quant.execution.broker_exec_client` | 364 | tool | broker_exec_client -- wrap any :class:`~quant.broker.base.BaseBroker` as a Nautilus | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.execution.broker_factory` | 241 | wired | broker_factory — resolve ``venue_mode`` into concrete ``BaseBroker`` instances. | src:2 · tests:8 · research:0 · scripts:0 | runtime caller: papertrack, scheduler |
| `quant.execution.commands` | 130 | entry | ``quant.execution``'s CLI surface — the kill switch (qs-e1nu.11). | src:0 · tests:0 · research:0 · scripts:0 | CLI entry (`quant.cli.COMMAND_MODULES`) |
| `quant.execution.cost_drift` | 217 | wired | TCA→cost_profile drift patrol — normalizes the calibration loop `#412` left manual. | src:1 · tests:1 · research:0 · scripts:0 | runtime caller: scheduler |
| `quant.execution.drift_attribution` | 257 | wired | drift_attribution -- why did the live book earn less than the paper it was promoted on | src:1 · tests:1 · research:0 · scripts:0 | runtime caller: papertrack |
| `quant.execution.engine` | 426 | wired | LiveEngine — a single reconcile *tick*, the cross-sectional analog of | src:2 · tests:18 · research:4 · scripts:0 | runtime caller: papertrack, scheduler |
| `quant.execution.fill_log` | 178 | wired | Durable append-only log of realized fills — the data source a cost patrol can actually eat. | src:1 · tests:3 · research:0 · scripts:0 | runtime caller: scheduler |
| `quant.execution.heartbeat` | 151 | tool | LiveHeartbeat — outer while/cron loop around ``LiveEngine.tick``. | src:0 · tests:5 · research:0 · scripts:0 | — |
| `quant.execution.ib_node` | 437 | tool | ib_node -- Interactive Brokers inside a Nautilus live TradingNode (qs-lve.19). | src:0 · tests:2 · research:2 · scripts:1 | — |
| `quant.execution.live_arming` | 183 | tool | live_arming — the fail-closed guardrail between a configured venue and real money. | src:0 · tests:3 · research:0 · scripts:0 | — |
| `quant.execution.optimal_execution` | 78 | tool | Optimal execution — the Almgren-Chriss liquidation schedule. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.execution.policy` | 156 | tool | ExecutionPolicy — Strategy↔Broker seam for when & what order type. | src:0 · tests:3 · research:0 · scripts:0 | — |
| `quant.execution.positions` | 1229 | tool | Resident live position / PnL keeper + realized↔expected reconcile (qs-lve.14). | src:0 · tests:4 · research:0 · scripts:0 | — |
| `quant.execution.protections` | 216 | wired | Protections — auto-lock state machine, freqtrade's ``plugins/protections`` analog. | src:2 · tests:8 · research:8 · scripts:0 | runtime caller: papertrack, scheduler |
| `quant.execution.risk` | 311 | wired | Pre-trade risk checks — the per-ORDER real-time gate. Keep it boring and obvious. | src:2 · tests:25 · research:4 · scripts:0 | runtime caller: papertrack, scheduler |
| `quant.execution.router` | 255 | wired | Route orders to the appropriate broker based on symbol.market_full. | src:2 · tests:21 · research:3 · scripts:0 | runtime caller: papertrack, scheduler |
| `quant.execution.tca` | 213 | wired | Realized TCA — decision / arrival / fill three prices -> cost_profiles backfill. | src:1 · tests:6 · research:0 · scripts:0 | runtime caller: papertrack |
| `quant.execution.trade_db` | 579 | wired | TradeDB — sqlite journal for orders/fills (freqtrade ``persistence`` analog). | src:1 · tests:15 · research:1 · scripts:0 | runtime caller: scheduler |
| `quant.execution.trading_node` | 129 | wired | trading_node — assemble our Strategy inside a real Nautilus live TradingNode (qs-lve.17). | src:1 · tests:1 · research:0 · scripts:0 | runtime caller: papertrack |
| `quant.execution.wallets` | 87 | wired | Wallets — capital accounting + position sizing, freqtrade's ``wallets.py`` analog. | src:2 · tests:2 · research:1 · scripts:0 | runtime caller: papertrack |

**`quant.broker`** —— BaseBroker + Router + RiskManager

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.broker` | 10 | test-only | — | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.broker.alpaca` | 180 | wired | Alpaca broker adapter. Handles US equities + crypto via a single account. | src:1 · tests:4 · research:0 · scripts:0 | — |
| `quant.broker.base` | 103 | wired | BaseBroker — the extension point for supporting new markets/venues. | src:5 · tests:8 · research:0 · scripts:0 | runtime caller: scheduler |
| `quant.broker.ccxt_broker` | 197 | wired | CCXT-based crypto broker adapter. Supports 150+ exchanges via a single API. | src:1 · tests:4 · research:0 · scripts:0 | — |
| `quant.broker.order_state` | 115 | tool | Explicit order lifecycle + in-flight confirmation barrier. | src:0 · tests:4 · research:0 · scripts:0 | — |
| `quant.broker.paper` | 343 | wired | Minimal in-memory paper broker. | src:3 · tests:25 · research:3 · scripts:0 | runtime caller: papertrack, scheduler |
| `quant.broker.paper_options` | 659 | wired | In-memory paper broker for crypto **options** — the `crypto.option` order path. | src:3 · tests:5 · research:1 · scripts:0 | runtime caller: papertrack, scheduler |

### 呈现 tier(薄壳)

**`quant.reports`** —— UI 无关报表

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.reports` | 270 | wired | UI-agnostic reporting module — pure functions, testable without a browser. | src:5 · tests:3 · research:1 · scripts:0 | — |
| `quant.reports.commands` | 180 | entry | ``quant.reports``'s CLI surface — the F1-F5 risk-layer report (qs-e1nu.11). | src:0 · tests:0 · research:0 · scripts:0 | CLI entry (`quant.cli.COMMAND_MODULES`) |

**`quant.web`** —— FastAPI + React 研究台

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.web` | 0 | tool | — | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.web.app` | 80 | tool | FastAPI app: CORS for local dev, report routers, and SPA serving in prod. | src:0 · tests:16 · research:0 · scripts:0 | — |
| `quant.web.arrow` | 34 | tool | Serialize DataFrames to Arrow IPC for the data-lab endpoints. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.web.datasets` | 260 | tool | Dataset registry for the data lab — availability probes, symbol listing, bounds. | src:0 · tests:3 · research:0 · scripts:0 | — |
| `quant.web.deps` | 21 | tool | Data access for the web tier — cached, offline, the local baseline cache. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.web.routers` | 0 | tool | — | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.web.routers.data` | 63 | entry | Data-lab endpoints — bounded slices of the repo's datasets for the workbench. | src:0 · tests:0 · research:0 · scripts:0 | FastAPI router included in `web/app.py`(`/api/data`) |
| `quant.web.routers.desk` | 79 | entry | Research-desk routes — thin HTTP over :class:`~quant.experiment.desk_projection.DeskProjection`. | src:0 · tests:1 · research:0 · scripts:0 | FastAPI router included in `web/app.py`(`/api/reports`) |
| `quant.web.routers.ensemble` | 41 | entry | Ensemble+optimizer endpoint — F2 signal blend + the constrained neutral target book. | src:0 · tests:0 · research:0 · scripts:0 | FastAPI router included in `web/app.py`(`/api/reports`) |
| `quant.web.routers.factor_catalog` | 70 | entry | Factor-catalog endpoint — the unified factor library (quant.alpha.catalog), offline. | src:0 · tests:1 · research:0 · scripts:0 | FastAPI router included in `web/app.py`(`/api/reports`) |
| `quant.web.routers.insights` | 74 | entry | Scout 洞见端点 — 分档洞见 + 编码在模块里的方法论本体,离线只读。 | src:0 · tests:1 · research:0 · scripts:0 | FastAPI router included in `web/app.py`(`/api/reports`) |
| `quant.web.routers.macro` | 46 | entry | Macro report endpoint — catalog choices + the selected-series panel + term spread. | src:0 · tests:0 · research:0 · scripts:0 | FastAPI router included in `web/app.py`(`/api/reports`) |
| `quant.web.routers.market` | 84 | entry | 行情回测与数据健康 endpoints — SMA-crossover backtest + store-wide health audit. | src:0 · tests:0 · research:0 · scripts:0 | FastAPI router included in `web/app.py`(`/api/reports`) |
| `quant.web.routers.pages` | 87 | entry | 研究结论 (findings) + 更新日志 (changelog) endpoints. | src:0 · tests:1 · research:0 · scripts:0 | FastAPI router included in `web/app.py`(`/api/reports`) |
| `quant.web.routers.reports` | 89 | entry | Report endpoints — call the reporting module, serialize, return the typed schema. | src:0 · tests:0 · research:0 · scripts:0 | FastAPI router included in `web/app.py`(`/api/reports`) |
| `quant.web.routers.research_os` | 167 | entry | 研究 OS 漏斗投影 — triage 深度 / jungle·queue 最近跑 / promote 计数。 | src:0 · tests:1 · research:0 · scripts:0 | FastAPI router included in `web/app.py`(`/api/reports`) |
| `quant.web.routers.scoreboard` | 102 | entry | Scoreboard endpoint — stack-segmented ledger (alpha/overlay/book) + staged report + vault. | src:0 · tests:1 · research:0 · scripts:0 | FastAPI router included in `web/app.py`(`/api/reports`) |
| `quant.web.routers.warehouse` | 30 | entry | 数据仓库状态 endpoint — 契约 x 可达性 x 库存 x 新鲜度,一份实时对账的机器 JSON。 | src:0 · tests:0 · research:0 · scripts:0 | FastAPI router included in `web/app.py`(`/api/reports`) |
| `quant.web.schemas` | 321 | tool | Typed wire contract for the web reports — source of the OpenAPI schema. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.web.serialize` | 65 | tool | Turn ``quant.reports`` DataFrame outputs into chart-ready JSON. | src:0 · tests:1 · research:0 · scripts:0 | — |

**`quant.scout`** —— 洞见采集 → triage → bd

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.scout` | 75 | tool | quant.scout — real-time strategy idea sourcing. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.scout.agent` | 141 | wired | Scheduled scout triage agent: triage-queue → rubric → apply_verdict. | src:1 · tests:2 · research:0 · scripts:0 | runtime caller: scheduler |
| `quant.scout.backlog` | 98 | wired | Scout → beads ticket 落账通道。 | src:1 · tests:1 · research:0 · scripts:0 | runtime caller: scheduler |
| `quant.scout.commands` | 543 | entry | ``quant.scout``'s CLI surface — harvest / triage / insights / video (qs-e1nu.11). | src:0 · tests:0 · research:0 · scripts:0 | CLI entry (`quant.cli.COMMAND_MODULES`) |
| `quant.scout.douyin` | 175 | tool | 抖音内容 scout:Evil0ctal-style API 采集 + 本地 ASR 转写。 | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.scout.insights` | 396 | wired | Scout 洞见层 — 把「edge 在哪找」的方法论编码成分档,按日生成、归档、可检查。 | src:1 · tests:4 · research:0 · scripts:0 | — |
| `quant.scout.models` | 128 | tool | Typed records returned by the scout sources. | src:0 · tests:9 · research:0 · scripts:0 | — |
| `quant.scout.rubric` | 207 | wired | Deterministic scout triage rubric — testable judgment core (ADR-0005 / G2.3). | src:1 · tests:2 · research:0 · scripts:0 | runtime caller: scheduler |
| `quant.scout.social` | 232 | tool | 社媒帖子 scout:小红书笔记 + X(Twitter)推文的免登录抓取。 | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.scout.sources` | 301 | tool | Real-time idea-sourcing fetchers for the strategy scout. | src:0 · tests:5 · research:0 · scripts:0 | — |
| `quant.scout.triage` | 433 | wired | Scout 想法漏斗:raw idea 事件日志 → AI-agent 复审 → 带优先级 ticket / reject 归档。 | src:1 · tests:5 · research:0 · scripts:0 | — |
| `quant.scout.video` | 285 | tool | YouTube video-content scout: channel listings, search, and transcripts. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.scout.video_pipeline` | 182 | tool | 视频 scout 的 cron 友好自动入口(采集①→分档②→归档,一次调用跑完)。 | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.scout.video_store` | 198 | tool | 视频元数据目录库(catalog)+ 转录归档 + 断点续采。 | src:0 · tests:2 · research:0 · scripts:0 | — |

**`quant.review`** —— Cloud Review 闭环

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.review` | 33 | tool | Cloud Review Loop — PR 评审回流到任意 coding agent 的入口。 | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.review.__main__` | 220 | tool | CLI:``python -m quant.review <cmd>``. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.review.bd_cli` | 53 | tool | Minimal bd CLI helpers owned by ``quant.review`` (stdlib only). | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.review.check_guard` | 213 | tool | Expected-check-appeared guard (qs-cdk7 item 4). | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.review.commands` | 153 | entry | ``quant.review``'s CLI surface — the Cloud Review Loop entries (qs-e1nu.11). | src:0 · tests:0 · research:0 · scripts:0 | CLI entry (`quant.cli.COMMAND_MODULES`) |
| `quant.review.coord` | 81 | tool | File review findings as beads tickets for cross-platform agent pickup. | src:0 · tests:1 · research:0 · scripts:0 | — |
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
| `quant.scheduler.commands` | 106 | entry | ``quant.scheduler``'s CLI surface — the jungle autoloop cron entry (qs-e1nu.11). | src:0 · tests:0 · research:0 · scripts:0 | CLI entry (`quant.cli.COMMAND_MODULES`) |
| `quant.scheduler.flows` | 0 | tool | — | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.scheduler.flows.alpha_queue` | 52 | tool | Alpha-queue Prefect flow — observable wrap over ``run_queue`` (qs-1xb). | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.scheduler.flows.daily` | 1542 | tool | Daily pipeline: BookSpec weights → LiveEngine.tick + health/reconcile/decay patrol. | src:0 · tests:9 · research:1 · scripts:0 | — |
| `quant.scheduler.flows.jungle_autoloop` | 95 | tool | Jungle autoloop cron entry — propose → run_queue → mutate (qs-1yp.4 / G2.2). | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.scheduler.flows.triage` | 105 | tool | Prefect scout-triage flow: cron/Prefect consumes triage-queue → verdict → apply. | src:0 · tests:1 · research:0 · scripts:0 | — |

### 旁路 / 专项轴

**`quant.app`** —— Streamlit legacy dashboard(降级备份,主力已转 web/)

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.app` | 0 | tool | — | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.app.dashboard` | 422 | tool | Streamlit research console — every major capability of the framework on one page. | src:0 · tests:0 · research:0 · scripts:0 | — |

**`quant.cli`** —— quant 统一 CLI 入口(RegistryGroup 按需 import 各包 commands)

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.cli` | 93 | entry | quant — unified CLI entry point. | src:0 · tests:14 · research:0 · scripts:0 | CLI entry (`pyproject.toml [project.scripts]` / `quant.cli:main`) |

**`quant.config_markets`** —— market_config() —— config/markets/*.yaml 市场规则读取

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.config_markets` | 288 | kernel | Canonical ladder name for a config token, or raise. The one parser. | src:2 · tests:2 · research:0 · scripts:0 | — |

**`quant.docsgov`** —— 文档治理机器闸:refs/inventory/freshness/impact/changelog/preamble + 模块图/模块地图生成器

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.docsgov` | 21 | tool | docsgov — 文档治理的机器闸,4 层 CI 执行机制. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.docsgov.__main__` | 205 | entry | CLI:``python -m quant.docsgov <check>``. | src:0 · tests:0 · research:0 · scripts:0 | hook entry (`python -m quant.docsgov` in `.github/workflows/docs.yml`) |
| `quant.docsgov.changelog` | 182 | tool | changelog — 代码改动 → changelog 碎片的硬闸(qs-t2s2:towncrier 式碎片目录). | src:0 · tests:1 · research:0 · scripts:1 | — |
| `quant.docsgov.freshness` | 194 | tool | freshness — 现状页 review 时限闸(注册表 + inventory 默认值). | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.docsgov.ideas` | 86 | tool | ideas — 「每个 ledger family 一篇讲解页」硬闸. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.docsgov.impact` | 75 | tool | impact — code-change → doc-change 影响闸. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.docsgov.inventory` | 105 | tool | inventory — 文档清单与 ownership 元数据闸. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.docsgov.module_graph` | 190 | tool | AST import graph → mermaid for ``docs/architecture/module-graph.md`` (qs-80r). | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.docsgov.module_map` | 623 | tool | AST module map — "what is each module for, who still calls it" (qs-6yyk.27). | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.docsgov.narrative` | 89 | tool | narrative — changelog / research-log 叙述性软提醒(advisory,绝不硬闸). | src:0 · tests:0 · research:0 · scripts:1 | — |
| `quant.docsgov.preamble` | 201 | tool | preamble — changelog 前言完整性 + docs 冲突标记 + skip-ci 泄漏硬闸(qs-4dk). | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.docsgov.refs` | 196 | tool | refs — 反引号引用存在性硬闸(docsgov 的确定性 drift 检测核心). | src:0 · tests:1 · research:0 · scripts:0 | — |

**`quant.factortiming`** —— 高维因子择时(复现 Lehnherr, Mehta & Nagel 2025)

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.factortiming` | 66 | tool | High-dimensional factor timing — reproduction of Lehnherr, Mehta & Nagel (2025). | src:0 · tests:0 · research:1 · scripts:0 | — |
| `quant.factortiming.allweather` | 301 | tool | All-weather factor-timing tool: one standardized store → one pooled timed book. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.factortiming.commands` | 125 | entry | ``quant.factortiming``'s CLI surface — the all-weather timed book (qs-e1nu.11). | src:0 · tests:0 · research:0 · scripts:0 | CLI entry (`quant.cli.COMMAND_MODULES`) |
| `quant.factortiming.managed` | 108 | tool | Managed (factor-timing) portfolio construction — the paper's key reframing. | src:0 · tests:2 · research:3 · scripts:0 | — |
| `quant.factortiming.predictors` | 67 | tool | Causal predictor panels for factor timing. | src:0 · tests:1 · research:2 · scripts:0 | — |
| `quant.factortiming.shrinkage` | 116 | tool | The three-layer shrinkage of Lehnherr, Mehta & Nagel (2025). | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.factortiming.timing` | 207 | tool | Expanding-window out-of-sample harness for high-dimensional factor timing. | src:0 · tests:2 · research:3 · scripts:0 | — |

**`quant.notify`** —— 通知 fan-out(freqtrade rpc/webhook 对标)

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.notify` | 215 | wired | Notifications — fan-out alerting, freqtrade's ``rpc`` / webhook subsystem analog. | src:7 · tests:7 · research:1 · scripts:0 | runtime caller: scheduler |

**`quant.probes`** —— 缺陷主张必须携带可执行探针(ADR-0012)机制层

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.probes` | 341 | entry | 缺陷主张必须携带可执行的证伪探针 —— 仓库级机制(ADR-0012)。 | src:0 · tests:3 · research:0 · scripts:0 | hook entry (`python -m quant.probes` in `.githooks/pre-push`) |

**`quant`** —— 顶层包初始化 —— re-export 面,无实质职责

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant` | 3 | tool | quant — multi-market quant platform (US equities + crypto, extensible). | src:0 · tests:0 · research:0 · scripts:0 | — |

**`quant.sentiment`** —— 情绪序列的纯因果变换(sentiment factorization)

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.sentiment` | 7 | tool | Sentiment factorization - pure, strictly-causal transforms on sentiment series. | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.sentiment.indicators` | 119 | tool | Sentiment indicators - pure, strictly-causal functions on aligned pandas Series. | src:0 · tests:1 · research:1 · scripts:0 | — |

**`quant.sit`** —— SIT —— Signature-Informed Transformer 资产配置复现(复现评估)

| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |
|---|---|---|---|---|---|
| `quant.sit` | 47 | tool | SIT — Signature-Informed Transformer for asset allocation (reproduction). | src:0 · tests:0 · research:0 · scripts:0 | — |
| `quant.sit.backtest` | 142 | tool | The paper's evaluation protocol, ported from the official ``exp_main.eval``. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.sit.dataset` | 231 | tool | Sample construction for SIT — rolling signature windows over a close panel. | src:0 · tests:2 · research:1 · scripts:0 | — |
| `quant.sit.loss` | 38 | tool | Decision-focused CVaR loss — the paper's end-to-end training objective. | src:0 · tests:1 · research:0 · scripts:0 | — |
| `quant.sit.model` | 192 | tool | The Signature-Informed Transformer, ported from the official ``model/SIT.py``. | src:0 · tests:1 · research:1 · scripts:0 | — |
| `quant.sit.signature` | 64 | tool | Depth-2 path-signature window features, vectorised. | src:0 · tests:2 · research:0 · scripts:0 | — |
| `quant.sit.train` | 162 | tool | Training loop for SIT — a faithful port of the official ``exp/exp_main.py``. | src:0 · tests:0 · research:1 · scripts:0 | — |
<!-- AUTOGEN:MODULE_MAP:END -->
