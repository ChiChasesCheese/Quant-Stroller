# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

Everything runs through `uv` — no `pip install` or manual venv needed.

```bash
# One-time setup
uv sync --extra dev --extra backtest --extra app --extra nautilus   # add --extra ta for freqtrade-strategy ports

# Test / lint / type-check
uv run pytest                              # full suite (~3min, 1500+ tests)
uv run pytest tests/test_cli.py            # one file
uv run pytest tests/test_cli.py::test_backtest_end_to_end   # one test
uv run pytest -k "ingest"                  # keyword filter
uv run ruff check .
uv run ruff format .                       # autoformat (ruff is the formatter too)
uv run mypy src                            # strict mode

# CLI
uv run quant ingest -s us.stock.AAPL --start 2020-01-01
uv run quant ingest -s crypto.spot.BTC/USDT --start 2020-01-01 --exchange okx
uv run quant symbols
uv run quant backtest -s us.stock.AAPL --fast 20 --slow 50   # NautilusEngine 默认([nautilus] extra)
uv run quant show -s us.stock.AAPL -n 20
uv run quant scoreboard                    # honest research record from the experiment ledger
uv run quant factor-report --fit gls       # Citadel risk layer (F1-F5): risk model + attribution + capacity/decay + transient
uv run quant factor-report --ensemble      # + F2 blend (mom+reversal) and the optimizer's neutral target book

# Data: bars baseline = gitignored cache filled from EODHD (the ONLY bars source; needs EODHD_API_KEY)
# in code: ensure_remote_baseline()  # quant.data.provision — incremental over config/baseline_universe.yaml
# in code: load_bars(sym, start, end, store=CsvBarStore()) reads .baseline_cache/ first, fetches only the gap
# in code: audit_bars(df, symbol=sym).raise_if_failed()   # gate on a data-quality FAIL
uv run pytest -m baseline_data                       # the marked e2e tests provision the cache themselves

# Macro data layer (yield curve / VIX / DXY / credit, + cross-market refs)
uv run quant macro                                   # list catalog + committed coverage
uv run quant macro-ingest -s UST10Y --start 2004-01-01
uv run python -m scripts.seed_macro_data             # refresh market_data/macro/ baseline
# in code: macro_panel(["UST10Y","UST3M","VIX"], start, end, store=MacroStore(root="market_data/macro"))

# Intraday bars (1m/5m/1h via EODHD /api/intraday -> local gitignored parquet)
uv run quant ingest -s crypto.spot.BTC/USDT -t 1m --start 2026-06-24   # routes to IntradayStore
uv run quant ingest -s us.stock.AAPL -t 1m --start 2026-06-24
# 1m depth ~120d (forward-accumulate / use 5m/1h for deeper); intraday is NOT committed to git

# Apps — the React web console (below) is the primary research UI. The Streamlit dashboard
# (`quant.app.dashboard`) is a legacy/offline fallback exposing the same seven report tabs
# (行情与回测/因子风险实验室/信号集成优化器/研究记分板/宏观层/研究结论/更新日志), both reading
# the TESTED reporting module quant.reports
uv run streamlit run src/quant/app/dashboard.py       # legacy fallback
uv run python -m quant.scheduler.flows.daily

# Web console — FastAPI backend + React frontend, offline on the local baseline cache.
# 报表(全部 Streamlit tab 已迁移): 行情回测与数据健康/因子风险实验室/信号集成优化器/
# 研究记分板(按 stack 分段)/宏观层/研究结论/更新日志 + 数据工作台(Perspective)/K线 + 架构页
uv sync --extra web
uv run uvicorn quant.web.app:app --port 8000        # backend at :8000, /api/reports/* + /api/data/* + /api/docs
cd frontend && npm install && npm run dev            # frontend at :5173 (proxies /api -> :8000)
./scripts/gen_web_types.sh                           # regenerate frontend TS types from OpenAPI (CI drift check)
./scripts/fornax_web                                 # deploy to fornax; access via ssh -L 8000:localhost:8000 chi-chenheng

# Real-time strategy idea sourcing (arXiv q-fin + GitHub activity)
uv run quant scout --json                      # both sources, JSON for parsing
uv run quant scout --source arxiv --arxiv-max 20
uv run quant scout --source github --github-query "betting against beta"
uv run quant insights                          # 六档分类归档 research/insights(arXiv live + GitHub live)
# 云会话里 GitHub 源恒空 = token 作用域问题,非 API key:GITHUB_TOKEN 是 App 集成的 proxy 占位符,
# 被绑定到授权仓库,发到全局 /search 端点 403。api.github.com 本就在 Trusted allowlist 里。
# 首选修法(持久,cron+交互都通):给环境设真实最小权限 PAT(只读/public)到 GH_TOKEN 环境变量
#   (要 gh CLI 就 setup script `apt install -y gh`;纯 quant insights 不需要 gh,只要这个 env 变量)。
#   _github_token() 优先 GH_TOKEN 再 GITHUB_TOKEN、忽略 proxy- 占位符。注意:无 secrets store,env 对
#   能编辑环境者可见 → 用最小权限 token。
# 兜底(没 PAT):交互云会话用 MCP search_repositories 全站搜索→落盘→桥接:
uv run quant insights --github-json gh.json    # arXiv 仍 live;GitHub 从预取 JSON 桥接(MCP/gh/真实 PAT 均可)

# Video-content scout (YouTube; [video] extra: yt-dlp metadata-only + youtube-transcript-api)
uv sync --extra video
uv run quant scout-video --channel @QuantPy --json     # full channel listing (no media download)
uv run quant scout-video --query "walk forward optimization" --limit 10
uv run quant scout-video --transcript VIDEO_ID          # subtitle/CC full text
uv run quant video-insights                             # cron 友好自动入口:刷新目录频道→元数据分档→归档 research/insights(origin=auto:video)
uv run quant video-insights --channel quantpy=@QuantPy  # 只采子集/加新频道;缺省=目录里所有已知频道
# pipeline 采集→分档→蒸馏→落地(experiment / backlog / insight)见 research/video_scout/README.md
# 步骤①②(采集+元数据粗筛)= quant video-insights 单入口(视频版的 quant insights);③蒸馏④落地仍是 agent 的活

# qlib alpha lab — ISOLATED env (qlib_lab/ has its own pyproject + uv.lock; the main
# env never installs pyqlib). qlib proposes factors at scale, our gates dispose.
cd qlib_lab && uv sync --extra dev             # separate venv; quant installed editable
uv run pytest                                  # lab suite (synthetic bundles, no network)
uv run qlab stage-baseline --staging .staging/us_dev                      # bars -> staging CSVs
uv run qlab dump --csv-dir .staging/us_dev --qlib-dir .qlib_data/us_dev   # -> qlib .bin bundle
uv run qlab mine --recipe configs/us_dev25_demo.yaml --qlib-dir .qlib_data/us_dev
uv run qlab list                               # mined factors now in the vault
# fornax: scripts/fornax_qlib_setup (one-shot env+roots), then scripts/fornax-qlab '<cmd>'
```

