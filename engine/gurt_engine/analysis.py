"""Reads sampled frames: footage type, auto match, scene tags, warnings, look ranking, reference match.

Everything here measures pixels. Nothing is guessed from file names.
"""
from __future__ import annotations

import numpy as np

from .color import LOOKS, LUMA, convert, default_grade, grade_pixels, hue_chroma, params

TAG_TEXT = {"night": "night", "golden": "warm low sun", "snow": "snow or bright white", "green": "lots of green", "sky": "blue sky or water",
            "dirt": "dirt and earth tones", "overcast": "soft light", "indoor": "indoor light", "bright": "bright daylight", "road": "gray road or concrete"}
clip = lambda x, a, b: float(min(max(float(x), a), b))


def sample(frames: list[np.ndarray], per_frame: int = 6000) -> np.ndarray:
    """uint8 frames in, float 0..1 pixels out, the same number from every frame."""
    out = []
    for f in frames:
        p = f.reshape(-1, 3)
        out.append(p[np.linspace(0, len(p) - 1, min(len(p), per_frame)).astype(int)])
    return np.concatenate(out).astype(np.float32) / 255


def _pct(sorted_a, p):
    return float(sorted_a[min(len(sorted_a) - 1, int(p * len(sorted_a)))])


def detect_mode(px: np.ndarray) -> str:
    """I-Log lifts blacks, holds highlights below clipping and is pale."""
    y, chroma = np.sort(px @ LUMA), float(np.ptp(px, axis=1).mean())
    if chroma > .3:
        return "std"  # far more saturated than any log profile
    return "std" if _pct(y, .01) < .03 and (_pct(y, .99) > .93 or chroma > .2) else "log"


def _soft(x, dead):
    """Ignore small corrections completely, then ramp in, so good footage is left alone."""
    return 0.0 if abs(x) <= dead else x - np.sign(x) * dead


