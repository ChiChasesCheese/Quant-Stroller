# Quant Web Frontend — Migrate ALL remaining Streamlit tabs (Tasks 10–16)

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development. Steps use `- [ ]`.

**Goal:** Port every remaining Streamlit dashboard tab (行情与回测 / 信号集成优化器 / 研究记分板 / 宏观层 / 研究结论 / 更新日志) into the React console, reusing the proven endpoint+page recipe from the factor-lab slice. Factor-lab (Tasks 1–9) is the reference implementation.

**Architecture:** Same three tiers. Each tab = one FastAPI endpoint under `/api/reports/*` (calls `quant.reports` or the relevant pure function, serializes to a Pydantic schema) + one React page under `frontend/src/reports/<tab>/` composing shared components. Types stay auto-generated via `scripts/gen_web_types.sh`.

**Tech Stack:** As established, plus new frontend deps: `react-markdown` + `remark-gfm` (markdown), `lightweight-charts` (candlestick).

## Global Constraints

- **Python 3.11+; uv only.** Backend under `src/quant/web/`; `[web]` extra.
- **Ruff formatter+linter, mypy strict** on `src`. `uv run pytest` stays green.
- **TDD:** failing test first (RED), then implement (GREEN), per task.
- **Canonical naming (`CONTEXT.md`):** `layer` is reserved for data L0/L1/L2; software is **tier**/**module**. **Scoreboard MUST segment by `stack` (alpha/overlay/book) and never present a single count that conflates stacks as alphas** — the `scoreboard()` DataFrame already carries a `stack` first column sorted alpha→overlay→book.
- **Reference implementation:** backend `src/quant/web/routers/reports.py`; frontend `frontend/src/reports/factor-lab/FactorLabPage.tsx` + `frontend/src/components/*`. Mirror their structure/patterns.
- **After each backend endpoint, regenerate + commit `frontend/src/api/schema.d.ts`** via `./scripts/gen_web_types.sh` (the CI `frontend` job asserts no drift).
- **Every report tolerates missing data** (empty ledger/vault, absent macro series) with a clear empty-state, never a 500 — mirror the Streamlit tabs' try/except tolerance as HTTP-level guards.
- **Commit after every task.**

## Serialization additions

The existing `serialize.py` has `frame_to_series` (time-indexed) + `matrix_to_heatmap`. Non-time-indexed tables (scoreboard, vault, data-health, findings) need a generic table serializer added in Task 10:
`frame_to_table(df) -> {"columns": list[str], "rows": list[list[str | float | int | None]]}` (index dropped unless a column; NaN→None; values kept as native JSON scalars, not pre-formatted strings — the frontend formats).

---

## Task 10: Shared extensions (backend `frame_to_table` + frontend MarkdownView / MultiSelect / AreaChart / BarChart)

**Files:**
- Modify: `src/quant/web/serialize.py` (add `frame_to_table`)
- Test: `tests/web/test_serialize.py` (add cases)
- Modify: `frontend/package.json` (add `react-markdown`, `remark-gfm`, `lightweight-charts`)
- Create: `frontend/src/components/MarkdownView.tsx`, `MultiSelect.tsx`, `AreaChart.tsx`, `BarChart.tsx`
- Test: `frontend/src/components/MultiSelect.test.tsx`, `BarChart.test.tsx`

**Interfaces:**
- Produces `frame_to_table(df: pd.DataFrame) -> dict[str, object]` = `{"columns": [str], "rows": [[scalar|None]]}`.
- `MarkdownView({markdown})`, `MultiSelect({label, options, selected, onChange})`, `AreaChart({frame, height?})` (stacked, same `Frame` type as TimeSeriesChart), `BarChart({labels, values, height?})`.

- [ ] **Step 1: Write failing backend test** — append to `tests/web/test_serialize.py`:
```python
def test_frame_to_table_drops_index_nan_to_none() -> None:
    import numpy as np
    import pandas as pd
    from quant.web.serialize import frame_to_table

    df = pd.DataFrame({"family": ["a", "b"], "sharpe": [1.5, np.nan]})
    out = frame_to_table(df)
    assert out["columns"] == ["family", "sharpe"]
    assert out["rows"] == [["a", 1.5], ["b", None]]
```
- [ ] **Step 2: Run RED** — `uv run pytest tests/web/test_serialize.py::test_frame_to_table_drops_index_nan_to_none -q` → FAIL (no attribute).
- [ ] **Step 3: Implement `frame_to_table` in `serialize.py`:**
```python
def frame_to_table(df: pd.DataFrame) -> dict[str, object]:
    """A non-time-indexed frame -> ``{columns: [...], rows: [[scalar|None]]}`` (NaN -> None)."""
    import math

    def cell(v: object) -> object:
        if isinstance(v, float) and math.isnan(v):
            return None
        if isinstance(v, float):
            return v
        if hasattr(v, "item"):  # numpy scalar
            v = v.item()
        return None if v is None else (v if isinstance(v, (int, float, str, bool)) else str(v))

    return {
        "columns": [str(c) for c in df.columns],
        "rows": [[cell(v) for v in row] for row in df.to_numpy().tolist()],
    }
```
- [ ] **Step 4: Run GREEN** — same pytest → PASS. Then `uv run ruff check src/quant/web && uv run mypy src/quant/web`.
- [ ] **Step 5: Add frontend deps** — `cd frontend && npm install react-markdown remark-gfm lightweight-charts`.
- [ ] **Step 6: Write failing component tests** — `MultiSelect.test.tsx` (renders each option as a checkbox; clicking toggles via onChange), `BarChart.test.tsx` (renders the recharts wrapper given labels+values, like the TimeSeriesChart test asserts `.recharts-responsive-container`).
- [ ] **Step 7: Run RED** — `cd frontend && npm run test` → FAIL.
- [ ] **Step 8: Implement the 4 components.**
  - `MarkdownView.tsx`: `import Markdown from "react-markdown"; import remarkGfm from "remark-gfm";` → `<div className="markdown"><Markdown remarkPlugins={[remarkGfm]}>{markdown}</Markdown></div>`.
  - `MultiSelect.tsx`: a labelled list of `<label><input type="checkbox" checked={selected.includes(o)} onChange={...}/> {o}</label>`; `onChange(next: string[])`.
  - `AreaChart.tsx`: Recharts `AreaChart` + stacked `<Area stackId="1">` per series key (same `Frame` shape + COLORS palette as `TimeSeriesChart.tsx`).
  - `BarChart.tsx`: Recharts `BarChart` from `{labels, values}` → `data = labels.map((l,i)=>({name:l, value:values[i]}))`, one `<Bar dataKey="value">`.
- [ ] **Step 9: Run GREEN** — `npm run test` → PASS; `npm run build` clean.
- [ ] **Step 10: Commit** — `feat(web): shared serialize.frame_to_table + MarkdownView/MultiSelect/AreaChart/BarChart`.

---

## Task 11: 宏观层 (macro) tab

**Files:** Create `src/quant/web/routers/macro.py`; add `MacroResponse` to `schemas.py`; register router in `app.py`; `tests/web/test_macro_api.py`; `frontend/src/reports/macro/MacroPage.tsx` (+ test); regen `schema.d.ts`.

**Interfaces:**
- `GET /api/reports/macro?series=VIX,UST10Y,UST3M` → `MacroResponse{ available: list[str], panel: SeriesFrame, term_spread: SeriesFrame | None }`. `available` = the catalog choices `["VIX","UST10Y","UST3M","DXY","HYG","LQD","SPX"]`; `panel` = `MacroStore(root="market_data/macro").read(series).pivot(index="date",columns="series_id",values="value")` via `frame_to_series`; `term_spread` present only when both `UST10Y` and `UST3M` are selected (`panel["UST10Y"]-panel["UST3M"]` as a one-column SeriesFrame).

- [ ] **Step 1: Failing test** (`tests/web/test_macro_api.py`): `GET /api/reports/macro?series=VIX,UST10Y,UST3M` → 200; `available` contains "VIX"; `panel.series` keys ⊇ the requested that exist; requesting `UST10Y,UST3M` yields non-null `term_spread` with one series.
- [ ] **Step 2: RED** — `uv run pytest tests/web/test_macro_api.py -q`.
- [ ] **Step 3: Implement** `MacroResponse` schema + `routers/macro.py`:
```python
from fastapi import APIRouter
from quant.web.schemas import MacroResponse, SeriesFrame
from quant.web.serialize import frame_to_series

router = APIRouter()
_CHOICES = ["VIX", "UST10Y", "UST3M", "DXY", "HYG", "LQD", "SPX"]

@router.get("/macro", response_model=MacroResponse)
def macro_report(series: str = "VIX,UST10Y,UST3M") -> MacroResponse:
    from quant.data.macro.store import MacroStore
    picked = [s for s in series.split(",") if s]
    long = MacroStore(root="market_data/macro").read(picked)
    panel = long.pivot(index="date", columns="series_id", values="value").sort_index() if not long.empty else __import__("pandas").DataFrame()
    term = None
    if {"UST10Y", "UST3M"} <= set(panel.columns):
        ts = (panel["UST10Y"] - panel["UST3M"]).rename("term_spread").to_frame()
        term = SeriesFrame.model_validate(frame_to_series(ts))
    return MacroResponse(
        available=_CHOICES,
        panel=SeriesFrame.model_validate(frame_to_series(panel)) if not panel.empty else SeriesFrame(index=[], series={}),
        term_spread=term,
    )
```
`MacroResponse(BaseModel)`: `available: list[str]; panel: SeriesFrame; term_spread: SeriesFrame | None`. Register in `app.py`: `app.include_router(macro.router, prefix="/api/reports", tags=["reports"])`.
- [ ] **Step 4: GREEN** + ruff + mypy + `./scripts/gen_web_types.sh`.
- [ ] **Step 5: Page** `MacroPage.tsx` — `MultiSelect` over `available` (default VIX/UST10Y/UST3M) driving a query key; render `panel` via `TimeSeriesChart`; render `term_spread` via a second `TimeSeriesChart` when present. Mirror `FactorLabPage.tsx` structure. Page test mocks the query and asserts a chart renders.
- [ ] **Step 6: `npm run test` + `npm run build`; commit** — `feat(web): macro tab (series multiselect + term spread)`.

---

## Task 12: 信号集成优化器 (ensemble) tab

**Files:** add endpoint to `routers/reports.py` (or `routers/ensemble.py`); `EnsembleResponse` schema; `tests/web/test_ensemble_api.py`; `frontend/src/reports/ensemble/EnsemblePage.tsx` (+test); regen types.

**Interfaces:**
- `GET /api/reports/ensemble?lookback=252&window=252` → `EnsembleResponse{ equity: SeriesFrame, blend_weights: SeriesFrame, target_top: {labels: list[str], values: list[float]}, sum_w: float, gross: float }`. Source: `quant.reports.ensemble_lab(close, volume=, lookback=, window=)` returns `{equity, blend_weights, book, target_weights, max_position}`. `target_top` = the 15 largest-|w| names of `target_weights` (`tw.reindex(tw.abs().sort_values(ascending=False).head(15).index)`); `sum_w = float(tw.sum())`, `gross = float(tw.abs().sum())`. `equity`/`blend_weights` via `frame_to_series`.

- [ ] **Step 1: Failing test** — 200; `equity.series` has a "combo" key; `blend_weights` non-empty; `len(target_top.labels)==len(target_top.values)<=15`; `gross>=abs(sum_w)`.
- [ ] **Step 2–4:** RED → implement schema + endpoint (call `ensemble_lab` on the cached baseline `get_baseline()`) → GREEN + ruff + mypy + regen types.
- [ ] **Step 5: Page** — lookback (63/126/252) + window (126/252/504) selects → query; render `equity` (TimeSeriesChart), `blend_weights` (AreaChart), `target_top` (BarChart), and a caption `Σw = {sum_w} · gross = {gross}`. Page test asserts a rendered metric/chart. 
- [ ] **Step 6: test+build; commit** — `feat(web): ensemble+optimizer tab (blend area + target bars)`.

---

## Task 13: 研究记分板 (scoreboard) tab — **stack-segmented**

**Files:** `routers/scoreboard.py`; `ScoreboardResponse` schema; `tests/web/test_scoreboard_api.py`; `frontend/src/reports/scoreboard/ScoreboardPage.tsx` (+test); regen types.

**Interfaces:**
- `GET /api/reports/scoreboard` → `ScoreboardResponse{ scoreboard: Table, counts: {runs: int, families: int, passes: int}, staged_report_md: str, vault_factors: Table, vault_strategies: Table, vault_curves: SeriesFrame }` where `Table = {columns, rows}` (from `frame_to_table`).
  - `scoreboard` = `scoreboard(load_ledger(Path("research/ledger")))` — the DataFrame already has `stack` as its first column, sorted alpha→overlay→book then sharpe. Serialize as-is with `frame_to_table` (the `stack` column travels in the table; the page segments on it). Empty ledger → empty Table + zero counts.
  - `counts.passes` = number of `verdict=="PASS"` rows; `runs` = `int(sb['n_runs'].sum())`; `families` = `len(sb)`.
  - `staged_report_md` = `staged_alpha_report(load_ledger(...))` (markdown string) or `""` if empty.
  - vault_* from `vault_factor_table/vault_strategy_table` (Path `research/vault`) via `frame_to_table`; `vault_curves` = `vault_equity_curves(Path("research/vault"))` via `frame_to_series` (empty SeriesFrame if none).
  - **All wrapped so a missing `research/ledger` or `research/vault` yields empty structures, HTTP 200.**

- [ ] **Step 1: Failing test** — 200 on a repo with a `research/ledger`; `scoreboard.columns[0] == "stack"`; every value in the stack column ∈ {"alpha","overlay","book"}; `counts.families >= 1`. (If the test env has no ledger, assert the empty-shape path returns 200 with empty rows.)
- [ ] **Step 2–4:** RED → implement (guard every read in try/except → empty) → GREEN + ruff + mypy + regen.
- [ ] **Step 5: Page** `ScoreboardPage.tsx` — **segment the scoreboard by `stack`**: split rows by the `stack` column into alpha / overlay / book groups, render each as its own `DataTable` under a heading (`alpha (预测 edge)` / `overlay (风险覆盖 · PASS≠alpha,对裸 benchmark 读)` / `book (组合)`), in that order; never a single merged "N passed as alphas" number — show per-stack counts. Then a counts caption, the `staged_report_md` via `MarkdownView` (collapsible), and the vault section (two `DataTable`s + a `MultiSelect` over `vault_curves` columns driving a `TimeSeriesChart`). Empty states for no ledger / no vault. Page test mocks a sample with two stacks and asserts both stack headings render.
- [ ] **Step 6: test+build; commit** — `feat(web): scoreboard tab (stack-segmented ledger + staged report + vault)`.

---

## Task 14: 研究结论 (findings) + 更新日志 (changelog) tabs

**Files:** `routers/pages.py` (both endpoints); `FindingsResponse` + `ChangelogResponse` schemas; `tests/web/test_pages_api.py`; `frontend/src/reports/findings/FindingsPage.tsx`, `frontend/src/reports/changelog/ChangelogPage.tsx` (+tests); regen types.

**Interfaces:**
- `GET /api/reports/findings` → `FindingsResponse{ table: Table, notes_md: str }`. `table` = the same static 8-row findings DataFrame the Streamlit tab hardcodes (columns `方向/结论/状态/关键数字`), built server-side (copy the rows verbatim from `dashboard.py` tab_findings) via `frame_to_table`. `notes_md` = the trailing "延伸阅读…" markdown string.
- `GET /api/reports/changelog` → `ChangelogResponse{ markdown: str, present: bool }`. Reads `docs/changelog.md` (`present=False`, `markdown=""` if absent).

- [ ] **Step 1: Failing tests** — findings → 200, `table.columns == ["方向","结论","状态","关键数字"]`, 8 rows; changelog → 200, `present` true and non-empty markdown (repo has `docs/changelog.md`).
- [ ] **Step 2–4:** RED → implement both endpoints + schemas in `routers/pages.py`, register → GREEN + ruff + mypy + regen.
- [ ] **Step 5: Pages** — `FindingsPage`: `DataTable` + `MarkdownView(notes_md)`. `ChangelogPage`: `MarkdownView(markdown)` (or empty-state). Page tests assert table/markdown render.
- [ ] **Step 6: test+build; commit** — `feat(web): findings + changelog tabs`.

---

## Task 15: 行情与回测 (market) tab — candlestick + SMA backtest + data health

**Files:** `routers/market.py`; `MarketSymbolsResponse`/`BarsResponse`/`BacktestResponse`/`DataHealthResponse` schemas; `tests/web/test_market_api.py`; `frontend/src/components/CandlestickChart.tsx` (lightweight-charts) (+test); `frontend/src/reports/market/MarketPage.tsx` (+test); regen types.

**Interfaces:**
- `GET /api/reports/market/symbols` → `MarketSymbolsResponse{ symbols: list[str] }` — from the committed `CsvBarStore`: `us.stock.<code>` for each dir under `market_data/us/stock/`.
- `GET /api/reports/market/bars?symbol=us.stock.AAPL` → `BarsResponse{ ohlc: list[{time: str, open, high, low, close}], volume: list[{time, value}] }` — `CsvBarStore().read_bars(Symbol.parse(symbol),"1d")`, `time` = ISO date. (lightweight-charts wants `{time, open, high, low, close}`.)
- `GET /api/reports/market/backtest?symbol=&fast=20&slow=50` → `BacktestResponse{ equity: SeriesFrame, summary: {total_return, cagr, sharpe, sortino, max_drawdown} }` — `sma_backtest(bars, fast, slow, periods_per_year=252)` (vectorized offline engine; the web deploy has no `[nautilus]`). 422 if `fast>=slow`.
- `GET /api/reports/market/health` → `DataHealthResponse{ table: Table, n_ok: int }` — `data_health_table()` via `frame_to_table`; `n_ok` = count of `verdict=="ok"`.

- [ ] **Step 1: Failing tests** — symbols non-empty & each matches `us.stock.*`; bars for the first symbol has ohlc with keys time/open/high/low/close; backtest fast<slow → 200 with a `sharpe` in summary, fast>=slow → 422; health → 200 with `table.columns` including "verdict".
- [ ] **Step 2–4:** RED → implement `routers/market.py` + schemas (reuse `get_baseline` only where helpful; bars/symbols read `CsvBarStore` directly; `sma_backtest` from `quant.reports`) → GREEN + ruff + mypy + regen.
- [ ] **Step 5: Components + page.**
  - `CandlestickChart.tsx`: lightweight-charts is imperative — `useRef` + `useEffect(() => { const chart = createChart(el, {...}); const s = chart.addCandlestickSeries(); s.setData(ohlc); return () => chart.remove(); }, [ohlc])`. Prop `{ohlc}`. Test: renders a container div without throwing (mock `lightweight-charts`'s `createChart` in the test to avoid canvas needs, asserting it's called).
  - `MarketPage.tsx`: symbol `<select>` (from /symbols) → bars query → `CandlestickChart`; SMA fast/slow number inputs + a "run backtest" that enables the backtest query (guarded fast<slow) → summary `MetricCard`s + equity `TimeSeriesChart`; a "data health" button toggling the health query → `DataTable` + `n_ok` caption. Mirror the Streamlit tab's behavior. Page test mocks queries and asserts the symbol select + a chart render.
- [ ] **Step 6: test+build; commit** — `feat(web): market tab (candlestick + SMA backtest + data health)`.

---

## Task 16: Navigation wiring + final gate

**Files:** Modify `frontend/src/App.tsx` (sidebar nav + routes for all 7 reports); optionally a small `frontend/src/reports/registry.ts` (one list of `{path, label, element}` the sidebar and router both consume). Modify project `CLAUDE.md` if the tab list is documented.

- [ ] **Step 1:** Add routes + `NavLink`s for: 行情与回测 `/reports/market`, 因子风险实验室 `/reports/factor-lab`, 信号集成优化器 `/reports/ensemble`, 研究记分板 `/reports/scoreboard`, 宏观层 `/reports/macro`, 研究结论 `/reports/findings`, 更新日志 `/reports/changelog`. Keep the factor-lab default. Prefer a single `registry.ts` array driving both the sidebar and `<Routes>` so adding a report is one line (DRY).
- [ ] **Step 2:** `cd frontend && npm run test && npm run build` clean.
- [ ] **Step 3: Full gate** — `uv run pytest -q`, `uv run ruff check .`, `uv run mypy src`, `./scripts/gen_web_types.sh && git diff --exit-code frontend/src/api/schema.d.ts`, `npm run test`, `npm run build` — all green.
- [ ] **Step 4: Commit** — `feat(web): sidebar nav wires all migrated tabs`.

---

## Definition of Done

All six remaining Streamlit tabs are reachable in the React console with equivalent functionality; the scoreboard is stack-segmented (alpha/overlay/book, never conflated); the market tab shows real candlesticks; markdown tabs render via react-markdown; every endpoint tolerates missing data with a 200 empty-state; full local gate + CI (`quality` incl. `--extra web`, `frontend` job) green; types have zero drift.