`quant scout` (module `quant.scout`, also importable: `from quant.scout import scout, arxiv_recent, github_search`) fetches **live** research/repo activity on demand — use it to pull fresh topic ideas instead of guessing from a static menu. It hits `export.arxiv.org` / `api.github.com`; in a network-restricted sandbox (allowlist = `raw.githubusercontent.com` only) it raises `ScoutNetworkError` naming the host to allowlist, and `scout()` degrades gracefully (empty list for the unreachable source). The third source is **video** (`quant.scout.video`, `[video]` extra): `channel_videos`/`search_videos` (yt-dlp flat extraction, metadata only) + `video_transcript` (subtitle/CC text); `insights.video_digest` triages titles into the same six-tier store (origin=`auto:video`), and `quant.scout.backlog.append_backlog_entry` is the idempotent "missing data/feature → research/backlog/<module>.md" exit — the full harvest→digest→distill→route loop is documented in `research/video_scout/README.md` (five seed channels archived under `research/video_scout/data/`; Douyin feasibility: `douyin-feasibility.md`, verdict = Evil0ctal API + FunASR, 2-4 person-days).

Default crypto exchange is **okx** (Binance blocks US IPs with HTTP 451; Kraken has non-standard symbols). Override per-call with `--exchange`.

**qlib alpha lab (`qlib_lab/`) + research-artifact vault (`quant.vault`):** the lab is a *separate uv project* (own lockfile) so pyqlib's heavy deps (mlflow/gym/cvxpy/pymongo) never touch the main env; coupling is one-way (lab imports `quant` editable; `src/quant` has zero qlib imports — removal = delete `qlib_lab/` + the `qlib-lab` CI job + the `alpha_lab:` yaml block). A mining *recipe* (yaml: instruments/span/expressions/label/threshold) is the automation unit; survivors persist through `quant.vault` — the unified factor/strategy/book store (`<root>/{factors,strategies,books}/<id>/` parquet+meta.json, root = `QUANT_ARTIFACTS_DIR`, default `<repo>/artifacts` gitignored, fornax `~/workspace/zc/quant/artifacts`) — then re-enter the main funnel via `vault.load_factor_panel(id)` → `run_experiment` gates → ledger → `promote`. The vault complements (not replaces) the experiment ledger: ledger = gate verdicts, vault = the objects (factor values / equity curves). Data contract: staging CSV `date,open,high,low,close,volume,factor` with adjusted prices and `factor=1.0`. Verified pyqlib 0.9.7 runs on py3.11+numpy2.4+pandas2.3; `dump_bin` is vendored (wheel doesn't ship it); MLflow 3.x needs `MLFLOW_ALLOW_FILE_STORE=true` (CI + fornax scripts preset it). Spec: `docs/superpowers/specs/2026-07-04-qlib-alpha-lab-design.md`.

