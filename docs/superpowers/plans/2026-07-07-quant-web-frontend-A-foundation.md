# Quant Web Frontend — Sub-project A (Foundation) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stand up a React (Vite+TS) research console served by a FastAPI backend that reuses the tested pure reporting module with zero business-logic rewrite, delivering the 因子风险实验室 report end-to-end.

**Architecture:** Three tiers, one seam. React (TanStack Query, param-driven refetch) → FastAPI (`src/quant/web/`, `[web]` extra) → `quant.reports` (UI-agnostic pure reporting module, moved from `quant.app.views`) → committed `market_data/` baseline (offline). Backend/frontend contract kept honest by Pydantic → OpenAPI → generated TS types.

**Tech Stack:** Python 3.11+, FastAPI, uvicorn, pydantic v2 (backend); Vite + React 18/19 + TypeScript, TanStack Query v5, openapi-typescript + openapi-fetch, Recharts, Vitest + React Testing Library (frontend); uv (both dev + fornax deploy).

## Global Constraints

- **Python 3.11+** (PEP 604 unions, `datetime.UTC`). Copied from spec/CLAUDE.md.
- **uv only** — no `pip install`. Backend deps go in `pyproject.toml` `[project.optional-dependencies] web`. On fornax, `uv sync --extra web` builds a project-local `.venv`; A never touches the conda `zc` env or `~/dataset`.
- **Ruff is the formatter and linter.** `uv run ruff format .` / `uv run ruff check .` must pass. Ruff's auto-formatting is intentional — do not revert it.
- **mypy is strict** (`disallow_untyped_defs = true`). Every public function in `src/quant/web/` needs full annotations. Gate: `uv run mypy src`.
- **Tests never hit the network.** All backend tests run on the committed `market_data/` baseline.
- **`quant.reports` logic is frozen** — the move is a pure rename; do not change any function body.
- **Canonical naming (`CONTEXT.md`).** `layer` is reserved for the data axis L0/L1/L2; `stack` is the strategy axis alpha/overlay/book. Never name a software tier a "layer" — in code, docstrings, comments, commit messages, and identifiers use **tier** for architecture and **module** for `quant.reports`/`quant.web`. Align any new term to `CONTEXT.md` before writing it.
- **Frontend lives in `frontend/`** at the repo root with its own `package.json`/lockfile; `frontend/node_modules/` and `frontend/dist/` are gitignored. `frontend/src/api/schema.d.ts` (generated) **is committed** so CI can diff it.
- **Commit after every task** (each task ends green).

---

## File Structure

**Backend refactor (Task 1):**
- Move `src/quant/app/views.py` → `src/quant/reports.py` (module). Update all importers.

**Backend new package `src/quant/web/` (Tasks 2–5):**
- `src/quant/web/__init__.py` — package marker.
- `src/quant/web/serialize.py` — DataFrame → chart-ready JSON helpers (`frame_to_series`, `matrix_to_heatmap`). One responsibility: serialization.
- `src/quant/web/schemas.py` — Pydantic response models. One responsibility: the wire contract.
- `src/quant/web/deps.py` — baseline-load cache + data-root seam. One responsibility: data access for the web tier.
- `src/quant/web/routers/__init__.py`
- `src/quant/web/routers/reports.py` — `/api/reports/factor-lab` endpoint + `build_factor_lab_response`. One responsibility: report endpoints.
- `src/quant/web/app.py` — FastAPI factory: CORS, mount router, serve built SPA. One responsibility: app assembly.

**Frontend `frontend/` (Tasks 6–8):**
- Config: `package.json`, `tsconfig.json`, `tsconfig.node.json`, `vite.config.ts`, `index.html`, `.gitignore`.
- `src/main.tsx` — QueryClientProvider + router mount.
- `src/App.tsx` — shell: sidebar nav + routed content.
- `src/api/schema.d.ts` — generated types (committed).
- `src/api/client.ts` — openapi-fetch client + typed `factorLabQuery` options.
- `src/components/MetricCard.tsx`, `DataTable.tsx`, `TimeSeriesChart.tsx`, `Heatmap.tsx`, `ParamControls.tsx` — shared kit.
- `src/reports/factor-lab/FactorLabPage.tsx` — the proving-slice page.
- Tests colocated: `src/components/*.test.tsx`, `src/reports/factor-lab/FactorLabPage.test.tsx`.

**Glue (Task 9):**
- `scripts/gen_web_types.sh` — dump OpenAPI → regenerate TS types (contract check).
- `scripts/fornax_web` — deploy to fornax.
- `pyproject.toml` — add `[web]` extra + package inclusion.
- `.gitignore` — frontend artifacts.
- `CLAUDE.md` — add the web commands block.

---

## Task 1: Move `quant.app.views` → `quant.reports`

Pure rename fixing the wrong-direction dependency (`quant.web` must not import `quant.app`). No logic change.

**Files:**
- Move: `src/quant/app/views.py` → `src/quant/reports.py`
- Modify: `src/quant/cli.py` (1 import), `src/quant/app/dashboard.py` (5 imports + docstring)
- Test (modify imports only): `tests/app/test_app_views.py`, `tests/vault/test_vault_views.py`, `tests/app/test_dashboard.py`, `tests/data/test_health.py`

**Interfaces:**
- Produces: module `quant.reports` exposing `factor_lab(close, *, volume=None, fit="ols", lookback=252) -> dict[str, object]`, `ensemble_lab`, `sma_backtest`, `momentum_ls_book`, `reversal_ls_book`, `vault_factor_table`, `vault_strategy_table`, `vault_equity_curves`, `data_health_table` — identical signatures to the old `quant.app.views`.

- [x] **Step 1: Move the file with git**

```bash
git mv src/quant/app/views.py src/quant/reports.py
```

- [x] **Step 2: Rewrite the importers**

Update every import site from `quant.app.views` to `quant.reports`:

```bash
grep -rl 'quant\.app\.views' src/ tests/
```

Then edit each hit. Exact edits:
- `src/quant/cli.py`: `from quant.app.views import ensemble_lab` → `from quant.reports import ensemble_lab`
- `src/quant/app/dashboard.py`: replace all 5 occurrences of `from quant.app.views import ...` with `from quant.reports import ...`; in the module docstring replace `:mod:\`quant.app.views\`` with `:mod:\`quant.reports\``.
- `tests/app/test_app_views.py`: `from quant.app.views import ensemble_lab, factor_lab, sma_backtest` → `from quant.reports import ensemble_lab, factor_lab, sma_backtest`; update the module docstring reference.
- `tests/vault/test_vault_views.py`: `from quant.app.views import vault_equity_curves, vault_factor_table, vault_strategy_table` → `from quant.reports import ...`
- `tests/app/test_dashboard.py`: update the docstring reference `quant.app.views` → `quant.reports`.
- `tests/data/test_health.py`: `from quant.app.views import data_health_table` → `from quant.reports import data_health_table`.

