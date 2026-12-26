"""Turns a clip's grade, scenes, tracks and light curve into the numbers each frame needs."""
from __future__ import annotations

import math

import numpy as np

from .spatial import active_masks, clean_grade, is_spatial, luts_for, numbers, raster_pack
from .native import pack_luts
from .color import GradeError, _num

GRID = np.array([-18.0, -9.0, 0.0, 9.0, 18.0])


def clean_cuts(cuts) -> list[dict]:
    out = []
    for c in (cuts or [])[:200]:
        if not isinstance(c, dict):
            raise GradeError("A scene in this project is damaged.")
        out.append({"t": round(_num(c.get("t"), 0, 1e6, "time"), 3), "blend": _num(c.get("blend", 0), 0, 20, "blend"), "why": str(c.get("why") or "")[:80], "grade": clean_grade(c.get("grade"))})
    out.sort(key=lambda c: c["t"])
    return [c for i, c in enumerate(out) if i == 0 or c["t"] - out[i - 1]["t"] > .05]


def clean_segments(segs) -> list[dict]:
    out = []
    for i, s in enumerate((segs or [])[:200]):
        a, b = _num(s.get("a"), 0, 1e6, "start"), _num(s.get("b"), 0, 1e6, "end")
        if b - a >= .05:
            out.append({"id": str(s.get("id") or f"s{i}")[:24], "a": round(a, 3), "b": round(b, 3), "name": str(s.get("name") or "")[:60], "on": bool(s.get("on", True))})
    return sorted(out, key=lambda s: s["a"])


def mix_at(cuts, t: float):
    """Which scene a moment belongs to: (scene, next scene, how far into the next one)."""
    for i, c in enumerate(cuts):
        half = c["blend"] / 2
        # neighbors can sit closer together than their blends are long
        if i + 1 < len(cuts):
            half = min(half, (cuts[i + 1]["t"] - c["t"]) / 2)
        if i:
            half = min(half, (c["t"] - cuts[i - 1]["t"]) / 2)
        if t < c["t"] - half:
            return i, i, 0.0
        if t < c["t"] + half:
            x = (t - c["t"] + half) / (2 * half)
            return i, i + 1, x * x * (3 - 2 * x)
    return len(cuts), len(cuts), 0.0


class Plan:
    def __init__(self, grade, cuts, *, conv=None, lut_of=lambda g: None, tracks=None, curve=None, aspect=16 / 9, size=33):
        self.grades = [grade] + [c["grade"] for c in cuts]
        self.cuts, self.conv, self.lut_of, self.tracks, self.curve, self.aspect, self.size = cuts, conv, lut_of, tracks or {}, curve, aspect, size
        self.r_at, packs = [], []
        for g in self.grades:
            self.r_at.append(sum(len(p) for p in packs))
            packs.append(raster_pack(g, aspect))
        self.rasters = np.concatenate(packs)
        self._sets, self._last = {}, None

    @property
    def simple(self) -> bool:
        """One LUT covers everything, so the plain FFmpeg path can do it."""
        return len(self.grades) == 1 and not is_spatial(self.grades[0])

    def _set(self, i, e=0.0):
        k = (i, e)
        if k not in self._sets:
            if len(self._sets) > 24:
                self._sets.pop(next(iter(self._sets)))
            self._sets[k] = pack_luts(luts_for(self.grades[i], self.conv, self.lut_of(self.grades[i]), self.size, e))
        return self._sets[k]

    def exposure(self, i, t):
        a = self.grades[i]["adapt"]
        return float(np.interp(t, self.curve["t"], self.curve["e"])) * a / 100 if a and self.curve and len(self.curve["t"]) else 0.0

    def _luts(self, i, t):
        e = self.exposure(i, t)
        if abs(e) < .02:
            return self._set(i), (i, 0.0)
        e = round(float(np.clip(e, GRID[0], GRID[-1])), 2)
        k = min(int(np.searchsorted(GRID, e, "right")) - 1, len(GRID) - 2)
        f = np.float32((e - GRID[k]) / (GRID[k + 1] - GRID[k]))
        return self._set(i, float(GRID[k])) * (1 - f) + self._set(i, float(GRID[k + 1])) * f, (i, e)

    def at(self, t: float):
        i, j, x = mix_at(self.cuts, t)
        table, det, vig = numbers(self.grades[i], t, self.aspect, self.tracks)
        luts, key = self._luts(i, t)
        table = self._point(table, i)
        if x <= 0:
            return luts, table, self.rasters, det, vig
        # Two scenes at once. Rendering is linear in every mask, so mixing the numbers is the same as mixing two renders.
        t2, d2, v2 = numbers(self.grades[j], t, self.aspect, self.tracks)
        l2, _ = self._luts(j, t)
        t2, x32 = self._point(t2, j), np.float32(x)
        base = luts[:1] * (1 - x32) + l2[:1] * x32
        both = np.concatenate([base, base + luts[1:] - luts[:1], base + l2[1:] - l2[:1]])
        table[:, 9] *= 1 - x32
        t2[:, 9] *= x32
        on = max(det[6], d2[6])
        d = det * (1 - x32) + d2 * x32
        d[6] = on
        if not vig[9]:
            vig = np.concatenate([[0], v2[1:]]).astype(np.float32)
        if not v2[9]:
            v2 = np.concatenate([[0], vig[1:]]).astype(np.float32)
        v = vig * (1 - x32) + v2 * x32
        v[9] = max(vig[9], v2[9])
        return both, np.concatenate([table, t2]), self.rasters, d, v

    def _point(self, table, i):
        table = table.copy()
        table[:, 11] += self.r_at[i]
        return table
