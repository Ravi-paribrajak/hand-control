"""Builds handcontrol/assets/icon.ico (the .exe icon) from the same drawing as the tray icon.

Run:  python tools/make_icon.py
"""
from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSize  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

from handcontrol.app import tray_icon  # noqa: E402


def main() -> None:
    app = QGuiApplication(sys.argv[:1])
    icon = tray_icon(True)
    sizes = [16, 20, 24, 32, 48, 64, 256]
    images = []
    for s in sizes:
        data = QByteArray()
        buf = QBuffer(data)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        icon.pixmap(QSize(s, s)).toImage().save(buf, "PNG")
        images.append((s, bytes(data.data())))
    # ICO = header + one directory entry per size + PNG data (Windows Vista and later).
    out = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    for s, png in images:
        out += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(png), offset)
        offset += len(png)
    out += b"".join(png for _, png in images)
    path = ROOT / "handcontrol" / "assets" / "icon.ico"
    path.write_bytes(out)
    print(f"wrote {path} ({len(out)} bytes, sizes {sizes})")
    del app


if __name__ == "__main__":
    main()
