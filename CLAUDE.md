# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.
It is the single source of project instructions; `AGENTS.md` is only a cross-tool bootstrap pointer.
Keep TODO/deferred work only in `research/backlog/**`, never in this current-state file.

## Commands

Python workflows run through `uv` — no `pip install` or manual venv needed. The React frontend
uses `npm`.

```bash
# One-time setup
uv sync --extra dev --extra backtest --extra app --extra nautilus   # add --extra ta for freqtrade-strategy ports
git config core.hooksPath .githooks   # 本地 pre-commit 闸(暂存路径条件化 ruff/mypy/mkdocs strict;逃生门 --no-verify)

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

# CI/offline bars replica = gitignored cache provisioned from EODHD (needs EODHD_API_KEY)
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

# Cloud Review Loop — Bugbot/human/CI findings → any coding agent (local/Cloud/fornax)
uv run quant review-sync --pr 42 --json        # pull PR review activity → .review_inbox/ + ActionPlan
uv run quant review-merge-gate --pr 42 --json  # repo CI only; Bugbot NEVER blocks merge
uv run quant review-inbox --pr 42 --json       # read persisted inbox (cross-platform handoff)
uv run quant review-rubric --changed-file src/quant/<pkg>/x.py --json  # new-module structural gate
# skill: /consume-review; Bugbot advisory-only (usage limit ≠ merge blocker)
# rules: .cursor/BUGBOT.md; guide: docs/guides/cloud-review-loop.md

# Real-time strategy idea sourcing (arXiv q-fin + GitHub activity)
uv run quant scout --json                      # both sources, JSON for parsing
uv run quant scout --source arxiv --arxiv-max 20
uv run quant scout --source github --github-query "betting against beta"
uv run quant insights                          # 六档分类归档 research/insights(arXiv live + GitHub live)
# 云会话里 GitHub 源恒空 = 独立的 GitHub 集成代理拦截容器发往 api.github.com 的所有请求、按会话
# 「已授权仓库」重鉴权、无视你带的 token(实测:真实 PAT 打全局 /search 仍 403)。换 PAT/调 access
# level 都不解(该层独立于网络 allowlist)。云端唯一出路 = MCP search_repositories(走 Anthropic
# 服务器不经容器代理),但仅交互式会话可用(cron 会话没接 github MCP)。GitHub 线要么走本地(无此
# 代理,直连),要么在交互云会话用 MCP 桥接:
uv run quant insights --github-json gh.json    # 交互会话:MCP 全站搜→落盘 gh.json→桥接;arXiv 仍 live

# Video-content scout (YouTube; [video] extra: yt-dlp metadata-only + youtube-transcript-api)
uv sync --extra video
uv run quant scout-video --channel @QuantPy --json     # full channel listing (no media download)
uv run quant scout-video --query "walk forward optimization" --limit 10
uv run quant scout-video --transcript VIDEO_ID          # subtitle/CC full text
uv run quant video-insights                             # cron 友好自动入口:刷新目录频道→元数据分档→归档 research/insights(origin=auto:video)
uv run quant video-insights --channel quantpy=@QuantPy  # 只采子集/加新频道;缺省=目录里所有已知频道
# pipeline 采集→分档→蒸馏→落地(experiment / backlog / insight)见 research/video_scout/README.md
# 步骤①②(采集+元数据粗筛)= quant video-insights 单入口(视频版的 quant insights);③蒸馏④落地仍是 agent 的活

# 社媒帖子 scout(小红书笔记 / X 推文,免登录;quant.scout.social)
uv run quant scout-post "http://xhslink.com/o/XXXX" --images-dir /tmp/note_imgs  # 正文+评论+图片落盘
uv run quant scout-post "https://x.com/user/status/123" --json
# 小红书=移动端 UA 拉 SSR(短链 xsec_token 须原样保留);X=fxtwitter 公开 JSON(长文 article 只拿到链接)
# 图文笔记关键信息常只在图里:--images-dir 落盘后 agent 视觉读图蒸馏(不内置 OCR,同 video scout 分工)

# qlib alpha lab — supported workflow uses an ISOLATED env (qlib_lab/ has its own
# pyproject + uv.lock; the normal root setup does not install pyqlib).
# qlib proposes factors at scale, our gates dispose.
cd qlib_lab && uv sync --extra dev             # separate venv; quant installed editable
uv run pytest                                  # lab suite (synthetic bundles, no network)
uv run qlab stage-baseline --staging .staging/us_dev                      # bars -> staging CSVs
uv run qlab dump --csv-dir .staging/us_dev --qlib-dir .qlib_data/us_dev   # -> qlib .bin bundle
uv run qlab mine --recipe configs/us_dev25_demo.yaml --qlib-dir .qlib_data/us_dev
uv run qlab list                               # mined factors now in the vault
# fornax: scripts/fornax_qlib_setup (one-shot env+roots), then scripts/fornax-qlab '<cmd>'
```

