"""Build desktop/assets/orbital.ico from desktop/assets/orbital-icon.svg.

Uses Microsoft Edge (present on every Windows 10/11 machine) in headless mode to
rasterise the SVG, then packs the PNGs into a multi-size .ico. No extra packages.
Only needed when the icon artwork changes; the generated .ico is kept in the repo.
"""
from __future__ import annotations

import struct
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SVG = HERE / "assets" / "orbital-icon.svg"
ICO = HERE / "assets" / "orbital.ico"
PNG256 = HERE / "assets" / "orbital-256.png"
SIZES = [16, 20, 24, 32, 40, 48, 64, 128, 256]
EDGE_PATHS = [Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
              Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe")]


def render(edge: Path, size: int, tmp: Path) -> bytes:
    html = tmp / f"i{size}.html"
    out = tmp / f"i{size}.png"
    svg = SVG.read_text(encoding="utf-8")
    html.write_text(f"<html><body style='margin:0;background:transparent'>"
                    f"<div style='width:{size}px;height:{size}px'>{svg.replace('<svg ', f'<svg width=\"{size}\" height=\"{size}\" ', 1)}</div>"
                    f"</body></html>", encoding="utf-8")
    subprocess.run([str(edge), "--headless", "--disable-gpu", "--hide-scrollbars",
                    "--default-background-color=00000000", f"--window-size={size},{size}",
                    f"--user-data-dir={tmp / 'profile'}", f"--screenshot={out}", html.as_uri()],
                   check=True, capture_output=True, timeout=60)
    return out.read_bytes()


def main() -> int:
    edge = next((p for p in EDGE_PATHS if p.exists()), None)
    if not edge:
        print("Microsoft Edge not found", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory() as t:
        pngs = [(s, render(edge, s, Path(t))) for s in SIZES]
    header = struct.pack("<HHH", 0, 1, len(pngs))
    entries, data, offset = b"", b"", 6 + 16 * len(pngs)
    for size, png in pngs:
        dim = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(png), offset)
        data += png
        offset += len(png)
    ICO.write_bytes(header + entries + data)
    PNG256.write_bytes(pngs[-1][1])
    print(f"wrote {ICO} ({len(pngs)} sizes) and {PNG256}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
