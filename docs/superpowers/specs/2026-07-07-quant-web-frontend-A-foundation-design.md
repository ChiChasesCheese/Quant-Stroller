# Quant Web Frontend — Sub-project A: Foundation (shell + Python API + first report)

Date: 2026-07-07
Status: design approved (brainstorming), pending spec review
Scope: **Sub-project A only.** B/C/D are named here for context but are out of scope.

## 1. Motivation

The research console is currently a Streamlit app (`src/quant/app/dashboard.py`), a six-tab page
whose every number comes from a tested pure reporting module (`src/quant/app/views.py`). Streamlit reruns the
whole script on every interaction, the reports are visually constrained, and adding a rich new
report is slow. We want a React frontend that is faster, richer, and cheap to extend, backed by a
Python API — **without rewriting any research logic**.

### The full platform (decomposition) — for context only

The user's request spans four independent subsystems. Each gets its own spec → plan → build cycle.

| Sub-project | Requirement | Depends on |
|---|---|---|
| **A. Shell + Python API backend + first report** (this spec) | React shell, fast/rich reports, Python backend | — (foundation) |
| B. Data-exploration workbench (cross-market / cross-currency, L0–L1–L2 slices, live from fornax) | live data exploration | A + a fornax live-data-access decision |
| C. Architecture / API-doc / diagram browser (module drill-down, lean on external tools) | reverse-engineered repo docs | A |
| D. Embedded Claude assistant ("explain this report/module") | in-app chat | A (thin) |

This spec covers **A**. It is the load-bearing foundation: B/C/D all mount on the shell and API
seam that A establishes.

