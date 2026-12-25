"""Reads sampled frames: footage type, auto match, scene tags, look ranking, reference match."""
from __future__ import annotations

import numpy as np

from .color import LOOKS, LUMA, convert, default_grade, grade_pixels, hue_chroma, params

TAG_TEXT = {"night": "night", "golden": "warm low sun", "snow": "snow or bright white", "green": "lots of green", "sky": "blue sky or water",
            "dirt": "dirt and earth tones", "overcast": "soft light", "indoor": "warm indoor light", "bright": "bright daylight", "road": "gray road or concrete"}


def sample(frames: list[np.ndarray], per_frame: int = 6000) -> np.ndarray:
    """uint8 frames in, float 0..1 pixels out."""
    out = []
    for f in frames:
        p = f.reshape(-1, 3)
        out.append(p[::max(1, len(p) // per_frame)])
    return np.concatenate(out).astype(np.float32) / 255


def _pct(sorted_a, p):
    return float(sorted_a[min(len(sorted_a) - 1, int(p * len(sorted_a)))])


def detect_mode(px: np.ndarray) -> str:
    """I-Log lifts blacks, holds highlights below clipping and is pale."""
    y, chroma = np.sort(px @ LUMA), float(np.ptp(px, axis=1).mean())
    if chroma > .3:
        return "std"  # far more saturated than any log profile
    return "std" if _pct(y, .01) < .03 and (_pct(y, .99) > .93 or chroma > .2) else "log"


def analyse(px: np.ndarray, mode: str, conv=None, extra: dict | None = None) -> dict:
    c = convert(px, mode, conv)
    y = c @ LUMA
    ys = np.sort(y)
    lo, md, hi, span = _pct(ys, .01), _pct(ys, .5), _pct(ys, .99), _pct(ys, .95) - _pct(ys, .05)
    h, d = hue_chroma(c)
    s = d / np.maximum(c.max(-1), .01)
    col = (s > .14) & (y > .08)
    f = lambda m: float(m.mean())
    sky, green = f(col & (h > 180) & (h < 255)), f(col & (h > 65) & (h < 170))
    earth = col & (h > 8) & (h <= 48)
    dirt, gold, warm = f(earth), f(earth & (y > .55)), f(col & ((h < 60) | (h > 330)))
    white, road = f((s < .16) & (y > .62)), f((s < .13) & (y > .14) & (y < .6))
    night = md < .23 and lo < .12
    day = 0 if night else 1
    t = {"night": 1.0 if night else 0.0, "road": road * 1.8 if road > .22 else 0, "snow": day * (white * 1.6 if white > .3 else 0),
         "green": green * 2 if green > .14 else 0, "sky": day * (sky * 1.8 if sky > .14 else 0), "golden": day * (gold * 3 if gold > .12 else 0),
         "dirt": day * (dirt * 1.6 if dirt > .16 else 0), "overcast": day * (.7 if span < .42 else 0),
         "indoor": .7 if day and warm > .5 and sky < .04 and green < .05 and md < .5 else 0, "bright": .6 if day and md > .42 and span > .4 else 0}
    pixel_snow, pixel_gold = t["snow"], t["golden"]
    for k, v in (extra or {}).items():
        t[k] = t.get(k, 0) + v
    score = lambda k: sum(t.get(a, 0) * w for a, w in k["aff"].items()) + {"Film print": .3, "Teal and orange": .25}.get(k["name"], 0)
    ranked = [k["name"] for k in sorted(LOOKS[1:], key=lambda k: -score(k))]
    # auto match: black level, highlights, midtones, neutral greys
    clip = lambda x, a, b: float(min(max(x, a), b))
    lift = -clip((lo - .04) * .62, -.01, .11)
    lf = lambda v: max(0.0, v + lift * (1 - v))
    g = clip(.95 / max(.3, lf(hi)), .9, 1.12 if night else 1.3)
    target = .2 if night else .56 if pixel_snow else .42
    gamma = clip((np.log(clip(lf(md) * g, .03, .95)) / np.log(target) - 1) * .6, -.25, .45)
    gain, grey = [g] * 3, (s < .22) & (y > .15) & (y < .9)
    if grey.mean() > .05:
        a = c[grey].mean(0, dtype=np.float64)
        wb = .15 if pixel_gold or night else .45
        gain = [g * clip((float(a @ LUMA) / float(v)) ** wb, .9, 1.1) for v in a]
    tags = [k for k, v in sorted(t.items(), key=lambda e: -e[1]) if v > .15][:3]
    return {"balance": {"lift": lift, "gain": gain, "gamma": gamma}, "tags": tags, "ranked": ranked,
            "text": "Reads as " + ", ".join(TAG_TEXT[k] for k in tags) + "." if tags else "Balanced scene, no strong color bias."}


def match_reference(px: np.ndarray, ref: np.ndarray, mode: str, balance: dict, conv=None) -> dict:
    """Build a custom look that moves this clip's tone and tint toward a reference image."""
    g = default_grade(mode)
    g["balance"] = balance
    flat = params(g)
    flat.update(con=1.0, sat=1.0)
    a, b = grade_pixels(flat, convert(px, mode, conv)), np.clip(ref, 0, 1)
    chroma = lambda p: float(np.ptp(p, axis=1).mean())
    clip = lambda x, lo, hi: float(min(max(x, lo), hi))
    q = lambda p: np.quantile(p, [.05, .5, .95], axis=0)
    A, B = q(a), q(b)
    k = {"name": "Custom", "text": "Tone and tint borrowed from your image.", "lift": [], "gamma": [], "gain": [], "hues": [], "aff": {},
         "con": clip(float((b @ LUMA).std()) / max(.02, float((a @ LUMA).std())), .85, 1.4), "sat": clip(chroma(b) / max(.01, chroma(a)), .4, 1.5)}
    for i in range(3):
        li = clip((B[0, i] - A[0, i]) * .6, -.06, .09)
        ga = clip((B[2, i] / max(.1, A[2, i])) ** .7, .8, 1.2)
        m = clip((A[1, i] + li * (1 - A[1, i])) * ga, .03, .95)
        k["lift"].append(li)
        k["gain"].append(ga)
        k["gamma"].append(clip((np.log(m) / np.log(clip(B[1, i], .05, .93)) - 1) * .6, -.22, .3))
    return k
