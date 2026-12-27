"""Grading parts of a picture: masks, vignette and midtone detail.

Each mask has its own sliders. They are added to the clip's sliders and baked into a second LUT, so a mask always uses
the same math as the whole picture. A pixel then gets   global + sum(weight * (mask's LUT - global)).

`render_reference` is the readable version of native/gurt_core.h. Exports and the Resolve effect use the C++, the preview
uses the shader in app/src/gl.ts, and tests hold them together. Positions are in "height units": x = u * aspect, y = v.
"""
from __future__ import annotations

import base64
import copy
import math
import uuid
import zlib

import numpy as np

from .color import LUMA, TWEAKS, GradeError, _num, apply_lut, bake, clean_grade as clean_global, params, grade_pixels, convert, lattice

ADJ = ("exposure", "contrast", "highlights", "shadows", "whites", "blacks", "saturation", "warmth", "tint", "detail")
SHAPES = ("ellipse", "rect", "polygon", "brush", "subject", "sky", "road")
RASTERS = ("polygon", "brush", "subject")
MAX_MASKS = 12
RASTER_H = 216
DETAIL = {"detail": (-50, 50, 0), "texture": (0, 50, 0), "sharpen": (0, 50, 0), "highlights": (0, 100, 40), "shadows": (0, 100, 30), "noise": (0, 100, 30)}
VIGNETTE = {"amount": (-100, 100, 0), "x": (0, 100, 50), "y": (0, 100, 50), "radius": (10, 150, 75), "feather": (1, 100, 60), "aspect": (-100, 100, 0), "round": (0, 100, 0), "highlights": (0, 100, 30), "shadows": (0, 100, 0)}
clampf = lambda v, a, b: float(min(max(v, a), b))


# ---- schema ----
def default_detail():
    return {"on": True, **{k: float(v[2]) for k, v in DETAIL.items()}}


def default_vignette():
    return {"on": True, "follow": None, **{k: float(v[2]) for k, v in VIGNETTE.items()}}


def new_mask(kind="ellipse", **k):
    d = {"id": uuid.uuid4().hex[:8], "name": kind.capitalize(), "kind": kind, "on": True, "invert": False, "opacity": 100.0, "feather": 50.0, "t": 0.0,
         "x": .5, "y": .5, "w": .25, "h": .25, "rot": 0.0, "points": [], "strokes": [], "bitmap": None, "adj": {a: 0.0 for a in ADJ}, "keys": [], "track": None, "lost": "fade", "from": None}
    d.update(k)
    return d


def pack_bitmap(a: np.ndarray) -> dict:
    a = np.clip(np.round(a * 255), 0, 255).astype(np.uint8)
    return {"w": a.shape[1], "h": a.shape[0], "data": base64.b64encode(zlib.compress(a.tobytes(), 9)).decode()}


def unpack_bitmap(b: dict) -> np.ndarray:
    try:
        w, h = int(b["w"]), int(b["h"])
        if not (8 <= w <= 1024 and 8 <= h <= 1024):
            raise ValueError
        raw = zlib.decompressobj().decompress(base64.b64decode(b["data"]), w * h + 1)
        return np.frombuffer(raw, np.uint8).reshape(h, w).astype(np.float32) / 255
    except Exception as e:
        raise GradeError("A mask in this grade is damaged.") from e


