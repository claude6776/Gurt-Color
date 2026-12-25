"""Grading math. Every surface (app preview, exports, LUT files, Resolve plugin) shares this model.

Pixels are float32 RGB, 0..1, display-referred Rec.709 (gamma 2.4) after conversion.
A grade is baked into one 33-point 3D LUT that already contains the I-Log conversion.
"""
from __future__ import annotations

import copy
import json
import math
import os
from pathlib import Path

import numpy as np

LUMA = np.array([0.2126, 0.7152, 0.0722], np.float32)
PIVOT = 0.435
LOOKS = json.loads((Path(__file__).parent / "looks.json").read_text("utf-8"))
BY_NAME = {k["name"]: k for k in LOOKS}
TWEAKS = {"strength": (0, 150, 100), "exposure": (-50, 50, 0), "warmth": (-50, 50, 0),
          "tint": (-50, 50, 0), "contrast": (-50, 50, 0), "saturation": (-50, 50, 0),
          "highlights": (-50, 50, 0), "shadows": (-50, 50, 0), "whites": (-50, 50, 0), "blacks": (-50, 50, 0)}
FIXES = ("exposure", "blacks", "cast")  # auto match corrections that can be switched off one by one
TRIMS = ("exposure", "warmth", "tint")  # small per-clip nudges Gurt Director adds so neighbors match
NEUTRAL_BALANCE = {"lift": 0.0, "gain": [1.0, 1.0, 1.0], "gamma": 0.0}


class GradeError(ValueError):
    """A problem the user can act on. The message is shown as is."""


def default_grade(mode: str = "log") -> dict:
    return {"look": "Clean natural", "custom": None, "tweaks": {k: v[2] for k, v in TWEAKS.items()},
            "balance": copy.deepcopy(NEUTRAL_BALANCE), "match": 100, "mode": mode, "fix": {k: True for k in FIXES}, "trim": {k: 0.0 for k in TRIMS}, "lut": None}


def _num(v, lo, hi, what):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise GradeError(f"{what} isn't a number.")
    return float(min(max(v, lo), hi))


def clean_look(d: dict) -> dict:
    tri = lambda k, lo, hi: [_num(x, lo, hi, k) for x in d[k]]
    out = {"name": "Custom", "text": str(d.get("text", "")), "lift": tri("lift", -.3, .3), "gamma": tri("gamma", -.6, 1),
           "gain": tri("gain", .3, 3), "con": _num(d["con"], .5, 2, "con"), "sat": _num(d["sat"], 0, 2, "sat"), "hues": [], "aff": {}}
    if any(len(out[k]) != 3 for k in ("lift", "gamma", "gain")):
        raise GradeError("That custom look is damaged.")
    return out


def clean_grade(g: dict | None) -> dict:
    """Validate a grade from the UI or a file, clamping values to their ranges."""
    g, o = g or {}, default_grade()
    try:
        o["mode"] = "std" if g.get("mode") == "std" else "log"
        o["match"] = _num(g.get("match", 100), 0, 100, "match")
        for k, (lo, hi, d) in TWEAKS.items():
            o["tweaks"][k] = _num((g.get("tweaks") or {}).get(k, d), lo, hi, k)
        b = g.get("balance") or NEUTRAL_BALANCE
        o["balance"] = {"lift": _num(b["lift"], -.3, .3, "lift"), "gain": [_num(x, .3, 3, "gain") for x in b["gain"]], "gamma": _num(b["gamma"], -.5, 1, "gamma")}
        if len(o["balance"]["gain"]) != 3:
            raise GradeError("That grade is damaged.")
        o["fix"] = {k: bool((g.get("fix") or {}).get(k, True)) for k in FIXES}
        o["trim"] = {k: _num((g.get("trim") or {}).get(k, 0), -50, 50, k) for k in TRIMS}
        o["look"] = g.get("look", o["look"])
        if o["look"] == "Custom":
            o["custom"] = clean_look(g["custom"])
        elif o["look"] == "LUT":
            o["lut"] = str(g["lut"])
        elif o["look"] not in BY_NAME:
            raise GradeError(f"Unknown look: {o['look']}")
    except (KeyError, TypeError, AttributeError) as e:
        raise GradeError("That grade is damaged.") from e
    return o