- [x] **Step 3: Verify no stale references remain**

Run: `grep -rn 'quant\.app\.views\|app\.views' src/ tests/`
Expected: no output (empty).

- [x] **Step 4: Run the affected tests + full suite**

Run: `uv run pytest tests/app/test_app_views.py tests/vault/test_vault_views.py tests/app/test_dashboard.py tests/data/test_health.py -q`
Expected: PASS.

Run: `uv run pytest -q && uv run ruff check . && uv run mypy src`
Expected: all green (no logic changed, so parity is exact).

- [x] **Step 5: Commit**

```bash
git add -A
git commit -m "refactor: move quant.app.views -> quant.reports (UI-agnostic reporting module)"
```

---

## Task 2: `[web]` extra + serialization helpers

`serialize.py` is the only new business logic: turn the DataFrame-laden dicts from `quant.reports` into chart-ready JSON. TDD it against synthetic frames (no baseline needed).

**Files:**
- Modify: `pyproject.toml` (add `[web]` extra + include `quant.web` package)
- Create: `src/quant/web/__init__.py`, `src/quant/web/serialize.py`
- Test: `tests/web/__init__.py`, `tests/web/test_serialize.py`

**Interfaces:**
- Produces:
  - `frame_to_series(df: pd.DataFrame) -> dict[str, object]` → `{"index": list[str], "series": dict[str, list[float | None]]}`. `index` are ISO date strings (`YYYY-MM-DD`); NaN cells become `None`.
  - `matrix_to_heatmap(df: pd.DataFrame) -> dict[str, object]` → `{"labels": list[str], "matrix": list[list[float]]}` (square matrix from `df.columns` × rows).

- [x] **Step 1: Add the `[web]` extra to pyproject.toml**

Under `[project.optional-dependencies]` add:

```toml
web = [
    "fastapi>=0.115",
    "uvicorn[standard]>=0.30",
]
```

Ensure the package is discoverable (the repo already packages `quant.*`; if there is an explicit `[tool.setuptools.packages.find]` or hatch include, confirm `quant.web` is covered by the existing `src/quant` glob — no change needed if it globs `quant*`).

Run: `uv sync --extra web`
Expected: resolves and installs fastapi + uvicorn into the project venv.

- [x] **Step 2: Write the failing serialization test**

Create `tests/web/__init__.py` (empty) and `tests/web/test_serialize.py`:

```python
"""Spec for the web serialization module: DataFrame -> chart-ready JSON."""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.web.serialize import frame_to_series, matrix_to_heatmap


def test_frame_to_series_iso_dates_and_columns() -> None:
    idx = pd.to_datetime(["2020-01-02", "2020-01-03"], utc=True)
    df = pd.DataFrame({"total": [1.0, 2.0], "factor": [0.5, 1.5]}, index=idx)

    out = frame_to_series(df)

    assert out["index"] == ["2020-01-02", "2020-01-03"]
    assert out["series"]["total"] == [1.0, 2.0]
    assert out["series"]["factor"] == [0.5, 1.5]


def test_frame_to_series_nan_becomes_none() -> None:
    idx = pd.to_datetime(["2020-01-02", "2020-01-03"], utc=True)
    df = pd.DataFrame({"x": [np.nan, 3.0]}, index=idx)

    out = frame_to_series(df)

    assert out["series"]["x"] == [None, 3.0]


def test_matrix_to_heatmap_is_square_and_labeled() -> None:
    df = pd.DataFrame(
        [[1.0, 0.2], [0.2, 1.0]], index=["mom", "value"], columns=["mom", "value"]
    )

    out = matrix_to_heatmap(df)

    assert out["labels"] == ["mom", "value"]
    assert out["matrix"] == [[1.0, 0.2], [0.2, 1.0]]
```

- [x] **Step 3: Run to verify failure**

Run: `uv run pytest tests/web/test_serialize.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'quant.web'`.

- [x] **Step 4: Implement serialize.py**

Create `src/quant/web/__init__.py` (empty). Create `src/quant/web/serialize.py`:

```python
"""Turn ``quant.reports`` DataFrame outputs into chart-ready JSON.

The only new logic in the web tier. Dates become ``YYYY-MM-DD`` strings and NaNs
become ``None`` so the payload is valid JSON that charting libraries consume directly.
"""

from __future__ import annotations

import math

import pandas as pd


def _iso_index(df: pd.DataFrame) -> list[str]:
    return [pd.Timestamp(i).date().isoformat() for i in df.index]


def _clean(value: object) -> float | None:
    number = float(value)  # type: ignore[arg-type]
    return None if math.isnan(number) else number


def frame_to_series(df: pd.DataFrame) -> dict[str, object]:
    """A time-indexed frame -> ``{index: [iso], series: {col: [float|None]}}``."""
    return {
        "index": _iso_index(df),
        "series": {str(col): [_clean(v) for v in df[col]] for col in df.columns},
    }


def matrix_to_heatmap(df: pd.DataFrame) -> dict[str, object]:
    """A square (labels x labels) frame -> ``{labels: [...], matrix: [[...]]}``."""
    return {
        "labels": [str(c) for c in df.columns],
        "matrix": [[float(v) for v in row] for row in df.to_numpy()],
    }
```

- [x] **Step 5: Run to verify pass + lint/type**

Run: `uv run pytest tests/web/test_serialize.py -q`
Expected: PASS (3 passed).

Run: `uv run ruff format src/quant/web tests/web && uv run ruff check src/quant/web tests/web && uv run mypy src/quant/web`
Expected: green.

- [x] **Step 6: Commit**

```bash
git add pyproject.toml uv.lock src/quant/web/__init__.py src/quant/web/serialize.py tests/web/
git commit -m "feat(web): [web] extra + DataFrame->JSON serialization helpers"
```

---

## Task 3: Response schemas (Pydantic contract)

Define the typed wire contract for the factor-lab report. This is what becomes the OpenAPI schema and the generated TS types.

**Files:**
- Create: `src/quant/web/schemas.py`
- Test: `tests/web/test_schemas.py`