def clean_mask(m: dict) -> dict:
    if not isinstance(m, dict) or m.get("kind") not in SHAPES:
        raise GradeError("That mask isn't a kind I know.")
    o = new_mask(m["kind"])
    n = lambda k, lo, hi: _num(m.get(k, o[k]), lo, hi, k)
    o.update(id=str(m.get("id") or o["id"])[:24], name=str(m.get("name") or o["name"]).strip()[:40] or o["name"], on=bool(m.get("on", True)), invert=bool(m.get("invert")),
             opacity=n("opacity", 0, 100), feather=n("feather", 0, 100), t=n("t", 0, 1e6), x=n("x", -2, 3), y=n("y", -2, 3), w=n("w", .005, 4), h=n("h", .005, 4), rot=n("rot", -360, 360),
             lost="hold" if m.get("lost") == "hold" else "fade", track=str(m["track"])[:40] if m.get("track") else None)
    o["from"] = str(m["from"])[:60] if m.get("from") else None
    o["adj"] = {a: _num((m.get("adj") or {}).get(a, 0), -50, 50, a) for a in ADJ}
    pt = lambda p: [round(_num(p[0], -2, 3, "point"), 4), round(_num(p[1], -2, 3, "point"), 4)]
    o["points"] = [pt(p) for p in (m.get("points") or [])[:400]]
    o["strokes"] = [{"erase": bool(s.get("erase")), "size": _num(s.get("size", .05), .002, 1, "brush size"), "pts": [pt(p) for p in s["pts"][:4000]]} for s in (m.get("strokes") or [])[:400] if s.get("pts")]
    if m.get("bitmap"):
        unpack_bitmap(m["bitmap"])
        o["bitmap"] = {k: m["bitmap"][k] for k in ("w", "h", "data")}
    keys = {}
    for k in (m.get("keys") or [])[:500]:
        t = round(_num(k["t"], 0, 1e6, "time"), 3)
        keys[t] = {"t": t, "x": _num(k["x"], -2, 3, "x"), "y": _num(k["y"], -2, 3, "y"), "s": _num(k.get("s", 1), .02, 50, "size"), "rot": _num(k.get("rot", 0), -720, 720, "rotation")}
    o["keys"] = [keys[t] for t in sorted(keys)]
    return o


def clean_spatial(g: dict | None) -> dict:
    """The spatial half of a grade. Anything missing, as in every version 2 grade, means off."""
    g = g or {}
    try:
        d, v = g.get("detail") or {}, g.get("vignette") or {}
        detail = {"on": bool(d.get("on", True)), **{k: _num(d.get(k, home), lo, hi, k) for k, (lo, hi, home) in DETAIL.items()}}
        vig = {"on": bool(v.get("on", True)), "follow": str(v["follow"])[:24] if v.get("follow") else None, **{k: _num(v.get(k, home), lo, hi, k) for k, (lo, hi, home) in VIGNETTE.items()}}
        masks, seen = [], set()
        for m in (g.get("masks") or [])[:MAX_MASKS]:
            m = clean_mask(m)
            while m["id"] in seen:
                m["id"] = uuid.uuid4().hex[:8]
            seen.add(m["id"])
            masks.append(m)
        if vig["follow"] not in seen:
            vig["follow"] = None
        return {"detail": detail, "vignette": vig, "masks": masks, "adapt": _num(g.get("adapt", 0), 0, 100, "adapt"), "layers": str(g["layers"])[:60] if g.get("layers") else None}
    except (KeyError, TypeError, AttributeError, IndexError) as e:
        raise GradeError("That grade is damaged.") from e


def clean_grade(g: dict | None) -> dict:
    return {**clean_global(g), **clean_spatial(g)}


active_masks = lambda g: [m for m in g.get("masks", []) if m["on"] and m["opacity"] > 0 and any(m["adj"].values())]


def is_spatial(g: dict) -> bool:
    """Does this grade need more than one LUT for the whole picture?"""
    d, v = g.get("detail") or {}, g.get("vignette") or {}
    return bool(active_masks(g) or (d.get("on") and any(d.get(k) for k in ("detail", "texture", "sharpen"))) or (v.get("on") and v.get("amount")) or g.get("adapt"))


def effects(g: dict) -> list[str]:
    """What a flat LUT can't carry, in plain words."""
    out, d, v = [], g.get("detail") or {}, g.get("vignette") or {}
    n = len(active_masks(g))
    if n:
        out.append(f"{n} mask{'s' if n > 1 else ''}")
    if any(m["track"] or len(m["keys"]) > 1 for m in active_masks(g)):
        out.append("tracking")
    if v.get("on") and v.get("amount"):
        out.append("vignette")
    if d.get("on") and any(d.get(k) for k in ("detail", "texture", "sharpen")):
        out.append("midtone detail")
    if g.get("adapt"):
        out.append("light smoothing")
    return out