# ---- 3D LUTs: array indexed [b][g][r][channel], which is .cube file order ----
def read_cube(path) -> np.ndarray:
    size, rows = 0, []
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            for line in f:
                s = line.split()
                if not s or s[0].startswith("#"):
                    continue
                if s[0] == "LUT_3D_SIZE":
                    size = int(s[1])
                    if not 2 <= size <= 129:
                        raise GradeError("That LUT has a size I can't use.")
                elif s[0] == "LUT_1D_SIZE":
                    raise GradeError("That's a 1D LUT. A 3D .cube file is needed.")
                elif s[0] in ("DOMAIN_MIN", "DOMAIN_MAX"):
                    if [float(x) for x in s[1:4]] != [0.0 if s[0] == "DOMAIN_MIN" else 1.0] * 3:
                        raise GradeError("That LUT uses an unusual input range I don't support.")
                elif s[0][0] in "-+.0123456789" and len(s) >= 3:
                    rows.append((float(s[0]), float(s[1]), float(s[2])))
                    if len(rows) > 129 ** 3:
                        break
    except OSError as e:
        raise GradeError("Couldn't open that LUT file.") from e
    except (ValueError, IndexError) as e:
        if isinstance(e, GradeError):
            raise
        raise GradeError("That isn't a .cube LUT I can read.") from e
    if not size or len(rows) != size ** 3:
        raise GradeError("That isn't a complete 3D .cube LUT.")
    a = np.array(rows, np.float32)
    if not np.isfinite(a).all():
        raise GradeError("That LUT contains broken values.")
    return np.clip(a, 0, 1).reshape(size, size, size, 3)


def write_cube(path, lut: np.ndarray, title: str) -> None:
    n = lut.shape[0]
    title = "".join(c for c in title if c.isprintable() and c != '"')
    body = "\n".join("%.6f %.6f %.6f" % tuple(r) for r in lut.reshape(-1, 3).tolist())
    tmp = Path(str(path) + ".part")
    tmp.write_text(f'TITLE "{title}"\nLUT_3D_SIZE {n}\nDOMAIN_MIN 0.0 0.0 0.0\nDOMAIN_MAX 1.0 1.0 1.0\n{body}\n', "utf-8", newline="\n")
    os.replace(tmp, path)


def apply_lut(lut: np.ndarray, rgb: np.ndarray) -> np.ndarray:
    """Trilinear lookup, as in the preview and plugin. FFmpeg exports use tetrahedral, which lands within a level."""
    n = lut.shape[0]
    x = np.clip(np.nan_to_num(rgb.reshape(-1, 3), nan=0.0), 0, 1).astype(np.float32) * (n - 1)
    i = np.minimum(x.astype(np.int32), n - 2)
    f = x - i
    flat = lut.reshape(-1, 3)
    base = (i[:, 2] * n + i[:, 1]) * n + i[:, 0]
    out = np.zeros_like(x)
    for q in range(8):
        a, b, c = q & 1, q >> 1 & 1, q >> 2
        w = (f[:, 0] if a else 1 - f[:, 0]) * (f[:, 1] if b else 1 - f[:, 1]) * (f[:, 2] if c else 1 - f[:, 2])
        out += flat[base + a + b * n + c * n * n] * w[:, None]
    return out.reshape(rgb.shape)


# ---- I-Log conversion ----
# ESTIMATE. Insta360 publishes a LUT for the Ace Pro 2 but no curve or gamut, so these 12 numbers were fitted to
# that LUT's behavior: greys land within 1/255, ordinary colors within about 3/255 on average (tests/test_official_lut.py).
_CURVE = (.3696, 7.3517, .5583, 1.0207, -.0115)
_POWER = 1.0448
_MIX = np.array([[1.9956, -.8028, -.1928], [-.2044, 1.3539, -.1495], [-.2905, -.8657, 2.1562]])


