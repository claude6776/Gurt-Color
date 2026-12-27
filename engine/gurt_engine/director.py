"""Gurt Director: grades a whole session so the clips belong together.

Technical fixes stay per clip. The creative look is shared. Then each clip's graded result is measured and nudged a
little toward the other clips shot in the same kind of light. Nudges are bounded, kept separate from the user's own
sliders, and skipped for approved clips.
"""
from __future__ import annotations

import copy

import numpy as np

from .analysis import clip
from .color import BY_NAME, LUMA, convert, default_grade, grade_pixels, params
from .layers import apply_look, variant_for
from .reference import fit
from .spatial import clean_grade

LIMIT = {"exposure": 14.0, "warmth": 6.0, "tint": 4.0}


def measure(px: np.ndarray, g: dict, conv=None, look_lut=None) -> dict:
    """What a graded clip looks like: middle brightness, how warm and how green its greys are, how colorful it is."""
    c = grade_pixels(params(g), convert(px, g["mode"], conv), look_lut)
    y = c @ LUMA
    s = np.ptp(c, axis=1) / np.maximum(c.max(1), .02)
    near = (s < .16) & (y > .1) & (y < .93)
    m = np.median(c[near], axis=0) if near.mean() > .03 else np.array([y.mean()] * 3)
    lv = max(float(m @ LUMA), .05)
    # brightness ignores the darkest and brightest fifth, so a strip of sky or shade doesn't decide it
    return {"y": float(np.mean(np.sort(y)[len(y) // 5: -len(y) // 5])), "warm": float(m[0] - m[2]) / lv, "green": float(m[1] - (m[0] + m[2]) / 2) / lv, "sat": float(np.ptp(c, axis=1).mean()), "grey": float(near.mean())}


def distance(a: dict, b: dict) -> float:
    return abs(a["y"] - b["y"]) * 1.0 + abs(a["warm"] - b["warm"]) * .8 + abs(a["green"] - b["green"]) * .8 + abs(a["sat"] - b["sat"]) * .5


def cohesion(ms: list[dict], lights: list[str]) -> int:
    """0 to 100: how close neighboring clips in the same light look. 100 means no visible jump."""
    d = [distance(a, b) for a, b, x, y in zip(ms, ms[1:], lights, lights[1:]) if x == y]
    return int(round(100 * float(np.exp(-np.mean(d) / .22)))) if d else 100


def shared_look(reads: list[dict]) -> list[dict]:
    """Looks ranked for the session: good on average and not bad on any clip."""
    names = [n for n in BY_NAME if n != "Clean natural"]
    top = [max(r["scores"].values()) or 1 for r in reads]
    rows = []
    for n in names:
        v = [r["scores"][n] / t for r, t in zip(reads, top)]
        rows.append({"look": n, "score": float(np.mean(v) + .5 * min(v)), "suits": int(sum(x > .45 for x in v))})
    return sorted(rows, key=lambda r: -r["score"])


def _nudge(px, g, conv, lut, goal, pull, limit):
    """Find the small trim that moves this clip's measurements toward the goal. Measured, not assumed."""
    g = copy.deepcopy(g)
    first = measure(px, g, conv, lut)
    # scenery changes how warm greys look, so color is pulled together less than brightness, and small gaps are left alone
    want = {k: first[k] + (goal[k] - first[k]) * (pull if k == "y" or pull > .8 else pull * .6 if abs(goal[k] - first[k]) > .06 else 0) for k in ("y", "warm", "green")}
    for _ in range(4):
        now = measure(px, g, conv, lut)
        for key, stat, sign, step in (("exposure", "y", 1, 6.0), ("warmth", "warm", 1, 5.0), ("tint", "green", -1, 5.0)):
            if key != "exposure" and first["grey"] < .12:
                continue  # no trustworthy greys, so leave color alone
            if abs(want[stat] - now[stat]) < .004:
                continue
            t = copy.deepcopy(g)
            t["trim"][key] += step * sign
            slope = (measure(px, t, conv, lut)[stat] - now[stat]) / (step * sign)
            if abs(slope) > 1e-5:
                g["trim"][key] = clip(g["trim"][key] + clip((want[stat] - now[stat]) / slope, -10, 10), -limit[key], limit[key])
    g["trim"] = {k: float(round(v, 1)) if abs(v) >= .8 else 0.0 for k, v in g["trim"].items()}
    return g


def dress(g: dict, c: dict, r: dict, base: dict | None) -> dict:
    """Add what the look brings besides color, and keep masks the user already made on this clip."""
    mine = [m for m in clean_grade(c.get("grade"))["masks"] if not m["from"]] if c.get("grade") else []
    if base:  # copied from another clip: its layers come along, but not where its masks moved
        g.update({k: copy.deepcopy(base[k]) for k in ("detail", "vignette", "layers")})
        g["masks"] = [{**copy.deepcopy(m), "track": None, "keys": [], "t": 0.0} for m in base["masks"] if m["from"]]
    elif BY_NAME.get(g["look"], {}).get("layers"):
        g = apply_look(g, g["look"], variant_for(BY_NAME[g["look"]], r["tags"], r.get("shade", 0)))
    g["masks"] += mine
    return clean_grade(g)


def direct(clips: list[dict], how: str, *, conv=None, look=None, ref=None, ref_clip=None, luts=lambda g: None, step=lambda i, n: None) -> dict:
    """clips: [{path, px, mode, read, grade?, locked?}]. Returns a grade per clip plus what a reviewer needs to see.

    how: shared (one look, fixed per clip) | auto (best look per clip) | clip (match a reference clip) |
         image (match a reference picture) | exact (one grade on everything, no per-clip fixes)
    """
    reads = [c["read"] for c in clips]
    lights = [r["light"] for r in reads]
    ranking = shared_look(reads)
    style = {"look": ranking[0]["look"], "custom": None, "lut": None}
    base = clean_grade(look) if look else None
    if base:
        style = {k: base[k] for k in ("look", "custom", "lut")}
    if how == "image":
        # one look for the session: every clip votes, then the winner's sliders are fitted to all of them
        few = list(zip(clips, reads))[:: max(1, len(clips) // 8)]
        go = lambda c, r, only=None: fit(c["px"], ref, c["mode"], r["balance"], conv, tags=r["tags"], shade=r.get("shade", 0), only=only)
        names = [go(c, r)["look"] for c, r in few]
        win = max(set(names), key=names.count)
        near = [go(c, r, win)["tweaks"] for c, r in few]
        style, sliders = {"look": win, "custom": None, "lut": None}, {k: float(np.median([t[k] for t in near])) for k in near[0]}
    leader = next((c for c in clips if c["path"] == ref_clip), None) if how == "clip" else None
    if leader and leader.get("grade"):
        base = clean_grade(leader["grade"])
        style = {k: base[k] for k in ("look", "custom", "lut")}

    out = []
    for c, r in zip(clips, reads):
        if c.get("locked") and c.get("grade"):
            out.append(clean_grade(c["grade"]))
            continue
        g = default_grade(c["mode"])
        g["balance"] = copy.deepcopy(r["balance"])
        if how == "exact" and base:
            g = {**copy.deepcopy(base), "mode": c["mode"]}
        elif how == "auto":
            g["look"] = r["ranked"][0]
        else:
            g.update(copy.deepcopy(style))
            if base and how in ("shared", "clip"):
                g["tweaks"] = dict(base["tweaks"])
        if leader is c and c.get("grade"):
            out.append(base)
            continue
        out.append(dress(clean_grade(g), c, r, base if how in ("shared", "clip", "exact") else None))
        if how == "image":
            out[-1] = clean_grade({**out[-1], "tweaks": sliders})

    plain = [measure(c["px"], default_grade(c["mode"]), conv) for c in clips]
    ms = []
    for i, (c, g) in enumerate(zip(clips, out)):
        ms.append(measure(c["px"], g, conv, luts(g)))
        step(i + 1, len(clips) * 2)
    if how in ("shared", "image", "clip", "auto"):
        lead = ms[clips.index(leader)] if leader else None
        goals = {}
        for light in set(lights):
            idx = [i for i, x in enumerate(lights) if x == light]
            goals[light] = {k: float(np.median([ms[i][k] for i in idx])) for k in ("y", "warm", "green")}
        for i, (c, g) in enumerate(zip(clips, out)):
            alone = lights.count(lights[i]) == 1 and not lead
            if not (c.get("locked") or c is leader or alone):
                # color is only pulled together when the look is shared; different looks are meant to differ
                goal = dict(lead or goals[lights[i]])
                if how == "auto":
                    goal.update(warm=ms[i]["warm"], green=ms[i]["green"])
                lim = {k: v * 1.8 for k, v in LIMIT.items()} if lead and lights[i] == leader["read"]["light"] else LIMIT
                out[i] = _nudge(c["px"], g, conv, luts(g), goal, .85 if lead else .6, lim)
                ms[i] = measure(c["px"], out[i], conv, luts(out[i]))
            step(len(clips) + i + 1, len(clips) * 2)

    rows = []
    for i, (c, g, r) in enumerate(zip(clips, out, reads)):
        flags = list(r["flags"])
        for j in (i - 1, i + 1):
            if 0 <= j < len(clips) and lights[j] == lights[i] and distance(ms[i], ms[j]) > .2:
                flags.append({"id": "jump", "text": f"Still looks different from the {'previous' if j < i else 'next'} clip."})
                break
        tr = g["trim"]
        moved = [f"{'brighter' if v > 0 else 'darker'}" if k == "exposure" else f"{'warmer' if v > 0 else 'cooler'}" if k == "warmth" else f"{'more magenta' if v > 0 else 'greener'}" for k, v in tr.items() if v]
        rows.append({"path": c["path"], "grade": g, "read": r, "locked": bool(c.get("locked")), "flags": flags, "light": lights[i],
                     "note": "Approved, so it wasn't changed." if c.get("locked") else r["note"] + (f" Nudged {', '.join(moved)} to fit the group." if moved else "")})
    return {"clips": rows, "how": how, "style": style, "ranking": ranking[:4], "before": cohesion(plain, lights), "after": cohesion(ms, lights), "groups": {x: lights.count(x) for x in dict.fromkeys(lights)}}