**Interfaces:**
- Produces (all `pydantic.BaseModel`):
  - `SeriesFrame`: `index: list[str]`, `series: dict[str, list[float | None]]`
  - `Heatmap`: `labels: list[str]`, `matrix: list[list[float]]`
  - `FactorSummary`: `total: float`, `factor: float`, `specific: float`, `factor_share: float | None`
  - `Deployability`: `annual_turnover: float`, `capacity_usd: float | None = None`
  - `Transient`: `name: str`, `oos_explained: float`, `baseline: float`
  - `FactorLabResponse`: `n_names: int`, `start: str`, `end: str`, `factor_names: list[str]`, `summary: FactorSummary`, `deployability: Deployability`, `decay_gate: str`, `attribution_cum: SeriesFrame`, `by_factor: SeriesFrame`, `factor_cov: Heatmap`, `transient: Transient | None`

- [x] **Step 1: Write the failing schema test**

Create `tests/web/test_schemas.py`:

```python
"""Spec for the web response schemas."""

from __future__ import annotations

from quant.web.schemas import FactorLabResponse, SeriesFrame


def test_series_frame_accepts_none_cells() -> None:
    sf = SeriesFrame(index=["2020-01-02"], series={"x": [None]})
    assert sf.series["x"] == [None]


def test_factor_lab_response_round_trips() -> None:
    payload = {
        "n_names": 3,
        "start": "2004-01-02",
        "end": "2026-06-30",
        "factor_names": ["mom", "value"],
        "summary": {"total": 1.0, "factor": 0.4, "specific": 0.6, "factor_share": 0.4},
        "deployability": {"annual_turnover": 5.0, "capacity_usd": 1.0e7},
        "decay_gate": "pass",
        "attribution_cum": {"index": ["2004-01-02"], "series": {"total": [0.0]}},
        "by_factor": {"index": ["2004-01-02"], "series": {"mom": [0.0]}},
        "factor_cov": {"labels": ["mom", "value"], "matrix": [[1.0, 0.0], [0.0, 1.0]]},
        "transient": None,
    }
    resp = FactorLabResponse.model_validate(payload)
    assert resp.n_names == 3
    assert resp.deployability.capacity_usd == 1.0e7
    assert resp.transient is None
```

- [x] **Step 2: Run to verify failure**

Run: `uv run pytest tests/web/test_schemas.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'quant.web.schemas'`.

- [x] **Step 3: Implement schemas.py**

Create `src/quant/web/schemas.py`:

```python
"""Typed wire contract for the web reports — source of the OpenAPI schema."""

from __future__ import annotations

from pydantic import BaseModel


class SeriesFrame(BaseModel):
    """A time-indexed set of aligned series for a line chart."""

    index: list[str]
    series: dict[str, list[float | None]]


class Heatmap(BaseModel):
    """A square labelled matrix for a heatmap."""

    labels: list[str]
    matrix: list[list[float]]


class FactorSummary(BaseModel):
    total: float
    factor: float
    specific: float
    factor_share: float | None


class Deployability(BaseModel):
    annual_turnover: float
    capacity_usd: float | None = None


class Transient(BaseModel):
    name: str
    oos_explained: float
    baseline: float


class FactorLabResponse(BaseModel):
    """The full 因子风险实验室 payload."""

    n_names: int
    start: str
    end: str
    factor_names: list[str]
    summary: FactorSummary
    deployability: Deployability
    decay_gate: str
    attribution_cum: SeriesFrame
    by_factor: SeriesFrame
    factor_cov: Heatmap
    transient: Transient | None
```

- [x] **Step 4: Run to verify pass + type**

Run: `uv run pytest tests/web/test_schemas.py -q`
Expected: PASS (2 passed).

Run: `uv run mypy src/quant/web && uv run ruff check src/quant/web`
Expected: green.

- [x] **Step 5: Commit**

```bash
git add src/quant/web/schemas.py tests/web/test_schemas.py
git commit -m "feat(web): Pydantic response schemas for factor-lab report"
```

---

## Task 4: Baseline access dependency

