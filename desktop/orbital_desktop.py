"""ORBITAL desktop launcher.

One process, one window:
  * a native Windows window rendered by the system WebView2 runtime (pywebview),
  * the FastAPI backend + ORBITAL CORE running in a background thread (uvicorn),
  * bound to a random free port on 127.0.0.1 and locked to this window by a session
    cookie (see backend/app/session_guard.py).

Closing the window stops ORBITAL CORE, persists the simulated account and exits.

Data location (never a fixed absolute path):
  * default:  %LOCALAPPDATA%\\ORBITAL\\
  * portable: a ``portable.txt`` file next to ORBITAL.exe -> ``ORBITAL-data\\`` next to the exe
  * override: environment variable ORBITAL_HOME

Command line:
  ORBITAL.exe                      start the application
  ORBITAL.exe --import-db FILE     copy an existing orbital.db into the data folder
                                   (only when the data folder has no database yet)
  ORBITAL.exe --where              show where ORBITAL keeps its data

Paper trading only: this launcher adds no exchange access of any kind.
"""
from __future__ import annotations

import ctypes
import json
import logging
import os
import secrets
import shutil
import socket
import sqlite3
import sys
import tempfile
import threading
import time
import traceback
from logging.handlers import RotatingFileHandler
from pathlib import Path

APP_NAME = "ORBITAL"
FROZEN = getattr(sys, "frozen", False)
# Read-only resources: inside the PyInstaller bundle, or the repository when run from source.
BUNDLE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
APP_DIR = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent

if not FROZEN:  # running from source: make the backend package importable
    sys.path.insert(0, str(BUNDLE / "backend"))

# A windowed (no-console) executable has no stdout/stderr; libraries that print would crash.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

log = logging.getLogger("orbital.desktop")


# ----------------------------------------------------------------------------- paths
def resolve_home() -> tuple[Path, str]:
    if os.environ.get("ORBITAL_HOME"):
        return Path(os.environ["ORBITAL_HOME"]), "override"
    if (APP_DIR / "portable.txt").exists():
        return APP_DIR / "ORBITAL-data", "portable"
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / APP_NAME, "per-user"


def resource(*parts: str) -> Path:
    return BUNDLE.joinpath(*parts)


HOME, HOME_MODE = resolve_home()
DATA_DIR = HOME / "data"
LOG_DIR = HOME / "logs"
ART_DIR = HOME / "art"
WEBVIEW_DIR = HOME / "webview"
WINDOW_STATE = HOME / "window.json"
DB_PATH = DATA_DIR / "orbital.db"


def prepare_home() -> None:
    for d in (DATA_DIR, LOG_DIR, WEBVIEW_DIR):
        d.mkdir(parents=True, exist_ok=True)
    if not ART_DIR.exists():  # first run: seed the user's artwork folder with the bundled art
        ART_DIR.mkdir(parents=True)
        src = resource("art")
        if src.is_dir():
            for f in src.iterdir():
                if f.is_file():
                    shutil.copy2(f, ART_DIR / f.name)