# ---- motion ----
# A motion is (a, b, tx, ty): X' = aX - bY + tx, Y' = bX + aY + ty. It carries the reference frame onto another one.
IDENTITY = (1.0, 0.0, 0.0, 0.0)


def m_mul(p, q):  # p after q
    a, b, x, y = p
    c, d, u, v = q
    return (a * c - b * d, a * d + b * c, a * u - b * v + x, b * u + a * v + y)


def m_inv(p):
    a, b, x, y = p
    k = max(a * a + b * b, 1e-9)
    c, d = a / k, -b / k
    return (c, d, -(c * x - d * y), -(d * x + c * y))


def track_at(tr: dict | None, t: float):
    """Motion and confidence at a time, straight lines between samples."""
    if not tr or not len(tr["t"]):
        return IDENTITY, 1.0
    T = tr["t"]
    i = int(np.searchsorted(T, t))
    if i <= 0 or i >= len(T):
        j = 0 if i <= 0 else len(T) - 1
        return tuple(float(x) for x in tr["m"][j]), float(tr["c"][j])
    f = (t - T[i - 1]) / max(T[i] - T[i - 1], 1e-9)
    p, q = tr["m"][i - 1], tr["m"][i]
    return tuple(float(x) for x in p + (q - p) * f), float(tr["c"][i - 1] + (tr["c"][i] - tr["c"][i - 1]) * f)


def pose_at(m: dict, tr: dict | None, t: float, aspect: float):
    """Where a mask is: center x and y in height units, scale and rotation in radians, plus confidence.

    The drawn shape counts as the first key. Between keys the tracked motion fills in, and any drift is spread out
    evenly, so correcting one moment never makes the mask jump at another.
    """
    now, conf = track_at(tr, t)
    keys = [{"t": m["t"], "x": m["x"], "y": m["y"], "s": 1.0, "rot": 0.0 if m["kind"] in RASTERS else m["rot"]}] + [k for k in m["keys"] if abs(k["t"] - m["t"]) > 5e-4]
    same = next((k for k in m["keys"] if abs(k["t"] - m["t"]) <= 5e-4), None)
    if same:
        keys[0] = same
    keys.sort(key=lambda k: k["t"])

    def carry(k):
        move = m_mul(now, m_inv(track_at(tr, k["t"])[0])) if tr else IDENTITY
        X, Y = k["x"] * aspect, k["y"]
        a, b, x, y = move
        return np.array([a * X - b * Y + x, b * X + a * Y + y, math.log(max(k["s"], 1e-3)) + .5 * math.log(max(a * a + b * b, 1e-9)), math.radians(k["rot"]) + math.atan2(b, a)])
    i = next((i for i, k in enumerate(keys) if k["t"] > t), len(keys))
    if i == 0 or i == len(keys):
        p = carry(keys[min(i, len(keys) - 1)])
    else:
        u, v = carry(keys[i - 1]), carry(keys[i])
        f = (t - keys[i - 1]["t"]) / max(keys[i]["t"] - keys[i - 1]["t"], 1e-9)
        v[3] = u[3] + (v[3] - u[3] + math.pi) % (2 * math.pi) - math.pi
        p = u + (v - u) * f
    return float(p[0]), float(p[1]), float(math.exp(p[2])), float(p[3]), conf


LOST = .35  # below this a track is treated as lost


def fade(conf: float) -> float:
    return clampf((conf - LOST * .6) / (LOST * .8), 0, 1)


def raster_size(aspect: float):
    return max(16, int(round(RASTER_H * aspect))), RASTER_H