def estimated_ilog(rgb: np.ndarray) -> np.ndarray:
    a, k, m, g, q = _CURVE
    x = np.clip(rgb, 0, 1).astype(np.float64)
    y = a * x + (1 - a - q) * g * (1 / (1 + np.exp(-k * (x - m))) - 1 / (1 + np.exp(k * m))) + q * x * x
    return np.clip(np.maximum(np.maximum(y, 0) ** _POWER @ _MIX.T, 0) ** (1 / _POWER), 0, 1).astype(np.float32)


def convert(rgb: np.ndarray, mode: str, conv: np.ndarray | None) -> np.ndarray:
    if mode == "std":
        return np.clip(rgb, 0, 1).astype(np.float32)
    return estimated_ilog(rgb) if conv is None else apply_lut(conv, rgb)


def hue_chroma(c: np.ndarray):
    M, m = c.max(-1), c.min(-1)
    d = M - m
    s = np.where(d < 1e-5, 1, d)
    r, g, b = c[..., 0], c[..., 1], c[..., 2]
    h = np.where(M == r, (g - b) / s, np.where(M == g, 2 + (b - r) / s, 4 + (r - g) / s)) * 60
    return np.where(d < 1e-5, 0, (h + 360) % 360), np.where(d < 1e-5, 0, d)


# ---- grade ----
PLAIN = {"name": "LUT", "lift": [0, 0, 0], "gamma": [0, 0, 0], "gain": [1, 1, 1], "con": 1, "sat": 1, "hues": []}


def effective_balance(g: dict) -> dict:
    """Auto match after the amount slider and the on/off switches."""
    b, m, f = g["balance"], g["match"] / 100, g["fix"]
    level = float(np.prod(b["gain"])) ** (1 / 3)
    gain = [(level if f["exposure"] else 1) * (v / level if f["cast"] else 1) for v in b["gain"]]
    return {"lift": b["lift"] * m if f["blacks"] else 0.0, "gain": [1 + (v - 1) * m for v in gain], "gamma": b["gamma"] * m if f["exposure"] else 0.0}


def params(g: dict) -> dict:
    """Resolve strength, sliders and match amount into the numbers the math uses."""
    k = g["custom"] if g["look"] == "Custom" else PLAIN if g["look"] == "LUT" else BY_NAME[g["look"]]
    t, b = g["tweaks"], effective_balance(g)
    ex, wa, tn = (t[n] + g["trim"][n] for n in TRIMS)
    s, w, ti = t["strength"] / 100, wa / 50 * .09, tn / 50 * .06
    gain = b["gain"]
    return {"b0": b["lift"], "bg": [gain[0] * (1 + w + ti / 2), gain[1] * (1 - ti), gain[2] * (1 - w + ti / 2)],
            "bm": max(-.6, b["gamma"] + ex / 50 * .45),
            "lift": [v * s for v in k["lift"]], "gamma": [v * s for v in k["gamma"]], "gain": [1 + (v - 1) * s for v in k["gain"]],
            "con": max(.5, 1 + (k["con"] - 1) * s + t["contrast"] / 50 * .35),
            "sat": max(0, (1 + (k["sat"] - 1) * s) * (1 + t["saturation"] / 50 * .6)),
            "tone": [t[n] / 50 for n in ("highlights", "shadows", "whites", "blacks")], "s": s,
            "hues": [(H, wd, dh * s, ds * s) for H, wd, dh, ds in k["hues"]]}


def _shoulder(x):
    return np.where(x <= .88, x, .88 + .12 * (1 - np.exp(-(np.maximum(x, .88) - .88) / .12)))


def _tone(tone, c):
    """Highlights, shadows, whites, blacks. Slopes stay positive at every setting, so tones never swap order."""
    h, s, w, b = tone
    if not (h or s or w or b):
        return c
    y = np.maximum((c @ LUMA.astype(np.float64))[..., None], 1e-4)
    d = .6 * s * y * (1 - y) ** 3 + .6 * h * (1 - y) * y ** 3 + .07 * w * y ** 5
    return np.maximum(0, c * (1 + d / y) + .06 * b * (1 - np.minimum(c, 1)) ** 5)


