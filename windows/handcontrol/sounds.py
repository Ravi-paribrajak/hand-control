"""A short sound for each gesture. Put your own .wav files (same names) in
%APPDATA%\\HandControl\\sounds or in a "sounds" folder next to HandControl.exe to replace them."""
from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path

from .resources import app_dir, asset
from .settings import Settings, app_data_dir

log = logging.getLogger(__name__)

NAMES = ("grab", "click", "whoosh", "next", "previous", "scroll", "zoom", "stop", "snap", "done")


class SoundPlayer:
    def __init__(self, settings: Settings, search: list[Path] | None = None):
        self.settings = settings
        self.played: list[str] = []
        dirs = search if search is not None else [app_data_dir() / "sounds", app_dir() / "sounds", asset("sounds")]
        self.paths: dict[str, Path] = {}
        for name in NAMES:
            for d in dirs:
                p = d / f"{name}.wav"
                if p.is_file():
                    self.paths[name] = p
                    break

    def play(self, name: str) -> None:
        if not self.settings.sounds:
            return
        self.played.append(name)
        path = self.paths.get(name)
        if path is None:
            return
        try:
            if sys.platform == "win32":
                import winsound  # type: ignore[import-not-found,unused-ignore]

                winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
            elif sys.platform == "darwin":
                subprocess.Popen(["afplay", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as e:   # a sound must never break a gesture
            log.debug("could not play %s: %s", name, e)