def setup_logging() -> None:
    h = RotatingFileHandler(LOG_DIR / "desktop.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(h)
    root.setLevel(logging.INFO)
    for noisy in ("uvicorn.access", "pywebview", "websockets", "httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


# ----------------------------------------------------------------------------- win32 helpers
def message_box(text: str, title: str = APP_NAME, error: bool = True) -> None:
    try:
        ctypes.windll.user32.MessageBoxW(None, text, title, 0x10 if error else 0x40)
    except Exception:
        print(f"{title}: {text}", file=sys.stderr)


class SingleInstance:
    """Named mutex: two ORBITAL processes must never drive the same simulated account."""
    NAME = "Local\\ORBITAL.Desktop.SingleInstance"

    def __init__(self) -> None:
        self.handle = None
        self.already_running = False
        if os.name != "nt":
            return
        k32 = ctypes.windll.kernel32
        self.handle = k32.CreateMutexW(None, False, self.NAME)
        self.already_running = k32.GetLastError() == 183  # ERROR_ALREADY_EXISTS

    def release(self) -> None:
        if self.handle:
            ctypes.windll.kernel32.CloseHandle(self.handle)
            self.handle = None


def focus_existing_window() -> bool:
    try:
        u32 = ctypes.windll.user32
        hwnd = u32.FindWindowW(None, APP_NAME)
        if hwnd:
            u32.ShowWindow(hwnd, 9)  # SW_RESTORE
            u32.SetForegroundWindow(hwnd)
            return True
    except Exception:
        pass
    return False


def style_title_bar(hwnd: int) -> None:
    """Dark native title bar matching the app (Windows 10 20H1+ / Windows 11)."""
    try:
        dwm = ctypes.windll.dwmapi

        def set_attr(attr: int, value: int) -> None:
            v = ctypes.c_int(value)
            dwm.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), attr, ctypes.byref(v), ctypes.sizeof(v))
        set_attr(20, 1)            # DWMWA_USE_IMMERSIVE_DARK_MODE
        set_attr(35, 0x00070707)   # DWMWA_CAPTION_COLOR  (#070707, COLORREF is 0x00BBGGRR)
        set_attr(36, 0x00D8DCDE)   # DWMWA_TEXT_COLOR
        set_attr(34, 0x001A1A1A)   # DWMWA_BORDER_COLOR
    except Exception as exc:  # older Windows: keep the default title bar
        log.info("title bar styling unavailable: %s", exc)


def virtual_screen() -> tuple[int, int, int, int]:
    try:
        m = ctypes.windll.user32.GetSystemMetrics
        return m(76), m(77), m(78), m(79)  # x, y, width, height of all monitors
    except Exception:
        return 0, 0, 1920, 1080


# ----------------------------------------------------------------------------- window state
def load_window_state() -> dict:
    state = {"width": 1440, "height": 900, "x": None, "y": None, "maximized": False}
    try:
        saved = json.loads(WINDOW_STATE.read_text(encoding="utf-8"))
        for k in state:
            if k in saved:
                state[k] = saved[k]
    except Exception:
        pass
    vx, vy, vw, vh = virtual_screen()
    state["width"] = max(1080, min(int(state["width"]), vw or 1920))
    state["height"] = max(680, min(int(state["height"]), vh or 1080))
    x, y = state["x"], state["y"]
    if x is None or y is None or not (vx <= x < vx + vw - 100 and vy <= y < vy + vh - 100):
        state["x"] = state["y"] = None  # monitor gone or first run: let Windows centre it
    return state


def save_window_state(state: dict) -> None:
    try:
        WINDOW_STATE.write_text(json.dumps(state), encoding="utf-8")
    except Exception as exc:
        log.warning("could not save window state: %s", exc)


# ----------------------------------------------------------------------------- database import
SQLITE_SIDECARS = ("", "-wal", "-shm")


def import_database(src: Path) -> str:
    """Copy an existing ORBITAL database into the data folder.

    The source files are never opened by SQLite: even a read-only connection to a WAL
    database writes to its ``-shm`` index. Instead the database and its ``-wal``/``-shm``
    companions are copied byte for byte to a temporary folder, and SQLite works only on
    that copy. Never overwrites an existing database.
    """
    src = src.resolve()
    if not src.is_file():
        return f"No existe el archivo:\n{src}"
    if DB_PATH.exists():
        return (f"Ya hay una base de datos en:\n{DB_PATH}\n\nNo se ha sobrescrito nada. "
                "Si quieres reemplazarla, muévela primero a otra carpeta.")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = DB_PATH.with_suffix(".importing")
    tmp.unlink(missing_ok=True)  # leftover of an interrupted import of ours
    with tempfile.TemporaryDirectory(prefix="orbital-import-") as work:
        snap = Path(work) / "source.db"
        for suffix in SQLITE_SIDECARS:  # plain file reads only
            part = Path(f"{src}{suffix}")
            if part.is_file():
                shutil.copyfile(part, Path(f"{snap}{suffix}"))
        s = sqlite3.connect(snap)
        d = sqlite3.connect(tmp)
        try:
            s.backup(d)  # consistent copy including the committed WAL pages
            ok = d.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            s.close()
            d.close()
    if ok != "ok":
        tmp.unlink(missing_ok=True)
        return f"La copia no superó la comprobación de integridad ({ok}). No se ha importado nada."
    tmp.replace(DB_PATH)
    return f"Base de datos importada en:\n{DB_PATH}"