## Architecture

The repo is a thin glue layer over mainstream libraries (yfinance, ccxt, alpaca-py, NautilusTrader, DuckDB, Prefect, FastAPI, React, Streamlit [legacy]). Everything hinges on **four ABCs**; swapping an implementation never touches upper layers.

### The four extension points

| ABC | File | Role | Replace to add... |
|---|---|---|---|
| `DataSource` | `data/base.py` | `fetch_bars(symbol, start, end, timeframe) -> DataFrame` with columns `[ts, open, high, low, close, volume]`, UTC-sorted | A new data vendor (Polygon, Tushare) |
| `Factor` | `alpha/base.py` | Compute one column from a bars DataFrame | New alpha signal |
| `Strategy` | `strategy/base.py` | Engine-agnostic: emits entry/exit signals from bars | New trading logic |
| `BaseBroker` | `broker/base.py` | `submit / cancel / positions / account` | A new venue (IBKR, DEX) |

### Symbol is the universal key

`Symbol(market, kind, code)` parses from `<market>.<kind>.<code>` strings: `us.stock.AAPL`, `crypto.spot.BTC/USDT`. Every layer keys off the market prefix — `BrokerRouter.for_symbol()` dispatches to the right broker via each broker's `supported_markets` tuple; `ingest.default_source_for()` picks the right DataSource.

### Layer flow

```
CLI / Web console (React+FastAPI) / Streamlit (legacy) / Prefect flow
      │
      ▼
Strategy ──uses──> Factor ──reads──> DataSource ──writes──> DuckDBStore
      │                                                           │
      │                                              Backtest engines read from here
      ▼
BrokerRouter ──routes by symbol.market──> PaperBroker / AlpacaBroker / CCXTBroker
      ▲
RiskManager (blacklist, gross exposure ceiling on BUY only)
```

Backtest engines: two canonical ones behind the `BacktestEngine` seam (pick via `quant.backtest.engine_for`): **`VectorEngine`** (vectorized purged/embargo research engine, home of the gates; `session_aware=True` for intraday) and **`NautilusEngine`** (NautilusTrader event-driven, execution-realistic e2e/fidelity; `[nautilus]` extra). Both return a `BacktestResult` with `.equity` and `.summary()` (sharpe / sortino / max_drawdown / cagr / total_return / calmar). A third, **`BookNautilusEngine`** (`backtest/book_engine.py`, 2026-07-10), runs an ENTIRE (date × code) weight panel through one Nautilus backtest — shared $0.5M MARGIN account, live-NAV sizing, board-lot rounding, limit-locked-day order suppression, fills/skipped/constraints audit — called via `quant.experiment.book_e2e`, not the `engine_for` seam. See the "Two backtest gates" note below.

### Config is file-driven, not code-driven

- `Settings` (`src/quant/config.py`) — pydantic-settings, loads from `.env`. Env vars: `ALPACA_*`, `BINANCE_*`, `OKX_*`, `QUANT_DATA_DIR`, `QUANT_DUCKDB_PATH`, `QUANT_LOG_LEVEL`. **`settings()` is `lru_cached`** — tests that `monkeypatch.setenv` must call `settings.cache_clear()` afterward. See `tests/test_cli.py` for the pattern.
- `config/base.yaml` — cross-cutting defaults.
- `config/markets/<market>.yaml` — per-market calendar, session, fees, tick size. `market_config("us.stock")` reads `us_stock.yaml` (the `.` → `_` substitution means a `crypto.spot` market file must be named `crypto_spot.yaml`).

Adding a new market = add a yaml file + a `Symbol` prefix. No code change in Strategy/Alpha/Backtest.

### Storage & data access