`quant scout` (module `quant.scout`, also importable: `from quant.scout import scout, arxiv_recent, github_search`) fetches **live** research/repo activity on demand — use it to pull fresh topic ideas instead of guessing from a static menu. It hits `export.arxiv.org` / `api.github.com`; in a network-restricted sandbox (allowlist = `raw.githubusercontent.com` only) it raises `ScoutNetworkError` naming the host to allowlist, and `scout()` degrades gracefully (empty list for the unreachable source). The third source is **video** (`quant.scout.video`, `[video]` extra): `channel_videos`/`search_videos` (yt-dlp flat extraction, metadata only) + `video_transcript` (subtitle/CC text); `insights.video_digest` triages titles into the same six-tier store (origin=`auto:video`), and `quant.scout.backlog.file_ticket` is the idempotent "missing data/feature → beads ticket" exit (`bd` absent ⇒ falls back to the legacy `append_backlog_entry` markdown channel) — the full harvest→digest→distill→route loop is documented in `research/video_scout/README.md` (five seed channels archived under `research/video_scout/data/`; Douyin feasibility: `douyin-feasibility.md`, verdict = Evil0ctal API + FunASR, 2-4 person-days).

Default crypto exchange is **okx** (Binance blocks US IPs with HTTP 451; Kraken has non-standard symbols). Override per-call with `--exchange`.

**qlib alpha lab (`qlib_lab/`) + research-artifact vault (`quant.vault`):** the supported lab workflow is a _separate uv project_ (own lockfile), keeping pyqlib's heavy dependencies out of the normal root environment; coupling is one-way (`src/quant` has zero qlib imports). Recipes mine factors into `quant.vault` (`QUANT_ARTIFACTS_DIR`, default gitignored `artifacts/`; fornax `~/workspace/zc/quant/artifacts`), then survivors re-enter the main funnel through `vault.load_factor_panel(id)` → `run_experiment` → ledger → `promote`. Ledger stores verdicts; vault stores objects. The staging contract is `date,open,high,low,close,volume,factor`; MLflow 3.x needs `MLFLOW_ALLOW_FILE_STORE=true`. Spec: `docs/superpowers/specs/2026-07-04-qlib-alpha-lab-design.md`.

## Architecture

The repo is a thin glue layer over mainstream libraries (yfinance, ccxt, alpaca-py, NautilusTrader, DuckDB, Prefect, FastAPI, React, Streamlit [legacy]). Everything hinges on **four ABCs**; swapping an implementation never touches upper layers.

### The four extension points

| ABC          | File               | Role                                                                                                                     | Replace to add...                    |
| ------------ | ------------------ | ------------------------------------------------------------------------------------------------------------------------ | ------------------------------------ |
| `DataSource` | `data/base.py`     | `fetch_bars(symbol, start, end, timeframe) -> DataFrame` with columns `[ts, open, high, low, close, volume]`, UTC-sorted | A new data vendor (Polygon, Tushare) |
| `Factor`     | `alpha/base.py`    | Compute one column from a bars DataFrame                                                                                 | New alpha signal                     |
| `Strategy`   | `strategy/base.py` | Engine-agnostic: emits entry/exit signals from bars                                                                      | New trading logic                    |
| `BaseBroker` | `broker/base.py`   | `submit / cancel / positions / account`                                                                                  | A new venue (IBKR, DEX)              |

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