def draw_raster(m: dict, aspect: float) -> np.ndarray:
    """The painted, outlined or detected area as a small soft picture in the frame it was drawn on."""
    import cv2
    w, h = raster_size(aspect)
    a = np.zeros((h, w), np.float32)
    S = 16  # sub-pixel precision for OpenCV
    fix = lambda p: np.round((np.array(p, np.float64) * [w, h] - .5) * S).astype(np.int32)
    if m["bitmap"]:
        a = np.maximum(a, cv2.resize(unpack_bitmap(m["bitmap"]), (w, h), interpolation=cv2.INTER_AREA if m["bitmap"]["w"] > w else cv2.INTER_LINEAR))
    if len(m["points"]) >= 3:
        q = np.zeros((h, w), np.uint8)
        cv2.fillPoly(q, [fix(m["points"])], 255, cv2.LINE_AA, 4)
        a = np.maximum(a, q.astype(np.float32) / 255)
    for s in m["strokes"]:
        q = np.zeros((h, w), np.uint8)
        p, r = fix(s["pts"]), max(1, int(round(s["size"] * h)))
        cv2.polylines(q, [p if len(p) > 1 else np.vstack([p, p + 1])], False, 255, r, cv2.LINE_AA, 4)
        q = q.astype(np.float32) / 255
        a = a * (1 - q) if s["erase"] else np.maximum(a, q)
    sigma = m["feather"] / 100 * .10 * h
    if sigma > .3:
        a = cv2.GaussianBlur(a, (0, 0), sigma, borderType=cv2.BORDER_REPLICATE)
    return a


# ---- one frame's worth of numbers for the renderers ----
def mask_grade(g: dict, m: dict) -> dict:
    """The clip's grade with this mask's sliders added on top."""
    q = copy.deepcopy({k: v for k, v in g.items() if k not in ("masks", "detail", "vignette")})
    for a in ADJ[:-1]:
        q["tweaks"][a] = q["tweaks"][a] + m["adj"][a]
        if a in ("highlights", "shadows", "whites", "blacks"):
            q["tweaks"][a] = clampf(q["tweaks"][a], -50, 50)  # past this, tones would swap order
    return q


def luts_for(g: dict, conv, look_lut=None, size=33, exposure=0.0) -> np.ndarray:
    """Global grade first, then one cube per active mask."""
    base = convert(lattice(size), g["mode"], conv)

    def one(q):
        if exposure:
            q = {**q, "trim": {**q["trim"], "exposure": q["trim"]["exposure"] + exposure}}
        return grade_pixels(params(q), base, look_lut)
    return np.stack([one(g)] + [one(mask_grade(g, m)) for m in active_masks(g)])


def numbers(g: dict, t: float, aspect: float, tracks: dict | None = None, rasters: list | None = None):
    """Mask table, detail and vignette values for a moment. `rasters` collects the pictures raster masks need."""
    tracks, rows, poses = tracks or {}, [], {}
    fixed = g.get("mode") == "std"
    for m in g.get("masks", []):
        tr = tracks.get(m["track"]) if m["track"] else None
        poses[m["id"]] = pose_at(m, tr if m["kind"] not in ("sky", "road") else None, t, aspect) if m["kind"] not in ("sky", "road") else None
    ri = 0
    for m in active_masks(g):
        tr = tracks.get(m["track"]) if m["track"] else None
        o = m["opacity"] / 100
        f = max(.02, m["feather"] / 100)
        r = np.zeros(20, np.float32)
        if m["kind"] in ("sky", "road"):
            c, a, thr, conf = horizon_at(m, tr, t)
            if m["lost"] == "fade":
                o *= fade(conf)
            r[:5] = 2 if m["kind"] == "sky" else 3, aspect / 2, c, 1, a
            r[14], r[15] = thr, 2.2 if fixed else 1.0
        else:
            x, y, s, a, conf = poses[m["id"]]
            if tr and m["lost"] == "fade":
                o *= fade(conf)
            r[:5] = 1 if m["kind"] in RASTERS else 0, x, y, s, a
            r[5:8] = m["w"], m["h"], 2 if m["kind"] == "ellipse" else 10
            if m["kind"] in RASTERS:
                r[11], r[12], r[13] = ri, m["x"] * aspect, m["y"]
                ri += 1
        r[8], r[9], r[10], r[16] = f, o, m["invert"], m["adj"]["detail"] / 50 * 1.6
        rows.append(r)
    d, v = g["detail"], g["vignette"]
    local = any(m["adj"]["detail"] for m in active_masks(g))
    det = np.array([d["detail"] / 50 * 1.6 * d["on"], d["texture"] / 50 * 1.4 * d["on"], d["sharpen"] / 50 * 1.6 * d["on"], d["highlights"] / 100, d["shadows"] / 100, d["noise"] / 100,
                    float((d["on"] and any(d[k] for k in ("detail", "texture", "sharpen"))) or local)], np.float32)
    cx, cy = v["x"] / 100 * aspect, v["y"] / 100
    lead = next((m for m in g.get("masks", []) if m["id"] == v["follow"]), None)
    if lead and poses.get(lead["id"]):
        p = poses[lead["id"]]
        cx, cy = cx + p[0] - lead["x"] * aspect, cy + p[1] - lead["y"]
    R = v["radius"] / 100
    wide = aspect ** (.5 + v["aspect"] / 200) if aspect >= 1 else aspect ** (.5 - v["aspect"] / 200)
    vig = np.array([v["amount"] / 100 * .85, cx, cy, R * wide, R * aspect / wide * .82, 2 + v["round"] / 100 * 6, max(.02, v["feather"] / 100), v["highlights"] / 100, v["shadows"] / 100, float(v["on"] and v["amount"] != 0)], np.float32)
    return (np.stack(rows) if rows else np.zeros((0, 20), np.float32)), det, vig


