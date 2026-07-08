# Quant Web Frontend — Sub-project B: Data Lab (cross-market data exploration workbench)

Date: 2026-07-08
Status: design approved (user picked Perspective client mode + candle page in-scope)
Scope: **Sub-project B only.** A (shell + API + factor-lab, PR #128) and C (architecture/API-doc
browser, PR #135) are merged; D (embedded assistant) remains out of scope.

## 1. Motivation

Research data lives in four places — the committed `market_data/` baseline (L1 bars + macro CSV),
the fornax EODHD `data_lake` (L0/L1, `$QUANT_LAKE_ROOT`), the fornax jqdata parquet
(`$CN_DATASET`), and gitignored local intraday parquet — and today the only way to *look* at any
of it is to write a throwaway `research/*.py` script. B gives the A shell a data exploration
workbench: pick a dataset, search a symbol, bound a window, and pivot/slice/chart it in the
browser — cross-market, L1/L2, live from fornax when deployed there.

Benchmark rationale (open-source adopt vs closed-source learn) is archived in
`docs/engineer/web-console-benchmarks.md`; this spec freezes the choices.

## 2. Goals & non-goals

**Goals**

- A **Data Lab** page in the A shell: dataset catalog → symbol search → bounded slice →
  [FINOS Perspective](https://perspective.finos.org/) pivot/filter/chart, entirely client-side WASM.
- A **candle page** (TradingView `lightweight-charts`): single-symbol OHLCV with volume.
- One backend, both homes: locally it serves the committed baseline; on fornax the same code sees
  `$QUANT_LAKE_ROOT`/`$CN_DATASET` and the L2 panels light up. The catalog endpoint reports
  availability honestly — it doubles as the deployment验证工具.
- **Bounded slices only**: the acceptance line "大面板不整份进浏览器" is enforced server-side
  (date window mandatory, codes ≤ 100, window ≤ 1830 days; violations are a 422 with the reason).

**Non-goals (deferred)**

- Perspective server-side virtual mode (perspective-python + WebSocket) — the client-mode slice
  covers the propshop scale; revisit only if a real >100-name interactive need appears.
- Writing/ingesting data from the browser; auth beyond the SSH tunnel; intraday datasets
  (IntradayStore is local-only and usually empty — a follow-up once R2 lands).
- Factor overlays / research gates in the workbench (that's what the factor-lab report is for).

## 3. Architecture — the slice contract

```
Browser (A shell)
  DataLabPage ── catalog/symbols (JSON, typed via OpenAPI→TS) ──┐
  PerspectiveViewer ◄─ Arrow IPC bytes ─ GET /api/data/bars|panel|macro ─ FastAPI routers/data.py
  CandlePage    ◄─ JSON bars ─ GET /api/data/bars/json ──────────┘        │
                                                                datasets.py (registry+probe+bounds)
                                                                          │
                                    CsvBarStore (market_data/, committed) │ lake.py ($QUANT_LAKE_ROOT)
                                    macro MacroStore (committed CSV)      │ cn_ashare ($CN_DATASET)
```

- **Arrow endpoints are `include_in_schema=False`** — openapi-typescript has no useful type for
  binary responses, so keeping them out avoids churning the CI type-contract check. JSON endpoints
  (catalog / symbols / bars-json) stay in the schema and get generated TS types.
- **Perspective client mode**: `perspective.worker().table(arrayBuffer)` natively ingests Arrow
  IPC, so the frontend needs **no** `apache-arrow` package and the backend needs **no**
  perspective-python — pyarrow (already a base dep) serializes.
- **Long format for panels** (`date, code, open, high, low, close, volume, vwap`): Perspective
  pivots long tables first-class; the melt happens once, server-side.

## 4. Module boundaries

| Unit | Responsibility |
|---|---|
| `src/quant/web/arrow.py` (new) | `df_to_ipc(df) -> bytes` (DatetimeIndex → `date` column) + `arrow_response(df)`. Separate from `serialize.py`, whose concern is chart-JSON. |
| `src/quant/web/datasets.py` (new) | Dataset registry (id → title/kind/probe/reader), availability probes, bound validation (422/503). Data roots resolved via module-level functions (`_bar_store()`, `_lake_root()`) so tests monkeypatch them. |
| `src/quant/web/routers/data.py` (new) | The `/api/data/*` endpoints; thin — calls datasets.py and arrow.py. |
| `schemas.py` (+) | `DatasetInfo`, `DataCatalogResponse`, `SymbolEntry`, `SymbolsResponse`, `Bar`, `BarsJsonResponse`. |
| `deps.py` (+) | `get_bar_store()` (lru_cache, CsvBarStore over `market_data/`). |
| `frontend/src/data-lab/perspective-loader.ts` | **The only WASM loading seam.** npm bundling attempted first; CDN ESM dynamic import is the fallback (same browser-online assumption as Scalar). Tests always `vi.mock` this file. |
| `frontend/src/api/arrow.ts` | `fetchArrowBuffer(path, params)` — plain fetch, ArrayBuffer, status/content-type checked. Arrow endpoints bypass openapi-fetch. |
| `frontend/src/data-lab/{PerspectiveViewer,DataLabPage,CandlePage}.tsx` | viewer wrapper / workbench page / candle page. |

## 5. Endpoint contract

JSON (in OpenAPI):

- `GET /api/data/catalog` → `{datasets: [{id, title, kind, available, unavailable_reason, markets?, timeframes?}]}`.
  ids: `bars`, `panel.us_stock`, `panel.cn_stock`, `panel.fx_spot`, `panel.crypto_spot`, `macro`.
- `GET /api/data/symbols?dataset=bars&q=aapl&limit=50` → `{symbols: [{symbol, start, end}]}`
  (bars: `CsvBarStore.symbols()+coverage()`; panel.*: `lake_universe`; limit ≤ 200; unknown dataset → 404;
  unavailable dataset → 503).
- `GET /api/data/bars/json?symbol=&start=&end=` → `{symbol, timeframe, bars: [{time, open, high, low, close, volume}]}` — the candle page's typed path.

Arrow (`application/vnd.apache.arrow.stream`, out of OpenAPI):

- `GET /api/data/bars?symbol=&start=&end=` — single symbol via `load_bars(..., store=CsvBarStore)`.
- `GET /api/data/panel?market=&start=&end=&codes=` — long table via `ohlcv_panels`; **bounds:
  start/end required, codes ≤ 100, window ≤ 1830 days → else 422; dataset unavailable → 503**.
- `GET /api/data/macro?series=&start=&end=` — long table via `macro_panel`.

## 6. Testing strategy

- Backend (`tests/web/`, TestClient, zero network): catalog truthfulness **in this sandbox is the
  target state** (bars/macro available, panel.* unavailable with reason); Arrow bytes parsed with
  `pyarrow.ipc.open_stream` and schema/rows asserted; bound violations 422 (detail names the cap);
  unavailable panel 503; symbols q/limit/404. Data roots injected by monkeypatching
  `datasets._bar_store` etc. to tmp fixtures.
- Frontend (Vitest+jsdom): `vi.mock` the perspective loader and `lightweight-charts`; assert wiring
  only — picker renders catalog (unavailable disabled + reason), correct request URLs, buffer handed
  to viewer, `setData` called with mapped bars. WASM/canvas never load in CI.
- E2E smoke: uvicorn in-container + Playwright screenshots (this sandbox has no user-reachable
  ports; screenshots are the review medium), plus `curl | pyarrow` parse.

## 7. Dev & deploy loop

Same as A: `uvicorn quant.web.app:app --port 8000` + `cd frontend && npm run dev`. Deploy via the
existing `scripts/fornax_web` unchanged (npm deps covered by its build step). **Post-deploy check:**
`curl localhost:8000/api/data/catalog` on fornax — `panel.*` flipping to `available: true` proves
the uvicorn process sees `$QUANT_LAKE_ROOT` / `$CN_DATASET`; if not, export them in the tmux
session. If the WASM loader lands on the CDN fallback, the browser needs jsdelivr — same assumption
Scalar already makes.

## 8. Dependencies

- Backend: none new (pyarrow ≥ 15 and duckdb are already base deps).
- Frontend: `@finos/perspective`, `@finos/perspective-viewer`, `@finos/perspective-viewer-datagrid`,
  `@finos/perspective-viewer-d3fc`, `lightweight-charts`.

## 9. Acceptance criteria (B is done when)

1. Data Lab page in the A shell: pick an available dataset, search symbols, bound a window, and
   pivot/slice/chart the slice in Perspective (BACKLOG B 票原句: "A 外壳内对任一 L1/L2 面板
   pivot/切片/图表化,大面板不整份进浏览器" — the second clause enforced by the 422 bounds).
2. Candle page renders OHLCV + volume for any committed bars symbol.
3. Catalog reports availability truthfully in both homes (sandbox: panel.* false; fornax: true).
4. Backend endpoint tests + type-contract check green in CI; frontend tests + build green.
5. `mkdocs build --strict` unaffected.

## 10. Open questions (resolved at impl time)

- WASM loading: npm bundling vs CDN fallback — **resolved (2026-07-08): the npm path won.**
  Perspective 3.8 ships `*.inline.js` builds (WASM embedded as base64) for both `@finos/perspective`
  and `@finos/perspective-viewer`; importing those needs zero Vite plugins. The one required tweak:
  `build.target: "es2022"` in `vite.config.ts` (the inline builds use top-level await, which Vite's
  default es2020 target rejects at transpile time). No CDN fallback, fully offline-capable —
  strictly better than Scalar's CDN assumption. Also fixed while wiring tests: `openapi-fetch`'s
  client now uses a late-bound `fetch` + absolute same-origin `baseUrl` (undici's `Request` in
  jsdom rejects the relative URLs browsers accept).
