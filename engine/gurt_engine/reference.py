"""Reference matching: moves tone, tint and color families toward another picture, then looks at regions.

It adjusts the same controls the user has, by comparing measurements rather than copying average colors. The result is a
custom look, plus a suggested vignette and sky adjustment when the pictures differ there. It's a close guess, not a copy.
"""
from __future__ import annotations

import numpy as np

from .analysis import clip
from .color import LUMA, convert, default_grade, grade_pixels, hue_chroma, params

HUES = [("blues", 218, 55), ("greens", 112, 45), ("oranges and earth", 34, 34), ("reds", 355, 24)]
Q = np.array([.02, .1, .25, .5, .75, .9, .98])


def stats(c: np.ndarray, hue_from=None) -> dict:
    y = c @ LUMA
    s = np.ptp(c, 1) / np.maximum(c.max(1), .03)
    o = np.argsort(y, kind="stable")
    tint = []
    for a, b in ((.02, .3), (.3, .7), (.7, .98)):
        k = o[int(a * len(o)): max(int(b * len(o)), int(a * len(o)) + 8)]
        grey = k[s[k] < .33]
        use, trust = (grey, 1.0) if len(grey) > .06 * len(k) else (k, .3)
        m = np.median(c[use], 0)
        tint.append((m - m @ LUMA)[[0, 2]] / max(float(m @ LUMA), .08) * trust)
    h, d = hue_chroma(c)
    fam = []
    for _, H, w in HUES:
        k = (np.abs((h - H + 540) % 360 - 180) < w) & (d > .05) & (y > .05)
        fam.append((float(k.mean()), float(np.median(d[k])) if k.mean() > .004 else 0.0, float(np.median((h[k] - H + 540) % 360 - 180)) if k.mean() > .004 else 0.0))
    return {"q": np.quantile(y, Q), "tint": np.array(tint), "chroma": float(d.mean()), "fam": fam}


def _look(v):
    return {"name": "Custom", "text": "Tone and tint borrowed from your reference.", "lift": [float(x) for x in v[0] + v[1:4]], "gamma": [float(x) for x in v[4] + v[5:8]], "gain": [float(x) for x in v[8] + v[9:12]], "con": float(v[12]), "sat": float(v[13]), "hues": [], "aff": {}}


LO = np.array([-.12, -.07, -.07, -.07, -.3, -.15, -.15, -.15, .78, -.2, -.2, -.2, .75, .35])
HI = np.array([.12, .07, .07, .07, .45, .15, .15, .15, 1.3, .2, .2, .2, 1.6, 1.6])
X0 = np.array([0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 1, 1], float)
STEP = np.array([.01, .006, .006, .006, .02, .012, .012, .012, .02, .012, .012, .012, .03, .03])