# ----------------------------------------------------------------------------- backend
def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Backend:
    def __init__(self, token: str) -> None:
        import uvicorn
        from app.main import create_app

        self.port = free_port()
        self.app = create_app(db_path=str(DB_PATH), session_token=token)
        config = uvicorn.Config(self.app, host="127.0.0.1", port=self.port, log_config=None,
                                access_log=False, lifespan="on", timeout_graceful_shutdown=5,
                                ws="websockets-sansio")
        self.server = uvicorn.Server(config)
        self.error: BaseException | None = None
        self.thread = threading.Thread(target=self._run, name="orbital-backend", daemon=True)

    def _run(self) -> None:
        try:
            self.server.run()
        except BaseException as exc:  # reported to the window
            self.error = exc
            log.exception("backend crashed")

    def start(self) -> None:
        self.thread.start()

    def wait_ready(self, timeout: float = 45.0) -> bool:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.server.started:
                return True
            if self.error or not self.thread.is_alive():
                return False
            time.sleep(0.05)
        return False

    def stop(self, timeout: float = 25.0) -> None:
        self.server.should_exit = True
        self.thread.join(timeout)
        if self.thread.is_alive():
            log.warning("backend did not stop within %.0fs; forcing exit", timeout)
            self.server.force_exit = True
            self.thread.join(5)


# ----------------------------------------------------------------------------- splash
SPLASH = """<!doctype html><html><head><meta charset="utf-8"><style>
html,body{margin:0;height:100%;background:#050505;color:#f5f5f4;font:13px "Segoe UI Variable","Segoe UI",sans-serif;
 overflow:hidden;user-select:none;cursor:default}
.c{height:100%;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:26px;
 background:radial-gradient(circle at 50% 42%,rgba(217,176,98,.09),transparent 46%);animation:f .6s ease both}
.o{position:relative;width:92px;height:92px}
.o i{position:absolute;inset:0;border-radius:50%;border:1px solid rgba(255,255,255,.12)}
.o b{position:absolute;inset:0;border-radius:50%;border:1.5px solid transparent;border-top-color:#d9b062;
 animation:s 1.2s cubic-bezier(.5,.1,.5,.9) infinite}
.o em{position:absolute;left:50%;top:50%;width:14px;height:14px;margin:-7px;border-radius:50%;
 background:linear-gradient(135deg,#f1dba5,#d9b062 55%,#a9813c);box-shadow:0 0 22px rgba(217,176,98,.55)}
.t{font-family:"Bodoni MT","Didot",Georgia,serif;font-size:30px;letter-spacing:.32em;padding-left:.32em}
.m{color:#77776f;letter-spacing:.08em;font-size:12px;min-height:16px}
.m.err{color:#f09a9a;max-width:520px;text-align:center;line-height:1.6;letter-spacing:0}
@keyframes s{to{transform:rotate(360deg)}}@keyframes f{from{opacity:0}to{opacity:1}}
</style></head><body><div class="c"><div class="o"><i></i><b></b><em></em></div>
<div class="t">ORBITAL</div><div class="m" id="m">Iniciando servicios internos…</div></div></body></html>"""


def splash_error(window, text: str) -> None:
    safe = json.dumps(text)
    window.evaluate_js(f"var m=document.getElementById('m');m.className='m err';m.textContent={safe};")


