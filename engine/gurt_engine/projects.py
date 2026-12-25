"""Project files. They hold references and grades, never copies of footage."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from .color import GradeError, clean_grade
from .library import atomic_text, load_json

EXT = ".gurtcolor"


def clean_project(d) -> dict:
    if not isinstance(d, dict) or d.get("app") != "gurt-color" or not isinstance(d.get("clips"), list):
        raise GradeError("That isn't a Gurt Color project.")
    if d.get("version", 2) > 2:
        raise GradeError("That project was made with a newer Gurt Color. Update first.")
    clips = []
    for c in d["clips"]:
        if not isinstance(c, dict) or not isinstance(c.get("path"), str):
            continue
        try:
            g = clean_grade(c["grade"]) if c.get("grade") else None
        except GradeError:
            g = None  # one damaged grade shouldn't cost the whole project
        clips.append({"path": c["path"], "grade": g, "approved": bool(c.get("approved")) and g is not None, "favorite": bool(c.get("favorite")), "size": int(c.get("size") or 0)})
    keep = {k: d.get(k) for k in ("batch", "export", "reference", "selected") if d.get(k) is not None}
    return {"app": "gurt-color", "version": 2, "clips": clips, "history": [h for h in d.get("history", []) if isinstance(h, dict)][-200:], **keep}


class Projects:
    def __init__(self, folder: Path):
        self.dir, self.auto, self.settings = folder, folder / "autosave.json", folder / "settings.json"
        self.open_flag = folder / "running.flag"

    def _recent(self, add=None):
        s = load_json(self.settings, {})
        r = [p for p in s.get("recent", []) if isinstance(p, str) and p != add]
        r = ([add] if add else []) + r
        s["recent"] = [p for p in r if Path(p).exists()][:10]
        if add:
            atomic_text(self.settings, json.dumps(s, indent=1))
        return s["recent"]

    def recent(self):
        return [{"path": p, "name": Path(p).stem} for p in self._recent()]

    def save(self, path, data) -> dict:
        path = Path(path)
        if path.suffix.lower() != EXT:
            path = path.with_name(path.name + EXT)
        d = clean_project(data)
        d["saved"] = time.strftime("%Y-%m-%d %H:%M:%S")
        try:
            if path.exists():  # one step back if a save goes wrong
                os.replace(path, path.with_name(path.name + ".backup"))
            atomic_text(path, json.dumps(d, indent=1))
        except OSError as e:
            raise GradeError("Couldn't save the project there. Try another folder.") from e
        self._recent(str(path))
        return {"path": str(path), "name": path.stem, "recent": self.recent()}

    def open(self, path) -> dict:
        path = Path(path)
        try:
            d = clean_project(json.loads(path.read_text("utf-8")))
        except (OSError, ValueError) as e:
            if isinstance(e, GradeError):
                raise
            raise GradeError("That project couldn't be read. A .backup file next to it holds the save before.") from e
        self._recent(str(path))
        return {"path": str(path), "name": path.stem, "project": self.locate(d, path.parent), "recent": self.recent()}

    @staticmethod
    def locate(d, near: Path | None = None):
        """Mark missing clips. If the project moved together with its footage, find the clips next to it."""
        for c in d["clips"]:
            if not Path(c["path"]).is_file() and near:
                n = near / Path(c["path"].replace("\\", "/")).name
                if n.is_file() and (not c["size"] or n.stat().st_size == c["size"]):
                    c["path"] = str(n)
            c["missing"] = not Path(c["path"]).is_file()
        return d

    @staticmethod
    def relink(missing: list[dict], folder) -> dict:
        """Find missing clips by name inside a folder. When sizes are known they must match too."""
        want: dict[str, list] = {}
        for m in missing:
            want.setdefault(Path(m["path"].replace("\\", "/")).name.lower(), []).append(m)
        found, seen = {}, 0
        for root, dirs, files in os.walk(folder):
            dirs[:] = [x for x in dirs if not x.startswith((".", "$"))]
            seen += len(files)
            for f in files:
                for m in want.get(f.lower(), []):
                    p = os.path.join(root, f)
                    if m["path"] not in found and (not m.get("size") or os.path.getsize(p) == m["size"]):
                        found[m["path"]] = p
            if seen > 200000 or len(found) == len(missing):
                break
        return {"found": found}

    # -- autosave and recovery --
    def autosave(self, data, path=None):
        d = clean_project(data)
        d["project_path"] = path
        atomic_text(self.auto, json.dumps(d))

    def last(self) -> dict | None:
        """The previous session, and whether the app closed properly."""
        crashed = self.open_flag.exists()
        raw = load_json(self.auto, {})
        self.open_flag.write_text("1")
        if not raw:
            return None
        try:
            return {"project": self.locate(clean_project(raw)), "path": raw.get("project_path"), "crashed": crashed}
        except GradeError:
            return None

    def closed(self):
        self.open_flag.unlink(missing_ok=True)
