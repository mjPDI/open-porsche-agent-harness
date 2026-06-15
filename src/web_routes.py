"""Web UI static file serving.

Serves the built React SPA from ``web/dist/`` at the root (``/``).
All non-asset paths fall back to ``index.html`` so that React Router
handles client-side routing.
"""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import FileResponse, JSONResponse
from starlette.staticfiles import StaticFiles

from .config import PROJECT_ROOT

router = APIRouter(tags=["web-ui"])

WEB_DIST = PROJECT_ROOT / "web" / "dist"


def mount_web_ui(app) -> None:
    """Mount the web UI static files and SPA fallback on *app*.

    Call this from ``main.py`` after all API routers are included so that
    the ``/`` catch-all does not shadow API routes.

    If the build directory does not exist, a stub route is mounted instead
    that returns a helpful 404.
    """
    if not WEB_DIST.exists():

        @app.get("/{path:path}", include_in_schema=False)
        @app.get("/", include_in_schema=False)
        async def _web_ui_not_built(path: str = ""):
            return JSONResponse(
                status_code=404,
                content={"detail": "Web UI not built. Run: cd web && npm run build"},
            )

        return

    # Serve static assets (JS, CSS, images) at /assets/
    assets_dir = WEB_DIST / "assets"
    if assets_dir.exists():
        app.mount(
            "/assets",
            StaticFiles(directory=str(assets_dir)),
            name="web-ui-assets",
        )

    # SPA fallback: any path that isn't a real file → index.html
    index_html = WEB_DIST / "index.html"

    @app.get("/", include_in_schema=False)
    async def web_ui_root():
        return FileResponse(str(index_html), media_type="text/html")

    @app.get("/{path:path}", include_in_schema=False)
    async def web_ui_spa_fallback(path: str):
        # Don't intercept API routes or OpenAI-compat routes
        if path.startswith("harness-api-v1") or path.startswith("v1/"):
            return JSONResponse(status_code=404, content={"detail": "Not found"})
        # Check if it's a real static file first
        requested = WEB_DIST / path
        if requested.exists() and requested.is_file():
            return FileResponse(str(requested))
        # Otherwise serve index.html for client-side routing
        return FileResponse(str(index_html), media_type="text/html")