> **Naming discipline (`CONTEXT.md`).** This repo's canonical vocabulary reserves **`layer`** for
> the data axis **L0/L1/L2** only, and **`stack`** for the strategy axis **alpha/overlay/book**
> (see `docs/adr/0001-strategy-stack-not-layer.md` — a real "混层" incident motivated this). This
> spec therefore never calls a software tier a "layer": the frontend / backend / reporting-module /
> data are **tiers**, and the moved reporting module is `quant.reports` (a report-building
> **module**). Any future report that renders the experiment ledger (e.g. a ported scoreboard, out of
> A's scope) **must** carry and group by the `stack` dimension and never conflate an overlay's PASS
> with an alpha's.

## 2. Goals & non-goals (A)

**Goals**
- A React (Vite + TypeScript) shell served by a Python (FastAPI) backend.
- The backend reuses the existing tested pure reporting module with **zero business-logic rewrite**.
- Port **one** existing Streamlit tab — 因子风险实验室 (`factor_lab`) — as the proving slice: it
  exercises parameters → recompute → multi-chart / multi-table, so the whole seam is validated once.
- Runs **locally** (fast dev loop on the committed baseline) **and on fornax** (co-located with data,
  the deployment home), from the same codebase.
- Adding a second report later is cheap: one endpoint + one page composing shared components.

**Non-goals (explicitly deferred)**
- Live fornax data fetching / cross-market exploration (**B**).
- Architecture / API-doc / diagram browser (**C**).
- Embedded Claude assistant (**D**) — A ships pure-reporting; D follows immediately as its own slice.
- Auth / multi-user beyond the SSH tunnel (single-user, like Streamlit today).
- Porting the other Streamlit tabs. Once the seam is proven, they migrate one at a time by the same
  pattern. Streamlit is **not** retired immediately; A coexists and reports migrate one-for-one.

## 3. Architecture — three tiers, one seam

```
┌─ Browser (React + Vite + TS) ─────────────────────────────┐
│  TanStack Query — server state, param-driven refetch        │
│  Router: one report per route; shared chart/table kit       │
└──────────────── HTTP /api/... (typed) ─────────────────────┘
                     │  OpenAPI → openapi-typescript → generated TS types
┌─ FastAPI backend  (src/quant/web/, new [web] extra) ───────┐
│  routers/reports.py  one endpoint per report                │
│  schemas.py          Pydantic response models = contract    │
│  serialize.py        DataFrame-dict → chart-ready JSON       │
│  deps.py             baseline-load cache + data-root config  │
└──────────────── calls, never rewrites ─────────────────────┘
                     │
┌─ quant.reports  (UI-agnostic reporting module, moved) ──────┐
│  factor_lab() / ensemble_lab() / sma_backtest() / vault_* … │
│  the exact functions Streamlit calls — numbers bit-identical│
└────────────────────────────────────────────────────────────┘
                     │
        committed market_data/ baseline (offline, zero network)
```

**Load-bearing decisions**
1. **Backend stays Python = FastAPI.** Not inertia: it lets us reuse the tested `quant.reports`
   reporting module directly. The rewrite risk is zero; React only replaces the render frontend.
2. **One backend, runs both places.** Because A's reports read the committed `market_data/` baseline
   (offline), the same app is portable: local `uvicorn` + `vite dev` for the tight dev loop; the same
   backend on fornax for data co-location.
3. **Contract kept honest by types.** Pydantic schema → FastAPI OpenAPI → `openapi-typescript`
   generates TS types. Field drift between backend and frontend fails in CI, not at runtime.
4. **Browser reaches the fornax instance via an SSH tunnel** (`ssh -L 8000:localhost:8000
   chi-chenheng`). No public port, no reverse proxy — respects the borrowed-machine rule.

## 4. Module boundaries — one responsibility each

### 4.1 Reporting module move (`quant.app.views` → `quant.reports`)

`quant.app.views` is a UI-agnostic reporting module (pure functions returning DataFrame dicts) already
consumed by Streamlit **and** the CLI. Once FastAPI also consumes it, keeping it under `app` (which
reads as "the Streamlit app") makes `quant.web` depend on `quant.app` — a wrong-direction dependency.

**Fix:** move `quant.app.views` → **`quant.reports`**. Then `quant.app.dashboard` (Streamlit),
`quant.web` (FastAPI), and `quant.cli` all depend on the neutral `quant.reports` in parallel.

Touch cost (mechanical rename, all covered by existing tests):
- `src/quant/cli.py` (1 import)
- `src/quant/app/dashboard.py` (5 imports + 1 docstring reference)
- `tests/app/test_app_views.py`, `tests/vault/test_vault_views.py`, `tests/app/test_dashboard.py`,
  `tests/data/test_health.py` (imports + module references)

`quant.reports` is **not** modified beyond the module location; its logic and tests are unchanged.

### 4.2 Backend — `src/quant/web/` (new subpackage, `[web]` extra)

Kept in the same repo as a `quant` subpackage gated behind a `[web]` optional-dependency extra —
matching the repo's existing `[app]` / `[nautilus]` / `[backtest]` convention. **Not** a separate uv
project like `qlib_lab/`: that separation exists to quarantine pyqlib's conflicting heavy deps
(mlflow/gym/cvxpy); fastapi/uvicorn/pydantic are light and pydantic is already in the tree, so there
is no conflict to quarantine. The `[web]` extra already isolates the deps (the main env installs
fastapi only under `--extra web`).

| File | Responsibility | Depends on |
|---|---|---|
| `app.py` | FastAPI app factory: CORS (local `5173` → `8000`), mount routers, serve built React `dist/` in production mode | fastapi, uvicorn |
| `routers/reports.py` | One endpoint per report, e.g. `GET /api/reports/factor-lab?fit=gls&lookback=252`; calls `quant.reports` and serializes | reports, schemas, serialize |
| `schemas.py` | Pydantic response models (ISO dates for series, typed metrics) — the contract → OpenAPI | pydantic |
| `serialize.py` | The only new logic: DataFrame-dict → chart-ready JSON (dates ISO, columns typed, index handled) | pandas |
| `deps.py` | Baseline-load cache (replaces `@st.cache_data`) + a data-root config seam. For A the root is always the committed `market_data/` baseline (same in both places — it is synced to fornax via `git push`, not read from `~/dataset`); the seam is forward-looking for B's live data. | quant.data.baseline |

### 4.3 Frontend — `frontend/` (repo root, own package.json / node_modules, gitignored)

Inherently a separate module (Node ecosystem, own lockfile, physically isolated from Python).

| Unit | Responsibility |
|---|---|
| `api/` | Generated TS types + a typed fetch client exposed as TanStack Query hooks |
| `components/` | Shared kit: `DataTable`, `TimeSeriesChart`, `MetricCard`, `ParamControls`. Adding a report = compose these, not draw a page from scratch |
| `reports/factor-lab/` | The proving-slice page: parameter controls → query → render multi-chart / multi-table |
| app shell | Sidebar nav (report list), layout, theme |

**Boundary invariants:** `quant.reports` does not know `web` exists (zero change beyond the move);
`web` only calls-the-reporting-module + serializes + serves HTTP; the frontend only knows the typed `/api`
contract, never Python. Each tier is independently testable and replaceable.

## 5. Data flow — the factor-lab proving slice

```
User drags lookback slider / picks fit=gls
  → TanStack Query key changes → GET /api/reports/factor-lab?fit=gls&lookback=252
     → routers/reports.py: quant.reports.factor_lab(close, volume, fit=fit, lookback=lookback)
        → serialize.py: {risk model, attribution, capacity/decay tables + time series} → typed JSON
     → 200 + Pydantic schema (= OpenAPI = frontend TS types)
  → React page renders via shared <TimeSeriesChart> / <DataTable> / <MetricCard>
```

The committed baseline is loaded once in `deps.py` (process-level cache, replacing `@st.cache_data`);
subsequent requests hit the cache. A parameter change refetches only the affected query, not the whole
page — the concrete "faster than Streamlit" win (Streamlit reruns the whole script per interaction).

## 6. The "cheap new report" pattern (requirement ①)

A report = **① one endpoint** (call the reporting module + serialize) + **② one React page** (compose
shared components). We deliberately do **not** build a schema-driven auto-render engine (YAGNI —
the goal is rich, high-quality reports; hand-composed pages beat auto-generated ones). What is reused
is the **component kit + automatic type generation**, not a page template. Adding, say, the ensemble
optimizer next is: write `GET /api/reports/ensemble` + a `reports/ensemble/` page reusing the same
`DataTable`/`TimeSeriesChart` — roughly a half-day, most of it visual polish.

## 7. Dev & deploy loop

- **Local dev (fast loop):** `uvicorn` on `:8000` (reads committed baseline) + `vite dev` on `:5173`
  (proxy to `:8000`); both hot-reload. This is the day-to-day coding environment.
- **fornax deploy (data-co-located home):** a `scripts/fornax_web` helper —
  `git push fornax main` → local `vite build` → rsync the `dist/` to fornax (**build artifacts are
  not committed**, consistent with the "big artifacts stay on fornax, small ones rsync" convention) →
  (re)start `uvicorn` under tmux, FastAPI serving that `dist/`. Browser access via
  `ssh -L 8000:localhost:8000 chi-chenheng`.
- **uv everywhere (corrects the stale "pip install -e ." note):** on fornax, A never touches the
  conda `zc` data stack — its reports read the committed baseline synced via `git push`, not
  `~/dataset`, and use no GPU. So fornax runs `uv sync --extra web` in `~/workspace/zc/quant/`,
  creating a project-local `.venv`, identical to local. To honor "touch only `~/workspace/zc`", the
  uv standalone binary is installed into `~/workspace/zc/bin/` (`UV_INSTALL_DIR`), not the shared
  `~/.local`. The conda `zc` env is reserved for **B** (jqdata parquet, GPU). One prerequisite,
  verified at implementation time: bootstrap uv on fornax (one curl into our own bin, no sudo).

## 8. Testing strategy

- **Backend:** pytest + FastAPI `TestClient`; each report endpoint asserts a schema-valid response,
  zero network (committed baseline), mirroring the repo's "tests as the spec" convention. The moved
  `quant.reports` tests are retained unchanged except for the import path.
- **Contract test:** CI runs `openapi-typescript` and asserts no diff in the generated TS types, so
  backend/frontend field drift fails in CI.
- **Frontend:** Vitest + React Testing Library for components; one Playwright e2e smoke (Playwright is
  already available in the toolchain). Kept light for slice 1.

## 9. Dependencies

- **Backend `[web]` extra:** `fastapi`, `uvicorn[standard]`. (`pydantic` is already present via
  `pydantic-settings`.)
- **Frontend (latest stable, best-practice stack):** Vite + React + TypeScript; TanStack Query for
  server state; a typed router (React Router as the conservative default, TanStack Router as the lean
  alternative — final pick belongs to the frontend-design phase); `openapi-typescript` for type
  generation; Vitest + React Testing Library + Playwright for tests. Exact charting library
  (candidates: ECharts / Plotly / Recharts / visx / lightweight-charts) and all visual/component
  design are **deferred to the frontend-design skill** during implementation, and pinned against
  current docs (context7 / grill-with-docs) at that point.

## 10. Acceptance criteria (A is done when)

1. `quant.app.views` is `quant.reports`; full suite green after the rename (no logic change).
2. `uv sync --extra web` + `uvicorn quant.web.app:app` serves `GET /api/reports/factor-lab` returning
   schema-valid JSON computed by `quant.reports.factor_lab`, numbers bit-identical to the Streamlit tab.
3. `vite dev` renders the 因子风险实验室 page: changing `fit`/`lookback` refetches and re-renders the
   charts/tables without a full-page reload.
4. Backend endpoint tests + the openapi-typescript contract test are green in CI.
5. `scripts/fornax_web` deploys to fornax; the page is reachable over the SSH tunnel; A ran there on
   the committed baseline with no conda-`zc` / `~/dataset` dependency.
6. Streamlit's 因子风险实验室 tab and the new page produce the same numbers (migration parity).

## 11. Open questions (resolved at plan/impl time, not blocking)

- Exact charting library and component visual design → frontend-design skill.
- Router choice (React Router vs TanStack Router) → frontend-design skill.
- Whether the second report to port is the ensemble optimizer or the scoreboard → after the seam.