def analyse(px: np.ndarray, mode: str, conv=None, extra: dict | None = None, frames: int = 1) -> dict:
    c = convert(px, mode, conv)
    y = c @ LUMA
    ys = np.sort(y)
    lo, md, hi, span = _pct(ys, .01), _pct(ys, .5), _pct(ys, .99), _pct(ys, .95) - _pct(ys, .05)
    h, d = hue_chroma(c)
    s = d / np.maximum(c.max(-1), .01)
    col = (s > .14) & (y > .08)
    f = lambda m: float(m.mean())
    # samples run top to bottom through each frame, so position tells sky from a blue-grey wall and road from cloud
    per = max(1, len(c) // max(1, frames))
    row = (np.arange(len(c)) % per) / per
    top, bottom = row < .55, row > .45
    sky, green = f(top & (h > 180) & (h < 255) & (s > .3) & (y > .25)), f(col & (h > 65) & (h < 170))
    bright_top = f(top & (y > .72)) / .55
    earth = col & (h > 8) & (h <= 48)
    dirt, gold, warm = f(earth), f(earth & (y > .55)), f(col & ((h < 60) | (h > 330)))
    white, road = f((s < .16) & (y > .62)), f(bottom & (s < .13) & (y > .14) & (y < .6))
    # low sun tints asphalt, so real road is only roughly grey. A bright strip along the top means it's outside.
    pave, open_top = f((s < .25) & (y > .12) & (y < .62)), f((row < .2) & (y > .6)) / .2
    # sunlit dirt leans warm even when it's nearly white, asphalt leans blue. Hard light also means it's outside.
    mid = (y > .15) & (y < .85)
    lean = float(((c[:, 0] > c[:, 2] * 1.04) & mid & (s < .5)).sum() - ((c[:, 2] > c[:, 0] * 1.02) & mid).sum()) / max(1, int(mid.sum()))
    trail = lean + .3 if span > .49 and lean > -.25 and f((h > 12) & (h < 55) & (s > .05) & (y > .15)) > .085 and open_top < .5 and pave > .42 else 0.0
    outside = open_top > .17 or span > .49
    street = not trail and outside and lean < -.22 and pave > .3  # cool grey ground under warm light is asphalt, however golden the trees are
    # a dark frame is night only if its bright parts are rare points of light, not just underexposed daylight
    night = md < .16 and lo < .08 and f(y > .5) < .12
    day = 0 if night else 1
    t = {"night": 1.0 if night else 0.0, "road": max(road * 2.6 if road > .16 else 0, day * pave * 1.3 if outside and (pave > .4 or street) else 0) * (.35 if trail else 1), "snow": day * (white * 1.6 if white > .3 else 0),
         "green": green * 2 if green > .14 else 0, "sky": day * (sky * 2.6 if sky > .08 else 0), "golden": day * (gold * 3 if gold > .12 else 0),
         "dirt": day * max(dirt * (.6 if street else 1.6) if dirt > .16 else 0, min(1.0, trail * 1.6)), "overcast": day * (.7 if span < .42 else 0),
         "indoor": .8 if day and sky < .03 and green < .05 and bright_top < .3 and not outside and (warm > .4 or f(s < .2) > .45) else 0, "bright": .6 if day and md > .42 and span > .4 else 0}
    pixel_snow, pixel_gold = t["snow"], t["golden"]
    for k, v in (extra or {}).items():
        t[k] = t.get(k, 0) + v
    score = {k["name"]: sum(t.get(a, 0) * w for a, w in k["aff"].items()) + .3 * (k["name"] == "Film print") for k in LOOKS}
    ranked = sorted((k["name"] for k in LOOKS[1:]), key=lambda n: -score[n])

    # ---- auto match ----
    lift = -clip(_soft(lo - .035, .012) * .7, -.012, .11)
    lf = lambda v: max(0.0, v + lift * (1 - v))
    g = 1 + clip(_soft(.95 / max(.3, lf(hi)) - 1, .03), -.1, .12 if night else .3)
    target = .15 if night else .56 if pixel_snow else .42
    gamma = clip(_soft(np.log(clip(lf(md) * g, .03, .95)) / np.log(target) - 1, .08) * .62, -.25, .45)
    # color cast: near-grey pixels and the whole-frame average have to agree before much is changed
    near = (s < .22) & (y > .12) & (y < .92)
    gain, cast, sure = np.ones(3), 0.0, clip(near.mean() / .25, 0, 1)
    if near.mean() > .04:
        a = np.median(c[near], axis=0).astype(np.float64)
        gain = float(a @ LUMA) / np.maximum(a, 1e-3)
        whole = np.power(np.power(np.maximum(c, 1e-4), 4).mean(0, dtype=np.float64), 1 / 4)
        whole = float(whole @ LUMA) / np.maximum(whole, 1e-3)
        agree = float(np.dot(np.log(gain), np.log(whole)))
        if agree < 0:
            sure *= .4
        gain = np.clip(gain ** ((.2 if pixel_gold or night else .65) * (.35 + .65 * sure)), .88, 1.12)
        cast = float(np.ptp(gain))
        if cast < .015:
            gain, cast = np.ones(3), 0.0
    gain = [clip(g * v, .75, 1.5) for v in gain]

    # ---- per-frame behavior ----
    swing = 0.0
    if frames > 1:
        m = np.median(y[: len(y) // frames * frames].reshape(frames, -1), axis=1)
        swing = float(np.log2(np.maximum(np.percentile(m, 90), .02) / np.maximum(np.percentile(m, 10), .02)))
    burnt, crushed = f((c.max(-1) > .985)), f(c.max(-1) < .012)
    flags = []
    if burnt > .03:
        flags.append({"id": "burnt", "text": f"{burnt * 100:.0f}% of the picture is blown out. That detail wasn't recorded, so it can't be brought back."})
    if crushed > .12 and not night:
        flags.append({"id": "crushed", "text": f"{crushed * 100:.0f}% of the picture is pure black."})
    if gamma > .3:
        flags.append({"id": "dark", "text": "Shot dark. Brightening it will show more noise."})
    if swing > 1.0:
        flags.append({"id": "swing", "text": "The light changes a lot during this clip. One grade has to cover all of it, so check the start and end."})
    if sure < .3 and not night:
        flags.append({"id": "unsure", "text": "Little neutral gray to judge by, so the color cast fix is gentle. Check warmth yourself."})
    why = []
    if gamma or abs(g - 1) > .01:
        why.append("Brightened" if gamma > 0 or (gamma == 0 and g > 1) else "Darkened")
    if lift < -.004:
        why.append("deepened blacks")
    if cast:
        r, gr, b = gain
        name = "warm" if r < b * .985 else "cool" if b < r * .985 else "green" if gr < (r + b) / 2 else "magenta"
        why.append(f"removed a {'slight ' if cast < .05 else ''}{name} cast")
    tags = [k for k, v in sorted(t.items(), key=lambda e: -e[1]) if v > .15][:3]
    note = (why[0][0].upper() + ", ".join(why)[1:] + ".") if why else "Already well exposed, so auto match left it alone."
    return {"balance": {"lift": lift, "gain": gain, "gamma": gamma}, "tags": tags, "ranked": ranked, "scores": {k: round(v, 4) for k, v in score.items()},
            "text": "Reads as " + ", ".join(TAG_TEXT[k] for k in tags) + "." if tags else "Balanced scene, no strong color bias.",
            "shade": round(f(y < .12), 3), "note": note, "sure": round(sure, 2), "flags": flags, "light": "night" if night else "indoor" if "indoor" in tags else "day",
            "stats": {"median": round(md, 3), "low": round(lo, 3), "high": round(hi, 3), "contrast": round(span, 3), "saturation": round(float(d.mean()), 3), "burnt": round(burnt, 4), "crushed": round(crushed, 4), "swing": round(swing, 2)}}


def _bands(px):
    """Tone percentiles, plus how near-grey pixels are tinted in shadows, middle tones and highlights."""
    y = px @ LUMA
    q = np.quantile(y, [.05, .5, .95])
    s = np.ptp(px, axis=1) / np.maximum(px.max(1), .02)
    out = []
    for a, b in ((0, .35), (.35, .65), (.65, 1)):
        lo, hi = np.quantile(y, [a, b])
        band = (y >= lo) & (y <= hi)
        grey = band & (s < .3)
        use, trust = (grey, 1.0) if grey.mean() > .03 else (band, .35)  # strong colors say little about tint
        m = np.median(px[use], axis=0)
        out.append((m - m @ LUMA) * trust)
    return q, out


def match_reference(px: np.ndarray, ref: np.ndarray, mode: str, balance: dict, conv=None) -> dict:
    """Build an editable custom look that moves tone and tint toward a reference. An approximation, not a copy."""
    g = default_grade(mode)
    g["balance"] = balance
    flat = params(g)
    flat.update(con=1.0, sat=1.0)
    a, b = grade_pixels(flat, convert(px, mode, conv)), np.clip(ref, 0, 1)
    (qa, ta), (qb, tb) = _bands(a), _bands(b)
    chroma = lambda p: float(np.ptp(p, axis=1).mean())
    con = clip(((qb[2] - qb[0]) / max(.1, qa[2] - qa[0])) ** .7, .8, 1.45)
    low, mid, high = (np.clip(y - x, -.07, .07) for x, y in zip(ta, tb))
    lift = clip((qb[0] - qa[0]) * .5, -.05, .08)
    gain = clip((qb[2] / max(.2, qa[2])) ** .5, .85, 1.15)
    m = clip((qa[1] + lift * (1 - qa[1])) * gain, .05, .93)
    gamma = clip((np.log(m) / np.log(clip(qb[1], .08, .9)) - 1) * .6, -.22, .3)
    return {"name": "Custom", "text": "Tone and tint borrowed from your reference.", "lift": [clip(lift + v, -.1, .12) for v in low],
            "gamma": [clip(gamma + v * 1.6, -.3, .4) for v in mid - (low + high) / 2], "gain": [clip(gain + v * 1.2, .75, 1.25) for v in high],
            "con": con, "sat": clip((chroma(b) / max(.01, chroma(a))) ** .8, .35, 1.45), "hues": [], "aff": {}}
