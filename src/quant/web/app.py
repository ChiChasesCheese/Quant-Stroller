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
    """Assemble the web app: CORS for the vite dev origin + report routes + SPA."""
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

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa(full_path: str) -> FileResponse:
            candidate = _FRONTEND_DIST / full_path
            if full_path and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(_FRONTEND_DIST / "index.html")

    return app


app = create_app()