`DuckDBStore` is the canonical local store (bars keyed by `(market, kind, code, timeframe, ts)`); `CsvBarStore` is the append-only CSV backend (default root = the gitignored baseline cache via `quant.data.provision`); `ParquetStore` is an optional binary archive (`--parquet` to `quant ingest`). All three satisfy the `BarStore` protocol (`storage/base.py`: `coverage` / `read_bars` / `write_bars`). Redis is an optional dep for future real-time caching, not yet wired.

**`load_bars(symbol, start, end, source=, store=)`** (`data/ingest.py`) is the cache-first entry point: it reads what the store already has and fetches only the missing head/tail gaps, so repeated backtests reuse persisted data instead of re-pulling. Default `store` is DuckDBStore; pass `CsvBarStore()` for the shared baseline cache.

**Bars baseline(2026-07-11 起远端唯一源,git 不再提交 bars)**:日线研究基线(~90 US equity/ETF,2004→present,真实上市日)住在 **gitignored 本地缓存** `.baseline_cache/`(`QUANT_DATA_CACHE` 可改),由 `quant.data.provision.ensure_remote_baseline()` 按 **`config/baseline_universe.yaml`**(篮子定义的唯一出处——扩篮子只改这个文件)从 EODHD(`EODHD_API_KEY`,`adjusted_close` = 拆股+分红全复权 total-return)增量供给;`end` 钉到周一 UTC,同周重跑零请求,CI 靠 actions/cache + 该快照做流量 bypass(`baseline-remote` job,secret 缺失时整体绿色 no-op)。`CsvBarStore()` 默认 root 即该缓存,所以 CLI/web/dashboard/research 脚本全部自动读写缓存、绝不写进 git。**为什么退役 committed bars**:快照会漂移和污染——MO(2007/2008 spinoff 幻影亏损,曾修复)之后,迁移对账又抓到 RTX 2020-04-03 分拆日 ~6.2% 幻影亏损(Yahoo 侧未复权;EODHD 分拆正确),且旧基线只复权拆股不复权分红(除息日把分红记成假下跌)。`market_data/` 仍保留**非 bars** 的小型慢变层:`macro/`、`reference/`(PIT 成分股 + cost_profiles)、`sentiment/`(见 `market_data/README.md`)。Never commit parquet/duckdb(binary doesn't delta-compress in git);intraday goes to R2(see `research/backlog/data.md`)。

**`us.stock` sources:** `YFinanceSource` (yfinance lib) and `YahooChartSource` (hits the Yahoo v8 chart endpoint directly over `requests` — no yfinance 429s; daily ts floored to UTC midnight so it keys identically to YFinanceSource). `CCXTSource` for crypto. **`cn.stock` source:** `CNStockSource` (`data/sources/cn_stock_src.py`) reads the fornax jqdata parquet (`$CN_DATASET` / `~/dataset/cn_stock/daily/price/<code>.parquet`, 5511 names 2005→2026) — **corporate-action-adjusted total-return close via `pre_close`** (`factor` is 1.0 here, a no-op, so `close/pre_close-1` is the true return — using raw `close.pct_change()` books ex-div gaps as crashes and poisons vol factors), `paused` days dropped, exchange-suffixed filenames (`000001.XSHE`) resolved; daily-only, runs on fornax where the data lives. Combine with `MarketStructure.from_market("cn.stock")` for no-short/price-limit/T+1.

**数据源报告(引入新 source 前必读):** `src/quant/data/DATA_SOURCES_REPORT.html` — EODHD 订阅逐端点实测边界(退市股全历史 + spinoff 正确复权**已在当前 $29.99 档**,MO 类污染的独立对账源;fundamentals/earnings/news 需升档)、缺口→策略线地图、fornax L0 归档(`scripts/eodhd_archive.py` → `~/workspace/zc/data_lake`)、以及 raw(L0)→canonical bars(L1)→research panel(L2) 分层约定与新 source 检查单。

**Cross-sectional research is market-agnostic via `UniversePanel`** (`data/panel.py`): a `(close, members)` Protocol both `quant.data.cn_ashare.cn_panel("hs300+zz500")` (CN) and `quant.data.panel.sp500_panel(...)` (US, wraps `sp500_close_panel`) satisfy — adjusted, survivorship-free, PIT-masked. A factor in `quant.alpha.cross_section` (e.g. `low_vol_long`) is written once against that close and runs on either market; the per-market dirty work (jqdata pre_close vs Yahoo, different index files, pubDate-aligned fundamentals) stays in the panel builder. `cn_ashare.CnPanel` also exposes `.fundamental(field)` (pubDate-aligned, no lookahead) and `.valuation(field)`.

**Audit before backtesting:** `quant.data.quality.audit_bars(df, symbol=...)` / `audit_universe(frames)` return a structured pass/warn/fail report (schema, OHLC sanity, sample-size / min-detectable-Sharpe, calendar gaps, staleness, outliers, truncated-source & regime coverage, survivorship). A FAIL means the data is unusable — much apparent alpha is really a data artifact.

**Survivorship-free universe for cross-sectional equity:** `quant.data.universe.SP500Universe` answers "who was in the S&P 500 on date X" from the committed point-in-time constituents file (`market_data/reference/sp500_constituents.csv`, including names later dropped/bankrupt). `sp500_close_panel(start, end, ...)` builds a PIT-masked close panel — non-member cells are NaN'd, so a strategy holds only true members and liquidates on index exit. **Use this, not today's index list, for any cross-sectional equity factor** (BAB / residual momentum / 52w-high) — picking from current members applied to the past is survivorship bias. Member price data is fetched on demand via `load_bars` (not committed — ~1200 names is large; bulk archive belongs in R2); purged bankruptcies (e.g. LEH) return empty and are reported as `missing`, handled with a conservative exit mark.

**Macro data layer (regime / position sizing):** `quant.data.macro` is a source-agnostic family for *macro level series* — the cleanest time series in the repo: `(series_id, date) -> value`. `MacroSource` adapters: `EODHDMacroSource` (live, paid key in `EODHD_API_KEY`) and `YahooMacroSource` (free), wired as `CompositeMacroSource(eodhd, yahoo)` (primary then per-series fallback). `load_macro` / `macro_panel` are cache-first over a git-friendly `MacroStore` (CSV under `market_data/macro/`, committed 2004→present: yield curve `UST3M/2Y/5Y/10Y/30Y`, `VIX`, `DXY`, `HYG`/`LQD`, cross-market refs `SPX/EEM/EURUSD/BTC`). The canonical-id→vendor-symbol map (with per-vendor scaling, e.g. `^TNX` is yield×10) lives in `catalog.py`. `EODHDIndicatorSource` is a **paved stub** for GDP/unemployment/economic-calendar — those endpoints 403 on the current plan and raise `MacroAccessError`; flipping them on later is a one-line change. Derived signals live in `quant.macro.indicators` (term_spread, VRP, credit proxy, `macro_risk_state` — all strictly causal, reusable as model features) and `quant.macro.overlay.MacroRegimeOverlay` (a `construct=`-compatible position de-risk). **Key finding (`research/macro_indicators.md`): the macro state is a cross-market *volatility* law, not an equity return-timing signal — use it for sizing, not bull/bear timing.**

**Intraday bars (Phase 1 of the 1min capability):** `EODHDIntradaySource` (`data/sources/eodhd_intraday_src.py`) fetches 1m/5m/1h off EODHD's `/api/intraday` (chunked windows; 1m depth ~120 days), and `IntradayStore` (`data/storage/intraday_store.py`) persists them as partitioned parquet under `data/intraday/` — **gitignored**, so intraday is local-only / forward-accumulated, *not* inherited across sessions (like the daily `.baseline_cache/`, forward-accumulated locally; the BACKLOG "intraday → R2" plan; a future `R2ParquetStore` swaps in behind the same `BarStore` protocol). `is_intraday(timeframe)` routes `quant ingest -t 1m` to this path; daily stays on the EOD/Yahoo + `CsvBarStore` path. `core/clock.py` adds `bars_per_year` / `session_mask` for intraday annualization and overnight-gap masking. See `docs/superpowers/specs/2026-06-28-intraday-data-layer-design.md`.

**Intraday backtest + slippage (Phase 2):** run 1m through the *gated* pipeline with `run_experiment(engine=VectorEngine(session_aware=True), fee_bps=intraday_cost_bps(bundle), periods_per_year=bars_per_year(cal, tf))`. `VectorEngine(session_aware=True)`'s `session_returns` (`backtest/engine.py`) zeroes any return whose bar gap exceeds 1.5× the modal interval — so it never books an overnight/weekend jump (market-agnostic: a no-op for 24/7 crypto, masks the gap for equity RTH). `intraday_cost_bps` (`backtest/slippage.py`) reuses `costs.py` (Corwin-Schultz half-spread + sqrt impact) at bar scale with a floor. `NautilusEngine(prob_slippage=...)` is the event-driven fill cross-check, and `NautilusEngine(commission_bps=...)` pins the per-fill fee to your venue (default = instrument-native ~10bps; also `quant backtest --commission-bps`) so the two gates can share an identical cost basis. Smoke: `research/intraday_smoke_e2e.py` (live, not committed). Spec: `docs/superpowers/specs/2026-06-28-intraday-backtest-slippage-design.md`. **NOTE `backtest.engine` now imports `purged_embargo_split` lazily inside `oos_returns`** to stay standalone-importable (was an order-dependent circular import). (日内 alpha 选题/进展是 backlog 的职责,见 `research/backlog/strategy-research.md` —— 本文件只记已落地的能力,不记 TODO。)

**Freqtrade-style strategies (signal + exit management):** our `Strategy` only emitted entry/exit *events*; to port a freqtrade strategy faithfully you also need its **exit management** (the `minimal_roi` time-decaying take-profit, `stoploss`, `trailing_stop`). `quant.strategy.exits.ExitPolicy` + `simulate_exits` is that as a pure, causal event-loop simulator (first-trigger-wins: stop→roi→trailing→signal; entry fills next-bar-open, stop/roi/trailing fill intrabar). `backtest.exit_backtest.backtest_with_exits` turns it into an equity + freqtrade-flavored stats; `run_universe` runs the same policy *independently per symbol* (freqtrade's pairlist model). Indicators come from the optional **`[ta]` extra** (TA-Lib + freqtrade's `technical`; needs `brew install ta-lib`) — don't reimplement; strategies `import talib`/`technical.indicators`. Proof: `research/ichiV1_port.py` ports freqtrade's ichiV1 verbatim (Ichimoku/EMA/HA + its ROI/stop) and backtests it on crypto 5m. Spec: `docs/superpowers/specs/2026-06-28-freqtrade-parity-slice-design.md`. Daily/overnight P&L is already captured by `VectorEngine` (close-to-close) — the gap-mask is only for flat-overnight intraday strategies; A-share T+1/price-limits/no-short landed as `MarketStructure` (see Conventions below). US extended-hours sessions remain a backlog item (`research/backlog/experiment.md`).

**Two backtest gates (`true AND true`):** the engines split by job, not redundancy. The **vectorized research engine** (`VectorEngine` + `run_experiment` gates) answers *is the edge statistically real* (purged-CV / DSR / PBO) — no other lib does this, it's our differentiator. `backtest.nautilus_engine.NautilusEngine` (optional **`[nautilus]` extra**, NautilusTrader) answers *does it survive realistic execution* (real fills/slippage/commissions); it runs our `Strategy`'s precomputed signal through Nautilus's matching engine and reconstructs a per-bar MTM equity from the realistic fills. A strategy is "confirmed" only if it clears **both** gates — codified in `quant.experiment.promote([Candidate(...)])` (`confirmed = research AND execution`). **组合级(整书)执行闸是 `quant.experiment.book_e2e.book_e2e_check`**:整个权重面板一次过 `BookNautilusEngine`,输出整书 vs 向量书的年化 CAGR gap 一个数 + 审计三件套——它于 2026-07-10 彻底取代并删除了旧的抽样代理 `sampled_e2e`/`WeightReplayStrategy`(固定 $1M 不复利单腿重放会把记账约定差误报成执行 gap,动量书曾被误报 −711bps,整书真实 −32bps;数字冻结在 `research/book_e2e_framework_compare.json`)。A 股约束(lot=100/禁做空/±10%/T+1)经 `config/markets/cn_stock.yaml` 在整书事件层真实生效。 Nautilus has **no** purged-CV/DSR/PBO — that stays ours. Pick via `quant.backtest.engine_for("research"|"e2e")`; NautilusEngine maps `us.stock`/`fx.spot`/`crypto.spot` symbols to instruments. 旧引擎(VBT/BT/Grid/Portfolio/IntradaySession)均已退役,`vectorbt`/`backtrader` 依赖已删;`quant backtest` 与 dashboard 默认 NautilusEngine(缺 extra 时报安装指引)。Specs: `nautilus-engine-design.md`, `engine-consolidation-design.md`.

### Tests as the spec for glue behavior

The 1500+ tests under `tests/` are intentionally the source of truth for every adapter's contract — including column order, tz-awareness, dedup on pagination overlap, unsupported-market rejection, and sell-side bypass of the exposure check. When changing an adapter, read its test first; when adding one, mirror an existing test file.

Network is never hit in tests: yfinance and ccxt are patched via `unittest.mock`; Alpaca adapter tests use the constructor without touching the network.

## 资金规模约束(propshop)

本项目是自营 propshop,资金量 **< $0.5M USD**。策略筛选优先"小资金有效"的 alpha(微盘/月频/冷门横截面——如 zz1000 微盘 sleeve);**capacity (F4) 的输出当上界报告用,不作淘汰依据**;市场冲击和大盘 alpha 稀释可适当忽略。两个**不能**因资金小而放宽:① 成本模型(点差/印花税/佣金照付全额,`cost_profile` 三档仍是硬约束);② 最小交易粒度(A 股 100 股/手,$0.5M 摊到百只微盘上单票手数粒度会限制分散度——小资金特有约束,见 BACKLOG 部署线的"手数-aware 权重")。pod/book 层 3–5 个低相关方向即可,数量不是目标。

## Conventions that aren't obvious

- **规范术语的唯一出处是根目录 `CONTEXT.md`**(每词带 _Avoid_):策略维度说 **stack**(alpha/overlay/book,ledger 有此列、scoreboard 按层分组),"layer" 专指数据分层 L0/L1/L2;**一个研究方向只准一个 family 名**(别名会虚增记分板、漏记累计 N)。领域全景:`docs/concepts/domain-model.md`。
- **`research/` 结构标准见 `research/README.md`**(代码/数据/文档三区):数据区(ledger/insights/vault/种子 JSON)= 机器归档**可直推 main**(2026-07-09 用户裁定,幂等+rebase 重试+绝不 force-push);代码与文档走 PR。研究产物尽量落 main——每一铲都有归档。
- **Ruff is also the formatter** (not black). `uv run ruff format .` reformats; ruff's auto-formatting on long argument lists / imports is intentional — don't revert it.
- **mypy is strict** (`disallow_untyped_defs = true`). All public functions need annotations.
- **Don't hardcode market rules** (sessions, fees, calendars). Put them in `config/markets/*.yaml` and read via `market_config()`. *Structural* trading constraints (no-short, ±price-limit, T+1) live in the yaml `trading:` block and are applied causally by `quant.core.market_structure.MarketStructure` — pass `construct=MarketStructure.from_market("cn.stock").as_construct()` to `run_experiment` so A-share factors are gated *and* constrained (US is a no-op). See `docs/superpowers/specs/2026-06-29-market-structure-layer-design.md`. **Capability-awareness (freqtrade `can_short`-style, *sense it up front*):** pass `market="cn.stock"` to `run_experiment` and the `trade_mode` gate FAILs a signal that shorts where the market can't (a single-stock-short A-share L/S) — so an un-tradeable L/S headline can't slip through; you learn it before building, not after. `TradeMode` (long_only/long_short/short_only) + `MarketStructure.supports(mode)` are the config; `hedge_cols=[...]` exempts an index-futures hedge leg (a different, shortable market) from the single-stock check; `declared_mode=` cross-checks declared vs actually-traded direction. **Passing `market=` also auto-annualizes** the Sharpe by that market's real trading calendar (`quant.core.clock.daily_periods_per_year`: crypto 365 / FX 252 / A-share ≈243 / US ≈252) instead of a hard-coded 252 — an explicit `periods_per_year=` still wins. No `market=` ⇒ no-op (academic mode, 252), so existing experiments are unchanged. (The ledger is schema-tolerant via `union_by_name` so runs with/without the optional `trade_mode` gate coexist; `audit_bars` calendar-gap check now FAILs on >25% missing sessions, WARNs on >2%.)
- **`pandas < 2.x` is not supported**; `numpy` is now `>=1.26` (**numpy 2 unpinned** — the `<2.0` pin was only for the retired vectorbt/backtrader; the full suite + mypy + ruff are green on numpy 2.4, no deprecated-alias usage, nautilus/ta-lib/scipy all accept it).
- **Python 3.11+** for `datetime.UTC` and PEP 604 unions.

## 文档知识维护轮(doc-knowledge rounds)

把交流中产生的知识点归档进文档树、把候选 feature 写进 backlog 的专门流程。和**策略实验轮**正相反:实验分支带 parquet ledger / per-round note,故意**不**落 main;doc-knowledge 是 canonical 共享知识,**必须**落 main(`research/BACKLOG.md` 本身就是 main 上的跨轮记忆)。**文档站上线是手动的**,见下面的"文档站发布"一条 —— PR 合进 main ≠ 站点更新。

- **Concept + backlog split**:settled 知识点 → `docs/concepts/`(零基础)或 `docs/deep/`(深度),按 `docs/ideas/_template.md` 的精神(假设读者完全不懂金融、链已有页而非重复、woven with 本仓库真实实测数据);possible next-step features → `research/BACKLOG.md`(索引,2026-07-09 起按模块拆到 `research/backlog/`,先看 `research/backlog/README.md` 路由到对应模块文件;按"危机凸性 lead/卫星"等已有框架定位,标注数据瓶颈 + 验收标准 OOS Sharpe ≥ 0.5 net)。
- **登记**:新页加进 `mkdocs.yml` 的 nav(和对应 index 的阅读路径/表格)。
- **关卡**:`uv run --extra docs mkdocs build --strict` 必须过(站内链接零 broken;research 文件以代码路径形式引用,不作站内链接)。
- **流程(默认自动 merge,无需逐次确认)**:doc-knowledge PR **只动 `docs/` + `research/BACKLOG.md` + `research/backlog/**`**(绝不碰 `src/`/策略代码)→ strict 绿 → **rebase 到最新 main**(research routine 会 rebase/force-push main)→ 开 PR → **rebase 法 merge 进 main**(保持线性)。只动文档 + 不碰代码 = 基本永远 fast-forward、不和 research routine 冲突。
- **文档站发布是手动触发(2026-07-09,Cloudflare Workers build minutes 逼近月度 3000 上限后收紧)**:CF 项目 `quant-stroller-2-the-moon` 关掉了 non-production branches 自动构建,且 Build watch paths 只 include 根目录哨兵文件 `.cf-deploy-trigger` —— **doc-knowledge PR 合进 main 不会自动触发构建**(docs/、research/backlog/、mkdocs.yml 怎么改都不会)。这是刻意的:doc-knowledge round 本身推得很频繁,按路径过滤根本挡不住。要把站点更新到最新 main 内容,必须显式改 `.cf-deploy-trigger` 那一行(加时间戳/理由)再 push main —— **只在用户明确要求发布文档站时才这么做**,不要在常规 doc-knowledge PR 里顺手带上,也不要因为改了 docs/ 就自动去碰这个文件。

## 多 agent / 多 session 协作纪律(2026-07-04 实战教训)

一次三票并行实施撞了两票(累计 DSR 和 ERC 均被常驻 research routine 以等价实现抢先落 main),沉淀出的规矩:

- **开工前查在飞工作**:常驻 routine 和按需 fan-out 的 agent 在同一份 backlog 上赛跑(2026-07-09 起按模块拆到 `research/backlog/`,索引见 `research/BACKLOG.md`)。动手前 `git fetch` + `gh pr list` + 重读对应模块文件的条目最新状态;长任务给条目加「认领」尾注(claimed-by + 日期)。**合并任何分支前再查一次 main 有没有同功能实现**(grep 同名函数/同名测试)——撞了就关 superseded 或裁剪到只剩独有增量,绝不让同一功能两套 API 进 main。(撞车的意外收获:两份独立实现数字逐位一致可当交叉验证——但那是补偿,不是目标。)
- **票据实现用 TDD 垂直切片**:每个行为先写一个失败测试、亲眼看它红,再写最小实现看它绿,然后才下一个行为;测试名就是 spec(「波动 1:2 的不相关 pod 得到逆波动率权重」「值在发布日前可见即违规」),合成数据构造到无歧义,零网络零 mock(与「Tests as the spec」一节同旨)。禁止先把测试全写完再统一实现。
- **并行 fan-out 的前提是文件域不相交**:先划清每票要碰的文件再分发;每个 agent 一个隔离 worktree。会话额度中断后**用原 agent 续跑**(上下文和 worktree 都还在),不要重开新 agent 从头再来。
- **合并纪律(2026-07-07 用户裁定;2026-07-10 明确适用范围 + squash 要求)**:agent 可合并自己 session 产出/处理的 PR,方法是 **squash+merge**——前提是**先核实 CI 全部检查转绿(非 pending、非 fail)**、解完冲突、且按上条查过 main 无同功能实现。**边界:只合自己的——其他 session 的 PR 一律不碰**(由其发起 session 或人工处理)。**前台/后台(background job)session 同等适用**:后台 session 的通用准则里"绝不 push main / force-push / merge"约束的是**绕过 PR 直接改动 main**(未经审查路径的直推/强推/破坏性 reset),不包含"PR 已建好、CI 已验证通过后的合并动作"本身。docs-only PR(`docs/` + `research/BACKLOG.md` + `research/backlog/**` + 本文件)例外,照旧走 **rebase merge**(保持文档历史线性)。