The primary research data plane is on **fornax**: US/FX/crypto read the EODHD lake under `~/workspace/zc/data_lake`, CN reads jqdata under `~/dataset/cn_stock`, and heavy mining/gating/deployment runs where those datasets live. Local stores are replicas or fallback paths: `DuckDBStore` backs interactive CLI ingest/backtest, `CsvBarStore` backs the gitignored CI/offline cache, and `ParquetStore` is an optional archive. All satisfy the `BarStore` protocol (`storage/base.py`: `coverage` / `read_bars` / `write_bars`).

**Fornax is the single source of truth; the data contract is `raw → bars → panel`** (CONTEXT.md, ADR-0002 — "lake" and the L0/L1/L2 "layer" numbering are retired). Only fornax touches EODHD — the archiver (`scripts/eodhd_archive.py`) builds **raw**. **raw** = vendor-verbatim archive under `<root>/raw/<vendor>/…` (EODHD rows already carry `adjusted_close`; CN = jqdata), the **only materialized entity**, internal-only (`data/raw.py` is the sole EODHD reader; `test_layer_discipline` enforces it). **bars** = single-symbol canonical adjusted series `[ts,ohlcv]` (`raw_bars`, derived on read — backs single-name backtest / `quant show` / Nautilus execution / per-symbol strategies). **panel** = aligned multi-symbol cross-section + PIT mask + clean (`ohlcv_panels`, derived on read — the cross-sectional research contract). bars/panel don't persist; both derive from raw (schema-on-read). Adding a vendor = a `raw/<vendor>/` zone + its `DataSource` adapter (the per-vendor normalization seam); everything is vendor-agnostic from the bars stage on.

**`ohlcv_panels(market, ...)`** (`data/panel.py`) is the canonical **panel** entry for mining/gating/deployment: US uses fornax raw-store bars + S&P 500 PIT mask + cleaning; FX/crypto use cleaned fornax raw-store baskets; CN uses jqdata total-return bars + PIT membership. It is **raw-only** (empty off-fornax). `load_bars`/`quant ingest`/`crypto_panel` resolve **bars** through the registry default below (also raw-only).

**CI/offline baseline replica:** `config/baseline_universe.yaml` 定义完整 S&P 500 survivorship-free PIT 历史全集(~1200 名,含现役与退市成员)及少量市场/行业 proxy；`ensure_remote_baseline()` 从 EODHD adjusted close 增量供给 gitignored `.baseline_cache/`(`QUANT_DATA_CACHE`)。CI `baseline-remote` 用 actions/cache 恢复该副本并跑真实数据 e2e；它不是生产研究的主数据面。`market_data/reference/sp500_constituents.csv` 是 PIT 成分历史的 committed source of truth；`market_data/` 其余只保留 macro/reference/sentiment 等非-bars 小型慢变层。Never commit bars/parquet/duckdb。