# ----------------------------------------------------------------------------- main
def main(argv: list[str]) -> int:
    prepare_home()
    setup_logging()
    log.info("ORBITAL desktop starting (frozen=%s, home=%s [%s])", FROZEN, HOME, HOME_MODE)

    if "--where" in argv:
        message_box(f"ORBITAL guarda sus datos en:\n{HOME}\n\nModo: {HOME_MODE}", error=False)
        return 0
    if "--import-db" in argv:
        i = argv.index("--import-db")
        if i + 1 >= len(argv):
            message_box("Uso: ORBITAL.exe --import-db RUTA\\orbital.db")
            return 2
        msg = import_database(Path(argv[i + 1]))
        ok = msg.startswith("Base de datos importada")
        message_box(msg, error=not ok)
        return 0 if ok else 1

    instance = SingleInstance()
    if instance.already_running:
        if not focus_existing_window():
            message_box("ORBITAL ya se está ejecutando.", error=False)
        return 0

    # Locations for the backend; read when app.config is first imported (inside Backend).
    os.environ["ORBITAL_DATA_DIR"] = str(DATA_DIR)
    os.environ["ORBITAL_LOG_DIR"] = str(LOG_DIR)
    os.environ["ORBITAL_ART_DIR"] = str(ART_DIR)
    os.environ["ORBITAL_CONFIG_DIR"] = str(resource("config"))
    os.environ["ORBITAL_FRONTEND_DIST"] = str(resource("frontend", "dist"))

    import webview

    token = secrets.token_urlsafe(32)  # lives only in this process' memory
    try:
        backend = Backend(token)
    except Exception:
        log.exception("backend initialisation failed")
        message_box("No se pudo inicializar ORBITAL.\n\n" + traceback.format_exc(limit=3)
                    + f"\nRegistro: {LOG_DIR / 'desktop.log'}")
        instance.release()
        return 1
    backend.start()

    state = load_window_state()
    window = webview.create_window(
        APP_NAME, html=SPLASH, width=state["width"], height=state["height"], x=state["x"], y=state["y"],
        min_size=(1080, 680), background_color="#050505", text_select=True,  # selection rules live in global.css
        maximized=bool(state["maximized"]))

    def on_shown() -> None:
        try:
            hwnd = int(window.native.Handle.ToInt64())
            style_title_bar(hwnd)
            ctypes.windll.user32.SetForegroundWindow(hwnd)  # launched from Explorer: come to the front
        except Exception as exc:
            log.info("no native handle for title bar styling: %s", exc)

    def on_maximized() -> None:
        state["maximized"] = True

    def on_restored() -> None:
        state["maximized"] = False

    def on_closing() -> None:
        try:
            if not state["maximized"]:
                state.update(width=window.width, height=window.height, x=window.x, y=window.y)
        except Exception:
            pass
        save_window_state(state)

    window.events.shown += on_shown
    window.events.maximized += on_maximized
    window.events.restored += on_restored
    window.events.closing += on_closing

    def boot() -> None:
        if backend.wait_ready():
            log.info("backend ready on 127.0.0.1:%d", backend.port)
            window.load_url(f"http://127.0.0.1:{backend.port}/__orbital/session?t={token}")
        else:
            detail = f"{type(backend.error).__name__}: {backend.error}" if backend.error else "tiempo de espera agotado"
            splash_error(window, f"No se pudieron iniciar los servicios internos ({detail}). "
                                 f"Consulta el registro en {LOG_DIR / 'desktop.log'}")

    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    webview.settings["ALLOW_DOWNLOADS"] = False
    exit_code = 0
    try:
        webview.start(boot, gui="edgechromium", debug=bool(os.environ.get("ORBITAL_DEBUG")),
                      private_mode=False, storage_path=str(WEBVIEW_DIR))
    except Exception:
        log.exception("window failed")
        message_box("ORBITAL necesita Microsoft Edge WebView2 Runtime, incluido en Windows 11 y en "
                    "Windows 10 actualizado.\n\nDescárgalo gratis desde:\n"
                    "https://developer.microsoft.com/microsoft-edge/webview2/\n\n"
                    f"Detalle en {LOG_DIR / 'desktop.log'}")
        exit_code = 1
    finally:
        log.info("window closed; stopping ORBITAL CORE")
        backend.stop()
        instance.release()
        log.info("ORBITAL desktop exited cleanly")
    return exit_code


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except SystemExit:
        raise
    except BaseException:
        logging.getLogger("orbital.desktop").exception("fatal error")
        message_box("Error inesperado en ORBITAL:\n\n" + traceback.format_exc(limit=4))
        sys.exit(1)
