"""ORBITAL application entry point: ``uvicorn app.main:app --host 127.0.0.1 --port 8765``."""
from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from urllib.parse import quote

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .api.routes import router, websocket_endpoint
from .config import ART_DIR, DEFAULT_DB_PATH, FRONTEND_DIST
from .core.engine import VERSION, OrbitalCore
from .database.db import Database


def _quiet_windows_socket_resets() -> None:
    """On Windows the proactor loop logs a traceback when a client drops a socket abruptly
    (WinError 10054). It is harmless; suppress just that case and keep every other error."""
    loop = asyncio.get_running_loop()
    default = loop.get_exception_handler()

    def handler(lp, context):
        if isinstance(context.get("exception"), ConnectionResetError):
            return
        if default:
            default(lp, context)
        else:
            lp.default_exception_handler(context)

    loop.set_exception_handler(handler)


ART_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"}


def create_app(db_path: str | None = None, autostart: bool | None = None, market_factory=None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        _quiet_windows_socket_resets()
        db = Database(db_path or os.environ.get("ORBITAL_DB", DEFAULT_DB_PATH))
        kwargs = {"market_factory": market_factory} if market_factory else {}
        core = OrbitalCore(db, **kwargs)
        app.state.core = core
        core.log.info("engine", f"ORBITAL {VERSION} backend online (paper-trading only; no real orders)")
        start = core.settings.autostart if autostart is None else autostart
        if start:
            await core.start()
        try:
            yield
        finally:
            await core.stop()
            db.close()

    app = FastAPI(title="ORBITAL Automated Trading System", version=VERSION, lifespan=lifespan,
                  description="Research & paper-trading only. Real market data, simulated execution.")
    app.include_router(router)
    app.add_api_websocket_route("/ws", websocket_endpoint)

    # User artwork: any image dropped into ART_DIR is listed here and shown by the UI.
    @app.get("/api/art", include_in_schema=False)
    async def art_list():
        if not ART_DIR.is_dir():
            return []
        files = sorted(p for p in ART_DIR.iterdir() if p.is_file() and p.suffix.lower() in ART_EXT)
        return [{"name": p.stem, "url": f"/art/{quote(p.name)}"} for p in files]

    app.mount("/art", StaticFiles(directory=ART_DIR, check_dir=False), name="art")

    if FRONTEND_DIST.exists():
        app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        async def spa(path: str):
            if path.startswith(("api/", "ws")):
                return JSONResponse({"detail": "Not Found"}, status_code=404)
            f = FRONTEND_DIST / path
            if path and f.is_file() and FRONTEND_DIST in f.resolve().parents:
                return FileResponse(f)
            return FileResponse(FRONTEND_DIST / "index.html")
    else:
        @app.get("/", include_in_schema=False)
        async def no_ui():
            return JSONResponse({"detail": "Frontend not built. Run scripts\\build_frontend.ps1, "
                                           "or use the Vite dev server on http://127.0.0.1:5173"})
    return app


app = create_app()