def horizon_at(m, tr, t):
    """Sky and road masks lean on the horizon: its height, tilt, and how bright counts as sky."""
    off, tilt = m["y"] - .5, math.radians(m["rot"])
    if tr is None or not len(tr["t"]):
        return m["y"], tilt, .45 + (m["w"] - .25), 1.0
    T = tr["t"]
    col = [float(np.interp(t, T, tr["m"][:, k])) for k in range(3)]
    return col[0] + off, col[1] + tilt, col[2] + (m["w"] - .25), float(np.interp(t, T, tr["c"]))


def raster_pack(g: dict, aspect: float) -> np.ndarray:
    a = [draw_raster(m, aspect) for m in active_masks(g) if m["kind"] in RASTERS]
    w, h = raster_size(aspect)
    return np.stack(a) if a else np.zeros((1, h, w), np.float32)


# ---- reference renderer ----
_sm = lambda a, b, x: (lambda t: t * t * (3 - 2 * t))(np.clip((x - a) / (b - a), 0, 1))


def _power(x, y, n):
    x, y = np.abs(x), np.abs(y)
    if n == 2:
        return np.sqrt(x * x + y * y)
    M = np.maximum(np.maximum(x, y), 1e-9)
    return M * (1 + (np.minimum(x, y) / M) ** n) ** (1 / n)


def _bilinear(a, u, v):
    h, w = a.shape
    x, y = np.clip(u * w - .5, 0, w - 1), np.clip(v * h - .5, 0, h - 1)
    i, j = np.minimum(x.astype(int), max(0, w - 2)), np.minimum(y.astype(int), max(0, h - 2))
    f, g, dx, dy = x - i, y - j, int(w > 1), int(h > 1)
    return (a[j, i] * (1 - f) + a[j, i + dx] * f) * (1 - g) + (a[j + dy, i] * (1 - f) + a[j + dy, i + dx] * f) * g


def mask_weight(r, rasters, src, X, Y, A):
    kind = int(r[0])
    co, si = math.cos(r[4]), math.sin(r[4])
    if kind <= 1:
        dx, dy = X - r[1], Y - r[2]
        qx, qy = (dx * co + dy * si) / r[3], (-dx * si + dy * co) / r[3]
        w = 1 - _sm(1 - r[8], 1 + r[8], _power(qx / r[5], qy / r[6], r[7])) if kind == 0 else _bilinear(rasters[int(r[11])], (qx + r[12]) / A, qy + r[13])
    else:
        h, M, N, e = (Y - r[2]) * co - (X - r[1]) * si, src.max(-1), src.min(-1), r[8] * .3 + .01
        if kind == 2:
            w = (1 - _sm(-e, e, h)) * _sm(r[14] - .07, r[14] + .05, M) * (1 - _sm(.10 * r[15], .30 * r[15], src[..., 0] - src[..., 2]))
        else:
            w = _sm(-e, e, h) * (1 - _sm(.06 * r[15], .16 * r[15], M - N)) * _sm(.10, .20, M) * (1 - _sm(r[14], r[14] + .1, M))
    return (1 - w if r[10] > .5 else w) * r[9]


