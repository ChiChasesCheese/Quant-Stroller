"""FastAPI app: CORS for local dev, report routers, and SPA serving in prod."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from scalar_fastapi import get_scalar_api_reference

from quant.web.routers import (
    data,
    desk,
    ensemble,
    factor_catalog,
    insights,
    macro,
    macroflow,
    market,
    pages,
    reports,
    research_os,
    scoreboard,
    warehouse,
)

# repo root = src/quant/web/app.py -> parents[3]
_FRONTEND_DIST = Path(__file__).resolve().parents[3] / "frontend" / "dist"


def create_app() -> FastAPI:
    """Assemble the web app: CORS for the vite dev origin + report routes + SPA."""
    # Swagger/Redoc off: /api/docs (Scalar) is the single canonical docs surface;
    # /openapi.json stays on — Scalar and scripts/gen_web_types.sh both read it.
    app = FastAPI(title="quant web", version="0.1.0", docs_url=None, redoc_url=None)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(reports.router, prefix="/api/reports", tags=["reports"])
    app.include_router(macro.router, prefix="/api/reports", tags=["reports"])
    app.include_router(macroflow.router, prefix="/api/reports", tags=["reports"])
    app.include_router(ensemble.router, prefix="/api/reports", tags=["reports"])
    app.include_router(scoreboard.router, prefix="/api/reports", tags=["reports"])
    app.include_router(desk.router, prefix="/api/reports", tags=["reports"])
    app.include_router(research_os.router, prefix="/api/reports", tags=["reports"])
    app.include_router(factor_catalog.router, prefix="/api/reports", tags=["reports"])
    app.include_router(insights.router, prefix="/api/reports", tags=["reports"])
    app.include_router(market.router, prefix="/api/reports", tags=["reports"])
    app.include_router(pages.router, prefix="/api/reports", tags=["reports"])
    app.include_router(warehouse.router, prefix="/api/reports", tags=["reports"])
    app.include_router(data.router, prefix="/api/data", tags=["data"])

    @app.get("/api/docs", include_in_schema=False)
    def scalar_docs() -> HTMLResponse:
        return get_scalar_api_reference(
            openapi_url=app.openapi_url or "/openapi.json",
            title=app.title,
            telemetry=False,
        )

    # Serve the built SPA (prod). API routes are registered first, so they win.
    # The catch-all returns index.html for client-side routes so deep-link refresh works.
    if _FRONTEND_DIST.is_dir():

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa(full_path: str) -> FileResponse:
            candidate = _FRONTEND_DIST / full_path
            if full_path and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(_FRONTEND_DIST / "index.html")

    return app


app = create_app()
