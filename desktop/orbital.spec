# PyInstaller spec for ORBITAL.exe (one-folder, windowed).
# Build with:  powershell -ExecutionPolicy Bypass -File scripts\build_desktop.ps1
# Paths are relative to this file, so the build works from any checkout location.
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

HERE = Path(SPECPATH)
ROOT = HERE.parent
VERSION = os.environ.get("ORBITAL_VERSION", "1.0.0")

# collect_submodules() imports in a subprocess that only sees sys.path, not pathex.
sys.path.insert(0, str(ROOT / "backend"))

hiddenimports = (
    collect_submodules("app")            # strategies are discovered with pkgutil at runtime
    + collect_submodules("uvicorn")      # protocol / loop implementations are chosen by name
    + ["webview.platforms.edgechromium", "webview.platforms.winforms"]
)

datas = [
    (str(ROOT / "frontend" / "dist"), "frontend/dist"),
    (str(ROOT / "config"), "config"),
    (str(ROOT / "art"), "art"),
]

a = Analysis(
    [str(HERE / "orbital_desktop.py")],
    pathex=[str(ROOT / "backend")],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["pytest", "_pytest", "tkinter", "unittest", "pydoc_data", "IPython", "matplotlib", "numpy"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ORBITAL",
    icon=str(HERE / "assets" / "orbital.ico"),
    version=str(HERE / "build" / "version_info.txt"),
    console=False,
    upx=False,
    disable_windowed_traceback=False,
)
_app_modules = [m for m in hiddenimports if m.startswith("app.")]
assert "app.strategies.library" in _app_modules, "backend package not collected"

coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="ORBITAL")
