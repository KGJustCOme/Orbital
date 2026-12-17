"""ORBITAL application entry point: ``uvicorn app.main:app --host 127.0.0.1 --port 8765``."""
from __future__ import annotations

import asyncio
import logging
import os
import secrets
from contextlib import asynccontextmanager
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .api.routes import router, websocket_endpoint
from .config import ART_DIR, DEFAULT_DB_PATH, FRONTEND_DIST
from .core.engine import VERSION, OrbitalCore
from .database.db import Database
from .fx.ecb import EcbSource
from .fx.service import FxService
from .instruments.catalog import CATALOG_VERSION
from .instruments.registry import InstrumentRegistry
from .session_guard import LocalOriginGuard, SessionGuard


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


def create_app(db_path: str | None = None, autostart: bool | None = None, market_factory=None,
               session_token: str | None = None, fx_source=None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        _quiet_windows_socket_resets()
        db = Database(db_path or os.environ.get("ORBITAL_DB", DEFAULT_DB_PATH))
        kwargs = {"market_factory": market_factory} if market_factory else {}
        core = OrbitalCore(db, **kwargs)
        app.state.core = core
        core.log.info("engine", f"ORBITAL {VERSION} backend online (paper-trading only; no real orders)")
        # Phase 1 (informational): instrument catalog + ECB reference rates. Neither can block start-up.
        registry = InstrumentRegistry()
        app.state.instruments = registry
        try:
            core.repo.upsert_instruments(registry.instruments(core.settings.market.symbols), CATALOG_VERSION)
        except Exception as exc:
            core.log.warning("instruments", f"Instrument catalog not stored: {exc}")
        fx = FxService(core.repo, core.log, lambda: core.settings.fx, fx_source or EcbSource())
        app.state.fx = fx
        await fx.start()   # only schedules a background task; never waits for the network
        start = core.settings.autostart if autostart is None else autostart
        if start:
            await core.start()
        try:
            yield
        finally:
            await fx.stop()
            await core.stop()
            db.close()

    app = FastAPI(title="ORBITAL Automated Trading System", version=VERSION, lifespan=lifespan,
                  description="Research & paper-trading only. Real market data, simulated execution.")
    app.state.frontend_built = FRONTEND_DIST.exists()

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        """Uniform 500: the traceback goes to the log file only; the client gets an opaque id."""
        error_id = secrets.token_hex(4)
        logging.getLogger("orbital").error("Unhandled error %s on %s %s", error_id, request.method,
                                           request.url.path, exc_info=exc)
        core = getattr(request.app.state, "core", None)
        if core is not None:
            try:
                core.log.error("api", f"Internal error {error_id} on {request.method} {request.url.path}: "
                               f"{type(exc).__name__}")
            except Exception:
                pass
        return JSONResponse({"detail": f"Internal error (reference {error_id}). See logs/orbital.log.",
                             "error_id": error_id}, status_code=500)

    app.include_router(router)
    app.add_api_websocket_route("/ws", websocket_endpoint)

    # Desktop build: only the ORBITAL window (holder of the session cookie) may talk to the API.
    token = session_token if session_token is not None else os.environ.get("ORBITAL_SESSION_TOKEN")
    if token:
        app.add_middleware(SessionGuard, token=token)
    else:
        # Source / dev server: refuse cross-site browser requests and non-loopback Host headers.
        extra = {h.strip() for h in os.environ.get("ORBITAL_ALLOWED_HOSTS", "").split(",") if h.strip()}
        app.add_middleware(LocalOriginGuard, extra_hosts=extra)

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
            return JSONResponse({"detail": "Frontend not built. Run scripts\\setup.ps1 (npm run build), "
                                           "or use the Vite dev server on http://127.0.0.1:5173"})
    return app


# Module-level app for `uvicorn app.main:app` (creating it has no side effects: the
# engine and database open only in the lifespan, when a server actually starts).
app = create_app()