def match(px: np.ndarray, ref: np.ndarray, mode: str, balance: dict, conv=None) -> dict:
    px = px[:: max(1, len(px) // 5000)]
    ref = np.clip(ref[:: max(1, len(ref) // 9000)], 0, 1)
    g = default_grade(mode)
    g["balance"] = balance
    base = convert(px, mode, conv)
    want = stats(ref)

    def run(v):
        g["look"], g["custom"] = "Custom", _look(v)
        return grade_pixels(params(g), base)

    def miss(v):
        s = stats(run(v))
        return np.concatenate([(s["q"] - want["q"]) * [1.2, 1.4, 1.5, 1.6, 1.5, 1.4, 1.0], ((s["tint"] - want["tint"]) * [[.35], [.5], [.45]]).ravel(), [(s["chroma"] - want["chroma"]) * 1.6], (v - X0) / (HI - LO) * .10])
    v, r = X0.copy(), miss(X0)
    lam, first = 1e-2, float((r[:14] ** 2).sum())
    for _ in range(14):  # damped least squares: small steps that must improve the fit
        J = np.stack([(miss(np.clip(v + STEP * (np.arange(14) == i), LO, HI)) - r) / STEP[i] for i in range(14)], 1)
        for _ in range(5):
            A = J.T @ J
            d = np.linalg.solve(A + lam * np.diag(np.diag(A) + 1e-6), -J.T @ r)
            u = np.clip(v + d, LO, HI)
            q = miss(u)
            if (q ** 2).sum() < (r ** 2).sum():
                v, r, lam = u, q, lam * .4
                break
            lam *= 5
        else:
            break
    k = _look(v)
    after = run(v)
    notes = _notes(stats(grade_pixels(params({**g, "custom": _look(X0)}), base)), want, v)
    left = float((r[:14] ** 2).sum())
    return {"custom": k, "notes": notes, "closer": int(round(100 * clip(1 - np.sqrt(left / max(first, 1e-9)), 0, 1))), "_after": after}


def _notes(have, want, v):
    out = []
    d = want["q"][3] - have["q"][3]
    if abs(d) > .03:
        out.append("Brightened the middle tones" if d > 0 else "Darkened the middle tones")
    a, b = have["q"][5] - have["q"][1], want["q"][5] - want["q"][1]
    if abs(b - a) > .06:
        out.append("Raised contrast" if b > a else "Softened contrast")
    for i, n in enumerate(("shadows", "middle tones", "highlights")):
        t = want["tint"][i] - have["tint"][i]
        w = t[0] - t[1]
        if abs(w) > .06:
            out.append(f"{'Warmed' if w > 0 else 'Cooled'} the {n}")
    if abs(want["chroma"] - have["chroma"]) > .025:
        out.append("Added color" if want["chroma"] > have["chroma"] else "Eased off the color")
    if have["q"][0] - want["q"][0] > .02:
        out.append("Deepened the blacks")
    return out


def regions(mine: np.ndarray, ref: np.ndarray, mode: str, source: np.ndarray) -> dict:
    """Differences between areas that one LUT can't reach. mine and ref are graded pictures, float 0..1."""
    import cv2
    from .track import read_horizon
    out = {}
    small = lambda a: cv2.resize(a.astype(np.float32), (96, 54), interpolation=cv2.INTER_AREA)
    a, b = small(mine) @ LUMA, small(ref) @ LUMA
    X, Y = np.meshgrid(np.linspace(-1, 1, 96), np.linspace(-1, 1, 54))
    r = np.sqrt(X * X + Y * Y)

    def corners(z):  # each corner on its own, because sky and road aren't lens shading
        c = [np.median(z[(r > 1.05) & (np.sign(X) == i) & (np.sign(Y) == j)]) for i in (-1, 1) for j in (-1, 1)]
        return float(np.quantile(c, .75) / max(np.median(z[r < .6]), .03))
    ca, cb = corners(a), corners(b)
    if cb < .75 and ca / max(cb, .05) > 1.25:
        out["vignette"] = {"amount": float(round(clip((ca / cb - 1) * 45, 12, 45)))}
    u8 = lambda z: np.clip(z * 255, 0, 255).astype(np.uint8)
    hm = read_horizon(u8(cv2.resize(source, (256, 144), interpolation=cv2.INTER_AREA)), .10 if mode == "log" else .2)
    hr = read_horizon(u8(cv2.resize(ref.astype(np.float32), (256, max(64, int(256 * ref.shape[0] / ref.shape[1]))), interpolation=cv2.INTER_AREA)), .35)
    if hm[3] > .5 and hr[3] > .5 and hm[0] > .05 and hr[0] > .05:
        top = lambda z, c: np.median(z[: max(2, int(z.shape[0] * min(c, .9) * .7))].reshape(-1, 3), 0)
        sa, sb = top(mine, hm[0]), top(ref, hr[0])
        ya, yb = float(sa @ LUMA), float(sb @ LUMA)
        w = (sb[0] - sb[2]) / max(yb, .1) - (sa[0] - sa[2]) / max(ya, .1)
        adj = {}
        if abs(w) > .07:
            adj["warmth"] = float(round(clip(w * 85, -45, 45)))
        if abs(yb - ya) > .05:
            adj["exposure"] = float(round(clip((yb - ya) * 70, -25, 20)))
        if adj:
            out["sky"] = {"adj": adj, "y": round(hm[0], 3), "rot": round(float(np.degrees(hm[1])), 1)}
    return out