def _box(a, r):
    for ax in (0, 1):
        n = a.shape[ax]
        c = np.concatenate([np.zeros_like(np.take(a, [0], ax)), np.cumsum(a, ax)], ax)
        lo, hi = np.maximum(np.arange(n) - r, 0), np.minimum(np.arange(n) + r + 1, n)
        a = (np.take(c, hi, ax) - np.take(c, lo, ax)) / (hi - lo).reshape(-1, 1) if ax == 0 else (np.take(c, hi, ax) - np.take(c, lo, ax)) / (hi - lo)
    return a


def _guided(Y, across, r, eps, noise):
    H, W = Y.shape
    f = max(1, round(W / across))
    ph, pw = -H % f, -W % f
    q = np.pad(Y, ((0, ph), (0, pw)), constant_values=np.nan).reshape((H + ph) // f, f, (W + pw) // f, f)
    m0 = np.nanmean(q, (1, 3))
    m, v = _box(m0, r), _box(m0 * m0, r)
    var = np.maximum(0, v - m * m)
    a = var / (var + eps)
    u, w = np.meshgrid((np.arange(W) + .5) / f / m0.shape[1], (np.arange(H) + .5) / f / m0.shape[0])
    a, b, g = (_bilinear(_box(z, r), u, w) for z in (a, m * (1 - a), var / (var + (.006 + .02 * noise) ** 2)))
    return Y - (a * Y + b), g


def render_reference(src: np.ndarray, luts: np.ndarray, table, rasters, det, vig) -> np.ndarray:
    src = src.astype(np.float64)
    H, W = src.shape[:2]
    A = W / H
    X, Y = np.meshgrid((np.arange(W) + .5) / H, (np.arange(H) + .5) / H)
    g = apply_lut(luts[0], src).astype(np.float64)
    out, k = g.copy(), np.zeros((H, W))
    for i, r in enumerate(table):
        r = np.asarray(r, np.float64)
        w = mask_weight(r, rasters, src, X, Y, A)
        out += (apply_lut(luts[i + 1], src) - g) * w[..., None]
        k += w * r[16]
    out = np.clip(out, 0, 1)
    if det[6] > .5:
        l = out @ LUMA.astype(np.float64)
        keep = _sm(0, .02 + .30 * det[4], l) * (1 - _sm(.98 - .38 * det[3], 1, l))
        c2 = (.0015 + .015 * det[5]) ** 2
        soft = lambda d: d ** 3 / (d * d + c2)
        d1, g1 = _guided(l, 480, 10, .0036, det[5])
        add = (det[0] + k) * g1 * soft(d1)
        if det[1]:
            d2, g2 = _guided(l, 1440, 4, .0025, det[5])
            add = add + det[1] * g2 * soft(d2)
        if det[2]:
            s = max(1, round(W / 1920))
            at = lambda yy, xx: l[np.clip(yy, 0, H - 1)][:, np.clip(xx, 0, W - 1)]
            yy, xx = np.arange(H), np.arange(W)
            add = add + det[2] * soft(l - (at(yy, xx - s) + at(yy, xx + s) + at(yy - s, xx) + at(yy + s, xx)) / 4)
        q = np.where(l > 1e-4, np.clip((l + add * keep) / np.maximum(l, 1e-4), .25, 4), 1)
        out = np.clip(out * q[..., None], 0, 1)
    if vig[9] > .5 and vig[0]:
        v = np.asarray(vig, np.float64)
        l = out @ LUMA.astype(np.float64)
        z = _sm(1 - v[6], 1 + v[6], _power((X - v[1]) / v[3], (Y - v[2]) / v[4], v[5])) * (1 - v[7] * _sm(.55, 1, l)) * (1 - v[8] * (1 - _sm(0, .25, l)))
        out = np.clip(out * (1 - v[0] * z)[..., None], 0, 1)
    return out.astype(np.float32)
