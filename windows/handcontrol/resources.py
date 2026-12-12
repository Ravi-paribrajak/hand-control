"""Finds bundled files both when running from source and from the PyInstaller build."""
from __future__ import annotations

import sys
from pathlib import Path


def base_dir() -> Path:
    frozen = getattr(sys, "_MEIPASS", None)
    if frozen:
        return Path(frozen) / "handcontrol"
    return Path(__file__).resolve().parent


def asset(*parts: str) -> Path:
    return base_dir().joinpath("assets", *parts)


def app_dir() -> Path:
    """Folder of HandControl.exe (or of the source checkout)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent
