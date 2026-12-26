"""Playback copies: how much room they take, when they go, and never touching anything else.

Only files this app made, recognized by their exact name pattern inside its own folder, are ever deleted.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import time
from pathlib import Path

from .color import GradeError
from .library import atomic_text, load_json

OURS = re.compile(r"[0-9a-f]{20}-\d{3,4}(\.part)?\.mp4")
DEFAULTS = {"limit": 10.0, "days": 14, "folder": "", "height": 720}
KEEP_FREE = 3e9


class Storage:
    def __init__(self, folder: Path):
        self.base, self.file, self.using = folder, folder / "storage.json", set()
        d = load_json(self.file, {})
        self.s = {**DEFAULTS, **{k: d[k] for k in DEFAULTS if k in d and isinstance(d[k], type(DEFAULTS[k])) or k in d and k == "limit" and isinstance(d[k], (int, float))}}
        self.dir.mkdir(parents=True, exist_ok=True)

    @property
    def dir(self) -> Path:
        c = self.s["folder"]
        if c and Path(c).is_dir():
            return Path(c) / "Gurt Color playback"
        return self.base / "cache/proxy"

    def files(self):
        try:
            return [p for p in self.dir.iterdir() if OURS.fullmatch(p.name) and p.is_file()]
        except OSError:
            return []

    def state(self) -> dict:
        f = [p for p in self.files() if ".part" not in p.name]
        size = lambda p: p.stat().st_size if p.exists() else 0
        try:
            free = shutil.disk_usage(self.dir).free
        except OSError:
            free = 0
        return {**self.s, "where": str(self.dir), "used": sum(map(size, f)), "count": len(f), "free": free}

    def change(self, **k) -> dict:
        s = dict(self.s)
        if "limit" in k:
            s["limit"] = min(max(float(k["limit"]), 1), 500)
        if "days" in k:
            s["days"] = min(max(int(k["days"]), 0), 365)  # 0 keeps them until the size limit
        if "height" in k and int(k["height"]) in (540, 720, 1080):
            s["height"] = int(k["height"])
        if "folder" in k:
            f = str(k["folder"] or "")
            if f and not Path(f).is_dir():
                raise GradeError("That folder doesn't exist.")
            if f != s["folder"]:
                old = [p for p in self.files() if p.name not in self.using]
                for p in old:  # copies are quick to make again, so they aren't carried across drives
                    self._drop(p)
                s["folder"] = f
        self.s = s
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            self.s["folder"] = ""
            raise GradeError("Can't write to that folder. Pick another one.") from e
        atomic_text(self.file, json.dumps(self.s))
        self.tidy()
        return self.state()

    @staticmethod
    def _drop(p) -> int:
        try:
            n = p.stat().st_size
            p.unlink()
            return n
        except OSError:
            return 0  # still open in the player: next time

    def tidy(self, need=0.0) -> int:
        """Drop leftovers from a crash, copies nobody has played for a while, then the oldest ones over the limit."""
        freed, now = 0, time.time()
        for p in self.files():
            if ".part" in p.name and now - p.stat().st_mtime > 3600:
                freed += self._drop(p)
        f = sorted((p for p in self.files() if ".part" not in p.name), key=lambda p: p.stat().st_mtime)
        if self.s["days"]:
            for p in list(f):
                if p.name not in self.using and now - p.stat().st_mtime > self.s["days"] * 86400:
                    freed += self._drop(p)
                    f.remove(p)
        total = sum(p.stat().st_size for p in f if p.exists())
        for p in f:
            short = need + KEEP_FREE - shutil.disk_usage(self.dir).free
            if total + need <= self.s["limit"] * 1e9 and short <= 0:
                break
            if p.name not in self.using:
                n = self._drop(p)
                total, freed = total - n, freed + n
        return freed

    def clear(self) -> dict:
        freed = sum(self._drop(p) for p in self.files() if p.name not in self.using)
        return {**self.state(), "freed": freed}

    def room_for(self, bytes_needed: float):
        self.tidy(bytes_needed)
        if shutil.disk_usage(self.dir).free < bytes_needed + 5e8:
            raise GradeError("There isn't enough free space for a playback copy. Free some up, or pick another drive under Storage.")

    def play(self, name):
        """The clip on screen is the only copy in use."""
        self.using = {name}
        try:
            os.utime(self.dir / name)
        except OSError:
            pass