def grade_pixels(p: dict, rgb: np.ndarray, look_lut: np.ndarray | None = None) -> np.ndarray:
    c = rgb.astype(np.float64)
    level = float(np.prod(p["bg"])) ** (1 / 3)
    fix = lambda v: _shoulder((np.maximum(0, v + p["b0"] * (1 - v)) * level) ** (1 / (1 + p["bm"])))
    c = c * (np.array(p["bg"]) / level)  # color cast first, on its own
    y = np.maximum((c @ LUMA.astype(np.float64))[..., None], 1e-4)
    x = .4 * fix(c) + .6 * np.minimum(c * (fix(y) / y), 1.2)  # mostly on brightness, so exposure fixes keep colors as they were
    x = _tone(p["tone"], x)
    if look_lut is not None:
        x = np.clip(x, 0, 1)
        x = np.maximum(0, x + (apply_lut(look_lut, x) - x) * p["s"])
    x = np.maximum(0, x + np.array(p["lift"]) * (1 - x)) * p["gain"]
    x = np.clip(_shoulder(x) ** (1 / (1 + np.array(p["gamma"]))), 0, 1)
    curve = lambda v: np.where(v < PIVOT, PIVOT * (v / PIVOT) ** p["con"], 1 - (1 - PIVOT) * ((1 - v) / (1 - PIVOT)) ** p["con"])
    y = (x @ LUMA.astype(np.float64))[..., None]
    c = np.clip(.5 * curve(x) + .5 * (x + curve(np.clip(y, 0, 1)) - y), 0, 1)  # half on brightness alone, so contrast doesn't pump up color
    h, ch = hue_chroma(c)
    q, turn = np.full(h.shape, float(p["sat"])), np.zeros(h.shape)
    for H, wd, dh, ds in p["hues"]:
        e = np.abs((h - H + 540) % 360 - 180)
        f = np.where(e < wd, (.5 + .5 * np.cos(np.pi * e / wd)) * np.clip(ch * 5, 0, 1), 0)
        turn += dh * f
        q *= 1 + ds * f
    a = np.radians(turn)
    co, si = np.cos(a), np.sin(a) / math.sqrt(3)
    m = c.mean(-1) * (1 - co)
    r, g, b = c[..., 0], c[..., 1], c[..., 2]
    c = np.stack([r * co + m + (b - g) * si, g * co + m + (r - b) * si, b * co + m + (g - r) * si], -1)
    c = np.clip(c, 0, 1)
    y, ch = (c @ LUMA.astype(np.float64))[..., None], np.ptp(c, axis=-1)
    q = np.where(q > 1, 1 + (q - 1) * (1 - .75 * np.minimum(ch / .7, 1)), q)  # vivid paint and lights get less extra color
    d = c - y
    room = np.where(d > 1e-6, (1 - y) / np.maximum(d, 1e-6), np.where(d < -1e-6, y / np.maximum(-d, 1e-6), np.inf)).min(-1)
    return np.clip(y + d * np.minimum(q, room)[..., None], 0, 1).astype(np.float32)  # stop at the edge, so hue never shifts


def lattice(n: int) -> np.ndarray:
    v = np.linspace(0, 1, n, dtype=np.float32)
    b, g, r = np.meshgrid(v, v, v, indexing="ij")
    return np.stack([r, g, b], -1)


def bake(g: dict, conv: np.ndarray | None = None, size: int = 33, look_lut: np.ndarray | None = None) -> np.ndarray:
    return grade_pixels(params(g), convert(lattice(size), g["mode"], conv), look_lut)


def banding_risk(lut: np.ndarray) -> str:
    n = lut.shape[0]
    d = np.arange(n)
    slope = float(np.diff(lut[d, d, d, 1]).max() * (n - 1))
    return "high" if slope > 4 else "some" if slope > 3.2 else "low"