**Registry default bar source is raw-only, and file-driven.** Each `config/markets/<m>.yaml` declares `data.source` (`register_default_sources` reads it — switching a market's vendor is a yaml edit, resolved via `_SOURCE_BUILDERS` in `data/ingest.py`; this map IS the vendor-dispatch seam). us/fx/crypto default to `source: raw` → `RawSource` (`data/sources/raw_src.py`): reads the fornax raw store and **raises `RawUnavailableError` off-host** — no silent vendor fallback (fail loud, so local without a raw store errors rather than backdoor-fetching). `crypto.perp` → `ccxt` (no raw/EODHD perp series); `cn.stock` → `jqdata` (`CNStockSource`, total-return via `pre_close`, fornax-resident; raw `close.pct_change()` would misbook ex-div gaps). **EODHD is never a default — opt-in only**: CI's `ensure_remote_baseline()` (`EODHDEODSource(adjusted=True)` + `CsvBarStore` → the `.baseline_cache` replica) and the archiver construct it explicitly. **CCXT is opt-in too**: the execution venue (`CCXTBroker`), the explicit `--exchange <venue>` escape hatch in `default_source_for`, and the `crypto.perp` plane. `YahooChartSource`/`YFinanceSource` remain available as explicit `data.source: yahoo` choices. Combine CN data with `MarketStructure.from_market("cn.stock")` for no-short/price-limit/T+1.

**数据源报告(引入新 source 前必读):** `src/quant/data/DATA_SOURCES_REPORT.html` — EODHD 订阅逐端点实测边界(退市股全历史 + spinoff 正确复权**已在当前 $29.99 档**,MO 类污染的独立对账源;fundamentals/earnings/news 需升档)、缺口→策略线地图、fornax L0 归档(`scripts/eodhd_archive.py` → `~/workspace/zc/data_lake`)、以及 raw(L0)→canonical bars(L1)→research panel(L2) 分层约定与新 source 检查单。

**Cross-sectional research is market-agnostic via `UniversePanel`** (`data/panel.py`). Production-scale OHLCV research enters through `ohlcv_panels()`: US composes fornax EODHD raw-store bars + S&P 500 PIT mask + cleaning; CN composes fornax jqdata `pre_close` total returns + PIT index membership; FX/crypto use fixed cleaned raw-store baskets. A factor in `quant.alpha.cross_section` is written once against aligned panels and runs across markets without selecting a vendor in caller code. `sp500_panel()` / `sp500_close_panel()` remain narrower on-demand adapters, not the preferred bulk-research path.

**Audit before backtesting:** `quant.data.quality.audit_bars(df, symbol=...)` / `audit_universe(frames)` return a structured pass/warn/fail report (schema, OHLC sanity, sample-size / min-detectable-Sharpe, calendar gaps, staleness, outliers, truncated-source & regime coverage, survivorship). A FAIL means the data is unusable — much apparent alpha is really a data artifact.

**Survivorship-free universe for cross-sectional equity:** `SP500Universe` reads committed `market_data/reference/sp500_constituents.csv` (including names later dropped/bankrupt) and provides the same full PIT membership used to generate `config/baseline_universe.yaml`. Canonical US bulk research uses `ohlcv_panels("us.stock")`, which reads all available member prices from the fornax EODHD lake and masks non-member dates; CI/offline uses the EODHD-provisioned cache replica over the same historical membership. **Never use today's constituent list on history.**

**Macro data layer (regime / position sizing):** `quant.data.macro` is a source-agnostic family for _macro level series_ — the cleanest time series in the repo: `(series_id, date) -> value`. `MacroSource` adapters: `EODHDMacroSource` (live, paid key in `EODHD_API_KEY`) and `YahooMacroSource` (free), wired as `CompositeMacroSource(eodhd, yahoo)` (primary then per-series fallback). `load_macro` / `macro_panel` are cache-first over a git-friendly `MacroStore` (CSV under `market_data/macro/`, committed 2004→present: yield curve `UST3M/2Y/5Y/10Y/30Y`, `VIX`, `DXY`, `HYG`/`LQD`, cross-market refs `SPX/EEM/EURUSD/BTC`). The canonical-id→vendor-symbol map (with per-vendor scaling, e.g. `^TNX` is yield×10) lives in `catalog.py`. `EODHDIndicatorSource` exposes GDP/unemployment/economic-calendar as a paved stub; those endpoints 403 on the current plan and raise `MacroAccessError`. Derived signals live in `quant.macro.indicators` (term_spread, VRP, credit proxy, `macro_risk_state` — all strictly causal, reusable as model features) and `quant.macro.overlay.MacroRegimeOverlay` (a `construct=`-compatible position de-risk). **Key finding (`research/macro_indicators.md`): the macro state is a cross-market _volatility_ law, not an equity return-timing signal — use it for sizing, not bull/bear timing.**

**Factor-return data layer (factor timing / rotation):** `quant.data.factors` is the return-series twin of the macro family — a source-agnostic `(factor_id, date) -> ret` (decimal period return of a zero-cost factor portfolio: `MKT/SMB/HML/RMW/CMA/MOM/RF`). `FactorReturnSource` adapter `KenFrenchSource` pulls the Ken French Data Library (free, keyless; parses the monthly block, stamps month-end UTC); `load_factors` / `factor_panel` are cache-first over a git-friendly `FactorReturnStore` (CSV under `market_data/factors/`, committed FF5+MOM 1963→2022). Canonical-id→vendor map in `catalog.py`; extend to the JKP 131-factor library = a new field + adapter, engine untouched. Consumed by `quant.factortiming` (Lehnherr-Mehta-Nagel 2025 reproduction: managed portfolios `G=X·F` + 3-layer shrinkage (LW covariance → KNS weight shrink toward the static book → factor-rotation gross=1) + expanding-window OOS with λ by cumulative-validation Sharpe). **Key finding (`research/factor_timing_nagel/`): timing beats the static book (OOS Sharpe 0.84 vs 0.66 on FF × 115 managed portfolios), and once KJ≈T the un-shrunk (λ=0) book collapses below static — shrinkage is what makes high-dim timing survive OOS.**

**Intraday bars (Phase 1 of the 1min capability):** `EODHDIntradaySource` (`data/sources/eodhd_intraday_src.py`) fetches 1m/5m/1h off EODHD's `/api/intraday` (chunked windows; 1m depth ~120 days), and `IntradayStore` (`data/storage/intraday_store.py`) persists partitioned parquet under gitignored `data/intraday/`; intraday is local-only and forward-accumulated. `is_intraday(timeframe)` routes `quant ingest -t 1m` to this path; daily ingest stays on the standard registry source + DuckDB path, while baseline provisioning explicitly uses EODHD + `CsvBarStore`. `core/clock.py` adds `bars_per_year` / `session_mask` for intraday annualization and overnight-gap masking. See `docs/superpowers/specs/2026-06-28-intraday-data-layer-design.md`; storage roadmap: `research/backlog/data.md`.

**Intraday backtest + slippage (Phase 2):** run 1m through the _gated_ pipeline with `run_experiment(engine=VectorEngine(session_aware=True), fee_bps=intraday_cost_bps(bundle), periods_per_year=bars_per_year(cal, tf))`. `VectorEngine(session_aware=True)`'s `session_returns` (`backtest/engine.py`) zeroes any return whose bar gap exceeds 1.5× the modal interval — so it never books an overnight/weekend jump (market-agnostic: a no-op for 24/7 crypto, masks the gap for equity RTH). `intraday_cost_bps` (`backtest/slippage.py`) reuses `costs.py` (Corwin-Schultz half-spread + sqrt impact) at bar scale with a floor. `NautilusEngine(prob_slippage=...)` is the event-driven fill cross-check, and `NautilusEngine(commission_bps=...)` pins the per-fill fee to your venue (default = instrument-native ~10bps; also `quant backtest --commission-bps`) so the two gates can share an identical cost basis. Smoke: `research/intraday_smoke_e2e.py` (live, not committed). Spec: `docs/superpowers/specs/2026-06-28-intraday-backtest-slippage-design.md`. **NOTE `backtest.engine` imports `purged_embargo_split` lazily inside `oos_returns`** to avoid an order-dependent circular import.

**Freqtrade-style strategies (signal + exit management):** our `Strategy` only emitted entry/exit _events_; faithful ports also need `minimal_roi`, `stoploss`, and `trailing_stop`. `quant.strategy.exits.ExitPolicy` + `simulate_exits` supplies a causal first-trigger-wins simulator; `backtest.exit_backtest.backtest_with_exits` produces equity/stats and `run_universe` applies the policy independently per symbol. Indicators come from optional `[ta]` (TA-Lib + `technical`; needs `brew install ta-lib`) — don't reimplement them. Proof: `research/ichiV1_port.py`; spec: `docs/superpowers/specs/2026-06-28-freqtrade-parity-slice-design.md`.

**Two backtest gates (`true AND true`):** the engines split by job, not redundancy. The **vectorized research engine** (`VectorEngine` + `run_experiment` gates) answers _is the edge statistically real_ (purged-CV / DSR / PBO) — no other lib does this, it's our differentiator. `backtest.nautilus_engine.NautilusEngine` (optional **`[nautilus]` extra**, NautilusTrader) answers _does it survive realistic execution_ (real fills/slippage/commissions); it runs our `Strategy`'s precomputed signal through Nautilus's matching engine and reconstructs a per-bar MTM equity from the realistic fills. A strategy is "confirmed" only if it clears **both** gates — codified in `quant.experiment.promote([Candidate(...)])` (`confirmed = research AND execution`). **组合级(整书)执行闸是 `quant.experiment.book_e2e.book_e2e_check`**:整个权重面板一次过 `BookNautilusEngine`,输出整书 vs 向量书的年化 CAGR gap 一个数 + 审计三件套——它于 2026-07-10 彻底取代并删除了旧的抽样代理 `sampled_e2e`/`WeightReplayStrategy`(固定 $1M 不复利单腿重放会把记账约定差误报成执行 gap,动量书曾被误报 −711bps,整书真实 −32bps;数字冻结在 `research/book_e2e_framework_compare.json`)。A 股约束(lot=100/禁做空/±10%/T+1)经 `config/markets/cn_stock.yaml` 在整书事件层真实生效。 Nautilus has **no** purged-CV/DSR/PBO — that stays ours. Pick via `quant.backtest.engine_for("research"|"e2e")`; NautilusEngine maps `us.stock`/`fx.spot`/`crypto.spot` symbols to instruments. 旧引擎(VBT/BT/Grid/Portfolio/IntradaySession)均已退役,`vectorbt`/`backtrader` 依赖已删;`quant backtest` 与 dashboard 默认 NautilusEngine(缺 extra 时报安装指引)。Specs: `nautilus-engine-design.md`, `engine-consolidation-design.md`.

### Tests as the spec for glue behavior

The 1500+ tests under `tests/` are intentionally the source of truth for every adapter's contract — including column order, tz-awareness, dedup on pagination overlap, unsupported-market rejection, and sell-side bypass of the exposure check. When changing an adapter, read its test first; when adding one, mirror an existing test file.

Network is never hit in tests: yfinance and ccxt are patched via `unittest.mock`; Alpaca adapter tests use the constructor without touching the network.

## 资金规模约束(propshop)

本项目是自营 propshop,资金量 **< $0.5M USD**。策略筛选优先"小资金有效"的 alpha(微盘/月频/冷门横截面——如 zz1000 微盘 sleeve);**capacity (F4) 的输出当上界报告用,不作淘汰依据**;市场冲击和大盘 alpha 稀释可适当忽略。两个**不能**因资金小而放宽:① 成本模型(点差/印花税/佣金照付全额,`cost_profile` 三档仍是硬约束);② 最小交易粒度(A 股 100 股/手,$0.5M 摊到百只微盘上单票手数粒度会限制分散度——小资金特有约束,见 BACKLOG 部署线的"手数-aware 权重")。pod/book 层 3–5 个低相关方向即可,数量不是目标。

## Conventions that aren't obvious

- **规范术语的唯一出处是根目录 `CONTEXT.md`**(每词带 _Avoid_):策略维度说 **stack**(alpha/overlay/book,ledger 有此列、scoreboard 按层分组),数据段说 **raw/bars/panel**("lake"/"layer"/L0/L1/L2 已弃用,见 ADR-0002);**一个研究方向只准一个 family 名**(别名会虚增记分板、漏记累计 N)。领域全景:`docs/concepts/domain-model.md`。
- **`research/` 结构标准见 `research/README.md`**(代码/数据/文档三区):数据区(ledger/insights/vault/种子 JSON)= 机器归档**可直推 main**(2026-07-09 用户裁定,幂等+rebase 重试+绝不 force-push);代码与文档走 PR。研究产物尽量落 main——每一铲都有归档。
- **Ruff is also the formatter** (not black). `uv run ruff format .` reformats; ruff's auto-formatting on long argument lists / imports is intentional — don't revert it.
- **mypy is strict** (`disallow_untyped_defs = true`). All public functions need annotations.
- **Don't hardcode market rules** (sessions, fees, calendars). Put them in `config/markets/*.yaml` and read via `market_config()`. _Structural_ trading constraints (no-short, ±price-limit, T+1) live in the yaml `trading:` block and are applied causally by `quant.core.market_structure.MarketStructure` — pass `construct=MarketStructure.from_market("cn.stock").as_construct()` to `run_experiment` so A-share factors are gated _and_ constrained (US is a no-op). See `docs/superpowers/specs/2026-06-29-market-structure-layer-design.md`. **Capability-awareness (freqtrade `can_short`-style, _sense it up front_):** pass `market="cn.stock"` to `run_experiment` and the `trade_mode` gate FAILs a signal that shorts where the market can't (a single-stock-short A-share L/S) — so an un-tradeable L/S headline can't slip through; you learn it before building, not after. `TradeMode` (long_only/long_short/short_only) + `MarketStructure.supports(mode)` are the config; `hedge_cols=[...]` exempts an index-futures hedge leg (a different, shortable market) from the single-stock check; `declared_mode=` cross-checks declared vs actually-traded direction. **Passing `market=` also auto-annualizes** the Sharpe by that market's real trading calendar (`quant.core.clock.daily_periods_per_year`: crypto 365 / FX 252 / A-share ≈243 / US ≈252) instead of a hard-coded 252 — an explicit `periods_per_year=` still wins. No `market=` ⇒ no-op (academic mode, 252), so existing experiments are unchanged. (The ledger is schema-tolerant via `union_by_name` so runs with/without the optional `trade_mode` gate coexist; `audit_bars` calendar-gap check now FAILs on >25% missing sessions, WARNs on >2%.)
- **`pandas < 2.x` is not supported**; `numpy` is now `>=1.26` (**numpy 2 unpinned** — the `<2.0` pin was only for the retired vectorbt/backtrader; the full suite + mypy + ruff are green on numpy 2.4, no deprecated-alias usage, nautilus/ta-lib/scipy all accept it).
- **Python 3.11+** for `datetime.UTC` and PEP 604 unions.

## 文档知识维护轮(doc-knowledge rounds)

把交流中产生的知识点归档进文档树、把候选 feature 写进 backlog 的专门流程。和**策略实验轮**正相反:实验分支带 parquet ledger / per-round note,故意**不**落 main;doc-knowledge 是 canonical 共享知识,**必须**落 main(`research/BACKLOG.md` 本身就是 main 上的跨轮记忆)。**文档站上线是手动的**,见下面的"文档站发布"一条 —— PR 合进 main ≠ 站点更新。

- **Concept + backlog split**:settled 知识点 → `docs/concepts/`(零基础)或 `docs/deep/`(深度),按 `docs/ideas/_template.md` 的精神(假设读者完全不懂金融、链已有页而非重复、woven with 本仓库真实实测数据);possible next-step features → `research/BACKLOG.md`(索引,2026-07-09 起按模块拆到 `research/backlog/`,先看 `research/backlog/README.md` 路由到对应模块文件;按"危机凸性 lead/卫星"等已有框架定位,标注数据瓶颈 + 验收标准 OOS Sharpe ≥ 0.5 net)。
- **登记**:新页加进 `mkdocs.yml` 的 nav(和对应 index 的阅读路径/表格)。
- **关卡**:`uv run --extra docs mkdocs build --strict` 必须过(站内链接零 broken;research 文件以代码路径形式引用,不作站内链接)。
- **流程(默认自动 merge,无需逐次确认)**:doc-knowledge PR **只动 `docs/` + `research/BACKLOG.md` + `research/backlog/**`**(绝不碰 `src/`/策略代码)→ strict 绿 → **rebase 到最新 main**(research routine 会 rebase/force-push main)→ 开 PR → **rebase 法 merge 进 main**(保持线性)。只动文档 + 不碰代码 = 基本永远 fast-forward、不和 research routine 冲突。
- **文档站发布是手动触发(2026-07-09,Cloudflare Workers build minutes 逼近月度 3000 上限后收紧)**:CF 项目 `quant-stroller-2-the-moon` 关掉了 non-production branches 自动构建,且 Build watch paths 只 include 根目录哨兵文件 `.cf-deploy-trigger` —— **doc-knowledge PR 合进 main 不会自动触发构建**(docs/、research/backlog/、mkdocs.yml 怎么改都不会)。这是刻意的:doc-knowledge round 本身推得很频繁,按路径过滤根本挡不住。要把站点更新到最新 main 内容,必须显式改 `.cf-deploy-trigger` 那一行(加时间戳/理由)再 push main —— **只在用户明确要求发布文档站时才这么做**,不要在常规 doc-knowledge PR 里顺手带上,也不要因为改了 docs/ 就自动去碰这个文件。

## Backlog 票据系统(beads/bd,2026-07-13 起)

开放票的唯一事实来源是 **beads**(`bd`,brew 装;本地库 `.beads/` 在主仓根、全 worktree 共享、
gitignored;跨机同步走 `bd dolt push/pull` = git remote 的 `refs/dolt/data` 专用 ref;committed
审计镜像 `research/backlog/tickets.jsonl`)。三库边界:**bd 管开放状态/认领/依赖,ledger 管判决
数字,`research/backlog/*.md` 管长叙事**(单向指针:ticket→md 锚点、ticket family→ledger)。
五条纪律:

1. session 开工:`bd ready --json`(替代通读 backlog 文件);
2. 认领:`bd update <id> --claim`;
3. 干活中发现的新问题:`bd create --deps discovered-from:<id>`(scout 自动线索走
   `quant.scout.backlog.file_ticket`);
4. 收工:`bd close <id> --reason "<一行结果>"`(研究票判决数字仍归 ledger,close reason 只写
   摘要 + family 名;REJECT 是产出不是失败)+ `bd dolt push` + 刷新 tickets.jsonl 镜像;
5. **禁止再往 markdown 加 `- [ ]` 任务票**(docs/plans 里的执行进度勾选不受限)。

## 多 agent / 多 session 协作纪律(2026-07-04 实战教训)

一次三票并行实施撞了两票(累计 DSR 和 ERC 均被常驻 research routine 以等价实现抢先落 main),沉淀出的规矩:

- **开工前查在飞工作**:常驻 routine 和按需 fan-out 的 agent 在同一个票据库上赛跑(2026-07-13 起开放票在 **beads/bd**,见下节;`research/backlog/*.md` 只存叙事档案)。动手前 `git fetch` + `gh pr list` + `bd ready --json` 挑票、`bd show <id>` 读明细;认领 `bd update <id> --claim`(带 lease,session 死亡自动过期,取代旧 claimed-by 尾注)。**合并任何分支前再查一次 main 有没有同功能实现**(grep 同名函数/同名测试)——撞了就关 superseded 或裁剪到只剩独有增量,绝不让同一功能两套 API 进 main。(撞车的意外收获:两份独立实现数字逐位一致可当交叉验证——但那是补偿,不是目标。)
- **票据实现用 TDD 垂直切片**:每个行为先写一个失败测试、亲眼看它红,再写最小实现看它绿,然后才下一个行为;测试名就是 spec(「波动 1:2 的不相关 pod 得到逆波动率权重」「值在发布日前可见即违规」),合成数据构造到无歧义,零网络零 mock(与「Tests as the spec」一节同旨)。禁止先把测试全写完再统一实现。
- **并行 fan-out 的前提是文件域不相交**:先划清每票要碰的文件再分发;每个 agent 一个隔离 worktree。会话额度中断后**用原 agent 续跑**(上下文和 worktree 都还在),不要重开新 agent 从头再来。
- **合并纪律(2026-07-07 用户裁定;2026-07-10 明确适用范围 + squash 要求)**:agent 可合并自己 session 产出/处理的 PR,方法是 **squash+merge**——前提是**先核实 CI 全部检查转绿(非 pending、非 fail)**、解完冲突、且按上条查过 main 无同功能实现。**边界:只合自己的——其他 session 的 PR 一律不碰**(由其发起 session 或人工处理)。**前台/后台(background job)session 同等适用**:后台 session 的通用准则里"绝不 push main / force-push / merge"约束的是**绕过 PR 直接改动 main**(未经审查路径的直推/强推/破坏性 reset),不包含"PR 已建好、CI 已验证通过后的合并动作"本身。docs-only PR(`docs/` + `research/BACKLOG.md` + `research/backlog/**` + 本文件)例外,照旧走 **rebase merge**(保持文档历史线性)。