Cache the committed baseline once per process (replacing Streamlit's `@st.cache_data`), and expose a data-root seam (for A always the committed baseline).

**Files:**
- Create: `src/quant/web/deps.py`
- Test: `tests/web/test_deps.py`

**Interfaces:**
- Produces: `get_baseline() -> dict[str, pd.DataFrame]` — returns panels with at least `"close"` and `"volume"` keys, cached (same object on repeat calls). Backed by `quant.data.baseline.load_us_stock_panels`.

- [x] **Step 1: Write the failing test**

Create `tests/web/test_deps.py`:

```python
"""Spec for the web baseline dependency (offline, cached)."""

from __future__ import annotations

import pandas as pd

from quant.web.deps import get_baseline


def test_get_baseline_returns_close_and_volume_panels() -> None:
    get_baseline.cache_clear()
    panels = get_baseline()

    assert "close" in panels
    assert isinstance(panels["close"], pd.DataFrame)
    assert panels["close"].shape[1] > 0  # at least one ticker


def test_get_baseline_is_cached() -> None:
    get_baseline.cache_clear()
    first = get_baseline()
    second = get_baseline()
    assert first is second  # cached object, not recomputed
```

- [x] **Step 2: Run to verify failure**

Run: `uv run pytest tests/web/test_deps.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'quant.web.deps'`.

- [x] **Step 3: Implement deps.py**

Create `src/quant/web/deps.py`:

```python
"""Data access for the web tier — cached, offline, committed baseline.

For sub-project A the data root is always the committed ``market_data/`` baseline
(synced to fornax via ``git push``, never read from ``~/dataset``). The root argument
is the forward-looking seam for sub-project B's live fornax data.
"""

from __future__ import annotations

from functools import lru_cache

import pandas as pd


@lru_cache(maxsize=1)
def get_baseline() -> dict[str, pd.DataFrame]:
    """Load the committed US-stock panels once per process (close/open/volume)."""
    from quant.data.baseline import load_us_stock_panels

    return load_us_stock_panels()
```

- [x] **Step 4: Run to verify pass**

Run: `uv run pytest tests/web/test_deps.py -q`
Expected: PASS (2 passed).

Run: `uv run mypy src/quant/web && uv run ruff check src/quant/web`
Expected: green.

- [x] **Step 5: Commit**

```bash
git add src/quant/web/deps.py tests/web/test_deps.py
git commit -m "feat(web): cached committed-baseline dependency"
```

---

## Task 5: Report endpoint + FastAPI app

Wire the endpoint that calls `quant.reports.factor_lab`, serializes via Task 2 into the Task 3 schema, and assemble the FastAPI app (CORS + router + SPA serving).

**Files:**
- Create: `src/quant/web/routers/__init__.py`, `src/quant/web/routers/reports.py`, `src/quant/web/app.py`
- Test: `tests/web/test_reports_api.py`

**Interfaces:**
- Consumes: `quant.reports.factor_lab`, `quant.web.deps.get_baseline`, `quant.web.serialize.*`, `quant.web.schemas.*`
- Produces:
  - `build_factor_lab_response(lab: dict[str, object]) -> FactorLabResponse` (in `routers/reports.py`)
  - `router` (APIRouter) with `GET /factor-lab?fit=&lookback=` → `FactorLabResponse`
  - `create_app() -> FastAPI` and module-level `app` (in `app.py`); endpoint path `GET /api/reports/factor-lab`

- [x] **Step 1: Write the failing API test**

Create `tests/web/test_reports_api.py`:

```python
"""Spec for the factor-lab report endpoint — offline via TestClient."""

from __future__ import annotations

from fastapi.testclient import TestClient

from quant.web.app import create_app


def _client() -> TestClient:
    return TestClient(create_app())


def test_factor_lab_endpoint_returns_schema_valid_payload() -> None:
    resp = _client().get("/api/reports/factor-lab", params={"fit": "ols", "lookback": 252})

    assert resp.status_code == 200
    body = resp.json()
    assert body["n_names"] > 0
    assert len(body["factor_names"]) == len(body["factor_cov"]["labels"])
    assert set(body["attribution_cum"]["series"]) == {"total", "factor", "specific"}
    assert len(body["attribution_cum"]["index"]) == len(
        body["attribution_cum"]["series"]["total"]
    )
    assert isinstance(body["decay_gate"], str)


def test_factor_lab_rejects_bad_fit() -> None:
    resp = _client().get("/api/reports/factor-lab", params={"fit": "banana"})
    assert resp.status_code == 422  # Literal validation
```

- [x] **Step 2: Run to verify failure**

Run: `uv run pytest tests/web/test_reports_api.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'quant.web.app'`.

- [x] **Step 3: Implement the router**

Create `src/quant/web/routers/__init__.py` (empty). Create `src/quant/web/routers/reports.py`:

```python
"""Report endpoints — call the reporting module, serialize, return the typed schema."""

from __future__ import annotations

from typing import Literal, cast

import pandas as pd
from fastapi import APIRouter

from quant.reports import factor_lab
from quant.web.deps import get_baseline
from quant.web.schemas import (
    Deployability,
    FactorLabResponse,
    FactorSummary,
    Heatmap,
    SeriesFrame,
    Transient,
)
from quant.web.serialize import frame_to_series, matrix_to_heatmap

router = APIRouter()


def build_factor_lab_response(lab: dict[str, object]) -> FactorLabResponse:
    """Map the ``factor_lab`` dict onto the wire schema."""
    summary = cast("dict[str, object]", lab["summary"])
    dep = cast("dict[str, object]", lab["deployability"])
    tf = cast("dict[str, object] | None", lab["transient"])

    share = summary["factor_share"]
    factor_share = None if share is None or pd.isna(cast("float", share)) else float(cast("float", share))

    return FactorLabResponse(
        n_names=int(cast("int", lab["n_names"])),
        start=pd.Timestamp(cast("pd.Timestamp", lab["start"])).date().isoformat(),
        end=pd.Timestamp(cast("pd.Timestamp", lab["end"])).date().isoformat(),
        factor_names=[str(x) for x in cast("list[object]", lab["factor_names"])],
        summary=FactorSummary(
            total=float(cast("float", summary["total"])),
            factor=float(cast("float", summary["factor"])),
            specific=float(cast("float", summary["specific"])),
            factor_share=factor_share,
        ),
        deployability=Deployability(
            annual_turnover=float(cast("float", dep["annual_turnover"])),
            capacity_usd=(
                float(cast("float", dep["capacity_usd"])) if "capacity_usd" in dep else None
            ),
        ),
        decay_gate=str(lab["decay_gate"]),
        attribution_cum=SeriesFrame.model_validate(
            frame_to_series(cast("pd.DataFrame", lab["attribution_cum"]))
        ),
        by_factor=SeriesFrame.model_validate(
            frame_to_series(cast("pd.DataFrame", lab["by_factor"]))
        ),
        factor_cov=Heatmap.model_validate(
            matrix_to_heatmap(cast("pd.DataFrame", lab["factor_cov"]))
        ),
        transient=(
            None
            if tf is None
            else Transient(
                name=str(tf["name"]),
                oos_explained=float(cast("float", tf["oos_explained"])),
                baseline=float(cast("float", tf["baseline"])),
            )
        ),
    )


@router.get("/factor-lab", response_model=FactorLabResponse)
def factor_lab_report(
    fit: Literal["ols", "gls"] = "ols", lookback: int = 252
) -> FactorLabResponse:
    """F1/F3/F4/F5 on the committed US-stock baseline (offline)."""
    panels = get_baseline()
    lab = factor_lab(
        panels["close"], volume=panels.get("volume"), fit=fit, lookback=lookback
    )
    return build_factor_lab_response(lab)
```

- [x] **Step 4: Implement the app factory**

Create `src/quant/web/app.py`:

```python
"""FastAPI app: CORS for local dev, report routers, and SPA serving in prod."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from quant.web.routers import reports

# repo root = src/quant/web/app.py -> parents[3]
_FRONTEND_DIST = Path(__file__).resolve().parents[3] / "frontend" / "dist"


def create_app() -> FastAPI:
    app = FastAPI(title="quant web", version="0.1.0")

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(reports.router, prefix="/api/reports", tags=["reports"])

    # Serve the built SPA (prod). API routes are registered first, so they win.
    # The catch-all returns index.html for client-side routes so deep-link refresh works.
    if _FRONTEND_DIST.is_dir():

        @app.get("/{full_path:path}")
        def spa(full_path: str) -> FileResponse:
            candidate = _FRONTEND_DIST / full_path
            if full_path and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(_FRONTEND_DIST / "index.html")

    return app


app = create_app()
```

- [x] **Step 5: Run to verify pass + lint/type + full suite**

Run: `uv run pytest tests/web/test_reports_api.py -q`
Expected: PASS (2 passed).

Run: `uv run ruff format src/quant/web tests/web && uv run ruff check src/quant/web tests/web && uv run mypy src/quant/web`
Expected: green.

Run: `uv run pytest -q`
Expected: whole suite green.

- [x] **Step 6: Smoke the live server manually (optional but recommended)**

Run: `uv run uvicorn quant.web.app:app --port 8000 &` then `curl -s localhost:8000/api/reports/factor-lab?fit=gls | head -c 300` then `curl -s localhost:8000/openapi.json | head -c 200`; kill the server.
Expected: JSON payload + an OpenAPI document.

- [x] **Step 7: Commit**

```bash
git add src/quant/web/routers/ src/quant/web/app.py tests/web/test_reports_api.py
git commit -m "feat(web): factor-lab report endpoint + FastAPI app (CORS + SPA serving)"
```

---

## Task 6: Frontend scaffold + typed API client + contract check

Vite React-TS app, QueryClientProvider, generated types from the live OpenAPI, and the type-drift check.

**Files:**
- Create: `frontend/package.json`, `frontend/tsconfig.json`, `frontend/tsconfig.node.json`, `frontend/vite.config.ts`, `frontend/index.html`, `frontend/.gitignore`
- Create: `frontend/src/main.tsx`, `frontend/src/App.tsx`, `frontend/src/api/client.ts`, `frontend/src/api/schema.d.ts` (generated)
- Create: `scripts/gen_web_types.sh`

**Interfaces:**
- Produces: `apiClient` (openapi-fetch client over generated `paths`); `factorLabQueryOptions(params) -> queryOptions` returning typed `FactorLabResponse`. Frontend type `FactorLabResponse = paths["/api/reports/factor-lab"]["get"]["responses"]["200"]["content"]["application/json"]`.

- [x] **Step 1: Scaffold the Vite React-TS app**

Run:
```bash
cd frontend 2>/dev/null || (mkdir -p ../frontend && cd ../frontend)
```
Create `frontend/package.json`:

```json
{
  "name": "quant-web-frontend",
  "private": true,
  "version": "0.1.0",
  "type": "module",
  "scripts": {
    "dev": "vite",
    "build": "tsc -b && vite build",
    "preview": "vite preview",
    "test": "vitest run",
    "gen:types": "openapi-typescript ../openapi.json -o src/api/schema.d.ts"
  },
  "dependencies": {
    "@tanstack/react-query": "^5.90.0",
    "openapi-fetch": "^0.13.0",
    "react": "^18.3.1",
    "react-dom": "^18.3.1",
    "react-router-dom": "^6.28.0",
    "recharts": "^2.13.0"
  },
  "devDependencies": {
    "@testing-library/jest-dom": "^6.6.0",
    "@testing-library/react": "^16.1.0",
    "@types/react": "^18.3.12",
    "@types/react-dom": "^18.3.1",
    "@vitejs/plugin-react": "^4.3.4",
    "jsdom": "^25.0.1",
    "openapi-typescript": "^7.4.0",
    "typescript": "^5.6.3",
    "vite": "^6.0.0",
    "vitest": "^2.1.8"
  }
}
```

Create `frontend/.gitignore`:
```
node_modules/
dist/
```

Create `frontend/index.html`:
```html
<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>Quant Research Console</title>
  </head>
  <body>
    <div id="root"></div>
    <script type="module" src="/src/main.tsx"></script>
  </body>
</html>
```

Create `frontend/tsconfig.json`:
```json
{
  "compilerOptions": {
    "target": "ES2022",
    "useDefineForClassFields": true,
    "lib": ["ES2022", "DOM", "DOM.Iterable"],
    "module": "ESNext",
    "skipLibCheck": true,
    "moduleResolution": "bundler",
    "resolveJsonModule": true,
    "isolatedModules": true,
    "noEmit": true,
    "jsx": "react-jsx",
    "strict": true,
    "noUnusedLocals": true,
    "noUnusedParameters": true,
    "types": ["vitest/globals", "@testing-library/jest-dom"]
  },
  "include": ["src"],
  "references": [{ "path": "./tsconfig.node.json" }]
}
```

Create `frontend/tsconfig.node.json`:
```json
{
  "compilerOptions": {
    "composite": true,
    "skipLibCheck": true,
    "module": "ESNext",
    "moduleResolution": "bundler",
    "allowSyntheticDefaultImports": true,
    "strict": true,
    "noEmit": true
  },
  "include": ["vite.config.ts"]
}
```

Create `frontend/vite.config.ts`:
```typescript
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": "http://localhost:8000",
    },
  },
  test: {
    globals: true,
    environment: "jsdom",
    setupFiles: ["./src/test-setup.ts"],
  },
});
```

Create `frontend/src/test-setup.ts`:
```typescript
import "@testing-library/jest-dom/vitest";
```

- [x] **Step 2: Install deps**

Run: `cd frontend && npm install`
Expected: `node_modules/` populated, no peer errors that block install.

- [x] **Step 3: Generate the API types from the live schema**

Create `scripts/gen_web_types.sh` (repo root):
```bash
#!/usr/bin/env bash
# Dump the FastAPI OpenAPI schema and regenerate the frontend TS types.
# Run from the repo root. Used both to (re)generate and as a CI drift check.
set -euo pipefail
uv run python -c "import json; from quant.web.app import app; print(json.dumps(app.openapi()))" > openapi.json
( cd frontend && npm run gen:types )
rm -f openapi.json
```

Run: `chmod +x scripts/gen_web_types.sh && ./scripts/gen_web_types.sh`
Expected: writes `frontend/src/api/schema.d.ts` containing a `paths` interface with `/api/reports/factor-lab`.

- [x] **Step 4: Write the typed API client**

Create `frontend/src/api/client.ts`:
```typescript
import { queryOptions } from "@tanstack/react-query";
import createClient from "openapi-fetch";
import type { paths } from "./schema";

export const apiClient = createClient<paths>({ baseUrl: "" });

export type FactorLabResponse =
  paths["/api/reports/factor-lab"]["get"]["responses"]["200"]["content"]["application/json"];

export type Fit = "ols" | "gls";

export function factorLabQueryOptions(params: { fit: Fit; lookback: number }) {
  return queryOptions({
    queryKey: ["factor-lab", params.fit, params.lookback] as const,
    queryFn: async (): Promise<FactorLabResponse> => {
      const { data, error } = await apiClient.GET("/api/reports/factor-lab", {
        params: { query: { fit: params.fit, lookback: params.lookback } },
      });
      if (error) throw new Error("factor-lab request failed");
      return data;
    },
  });
}
```

The app shell (`App.tsx`) and entrypoint (`main.tsx`) reference `FactorLabPage`, which
does not exist until Task 8 — so they are created in Task 8 (their full code lives there),
keeping Task 6 self-contained and compilable. Task 6 commits only scaffold + client + types.

- [x] **Step 5: Commit the scaffold (config + client + generated types only)**

```bash
git add frontend/package.json frontend/package-lock.json frontend/tsconfig*.json \
  frontend/vite.config.ts frontend/index.html frontend/.gitignore \
  frontend/src/test-setup.ts frontend/src/api/ scripts/gen_web_types.sh
git commit -m "feat(web): frontend scaffold (Vite+React+TS) + typed openapi-fetch client + type-gen script"
```

---

## Task 7: Shared component kit

The reusable primitives every report composes. Each is a pure, prop-driven component with a Vitest render test.

**Files:**
- Create: `frontend/src/components/MetricCard.tsx`, `DataTable.tsx`, `TimeSeriesChart.tsx`, `Heatmap.tsx`, `ParamControls.tsx`
- Test: `frontend/src/components/MetricCard.test.tsx`, `Heatmap.test.tsx`, `TimeSeriesChart.test.tsx`

**Interfaces:**
- Produces:
  - `MetricCard({ label, value, hint? })`
  - `TimeSeriesChart({ frame, height? })` where `frame: { index: string[]; series: Record<string, (number | null)[]> }`
  - `Heatmap({ labels, matrix })`
  - `ParamControls({ fit, lookback, onFit, onLookback })`
  - `DataTable({ columns, rows })`

- [x] **Step 1: Write failing component tests**

Create `frontend/src/components/MetricCard.test.tsx`:
```typescript
import { render, screen } from "@testing-library/react";
import { MetricCard } from "./MetricCard";

test("renders label and value", () => {
  render(<MetricCard label="因子 PnL 占比" value="40%" />);
  expect(screen.getByText("因子 PnL 占比")).toBeInTheDocument();
  expect(screen.getByText("40%")).toBeInTheDocument();
});
```

Create `frontend/src/components/Heatmap.test.tsx`:
```typescript
import { render, screen } from "@testing-library/react";
import { Heatmap } from "./Heatmap";

test("renders a cell per matrix entry with labels", () => {
  render(<Heatmap labels={["mom", "value"]} matrix={[[1, 0.2], [0.2, 1]]} />);
  expect(screen.getAllByText("mom").length).toBeGreaterThan(0);
  expect(screen.getByText("1.00e+0")).toBeInTheDocument();
});
```

Create `frontend/src/components/TimeSeriesChart.test.tsx`:
```typescript
import { render } from "@testing-library/react";
import { TimeSeriesChart } from "./TimeSeriesChart";

test("renders without crashing given a frame", () => {
  const frame = { index: ["2020-01-02", "2020-01-03"], series: { total: [0, 1] } };
  const { container } = render(<TimeSeriesChart frame={frame} />);
  expect(container).toBeTruthy();
});
```

- [x] **Step 2: Run to verify failure**

Run: `cd frontend && npm run test`
Expected: FAIL — modules not found.

- [x] **Step 3: Implement the components**

Create `frontend/src/components/MetricCard.tsx`:
```typescript
export function MetricCard({
  label,
  value,
  hint,
}: {
  label: string;
  value: string;
  hint?: string;
}) {
  return (
    <div
      style={{ border: "1px solid #e5e7eb", borderRadius: 8, padding: "12px 16px", minWidth: 140 }}
      title={hint}
    >
      <div style={{ fontSize: 12, color: "#6b7280" }}>{label}</div>
      <div style={{ fontSize: 22, fontWeight: 600 }}>{value}</div>
    </div>
  );
}
```

Create `frontend/src/components/TimeSeriesChart.tsx`:
```typescript
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

type Frame = { index: string[]; series: Record<string, (number | null)[]> };
const COLORS = ["#2563eb", "#dc2626", "#059669", "#d97706", "#7c3aed", "#0891b2"];

export function TimeSeriesChart({ frame, height = 320 }: { frame: Frame; height?: number }) {
  const keys = Object.keys(frame.series);
  const data = frame.index.map((date, i) => {
    const row: Record<string, string | number | null> = { date };
    for (const k of keys) row[k] = frame.series[k][i];
    return row;
  });
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={data} margin={{ top: 8, right: 16, bottom: 8, left: 0 }}>
        <CartesianGrid strokeDasharray="3 3" />
        <XAxis dataKey="date" minTickGap={48} />
        <YAxis width={56} />
        <Tooltip />
        <Legend />
        {keys.map((k, i) => (
          <Line key={k} type="monotone" dataKey={k} stroke={COLORS[i % COLORS.length]} dot={false} />
        ))}
      </LineChart>
    </ResponsiveContainer>
  );
}
```

Create `frontend/src/components/Heatmap.tsx`:
```typescript
export function Heatmap({ labels, matrix }: { labels: string[]; matrix: number[][] }) {
  return (
    <table style={{ borderCollapse: "collapse", fontSize: 12 }}>
      <thead>
        <tr>
          <th />
          {labels.map((l) => (
            <th key={l} style={{ padding: 4 }}>
              {l}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {matrix.map((row, r) => (
          <tr key={labels[r]}>
            <th style={{ padding: 4, textAlign: "right" }}>{labels[r]}</th>
            {row.map((v, c) => (
              <td key={c} style={{ padding: 4, textAlign: "right", fontVariantNumeric: "tabular-nums" }}>
                {v.toExponential(2)}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
```

Create `frontend/src/components/DataTable.tsx`:
```typescript
export function DataTable({
  columns,
  rows,
}: {
  columns: string[];
  rows: (string | number)[][];
}) {
  return (
    <table style={{ borderCollapse: "collapse", fontSize: 13, width: "100%" }}>
      <thead>
        <tr>
          {columns.map((c) => (
            <th key={c} style={{ textAlign: "left", borderBottom: "1px solid #e5e7eb", padding: 6 }}>
              {c}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((row, i) => (
          <tr key={i}>
            {row.map((cell, j) => (
              <td key={j} style={{ padding: 6, borderBottom: "1px solid #f3f4f6" }}>
                {cell}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
```

Create `frontend/src/components/ParamControls.tsx`:
```typescript
import type { Fit } from "../api/client";

const LOOKBACKS = [63, 126, 252];

export function ParamControls({
  fit,
  lookback,
  onFit,
  onLookback,
}: {
  fit: Fit;
  lookback: number;
  onFit: (f: Fit) => void;
  onLookback: (n: number) => void;
}) {
  return (
    <div style={{ display: "flex", gap: 24, alignItems: "center", marginBottom: 16 }}>
      <label>
        风险模型拟合:{" "}
        <select value={fit} onChange={(e) => onFit(e.target.value as Fit)}>
          <option value="ols">ols</option>
          <option value="gls">gls</option>
        </select>
      </label>
      <label>
        动量 lookback:{" "}
        <select value={lookback} onChange={(e) => onLookback(Number(e.target.value))}>
          {LOOKBACKS.map((n) => (
            <option key={n} value={n}>
              {n}
            </option>
          ))}
        </select>
      </label>
    </div>
  );
}
```

- [x] **Step 4: Run to verify pass**

Run: `cd frontend && npm run test`
Expected: PASS (3 test files green).

- [x] **Step 5: Commit**

```bash
git add frontend/src/components/
git commit -m "feat(web): shared component kit (MetricCard/TimeSeriesChart/Heatmap/DataTable/ParamControls)"
```

---

## Task 8: Factor-lab page wiring + app entrypoint

Compose the page: param controls drive a TanStack Query whose key includes the params (so changing them refetches), rendering metrics + two line charts + the covariance heatmap + the transient card.

**Files:**
- Create: `frontend/src/reports/factor-lab/FactorLabPage.tsx`, `frontend/src/reports/factor-lab/FactorLabPage.test.tsx`
- Create: `frontend/src/App.tsx`, `frontend/src/main.tsx` (the shell + entrypoint, deferred from Task 6 because they reference `FactorLabPage`)

**Interfaces:**
- Consumes: `factorLabQueryOptions`, `FactorLabResponse`, `Fit` from `../../api/client`; the Task 7 components.
- Produces: `FactorLabPage()` default research page.

- [x] **Step 1: Write the failing page test (mock the query hook)**

Create `frontend/src/reports/factor-lab/FactorLabPage.test.tsx`:
```typescript
import { render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { FactorLabResponse } from "../../api/client";
import { FactorLabPage } from "./FactorLabPage";
import * as client from "../../api/client";
import { vi } from "vitest";

const SAMPLE: FactorLabResponse = {
  n_names: 3,
  start: "2004-01-02",
  end: "2026-06-30",
  factor_names: ["mom", "value"],
  summary: { total: 1, factor: 0.4, specific: 0.6, factor_share: 0.4 },
  deployability: { annual_turnover: 5, capacity_usd: 1e7 },
  decay_gate: "pass",
  attribution_cum: { index: ["2004-01-02"], series: { total: [0], factor: [0], specific: [0] } },
  by_factor: { index: ["2004-01-02"], series: { mom: [0], value: [0] } },
  factor_cov: { labels: ["mom", "value"], matrix: [[1, 0.2], [0.2, 1]] },
  transient: null,
};

test("renders header metrics from the query result", async () => {
  vi.spyOn(client, "factorLabQueryOptions").mockReturnValue({
    queryKey: ["factor-lab", "ols", 252],
    queryFn: async () => SAMPLE,
  } as ReturnType<typeof client.factorLabQueryOptions>);

  const qc = new QueryClient();
  render(
    <QueryClientProvider client={qc}>
      <FactorLabPage />
    </QueryClientProvider>
  );

  await waitFor(() => expect(screen.getByText("40%")).toBeInTheDocument());
  expect(screen.getByText(/universe 3 names/)).toBeInTheDocument();
});
```

- [x] **Step 2: Run to verify failure**

Run: `cd frontend && npm run test -- FactorLabPage`
Expected: FAIL — module not found.

- [x] **Step 3: Implement the page**

Create `frontend/src/reports/factor-lab/FactorLabPage.tsx`:
```typescript
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { factorLabQueryOptions, type Fit } from "../../api/client";
import { Heatmap } from "../../components/Heatmap";
import { MetricCard } from "../../components/MetricCard";
import { ParamControls } from "../../components/ParamControls";
import { TimeSeriesChart } from "../../components/TimeSeriesChart";

const pct = (x: number | null) => (x === null ? "—" : `${(x * 100).toFixed(1)}%`);

export function FactorLabPage() {
  const [fit, setFit] = useState<Fit>("ols");
  const [lookback, setLookback] = useState(252);
  const { data, isLoading, isError } = useQuery(factorLabQueryOptions({ fit, lookback }));

  return (
    <div>
      <h1 style={{ fontSize: 20 }}>因子风险实验室 (F1/F3/F4/F5)</h1>
      <ParamControls fit={fit} lookback={lookback} onFit={setFit} onLookback={setLookback} />

      {isLoading && <p>计算中…(committed 基线,离线)</p>}
      {isError && <p style={{ color: "#dc2626" }}>请求失败。后端起了吗?</p>}

      {data && (
        <>
          <p style={{ color: "#6b7280", fontSize: 13 }}>
            universe {data.n_names} names, {data.start} → {data.end} · 因子:
            {data.factor_names.join(", ")}
          </p>

          <div style={{ display: "flex", gap: 12, flexWrap: "wrap", margin: "12px 0 24px" }}>
            <MetricCard label="因子 PnL 占比" value={pct(data.summary.factor_share)} hint="越低越纯选股" />
            <MetricCard label="年化单边换手" value={`${data.deployability.annual_turnover.toFixed(1)}x`} />
            {data.deployability.capacity_usd != null && (
              <MetricCard
                label="容量 @10% ADV"
                value={`$${Math.round(data.deployability.capacity_usd / 1e6).toLocaleString()}M`}
              />
            )}
            <MetricCard label="衰减闸" value={data.decay_gate.toUpperCase()} />
          </div>

          <h3>累计 PnL 归因:total = factor + specific</h3>
          <TimeSeriesChart frame={data.attribution_cum} />

          <div style={{ display: "flex", gap: 24, flexWrap: "wrap", marginTop: 24 }}>
            <div style={{ flex: 1, minWidth: 320 }}>
              <h3>每因子累计 PnL</h3>
              <TimeSeriesChart frame={data.by_factor} />
            </div>
            <div>
              <h3>因子协方差 F</h3>
              <Heatmap labels={data.factor_cov.labels} matrix={data.factor_cov.matrix} />
            </div>
          </div>

          {data.transient ? (
            <p style={{ marginTop: 16, color: "#059669" }}>
              F5 瞬态因子 '{data.transient.name}':样本外解释 {pct(data.transient.oos_explained)} vs 基准{" "}
              {pct(data.transient.baseline)}
            </p>
          ) : (
            <p style={{ marginTop: 16, color: "#6b7280" }}>F5 瞬态因子:未 admit。</p>
          )}
        </>
      )}
    </div>
  );
}
```

- [x] **Step 4: Add the app shell and entrypoint**

Create `frontend/src/App.tsx`:
```typescript
import { NavLink, Route, Routes } from "react-router-dom";
import { FactorLabPage } from "./reports/factor-lab/FactorLabPage";

export function App() {
  return (
    <div style={{ display: "flex", minHeight: "100vh", fontFamily: "system-ui" }}>
      <nav style={{ width: 220, padding: 16, borderRight: "1px solid #e5e7eb" }}>
        <h2 style={{ fontSize: 16 }}>Quant 研究台</h2>
        <ul style={{ listStyle: "none", padding: 0 }}>
          <li>
            <NavLink to="/reports/factor-lab">因子风险实验室</NavLink>
          </li>
        </ul>
      </nav>
      <main style={{ flex: 1, padding: 24 }}>
        <Routes>
          <Route path="/reports/factor-lab" element={<FactorLabPage />} />
          <Route path="*" element={<FactorLabPage />} />
        </Routes>
      </main>
    </div>
  );
}
```

Create `frontend/src/main.tsx`:
```typescript
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { App } from "./App";

const queryClient = new QueryClient();

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </QueryClientProvider>
  </React.StrictMode>
);
```

- [x] **Step 5: Run tests + typecheck + build**

Run: `cd frontend && npm run test`
Expected: PASS (all test files).

Run: `cd frontend && npm run build`
Expected: `tsc -b` clean, `vite build` writes `dist/`.

- [x] **Step 6: Full-stack smoke (manual)**

Terminal 1: `uv run uvicorn quant.web.app:app --port 8000`
Terminal 2: `cd frontend && npm run dev`
Open `http://localhost:5173/reports/factor-lab`; change fit/lookback and confirm the charts refetch/re-render without a full-page reload.

- [x] **Step 7: Commit**

```bash
git add frontend/src/reports/ frontend/src/App.tsx frontend/src/main.tsx
git commit -m "feat(web): factor-lab page (params->query->charts) + app shell"
```

---

## Task 9: Deploy helper, contract check wiring, docs

Make it deployable to fornax and keep the type contract enforced; document the commands.

**Files:**
- Create: `scripts/fornax_web`
- Modify: `.gitignore` (frontend artifacts, if not already covered), `CLAUDE.md` (commands block)
- Verify: `scripts/gen_web_types.sh` (from Task 6) leaves no diff

**Interfaces:** none (operational).

- [x] **Step 1: Contract check — assert types are in sync**

Run: `./scripts/gen_web_types.sh && git diff --exit-code frontend/src/api/schema.d.ts`
Expected: exit 0 (no drift). If it fails, the committed types are stale — commit the regenerated file. (This is the exact command CI runs.)

- [x] **Step 2: Write the fornax deploy helper**

Create `scripts/fornax_web` (repo root):
```bash
#!/usr/bin/env bash
# Deploy sub-project A (web) to fornax: push code, build the SPA locally, rsync
# the dist, and (re)start uvicorn under tmux. A runs on the committed baseline —
# no conda zc env, no ~/dataset. Browser access via:
#   ssh -L 8000:localhost:8000 chi-chenheng   then open http://localhost:8000
set -euo pipefail

REMOTE=chi-chenheng
REMOTE_DIR='~/workspace/zc/quant'

echo "==> pushing code to fornax"
git push fornax main

echo "==> building the SPA locally"
( cd frontend && npm run build )

echo "==> rsyncing dist/ (build artifacts are not committed)"
rsync -az --delete frontend/dist/ "$REMOTE:$REMOTE_DIR/frontend/dist/"

echo "==> syncing the web env + (re)starting uvicorn under tmux"
ssh "$REMOTE" bash -lc "'
  cd $REMOTE_DIR
  ~/workspace/zc/bin/uv sync --extra web
  tmux kill-session -t quantweb 2>/dev/null || true
  tmux new -d -s quantweb \"~/workspace/zc/bin/uv run uvicorn quant.web.app:app --host 127.0.0.1 --port 8000\"
'"

echo "==> done. Tunnel in with:  ssh -L 8000:localhost:8000 $REMOTE   then open http://localhost:8000"
```

Run: `chmod +x scripts/fornax_web`

Note: this assumes uv is bootstrapped on fornax at `~/workspace/zc/bin/uv` (one-time: install the standalone binary with `UV_INSTALL_DIR=~/workspace/zc/bin`). Do not run the deploy as part of tests.

- [x] **Step 3: Ensure gitignore covers frontend artifacts**

Confirm `.gitignore` (repo root or `frontend/.gitignore`) ignores `frontend/node_modules/` and `frontend/dist/`. `frontend/.gitignore` from Task 6 covers this; if the repo root `.gitignore` is preferred, add:
```
frontend/node_modules/
frontend/dist/
```

- [x] **Step 4: Document the commands in CLAUDE.md**

Add a block under the `## Commands` section of `CLAUDE.md`:
```markdown
# Web console (sub-project A) — FastAPI backend + React frontend, offline on the committed baseline
uv sync --extra web
uv run uvicorn quant.web.app:app --port 8000        # backend at :8000, GET /api/reports/factor-lab
cd frontend && npm install && npm run dev            # frontend at :5173 (proxies /api -> :8000)
./scripts/gen_web_types.sh                           # regenerate frontend TS types from OpenAPI (CI drift check)
./scripts/fornax_web                                 # deploy to fornax; access via ssh -L 8000:localhost:8000 chi-chenheng
```

- [x] **Step 5: Final full gate**

Run: `uv run pytest -q && uv run ruff check . && uv run mypy src && ./scripts/gen_web_types.sh && git diff --exit-code frontend/src/api/schema.d.ts`
Expected: all green, no type drift.

Run: `cd frontend && npm run test && npm run build`
Expected: green.

- [x] **Step 6: Commit**

```bash
git add scripts/fornax_web scripts/gen_web_types.sh .gitignore CLAUDE.md
git commit -m "chore(web): fornax deploy helper + type-contract check + docs"
```

---

## Definition of Done (maps to spec §10)

1. ✅ `quant.app.views` → `quant.reports`; full suite green (Task 1).
2. ✅ `GET /api/reports/factor-lab` returns schema-valid JSON from `quant.reports.factor_lab` (Task 5).
3. ✅ The factor-lab page refetches/re-renders on param change without full reload (Task 8 Step 6).
4. ✅ Endpoint tests + openapi-typescript contract check green (Tasks 5, 9).
5. ✅ `scripts/fornax_web` deploys; reachable over the SSH tunnel; no conda-`zc`/`~/dataset` dep (Task 9).
6. ✅ Parity: the page and Streamlit's tab share the same `factor_lab` numbers (same reporting module — Tasks 1, 5).
