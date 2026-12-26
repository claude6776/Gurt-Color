"""Checks finished pictures and points at what's worth a second look. Plain measurements, no overall score."""
from __future__ import annotations

import numpy as np

from .color import LUMA, banding_risk
from .scenes import flicker
from .spatial import LOST, active_masks


def picture(c: np.ndarray) -> dict:
    y = c @ LUMA
    ch = np.ptp(c, -1)
    near = (ch / np.maximum(c.max(-1), .02) < .18) & (y > .1) & (y < .93)
    m = np.median(c[near], 0) if near.mean() > .03 else np.array([y.mean()] * 3)
    lv = max(float(m @ LUMA), .05)
    return {"burnt": float((c.max(-1) > .99).mean()), "crushed": float((c.max(-1) < .012).mean()), "vivid": float((ch > .82).mean()), "y": float(np.mean(np.sort(y.ravel())[y.size // 5: -y.size // 5])),
            "warm": float(m[0] - m[2]) / lv, "green": float(m[1] - (m[0] + m[2]) / 2) / lv, "sat": float(ch.mean())}


def average(rows):
    return {k: float(np.mean([r[k] for r in rows])) for k in rows[0]}


def warnings(p: dict, raw: dict, grade: dict, lut, tracks: dict, curve, night=False) -> list[dict]:
    """p: the graded picture, raw: the same frames before grading."""
    out = []
    add = lambda id, text: out.append({"id": id, "text": text})
    if p["burnt"] > .02 and p["burnt"] > raw["burnt"] + .01:
        add("clip", f"The grade blows out {p['burnt'] * 100:.0f}% of the picture. Lower highlights or whites.")
    if p["crushed"] > (.25 if night else .10) and p["crushed"] > raw["crushed"] + .05:
        add("crush", f"The grade turns {p['crushed'] * 100:.0f}% of the picture pure black. Raise shadows or blacks.")
    if p["vivid"] > .03:
        add("vivid", "Some colors are as strong as a screen can show, so detail in them flattens. Ease off saturation.")
    if banding_risk(lut) == "high":
        add("band", "Smooth skies may show stripes. Ease off contrast, or export in 10-bit.")
    for m in active_masks(grade):
        tr = tracks.get(m["track"]) if m["track"] else None
        if m["track"] and tr is None:
            add("track", f"The tracking for {m['name']} is missing. Track it again.")
        elif tr is not None and len(tr["c"]):
            low = float((tr["c"] < LOST).mean())
            if low > (.35 if m["kind"] in ("sky", "road") else .04):
                add("track", f"{m['name']} was {'out of sight' if m['kind'] in ('sky', 'road') else 'lost'} for {low * 100:.0f}% of its track. {'It fades out there.' if m['lost'] == 'fade' else 'It stays put there.'}")
    if grade.get("adapt") and curve is not None and flicker(curve["e"], curve["t"]) * grade["adapt"] / 100 > 6:
        add("pump", "Light smoothing changes quickly in places. Lower it if you see the brightness pump.")
    return out


NAMES = {"y": ("darker", "brighter"), "warm": ("cooler", "warmer"), "green": ("more magenta", "greener"), "sat": ("less colorful", "more colorful")}
TELL = {"y": .11, "warm": .20, "green": .10, "sat": .10}


def outliers(rows: list[dict]) -> list[dict]:
    """Clips that stand out from the ones around them shot in the same light. rows: [{key, light, p}]."""
    out = []
    for i, r in enumerate(rows):
        near = [q["p"] for j, q in enumerate(rows) if j != i and q["light"] == r["light"] and abs(j - i) <= 4]
        if len(near) < 2:
            continue
        diff = {k: r["p"][k] - float(np.median([q[k] for q in near])) for k in TELL}
        off = sorted(((abs(v) / TELL[k], k, v) for k, v in diff.items() if abs(v) > TELL[k]), reverse=True)[:2]
        if off:
            out.append({"key": r["key"], "text": "Stands out from the clips around it: " + " and ".join(NAMES[k][v > 0] for _, k, v in off) + ".", "size": round(off[0][0], 2)})
    return out
