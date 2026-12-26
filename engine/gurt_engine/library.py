"""Looks the user saved or imported, plus favorites. Plain JSON in the app's data folder."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import uuid
import zlib
from pathlib import Path

import numpy as np

from .color import BY_NAME, GradeError, read_cube, write_cube
from .spatial import clean_grade, is_spatial

LAYERS = ("detail", "vignette", "masks")


def atomic_text(path: Path, text: str):
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(text, "utf-8", newline="\n")
    os.replace(tmp, path)


def load_json(path: Path, empty):
    """A damaged file is set aside, never deleted, and the app carries on."""
    try:
        d = json.loads(path.read_text("utf-8")) if path.exists() else empty
        if not isinstance(d, type(empty)):
            raise ValueError
        return d
    except (ValueError, OSError):
        try:
            os.replace(path, path.with_name(path.stem + ".damaged" + path.suffix))
        except OSError:
            pass
        return empty


class Library:
    def __init__(self, folder: Path):
        self.dir, self.file, self.luts = folder, folder / "looks.json", folder / "luts"
        self.luts.mkdir(exist_ok=True)
        self._cache: dict[str, np.ndarray] = {}
        first = not self.file.exists()
        d = load_json(self.file, {})
        self.items = [x for x in map(self._clean, d.get("items", [])) if x] if isinstance(d.get("items", []), list) else []
        self.favorites = [str(x) for x in d.get("favorites", [])]
        old = folder / "presets.json"
        if first and old.exists():  # looks saved in version 1
            for name, p in load_json(old, {}).items():
                x = self._clean({"name": name, **p}) if isinstance(p, dict) else None
                if x:
                    self.items.append(x)
            self._save()

    def _clean(self, x) -> dict | None:
        try:
            g = clean_grade({k: x.get(k) for k in ("look", "custom", "tweaks", "lut", *LAYERS, "layers") if x.get(k) is not None})
            if g["look"] == "LUT" and not re.fullmatch(r"[0-9a-f]{16}", g["lut"]):
                return None
            return {"id": str(x.get("id") or uuid.uuid4().hex[:12]), "name": str(x.get("name") or "My look").strip()[:60] or "My look", "look": g["look"], "custom": g["custom"], "lut": g["lut"], "tweaks": g["tweaks"], **self._layers(g)}
        except (GradeError, AttributeError):
            return None

    @staticmethod
    def _layers(g):
        """Masks travel with a look, but where they moved in one clip means nothing in another."""
        if not (is_spatial(g) or g["masks"]):
            return {}
        return {"detail": g["detail"], "vignette": g["vignette"], "masks": [{**m, "track": None, "keys": [], "t": 0.0} for m in g["masks"]]}

    def _save(self):
        atomic_text(self.file, json.dumps({"items": self.items, "favorites": self.favorites}, indent=1))

    def state(self):
        return {"items": self.items, "favorites": self.favorites}

    def _name(self, name, skip=None):
        used, base, n = {i["name"].lower() for i in self.items if i["id"] != skip} | {k.lower() for k in BY_NAME}, name, 2
        while name.lower() in used:
            name, n = f"{base} {n}", n + 1
        return name

    def add(self, name, grade):
        x = self._clean({"name": name, **{k: grade.get(k) for k in ("look", "custom", "lut", "tweaks", *LAYERS)}})
        if not x:
            raise GradeError("That look couldn't be saved.")
        x["name"] = self._name(x["name"])
        self.items.append(x)
        self._save()
        return x

    def change(self, id, name=None, remove=False, copy=False, favorite=None):
        if favorite is not None:
            self.favorites = [f for f in self.favorites if f != id] + ([id] if favorite else [])
        x = next((i for i in self.items if i["id"] == id), None)
        if x is None and favorite is None:
            raise GradeError("That look isn't there anymore.")
        if x and name and name.strip():
            x["name"] = self._name(name.strip()[:60], id)
        if x and copy:
            self.items.append({**json.loads(json.dumps(x)), "id": uuid.uuid4().hex[:12], "name": self._name(x["name"])})
        if x and remove:  # its LUT file stays, because saved projects may still use it
            self.items.remove(x)
            self.favorites = [f for f in self.favorites if f != id]
        self._save()

    # -- LUT looks --
    def keep_lut(self, lut: np.ndarray) -> str:
        lut = np.clip(lut, 0, 1).astype(np.float32)
        id = hashlib.sha1(np.round(lut * 65535).astype(np.uint16).tobytes()).hexdigest()[:16]
        if not (self.luts / f"{id}.cube").exists():
            write_cube(self.luts / f"{id}.cube", lut, id)
        self._cache[id] = lut
        return id

    def lut(self, grade) -> np.ndarray | None:
        if grade.get("look") != "LUT":
            return None
        id = str(grade.get("lut"))
        if id not in self._cache:
            if not re.fullmatch(r"[0-9a-f]{16}", id) or not (self.luts / f"{id}.cube").exists():
                raise GradeError("The LUT this look uses is missing. Import it again.")
            self._cache[id] = read_cube(self.luts / f"{id}.cube")
        return self._cache[id]

    def import_file(self, path):
        path = Path(path)
        if path.suffix.lower() == ".cube":
            return self.add(path.stem[:60], {"look": "LUT", "lut": self.keep_lut(read_cube(path))})
        try:
            if path.stat().st_size > 20e6:
                raise ValueError
            d = json.loads(path.read_text("utf-8"))
            if d["app"] != "gurt-color-look":
                raise ValueError
            x = d["look"]
            if x["look"] == "LUT":
                n, raw = int(d["lut"]["n"]), zlib.decompress(base64.b64decode(d["lut"]["data"]), bufsize=1 << 20)
                x["lut"] = self.keep_lut(np.frombuffer(raw, np.uint16).reshape(n, n, n, 3).astype(np.float32) / 65535)
            return self.add(x["name"], x)
        except GradeError:
            raise
        except Exception as e:
            raise GradeError("That isn't a Gurt Color look or a .cube LUT.") from e

    def export_file(self, id, out):
        x = next((i for i in self.items if i["id"] == id), None)
        if not x:
            raise GradeError("That look isn't there anymore.")
        d = {"app": "gurt-color-look", "version": 3, "look": {k: v for k, v in x.items() if k != "id"}}
        if x["look"] == "LUT":
            a = self.lut(x)
            d["lut"] = {"n": a.shape[0], "data": base64.b64encode(zlib.compress(np.round(a * 65535).astype(np.uint16).tobytes())).decode()}
        out = Path(out)
        atomic_text(out if out.suffix.lower() == ".gurtlook" else out.with_name(out.name + ".gurtlook"), json.dumps(d))
