"""Keeps tracking results in small files. Grades only hold their names, so sliders stay quick."""
from __future__ import annotations

import base64
import io
import re
import uuid
from pathlib import Path

import numpy as np

from .color import GradeError

NAME = re.compile(r"[0-9a-f]{12}")


class Tracks:
    def __init__(self, folder: Path):
        self.dir, self._cache = folder / "tracks", {}
        self.dir.mkdir(exist_ok=True)

    def add(self, **arrays) -> str:
        id = uuid.uuid4().hex[:12]
        self._write(id, arrays)
        return id

    def _write(self, id, arrays):
        tmp = self.dir / f"{id}.part"
        with open(tmp, "wb") as f:
            np.savez_compressed(f, **{k: np.asarray(v, np.float64 if k == "t" else np.float32) for k, v in arrays.items() if k in ("t", "m", "c", "e")})
        tmp.replace(self.dir / f"{id}.npz")

    def get(self, id) -> dict | None:
        if not id or not NAME.fullmatch(str(id)):
            return None
        if id not in self._cache:
            try:
                with np.load(self.dir / f"{id}.npz", allow_pickle=False) as z:
                    d = {k: z[k].astype(np.float64) for k in z.files}
                n = len(d["t"])
                if any(len(v) != n for v in d.values()) or not all(np.isfinite(v).all() for v in d.values()):
                    raise ValueError
                self._cache[id] = d
            except Exception:
                return None
            while len(self._cache) > 60:
                self._cache.pop(next(iter(self._cache)))
        return self._cache[id]

    def for_grades(self, grades) -> dict:
        return {m["track"]: t for g in grades for m in g.get("masks", []) if m.get("track") and (t := self.get(m["track"]))}

    def pack(self, ids) -> dict:
        out = {}
        for id in dict.fromkeys(i for i in ids if i):
            f = self.dir / f"{id}.npz"
            if NAME.fullmatch(str(id)) and f.exists():
                out[id] = base64.b64encode(f.read_bytes()).decode()
        return out

    def unpack(self, d):
        for id, data in (d or {}).items():
            if NAME.fullmatch(str(id)) and isinstance(data, str) and not (self.dir / f"{id}.npz").exists():
                try:
                    with np.load(io.BytesIO(base64.b64decode(data)), allow_pickle=False) as z:
                        self._write(id, {k: z[k] for k in z.files})
                except Exception:
                    continue  # that mask will say its tracking is missing


def summary(tr: dict, lost=.35) -> dict:
    """How the track went, in terms a person can act on."""
    t, c = tr["t"], tr["c"]
    low, spans, a = c < lost, [], None
    for i, x in enumerate(low):
        if x and a is None:
            a = i
        if a is not None and (not x or i == len(low) - 1):
            if t[i] - t[a] >= .2:
                spans.append([round(float(t[a]), 2), round(float(t[i]), 2)])
            a = None
    return {"from": float(t[0]), "to": float(t[-1]), "good": round(float((~low).mean()), 3), "lost": spans[:100]}


def used_ids(clips) -> list[str]:
    ids = []
    for c in clips:
        for g in [c.get("grade"), *[x.get("grade") for x in c.get("cuts") or []], *[x.get("grade") for x in c.get("versions") or []]]:
            ids += [m.get("track") for m in (g or {}).get("masks", [])]
        ids.append(c.get("curve"))
    return [i for i in ids if i]


def need(tr):
    if tr is None:
        raise GradeError("That tracking is missing. Track the mask again.")
    return tr
